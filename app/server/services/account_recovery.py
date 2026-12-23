"""Guarded, non-promoting checks for accounts filed as frozen.

A successful ``whoami`` proves that the saved session can sign in; it does not prove that
Telegram has lifted a spam/method restriction. Keep the frozen disposition until an operator
has inspected Telegram's actual response and explicitly releases the account.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..domain.errors import ConflictError
from ..domain.states import AccountDisposition, Availability, Liveness, TaskState
from ..infra.db import utcnow
from ..infra.models import Task
from . import audit, inventory


def queue_frozen_recheck(session: Session, phone: str, *, actor: str) -> Task:
    """Queue a credential/session check without clearing the frozen quarantine.

    ``verify_account`` already keeps non-session fates (including ``frozen``) quarantined when
    Telegram answers alive. This function enforces that only a genuinely frozen, dialable row can
    enter that check and prevents duplicate/busy verification work from accumulating.
    """
    account = inventory.get_account(session, phone)
    if (
        account.availability is not Availability.QUARANTINED
        or account.disposition is not AccountDisposition.FROZEN
    ):
        raise ConflictError(
            "Only an account in Frozen quarantine can be rechecked; its state was not changed.",
            code="account.not_frozen",
        )
    if account.liveness is Liveness.BANNED:
        raise ConflictError(
            "Telegram has already marked this account banned. Use Account Lab for inspection and the "
            "official appeal path; this action will not clear that status.",
            code="account.telegram_banned",
        )
    inventory.refuse_a_buyers_number(account)
    inventory.refuse_undialable(account)

    now = utcnow()
    if account.lease_until is not None and account.lease_until > now:
        raise ConflictError(
            f"{phone} is currently being used by {account.lease_owner or 'another task'}.",
            code="account.busy",
        )

    existing = session.scalar(
        select(Task).where(
            Task.account_id == account.id,
            Task.kind.in_(["verify_account", "reproxy_and_verify"]),
            Task.state.in_([TaskState.PENDING, TaskState.LEASED]),
        )
    )
    if existing is not None:
        raise ConflictError(
            "A verification is already queued or running for this account.",
            code="account.verification_pending",
        )

    from ..worker import enqueue

    task = enqueue(
        session,
        "verify_account",
        {"phone": account.phone},
        account_id=account.id,
    )
    audit.record(
        session,
        action="account.frozen_recheck_requested",
        actor=actor,
        entity_type="account",
        entity_id=account.phone,
        before={
            "availability": account.availability.value,
            "disposition": account.disposition.value,
        },
        after={"task_id": task.id, "state_preserved": True},
        note="session recheck only; Telegram restriction status must be inspected before release",
    )
    return task
