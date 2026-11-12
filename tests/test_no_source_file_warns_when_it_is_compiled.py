"""No Python file of this project warns when Python compiles it.

`start.bat` runs ``python -m app.server.tools_setup`` on every start. On a new PC — a fresh
clone, nothing compiled yet — one of the first lines in the start window would have been:

    tools_setup.py:1: SyntaxWarning: invalid escape sequence '\\`'

A backslash before a backtick in the module's docstring (``tools\\`` written with one
backslash). It changes nothing the app does. But it is the first thing a person sees on a new
machine, it reads like a fault, and Python has said it will one day refuse such a string
rather than warn about it.

Found by cloning the project from GitHub and starting it the way `start.bat` does, on
2026-11-12. The test suite had printed it too, among its warnings, on a run with nothing
compiled; a warning in a summary is read by nobody, so this makes it a failure.
"""

from __future__ import annotations

import warnings
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

#: Where this project's Python lives. Not the virtualenv, not the interface's packages.
ROOTS = ("app", "scripts", "tests")
NOT_OURS = {"node_modules", "__pycache__", ".venv", "venv"}


def _our_python_files() -> list[Path]:
    files = list(REPO.glob("*.py"))
    for root in ROOTS:
        files += [
            path
            for path in (REPO / root).rglob("*.py")
            if not NOT_OURS.intersection(path.relative_to(REPO).parts)
        ]
    return sorted(files)


def test_no_python_file_warns_when_it_is_compiled() -> None:
    files = _our_python_files()
    assert len(files) > 300, "almost no files were found; the test is not looking"

    warned = []
    for path in files:
        source = path.read_text(encoding="utf-8")
        with warnings.catch_warnings():
            # A SyntaxWarning made an error is raised as a SyntaxError, at the line it is on.
            warnings.simplefilter("error", SyntaxWarning)
            try:
                compile(source, str(path), "exec")
            except SyntaxError as refused:
                warned.append(f"{path.relative_to(REPO)}:{refused.lineno}: {refused.msg}")

    assert warned == []
