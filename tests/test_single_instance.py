"""One server at a time.

Two `cli serve` processes on one SQLite database — and on Windows two sockets sharing the port
under SO_REUSEADDR — leave the app listening but not responding: every request hangs and the
unlock screen does nothing. Found the hard way on 2026-08-27. The guard turns that into a plain
"another instance is already running" and refuses to start.
"""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from app.server.cli import _pid_alive, _single_instance
from app.server.config import get_settings


def test_pid_alive_knows_a_live_pid_from_a_dead_one() -> None:
    assert _pid_alive(os.getpid()) is True
    assert _pid_alive(2_000_000_000) is False  # implausibly high — not a running process
    assert _pid_alive(0) is False


def test_a_stale_lock_from_a_crash_is_taken_over(data_dir) -> None:
    settings = get_settings()
    lock = settings.data_dir / "serve.lock"
    lock.write_text("2000000000")  # a dead pid

    with _single_instance(settings):
        assert lock.read_text().strip() == str(os.getpid()), "we take the stale lock over"
    assert not lock.exists(), "and release it on exit"


def test_a_second_instance_is_refused_while_another_holds_the_lock(data_dir) -> None:
    settings = get_settings()
    lock = settings.data_dir / "serve.lock"

    # A real, live "other" process holds the lock.
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        lock.write_text(str(other.pid))
        with pytest.raises(SystemExit), _single_instance(settings):
            pass  # pragma: no cover - the guard raises before we get here
        # The other process's lock is left intact — we did not steal or delete it.
        assert lock.read_text().strip() == str(other.pid)
    finally:
        other.terminate()
        other.wait(timeout=10)
        lock.unlink(missing_ok=True)


def test_the_lock_is_released_so_the_next_start_is_clean(data_dir) -> None:
    settings = get_settings()
    lock = settings.data_dir / "serve.lock"
    with _single_instance(settings):
        assert lock.exists()
    assert not lock.exists()
    # And a fresh acquisition works immediately afterwards.
    with _single_instance(settings):
        assert lock.exists()
