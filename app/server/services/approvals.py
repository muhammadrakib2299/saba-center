"""A program asks; a person answers (review §7 item 6).

**D108** closed a door: a key cannot give itself the confirmation a live run needs. Closed,
a program could not start one at all — safe, and no use to the program that watches prices
and knows *now is the moment*. So it may **ask**.

* :func:`ask_for_live_run` — writes the ask down: who, which buyer, and exactly which
  accounts could go out right now. Nothing is started.
* :func:`approve` — a person says yes. The run is queued through the same steps a person's
  own run takes (`services/run_queue`), bound to the set that was asked for. If the stock
  has changed in between, it is not that list any more and the approval **fails**, with the
  sentence on the row — the rule a confirmation has always had (**B15**).
* :func:`refuse` — a person says no, and why.
* An ask nobody answers lapses after :data:`TTL`: prices and stock move, and a yes to a
  half-hour-old list is a yes to something else.

Who may call which is the routes' business (`api/routes/approvals`): a key asks and looks; a
signed-in person answers. Nothing here trusts its caller to be either.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..domain.errors import AppError, ConflictError, NotFoundError
from ..infra.db import utcnow
from ..infra.logging import get_logger
from ..infra.models import Approval
from . import audit, run_queue, selling
from .buyers import get_buyer
from .settlement import account_set_hash

log = get_logger("approvals")

LIVE_RUN = "run.live"

#: How long an ask waits for an answer.
TTL = timedelta(minutes=30)

#: How many asks may be waiting at once. A program in a loop must not be able to bury the
#: bell — or the person — under them.
MOST_WAITING = 20

PENDING, APPROVED, REFUSED, EXPIRED, FAILED = "pending", "approved", "refused", "expired", "failed"


def lapse(session: Session) -> int:
    """Close the asks nobody answered in time. Returns how many."""
    now = utcnow()
    stale = session.scalars(
        select(Approval).where(Approval.state == PENDING, Approval.expires_at < now)
    ).all()
    for row in stale:
        row.state = EXPIRED
        row.note = "Nobody answered it in time."
        row.decided_at = now
    if stale:
        session.flush()
    return len(stale)


def waiting(session: Session) -> list[Approval]:
    """The asks a person has yet to answer, oldest first."""
    lapse(session)
    return list(
        session.scalars(select(Approval).where(Approval.state == PENDING).order_by(Approval.id))
    )


def recent(session: Session, limit: int = 50) -> list[Approval]:
    """What is waiting, then what was last decided — the order a person reads them in."""
    lapse(session)
    rows = list(session.scalars(select(Approval).order_by(Approval.id.desc()).limit(limit)))
    return sorted(rows, key=lambda row: (row.state != PENDING, -row.id))


def get(session: Session, approval_id: int) -> Approval:
    lapse(session)
    row = session.get(Approval, approval_id)
    if row is None:
        raise NotFoundError(f"No request with id {approval_id}.")
    return row


def ask_for_live_run(
    session: Session,
    *,
    requested_by: str,
    buyer_key: str,
    phones: list[str],
    limit: int | None = None,
    seller_phone: str | None = None,
    retry_tried: bool = False,
    sign_out_at_end: bool = False,
    note: str | None = None,
) -> Approval:
    """Write down a program's request for a live run. Starts nothing.

    What is recorded is the set that **could be offered right now** — the same filter the
    run applies (`selling.eligible`) — so the person is asked about the list that would
    really go out, not one with held and sold numbers in it.
    """
    buyer = get_buyer(session, buyer_key)
    run_queue.live_runs_must_be_on(buyer, dry_run=False)
    selected = phones[:limit] if limit else phones
    taken, _skipped = selling.eligible(session, buyer, selected, retry_tried=retry_tried)
    eligible = [account.phone for account in taken]
    if not eligible:
        raise ConflictError(
            f"None of those numbers can be offered to {buyer.display_name} right now, so "
            "there is nothing to ask a person about. Preview the run to see why.",
            code="approval.nothing_to_ask",
        )
    set_hash = account_set_hash(eligible)

    open_asks = waiting(session)
    for row in open_asks:
        same = (
            row.requested_by == requested_by
            and row.action == LIVE_RUN
            and row.set_hash == set_hash
            and (row.payload or {}).get("buyer") == buyer.key
        )
        if same:
            return row  # asked already and still waiting: one ask, however often it is sent
    if len(open_asks) >= MOST_WAITING:
        raise ConflictError(
            f"{len(open_asks)} requests are already waiting for a person. Wait for those to "
            "be answered before asking for more.",
            code="approval.too_many_waiting",
        )

    count = len(eligible)
    summary = (
        f"{requested_by} asks to start a live run: {count} number{'' if count == 1 else 's'} "
        f"to {buyer.display_name}"
        + (", signing them out together at the end" if sign_out_at_end else "")
        + "."
        + (f" It says: {note.strip()[:300]}" if note and note.strip() else "")
    )
    now = utcnow()
    row = Approval(
        action=LIVE_RUN,
        requested_by=requested_by,
        summary=summary,
        payload={
            "buyer": buyer.key,
            # As it read when it was asked: what the person types to approve.
            "buyer_name": buyer.display_name,
            "phones": eligible,
            "seller_phone": seller_phone,
            "retry_tried": retry_tried,
            "sign_out_at_end": sign_out_at_end,
        },
        set_hash=set_hash,
        state=PENDING,
        created_at=now,
        expires_at=now + TTL,
    )
    session.add(row)
    session.flush()
    audit.record(
        session,
        action="approval.asked",
        actor=requested_by,
        entity_type="approval",
        entity_id=row.id,
        after={"action": LIVE_RUN, "buyer": buyer.key, "count": count},
    )
    log.info("approval.asked", approval_id=row.id, by=requested_by, buyer=buyer.key, count=count)
    return row


def _still_waiting(session: Session, approval_id: int) -> Approval:
    row = get(session, approval_id)
    if row.state != PENDING:
        raise ConflictError(
            f"That request is {row.state}; it can no longer be answered.",
            code="approval.already_answered",
        )
    return row


def approve(session: Session, approval_id: int, *, person: str) -> Approval:
    """A person's yes. Queues the run that was asked for — or fails, saying why.

    A refusal met while doing it (the stock changed, another run is queued over the same
    numbers, live runs were switched off meanwhile) does **not** raise: the yes was given
    and the outcome is the news, so it is written on the row as ``failed`` and returned.
    """
    row = _still_waiting(session, approval_id)
    payload = row.payload or {}
    now = utcnow()
    row.decided_by = person
    row.decided_at = now
    try:
        buyer = get_buyer(session, str(payload.get("buyer") or ""))
        phones = list(payload.get("phones") or [])
        run_queue.live_runs_must_be_on(buyer, dry_run=False)
        run_queue.nothing_queued_may_overlap(session, phones)
        # Held to the stable tier alone (the merge review of 2026-11-18, finding 1): a number
        # sold, held, set aside or offered since the ask is a different list, and the yes is
        # not given to it; one that only went stale or met Telegram's wait while the ask waited
        # is the run's to skip at its turn, as for a run the person started themselves.
        taken, _skipped = selling.eligible(
            session,
            buyer,
            phones,
            retry_tried=bool(payload.get("retry_tried")),
            stable_only=True,
        )
        if account_set_hash([account.phone for account in taken]) != row.set_hash:
            raise ConflictError(
                "The accounts changed since this was asked: some of them can no longer be "
                "offered. Nothing was started. The program can ask again for what can.",
                code="approval.accounts_changed",
            )
        task = run_queue.put_on_the_queue(
            session,
            buyer_key=buyer.key,
            phones=phones,
            dry_run=False,
            limit=None,
            confirm_set_hash=row.set_hash,
            seller_phone=payload.get("seller_phone"),
            retry_tried=bool(payload.get("retry_tried")),
            sign_out_at_end=bool(payload.get("sign_out_at_end")),
            confirmed_phones=phones,
        )
    except AppError as exc:
        row.state = FAILED
        row.note = exc.message
        audit.record(
            session,
            action="approval.failed",
            actor=person,
            entity_type="approval",
            entity_id=row.id,
            after={"requested_by": row.requested_by, "why": exc.message[:300]},
        )
        log.warning("approval.failed", approval_id=row.id, why=exc.message[:200])
        return row

    row.state = APPROVED
    row.result = {"task_id": task.id}
    audit.record(
        session,
        action="approval.approved",
        actor=person,
        entity_type="approval",
        entity_id=row.id,
        after={"requested_by": row.requested_by, "task_id": task.id, "action": row.action},
    )
    log.info("approval.approved", approval_id=row.id, by=person, task_id=task.id)
    return row


def refuse(session: Session, approval_id: int, *, person: str, reason: str = "") -> Approval:
    """A person's no."""
    row = _still_waiting(session, approval_id)
    row.state = REFUSED
    row.decided_by = person
    row.decided_at = utcnow()
    row.note = (reason or "").strip()[:500] or None
    audit.record(
        session,
        action="approval.refused",
        actor=person,
        entity_type="approval",
        entity_id=row.id,
        after={"requested_by": row.requested_by, "reason": row.note},
    )
    log.info("approval.refused", approval_id=row.id, by=person)
    return row
