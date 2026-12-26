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
import logging
import os
import runpy
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from test_a_new_recovery_key_retires_the_old_one_here import OWNER, PASSWORD, _the_owner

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
    monkeypatch.setattr(sys, "unraisablehook", sys.unraisablehook)
    monkeypatch.setattr(logging.Handler, "handleError", logging.Handler.handleError)
    with pytest.raises(SystemExit) as ended:
        runpy.run_path(str(ENTRY), run_name="__main__")
    assert ended.value.code == 0
    return asked


def test_the_window_starts_it_with_nothing_and_it_serves(monkeypatch) -> None:
    assert _started_with(monkeypatch) == [["serve"]]


def test_a_command_given_is_the_command_run(monkeypatch) -> None:
    restore = ["backup", "--restore", r"D:\from-backup\app-20261125-101500.db.enc"]
    restore += ["--to", r"C:\Users\pat\AppData\Local\Saba Center\data\app.db"]

    assert _started_with(monkeypatch, *restore) == [restore]


def test_it_really_restores_a_backup_with_the_recovery_key_on_a_pc_with_nothing(
    center_gateway, tmp_path, monkeypatch
) -> None:
    """The whole of it, as a person with three files and the key does it: a program of its own,
    an empty data folder, the key given as it is asked for. The tests above stop at the command."""
    from app.server.config import get_settings
    from app.server.infra import secrets as vault_keys
    from app.server.infra.secrets import secret_box
    from app.server.services import auth, backup

    # The program is not told of the tests' cheap keys (`conftest`), so this one costs in full.
    monkeypatch.setattr(vault_keys, "ARGON_TIME_COST", 3)
    monkeypatch.setattr(vault_keys, "ARGON_MEMORY_KIB", 64 * 1024)
    monkeypatch.setattr(vault_keys, "ARGON_PARALLELISM", 2)
    center_gateway.member(OWNER, PASSWORD)
    _, key = _the_owner(center_gateway)
    report = backup.run_backup()
    data = tmp_path / "new-pc" / "data"
    target = data / "app.db"
    secret_box.lock()
    auth.reset_for_tests()

    done = subprocess.run(
        [
            sys.executable,
            str(ENTRY),
            "backup",
            "--restore",
            report["database"],
            "--to",
            str(target),
        ],
        env={
            **os.environ,
            "TGSELL_DATA_DIR": str(data),
            "TGSELL_PASSPHRASE": key,
            "PYTHONUTF8": "1",
        },
        cwd=tmp_path,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=110,
    )

    assert done.returncode == 0, done.stdout[-1500:] + done.stderr[-1500:]
    assert key not in done.stdout + done.stderr
    assert target.read_bytes()[:16] == b"SQLite format 3\x00"
    assert target.stat().st_size >= get_settings().db_path.stat().st_size // 2
