"""System window control endpoints for desktop application mode."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from ...services import code_freshness, window
from ..deps import db_session, require_local

# No sign-in: the first-run screen draws these buttons before anyone has. This machine only,
# and never from another site's page — `/stop` ends the server (`deps.require_local`).
router = APIRouter(prefix="/system/window", tags=["window"], dependencies=[Depends(require_local)])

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


@router.post("/open", response_model=None)
def open_window() -> dict[str, Any] | JSONResponse:
    """Open the app window from the server — what `start.bat` asks when the app already runs.

    503 when no Chromium window could open, so `curl -f` fails and `start.bat` opens the app by
    its own browser lookup instead.
    """
    result = window.open_app_window()
    if not result["ok"]:
        return JSONResponse(status_code=503, content=result)
    return result


@router.post("/strip-frame")
def strip_frame() -> dict[str, Any]:
    """Remove native OS window decorations (WS_CAPTION) from the running Chromium app window."""
    return window.strip_window_frame()


@router.post("/minimize")
def minimize() -> dict[str, Any]:
    """Minimize the application window to the Windows taskbar."""
    return window.minimize_window()


@router.post("/maximize")
def maximize_or_restore() -> dict[str, Any]:
    """Toggle between maximized and restored window states."""
    return window.maximize_or_restore_window()


@router.post("/close")
def close_window() -> dict[str, Any]:
    """Gracefully close the application window and stop the project."""
    return window.stop_project()


@router.post("/stop")
def stop_project() -> dict[str, Any]:
    """Gracefully stop the TG Sell Automations server and close the application window."""
    return window.stop_project()
