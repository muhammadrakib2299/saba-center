"""Putting a run on the queue — the one place it is done.

There are three ways a live run comes to be queued: a person confirms it at the Sell dialog
(`api/routes/selling.start_run`), a person approves one a program asked for
(`services/approvals`), or a person has turned *Auto-sell new stock* on in App settings and its
pass routes newly imported numbers to their best buyer (`services/auto_sell` — the switch is
the yes, given once). All must refuse the same things and queue the same task, so the steps
live here and each caller walks them in order.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..domain.errors import ConflictError
from ..domain.phones import mask
from ..domain.states import TaskState
from ..infra.models import Buyer, Task

#: Who a run names as its actor when *Auto-sell* queued it (`services/auto_sell`). The run
#: writes it on its own row as ``params["started_by"]``, which is how a later pass — and the
#: Live runs board — tells such a run from one a person started.
AUTO_SELL_ACTOR = "auto-sell"


def live_runs_must_be_on(buyer: Buyer, *, dry_run: bool) -> None:
    if not dry_run and not buyer.live_runs_enabled:
        raise ConflictError(
            f"Live runs are off for {buyer.display_name}. Turn them on from the Buyers page.",
            code="run.buyer_not_live_enabled",
        )


def nothing_queued_may_overlap(session: Session, phones: list[str]) -> None:
    """Refuse a second run over numbers a queued one already covers.

    An operator pressed *Dry run* four times and got four identical runs, because the first
    one was invisible: `sell_run` was not claimed ahead of an import's backlog, so nothing
    happened, and pressing again is the only thing a screen that says nothing invites you to
    do. The queue jump is the real fix; this is the guard that should have been here anyway.

    Keyed on the numbers rather than on an idempotency key, deliberately. A key would be
    matched by `enqueue` for ever, including against runs that finished hours ago, and a
    deliberate re-offer of the same number is a thing **B6** explicitly reserves to the
    operator. Only work that has not run yet can block new work.
    """
    queued = session.scalars(
        select(Task).where(
            Task.kind == "sell_run",
            Task.state.in_([TaskState.PENDING, TaskState.LEASED]),
        )
    ).all()
    wanted = set(phones)
    for other in queued:
        already = set((other.payload or {}).get("phones") or [])
        overlap = wanted & already
        if overlap:
            raise ConflictError(
                f"A run covering {mask(sorted(overlap)[0])} is already queued and has not "
                "started yet. Wait for it to open the console, or stop it, before starting "
                "another over the same numbers.",
                code="run.already_queued",
            )


def put_on_the_queue(
    session: Session,
    *,
    buyer_key: str,
    phones: list[str],
    dry_run: bool,
    limit: int | None,
    confirm_set_hash: str | None,
    seller_phone: str | None,
    retry_tried: bool,
    sign_out_at_end: bool,
    confirmed_phones: list[str] | None = None,
    actor: str | None = None,
) -> Task:
    """Queue the run. ``confirm_set_hash`` is the fingerprint of the set a person said yes
    to — at the dialog, or on an approval — and the run checks what it is about to touch
    against it. The raw confirmation never reaches the queue.

    ``confirmed_phones`` is that set itself (the merge review of 2026-11-18, finding 1). A run
    can wait in the queue, and the numbers a person said yes to cannot be worked out again
    when it starts: a verification goes stale, Telegram's wait runs out. Carried, the run
    offers exactly those, holds them to the stable tier and skips the rest of the pre-flight at
    each number's turn (`selling.held_to_what_was_confirmed`)."""
    from ..worker import enqueue

    payload = {
        "buyer": buyer_key,
        "phones": phones,
        "dry_run": dry_run,
        "limit": limit,
        "confirm_set_hash": confirm_set_hash,
        "seller_phone": seller_phone,
        "retry_tried": retry_tried,
        "sign_out_at_end": sign_out_at_end and not dry_run,
    }
    if confirmed_phones is not None and not dry_run:
        payload["confirmed_phones"] = list(confirmed_phones)
    if actor:
        # Who the run's trail names: `auto-sell` for a run the App settings switch started.
        payload["actor"] = actor
    task = enqueue(session, "sell_run", payload)
    # A run is never retried by the worker. `run_offers` finishes its own row whatever
    # happens, and a second attempt would be a second run over the same numbers — a
    # re-offer, with a token that no longer matches. A *wait* is not an attempt: a run that
    # finds its connected account in use before it has written a row goes back to the queue
    # and is given the attempt back (`selling._open_the_selling_account`, `worker._execute`),
    # so one attempt is still the most a run ever gets.
    task.max_attempts = 1
    return task
