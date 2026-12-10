"""Abstract rule interface and rule registry for migguard."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable, Sequence

from migguard.models import ParsedStatement, Severity, Violation


class BaseRule(ABC):
    """Base class for all migguard static analysis rules."""

    rule_id: str = ""
    name: str = ""
    severity: Severity = Severity.ERROR
    description: str = ""
    dialects: tuple[str, ...] = ("postgres", "mysql")

    def supports_dialect(self, dialect: str) -> bool:
        """Return True if this rule applies to the given SQL dialect."""
        return dialect.lower() in self.dialects

    def make_violation(
        self,
        statement: ParsedStatement,
        message: str,
        suggestion: str,
    ) -> Violation:
        """Build a Violation bound to the current rule and statement location."""
        return Violation(
            rule_id=self.rule_id,
            severity=self.severity,
            file_path=statement.file_path,
            line=statement.line,
            message=message,
            suggestion=suggestion,
        )

    @abstractmethod
    def check(self, statement: ParsedStatement) -> list[Violation]:
        """Inspect a parsed SQL statement and return any violations found."""


class RuleRegistry:
    """Registry that stores rule classes and executes them against statements."""

    def __init__(self) -> None:
        self._rules: dict[str, type[BaseRule]] = {}

    def register(self, rule_cls: type[BaseRule]) -> type[BaseRule]:
        """Register a BaseRule subclass by its rule_id."""
        if not rule_cls.rule_id:
            raise ValueError(f"Rule class {rule_cls.__name__} must define a non-empty rule_id.")
        self._rules[rule_cls.rule_id.upper()] = rule_cls
        return rule_cls

    def all_rules(self) -> list[BaseRule]:
        """Instantiate and return all registered rules sorted by rule_id."""
        return [self._rules[rule_id]() for rule_id in sorted(self._rules)]

    def get_rules(
        self,
        ignore: Iterable[str] | None = None,
        dialect: str | None = None,
    ) -> list[BaseRule]:
        """Return active rule instances filtered by ignored IDs and dialect."""
        ignored = {item.strip().upper() for item in (ignore or ()) if item.strip()}
        rules: list[BaseRule] = []
        for rule in self.all_rules():
            if rule.rule_id.upper() in ignored:
                continue
            if dialect is not None and not rule.supports_dialect(dialect):
                continue
            rules.append(rule)
        return rules

    def run(
        self,
        statements: Sequence[ParsedStatement],
        ignore: Iterable[str] | None = None,
    ) -> list[Violation]:
        """Run all applicable rules over parsed statements and return sorted violations."""
        ignored = {item.strip().upper() for item in (ignore or ()) if item.strip()}
        all_rules = [rule for rule in self.all_rules() if rule.rule_id.upper() not in ignored]

        violations: list[Violation] = []
        for statement in statements:
            for rule in all_rules:
                if rule.supports_dialect(statement.dialect):
                    violations.extend(rule.check(statement))

        violations.sort(key=lambda v: (v.file_path, v.line, v.rule_id))
        return violations


registry = RuleRegistry()
