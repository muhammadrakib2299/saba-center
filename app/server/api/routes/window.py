"""System window control endpoints for desktop application mode."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from ...services import window

router = APIRouter(prefix="/system/window", tags=["window"])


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
