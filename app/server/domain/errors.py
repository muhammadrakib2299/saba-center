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


class SchemaError(AppError):
    """The database cannot be brought to this build's schema, and nothing was changed (**D241**).

    Raised by ``schema.ensure_schema`` at a start: the data was written by a newer build, whose
    revision this one does not have (``schema.newer``), or the copy a PC keeps before an update
    could not be made (``schema.no_copy``). The message is for the person who opened the app:
    the command line prints it as it prints any refusal, and the installed app's window shows
    that line as the reason its start failed (``desktop/startup.cjs``).
    """

    code = "schema.error"
    http_status = 500
    title = "The data could not be opened"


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


class BuyersNumberError(ConflictError):
    """A number set aside because a buyer has it was about to be dialled (**D140**).

    The number is the buyer's, and a dial can end the buyer's own session. The doors raise this
    before anything is queued, ``verification.build_credential`` raises it for whatever was queued
    earlier, and the worker files it as an answer: no retry changes who has the number.
    """

    code = "account.sold_before"


class ProxyAccountMissing(NoExitError):
    """An exit whose password is still a provider's placeholder, with nothing here to fill it in.

    A registrator writes a *placeholder* where the provider's password goes — ``KOOKEEY_AUTHPWD-…``
    for Kookeey, ``NODEMAVEN_PROXYPWD`` for NodeMaven — for the app to fill in from the proxy
    account connected on *Connects → Proxy*. With none connected the placeholder used to be
    dialled as it stood, and the provider answered every one with a failed login: 49 accounts,
    retried, from the operator's own address (``bugs.md``, 2026-11-18). ``proxies.resolve_password``
    raises this instead, so nothing is sent to the provider.

    A :class:`NoExitError` because it is that kind of answer: the account has no exit it can be
    dialled through right now, no retry can change it, and the worker and the doors already file
    one as an answer rather than a failure to retry. Its own ``code``, so a screen can tell the
    two apart, and the ``provider`` it waits for.
    """

    code = "proxy.account_not_connected"

    def __init__(self, message: str, *, provider: str, **kwargs: Any) -> None:
        super().__init__(message, **kwargs)
        self.provider = provider

    @classmethod
    def for_provider(cls, provider: str, name: str) -> ProxyAccountMissing:
        """Nothing for ``provider`` is connected here: the sentence the operator reads."""
        return cls(
            f"This account's proxy is {name}, and no {name} account is connected here. "
            "Connect it on Connects → Proxy and it is checked again.",
            provider=provider,
        )

    @classmethod
    def unusable(cls, provider: str, name: str) -> ProxyAccountMissing:
        """An account *is* connected for ``provider``, and has no password this app can open —
        none was stored, or it was sealed by another vault. The card says *connected*, so these
        words must not say otherwise."""
        return cls(
            f"This account's proxy is {name}, and the {name} account connected here has no proxy "
            "password this app can use. Connect it again on Connects → Proxy and it is checked "
            "again.",
            provider=provider,
        )
