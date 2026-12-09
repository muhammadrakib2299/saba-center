"""System window control endpoints for desktop application mode."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from ... import __version__, serving
from ...services import code_freshness, updates, window
from ..deps import db_session, launcher_only, pc_only, require_local
from ..schemas import ShutdownOut, UpdateInstalledOut, UpdateStateOut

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

# What a launcher asks around the app: `start.bat` before it reopens a window, and the installed
# app's window when it closes. This machine only, like the window buttons.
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


@launcher.post("/shutdown", response_model=ShutdownOut)
def shutdown() -> ShutdownOut:
    """Stop this server the way Ctrl+C does, and do nothing else: what the installed app's
    window asks when it closes (`desktop/stop.cjs`, D238).

    Not `/window/stop`, which is `start.bat`'s: that one also closes a window, and ends the
    process two and a half seconds after it asks, whatever is still running. Here the server's
    own stop runs to its end (the worker writes that the stop was asked for, and gives a task
    that is seconds from done the time to finish), and the window waits for it. The window
    ends the process itself only when it has not stopped by then.
    """
    serving.stop_server()
    return ShutdownOut(ok=True, action="stopping")


def _update_out(kept: dict[str, Any] | None, session: Session) -> UpdateStateOut:
    just = updates.just_installed(session)
    installed = (
        UpdateInstalledOut(version=just["version"], previous=just.get("from"))
        if just is not None
        else None
    )
    if kept is None:
        return UpdateStateOut(ready=False, current=__version__, installed=installed)
    return UpdateStateOut(
        ready=True,
        version=kept["version"],
        path=kept["path"],
        sha256=kept["sha256"],
        size=kept.get("size"),
        install=bool(kept.get("install")),
        current=__version__,
        installed=installed,
    )


@launcher.get("/update", response_model=UpdateStateOut)
def update_state(session: Session = Depends(db_session)) -> UpdateStateOut:
    """What the installed app's window reads to install an update this server fetched and checked
    (`desktop/update.cjs`, **D247**): ``ready`` with its version, file and SHA-256, and
    ``install`` once *Restart to update* was pressed. This machine only, before or after a
    sign-in, as `/shutdown` is; nothing is installed here."""
    return _update_out(updates.state(session), session)


@launcher.post("/update/install", response_model=UpdateStateOut)
def install_update(session: Session = Depends(db_session)) -> UpdateStateOut:
    """*Restart to update* / *Update now*: the window installs the update and closes, and the
    installer opens the new version. Refused while a selling run is live (409) -- a restart ends
    it -- and when no update is ready (404).

    No sign-in, this machine only (2026-12-09): the sign-in screen offers a ready update before
    anybody has signed in. It installs nothing that closing the app would not install anyway --
    the version the website named, checked by its SHA-256 (D247)."""
    return _update_out(updates.ask_to_install(session), session)


@launcher.post("/update/installed/seen", response_model=UpdateStateOut)
def update_installed_seen(session: Session = Depends(db_session)) -> UpdateStateOut:
    """The sign-in screen has said what the update brought: it is not said again."""
    updates.forget_just_installed(session)
    return _update_out(updates.state(session), session)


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
