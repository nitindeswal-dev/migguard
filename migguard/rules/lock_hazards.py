"""Zero-downtime database migration lock hazard rules (MG001-MG008)."""

from __future__ import annotations

from sqlglot import exp

from migguard.models import ParsedStatement, Severity, Violation
from migguard.rules.base import BaseRule, registry

_SERIAL_TYPES: frozenset[str] = frozenset({"SERIAL", "SMALLSERIAL", "BIGSERIAL"})

_VOLATILE_FUNCTIONS: frozenset[str] = frozenset(
    {
        "random",
        "rand",
        "clock_timestamp",
        "timeofday",
        "uuid_generate_v1",
        "uuid_generate_v1mc",
        "uuid_generate_v4",
        "gen_random_uuid",
        "uuid_nil",
        "uuid",
        "nextval",
        "setseed",
    }
)


def _alter_table_actions(expr: exp.Expression) -> list[exp.Expression]:
    """Return actions for an ALTER TABLE statement, or an empty list otherwise."""
    if not isinstance(expr, exp.Alter):
        return []
    if str(expr.args.get("kind", "")).upper() != "TABLE":
        return []
    actions = expr.args.get("actions")
    return list(actions) if isinstance(actions, list) else []


def _table_label(expr: exp.Alter) -> str:
    """Return a readable table name from an ALTER statement."""
    table = expr.this
    return table.sql() if isinstance(table, exp.Expression) else str(table)


def _is_volatile_default(expr: exp.Expression) -> str | None:
    """Return the volatile function name if a DEFAULT expression is volatile."""
    for node in expr.walk():
        if isinstance(node, exp.Rand):
            return "random()"
        if isinstance(node, exp.Uuid):
            return "gen_random_uuid()"
        if isinstance(node, exp.Anonymous):
            func_name = node.name.lower()
            if func_name in _VOLATILE_FUNCTIONS:
                return f"{node.name}()"
        elif isinstance(node, exp.Func):
            sql_name = node.sql_name().lower()
            if sql_name in _VOLATILE_FUNCTIONS:
                return f"{node.sql_name()}()"
    return None


@registry.register
class ConcurrentIndexRule(BaseRule):
    """MG001: CREATE INDEX or DROP INDEX without CONCURRENTLY."""

    rule_id = "MG001"
    name = "require-concurrent-index"
    severity = Severity.ERROR
    description = "CREATE INDEX or DROP INDEX without CONCURRENTLY locks table writes."
    dialects = ("postgres",)

    def check(self, statement: ParsedStatement) -> list[Violation]:
        expr = statement.expression
        if (
            isinstance(expr, exp.Create)
            and str(expr.args.get("kind", "")).upper() == "INDEX"
            and not expr.args.get("concurrently")
        ):
            index_name = expr.this.name if isinstance(expr.this, exp.Expression) else "index"
            return [
                self.make_violation(
                    statement,
                    message=(
                        f"CREATE INDEX '{index_name}' without CONCURRENTLY acquires a "
                        "SHARE lock that blocks writes."
                    ),
                    suggestion="Use CREATE INDEX CONCURRENTLY to build the index online.",
                )
            ]
        if (
            isinstance(expr, exp.Drop)
            and str(expr.args.get("kind", "")).upper() == "INDEX"
            and not expr.args.get("concurrently")
        ):
            tables = expr.args.get("tables") or []
            index_name = tables[0].sql() if tables else "index"
            return [
                self.make_violation(
                    statement,
                    message=(
                        f"DROP INDEX '{index_name}' without CONCURRENTLY acquires an "
                        "ACCESS EXCLUSIVE lock."
                    ),
                    suggestion="Use DROP INDEX CONCURRENTLY to drop the index online.",
                )
            ]
        return []


