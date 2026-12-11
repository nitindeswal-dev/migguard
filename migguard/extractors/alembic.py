"""Python AST extractor for Alembic migration scripts."""

from __future__ import annotations

import ast
import logging
from pathlib import Path

from migguard.models import ParsedStatement
from migguard.parser import parse_sql

_logger = logging.getLogger(__name__)


def _const_str(node: ast.AST | None) -> str | None:
    """Extract a constant string value from an AST node."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _const_bool(node: ast.AST | None) -> bool | None:
    """Extract a constant boolean value from an AST node."""
    if isinstance(node, ast.Constant) and isinstance(node.value, bool):
        return node.value
    return None


def _kwarg_map(call: ast.Call) -> dict[str, ast.AST]:
    """Build a mapping of keyword argument names to AST value nodes."""
    return {kw.arg: kw.value for kw in call.keywords if kw.arg is not None}


def _call_name(node: ast.AST) -> str | None:
    """Return dotted or simple function name for an ast.Call target."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parent = _call_name(node.value)
        return f"{parent}.{node.attr}" if parent else node.attr
    return None


def _extract_sa_text_sql(node: ast.AST | None) -> str | None:
    """Extract SQL from a string literal or sa.text('...') / text('...') call."""
    direct = _const_str(node)
    if direct is not None:
        return direct
    if isinstance(node, ast.Call):
        name = _call_name(node.func)
        if name in {"text", "sa.text", "sqlalchemy.text"} and node.args:
            return _const_str(node.args[0])
    return None


def _synth_statements(
    sql: str,
    file_path: str,
    line: int,
    dialect: str,
) -> list[ParsedStatement]:
    """Parse synthetic SQL into ParsedStatement(s) anchored to a Python source line."""
    parsed = parse_sql(sql, file_path=file_path, dialect=dialect)
    return [
        ParsedStatement(
            expression=stmt.expression,
            raw_sql=stmt.raw_sql,
            file_path=stmt.file_path,
            line=line + stmt.line - 1,
            dialect=stmt.dialect,
        )
        for stmt in parsed
    ]


def _arg_str(call: ast.Call, index: int, kw_name: str, default: str) -> str:
    """Read a string argument from positional index or keyword name."""
    kwargs = _kwarg_map(call)
    if kw_name in kwargs:
        val = _const_str(kwargs[kw_name])
        if val:
            return val
    if len(call.args) > index:
        val = _const_str(call.args[index])
        if val:
            return val
    return default


def _handle_execute(
    call: ast.Call,
    file_path: str,
    dialect: str,
) -> list[ParsedStatement]:
    kwargs = _kwarg_map(call)
    sql_node = kwargs.get("sql") or (call.args[0] if call.args else None)
    sql_text = _extract_sa_text_sql(sql_node)
    if not sql_text:
        return []
    return _synth_statements(sql_text, file_path=file_path, line=call.lineno, dialect=dialect)


def _handle_create_index(
    call: ast.Call,
    file_path: str,
    dialect: str,
) -> list[ParsedStatement]:
    kwargs = _kwarg_map(call)
    if _const_bool(kwargs.get("postgresql_concurrently")) is True:
        return []
    index_name = _arg_str(call, 0, "index_name", "idx_alembic")
    table_name = _arg_str(call, 1, "table_name", "target_table")
    sql = f"CREATE INDEX {index_name} ON {table_name} (id);"
    return _synth_statements(sql, file_path=file_path, line=call.lineno, dialect=dialect)


def _handle_drop_index(
    call: ast.Call,
    file_path: str,
    dialect: str,
) -> list[ParsedStatement]:
    kwargs = _kwarg_map(call)
    if _const_bool(kwargs.get("postgresql_concurrently")) is True:
        return []
    index_name = _arg_str(call, 0, "index_name", "idx_alembic")
    sql = f"DROP INDEX {index_name};"
    return _synth_statements(sql, file_path=file_path, line=call.lineno, dialect=dialect)


def _handle_drop_column(
    call: ast.Call,
    file_path: str,
    dialect: str,
) -> list[ParsedStatement]:
    table_name = _arg_str(call, 0, "table_name", "target_table")
    col_name = _arg_str(call, 1, "column_name", "target_column")
    sql = f"ALTER TABLE {table_name} DROP COLUMN {col_name};"
    return _synth_statements(sql, file_path=file_path, line=call.lineno, dialect=dialect)


def _handle_drop_table(
    call: ast.Call,
    file_path: str,
    dialect: str,
) -> list[ParsedStatement]:
    table_name = _arg_str(call, 0, "table_name", "target_table")
    sql = f"DROP TABLE {table_name};"
    return _synth_statements(sql, file_path=file_path, line=call.lineno, dialect=dialect)


def _handle_alter_column(
    call: ast.Call,
    file_path: str,
    dialect: str,
) -> list[ParsedStatement]:
    kwargs = _kwarg_map(call)
    if "type_" not in kwargs:
        return []
    table_name = _arg_str(call, 0, "table_name", "target_table")
    col_name = _arg_str(call, 1, "column_name", "target_column")
    sql = f"ALTER TABLE {table_name} ALTER COLUMN {col_name} TYPE TEXT;"
    return _synth_statements(sql, file_path=file_path, line=call.lineno, dialect=dialect)


