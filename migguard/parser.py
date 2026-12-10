"""SQL file parser backed by sqlglot ASTs."""

from __future__ import annotations

import logging
from pathlib import Path

import sqlglot
from sqlglot import Dialect, Token, TokenType
from sqlglot.errors import ParseError, TokenError

from migguard.models import ParsedStatement

SUPPORTED_DIALECTS: frozenset[str] = frozenset({"postgres", "mysql"})

# Suppress noisy sqlglot fallback warnings (e.g., LOCK TABLE parsed as Command).
logging.getLogger("sqlglot").setLevel(logging.ERROR)

_logger = logging.getLogger(__name__)


def _normalize_dialect(dialect: str) -> str:
    """Validate and normalize a SQL dialect name."""
    normalized = dialect.strip().lower()
    if normalized not in SUPPORTED_DIALECTS:
        supported = ", ".join(sorted(SUPPORTED_DIALECTS))
        raise ValueError(f"Unsupported dialect '{dialect}'. Choose from: {supported}.")
    return normalized


def _split_token_chunks(tokens: list[Token]) -> list[list[Token]]:
    """Split a flat token stream into per-statement token chunks on semicolons."""
    chunks: list[list[Token]] = []
    current: list[Token] = []
    for token in tokens:
        if token.token_type == TokenType.SEMICOLON:
            if current:
                chunks.append(current)
                current = []
        else:
            current.append(token)
    if current:
        chunks.append(current)
    return chunks


def parse_sql(
    sql: str,
    file_path: str = "<stdin>",
    dialect: str = "postgres",
) -> list[ParsedStatement]:
    """Parse raw SQL text into a list of ParsedStatement objects with line numbers.

    Syntax or tokenization errors are handled gracefully so valid statements in
    the same file can still be analyzed without crashing.
    """
    normalized_dialect = _normalize_dialect(dialect)
    if not sql.strip():
        return []

    dialect_obj = Dialect.get_or_raise(normalized_dialect)
    try:
        tokens = dialect_obj.tokenize(sql)
    except TokenError as exc:
        _logger.warning("Tokenization error in %s: %s", file_path, exc)
        return []

    statements: list[ParsedStatement] = []
    for chunk in _split_token_chunks(tokens):
        start_offset = chunk[0].start
        end_offset = chunk[-1].end + 1
        raw_stmt = sql[start_offset:end_offset].strip()
        if not raw_stmt:
            continue

        line = chunk[0].line
        try:
            parsed = sqlglot.parse(raw_stmt, read=normalized_dialect)
        except (ParseError, TokenError) as exc:
            _logger.warning("Skipping unparseable statement at %s:%d: %s", file_path, line, exc)
            continue

        for expr in parsed:
            if expr is None:
                continue
            statements.append(
                ParsedStatement(
                    expression=expr,
                    raw_sql=raw_stmt,
                    file_path=file_path,
                    line=line,
                    dialect=normalized_dialect,
                )
            )

    return statements


def parse_file(path: str | Path, dialect: str = "postgres") -> list[ParsedStatement]:
    """Read and parse a SQL file from disk."""
    file_path = Path(path)
    content = file_path.read_text(encoding="utf-8", errors="replace")
    return parse_sql(content, file_path=file_path.as_posix(), dialect=dialect)
