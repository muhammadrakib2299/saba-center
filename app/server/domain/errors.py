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


class BackupError(AppError):
    """A backup could not be written in a state a restore could trust (**W1**).

    Raised rather than logged, because a backup that was only *probably* written is the thing
    this error exists to refuse: the worker files it as a failed task, retries it, and a set
    that never proved itself is never left under a name a restore would believe.
    """

    code = "backup.failed"
    http_status = 500
    title = "The backup could not be written"


class ImportPathError(AppError):
    code = "import.path_invalid"
    http_status = 422
    title = "That import path cannot be used"


class NoExitError(ConflictError):
    """An account with no exit was about to be dialled — from this machine's own IP (**T2**).

    Every exit in the stock exists so that Telegram never sees one IP sign many accounts in
    (**R5**). ``verification.build_credential`` raises this, so every dial of a stock account
    meets it; the doors raise it in the same words before anything is queued, and the worker
    files it as an answer rather than a failure to retry.
    """

    code = "account.no_exit"

    @classmethod
    def for_phone(cls, phone: str) -> NoExitError:
        return cls(
            f"{phone} has no exit, so a dial would leave from this machine's own IP. Give it one "
            "first — Fresh exit, Change proxy, or an exit from a proxy account."
        )