@registry.register
class AddNotNullWithoutDefaultRule(BaseRule):
    """MG002: ALTER TABLE ... ADD COLUMN ... NOT NULL without DEFAULT."""

    rule_id = "MG002"
    name = "add-not-null-without-default"
    severity = Severity.ERROR
    description = "Adding a NOT NULL column without a DEFAULT fails on non-empty tables."

    def check(self, statement: ParsedStatement) -> list[Violation]:
        expr = statement.expression
        violations: list[Violation] = []
        for action in _alter_table_actions(expr):
            if not isinstance(action, exp.ColumnDef):
                continue
            constraints = action.args.get("constraints") or []
            has_not_null = any(
                isinstance(c.kind, exp.NotNullColumnConstraint)
                and not c.kind.args.get("allow_null")
                for c in constraints
                if isinstance(c, exp.ColumnConstraint)
            )
            has_default = any(
                isinstance(c.kind, exp.DefaultColumnConstraint)
                for c in constraints
                if isinstance(c, exp.ColumnConstraint)
            )
            if has_not_null and not has_default:
                col_name = action.this.name if isinstance(action.this, exp.Expression) else "column"
                violations.append(
                    self.make_violation(
                        statement,
                        message=(
                            f"ADD COLUMN '{col_name}' with NOT NULL and no DEFAULT on "
                            f"'{_table_label(expr)}' can fail or rewrite the table."
                        ),
                        suggestion=(
                            "Add the column as nullable first, backfill values in batches, "
                            "then add a CHECK (... IS NOT NULL) NOT VALID constraint and "
                            "validate it."
                        ),
                    )
                )
        return violations


@registry.register
class AlterColumnTypeRule(BaseRule):
    """MG003: ALTER TABLE ... ALTER COLUMN ... TYPE (or MySQL MODIFY/CHANGE)."""

    rule_id = "MG003"
    name = "alter-column-type"
    severity = Severity.ERROR
    description = "Changing a column type triggers a full table rewrite under an exclusive lock."

    def check(self, statement: ParsedStatement) -> list[Violation]:
        expr = statement.expression
        violations: list[Violation] = []
        for action in _alter_table_actions(expr):
            if isinstance(action, exp.AlterColumn) and action.args.get("dtype") is not None:
                col_name = action.this.name if isinstance(action.this, exp.Expression) else "column"
                violations.append(
                    self.make_violation(
                        statement,
                        message=(
                            f"ALTER COLUMN '{col_name}' TYPE on '{_table_label(expr)}' "
                            "triggers a full table rewrite and ACCESS EXCLUSIVE lock."
                        ),
                        suggestion=(
                            "Use expand-and-contract: add a new column with the target type, "
                            "dual-write, backfill existing rows, and swap columns."
                        ),
                    )
                )
            elif isinstance(action, exp.ModifyColumn):
                col_def = action.this
                col_name = (
                    col_def.this.name
                    if isinstance(col_def, exp.ColumnDef)
                    and isinstance(col_def.this, exp.Expression)
                    else "column"
                )
                violations.append(
                    self.make_violation(
                        statement,
                        message=(
                            f"Modifying column '{col_name}' type on '{_table_label(expr)}' "
                            "can rebuild the table and block concurrent writes."
                        ),
                        suggestion=(
                            "Use expand-and-contract: add a new column with the target type, "
                            "dual-write, backfill existing rows, and swap columns."
                        ),
                    )
                )
        return violations


@registry.register
class AddConstraintWithoutNotValidRule(BaseRule):
    """MG004: ALTER TABLE ... ADD CONSTRAINT (FK or CHECK) without NOT VALID."""

    rule_id = "MG004"
    name = "add-constraint-without-not-valid"
    severity = Severity.WARNING
    description = "Adding a FOREIGN KEY or CHECK constraint without NOT VALID scans the table."

    def check(self, statement: ParsedStatement) -> list[Violation]:
        expr = statement.expression
        if not isinstance(expr, exp.Alter):
            return []

        alter_not_valid = bool(expr.args.get("not_valid"))
        violations: list[Violation] = []
        for action in _alter_table_actions(expr):
            if not isinstance(action, exp.AddConstraint):
                continue
            if alter_not_valid or action.args.get("not_valid"):
                continue

            constraint_kind = self._constraint_kind(action)
            if constraint_kind is None:
                continue

            violations.append(
                self.make_violation(
                    statement,
                    message=(
                        f"ADD CONSTRAINT ({constraint_kind}) on '{_table_label(expr)}' "
                        "without NOT VALID validates all existing rows under a table lock."
                    ),
                    suggestion=(
                        "Add the constraint with NOT VALID first, then run "
                        "ALTER TABLE ... VALIDATE CONSTRAINT in a separate statement."
                    ),
                )
            )
        return violations

    @staticmethod
    def _constraint_kind(action: exp.AddConstraint) -> str | None:
        """Identify FOREIGN KEY or CHECK inside an AddConstraint node."""
        for node in action.walk():
            if isinstance(node, exp.ForeignKey):
                return "FOREIGN KEY"
            if isinstance(node, (exp.Check, exp.CheckColumnConstraint)):
                return "CHECK"
        return None


