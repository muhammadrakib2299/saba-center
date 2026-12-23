"""Nothing a stopped server leaves behind keeps the next one from starting (**D238**).

`serve` refuses to run beside another server on the same data folder (two of them leave the app
listening and answering nothing). It used to decide that from `serve.lock`, a file holding the
pid of the server that wrote it: a pid that was alive meant a server that was running. The
installed app ended its server outright when it closed (`TerminateProcess`, which no `finally`
outlives), so every Exit left the file behind. Windows hands pids out again, and once one of
them belonged to anything at all that was running, a browser's tab or an updater, every start
after it ran its migrations and exited 1. The window said only that its service had exited
unexpectedly, at every start, for as long as that other program ran (install review, startup
A2).

The lock is the system's now: `serve.lock` is held open under the operating system's own file
lock while the server runs, and the system drops that lock when the process ends, however it
ends. What the file says is only for the message.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from app.server import cli
from app.server.config import get_settings

ROOT = Path(__file__).resolve().parents[1]

#: A server, as far as the lock goes: it takes `serve.lock` the way `serve` does, says whether
#: it got it, and then runs until it is stopped.
_A_SERVER = """
import os
import time
from app.server.cli import _single_instance
from app.server.config import get_settings

with _single_instance(get_settings()) as active:
    print("running" if active else "not running", f"pid={os.getpid()}", flush=True)
    time.sleep(120)
"""

#: A program that is not Saba Center: the one Windows gave the old pid to.
_SOMEBODY_ELSE = "import time; print('up', flush=True); time.sleep(120)"


class _Started:
    """A process with this test's data folder, once it has said its first line."""

    def __init__(self, script: str) -> None:
        self.process = subprocess.Popen(
            [sys.executable, "-c", script],
            cwd=ROOT,
            env={**os.environ, "PYTHONPATH": str(ROOT)},
            stdout=subprocess.PIPE,
            text=True,
        )
        assert self.process.stdout is not None
        line = self.process.stdout.readline().strip()
        assert line, f"it ended before it said anything (exit {self.process.wait()})"
        self.said, _, own = line.partition(" pid=")
        self._own_pid = int(own) if own.isdigit() else None

    @property
    def pid(self) -> int:
        """The process's own pid, as it says it: the one a server writes in its lock file.

        Not always ``Popen``'s. From a virtualenv on Windows ``sys.executable`` is the venv's
        launcher, which starts the real interpreter as a child: the pid ``Popen`` has is the
        launcher's, and the file and the refusal name the server's. Four tests here failed for
        that on every PC that runs the suite from start.bat's ``.venv`` (``todo.md`` §28)."""
        return self._own_pid if self._own_pid is not None else self.process.pid

    def end(self) -> None:
        if self.process.poll() is None:
            self.kill_outright()
        self.process.wait(timeout=10)

    def kill_outright(self) -> None:
        """Ended with no warning, and waited for: the process that holds the lock, and not only
        the launcher that ``Popen`` knows."""
        ended = _the_end_of(self.pid)
        self.process.kill()
        self.process.wait(timeout=10)
        assert ended(10), "the server outlived its launcher"


def _the_end_of(pid: int) -> Callable[[float], bool]:
    """Watch one process: call the answer with seconds to wait, and it says whether it is gone.

    Windows keeps the handle on that very process, so a pid given to another program meanwhile is
    not mistaken for it. Elsewhere ``Popen`` has the process itself, and its ``wait`` is enough."""
    if sys.platform != "win32":
        return lambda _seconds: True
    import ctypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    synchronize, gone = 0x00100000, 0
    handle = kernel.OpenProcess(synchronize, False, pid)
    assert handle, f"no process {pid} to watch (error {ctypes.get_last_error()})"
    return lambda seconds: kernel.WaitForSingleObject(handle, int(seconds * 1000)) == gone


@pytest.fixture
def server():
    started = _Started(_A_SERVER)
    assert started.said == "running"
    yield started
    started.end()


@pytest.fixture
def somebody_else():
    started = _Started(_SOMEBODY_ELSE)
    yield started
    started.end()


def _lock() -> Path:
    return get_settings().data_dir / "serve.lock"


