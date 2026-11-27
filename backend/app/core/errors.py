"""Error taxonomy + API error model (Decision D16)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: dict[str, Any] | None = None


class AppError(Exception):
    """Base application error → mapped to a consistent HTTP response."""

    code: str = "APP_ERROR"
    http_status: int = 400

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details

    def to_model(self) -> ErrorDetail:
        return ErrorDetail(code=self.code, message=self.message, details=self.details)


class ValidationError(AppError):
    code = "VALIDATION_ERROR"
    http_status = 422


class DuplicateDeployment(ValidationError):
    """An account runs one deployment per instrument. Still a 422; the code lets a screen link
    to the existing deployment (its id is in details)."""

    code = "DUPLICATE_DEPLOYMENT"


class NotFoundError(AppError):
    code = "NOT_FOUND"
    http_status = 404


class AuthError(AppError):
    code = "AUTH_ERROR"
    http_status = 401


class Forbidden(AppError):
    """Signed in, but this action belongs to the server owner."""

    code = "FORBIDDEN"
    http_status = 403


class RiskRejected(AppError):
    code = "RISK_REJECTED"
    http_status = 409


class StaleData(AppError):
    code = "STALE_DATA"
    http_status = 409


class DuplicateOrder(AppError):
    code = "DUPLICATE_ORDER"
    http_status = 409
