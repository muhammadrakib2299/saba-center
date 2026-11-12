"""What happens to work that died (§224).

A task reaches ``dead`` after its last attempt and stays there for ever. That is correct — a
dead row is evidence, and pretending it succeeded would be worse — but until now it was also
*the end of the matter*, and the operator's machine shows what that costs:

* **19 dead ``end_other_sessions``** tasks, every one carrying the same sentence:
  *"You tried to use a method that is not available for frozen accounts"*. One number collected
  five of them. **Six of those accounts were filed ``duplicate`` by hand** — the operator's best
  guess, because the app had nothing to say about why they would not clear.
* **17 dead ``reset_cloud_password``** tasks, the same sentence down a different call, and
  **32 clicks across 19 accounts** re-asking for something Telegram had already answered.
* **2 dead ``conversation_scan``/``scrub_account``** tasks on a transient sign-in timeout, which
  would have succeeded on any later attempt and which nobody ever asked for again.

So a dead task is one of three things, and they want three different answers:

**A verdict.** Telegram said something about the account that will not change by being asked
again. It is filed as a fate — the same argument **D69** accepted for `dead` and `banned`, and
**D81**/§222 for `frozen`. Filing is idempotent, so this sweep can run as often as it likes.

**A transient failure.** A timeout, a refused connection, an exit that was down. Worth exactly
one more attempt, later, and only for work that is safe to repeat.

**Everything else.** Left alone, for a person. A sweep that guesses at an unfamiliar error is
how an automated system turns one fault into a loop.

Nothing here retries a destructive or money-bearing task. ``settle_offer`` is absent on purpose:
its two dead rows on this machine were refused by safe mode, which is the guard working, and a
sweep that re-queued them would be a robot pushing on the one door the design puts a human at.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..domain.states import TaskState
from ..infra.db import utcnow
from ..infra.logging import get_logger
from ..infra.models import Account, Task
from ..infra.telegram import account_frozen
from . import outcomes

log = get_logger("triage")

#: Work that may be tried once more after a transient failure.
#:
#: Every kind here is **idempotent and non-destructive**: it reads from Telegram or re-dials an
#: exit, and running it twice costs a connection. Nothing that hands a number to a buyer, signs
#: a session out, clears an account or moves money is eligible, and the list is an allow-list
#: rather than a deny-list so a new task kind is never retried by default.
RETRYABLE: frozenset[str] = frozenset(
    {
        "verify_account",
        "reproxy_and_verify",
        "check_proxies",
        "conversation_scan",
        "seller_conversation_scan",
        "possession_sweep",
        "twofa_sweep",
    }
)

#: How long a dead task rests before the one retry. Long enough for the condition that killed
#: it — an exit down, Telegram not answering — to have plausibly cleared.
RETRY_AFTER = timedelta(hours=1)

#: Telethon's phrasing for a sign-in that never completed. Transient by nature: the exit
#: answered, Telegram did not finish in time.
TRANSIENT_MARKERS = (
    "did not finish the sign-in",
    "timed out",
    "timeout",
    "connection reset",
    "connection refused",
    "temporarily unavailable",
    # A call on an open connection that was not answered by its deadline, and a task stopped
    # at its ceiling (**D104**, review T4). Both say *did not answer*, and neither says
    # *timeout*: the sentence is written for the person reading the row.
    "did not answer",
)


def is_transient(error: str | None) -> bool:
    """Would this plausibly succeed on a later attempt, unchanged?"""
    text = (error or "").lower()
    return any(marker in text for marker in TRANSIENT_MARKERS)


def triage(session: Session, *, limit: int = 200, now=None) -> dict:
    """Read the dead tasks and give each one the answer its error deserves.

    Safe to run repeatedly and safe to run at startup: filing a fate is idempotent, and the one
    retry is guarded by an idempotency key built from the dead task's own id, so a task can be
    re-queued **once, ever**, however many times this runs.
    """
    from ..worker import enqueue

    now = now or utcnow()
    dead = session.scalars(
        select(Task).where(Task.state == TaskState.DEAD).order_by(Task.id.desc()).limit(limit)
    ).all()

    filed: list[str] = []
    requeued: list[str] = []
    left: int = 0

    for task in dead:
        error = task.last_error or ""
        account = session.get(Account, task.account_id) if task.account_id else None

        if account is not None and account.deleted_at is None and account_frozen(error):
            if outcomes.file_telegram_freeze(session, account, error, actor="triage"):
                filed.append(account.phone)
            continue

        if (
            task.kind in RETRYABLE
            and is_transient(error)
            and task.created_at is not None
            and now - task.created_at >= RETRY_AFTER
        ):
            # The dead task's own id is the key, so this can happen once and only once — and it
            # keeps working across restarts without a column to remember it by. `enqueue` hands
            # back the *existing* task when the key is taken, so the report has to ask whether
            # anything was actually created rather than assume it: a sweep that runs hourly and
            # at startup would otherwise claim a retry every hour for ever.
            key = f"triage:retry:{task.id}"
            if session.scalar(select(Task).where(Task.idempotency_key == key)) is not None:
                left += 1
                continue
            enqueue(
                session,
                task.kind,
                dict(task.payload or {}),
                idempotency_key=key,
                account_id=task.account_id,
            )
            requeued.append(f"{task.kind}#{task.id}")
            continue

        left += 1

    if filed or requeued:
        log.info("triage.swept", filed=len(filed), requeued=len(requeued), left=left)
    return {"filed": filed, "requeued": requeued, "left": left}