def _starts() -> bool:
    """Does a start get to run? Left at once, as a test should."""
    with cli._single_instance(get_settings()) as active:
        return active


# ------------------------------------------------------------- what used to block a start


def test_a_pid_windows_has_given_to_another_program_does_not_block(somebody_else) -> None:
    """The fault itself: the file names a process that is alive, and is not a server."""
    get_settings().ensure_dirs()
    _lock().write_text(str(somebody_else.pid))

    assert _starts()


def test_ended_means_the_server_itself_is_gone(server) -> None:
    """From a virtualenv on Windows the launcher is what ``kill()`` ends, and the server behind it
    lived one to three milliseconds longer, lock and all: 8 of 8 measured on 2026-12-23, and once
    a start of the next test fell inside them."""
    watched = _the_end_of(server.pid)
    server.kill_outright()

    assert watched(0), "the launcher was gone and the server was not"


def test_a_server_ended_outright_leaves_nothing_that_blocks(server) -> None:
    """`TerminateProcess` on Windows, SIGKILL elsewhere, which is what `kill()` is on each: no
    `finally` runs and nothing cleans up. The file stays and still names that server; the lock
    went with the process. The tag build runs this file on Windows, where the fault was."""
    server.kill_outright()

    assert _lock().read_text().strip() == str(server.pid)
    assert _starts()


def test_a_server_that_stops_gives_the_lock_up_and_keeps_its_file() -> None:
    with cli._single_instance(get_settings()) as active:
        assert active
        assert _lock().read_text() == str(os.getpid())

    # Kept on purpose: a file that is never removed cannot be removed between another start
    # opening it and locking it, which would leave two starts each holding a lock on its own
    # file.
    assert _lock().exists()
    after = _Started(_A_SERVER)
    try:
        assert after.said == "running"
    finally:
        after.end()


def test_starts_one_after_another_each_run() -> None:
    assert _starts()
    assert _starts()


def test_a_running_server_s_file_can_be_read_whole(server) -> None:
    """The guide says to keep a copy of the data folder, and a copy reads each file asking for
    far more than it holds: Explorer, robocopy and PowerShell's `Get-Content` ask for a
    megabyte or more from the start. On Windows the running server's lock is mandatory, and a
    read whose range reaches the locked byte is refused, file's end or no. Here that is a
    megabyte from the start, unbuffered, as one read; the tag build runs it on Windows."""
    with open(_lock(), "rb", buffering=0) as reader:
        assert reader.read(1 << 20) == str(server.pid).encode()


# ------------------------------------------------------------- what must still refuse


def test_a_running_server_still_refuses_a_second(server, capsys) -> None:
    with pytest.raises(SystemExit) as refused:
        _starts()

    assert refused.value.code == 1
    said = capsys.readouterr().out
    assert "already running" in said
    assert f"pid {server.pid}" in said


def test_what_the_file_says_does_not_decide_it(server, capsys) -> None:
    """The lock decides, not the text: a running server's file with its pid blanked out still
    refuses a second, which says what it can. Blanked rather than cut short: on Windows the
    running server holds a byte of that file under a lock of its own, and the test is about
    what the file says, not about whether another process may shorten it."""
    blank = os.open(str(_lock()), os.O_WRONLY)
    try:
        os.write(blank, b" " * 32)
    finally:
        os.close(blank)

    with pytest.raises(SystemExit):
        _starts()

    said = capsys.readouterr().out
    assert "Only one may run at a time" in said
    assert "pid" not in said


def test_in_the_installed_app_the_refusal_is_the_line_the_window_shows(
    server, monkeypatch, capsys
) -> None:
    """In the installed app the server holding the lock is its own, left running without its
    window: Electron opens the window once, and start.bat keeps its data elsewhere. "Close the
    other window" had no window to point to, and the window put an antivirus beside it. So the
    refusal is the one line the window shows as the reason (`desktop/startup.cjs`, REFUSAL),
    saying what ends that server (install review, second pass)."""
    monkeypatch.setenv("TGSELL_WINDOW_SHELL", "electron")
    get_settings.cache_clear()

    assert cli.main(["serve"]) == 2

    said = capsys.readouterr()
    assert "Close the other window" not in said.out + said.err
    line = said.err.strip()
    refusal = re.fullmatch(r"error \[[\w.-]+\]: (.+)", line)
    assert refusal, line
    assert line.startswith("error [serve.already_running]: ")
    assert refusal.group(1) == (
        f"Saba Center's local service is already running (pid {server.pid}) on this PC, without "
        "its window. End tgsell-backend.exe in Task Manager, on its Details tab, or restart "
        "Windows; then open Saba Center again."
    )


