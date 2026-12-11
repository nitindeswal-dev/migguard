"""Command-line interface for migguard."""

from __future__ import annotations

from enum import Enum
from pathlib import Path
from typing import Annotated

import typer

from migguard import __version__
from migguard.config import FailOn, load_config
from migguard.extractors import extract_alembic_file
from migguard.formatters import OutputFormat, format_violations
from migguard.models import ParsedStatement, Severity
from migguard.parser import parse_file
from migguard.rules import registry


class DialectOption(str, Enum):
    """Supported SQL dialects for CLI input."""

    POSTGRES = "postgres"
    MYSQL = "mysql"


app = typer.Typer(
    name="migguard",
    help="Catch zero-downtime database migration hazards before they hit production.",
    no_args_is_help=True,
    add_completion=False,
)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"migguard {__version__}")
        raise typer.Exit(code=0)


@app.callback()
def main(
    version: Annotated[
        bool | None,
        typer.Option(
            "--version",
            "-V",
            callback=_version_callback,
            is_eager=True,
            help="Show the migguard version and exit.",
        ),
    ] = None,
) -> None:
    """Zero-downtime database migration static analyzer."""


_SKIP_PYTHON_FILENAMES: frozenset[str] = frozenset({"__init__.py", "env.py"})


def _collect_migration_files(paths: list[Path]) -> list[Path]:
    """Expand files and directories into a sorted list of .sql and Alembic .py files."""
    collected: list[Path] = []
    seen: set[Path] = set()
    cwd = Path.cwd()

    for raw_path in paths:
        if not raw_path.exists():
            typer.echo(f"Error: path does not exist: {raw_path}", err=True)
            raise typer.Exit(code=2)

        if raw_path.is_dir():
            sql_files = [p for p in raw_path.rglob("*.sql") if p.is_file()]
            py_files = [
                p
                for p in raw_path.rglob("*.py")
                if p.is_file() and p.name not in _SKIP_PYTHON_FILENAMES
            ]
            candidates = sorted([*sql_files, *py_files])
        else:
            candidates = [raw_path]

        for candidate in candidates:
            resolved = candidate.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            try:
                display_path = resolved.relative_to(cwd.resolve())
            except ValueError:
                display_path = candidate
            collected.append(display_path)

    return sorted(collected, key=lambda p: p.as_posix())


def _parse_ignore_option(ignore: str | None) -> set[str]:
    """Parse a comma-separated list of rule IDs to ignore."""
    if not ignore:
        return set()
    return {part.strip().upper() for part in ignore.split(",") if part.strip()}


@app.command()
def check(
    paths: Annotated[
        list[Path],
        typer.Argument(
            help="One or more SQL/Alembic Python files or directories to analyze.",
        ),
    ],
    dialect: Annotated[
        DialectOption | None,
        typer.Option("--dialect", "-d", help="SQL dialect to parse [default: postgres]."),
    ] = None,
    output_format: Annotated[
        OutputFormat | None,
        typer.Option("--format", "-f", help="Output format [default: text]."),
    ] = None,
    ignore: Annotated[
        str | None,
        typer.Option(
            "--ignore",
            "-i",
            help="Comma-separated rule IDs to ignore (e.g., MG005,MG006).",
        ),
    ] = None,
    fail_on: Annotated[
        FailOn | None,
        typer.Option(
            "--fail-on",
            help="Minimum severity to exit non-zero (error or warning) [default: warning].",
        ),
    ] = None,
    config: Annotated[
        Path | None,
        typer.Option(
            "--config",
            "-c",
            help="Path to .migguard.yml or pyproject.toml config file.",
        ),
    ] = None,
) -> None:
    """Check SQL and Alembic Python migration files for zero-downtime hazards."""
    try:
        resolved_cfg = load_config(config_path=config)
    except ValueError as exc:
        typer.echo(f"Error: {exc}", err=True)
        raise typer.Exit(code=2) from exc

    effective_dialect = dialect.value if dialect is not None else resolved_cfg.dialect
    effective_format = output_format if output_format is not None else resolved_cfg.output_format
    effective_ignore = (
        _parse_ignore_option(ignore) if ignore is not None else set(resolved_cfg.ignore)
    )
    effective_fail_on = fail_on if fail_on is not None else resolved_cfg.fail_on

    migration_files = _collect_migration_files(paths)
    if not migration_files:
        typer.echo("No migration files (.sql or .py) found in the specified path(s).", err=True)
        raise typer.Exit(code=0)

    statements: list[ParsedStatement] = []
    for migration_file in migration_files:
        if migration_file.suffix.lower() == ".py":
            statements.extend(extract_alembic_file(migration_file, dialect=effective_dialect))
        else:
            statements.extend(parse_file(migration_file, dialect=effective_dialect))

    violations = registry.run(statements, ignore=effective_ignore)
    active_rules = registry.get_rules(ignore=effective_ignore, dialect=effective_dialect)
    rendered = format_violations(
        output_format=effective_format,
        violations=violations,
        files_scanned=len(migration_files),
        rules=active_rules,
    )
    typer.echo(rendered)

    has_errors = any(v.severity == Severity.ERROR for v in violations)
    should_fail = has_errors if effective_fail_on == FailOn.ERROR else bool(violations)
    if should_fail:
        raise typer.Exit(code=1)
