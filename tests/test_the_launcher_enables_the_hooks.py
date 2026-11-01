"""The pre-commit hook is not opt-in.

`.githooks/pre-commit` runs the secret scan and the formatter on what is staged — the two
things CI refuses first — and it exists on a fresh clone only once somebody has typed
`git config core.hooksPath .githooks`, which was documented inside SESSION.md and nowhere a
new machine would read. `run.cmd` prepares the environment on every start; it points the
clone at the hooks too, idempotently, and only where there is a clone to point.
"""

from __future__ import annotations

from pathlib import Path

RUN_CMD = Path(__file__).resolve().parents[1] / "run.cmd"


def test_run_cmd_points_the_clone_at_the_hooks() -> None:
    text = RUN_CMD.read_text(encoding="utf-8", errors="replace")
    assert 'if exist ".git" git config core.hooksPath .githooks' in text
    # CRLF is what cmd.exe reads; a single LF line in this file is a silent misparse.
    assert b"\r\n" in RUN_CMD.read_bytes()
    assert b"core.hooksPath .githooks >nul 2>&1\r\n" in RUN_CMD.read_bytes()