def test_started_by_start_bat_the_refusal_is_as_it_was(server, capsys) -> None:
    """There the other server may well have a window of its own, and the console is read."""
    with pytest.raises(SystemExit):
        _starts()

    assert "Close the other window (or stop that process)" in capsys.readouterr().out


# ------------------------------------------------------------------------ on Windows


class _Msvcrt:
    """Stands in for Windows' `msvcrt`, which these tests cannot load: it writes down where
    each lock was asked for, and refuses one when told to, as Windows does when another
    process holds the byte."""

    LK_UNLCK, LK_NBLCK = 0, 2

    def __init__(self, held_elsewhere: bool = False) -> None:
        self.held_elsewhere = held_elsewhere
        self.asked: list[tuple[int, int, int]] = []

    def locking(self, fd: int, mode: int, nbytes: int) -> None:
        self.asked.append((os.lseek(fd, 0, os.SEEK_CUR), mode, nbytes))
        if self.held_elsewhere and mode == self.LK_NBLCK:
            raise PermissionError(13, "Permission denied")


@pytest.fixture
def windows_lock(tmp_path):
    """`os.name` is Windows' for as long as the helper is called, and the file is a real one."""

    def on_windows(msvcrt: _Msvcrt, call, *args):
        with pytest.MonkeyPatch.context() as patch:
            patch.setitem(sys.modules, "msvcrt", msvcrt)
            patch.setattr(os, "name", "nt")
            return call(*args)

    fd = os.open(str(tmp_path / "serve.lock"), os.O_RDWR | os.O_CREAT)
    yield fd, on_windows
    os.close(fd)


def test_on_windows_the_lock_is_a_byte_past_the_pid(windows_lock) -> None:
    """Windows' locks are mandatory: a lock over the pid would keep a second start from
    reading whose server is running. The lock is one byte, past it, and asked for without
    waiting; it is given up at the same byte."""
    fd, on_windows = windows_lock
    msvcrt = _Msvcrt()

    assert on_windows(msvcrt, cli._take_the_lock, fd) is True
    on_windows(msvcrt, cli._give_up_the_lock, fd)

    # A Windows pid is 32 bits, and its digits end well before the locked byte.
    assert len(str(2**32)) < cli._LOCK_BYTE
    # And it is past any read that asks for the file whole. Windows checks the range a read
    # asks for against the locks before it trims it to the file's end, so at 1024 a copy of
    # the data folder asking for a megabyte from the start could be refused while a server ran
    # (install review, second pass). A gigabyte in, where SQLite keeps its own.
    assert cli._LOCK_BYTE >= 1 << 30
    assert msvcrt.asked == [
        (cli._LOCK_BYTE, _Msvcrt.LK_NBLCK, 1),
        (cli._LOCK_BYTE, _Msvcrt.LK_UNLCK, 1),
    ]


def test_on_windows_a_byte_another_process_holds_is_a_running_server(windows_lock) -> None:
    fd, on_windows = windows_lock

    assert on_windows(_Msvcrt(held_elsewhere=True), cli._take_the_lock, fd) is False


def test_asked_to_open_it_a_second_start_opens_the_running_one(server, monkeypatch) -> None:
    """`start.bat` passes `--open`: a second start opens the running server's window."""
    opened: list[str] = []
    monkeypatch.setattr(cli, "_open_desktop_app", lambda url: opened.append(url) or True)
    monkeypatch.setattr("webbrowser.open", opened.append)

    with cli._single_instance(get_settings(), allow_open_existing=True) as active:
        assert active is False

    assert len(opened) == 1
