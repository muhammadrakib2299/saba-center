"""Operator-confirmed, resumable batches for Telegram's official cloud-password reset.

This service never talks to Telegram directly. It previews a bounded set of account IDs,
revalidates every candidate at confirmation, then queues the existing per-account worker task.
Passwords and session material are never copied into the batch record.
"""

from __future__ import annotations

from datetime import timedelta
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..domain.errors import ConflictError, NotFoundError
from ..domain.phones import mask
from ..domain.states import AccountDisposition, TaskState
from ..infra.db import utcnow
from ..infra.models import Account, Task, TwofaRecoveryBatch
from . import audit, cloud_password, inventory

PREVIEW_TTL = timedelta(minutes=10)
MAX_BATCH_SIZE = 500


def _snapshot(session: Session, phone: str) -> dict:
    try:
        account = inventory.get_account(session, phone)
    except NotFoundError:
        return {
            "account_id": None,
            "phone_masked": mask(phone),
            "status": "blocked",
            "was_blocked": True,
            "was_eligible": False,
            "was_already_active": False,
            "reason": "Account was not found in the current inventory.",
            "task_id": None,
            "task_state": None,
            "waiting_until": None,
        }
    decision = cloud_password.reset_eligibility(session, account)
    return {
        "account_id": account.id,
        "phone_masked": mask(account.phone),
        "status": decision["status"],
        "was_eligible": decision["status"] == "eligible",
        "was_blocked": decision["status"] == "blocked",
        "was_already_active": decision["status"] == "already_active",
        "reason": decision["reason"],
        "task_id": decision["task_id"],
        "task_state": decision["task_state"],
        "waiting_until": account.waiting_until.isoformat() if account.waiting_until else None,
    }


def _summary(session: Session, batch: TwofaRecoveryBatch) -> dict:
    items = [dict(item) for item in (batch.items or [])]
    now = utcnow()
    state = batch.state
    queued = running = waiting = completed = failed = restricted = skipped = 0

    if state == "preview" and batch.expires_at <= now:
        state = "expired"

    task_ids = [item.get("task_id") for item in items if item.get("task_id")]
    tasks = (
        {task.id: task for task in session.scalars(select(Task).where(Task.id.in_(task_ids))).all()}
        if task_ids
        else {}
    )
    # One read for every account in the batch. TG Lab polls this every two seconds while a
    # batch is queued, and a batch is up to 500 rows — which was up to 500 `session.get`
    # calls per poll.
    account_ids = [item.get("account_id") for item in items if item.get("account_id") is not None]
    accounts = (
        {
            account.id: account
            for account in session.scalars(select(Account).where(Account.id.in_(account_ids))).all()
        }
        if account_ids
        else {}
    )

    for item in items:
        if item.get("status") == "skipped":
            skipped += 1
        task_id = item.get("task_id")
        task = tasks.get(task_id)
        account_id = item.get("account_id")
        account = accounts.get(account_id) if account_id is not None else None
        item["waiting_until"] = (
            account.waiting_until.isoformat()
            if account and account.waiting_until
            else item.get("waiting_until")
        )
        if batch.state == "confirmed" and task is None and item.get("was_already_active"):
            if account and account.disposition in (
                AccountDisposition.FROZEN,
                AccountDisposition.BANNED,
                AccountDisposition.DEAD,
            ):
                restricted += 1
                item["status"] = "restricted"
            elif account and account.waiting_kind == cloud_password.WAITING_KIND:
                item["status"] = "already_active"
            elif account and not account.twofa_present:
                completed += 1
                item["status"] = "completed"
            else:
                item["status"] = "already_active"
            continue
        if task is None:
            continue
        item["task_state"] = task.state.value
        if batch.state == "confirmed":
            if task.state is TaskState.PENDING:
                queued += 1
                item["status"] = "queued"
            elif task.state is TaskState.LEASED:
                running += 1
                item["status"] = "running"
            elif task.state is TaskState.DONE and (task.result or {}).get("skipped"):
                # The number was set aside, or a buyer may have it, before its turn came: nothing
                # was asked of Telegram. It read *completed* (2026-12-26).
                skipped += 1
                item["status"] = "skipped"
                item["reason"] = task.result.get("reason")
            elif task.state is TaskState.DONE:
                if account and account.disposition in (
                    AccountDisposition.FROZEN,
                    AccountDisposition.BANNED,
                    AccountDisposition.DEAD,
                ):
                    restricted += 1
                    item["status"] = "restricted"
                    item["reason"] = (
                        "Telegram reported a restriction; inspect the account or use its official appeal path."
                    )
                elif account and account.waiting_kind == cloud_password.WAITING_KIND:
                    waiting += 1
                    item["status"] = "waiting"
                else:
                    completed += 1
                    item["status"] = "completed"
            elif task.state in (TaskState.FAILED, TaskState.DEAD):
                failed += 1
                item["status"] = "failed"
                item["reason"] = "Task failed; review the task record for details."

    if batch.state == "confirmed":
        if queued or running:
            state = "queued"
        elif waiting:
            state = "waiting"
        elif restricted:
            state = "review"
        elif failed and completed:
            state = "partial"
        elif failed:
            state = "failed"
        elif completed:
            state = "completed"
        elif any(
            item.get("was_already_active", item.get("status") == "already_active") for item in items
        ):
            state = "already_active"
        else:
            state = "completed"

    return {
        "batch_id": batch.id,
        "state": state,
        "created_by": batch.created_by,
        "created_at": batch.created_at,
        "expires_at": batch.expires_at,
        "confirmed_at": batch.confirmed_at,
        "total": len(items),
        "eligible_count": sum(
            item.get("was_eligible", item.get("status") == "eligible") for item in items
        ),
        "already_active_count": sum(
            item.get("was_already_active", item.get("status") == "already_active") for item in items
        ),
        "blocked_count": sum(
            item.get("was_blocked", item.get("status") == "blocked") for item in items
        ),
        "queued_count": queued,
        "running_count": running,
        "waiting_count": waiting,
        "completed_count": completed,
        "failed_count": failed,
        "restricted_count": restricted,
        "skipped_count": skipped,
        "items": items,
    }


