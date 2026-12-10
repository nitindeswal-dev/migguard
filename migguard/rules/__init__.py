"""Rule registry and built-in migguard rule definitions."""

from migguard.rules.base import BaseRule, RuleRegistry, registry
from migguard.rules.lock_hazards import (
    AddConstraintWithoutNotValidRule,
    AddNotNullWithoutDefaultRule,
    AlterColumnTypeRule,
    ConcurrentIndexRule,
    DestructiveDropRule,
    ExplicitLockTableRule,
    RenameObjectRule,
    VolatileDefaultOrSerialRule,
)

__all__ = [
    "AddConstraintWithoutNotValidRule",
    "AddNotNullWithoutDefaultRule",
    "AlterColumnTypeRule",
    "BaseRule",
    "ConcurrentIndexRule",
    "DestructiveDropRule",
    "ExplicitLockTableRule",
    "RenameObjectRule",
    "RuleRegistry",
    "VolatileDefaultOrSerialRule",
    "registry",
]
