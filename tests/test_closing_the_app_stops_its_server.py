"""Closing the installed app stops its server the way Ctrl+C does, and the stop counts as asked
for (**D238**).

The window used to end its server outright when it closed: `kill()`, which on Windows is
`TerminateProcess`. None of the server's own stop ran: not the worker's, which gives a task that
is seconds from done the time to finish and writes down that the stop was asked for, and not
the lock's, which `serve` held until then by a pid in a file. The window wrote the worker's mark
itself, and only from `before-quit`, which Electron does not emit when Windows shuts down,
restarts or signs out; and an installer run over an open copy ended it with no mark at all
(install review, startup A2 and A11, installer A7).

Now the window writes the mark, asks its server to stop (`POST /api/v1/system/shutdown`, this
machine only) and waits for it, and ends it outright only if it is still running sixteen seconds
later, once the whole of the server's own stop has had its time (`desktop/stop.cjs`, held by
`desktop/stop.test.cjs`). Windows ending the session closes
the app the same way, and the installer writes the mark once it has closed an open copy
(`desktop/build/installer.nsh`). How the quit is wired, the mark first, one stop, and a quit
that goes through once the server has stopped, is `desktop/quit.cjs`'s, run by
`desktop/quit.test.cjs`, and `desktop/main.test.cjs` runs an Exit through `main.cjs` itself.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.server import serving, worker
from app.server.main import create_app
from app.server.schema import ensure_schema

ROOT = Path(__file__).resolve().parents[1]
DESKTOP = ROOT / "desktop"
HEADERS = {"X-Requested-With": "tg-sell"}
SHUTDOWN = "/api/v1/system/shutdown"


@pytest.fixture
def stops(monkeypatch) -> list[str]:
    """Every stop the server is asked for, instead of the stop itself."""
    asked: list[str] = []
    monkeypatch.setattr(serving, "stop_server", lambda: asked.append("stop"))
    ensure_schema()
    return asked


def _client(host: str = "127.0.0.1:8765") -> TestClient:
    return TestClient(create_app(), base_url=f"http://{host}")


# ------------------------------------------------------------------------ the server's half


def test_the_window_can_ask_its_server_to_stop(stops) -> None:
    answer = _client().post(SHUTDOWN, headers=HEADERS)

    assert answer.status_code == 200, answer.text
    assert answer.json() == {"ok": True, "action": "stopping"}
    assert stops == ["stop"]


def test_it_is_the_server_s_own_stop_and_nothing_else(stops, monkeypatch) -> None:
    """Not `/system/window/stop`, which is `start.bat`'s: that one also closes a window, and
    ends the process two and a half seconds after it asks, whatever is still running. This one
    touches no window and ends nothing itself; the window waits, and ends the process only
    when the server has not stopped by itself."""
    from app.server.services import window

    def _never(*args, **kwargs):
        raise AssertionError("the shell's stop reached start.bat's")

    monkeypatch.setattr(window, "close_app_window", _never)
    monkeypatch.setattr(window, "_shutdown_later", _never)

    assert _client().post(SHUTDOWN, headers=HEADERS).status_code == 200
    assert stops == ["stop"]


def test_a_page_from_another_site_cannot_stop_it(stops) -> None:
    answer = _client().post(SHUTDOWN, headers={"Origin": "https://somewhere.example"})

    assert answer.status_code == 403
    assert answer.json()["code"] == "request.csrf"
    assert stops == []


def test_another_machine_cannot_stop_it(stops) -> None:
    answer = _client("192.168.1.20:8765").post(SHUTDOWN, headers=HEADERS)

    assert answer.status_code == 403
    assert stops == []


def test_a_get_does_not_stop_it(stops) -> None:
    """A link or an image can make a GET from any page; the stop is a POST alone."""
    assert _client().get(SHUTDOWN).status_code != 200
    assert stops == []


# ------------------------------------------------------------------------ the window's half


def _read(name: str) -> str:
    return (DESKTOP / name).read_text(encoding="utf-8")


def test_the_window_asks_that_route_the_way_the_server_allows() -> None:
    stop = _read("stop.cjs")

    assert f'path: "{SHUTDOWN}"' in stop
    assert 'method: "POST"' in stop
    assert '"X-Requested-With": "tg-sell"' in stop


def test_the_window_writes_the_mark_the_worker_reads() -> None:
    assert f'"{worker.STOP_ASKED_FILE}"' in _read("stop.cjs")


def test_the_window_writes_the_mark_before_it_waits_and_waits_before_it_ends() -> None:
    """In this order: the mark (Windows may end this process the moment a shutdown begins), the
    request, the wait, and only then `kill()`. `quit.test.cjs` runs the quit; this holds that
    the window hands it this mark and this stop."""
    main = _read("main.cjs")
    quit = _read("quit.cjs")
    quitting = re.search(r'^  app\.on\("before-quit".*?^  }\);$', quit, re.S | re.M)
    assert quitting, "one handler for the app's quit"
    handler = quitting.group(0)
    assert handler.index("markTheStop()") < handler.index("stopTheServer(child)")
    assert 'markTheStop: () => writeStopMark(path.join(userDataDirectory(), "data")),' in main
    assert "stopTheServer: (child) => stopServer(child, { host: HOST, port: backendPort })," in main
    for name in ("main.cjs", "quit.cjs", "launch.cjs"):
        assert ".kill(" not in _read(name), "the window ends its server only through stop.cjs"

    stop = _read("stop.cjs")
    body = re.search(r"^async function stopServer\(.*?^}$", stop, re.S | re.M)
    assert body, "one function stops the server"
    steps = body.group(0)
    assert steps.index("askToStop(") < steps.index("exited(") < steps.index("child.kill()")


def test_the_window_waits_for_the_whole_of_the_server_s_own_stop() -> None:
    """The server's own stop is bounded, one wait after the other: uvicorn's for requests still
    open, then the lifespan's for the worker, inside which a running task has its grace. The
    window waited twelve seconds, said to cover that grace, and did only when no request was
    open: with one, the grace began up to five seconds late, and a task in its last seconds was
    ended outright (install review, second pass). It waits for both now, with a second for the
    process to end."""
    from app.server import main

    found = re.search(r"^const STOP_WITHIN_MS = ([\d_]+);$", _read("stop.cjs"), re.M)
    assert found, "one deadline for the stop"
    waits_ms = int(found.group(1).replace("_", ""))

    assert worker.SHUTDOWN_GRACE_SECONDS < main.WORKER_STOP_SECONDS
    own_stop_ms = (serving.SHUTDOWN_TIMEOUT_SECONDS + main.WORKER_STOP_SECONDS) * 1000
    assert waits_ms >= own_stop_ms + 1000
    # And they are the waits the server applies, not two numbers nothing reads.
    applied = serving.config(object(), host="127.0.0.1", port=1).timeout_graceful_shutdown
    assert applied == serving.SHUTDOWN_TIMEOUT_SECONDS
    stop = (ROOT / "app" / "server" / "main.py").read_text(encoding="utf-8")
    assert "timeout=WORKER_STOP_SECONDS" in stop


def test_windows_ending_the_session_closes_the_app_the_same_way() -> None:
    """Electron does not emit `before-quit` when Windows shuts down, restarts or signs out.
    The window hears `session-end` and quits, which runs that handler at once
    (`quit.test.cjs` runs it)."""
    quit = _read("quit.cjs")
    ending = re.search(r'\.on\("session-end",.*?\}\);', quit, re.S)
    assert ending, "the app hears Windows ending the session"
    assert "app.quit()" in ending.group(0)
    assert "closeTheApp({" in _read("main.cjs")
    # Not when Windows only asks whether it may: the session can still go on, and a mark left
    # by a stop that never came would forgive the next real crash.
    for name in ("main.cjs", "quit.cjs"):
        assert '"query-session-end"' not in _read(name)


# ------------------------------------------------------------------------ the installer's half


def test_installing_over_an_open_copy_says_so_and_marks_the_stop() -> None:
    """electron-builder's own check said only that the app *is running*, ended it with
    Stop-Process and wrote nothing. `build/installer.nsh` replaces that check (electron-builder
    reads the file by itself): it says that background work stops, closes the app the same way,
    and writes the mark the app's own Exit writes, into the data folder the window makes."""
    installer = _read("build/installer.nsh")
    check = re.search(r"^!macro customCheckAppRunning$.*?^!macroend$", installer, re.S | re.M)
    assert check, "the installer's own check of a running copy"
    closing = check.group(0)

    assert "Background work stops" in installer
    assert f"\\data\\{worker.STOP_ASKED_FILE}" in installer
    # The data folder the window opens (`datafolder.cjs`), and the name it had until 0.2.4: the
    # copy being closed may be an older one, whose data has not been moved yet.
    main = _read("main.cjs")
    names = _read("datafolder.cjs")
    assert "dataFolder(localAppData)" in main
    assert 'const NAME = "Saba Center";' in names
    assert 'const NAME_BEFORE = "TG Sell Automations";' in names
    assert '"$R2\\${_FOLDER}\\data\\' in installer
    marked = re.search(r"^!macro sabaCenterStopWasAsked$.*?^!macroend$", installer, re.S | re.M)
    assert marked, "the macro that writes the mark"
    assert '!insertmacro sabaCenterStopMarkIn "Saba Center"' in marked.group(0)
    assert '!insertmacro sabaCenterStopMarkIn "TG Sell Automations"' in marked.group(0)
    # Only once the copy is closed: one left open must leave no mark, which would forgive the
    # next real crash.
    assert closing.index("sabaCenterClosed:") < closing.index("sabaCenterStopWasAsked")
    assert closing.count("sabaCenterStopWasAsked") == 1
    # What electron-builder declares only for its own check, declared here for this one.
    assert '!include "getProcessInfo.nsh"' in installer
    assert re.search(r"^Var pid$", installer, re.M)


