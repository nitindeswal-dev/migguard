"""Configuration loader for migguard (.migguard.yml and pyproject.toml)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

import yaml

try:
    import tomllib
except ImportError:  # pragma: no cover - Python 3.10 fallback
    import tomli as tomllib  # type: ignore[no-redef]

from migguard.formatters import OutputFormat
from migguard.parser import SUPPORTED_DIALECTS


class FailOn(str, Enum):
    """Minimum violation severity that causes a non-zero exit code."""

    ERROR = "error"
    WARNING = "warning"


@dataclass(frozen=True)
class MigguardConfig:
    """Resolved configuration settings for migguard."""

    dialect: str = "postgres"
    ignore: frozenset[str] = field(default_factory=frozenset)
    fail_on: FailOn = FailOn.WARNING
    output_format: OutputFormat = OutputFormat.TEXT


def _parse_ignore(raw: Any, source: Path) -> frozenset[str]:
    if raw is None:
        return frozenset()
    if isinstance(raw, str):
        return frozenset(part.strip().upper() for part in raw.split(",") if part.strip())
    if isinstance(raw, list) and all(isinstance(item, str) for item in raw):
        return frozenset(item.strip().upper() for item in raw if item.strip())
    raise ValueError(f"Invalid 'ignore' value in {source}: expected a list of rule IDs or string.")


def _parse_config_mapping(data: dict[str, Any], source: Path) -> MigguardConfig:
    """Validate raw config mapping and return a MigguardConfig instance."""
    raw_dialect = data.get("dialect", "postgres")
    if not isinstance(raw_dialect, str) or raw_dialect.strip().lower() not in SUPPORTED_DIALECTS:
        supported = ", ".join(sorted(SUPPORTED_DIALECTS))
        raise ValueError(
            f"Invalid 'dialect' in {source}: '{raw_dialect}'. Choose from: {supported}."
        )

    raw_fail_on = data.get("fail_on", data.get("fail-on", FailOn.WARNING.value))
    try:
        fail_on = FailOn(str(raw_fail_on).strip().lower())
    except ValueError as exc:
        raise ValueError(
            f"Invalid 'fail_on' in {source}: '{raw_fail_on}'. Choose 'error' or 'warning'."
        ) from exc

    raw_format = data.get("format", OutputFormat.TEXT.value)
    try:
        output_format = OutputFormat(str(raw_format).strip().lower())
    except ValueError as exc:
        raise ValueError(
            f"Invalid 'format' in {source}: '{raw_format}'. Choose 'text', 'json', or 'sarif'."
        ) from exc

    ignore = _parse_ignore(data.get("ignore"), source)
    return MigguardConfig(
        dialect=raw_dialect.strip().lower(),
        ignore=ignore,
        fail_on=fail_on,
        output_format=output_format,
    )


def _read_yaml_config(path: Path) -> MigguardConfig:
    try:
        parsed = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ValueError(f"Failed to parse YAML config {path}: {exc}") from exc
    if parsed is None:
        return MigguardConfig()
    if not isinstance(parsed, dict):
        raise ValueError(f"Invalid config in {path}: expected a YAML mapping.")
    return _parse_config_mapping(parsed, path)


def _read_pyproject_config(path: Path) -> MigguardConfig | None:
    try:
        parsed = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"Failed to parse TOML config {path}: {exc}") from exc
    tool_section = parsed.get("tool")
    if not isinstance(tool_section, dict) or "migguard" not in tool_section:
        return None
    migguard_section = tool_section["migguard"]
    if not isinstance(migguard_section, dict):
        raise ValueError(f"Invalid [tool.migguard] section in {path}: expected a table.")
    return _parse_config_mapping(migguard_section, path)


def load_config(
    config_path: Path | None = None,
    start_dir: Path | None = None,
) -> MigguardConfig:
    """Load migguard config from an explicit path, .migguard.yml, or pyproject.toml.

    When config_path is omitted, walks upward from start_dir (or CWD), preferring
    .migguard.yml / .migguard.yaml over [tool.migguard] in pyproject.toml.
    """
    if config_path is not None:
        if not config_path.exists():
            raise ValueError(f"Config file does not exist: {config_path}")
        if config_path.name == "pyproject.toml":
            cfg = _read_pyproject_config(config_path)
            if cfg is None:
                raise ValueError(f"Missing [tool.migguard] section in {config_path}")
            return cfg
        return _read_yaml_config(config_path)

    current = (start_dir or Path.cwd()).resolve()
    for directory in (current, *current.parents):
        for yaml_name in (".migguard.yml", ".migguard.yaml"):
            candidate = directory / yaml_name
            if candidate.is_file():
                return _read_yaml_config(candidate)

        pyproject = directory / "pyproject.toml"
        if pyproject.is_file():
            cfg = _read_pyproject_config(pyproject)
            if cfg is not None:
                return cfg

    return MigguardConfig()
