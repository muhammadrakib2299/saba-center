"""Where a login code lives between being read and being shown — which is memory, briefly.

A login code is the account. Anyone holding it while the buyer is mid-sign-in can take the
number, so it is the single most sensitive value this application ever touches, and the one with
the shortest useful life: Telegram expires them in minutes.

It used to travel back to the browser inside ``tasks.result`` — a JSON column, written to the
database, returned by ``GET /tasks/{id}``, and **never purged**. Every code ever read for a
hand-sale was therefore recoverable from `app.db` for ever, by anyone who could reach the API.
The automated path had been careful about exactly this since §83 (its transcripts record
``«login code»``, never the digits); the manual path quietly did the opposite.

So the code never goes to disk. The worker leaves it here, keyed by phone, for a few minutes; the
operator asks for it once through an audited endpoint; and it is evicted on the way out. What is
written down — in the audit trail, in the task row — is only ever *that* a code was read.

**In-process by design.** The worker runs in this process (an in-process durable queue), so a
module-level dict is the whole mechanism and no second store is needed. If the worker is ever
moved out of process this must move with it — a note left here deliberately, because the failure
would be silent: the reveal would simply find nothing.
"""

from __future__ import annotations

import time

from ..infra.logging import get_logger

log = get_logger("login_codes")

#: How long a stashed code stays takeable. Telegram's own codes expire in minutes, and a code
#: nobody has asked for within five is a code nobody is going to use — the buyer has moved on or
#: asked for another. Short enough to bound the exposure, long enough for a distracted operator.
HOLD_SECONDS = 300

#: phone → (code, expires_at). Never logged, never serialised, never persisted.
_held: dict[str, tuple[str, float]] = {}


def _sweep(now: float) -> None:
    for phone in [p for p, (_code, expires) in _held.items() if expires <= now]:
        _held.pop(phone, None)


def stash(phone: str, code: str) -> None:
    """Hold a freshly read code for this account, replacing any older one.

    Replacing is right: when a buyer asks a second time the newest code is the only valid one,
    and leaving the previous one takeable would hand the operator a code that no longer works.
    """
    now = time.monotonic()
    _sweep(now)
    _held[phone] = (code, now + HOLD_SECONDS)


def take(phone: str) -> str | None:
    """Return the held code **once** and forget it. ``None`` when there is none, or it aged out."""
    now = time.monotonic()
    _sweep(now)
    entry = _held.pop(phone, None)
    if entry is None:
        return None
    code, expires = entry
    return code if expires > now else None


def waiting(phone: str) -> bool:
    """Is a code currently takeable for this account? Does not consume it."""
    _sweep(time.monotonic())
    return phone in _held


def forget(phone: str) -> None:
    """Drop any held code — the sale was cancelled, or the drawer was closed."""
    _held.pop(phone, None)


def reset() -> None:
    """Tests only."""
    _held.clear()
