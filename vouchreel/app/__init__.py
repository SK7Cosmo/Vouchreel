"""Vouchreel desktop application service layer.

This package hosts the GUI-facing application boundary: structured errors,
a lightweight job model, safe project persistence, the local authenticated
API and the desktop shell. It wraps the existing engine; it does not replace
or modify it.
"""

from __future__ import annotations

from .errors import AppError, ConflictError, NotFoundError, ValidationError

__all__ = [
    "AppError",
    "ConflictError",
    "NotFoundError",
    "ValidationError",
]
