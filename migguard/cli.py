"""Command-line interface for migguard."""

from __future__ import annotations

from enum import Enum
from pathlib import Path
from typing import Annotated

import typer

from migguard import __version__
from migguard.formatters import OutputFormat, format_violations
from migguard.models import ParsedStatement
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


def _collect_sql_files(paths: list[Path]) -> list[Path]:
    """Expand files and directories into a sorted, deduplicated list of .sql files."""
    collected: list[Path] = []
    seen: set[Path] = set()
    cwd = Path.cwd()

    for raw_path in paths:
        if not raw_path.exists():
            typer.echo(f"Error: path does not exist: {raw_path}", err=True)
            raise typer.Exit(code=2)

        candidates = (
            sorted(p for p in raw_path.rglob("*.sql") if p.is_file())
            if raw_path.is_dir()
            else [raw_path]
        )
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
        typer.Argument(help="One or more SQL files or directories to analyze."),
    ],
    dialect: Annotated[
        DialectOption,
        typer.Option("--dialect", "-d", help="SQL dialect to parse."),
    ] = DialectOption.POSTGRES,
    output_format: Annotated[
        OutputFormat,
        typer.Option("--format", "-f", help="Output format."),
    ] = OutputFormat.TEXT,
    ignore: Annotated[
        str | None,
        typer.Option(
            "--ignore",
            "-i",
            help="Comma-separated rule IDs to ignore (e.g., MG005,MG006).",
        ),
    ] = None,
) -> None:
    """Check SQL migration files for zero-downtime hazards."""
    sql_files = _collect_sql_files(paths)
    if not sql_files:
        typer.echo("No .sql files found in the specified path(s).", err=True)
        raise typer.Exit(code=0)

    ignored_rules = _parse_ignore_option(ignore)
    statements: list[ParsedStatement] = []
    for sql_file in sql_files:
        statements.extend(parse_file(sql_file, dialect=dialect.value))

    violations = registry.run(statements, ignore=ignored_rules)
    active_rules = registry.get_rules(ignore=ignored_rules, dialect=dialect.value)
    rendered = format_violations(
        output_format=output_format,
        violations=violations,
        files_scanned=len(sql_files),
        rules=active_rules,
    )
    typer.echo(rendered)

    if violations:
        raise typer.Exit(code=1)
