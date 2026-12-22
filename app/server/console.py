"""The Windows console window a start runs in: a click in it must not stop what runs there.

A Windows console selects text with the mouse (*QuickEdit*), and while anything is selected every
program that writes to that window waits, until Esc is pressed. A click is enough: on 2026-12-22 a
first start was clicked to see whether it was alive, and stood still from then on. The app itself
is held the same way, at its next line of log, and with it every request and every run.

``cmd.exe`` puts the window's modes back after every program it runs, so this cannot be switched
off once, at the top of ``start.bat``. It is off while a program that asked for it runs: each long
step (``launch_step``), the tools' download (``tools_setup``) and the server ``start.bat`` starts.
Text is still copied from the window's own menu: Edit, Mark.

**Standard library only, and no imports from the rest of the app**: it runs before the packages
are installed.
"""

from __future__ import annotations

import contextlib
import sys
from collections.abc import Iterator

#: SetConsoleMode's two flags: a drag selects text, and the flag that says the first one is meant.
QUICK_EDIT = 0x0040
EXTENDED_FLAGS = 0x0080


def _input_handle() -> int | None:
    """This process's console, asked for by name: standard input may be a file or nothing at all
    while the window is there all the same. ``None`` off Windows, and with no console."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.restype = wintypes.HANDLE
    read_and_write, shared, open_existing = 0xC0000000, 0x3, 3
    handle = kernel32.CreateFileW(
        "CONIN$", read_and_write, shared, None, open_existing, 0, wintypes.HANDLE(None)
    )
    return None if handle in (None, wintypes.HANDLE(-1).value) else handle


def _mode() -> int | None:
    handle = _input_handle()
    if handle is None:
        return None
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    mode = wintypes.DWORD()
    try:
        asked = kernel32.GetConsoleMode(wintypes.HANDLE(handle), ctypes.byref(mode))
        return mode.value if asked else None
    finally:
        kernel32.CloseHandle(wintypes.HANDLE(handle))


def _set_mode(mode: int) -> None:
    handle = _input_handle()
    if handle is None:
        return
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    try:
        kernel32.SetConsoleMode(wintypes.HANDLE(handle), wintypes.DWORD(mode))
    finally:
        kernel32.CloseHandle(wintypes.HANDLE(handle))


@contextlib.contextmanager
def clicks_ignored() -> Iterator[None]:
    """While this holds, a click in the window selects nothing and holds nobody. The window's own
    mode is put back afterwards. Never the reason a start fails: what cannot be asked is left."""
    before: int | None = None
    with contextlib.suppress(Exception):
        before = _mode()
        if before is not None:
            _set_mode((before | EXTENDED_FLAGS) & ~QUICK_EDIT)
    try:
        yield
    finally:
        if before is not None:
            with contextlib.suppress(Exception):
                _set_mode(before)
