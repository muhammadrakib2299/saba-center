"""Runtime safe-mode overlay.

Safe mode is normally ON — the startup default ``TGSELL_SAFE_MODE=true`` and the UI has no
toggle, deliberately. The operator should never have to reach into ``.env`` and restart to
sell by hand, and should never be able to forget to turn the guard back on.

This module opens a short, account-scoped **defuse window** right before a manual sign-out is
queued and closes it again the moment the sign-out finishes (success or failure). A stalled
window simply expires after :data:`DEFUSE_SECONDS`, so safe mode can never be accidentally
left off.

Guards are asked with the phone they are about to destroy (``active(phone)``). Guards that are
not tied to one account — an automated run preview — ask ``active()`` with no phone, so an
automated live run can never slip through a manual sign-out window.
"""

from __future__ import annotations

import threading
import time

from ..config import get_settings

#: How long a manual sign-out keeps the door briefly unlocked (seconds).
DEFUSE_SECONDS = 20.0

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
