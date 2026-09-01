"""Runtime safe-mode overlay.

Safe mode is normally ON — the startup default ``TGSELL_SAFE_MODE=true`` and the UI has no
toggle, deliberately. The operator should never have to reach into ``.env`` and restart to
sell by hand, and should never be able to forget to turn the guard back on.

This module opens a short, account-scoped **defuse window** right before a manual sign-out is
queued, renews it once settlement actually begins, and closes it again the moment the
sign-out finishes (success or failure). Expiry is only a backstop for a process that dies
mid-operation, so safe mode can never be accidentally left off.

Guards are asked with the phone they are about to destroy (``active(phone)``). Guards that are
not tied to one account ask ``active()`` with no phone and see the baseline.

An automated live run uses the same window, per account (**D48**): `run_offers` defuses each
account of its confirmed set right before offering it and relocks it the moment that account
is done, so a run can settle under safe mode without an ``.env`` edit — and can still only ever
sign out the numbers it was confirmed for, one at a time. What makes that a deliberate act is
everything upstream of it: the buyer's live-runs switch, the confirm token over the exact set,
and the buyer's name typed into the modal.
"""

from __future__ import annotations

import threading
import time

from ..config import get_settings

#: How long a queued sign-out has to reach the worker before the window lapses. The task
#: goes on the same queue as imports and price syncs, so this covers a worker that is busy,
#: not a worker that is idle.
DEFUSE_SECONDS = 90.0

#: Renewed budget for the sign-out itself, granted when settlement actually begins. The
#: archive copy plus a Telegram connect through a SOCKS5 exit routinely outlast the queue
#: budget, and failing *there* would abort a sale after the money side is already written.
OPERATION_SECONDS = 120.0

#: The window an automated run opens for **one** account, right before offering it, and
#: shuts the moment that account is done. It has to outlast the whole dialogue — the buyer's
#: prompt, the wait to be asked for the code, the code itself, the receipt, the final wait —
#: which the seeded scripts bound at about eight minutes; the door then renews its own
#: `OPERATION_SECONDS` on top. Expiry is only the backstop for a process that dies mid-offer.
RUN_ACCOUNT_SECONDS = 20 * 60.0

_lock = threading.Lock()
#: {phone: monotonic deadline}. Empty = everything locked.
_defused_until: dict[str, float] = {}


def _now() -> float:
    return time.monotonic()


def defuse(phone: str, seconds: float = DEFUSE_SECONDS) -> None:
    """Open the safety window for one account.

    Extends, never shrinks, an already-open window, so a later caller can never shorten the
    guarantee a sign-out that already started is relying on.
    """
    with _lock:
        new_deadline = _now() + seconds
        _defused_until[phone] = max(_defused_until.get(phone, 0.0), new_deadline)


def relock(phone: str) -> None:
    """Close the window for one account immediately (e.g. right after ``log_out``)."""
    with _lock:
        _defused_until.pop(phone, None)


def active(phone: str | None = None) -> bool:
    """Is safe mode currently enforced?

    The operator's startup default is the baseline. An open defuse window drops the gate for
    that one account only. With no phone, the baseline applies unchanged (automated paths).
    """
    settings = get_settings()
    if not settings.safe_mode:
        return False
    if phone is not None:
        with _lock:
            deadline = _defused_until.get(phone, 0.0)
        if _now() < deadline:
            return False
    return True


def reset() -> None:
    """Close every window. Test hygiene: the module state is process-global."""
    with _lock:
        _defused_until.clear()