def preview(session: Session, phones: list[str], *, actor: str) -> dict:
    """Create a short-lived server-side preview; no Telegram task is queued here."""
    normalized = [phone.strip().removeprefix("+") for phone in phones]
    if not normalized or len(normalized) > MAX_BATCH_SIZE:
        raise ConflictError(f"Choose between 1 and {MAX_BATCH_SIZE} accounts.")
    if len(set(normalized)) != len(normalized):
        raise ConflictError("The selection contains duplicate phone numbers.")

    items = [_snapshot(session, phone) for phone in normalized]
    batch = TwofaRecoveryBatch(
        id=uuid4().hex,
        created_by=actor[:80],
        state="preview",
        account_ids=[item["account_id"] for item in items if item["account_id"] is not None],
        items=items,
        created_at=utcnow(),
        expires_at=utcnow() + PREVIEW_TTL,
    )
    session.add(batch)
    session.flush()
    audit.record(
        session,
        action="account.cloud_password_batch_previewed",
        actor=actor,
        entity_type="twofa_recovery_batch",
        entity_id=batch.id,
        after={
            "total": len(items),
            "eligible": sum(item["status"] == "eligible" for item in items),
            "already_active": sum(item["status"] == "already_active" for item in items),
            "blocked": sum(item["status"] == "blocked" for item in items),
        },
    )
    return _summary(session, batch)


def _get_batch(session: Session, batch_id: str, *, actor: str) -> TwofaRecoveryBatch:
    batch = session.get(TwofaRecoveryBatch, batch_id)
    if batch is None:
        raise NotFoundError("No 2FA recovery batch with that ID.")
    if batch.created_by != actor:
        raise ConflictError("This 2FA recovery preview belongs to another operator.")
    return batch


def confirm(session: Session, batch_id: str, *, actor: str) -> dict:
    """Recheck and queue eligible children once. Repeated confirmation is idempotent."""
    batch = _get_batch(session, batch_id, actor=actor)
    if batch.state == "confirmed":
        return _summary(session, batch)
    if batch.state != "preview":
        raise ConflictError("This 2FA recovery preview can no longer be confirmed.")
    if batch.expires_at <= utcnow():
        raise ConflictError("This 2FA preview expired. Create a fresh preview before confirming.")

    results: list[dict] = []
    for original in batch.items or []:
        item = dict(original)
        if item.get("status") != "eligible" or item.get("account_id") is None:
            results.append(item)
            continue

        account = session.get(Account, item["account_id"])
        if account is None or account.deleted_at is not None:
            item.update(status="skipped", reason="Account no longer exists.", task_id=None)
            results.append(item)
            continue

        decision = cloud_password.reset_eligibility(session, account)
        if decision["status"] == "already_active":
            item.update(
                status="already_active",
                reason=decision["reason"],
                task_id=decision["task_id"],
                task_state=decision["task_state"],
                waiting_until=account.waiting_until.isoformat() if account.waiting_until else None,
            )
            results.append(item)
            continue
        if decision["status"] != "eligible":
            item.update(status="skipped", reason=decision["reason"], task_id=None)
            results.append(item)
            continue

        task = cloud_password.request_reset(session, account.phone, actor=actor)
        item.update(
            status="queued",
            reason=None,
            task_id=task.id,
            task_state=task.state.value,
        )
        results.append(item)

    batch.items = results
    batch.state = "confirmed"
    batch.confirmed_at = utcnow()
    session.flush()
    audit.record(
        session,
        action="account.cloud_password_batch_confirmed",
        actor=actor,
        entity_type="twofa_recovery_batch",
        entity_id=batch.id,
        after={
            "created": sum(item["status"] == "queued" for item in results),
            "already_active": sum(item["status"] == "already_active" for item in results),
            "skipped": sum(item["status"] == "skipped" for item in results),
        },
    )
    return _summary(session, batch)


def get_batch(session: Session, batch_id: str, *, actor: str) -> dict:
    """Read a preview or refresh-safe progress summary for its owner."""
    return _summary(session, _get_batch(session, batch_id, actor=actor))
