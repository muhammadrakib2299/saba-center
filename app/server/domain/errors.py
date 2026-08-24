"""One error type, one wire format, three audiences.

Services raise :class:`AppError`; the API layer turns it into RFC 9457 problem+json;
the frontend switches on ``code``. Message text is for humans and may change — code is
the contract. Stack traces never reach a response, in any environment.
"""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    code: str = "internal.error"
    http_status: int = 500
    retryable: bool = False
    title: str = "Something went wrong"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        http_status: int | None = None,
        details: dict[str, Any] | None = None,
        retryable: bool | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        if http_status is not None:
            self.http_status = http_status
        if retryable is not None:
            self.retryable = retryable
        self.details = details or {}


class ValidationError(AppError):
    code = "request.invalid"
    http_status = 422
    title = "The request could not be accepted"


class NotFoundError(AppError):
    code = "resource.not_found"
    http_status = 404
    title = "Not found"


class ConflictError(AppError):
    code = "resource.conflict"
    http_status = 409
    title = "That conflicts with the current state"


class LockedError(AppError):
    code = "auth.locked"
    http_status = 401
    title = "The vault is locked"


class VaultError(AppError):
    code = "vault.error"
    http_status = 500
    title = "The credential vault could not be used"


class ImportPathError(AppError):
    code = "import.path_invalid"
    http_status = 422
    title = "That import path cannot be used"
