"""Closing the installed app stops its server the way Ctrl+C does, and the stop counts as asked
for (**D238**).

The window used to end its server outright when it closed: `kill()`, which on Windows is
`TerminateProcess`. None of the server's own stop ran: not the worker's, which gives a task that
is seconds from done the time to finish and writes down that the stop was asked for, and not
the lock's, which `serve` held until then by a pid in a file. The window wrote the worker's mark
itself, and only from `before-quit`, which Electron does not emit when Windows shuts down,
restarts or signs out (install review, startup A2 and A11).

Now the window writes the mark, asks its server to stop (`POST /api/v1/system/shutdown`, this
machine only) and waits for it, and ends it outright only if it is still running twelve seconds
later (`desktop/stop.cjs`, held by `desktop/stop.test.cjs`). Windows ending the session closes
the app the same way.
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
    request, the wait, and only then `kill()`."""
    main = _read("main.cjs")
    quitting = re.search(r'^app\.on\("before-quit".*?^}\);$', main, re.S | re.M)
    assert quitting, "one handler for the app's quit"
    handler = quitting.group(0)
    assert handler.index("writeStopMark(") < handler.index("stopServer(")
    assert "backend.kill()" not in main, "the window ends its server only through stop.cjs"

    stop = _read("stop.cjs")
    body = re.search(r"^async function stopServer\(.*?^}$", stop, re.S | re.M)
    assert body, "one function stops the server"
    steps = body.group(0)
    assert steps.index("askToStop(") < steps.index("exited(") < steps.index("child.kill()")


def test_windows_ending_the_session_closes_the_app_the_same_way() -> None:
    """Electron does not emit `before-quit` when Windows shuts down, restarts or signs out.
    The window hears `session-end` and quits, which runs that handler at once."""
    main = _read("main.cjs")
    ending = re.search(r'\.on\("session-end",.*?\}\);', main, re.S)
    assert ending, "the app hears Windows ending the session"
    assert "app.quit()" in ending.group(0)
    # Not when Windows only asks whether it may: the session can still go on, and a mark left
    # by a stop that never came would forgive the next real crash.
    assert '"query-session-end"' not in main


def test_the_window_s_stop_is_packed_and_tested_by_the_build() -> None:
    import json

    package = json.loads(_read("package.json"))
    script = (ROOT / "scripts" / "build_installer.py").read_text(encoding="utf-8")

    assert "stop.cjs" in package["build"]["files"]
    assert '"stop.test.cjs"' in script
    assert (DESKTOP / "stop.test.cjs").is_file()
