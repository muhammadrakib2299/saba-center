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
window at all. A ``start.bat`` server on the same PC passes over both: it takes a window titled
exactly as its page is, made by a program that is not the installed app (:func:`find_app_window`).
"""

from __future__ import annotations

import ntpath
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

#: The title of ``start.bat``'s window, as Windows has it (lower case): its page's own.
APP_TITLE = "saba center"

#: What it was titled before 2026-11-13, for a window an older build opened.
OLD_APP_TITLE = "tg sell"


def _addresses() -> tuple[str, str]:
    """What the window is titled before its page has a title: the address it opened, with the
    port this server has (``TGSELL_PORT``, 8765 unless set). The installed app's is another
    (``desktop/port.cjs``)."""
    port = get_settings().port
    return f"127.0.0.1:{port}", f"localhost:{port}"


#: The installed app's program, and its shell's run from its source (``npm start`` in
#: ``desktop/``). Electron makes its window with Chromium's class, and the page titles it Saba
#: Center, so only the program tells it from ``start.bat``'s: a ``start.bat`` server on the same
#: PC found it by its title and took its title bar off, as the installed app's own server had
#: (**D237**). Matched by name, not by the process ``start.bat`` started: a second Chromium hands
#: its address to the one already open and exits, and the window is that first one's.
INSTALLED_APP_PROGRAMS = frozenset({"saba center.exe", "electron.exe"})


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
    """Find ``start.bat``'s window: the first Chromium window, front first, titled as it is and
    made by a program that is not the installed app (**D237**)."""
    if sys.platform != "win32" or user32 is None:
        return None
    for hwnd, title in _chromium_windows():
        if not _titled_as_start_bats(title):
            continue
        program = _program_of(hwnd)
        if program is None:
            # Taken for start.bat's, as every window was before. Said, because the installed
            # app's window losing its title bar again would start here, with nothing else to
            # show it: a lookup Windows refused, or one that no longer works.
            log.warning("window.program_unknown", hwnd=hwnd)
        if not _the_installed_apps(program):
            return hwnd
    return None


def _titled_as_start_bats(title: str) -> bool:
    """Whether a Chromium window is titled as ``start.bat``'s window is.

    Its page's title and nothing else: Chromium's app mode (``--app``) shows a page's title as it
    is, and ``app/web/index.html`` titles every page *Saba Center*. A browser names itself after
    the page's title in its own windows, *Saba Center - Google Chrome* or *Saba Center - Personal
    - Microsoft Edge*. A search for the name inside a title found those too: the browser
    sign-in's page is titled Saba Center, and is in front when the page asks for the frame to
    come off (D210, D237). The two fallbacks, the old name and the address a page is titled by
    before it has a title, are held to the same: at the start, with no browser's name after it.
    """
    title = title.lower()
    if title == APP_TITLE:
        return True
    return title.startswith((OLD_APP_TITLE, *_addresses())) and " - " not in title


def _the_installed_apps(program: str | None) -> bool:
    """Whether a window was made by the installed app. Where Windows does not say which program
    made it, it is taken to be ``start.bat``'s, as every window was before."""
    return program is not None and ntpath.basename(program).lower() in INSTALLED_APP_PROGRAMS


def _chromium_windows() -> list[tuple[int, str]]:
    """Every visible top-level window of Chromium's class that has a title, front first."""
    found: list[tuple[int, str]] = []

    def enum_cb(hwnd: int, _: Any) -> bool:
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
            found.append((hwnd, buff.value))
        return True

    EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows(EnumWindowsProc(enum_cb), 0)
    return found


def _program_of(hwnd: int) -> str | None:
    """The whole path of the program that made a window, or ``None`` where Windows does not say."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return None
    # The least that reads a program's path, and Windows gives it across Administrator and
    # standard rights alike: start.bat's server usually runs elevated, the installed app does not.
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not handle:
        return None
    try:
        size = wintypes.DWORD(1024)
        path = ctypes.create_unicode_buffer(size.value)
        if not kernel32.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size)):
            return None
        return path.value
    finally:
        kernel32.CloseHandle(handle)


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