def _handle_add_column(
    call: ast.Call,
    file_path: str,
    dialect: str,
) -> list[ParsedStatement]:
    kwargs = _kwarg_map(call)
    table_name = _arg_str(call, 0, "table_name", "target_table")
    col_node = kwargs.get("column") or (call.args[1] if len(call.args) > 1 else None)
    if not isinstance(col_node, ast.Call):
        return []
    col_func = _call_name(col_node.func)
    if col_func not in {"Column", "sa.Column", "sqlalchemy.Column"}:
        return []

    col_kwargs = _kwarg_map(col_node)
    col_name = _arg_str(col_node, 0, "name", "new_column")
    nullable = _const_bool(col_kwargs.get("nullable"))
    server_default_node = col_kwargs.get("server_default")

    clauses = ["TEXT"]
    if nullable is False:
        clauses.append("NOT NULL")
    if server_default_node is not None:
        default_sql = _extract_sa_text_sql(server_default_node)
        if default_sql is not None:
            clauses.append(f"DEFAULT {default_sql}")
        else:
            clauses.append("DEFAULT 'value'")

    sql = f"ALTER TABLE {table_name} ADD COLUMN {col_name} {' '.join(clauses)};"
    return _synth_statements(sql, file_path=file_path, line=call.lineno, dialect=dialect)


def _handle_rename_table(
    call: ast.Call,
    file_path: str,
    dialect: str,
) -> list[ParsedStatement]:
    old_name = _arg_str(call, 0, "old_table_name", "old_table")
    new_name = _arg_str(call, 1, "new_table_name", "new_table")
    sql = f"ALTER TABLE {old_name} RENAME TO {new_name};"
    return _synth_statements(sql, file_path=file_path, line=call.lineno, dialect=dialect)


def _handle_create_constraint(
    call: ast.Call,
    file_path: str,
    dialect: str,
    kind: str,
) -> list[ParsedStatement]:
    kwargs = _kwarg_map(call)
    if _const_bool(kwargs.get("postgresql_not_valid")) is True:
        return []
    name = _arg_str(call, 0, "constraint_name", "ck_alembic")
    table_name = _arg_str(call, 1, "source_table" if kind == "FK" else "table_name", "target_table")
    if kind == "FK":
        sql = (
            f"ALTER TABLE {table_name} ADD CONSTRAINT {name} "
            "FOREIGN KEY (ref_id) REFERENCES ref_table (id);"
        )
    else:
        sql = f"ALTER TABLE {table_name} ADD CONSTRAINT {name} CHECK (id > 0);"
    return _synth_statements(sql, file_path=file_path, line=call.lineno, dialect=dialect)


_OP_HANDLERS = {
    "execute": _handle_execute,
    "create_index": _handle_create_index,
    "drop_index": _handle_drop_index,
    "drop_column": _handle_drop_column,
    "drop_table": _handle_drop_table,
    "alter_column": _handle_alter_column,
    "add_column": _handle_add_column,
    "rename_table": _handle_rename_table,
}


def _select_scan_roots(module: ast.Module) -> list[ast.AST]:
    """Prefer scanning upgrade() when present so downgrade() rollbacks are not flagged."""
    upgrade_funcs = [
        node
        for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "upgrade"
    ]
    return upgrade_funcs if upgrade_funcs else [module]


def extract_alembic_source(
    source: str,
    file_path: str = "<stdin>",
    dialect: str = "postgres",
) -> list[ParsedStatement]:
    """Extract SQL-equivalent ParsedStatements from an Alembic Python migration."""
    try:
        tree = ast.parse(source, filename=file_path)
    except SyntaxError as exc:
        _logger.warning("Syntax error in Python file %s:%s: %s", file_path, exc.lineno, exc.msg)
        return []

    statements: list[ParsedStatement] = []
    for root in _select_scan_roots(tree):
        for node in ast.walk(root):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if not (
                isinstance(func, ast.Attribute)
                and isinstance(func.value, ast.Name)
                and func.value.id == "op"
            ):
                continue

            op_name = func.attr
            if op_name in _OP_HANDLERS:
                statements.extend(_OP_HANDLERS[op_name](node, file_path, dialect))
            elif op_name == "create_foreign_key":
                statements.extend(_handle_create_constraint(node, file_path, dialect, "FK"))
            elif op_name == "create_check_constraint":
                statements.extend(_handle_create_constraint(node, file_path, dialect, "CHECK"))

    statements.sort(key=lambda s: s.line)
    return statements


def extract_alembic_file(path: str | Path, dialect: str = "postgres") -> list[ParsedStatement]:
    """Read and extract statements from an Alembic Python migration file."""
    file_path = Path(path)
    content = file_path.read_text(encoding="utf-8", errors="replace")
    return extract_alembic_source(content, file_path=file_path.as_posix(), dialect=dialect)
