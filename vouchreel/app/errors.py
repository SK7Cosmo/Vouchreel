"""Structured application errors for the GUI service layer.

Errors carry a stable machine-readable ``code``, a user-safe ``message`` and
an HTTP ``status``. Engine exceptions are translated at the service boundary
so the frontend can render actionable messages without seeing tracebacks or
secrets.
"""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    """Base class for expected, user-facing application errors."""

    default_code = "app_error"
    default_status = 400

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        status: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = str(message)
        self.code = code or self.default_code
        self.status = status if status is not None else self.default_status
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "details": self.details,
        }


class ValidationError(AppError):
    """Input failed validation before reaching the engine."""

    default_code = "validation_error"
    default_status = 400


class NotFoundError(AppError):
    """A requested project, job or resource does not exist."""

    default_code = "not_found"
    default_status = 404


class ConflictError(AppError):
    """The requested operation conflicts with existing state."""

    default_code = "conflict"
    default_status = 409


class AuthenticationError(AppError):
    """The request did not present a valid application token."""

    default_code = "unauthorized"
    default_status = 401


class ForbiddenError(AppError):
    """The request was rejected by the local security policy."""

    default_code = "forbidden"
    default_status = 403
