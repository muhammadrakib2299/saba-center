"""The startup window says what it waits for, and comes forward when the app is opened again
(install review, startup A9; the owner's photo 2).

It said *Starting…* and nothing else for as long as the server took, up to two minutes: a first
start runs every migration while an antivirus scans a bundle it has never seen. One line that
never changed looked like an app that had hung. And a second click on the shortcut in that time
did nothing at all: the running copy brought its main window forward, and there was none yet.

Now it says *Starting the local service…*, after fifteen seconds that it still is (on a first
start, that it is preparing the database), and after a minute that an antivirus can slow a first
start. The words and the page are `desktop/startup.cjs`'s (`desktop/startup.test.cjs`), and
the wait and a second start's bringing the window forward are `desktop/launch.cjs`'s
(`desktop/launch.test.cjs`); this holds that the window uses them.
"""

from __future__ import annotations

import re
from pathlib import Path

from app.server.config import Settings

ROOT = Path(__file__).resolve().parents[1]
MAIN = ROOT / "desktop" / "main.cjs"
LAUNCH = ROOT / "desktop" / "launch.cjs"


def _main() -> str:
    return MAIN.read_text(encoding="utf-8")


def _function(name: str) -> str:
    found = re.search(rf"^(?:async )?function {name}\(.*?^}}$", _main(), re.S | re.M)
    assert found, f"main.cjs has one function {name}"
    return found.group(0)


def test_the_wait_says_on_the_startup_window_what_it_waits_for() -> None:
    wait = _function("waitForBackend")

    assert "sayOnTheSplash(splashLine(Date.now() - backendStartedAt, { firstStart }))" in wait


def test_a_first_start_is_one_with_no_database_yet() -> None:
    start = _function("startBackend")

    assert 'firstStart = !fs.existsSync(path.join(dataDirectory, "app.db"))' in start
    assert Settings(data_dir=Path("data")).db_path.name == "app.db", "where the server keeps it"
    assert start.index("firstStart =") < start.index("startServer("), "looked at before it is made"


def test_the_page_is_the_one_that_says_a_line_and_runs_nothing() -> None:
    main = _main()

    assert "SPLASH_HTML" not in main, "one page, in startup.cjs"
    say = _function("sayOnTheSplash")
    assert "const page = splashPage(line, { still });" in say
    assert "splashWindow.loadURL(page)" in say
    assert "javascript: false" in _function("showSplash")


def test_opening_the_app_again_while_it_starts_brings_the_startup_window_forward() -> None:
    main = _main()
    handler = re.search(r'app\.on\("second-instance", \(\) =>.*?^  \);$', main, re.S | re.M)
    assert handler, "one handler for a second start"
    body = handler.group(0)
    assert "closing.openedAgain(" in body, "while it closes, it opens again once it has gone"
    assert "bringForward({ mainWindow, splash: splashWindow })" in body

    launch = LAUNCH.read_text(encoding="utf-8")
    forward = re.search(r"^function bringForward\(.*?^}$", launch, re.S | re.M)
    assert forward, "one function brings a window forward"
    splash = forward.group(0)[forward.group(0).index("if (alive(splash)") :]
    assert "asking" not in forward.group(0), "a failed start's question comes forward with it"
    for step in ("splash.restore()", "splash.show()", "splash.focus()"):
        assert step in splash
    assert forward.group(0).index("alive(mainWindow)") < forward.group(0).index("alive(splash)")


def test_a_failed_start_s_question_is_the_startup_window_s() -> None:
    """Modal to the startup window, which stays under it and says it too, so its taskbar button
    and a second start bring the question forward (second pass). It stood alone over a hidden
    startup window before, and could sit behind other windows with nothing to bring it back."""
    asking = _function("sayWhyAndAsk")

    assert "parent: () => mainWindow || splashWindow" in asking
    assert "sayOnTheSplash(words.message, { still: true })" in asking
    launch = LAUNCH.read_text(encoding="utf-8")
    start = re.search(r"^function theStart\(.*?^}$", launch, re.S | re.M)
    assert start, "one function runs the start"
    assert ".hide()" not in start.group(0), "the startup window is not hidden for the question"
