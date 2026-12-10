"""Output formatters (text, JSON, SARIF v2.1.0) for migguard results."""

from __future__ import annotations

import json
from collections.abc import Sequence
from enum import Enum

from migguard import __version__
from migguard.models import Severity, Violation
from migguard.rules.base import BaseRule

_SARIF_SCHEMA = (
    "https://raw.githubusercontent.com/oasis-tcs/sarif-spec/main/"
    "sarif-2.1/schema/sarif-schema-2.1.0.json"
)
_REPO_URL = "https://github.com/nitindeswal-dev/migguard"


class OutputFormat(str, Enum):
    """Supported CLI output formats."""

    TEXT = "text"
    JSON = "json"
    SARIF = "sarif"


def _sarif_level(severity: Severity) -> str:
    """Map migguard Severity to a SARIF level string."""
    return "error" if severity == Severity.ERROR else "warning"


def format_text(violations: Sequence[Violation], files_scanned: int) -> str:
    """Render violations as human-readable terminal text."""
    if not violations:
        return f"No migration hazards found across {files_scanned} file(s)."

    lines: list[str] = []
    errors = 0
    warnings = 0
    for v in violations:
        if v.severity == Severity.ERROR:
            errors += 1
        else:
            warnings += 1
        lines.append(f"{v.file_path}:{v.line}: [{v.severity.value}] {v.rule_id}: {v.message}")
        lines.append(f"  Suggestion: {v.suggestion}")

    lines.append("")
    lines.append(
        f"Found {errors} error(s), {warnings} warning(s) across {files_scanned} file(s)."
    )
    return "\n".join(lines)


def format_json(violations: Sequence[Violation], files_scanned: int) -> str:
    """Render violations as pretty-printed JSON."""
    errors = sum(1 for v in violations if v.severity == Severity.ERROR)
    warnings = sum(1 for v in violations if v.severity == Severity.WARNING)
    payload = {
        "version": __version__,
        "summary": {
            "files_scanned": files_scanned,
            "total": len(violations),
            "errors": errors,
            "warnings": warnings,
        },
        "violations": [
            {
                "rule_id": v.rule_id,
                "severity": v.severity.value,
                "file_path": v.file_path,
                "line": v.line,
                "message": v.message,
                "suggestion": v.suggestion,
            }
            for v in violations
        ],
    }
    return json.dumps(payload, indent=2)


def format_sarif(
    violations: Sequence[Violation],
    rules: Sequence[BaseRule],
) -> str:
    """Render violations as SARIF v2.1.0 JSON for GitHub Code Scanning."""
    driver_rules = [
        {
            "id": rule.rule_id,
            "name": rule.name,
            "shortDescription": {"text": rule.description},
            "defaultConfiguration": {"level": _sarif_level(rule.severity)},
            "helpUri": f"{_REPO_URL}#{rule.rule_id.lower()}",
        }
        for rule in rules
    ]

    results = [
        {
            "ruleId": v.rule_id,
            "level": _sarif_level(v.severity),
            "message": {"text": f"{v.message} Suggestion: {v.suggestion}"},
            "locations": [
                {
                    "physicalLocation": {
                        "artifactLocation": {
                            "uri": v.file_path,
                            "uriBaseId": "%SRCROOT%",
                        },
                        "region": {"startLine": max(1, v.line)},
                    }
                }
            ],
        }
        for v in violations
    ]

    sarif_doc = {
        "$schema": _SARIF_SCHEMA,
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "migguard",
                        "version": __version__,
                        "informationUri": _REPO_URL,
                        "rules": driver_rules,
                    }
                },
                "results": results,
            }
        ],
    }
    return json.dumps(sarif_doc, indent=2)


def format_violations(
    output_format: OutputFormat,
    violations: Sequence[Violation],
    files_scanned: int,
    rules: Sequence[BaseRule],
) -> str:
    """Dispatch violation formatting to the requested output format."""
    if output_format == OutputFormat.TEXT:
        return format_text(violations, files_scanned=files_scanned)
    if output_format == OutputFormat.JSON:
        return format_json(violations, files_scanned=files_scanned)
    if output_format == OutputFormat.SARIF:
        return format_sarif(violations, rules=rules)
    raise ValueError(f"Unsupported output format: {output_format}")
