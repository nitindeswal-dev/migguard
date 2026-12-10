"""Core data models for migguard static analysis."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from sqlglot import exp


class Severity(str, Enum):
    """Severity level for a migration rule violation."""

    ERROR = "ERROR"
    WARNING = "WARNING"


@dataclass(frozen=True)
class ParsedStatement:
    """A single SQL statement parsed into a sqlglot AST with source metadata."""

    expression: exp.Expression
    raw_sql: str
    file_path: str
    line: int
    dialect: str


@dataclass(frozen=True)
class Violation:
    """A detected zero-downtime migration hazard."""

    rule_id: str
    severity: Severity
    file_path: str
    line: int
    message: str
    suggestion: str
