"""The installed app's backend runs a command it is given, and serves when given none (A5).

The review of the installed app's first run, 2026-11-25 (the vault review's A5). The recovery
key's note says it opens *a backup on a new PC*. The restore is a command (`tgsell backup
--restore`), and the only program the installer carries is `tgsell-backend.exe`, which ran
``main(["serve"])`` whatever it was given. So a person with the installed app, three backup
files and the key had no way to use them without a source checkout, Python and the command line
set up by hand. It now runs the command it is given, as `tgsell` does; the window starts it with
none (`desktop/main.cjs`), and then it serves as before.
"""

from __future__ import annotations

import faulthandler
import io
import runpy
import sys
import threading
from pathlib import Path

import pytest

from app.server import cli

ENTRY = Path(__file__).resolve().parent.parent / "desktop_backend.py"


def _started_with(monkeypatch, *argv: str) -> list[list[str] | None]:
    """What the bundled entry point asks the command line to do, started with ``argv``."""
    asked: list[list[str] | None] = []

    def main(args: list[str] | None = None) -> int:
        asked.append(args)
        return 0

    monkeypatch.setattr(cli, "main", main)
    monkeypatch.setattr(sys, "argv", [str(ENTRY), *argv])
    # What the entry point turns on for the bundle's console (D239) is the process's: left to
    # run here, it would point the whole suite's crash handler at this test's captured output.
    monkeypatch.setattr(faulthandler, "enable", lambda *args, **kwargs: None)
    monkeypatch.setattr(sys, "stdout", io.StringIO())
    # And the hooks it sets to mask what nothing caught: put back as they were afterwards.
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    with pytest.raises(SystemExit) as ended:
        runpy.run_path(str(ENTRY), run_name="__main__")
    assert ended.value.code == 0
    return asked


def test_the_window_starts_it_with_nothing_and_it_serves(monkeypatch) -> None:
    assert _started_with(monkeypatch) == [["serve"]]


def test_a_command_given_is_the_command_run(monkeypatch) -> None:
    restore = ["backup", "--restore", r"D:\from-backup\app-20261125-101500.db.enc"]
    restore += ["--to", r"C:\Users\pat\AppData\Local\TG Sell Automations\data\app.db"]

    assert _started_with(monkeypatch, *restore) == [restore]
