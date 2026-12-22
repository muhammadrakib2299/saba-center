"""A start that takes minutes shows that it is alive, and a click in its window does not stop it.

2026-12-22, a fresh clone on a new PC: `start.bat` said *"Downloading dependencies, please wait,
starting project very soon"* and then nothing for eleven minutes, then nothing for seven more
while npm worked. The window looked dead, so it was clicked to see -- and a click in a Windows
console selects text, which holds every program that writes to that window until Esc is pressed.
From then on the start really had stopped, with the title reading *Select npm ci*.

So every long step runs under ``app.server.launch_step``: it says what is running and how long
that usually takes, counts the time, shows the step's newest line, keeps all it wrote in a log,
and keeps a click from holding the window (``app.server.console``) -- while the app itself runs
as well, where one click held the whole server at its next line of log.
"""

from __future__ import annotations

import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

from app.server import console, launch_step
from tests.test_start_bat_loads_the_code_in_its_folder import START_BAT, _code, _section, _text

ROOT = Path(__file__).resolve().parents[1]


class _Window(io.StringIO):
    """A console, as far as the step can tell: it rewrites a line there, and nowhere else."""

    def isatty(self) -> bool:
        return True


def _python(code: str) -> list[str]:
    return [sys.executable, "-c", code]


def _run(command: list[str], tmp_path: Path, out: io.StringIO | None = None, **kwargs):
    out = out if out is not None else io.StringIO()
    code = launch_step.run(
        command,
        say="Installing the packages",
        usually="2 to 10 minutes",
        log=tmp_path / "step.log",
        out=out,
        tick=0.05,
        **kwargs,
    )
    return code, out.getvalue()


# ------------------------------------------------------------------------- one long step


def test_a_step_says_what_it_does_and_how_long_that_usually_takes(tmp_path) -> None:
    code, said = _run(_python("print('fetched')"), tmp_path)

    assert code == 0
    assert "Installing the packages" in said
    assert "2 to 10 minutes" in said
    assert "done" in said


def test_what_a_step_writes_is_kept_in_its_log_and_not_poured_into_the_window(tmp_path) -> None:
    chatter = "import sys; print('to stdout'); print('to stderr', file=sys.stderr)"

    code, said = _run(_python(chatter), tmp_path)

    assert code == 0
    kept = (tmp_path / "step.log").read_text(encoding="utf-8")
    assert "to stdout" in kept and "to stderr" in kept
    assert "to stdout" not in said and "to stderr" not in said


def test_a_step_that_fails_shows_the_end_of_what_it_wrote_and_hands_its_code_back(tmp_path) -> None:
    lines = "; ".join(f"print('line {n}')" for n in range(40))

    code, said = _run(_python(f"{lines}; raise SystemExit(7)"), tmp_path)

    assert code == 7
    assert "line 39" in said, "the reason is at the end"
    assert "line 1\n" not in said, "not all of it"
    assert str(tmp_path / "step.log") in said, "where the whole of it is"


def test_a_crash_is_never_handed_back_as_success(tmp_path) -> None:
    """0xC0000005 does not fit an exit code everywhere; it must not come out as 0."""
    assert launch_step.exit_code(3221225477) != 0
    assert launch_step.exit_code(-9) != 0
    assert launch_step.exit_code(0) == 0
    assert launch_step.exit_code(7) == 7


def test_a_program_that_is_not_there_is_said_in_words(tmp_path) -> None:
    code, said = _run(["no-such-program-anywhere", "ci"], tmp_path)

    assert code != 0
    assert "no-such-program-anywhere" in said
    assert "Traceback" not in said


def test_a_step_runs_in_the_folder_it_is_given(tmp_path) -> None:
    there = tmp_path / "web"
    there.mkdir()

    code, _ = _run(
        _python("import pathlib; pathlib.Path('here').write_text('x')"), tmp_path, folder=there
    )

    assert code == 0
    assert (there / "here").exists()


