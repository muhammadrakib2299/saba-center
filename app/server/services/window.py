"""Window management service for desktop application mode (Chromium / native window).

Provides Win32 window manipulation via ctypes on Windows:
- Opening the application window from the server, with the server's rights
- Locating the application window
- Stripping native OS window title bar & browser controls (WS_CAPTION)
- Minimizing to Windows taskbar (SW_MINIMIZE)
- Maximizing / Restoring window (SW_MAXIMIZE / SW_RESTORE)
- Clean window closure (WM_CLOSE)

All of it is for the Chromium window ``start.bat`` opens, and none of it for the installed app's
(**D237**). That window is its shell's (``desktop/main.cjs``): Windows draws its frame, and the
app's own *Exit* closes it. A search by title there finds that window, which is Chromium's class
and titled *Saba Center*, or a browser window titled the same, so there nothing here looks for a
window at all.
"""

from __future__ import annotations

import sys
from typing import Any

from ..config import get_settings
from ..infra.logging import get_logger

log = get_logger("window")

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
else:
    user32 = None  # type: ignore[assignment]


#: The window class every Chromium-based browser draws its top-level windows with — Chrome,
#: Edge and the portable build alike. Matching on it is what keeps a title search from landing
#: on the launchers' own consoles, which are titled "Saba Center", "Saba Center Desktop
#: App" and "Saba Center Remote Tunnel": *Stop* posting WM_CLOSE to the server's console kills it
#: without a graceful shutdown, and *strip-frame* would take the caption off a terminal.
CHROMIUM_WINDOW_CLASS = "Chrome_WidgetWin_1"


def _the_shells_window() -> dict[str, Any] | None:
    """What every function here answers in the installed app, and ``None`` anywhere else.

    Asked to take a frame off there, this took the installed app's own, right after sign-in, and
    nothing was left to move, size or close the window with (the owner's photos, 2026-11-25).
    The routes refuse first (``deps.launcher_only``); this holds for ``/stop`` too, which is the
    server's own and goes on answering, and for anything that calls in here directly.
    """
    if get_settings().installed_app:
        return {"ok": False, "reason": "own_frame"}
    return None


def open_app_window() -> dict[str, Any]:
    """Open the app's window from this server, so it runs with the server's rights.

    ``start.bat`` asks for this when the app is already running. Since 2026-10-21 ``start.bat``
    starts the server as Administrator, and its window's Chromium runs elevated too. A second click
    on ``start.bat`` has standard rights; a Chromium started from there would hand its URL to the
    running one by window message, and Windows drops messages from a lower-rights process to a
    higher one. Opened from here, every window has the server's rights.
    """
    if refused := _the_shells_window():
        return refused
    # Imported here: cli imports this module, and lazily too.
    from .. import cli

    settings = get_settings()
    url = f"http://{cli.browser_target(settings.host)}:{settings.port}"
    opened = cli._open_desktop_app(url)
    log.info("window.opened", opened=opened)
    return {"ok": opened, "action": "opened" if opened else "no_chromium"}


def find_app_window() -> int | None:
    """Find the top-level window handle for Saba Center."""
    if sys.platform != "win32" or user32 is None:
        return None

    found_hwnd: int | None = None

    def enum_cb(hwnd: int, _: Any) -> bool:
        nonlocal found_hwnd
        if not user32.IsWindowVisible(hwnd):
            return True
        class_buff = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, class_buff, 64)
        if class_buff.value != CHROMIUM_WINDOW_CLASS:
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length > 0:
            buff = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buff, length + 1)
            title = buff.value.lower()
            if (
                "saba center" in title
                # The name before 2026-11-13, for a window an older build opened.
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
    if refused := _the_shells_window():
        return refused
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
    if refused := _the_shells_window():
        return refused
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
    if refused := _the_shells_window():
        return refused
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
    if refused := _the_shells_window():
        return refused
    if sys.platform != "win32" or user32 is None:
        return {"ok": False, "reason": "non-windows"}

    target = hwnd or find_app_window()
    if not target:
        return {"ok": False, "reason": "window_not_found"}

    WM_CLOSE = 0x0010
    user32.PostMessageW(target, WM_CLOSE, 0, 0)
    log.info("window.closed", hwnd=target)
    return {"ok": True, "hwnd": target, "action": "closed"}


def _shutdown_later() -> None:
    """Ask uvicorn to stop shortly after this response has gone out, and make sure it does.

    Its own function so a test can replace it: run for real, it sends SIGTERM to whatever
    process is serving — under pytest, pytest itself, which ended the suite after 45 tests.
    """
    import os
    import signal
    import threading
    import time

    from .. import serving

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


def stop_project(hwnd: int | None = None) -> dict[str, Any]:
    """Gracefully stop the entire project: close the app window and shut down the server."""
    window_res = close_app_window(hwnd)
    _shutdown_later()
    log.info("project.stop_scheduled")
    return {"ok": True, "action": "stopping_project", "window": window_res}