def test_the_installer_marks_the_stop_only_of_a_server_still_running() -> None:
    """The window writes the mark only while its server is still running: one that died by
    itself is a crash, and must count. The installer wrote it whenever it closed anything, so a
    person who met *Saba Center stopped* and ran the installer to put it right had that crash
    forgiven, and on its last try the task that brought it down was handed out again rather
    than filed dead (install review, second pass). It looks for the server where the window
    starts it, after the box and before anything is closed, and marks only a stop of one that
    was running."""
    installer = _read("build/installer.nsh")
    check = re.search(r"^!macro customCheckAppRunning$.*?^!macroend$", installer, re.S | re.M)
    assert check, "the installer's own check of a running copy"
    closing = check.group(0)
    look = re.search(
        r"^!macro sabaCenterServerIsRunning _RETURN$.*?^!macroend$", installer, re.S | re.M
    )
    assert look, "the installer's look for the server"
    looking = look.group(0)

    # Where the window starts it: the program's resources\backend\tgsell-backend.exe.
    main = _read("main.cjs")
    assert '"tgsell-backend.exe"' in main
    assert 'path.join(process.resourcesPath, "backend")' in main
    assert "'$INSTDIR\\resources\\backend\\tgsell-backend.exe'" in looking
    # Both ways electron-builder looks for the app: PowerShell where it may run, tasklist where
    # not, for this Windows user's processes, as electron-builder's does for an install of one.
    assert "${if} $IsPowerShellAvailable == 0" in looking
    assert '/FI "USERNAME eq %USERNAME%" /FI "IMAGENAME eq tgsell-backend.exe"' in looking
    assert looking.count("Pop ${_RETURN}") == 2

    looked = closing.index("!insertmacro sabaCenterServerIsRunning $sabaCenterServerRan")
    assert closing.index("sabaCenterClose:") < looked < closing.index("!insertmacro KILL_PROCESS")
    marked = closing[closing.index("sabaCenterClosed:") :]
    assert re.search(
        r"\$\{if\} \$sabaCenterServerRan == 0\s+!insertmacro sabaCenterStopWasAsked\s+\$\{endIf\}",
        marked,
    )
    assert re.search(r"^Var sabaCenterServerRan$", installer, re.M)