@registry.register
class DestructiveDropRule(BaseRule):
    """MG005: Destructive DROP TABLE or DROP COLUMN statement."""

    rule_id = "MG005"
    name = "destructive-drop"
    severity = Severity.WARNING
    description = "Dropping a table or column can break running application instances."

    def check(self, statement: ParsedStatement) -> list[Violation]:
        expr = statement.expression
        if isinstance(expr, exp.Drop) and str(expr.args.get("kind", "")).upper() == "TABLE":
            tables = expr.args.get("tables") or []
            target = ", ".join(t.sql() for t in tables) if tables else "table"
            return [
                self.make_violation(
                    statement,
                    message=f"Destructive DROP TABLE on '{target}'.",
                    suggestion=(
                        "Ensure application code no longer reads or writes this table "
                        "before dropping it."
                    ),
                )
            ]

        violations: list[Violation] = []
        for action in _alter_table_actions(expr):
            if (
                isinstance(action, exp.Drop)
                and str(action.args.get("kind", "")).upper() == "COLUMN"
            ):
                cols = action.args.get("tables") or []
                col_name = ", ".join(c.sql() for c in cols) if cols else "column"
                violations.append(
                    self.make_violation(
                        statement,
                        message=(
                            f"Destructive DROP COLUMN '{col_name}' on "
                            f"'{_table_label(expr)}'."
                        ),
                        suggestion=(
                            "Decouple application code from this column and deploy the "
                            "change before dropping it."
                        ),
                    )
                )
        return violations


@registry.register
class RenameObjectRule(BaseRule):
    """MG006: RENAME TABLE or RENAME COLUMN breaks rolling deployments."""

    rule_id = "MG006"
    name = "rename-table-or-column"
    severity = Severity.WARNING
    description = "Renaming a table or column breaks older app instances during rolling deploys."

    def check(self, statement: ParsedStatement) -> list[Violation]:
        expr = statement.expression
        if isinstance(expr, exp.Command) and str(expr.this).upper() == "RENAME":
            detail = expr.expression.name if isinstance(expr.expression, exp.Expression) else ""
            if detail.strip().upper().startswith("TABLE"):
                return [
                    self.make_violation(
                        statement,
                        message="RENAME TABLE breaks running app instances during rolling deploys.",
                        suggestion=(
                            "Use expand-and-contract: create the new table or view, "
                            "dual-write, migrate reads, then retire the old table."
                        ),
                    )
                ]

        violations: list[Violation] = []
        for action in _alter_table_actions(expr):
            if isinstance(action, exp.RenameColumn):
                old_col = action.this.sql() if isinstance(action.this, exp.Expression) else "column"
                new_col = (
                    action.args["to"].sql()
                    if isinstance(action.args.get("to"), exp.Expression)
                    else "new_column"
                )
                violations.append(
                    self.make_violation(
                        statement,
                        message=(
                            f"RENAME COLUMN '{old_col}' to '{new_col}' on "
                            f"'{_table_label(expr)}' breaks running app instances."
                        ),
                        suggestion=(
                            "Use expand-and-contract: add the new column, dual-write, "
                            "backfill, switch reads, then drop the old column."
                        ),
                    )
                )
            elif isinstance(action, exp.ModifyColumn) and action.args.get("rename_from"):
                old_col = action.args["rename_from"].sql()
                violations.append(
                    self.make_violation(
                        statement,
                        message=(
                            f"Renaming column '{old_col}' on '{_table_label(expr)}' "
                            "breaks running app instances."
                        ),
                        suggestion=(
                            "Use expand-and-contract: add the new column, dual-write, "
                            "backfill, switch reads, then drop the old column."
                        ),
                    )
                )
            elif isinstance(action, exp.AlterRename):
                new_table = (
                    action.this.sql() if isinstance(action.this, exp.Expression) else "table"
                )
                violations.append(
                    self.make_violation(
                        statement,
                        message=(
                            f"RENAME TABLE '{_table_label(expr)}' to '{new_table}' "
                            "breaks running app instances during rolling deploys."
                        ),
                        suggestion=(
                            "Use expand-and-contract instead of renaming tables in place."
                        ),
                    )
                )
        return violations


