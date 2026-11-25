"""What only Windows can test of how a ``start.bat`` server finds its window (**D237**).

``services/window.find_app_window`` passes over the installed app's window by the program that
made it. ``_program_of`` asks Windows which process made a window and that process's path
(``GetWindowThreadProcessId``, ``OpenProcess`` with limited query rights,
``QueryFullProcessImageNameW``), and ``_chromium_windows`` lists the visible windows of Chromium's
class with their titles. The tests beside the rest of D237
(``test_the_installed_app_keeps_its_own_window.py``) run on Linux, with stand-ins in the place of
both, so nothing ran them; and the lookup fails open. A path Windows does not give, for a
signature gone wrong as much as for a refusal, is a window taken for ``start.bat``'s, whose title
bar can then be taken off: the fault D237 began with, back, and nothing to say so (install
review, second round). Here real windows are made in this process, of Chromium's class and of
another, and both are asked about them. The tag build runs this file on its Windows runner
(``.github/workflows/windows-desktop.yml``); anywhere else it is skipped.
"""

from __future__ import annotations

import ctypes
import ntpath
import os
import sys
import uuid
from collections.abc import Callable, Iterator
from ctypes import wintypes

import pytest

from app.server.services import window

pytestmark = pytest.mark.skipif(
    sys.platform != "win32", reason="Windows' own windows and processes"
)

GWL_STYLE = -16
WS_CAPTION = 0x00C00000
WS_OVERLAPPEDWINDOW = 0x00CF0000
WS_VISIBLE = 0x10000000
#: Kept off the taskbar and never made the active window: a test run on somebody's PC.
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000


class _WindowClass(ctypes.Structure):
    """``WNDCLASSEXW``."""

    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", ctypes.c_void_p),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


def _windows_own() -> tuple[ctypes.WinDLL, ctypes.WinDLL]:
    """``user32`` and ``kernel32`` of this test's own, with their signatures said: those the
    window service loads are left as it has them."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.RegisterClassExW.argtypes = [ctypes.POINTER(_WindowClass)]
    user32.RegisterClassExW.restype = wintypes.ATOM
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HWND,
        wintypes.HMENU,
        wintypes.HINSTANCE,
        wintypes.LPVOID,
    ]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.DestroyWindow.restype = wintypes.BOOL
    user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
    user32.UnregisterClassW.restype = wintypes.BOOL
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongW.restype = wintypes.LONG
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    return user32, kernel32


@pytest.fixture
def a_window() -> Iterator[Callable[..., int]]:
    """Make a top-level window in this process, of the class and with the title given, visible
    unless asked otherwise; its handle. Each is destroyed, and its class let go, after the test.
    Windows' own ``DefWindowProcW`` answers for it, on this thread, which is the one that asks."""
    user32, kernel32 = _windows_own()
    instance = kernel32.GetModuleHandleW(None)
    classes: list[tuple[str, _WindowClass]] = []
    made: list[int] = []

    def make(class_name: str, title: str, *, visible: bool = True) -> int:
        if class_name not in [name for name, _ in classes]:
            kind = _WindowClass()
            kind.cbSize = ctypes.sizeof(_WindowClass)
            kind.lpfnWndProc = ctypes.cast(user32.DefWindowProcW, ctypes.c_void_p).value
            kind.hInstance = instance
            kind.lpszClassName = class_name
            if not user32.RegisterClassExW(ctypes.byref(kind)):
                raise ctypes.WinError(ctypes.get_last_error())
            classes.append((class_name, kind))
        hwnd = user32.CreateWindowExW(
            WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
            class_name,
            title,
            WS_OVERLAPPEDWINDOW | (WS_VISIBLE if visible else 0),
            0,
            0,
            240,
            120,
            None,
            None,
            instance,
            None,
        )
        if not hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        made.append(hwnd)
        return hwnd

    yield make
    for hwnd in made:
        user32.DestroyWindow(hwnd)
    for class_name, _ in classes:
        user32.UnregisterClassW(class_name, instance)


def _a_title() -> str:
    """A title no other window on the PC has."""
    return f"Saba Center test {uuid.uuid4().hex[:12]}"


def _this_python() -> list[str]:
    """The program running these tests. In a virtual environment ``sys.executable`` is the
    environment's, which starts the interpreter it was made from: that one makes the windows."""
    named = {sys.executable, getattr(sys, "_base_executable", sys.executable)}
    return [program for program in named if program and os.path.isfile(program)]


def test_windows_names_the_program_that_made_a_window(a_window) -> None:
    hwnd = a_window(window.CHROMIUM_WINDOW_CLASS, _a_title())

    program = window._program_of(hwnd)

    assert program is not None, "Windows named no program for this process's own window"
    assert ntpath.isabs(program), program
    assert any(os.path.samefile(program, python) for python in _this_python()), program
    assert window._program_of(0) is None, "no window, no program"


def test_chromium_s_visible_titled_windows_are_listed_with_their_titles(a_window) -> None:
    title = _a_title()
    chromium = a_window(window.CHROMIUM_WINDOW_CLASS, title)
    another_class = a_window("SabaCenterTestNotChromium", title)
    hidden = a_window(window.CHROMIUM_WINDOW_CLASS, title, visible=False)
    untitled = a_window(window.CHROMIUM_WINDOW_CLASS, "")

    listed = dict(window._chromium_windows())

    assert listed.get(chromium) == title
    for left_out in (another_class, hidden, untitled):
        assert left_out not in listed


def test_start_bat_s_window_is_found_and_the_installed_app_s_passed_over(
    a_window, monkeypatch
) -> None:
    """The whole of it on real windows: a Chromium window titled as ``start.bat``'s is found and
    its title bar taken off; made by a program named as the installed app's is, it is passed
    over. Titled for this test alone, so no window already open on the PC is touched."""
    user32, _ = _windows_own()
    title = _a_title()
    monkeypatch.setattr(window, "APP_TITLE", title.lower())
    hwnd = a_window(window.CHROMIUM_WINDOW_CLASS, title)

    assert window.find_app_window() == hwnd
    assert window.strip_window_frame() == {"ok": True, "hwnd": hwnd, "action": "frame_stripped"}
    assert not user32.GetWindowLongW(hwnd, GWL_STYLE) & WS_CAPTION

    made_by = ntpath.basename(window._program_of(hwnd) or "").lower()
    assert made_by, "Windows named the program"
    monkeypatch.setattr(window, "INSTALLED_APP_PROGRAMS", frozenset({made_by}))
    assert window.find_app_window() is None
