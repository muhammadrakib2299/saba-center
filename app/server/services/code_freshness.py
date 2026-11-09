"""Whether the running server is the code in its folder — what ``start.bat`` asks before it
reopens a window (2026-11-09).

``start.bat`` used to open the window of a server that was already running and do nothing
else. After an update — a pull, or files changed in place — that window was the old version:
new routes answered 404, the new screens were never built, and the only way to the new code
was to stop the app by hand first. The operator asked for the opposite: click ``start.bat``
and get the project as it is in the folder.

*Older than its folder* means one of two things, both read off the disk:

* a file the server runs — ``app/server/**/*.py``, its migrations among them — or
  ``requirements.txt`` changed after this process loaded its code;
* the interface's source moved past its build (:func:`preflight.ui_state`) after this process
  started — the build ``start.bat`` makes on the way up. *After*, because a build that failed
  at the start (npm missing, a compile error) would fail again: counting it would restart
  the app on every click and change nothing.

*Busy* means a sell run is live. A restart ends a live run, so ``start.bat`` asks before it
restarts one rather than deciding for the operator.

The states are read by ``findstr`` in a batch file, so they are words that cannot appear in one
another: ``up_to_date`` · ``update_ready`` · ``update_busy``.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import preflight
from ..infra.db import iso_millis

#: When this process loaded its code. Imported while the app is assembled (``main`` imports the
#: routes, the routes import this), before the first request is served.
STARTED_AT = time.time()

SERVER_DIR = preflight.REPO_ROOT / "app" / "server"

#: A file saved in the second the server started was loaded by it, not after it.
SLACK_S = 1.0

UP_TO_DATE = "up_to_date"
UPDATE_READY = "update_ready"
UPDATE_BUSY = "update_busy"


def _watched() -> list[Path]:
    return [*SERVER_DIR.rglob("*.py"), preflight.REQUIREMENTS]


def _name(path: Path) -> str:
    try:
        return path.relative_to(preflight.REPO_ROOT).as_posix()
    except ValueError:
        return path.name


def server_changes(limit: int = 5) -> list[str]:
    """The server's own files changed since it started, newest first, at most ``limit``."""
    changed: list[tuple[float, str]] = []
    for path in _watched():
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        if mtime > STARTED_AT + SLACK_S:
            changed.append((mtime, _name(path)))
    changed.sort(reverse=True)
    return [name for _, name in changed[:limit]]


def live_runs(session: Session) -> int:
    """Sell runs a restart would end."""
    from ..infra.models import SellRun
    from .selling import LIVE_RUN_STATES

    return (
        session.scalar(
            select(func.count(SellRun.id)).where(SellRun.state.in_(list(LIVE_RUN_STATES)))
        )
        or 0
    )


def status(session: Session) -> dict[str, Any]:
    """``{state, started_at, server_changed[], ui, live_runs}``."""
    changed = server_changes()
    ui, _built, newest = preflight.ui_state()
    ui_moved = ui != "fresh" and newest > STARTED_AT + SLACK_S
    outdated = bool(changed) or ui_moved
    runs = live_runs(session) if outdated else 0
    state = UP_TO_DATE if not outdated else UPDATE_BUSY if runs else UPDATE_READY
    return {
        "state": state,
        "started_at": iso_millis(datetime.fromtimestamp(STARTED_AT, tz=UTC)),
        "server_changed": changed,
        "ui": ui,
        "live_runs": runs,
    }