@registry.register
class ExplicitLockTableRule(BaseRule):
    """MG007: Explicit LOCK TABLE statement."""

    rule_id = "MG007"
    name = "explicit-lock-table"
    severity = Severity.ERROR
    description = "Explicit LOCK TABLE statements block concurrent traffic and risk deadlocks."

    def check(self, statement: ParsedStatement) -> list[Violation]:
        expr = statement.expression
        if isinstance(expr, exp.Command):
            cmd = str(expr.this).strip().upper()
            rest = (
                expr.expression.name.strip().upper()
                if isinstance(expr.expression, exp.Expression)
                else ""
            )
            if cmd == "LOCK TABLES" or (cmd == "LOCK" and rest.startswith("TABLE")):
                return [
                    self.make_violation(
                        statement,
                        message="Explicit LOCK TABLE statement blocks concurrent queries.",
                        suggestion=(
                            "Remove explicit LOCK TABLE statements and use lock_timeout "
                            "with online DDL patterns instead."
                        ),
                    )
                ]
        return []


@registry.register
class VolatileDefaultOrSerialRule(BaseRule):
    """MG008: ADD COLUMN with volatile DEFAULT or SERIAL on existing table."""

    rule_id = "MG008"
    name = "volatile-default-or-serial"
    severity = Severity.WARNING
    description = "Adding a column with a volatile DEFAULT or SERIAL rewrites existing rows."

    def check(self, statement: ParsedStatement) -> list[Violation]:
        expr = statement.expression
        violations: list[Violation] = []
        for action in _alter_table_actions(expr):
            if not isinstance(action, exp.ColumnDef):
                continue

            col_name = action.this.name if isinstance(action.this, exp.Expression) else "column"
            dtype = action.args.get("kind")
            if isinstance(dtype, exp.DataType) and dtype.this.name.upper() in _SERIAL_TYPES:
                violations.append(
                    self.make_violation(
                        statement,
                        message=(
                            f"ADD COLUMN '{col_name}' with type {dtype.this.name.upper()} on "
                            f"'{_table_label(expr)}' rewrites the existing table."
                        ),
                        suggestion=(
                            "Add a nullable integer column, populate values in batches, "
                            "then attach a sequence or identity constraint."
                        ),
                    )
                )
                continue

            constraints = action.args.get("constraints") or []
            for constraint in constraints:
                if not isinstance(constraint, exp.ColumnConstraint):
                    continue
                if isinstance(constraint.kind, exp.DefaultColumnConstraint):
                    default_expr = constraint.kind.this
                    if isinstance(default_expr, exp.Expression):
                        volatile_name = _is_volatile_default(default_expr)
                        if volatile_name is not None:
                            violations.append(
                                self.make_violation(
                                    statement,
                                    message=(
                                        f"ADD COLUMN '{col_name}' on '{_table_label(expr)}' "
                                        f"uses volatile default '{volatile_name}', forcing a "
                                        "full table rewrite."
                                    ),
                                    suggestion=(
                                        "Add the column as nullable without the volatile default, "
                                        "backfill existing rows in batches, then set the default."
                                    ),
                                )
                            )
                            break
        return violations