# A start as Administrator leaves, in pip's own cache, a package it built that a start with
# standard rights may not read (2026-12-22: pyaes, the one package with no ready-made build).
# Every later install without those rights stopped at "[Errno 13] Permission denied", and
# nothing was wrong that installing without the cache does not mend.

_ONCE_MORE = launch_step.Again(
    wrote="Permission denied", with_="--no-cache-dir", say="without the saved downloads"
)


def _installer(tmp_path: Path, *, mended_by: str | None, complaint: str = "Permission denied"):
    """A stand-in for pip: it counts its runs, and fails with ``complaint`` unless it was given
    ``mended_by``."""
    runs = tmp_path / "runs.txt"
    code = (
        "import sys, pathlib\n"
        f"pathlib.Path({str(runs)!r}).open('a').write('run\\n')\n"
        f"if {mended_by!r} in sys.argv:\n"
        "    print('Successfully installed'); sys.exit(0)\n"
        f"print('ERROR: [Errno 13] {complaint}: a saved download'); sys.exit(1)\n"
    )
    return _python(code), lambda: len(runs.read_text().splitlines())


def test_a_failure_that_is_known_and_mendable_is_tried_once_more_with_what_mends_it(
    tmp_path,
) -> None:
    command, runs = _installer(tmp_path, mended_by="--no-cache-dir")

    code, said = _run(command, tmp_path, again=_ONCE_MORE)

    assert code == 0
    assert runs() == 2
    assert "Once more, without the saved downloads" in said
    assert "done" in said
    # Mended is not an alarm: the failed try is one line, not the end of its log.
    assert "The end of what it wrote" not in said
    # ...and both tries are kept, for whoever wants to know what happened.
    kept = (tmp_path / "step.log").read_text(encoding="utf-8")
    assert "Permission denied" in kept and "Successfully installed" in kept


def test_any_other_failure_is_not_tried_again(tmp_path) -> None:
    command, runs = _installer(tmp_path, mended_by=None, complaint="No matching distribution")

    code, said = _run(command, tmp_path, again=_ONCE_MORE)

    assert code == 1
    assert runs() == 1
    assert "Once more" not in said
    assert "The end of what it wrote" in said


def test_a_second_try_that_fails_too_is_said_as_any_failure_is(tmp_path) -> None:
    command, runs = _installer(tmp_path, mended_by=None)

    code, said = _run(command, tmp_path, again=_ONCE_MORE)

    assert code == 1
    assert runs() == 2
    assert "The end of what it wrote" in said
    assert "Permission denied" in said


def test_a_step_that_passed_is_not_run_again_whatever_it_wrote(tmp_path) -> None:
    runs = tmp_path / "runs.txt"
    warned = (
        "import pathlib\n"
        f"pathlib.Path({str(runs)!r}).open('a').write('run\\n')\n"
        "print('WARNING: Permission denied, carried on')\n"
    )

    code, said = _run(_python(warned), tmp_path, again=_ONCE_MORE)

    assert code == 0
    assert len(runs.read_text().splitlines()) == 1
    assert "Once more" not in said


def test_start_bat_can_ask_for_that_second_try_in_its_own_words(tmp_path, capsys) -> None:
    command, runs = _installer(tmp_path, mended_by="--no-cache-dir")

    code = launch_step.main(
        [
            "--say",
            "Installing the Python packages",
            "--usually",
            "a few minutes",
            "--log",
            str(tmp_path / "step.log"),
            "--again-if",
            "Permission denied",
            # With `=`: an argument that begins with two dashes is otherwise read as a name.
            "--again-with=--no-cache-dir",
            "--again-say",
            "without pip's saved downloads",
            "--",
            *command,
        ]
    )

    assert code == 0
    assert runs() == 2
    assert "Once more, without pip's saved downloads" in capsys.readouterr().out


def test_a_second_try_is_asked_for_whole_or_not_at_all(tmp_path) -> None:
    with pytest.raises(SystemExit) as stopped:
        launch_step.main(
            [
                "--say",
                "Installing",
                "--usually",
                "a minute",
                "--log",
                str(tmp_path / "step.log"),
                "--again-if",
                "Permission denied",
                "--",
                *_python("print('never run')"),
            ]
        )
    assert stopped.value.code == 2