def test_the_box_says_what_cancel_does() -> None:
    """Cancel quits before anything is put in or taken out: the box said only *Cancel to
    leave it open*, and that the app would be closed *to update it* when the same version or
    an older one was being installed (install review, second pass)."""
    installer = _read("build/installer.nsh")
    boxes = re.findall(r'^  !define SABA_CENTER_IS_OPEN "(.*)"$', installer, re.M)
    assert len(boxes) == 2, "one for the uninstaller, one for the installer"
    uninstalling, installing = boxes

    assert "Cancel to leave it open and uninstall nothing" in uninstalling
    assert "Cancel to leave it open and install nothing" in installing
    assert not [box for box in boxes if "update" in box]
    check = re.search(r"^!macro customCheckAppRunning$.*?^!macroend$", installer, re.S | re.M)
    assert check
    assert re.search(
        r'MessageBox MB_OKCANCEL\|MB_ICONEXCLAMATION "\$\{SABA_CENTER_IS_OPEN\}" /SD IDOK '
        r"IDOK sabaCenterClose\s+Quit",
        check.group(0),
    )


def test_the_installer_s_part_is_plain_ascii() -> None:
    """NSIS reads an include in the build machine's code page."""
    assert (DESKTOP / "build" / "installer.nsh").read_bytes().isascii()


def test_the_window_s_stop_is_packed_and_tested_by_the_build() -> None:
    import json

    package = json.loads(_read("package.json"))
    script = (ROOT / "scripts" / "build_installer.py").read_text(encoding="utf-8")

    for module in ("stop", "quit"):
        assert f"{module}.cjs" in package["build"]["files"]
        assert f'"{module}.test.cjs"' in script
        assert (DESKTOP / f"{module}.test.cjs").is_file()
