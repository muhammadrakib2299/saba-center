"""Audit and account-history helpers.

Both tables are append-only and written **in the same transaction as the change they
describe**, so the record cannot drift from reality (I8).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from ..domain.states import AccountEventKind
from ..infra.models import AccountEvent, AuditEvent

_REDACT = {"api_hash", "twofa", "twofa_password", "password", "auth_key", "passphrase"}


def _clean(payload: dict[str, Any] | None) -> dict[str, Any] | None:
    if payload is None:
        return None
    return {k: ("«redacted»" if k.lower() in _REDACT else v) for k, v in payload.items()}


def record(
    session: Session,
    *,
    action: str,
    actor: str = "operator",
    entity_type: str | None = None,
    entity_id: str | int | None = None,
    before: dict | None = None,
    after: dict | None = None,
    run_id: int | None = None,
    note: str | None = None,
) -> AuditEvent:
    event = AuditEvent(
        action=action,
        actor=actor,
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
