"""A click on ``start.bat`` gets the project as it is in the folder, not the version already
running (2026-11-09).

``start.bat`` opened the window of a server that was already running and did nothing else. After
an update that window was the old version — the new routes answered 404, the new screens were
never built — and the only way to the update was to stop the app by hand first. Now the launcher
asks the server ``GET /system/code`` and restarts one that is older than its folder; a server too
old to know the route answers 404 and is restarted too. A live sell run would end in a restart,
so then it asks first, and no answer keeps the run going.

The batch files are read, as the other launcher tests do: cmd.exe is not something CI's Linux
runner can run. The server half runs for real.
"""

from __future__ import annotations

import os
import re
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.server.api.routes import window as window_routes
from app.server.domain.states import RunState
from app.server.infra.db import session_scope
from app.server.infra.models import Buyer, SellRun
from app.server.schema import ensure_schema
from app.server.services import code_freshness

ROOT = Path(__file__).resolve().parents[1]
START_BAT = ROOT / "start.bat"

LOCAL = {"host": "127.0.0.1:8765"}
LAN = {"host": "192.168.10.9:8765"}


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _section(text: str, label: str) -> str:
    match = re.search(rf"^:{label}\r?\n(.*?)(?=^:[A-Za-z_]+\r?\n)", text, re.S | re.M)
    assert match, f":{label} is not in the file"
    return match.group(1)


def _code(block: str) -> str:
    return "\n".join(ln for ln in block.splitlines() if not ln.strip().upper().startswith("REM"))


@pytest.fixture
def built(monkeypatch):
    """The interface's build is newer than its source."""
    monkeypatch.setattr(code_freshness.preflight, "ui_state", lambda: ("fresh", 0.0, 0.0))


@pytest.fixture
def server_file(tmp_path, monkeypatch):
    """One file the server runs, and a server that started a minute ago."""
    path = tmp_path / "selling.py"
    path.write_text("# the code\n", encoding="utf-8")
    old = time.time() - 600
    os.utime(path, (old, old))
    monkeypatch.setattr(code_freshness, "_watched", lambda: [path])
    monkeypatch.setattr(code_freshness, "STARTED_AT", time.time() - 60)
    return path


def _touch(path: Path) -> None:
    now = time.time()
    os.utime(path, (now, now))


def _state() -> dict:
    ensure_schema()
    with session_scope() as session:
        return code_freshness.status(session)


# --------------------------------------------------------------------------- the server's answer


def test_a_server_that_started_after_every_file_it_runs_is_up_to_date(built, server_file) -> None:
    answer = _state()
    assert answer["state"] == "up_to_date"
    assert answer["server_changed"] == []
    assert answer["ui"] == "fresh"


def test_a_file_changed_after_the_start_is_an_update(built, server_file) -> None:
    _touch(server_file)
    answer = _state()
    assert answer["state"] == "update_ready"
    assert answer["server_changed"] == ["selling.py"]


def test_an_interface_source_that_moved_past_its_build_is_an_update(
    server_file, monkeypatch
) -> None:
    changed_now = time.time()
    monkeypatch.setattr(code_freshness.preflight, "ui_state", lambda: ("stale", 1.0, changed_now))
    answer = _state()
    assert answer["state"] == "update_ready"
    assert answer["ui"] == "stale"


def test_a_build_that_failed_at_the_start_does_not_restart_every_click(
    server_file, monkeypatch
) -> None:
    # the source was already past the build when the server started: :engine tried, and a
    # restart would only try the same build again
    before_start = code_freshness.STARTED_AT - 30
    monkeypatch.setattr(code_freshness.preflight, "ui_state", lambda: ("stale", 1.0, before_start))
    assert _state()["state"] == "up_to_date"
    monkeypatch.setattr(
        code_freshness.preflight, "ui_state", lambda: ("missing", 0.0, before_start)
    )
    assert _state()["state"] == "up_to_date"


def test_an_update_waits_for_a_live_sell_run(built, server_file) -> None:
    _touch(server_file)
    ensure_schema()
    with session_scope() as session:
        buyer = Buyer(key="freshness", display_name="Freshness", bot_handle="freshness_bot")
        session.add(buyer)
        session.flush()
        run = SellRun(buyer_id=buyer.id, dry_run=False, state=RunState.RUNNING)
        session.add(run)
        session.flush()
        run_id = run.id
    answer = _state()
    assert answer["state"] == "update_busy"
    assert answer["live_runs"] == 1

    with session_scope() as session:
        session.get(SellRun, run_id).state = RunState.COMPLETED
    assert _state()["state"] == "update_ready"


