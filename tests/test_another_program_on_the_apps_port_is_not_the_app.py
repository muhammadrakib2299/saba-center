"""A program that is not Saba Center, listening on Saba Center's port (2026-12-22).

Found on a PC where another program had taken 8765 for a few minutes. ``start.bat status`` said
*Saba Center is running*, and a click said *already running* and opened the app's window onto
that program's page. ``:is_running`` took anything that listens for the app: right for an app
that is still starting or too busy to answer, and wrong for a program that gives the app's
health route an answer of its own -- a 404.
"""

from __future__ import annotations

import contextlib
import http.server
import os
import socket
import subprocess
import sys
import threading

import pytest

from tests.test_start_bat_loads_the_code_in_its_folder import START_BAT, _code, _section, _text

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="cmd.exe is Windows' own")

# Every place that takes a listening port for the app, and acts on it.
WAYS_IN = ("normal_running_check", "restart_verb", "open_verb", "status_verb", "stop_server")


class _AnotherProgram(http.server.BaseHTTPRequestHandler):
    """Anything else with a web page: it knows none of the app's addresses."""

    asked: list[tuple[str, str]]

    def _answer(self) -> None:
        self.asked.append((self.command, self.path))
        self.send_error(404)

    do_GET = do_POST = _answer

    def log_message(self, *_args) -> None:
        pass


class _TheApp(_AnotherProgram):
    """Saba Center as the launcher knows it: its health route answers."""

    def do_GET(self) -> None:
        if self.path != "/api/v1/health":
            return self._answer()
        self.asked.append((self.command, self.path))
        body = b'{"status": "ok"}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@contextlib.contextmanager
def _listening(program: type[_AnotherProgram]):
    """``program`` on a port of this PC's choosing: the port, and what it was asked."""
    asked: list[tuple[str, str]] = []
    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0), type("_", (program,), {"asked": asked})
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1], asked
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=10)


def _start_bat(word: str, port: int) -> subprocess.CompletedProcess[str]:
    """The real file, run by the real ``cmd.exe``, with one of the words that start nothing."""
    assert word in ("status", "stop")
    return subprocess.run(
        ["cmd.exe", "/d", "/c", str(START_BAT), word],
        env={**os.environ, "TGSELL_PORT": str(port)},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )


# --------------------------------------------------------------------------- what must not happen


@windows_only
def test_status_does_not_call_another_program_the_app() -> None:
    with _listening(_AnotherProgram) as (port, _):
        said = _start_bat("status", port)

    assert "Saba Center is running" not in said.stdout
    assert f"Port {port} is in use by another program, not Saba Center" in said.stdout
    assert said.returncode == 1
    if "(process " in said.stdout:  # named, where a PowerShell runs to ask Windows
        assert f"(process {os.getpid()})" in said.stdout


@windows_only
def test_stop_asks_nothing_of_a_program_that_is_not_the_app() -> None:
    with _listening(_AnotherProgram) as (port, asked):
        said = _start_bat("stop", port)

    assert "Stopping Saba Center" not in said.stdout
    assert "another program, not Saba Center" in said.stdout
    assert [path for method, path in asked if method == "POST"] == [], "it was told to stop"
    assert said.returncode == 1


def test_no_way_in_acts_on_the_port_before_asking_whose_it_is() -> None:
    """A click, `open` and both restarts open a window onto the port: read, not run."""
    text = _text(START_BAT)
    for place in WAYS_IN:
        lines = [ln.strip() for ln in _code(_section(text, place)).splitlines() if ln.strip()]
        asked = lines.index("call :is_running")
        assert lines[asked + 1] == "if defined NOT_OURS goto :not_ours", place


def test_saying_so_opens_no_window_and_stops_nothing() -> None:
    told = _code(_section(_text(START_BAT), "not_ours"))

    for acted in ("open_window", "stop_and_wait", "ask_for_admin"):
        assert acted not in told, acted
    assert told.strip().splitlines()[-1].strip() == "exit /b 1"
    # A window that a click opened would close on the words: it waits there. A word typed
    # in a command window gets its prompt back.
    assert 'if "%~1"=="" pause' in told


# ------------------------------------------------------------------------ what must still hold


@windows_only
def test_the_app_is_still_the_app() -> None:
    with _listening(_TheApp) as (port, _):
        said = _start_bat("status", port)

    assert f"Saba Center is running: http://127.0.0.1:{port}" in said.stdout
    assert "another program" not in said.stdout
    assert said.returncode == 0


@windows_only
def test_a_port_nobody_listens_on_is_still_nothing_running() -> None:
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        port = taken.getsockname()[1]

    said = _start_bat("status", port)

    assert f"Saba Center is not running on port {port}" in said.stdout
    assert "another program" not in said.stdout
    assert said.returncode == 1


def test_an_app_that_is_starting_or_too_busy_to_answer_is_not_called_another_program() -> None:
    """It gives the health route no answer at all, where another program gives its own. A second
    app started on its port is what `:is_running` has always been there to prevent."""
    text = _text(START_BAT)
    running = [ln.strip() for ln in _code(_section(text, "is_running")).splitlines() if ln.strip()]
    whose = _code(_section(text, "whose_port"))

    # Asked only where something listens and the health route did not answer.
    assert running[-3:] == [
        "call :probe_port",
        "if defined SERVER_UP call :whose_port",
        "goto :eof",
    ]
    assert 'if "%HEALTH_HTTP%"=="000" goto :eof' in whose, "no HTTP answer: starting, or busy"
    assert 'if "%HEALTH_HTTP%"=="200" goto :eof' in whose, "it answered after all"
    assert whose.index('=="000"') < whose.index('set "NOT_OURS=1"')
    assert "--max-time" in whose, "a program that never answers must not hold the start"


def test_no_question_to_the_health_route_waits_for_ever() -> None:
    """A program that takes the connection and never answers held the first question, and the
    start with it: only the second had a limit."""
    lines = START_BAT.read_text(encoding="utf-8").splitlines()
    asked = [line for line in lines if "curl.exe" in line and "/api/v1/health" in line]
    assert len(asked) >= 4
    for line in asked:
        assert "--max-time" in line, line
