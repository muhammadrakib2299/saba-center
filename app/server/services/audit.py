"""Audit and account-history helpers.

Both tables are append-only and written **in the same transaction as the change they
describe**, so the record cannot drift from reality (I8).

**Who did it** is resolved here, once. Every route that used to write ``actor="operator"``
still does — that literal now means *whoever is signed in*, and the name of the person behind
the session is filled in from :data:`current_actor`, which the request middleware sets from
the session cookie. Background work sets its own actor (``scheduler``, ``worker``, ``system``)
explicitly, and those are kept as written.
"""

from __future__ import annotations

from contextvars import ContextVar
from typing import Any

from sqlalchemy.orm import Session

from ..domain.states import AccountEventKind
from ..infra.models import AccountEvent, AuditEvent

#: The username behind the request being served, or ``None`` outside a request. Set by
#: ``main.ActorContext`` for every HTTP request from the session cookie — before any
#: dependency runs, in the request's own context, so sync route handlers inherit it.
current_actor: ContextVar[str | None] = ContextVar("tgsell_actor", default=None)

#: The one name that means "nobody in particular": the passphrase-only session of an
#: installation nobody has claimed yet, and the default every service still passes.
ANONYMOUS_OPERATOR = "operator"

_REDACT = {
    "api_hash",
    "twofa",
    "twofa_password",
    "password",
    "passphrase",
    "auth_key",
    "password_hash",
    "current_password",
    "new_password",
    "temporary_password",
    "token",
    "session_token",
}


def resolve_actor(actor: str | None) -> str:
    """The name to write down: an explicit one, else the signed-in person, else ``operator``."""
    if actor and actor != ANONYMOUS_OPERATOR:
        return actor
    return current_actor.get() or ANONYMOUS_OPERATOR


def _clean(payload: Any) -> Any:
    """Redact at every depth, not just the top.

    The old version walked one level, so a secret nested inside a dict — a sidecar echoed
    into a detail payload, a proxy block, a device fingerprint — was written verbatim into
    an append-only table that is never rewritten (**I7**).
    """
    if isinstance(payload, dict):
        return {
            key: ("«redacted»" if str(key).lower() in _REDACT else _clean(value))
            for key, value in payload.items()
        }
    if isinstance(payload, list):
        return [_clean(item) for item in payload]
    return payload


def record(
    session: Session,
    *,
    action: str,
    actor: str | None = None,
    entity_type: str | None = None,
    entity_id: str | int | None = None,
    before: dict | None = None,
    after: dict | None = None,
    run_id: int | None = None,
    note: str | None = None,
) -> AuditEvent:
    event = AuditEvent(
        action=action,
        actor=resolve_actor(actor)[:80],
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        before=_clean(before),
        after=_clean(after),
        run_id=run_id,
        note=note,
    )
    session.add(event)
    return event


def account_event(
    session: Session,
    *,
    account_id: int,
    kind: AccountEventKind,
    from_state: str | None = None,
    to_state: str | None = None,
    actor: str = "system",
    detail: dict | None = None,
) -> AccountEvent:
    event = AccountEvent(
        account_id=account_id,
        kind=kind,
        from_state=from_state,
        to_state=to_state,
        actor=actor,
        detail=_clean(detail),
    )
    session.add(event)
    return event