def test_the_server_watches_its_own_code_its_migrations_and_its_requirements() -> None:
    watched = set(code_freshness._watched())
    server = ROOT / "app" / "server"
    assert server / "main.py" in watched
    assert any(path.parent.name == "versions" for path in watched), "the migrations are code too"
    assert ROOT / "requirements.txt" in watched
    assert not any(path.suffix == ".pyc" for path in watched), "Python writes those as it runs"


def test_the_route_answers_this_machine_only(built, server_file) -> None:
    from app.server.main import create_app

    ensure_schema()
    client = TestClient(create_app(), base_url="http://127.0.0.1:8765")
    res = client.get("/api/v1/system/code", headers=LOCAL)
    assert res.status_code == 200
    assert res.json()["state"] == "up_to_date"
    assert set(res.json()) == {"state", "started_at", "server_changed", "ui", "live_runs"}
    assert client.get("/api/v1/system/code", headers=LAN).status_code == 403


# --------------------------------------------------------------------------- start.bat


def test_the_three_words_cannot_be_found_inside_one_another() -> None:
    words = [code_freshness.UP_TO_DATE, code_freshness.UPDATE_READY, code_freshness.UPDATE_BUSY]
    for word in words:
        assert [other for other in words if word in other] == [word], "findstr reads them"


def test_the_launcher_reads_the_servers_own_words() -> None:
    block = _code(_section(_text(START_BAT), "check_code"))
    assert "/api/v1/system/code" in block
    assert window_routes.launcher.prefix + "/code" == "/system/code"
    assert f'findstr /c:"{code_freshness.UP_TO_DATE}"' in block
    assert f'findstr /c:"{code_freshness.UPDATE_READY}"' in block
    assert f'findstr /c:"{code_freshness.UPDATE_BUSY}"' in block
    # a TG Sell older than the route is older than this file — but only one whose health answers
    assert re.search(
        r'"%CODE_HTTP%"=="404" curl\.exe .*?/api/v1/health .*?set "CODE_STATE=update"', block
    )
    assert "--max-time" in block, "a server that hangs does not hang the launcher"


def test_a_click_checks_the_code_before_it_reopens_a_window() -> None:
    block = _code(_section(_text(START_BAT), "normal_running_check"))
    assert block.index("call :check_code") < block.index("call :open_window")
    assert 'if "%CODE_STATE%"=="update" goto :restart_for_update' in block
    assert 'if "%CODE_STATE%"=="busy" goto :update_while_busy' in block


def test_a_live_run_is_the_operators_to_end_and_silence_keeps_it() -> None:
    block = _code(_section(_text(START_BAT), "update_while_busy"))
    assert re.search(r"choice /c YN .*/t \d+ /d N", block), "no answer is No"
    assert "if errorlevel 2 goto :keep_running_version" in block, "N, a timeout or no console (255)"


def test_a_restart_stops_the_old_server_before_the_new_one_starts() -> None:
    text = _text(START_BAT)
    block = _code(_section(text, "restart_running_server"))
    assert block.index("call :stop_and_wait") < block.index("goto :ask_for_admin")
    assert 'if not "%STOP_RESULT%"=="stopped" goto :restart_refused' in block
    # the stop request is written once, for `stop` and both restarts
    assert _code(text).count("/api/v1/system/window/stop") == 1
    assert "call :stop_and_wait" in _code(_section(text, "stop_server"))
    assert 'if /i "%~1"=="restart" goto :restart_verb' in text


def test_start_bat_runs_the_engine_itself() -> None:
    # run.cmd was folded in on 2026-11-09: one file to click, and nothing for it to call.
    assert not (ROOT / "run.cmd").exists()
    text = _text(START_BAT)
    assert "run.cmd" not in _code(text)
    # One statement since 2026-12-22. cmd.exe reads a batch file as it goes: with two lines,
    # the second was read after the app had run, from a file an update had replaced meanwhile
    # (test_a_start_that_was_cut_short_is_mended.py runs it).
    assert _code(_section(text, "ready")).strip().splitlines() == [
        "call :engine & call exit /b %%errorlevel%%",
    ]
    engine = _code(_section(text, "engine"))
    for step in (
        'if exist ".git" git config core.hooksPath .githooks',
        "app.server.preflight deps",
        "app.server.preflight modules",
        "app.server.preflight ui",
        "app.server.preflight settings",
        "app.server.tools_setup",
        "app.server.cli serve --open",
    ):
        assert step in engine, step
    assert (
        engine.index("preflight deps") < engine.index("preflight ui") < engine.index("serve --open")
    )
    for routine in ("install_deps", "install_modules", "build_ui", "find_npm"):
        assert _section(text, routine)
