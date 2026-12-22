"""`start.bat` after something went wrong with the start before it (2026-12-22, a new PC).

* **A first start closed half-way** left a ``.venv`` with a Python and no pip in it. Every start
  after it said *check your internet connection* and stopped at ``No module named sqlalchemy``:
  nothing looked at the environment itself, and only deleting ``.venv`` by hand helped.
* **Every start searched the whole PC for Python**, with one that works in ``.venv`` already:
  about twenty seconds on a PC whose PATH holds a newer Python than this project takes.
* **An update that replaces ``start.bat`` while the app runs** left its open window reading the
  new file from the old place in it. ``cmd.exe`` reads a batch file as it goes, so when the app
  was stopped the window ran whatever stood at that byte.
"""

from __future__ import annotations

import subprocess
import sys

import pytest

from tests.test_start_bat_loads_the_code_in_its_folder import START_BAT, _code, _section, _text

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="cmd.exe is Windows' own")

# ------------------------------------------------------- the environment of an earlier start


def test_the_environment_an_earlier_start_made_is_asked_before_the_pc_is_searched() -> None:
    text = _text(START_BAT)
    start = _code(_section(text, "after_running_check"))
    assert start.index("call :take_venv") < start.index("if not defined PYTHON call :find_python")
    # By the same question every other Python is asked: does it run, and is it 3.12 to 3.14?
    take = _code(_section(text, "take_venv"))
    assert (
        'if exist ".venv\\Scripts\\python.exe" call :try_python .venv\\Scripts\\python.exe' in take
    )


def test_an_environment_without_its_pip_is_made_again_before_anything_is_installed() -> None:
    deps = _code(_section(_text(START_BAT), "install_deps"))
    asked = deps.index(".venv\\Scripts\\python.exe -m pip --version")
    mended = deps.index("if %errorlevel% NEQ 0 call :remake_venv")
    installed = deps.index("-m pip install -r requirements.txt")
    assert asked < mended < installed


def test_it_is_made_again_by_another_python_than_its_own() -> None:
    """Windows does not delete a program that is running, so ``.venv``'s own Python cannot
    clear the folder it stands in."""
    remake = _code(_section(_text(START_BAT), "remake_venv"))
    forgotten = remake.index('set "PYTHON="')
    found = remake.index("call :find_python")
    made = remake.index("%PYTHON% -m venv --clear .venv")
    assert forgotten < found < made
    assert "if not defined PYTHON" in remake[found:made], "a PC with no other Python is offered one"


# --------------------------------------------------------------- an update while the app runs


def _serve_statement() -> str:
    engine = _section(_text(START_BAT), "engine")
    return engine[engine.index(".venv\\Scripts\\python.exe -m app.server.cli serve") :]


def test_nothing_of_the_file_is_read_after_the_app_has_run() -> None:
    """One statement each: ``cmd.exe`` has read it whole before it runs any of it."""
    ready = _code(_section(_text(START_BAT), "ready")).strip()
    # Not a bare `exit /b`: after `&` on the file's own level it ends the file with 0, whatever
    # the app's exit code was. The run below holds both halves.
    assert ready == "call :engine & call exit /b %%errorlevel%%"
    lines = [ln.rstrip() for ln in _code(_serve_statement()).splitlines() if ln.strip()]
    assert lines[0].endswith("&& exit /b 0 || ("), lines[0]
    assert lines[-2:] == ["  exit /b", ")"], "every way out is inside the block"


@windows_only
@pytest.mark.parametrize("status", [0, 3, -65536])
def test_an_update_while_the_app_runs_leaves_the_old_window_nothing_to_misread(
    tmp_path, status
) -> None:
    """The real lines, run by the real ``cmd.exe``, with an "app" that replaces the batch file
    under it and ends with ``status`` -- a crash's negative one as well."""
    batch = tmp_path / "start.bat"
    app = tmp_path / "app.py"
    app.write_text(
        "import pathlib, sys\n"
        f"pathlib.Path({str(batch)!r}).write_bytes(b'echo MISREAD\\r\\n' * 4000)\n"
        f"sys.exit({status})\n",
        encoding="utf-8",
    )
    statement = _serve_statement()
    served = statement.index(" && ")
    lines = [
        "@echo off",
        _code(_section(_text(START_BAT), "ready")).strip(),
        ":engine",
        f'"{sys.executable}" "{app}"' + statement[served:],
    ]
    batch.write_bytes("\r\n".join("\n".join(lines).splitlines()).encode("utf-8") + b"\r\n")

    done = subprocess.run(
        ["cmd.exe", "/d", "/c", str(batch)],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )

    assert "MISREAD" not in done.stdout + done.stderr
    assert done.returncode == status % 2**32, "the app's own exit code is the file's"
    assert ("Saba Center stopped" in done.stdout) == (status != 0)