def test_in_a_window_the_time_and_the_newest_line_are_rewritten_in_place(tmp_path) -> None:
    slow = "import time; print('Collecting fastapi', flush=True); time.sleep(0.6)"

    code, said = _run(_python(slow), tmp_path, out=_Window())

    assert code == 0
    assert "\r" in said, "one line, rewritten"
    assert "0:00" in said, "the time goes by"
    assert "Collecting fastapi" in said, "and what it is doing now"


def test_pips_lines_are_shown_as_it_writes_them_not_when_its_buffer_fills(
    tmp_path, monkeypatch
) -> None:
    """A Python that writes to a file keeps its lines back until it has 8 KB of them: a hundred
    packages. The step runs it unbuffered, so the line shown is the one it is on."""
    monkeypatch.delenv("PYTHONUNBUFFERED", raising=False)  # the step's to set, not this shell's
    slow = "import time; print('Collecting fastapi'); time.sleep(0.8)"

    _, said = _run(_python(slow), tmp_path, out=_Window())

    assert "Collecting fastapi" in said


def test_outside_a_window_nothing_is_rewritten(tmp_path) -> None:
    """A log of the start, or another program reading it, gets whole lines."""
    slow = "import time; print('Collecting fastapi', flush=True); time.sleep(0.3)"

    _, said = _run(_python(slow), tmp_path)

    assert "\r" not in said
    assert "Collecting fastapi" not in said


