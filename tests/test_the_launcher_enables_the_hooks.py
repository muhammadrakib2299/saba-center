"""The launcher points the clone at the pre-commit hook, on every start.

The hook (the secret scan and the formatter, on what is staged) is the first thing CI refuses on
a miss — and it exists on a fresh clone only once somebody has typed `git config core.hooksPath
.githooks`, which was documented inside SESSION.md and nowhere a new machine would read. The
launcher prepares the environment on every start, so it points the clone at the hooks too,
idempotently, and only where there is a clone to point. This lived in `run.cmd` until 2026-11-09,
when the engine was folded into `start.bat`.
"""

from __future__ import annotations

from pathlib import Path

START_BAT = Path(__file__).resolve().parents[1] / "start.bat"


def test_start_bat_points_the_clone_at_the_hooks() -> None:
    text = START_BAT.read_text(encoding="utf-8", errors="replace")
    assert 'if exist ".git" git config core.hooksPath .githooks' in text
    # CRLF is what cmd.exe reads; a single LF line in this file is a silent misparse.
    assert b"\r\n" in START_BAT.read_bytes()
    assert b"core.hooksPath .githooks >nul 2>&1\r\n" in START_BAT.read_bytes()
