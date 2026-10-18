"""Window management service for desktop application mode (Chromium / native window).

Provides Win32 window manipulation via ctypes on Windows:
- Locating the application window
- Stripping native OS window title bar & browser controls (WS_CAPTION)
- Minimizing to Windows taskbar (SW_MINIMIZE)
- Maximizing / Restoring window (SW_MAXIMIZE / SW_RESTORE)
- Clean window closure (WM_CLOSE)
"""

from __future__ import annotations

import sys
from typing import Any

from ..infra.logging import get_logger

log = get_logger("window")

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
else:
    user32 = None  # type: ignore[assignment]


def find_app_window() -> int | None:
    """Find the top-level window handle for TG Sell Automations."""
    if sys.platform != "win32" or user32 is None:
        return None

    found_hwnd: int | None = None

    def enum_cb(hwnd: int, _: Any) -> bool:
        nonlocal found_hwnd
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length > 0:
            buff = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buff, length + 1)
            title = buff.value.lower()
            if (
                "tg sell automations" in title
                or "tg sell" in title
                or "127.0.0.1:8765" in title
                or "localhost:8765" in title
            ):
                found_hwnd = hwnd
                return False  # stop enumeration
        return True

    EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows(EnumWindowsProc(enum_cb), 0)
    return found_hwnd


def strip_window_frame(hwnd: int | None = None) -> dict[str, Any]:
    """Remove WS_CAPTION to hide the native OS title bar and browser window controls."""
    if sys.platform != "win32" or user32 is None:
        return {"ok": False, "reason": "non-windows"}

    target = hwnd or find_app_window()
    if not target:
        return {"ok": False, "reason": "window_not_found"}

    GWL_STYLE = -16
    WS_CAPTION = 0x00C00000
    SWP_FRAMECHANGED = 0x0020
    SWP_NOMOVE = 0x0002
    SWP_NOSIZE = 0x0001
    SWP_NOZORDER = 0x0004

    style = user32.GetWindowLongW(target, GWL_STYLE)
    if style & WS_CAPTION:
        new_style = style & ~WS_CAPTION
        user32.SetWindowLongW(target, GWL_STYLE, new_style)
        user32.SetWindowPos(
            target,
            0,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED,
        )
        log.info("window.frame_stripped", hwnd=target)
        return {"ok": True, "hwnd": target, "action": "frame_stripped"}

    return {"ok": True, "hwnd": target, "action": "already_frameless"}


def minimize_window(hwnd: int | None = None) -> dict[str, Any]:
    """Minimize the application window to the Windows taskbar."""
    if sys.platform != "win32" or user32 is None:
        return {"ok": False, "reason": "non-windows"}

    target = hwnd or find_app_window()
    if not target:
        return {"ok": False, "reason": "window_not_found"}

    SW_MINIMIZE = 6
    user32.ShowWindow(target, SW_MINIMIZE)
    log.info("window.minimized", hwnd=target)
    return {"ok": True, "hwnd": target, "action": "minimized"}


def maximize_or_restore_window(hwnd: int | None = None) -> dict[str, Any]:
    """Toggle between maximized and restored window states."""
    if sys.platform != "win32" or user32 is None:
        return {"ok": False, "reason": "non-windows"}

    target = hwnd or find_app_window()
    if not target:
        return {"ok": False, "reason": "window_not_found"}

    if user32.IsZoomed(target):
        SW_RESTORE = 9
        user32.ShowWindow(target, SW_RESTORE)
        action = "restored"
    else:
        SW_MAXIMIZE = 3
        user32.ShowWindow(target, SW_MAXIMIZE)
        action = "maximized"

    log.info("window.toggled", hwnd=target, state=action)
    return {"ok": True, "hwnd": target, "action": action}


def close_app_window(hwnd: int | None = None) -> dict[str, Any]:
    """Post WM_CLOSE to the application window to close it gracefully."""
    if sys.platform != "win32" or user32 is None:
        return {"ok": False, "reason": "non-windows"}

    target = hwnd or find_app_window()
    if not target:
        return {"ok": False, "reason": "window_not_found"}

    WM_CLOSE = 0x0010
    user32.PostMessageW(target, WM_CLOSE, 0, 0)
    log.info("window.closed", hwnd=target)
    return {"ok": True, "hwnd": target, "action": "closed"}


def stop_project(hwnd: int | None = None) -> dict[str, Any]:
    """Gracefully stop the entire project: close the app window and shut down the server."""
    import os
    import signal
    import threading
    import time

    from .. import serving

    # 1. Post close to application window if open
    window_res = close_app_window(hwnd)

    # 2. Schedule server termination
    def _shutdown_bg() -> None:
        time.sleep(0.4)
        log.info("project.stopping_server")
        serving.stop_server()
        time.sleep(2.5)
        # Fallback termination if process didn't exit
        try:
            os.kill(os.getpid(), signal.SIGTERM)
        except Exception:
            os._exit(0)

    threading.Thread(target=_shutdown_bg, name="tgsell-server-stop", daemon=True).start()
    log.info("project.stop_scheduled")
    return {"ok": True, "action": "stopping_project", "window": window_res}
