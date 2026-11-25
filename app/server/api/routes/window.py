"""System window control endpoints for desktop application mode."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from ...services import code_freshness, window
from ..deps import db_session, launcher_only, pc_only, require_local

# No sign-in: the sign-in screens draw these buttons before anyone has. This machine only,
# and never from another site's page — `/stop` ends the server (`deps.require_local`).
router = APIRouter(prefix="/system/window", tags=["window"], dependencies=[Depends(require_local)])

# The window buttons themselves. On the copy on a server there is no window to drive, and
# they say so first (V2b); `/stop` above is the server's own and goes on answering it. The
# installed app's window is its shell's, not one `start.bat` opened, and they say that (D237).
controls = APIRouter(
    prefix="/system/window",
    tags=["window"],
    dependencies=[
        Depends(pc_only("The app's window")),
        Depends(
            launcher_only(
                "Driving the app's window",
                "the installed app's window has Windows' own frame and buttons",
            )
        ),
        Depends(require_local),
    ],
)

# What `start.bat` asks before it reopens a window. This machine only, like the window buttons.
launcher = APIRouter(prefix="/system", tags=["window"], dependencies=[Depends(require_local)])


@launcher.get("/code")
def code_status(session: Session = Depends(db_session)) -> dict[str, Any]:
    """Whether this server is the code in its folder: `{state, started_at, server_changed[], ui,
    live_runs}`. `state` is `up_to_date` (`start.bat` opens its window), `update_ready` (a file
    it runs changed after it started, or since then the interface's source moved past its build:
    `start.bat` restarts it) or `update_busy` (the same, while a sell run is live: `start.bat` asks
    first).
    A server older than this route answers 404, and `start.bat` reads that as `update_ready`.
    """
    return code_freshness.status(session)


@controls.post("/open", response_model=None)
def open_window() -> dict[str, Any] | JSONResponse:
    """Open the app window from the server — what `start.bat` asks when the app already runs.

    503 when no Chromium window could open, so `curl -f` fails and `start.bat` opens the app by
    its own browser lookup instead.
    """
    result = window.open_app_window()
    if not result["ok"]:
        return JSONResponse(status_code=503, content=result)
    return result


@controls.post("/strip-frame")
def strip_frame() -> dict[str, Any]:
    """Remove native OS window decorations (WS_CAPTION) from the running Chromium app window."""
    return window.strip_window_frame()


@controls.post("/minimize")
def minimize() -> dict[str, Any]:
    """Minimize the application window to the Windows taskbar."""
    return window.minimize_window()


@controls.post("/maximize")
def maximize_or_restore() -> dict[str, Any]:
    """Toggle between maximized and restored window states."""
    return window.maximize_or_restore_window()


@controls.post("/close")
def close_window() -> dict[str, Any]:
    """Gracefully close the application window and stop the project."""
    return window.stop_project()


@router.post("/stop")
def stop_project() -> dict[str, Any]:
    """Gracefully stop the Saba Center server and close the application window."""
    return window.stop_project()