def test_the_newest_line_never_wraps_the_window(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(launch_step, "_width", lambda: 40)
    slow = "import time; print('x' * 500, flush=True); time.sleep(0.4)"

    _, said = _run(_python(slow), tmp_path, out=_Window())

    shown = [part for part in said.replace("\n", "\r").split("\r") if "xxx" in part]
    assert shown and all(len(part) < 40 for part in shown)


def test_the_step_needs_nothing_that_is_not_in_python_itself(tmp_path) -> None:
    """It runs while the packages it installs are not there: ``-S`` leaves site-packages out."""
    ours = ["--say", "A step", "--usually", "a moment", "--log", str(tmp_path / "s.log")]
    step = [sys.executable, "-c", "raise SystemExit(3)"]
    done = subprocess.run(
        [sys.executable, "-S", "-m", "app.server.launch_step", *ours, "--", *step],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )

    assert done.returncode == 3, done.stdout + done.stderr
    assert "A step" in done.stdout


# -------------------------------------------------------------------- a click in the window


def test_with_no_console_to_change_nothing_is_changed_and_nothing_fails(monkeypatch) -> None:
    monkeypatch.setattr(console, "_input_handle", lambda: None)

    with console.clicks_ignored():
        pass


@pytest.mark.skipif(sys.platform != "win32", reason="a Windows console is Windows' own")
def test_a_click_does_not_hold_the_window_while_a_step_runs(tmp_path) -> None:
    """On a real console, one of its own with no window: the switch that lets a click select text
    is off while the step runs, and back as it was afterwards."""
    answer = tmp_path / "modes.json"
    ask = f"""
import json, pathlib
from app.server import console
console._set_mode(console._mode() | console.QUICK_EDIT | console.EXTENDED_FLAGS)
before = bool(console._mode() & console.QUICK_EDIT)
with console.clicks_ignored():
    during = bool(console._mode() & console.QUICK_EDIT)
after = bool(console._mode() & console.QUICK_EDIT)
pathlib.Path({str(answer)!r}).write_text(json.dumps([before, during, after]))
"""
    done = subprocess.run(
        [sys.executable, "-c", ask],
        cwd=ROOT,
        creationflags=subprocess.CREATE_NEW_CONSOLE,
        startupinfo=_hidden(),
        timeout=60,
    )

    assert done.returncode == 0
    assert json.loads(answer.read_text()) == [True, False, True]


def _hidden():
    info = subprocess.STARTUPINFO()
    info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    info.wShowWindow = subprocess.SW_HIDE
    return info


def test_the_app_itself_is_not_held_by_a_click_when_start_bat_starts_it(monkeypatch) -> None:
    from app.server import cli, serving

    seen: list[str] = []

    class Ignored:
        def __enter__(self):
            seen.append("clicks ignored")

        def __exit__(self, *_):
            seen.append("put back")

    monkeypatch.setattr(console, "clicks_ignored", Ignored)
    monkeypatch.setattr(cli, "_open_when_listening", lambda *a, **k: None)
    monkeypatch.setattr(serving, "run", lambda *a, **k: seen.append("served"))

    assert cli.main(["serve", "--open"]) == 0
    assert seen == ["clicks ignored", "served", "put back"]

    seen.clear()
    assert cli.main(["serve"]) == 0
    assert seen == ["served"], "a developer's own console is left as it is"


def test_the_tools_download_is_not_held_by_a_click_either(monkeypatch) -> None:
    from app.server import tools_setup

    seen: list[str] = []

    class Ignored:
        def __enter__(self):
            seen.append("clicks ignored")

        def __exit__(self, *_):
            seen.append("put back")

    monkeypatch.setattr(console, "clicks_ignored", Ignored)
    monkeypatch.setattr(tools_setup, "setup", lambda *a, **k: seen.append("fetched"))

    assert tools_setup.main([]) == 0
    assert seen == ["clicks ignored", "fetched", "put back"]


# --------------------------------------------------------------------------- start.bat


def test_every_long_step_of_a_start_runs_under_the_one_that_shows_it() -> None:
    text = _text(START_BAT)
    for routine, command in (
        ("create_venv", "-m venv .venv"),
        ("install_deps", "-m pip install -r requirements.txt"),
        ("npm_ci", "%NPM_EXEC% ci "),
        ("npm_ci", "%NPM_EXEC% install "),
        ("build_ui", "%NPM_EXEC% run build"),
    ):
        lines = [ln for ln in _code(_section(text, routine)).splitlines() if command in ln]
        assert lines, f":{routine} no longer runs {command}"
        for line in lines:
            assert "-m app.server.launch_step --say " in line, line
            assert "--usually " in line and "--log " in line, line
            assert line.index(" -- ") < line.index(command), line


def test_an_install_that_may_not_read_pips_cache_is_tried_once_more_without_it() -> None:
    """Both places that install the packages: a first start, and every start after a change."""
    text = _text(START_BAT)
    for routine in ("create_venv", "install_deps"):
        lines = [
            ln
            for ln in _code(_section(text, routine)).splitlines()
            if "-m pip install -r requirements.txt" in ln
        ]
        assert len(lines) == 1, routine
        ours = lines[0][: lines[0].index(" -- ")]
        assert '--again-if "Permission denied"' in ours, routine
        assert "--again-with=--no-cache-dir " in ours, routine
        assert "--again-say " in ours, routine
        # pip is not given it the first time: the cache is what makes a second install quick.
        assert "--no-cache-dir" not in lines[0][lines[0].index(" -- ") :], routine


def test_a_start_no_longer_says_very_soon_about_minutes() -> None:
    said = [ln for ln in _text(START_BAT).splitlines() if ln.strip().lower().startswith("echo")]
    assert not [ln for ln in said if "very soon" in ln.lower()]


def test_the_first_start_says_how_long_it_takes_and_to_leave_the_window_open() -> None:
    first = _section(_text(START_BAT), "create_venv")
    assert "minutes" in first
    assert "Leave this window open" in first


def test_the_window_has_its_own_name_again_when_npm_is_done() -> None:
    """npm names the window after itself (*npm ci*) and leaves it so."""
    engine = _code(_section(_text(START_BAT), "engine"))
    assert engine.index("call :build_ui") < engine.index("title Saba Center")
    assert engine.index("title Saba Center") < engine.index("app.server.cli serve --open")
