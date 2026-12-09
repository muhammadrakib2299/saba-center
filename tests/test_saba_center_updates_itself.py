"""The installed Saba Center updates itself (the owner, 2026-11-29: "who's user are installed the
saba center exe also they get update new versions workflows").

The ``check_for_update`` job asks the website which version is offered (`center.latest_version`)
and, once a newer one has been out an hour, downloads its installer through this installation's
own session and keeps it only when its size and SHA-256 are the ones named. The bell says it is
ready; *Restart to update* asks the window to install it, and is refused while a selling run is
live. Only the installed app updates itself. These tests run the service against
``tests/fake_center.py``; the window's half is ``desktop/update.test.cjs``.
"""

from __future__ import annotations

import hashlib
import json
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.server import __version__, jobs, lanes
from app.server.config import get_settings
from app.server.infra import center as gateway
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import SettingRow
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import auth, code_freshness, notifications, updates
from app.server.services import center as center_service

HEADERS = {"X-Requested-With": "tg-sell"}
EMAIL = "member@example.test"
PASSWORD = "the-member-passw0rd"
NEWER = "9.9.9"
INSTALLER = b"MZ a synthetic installer of 9.9.9, not a program"


@pytest.fixture(autouse=True)
def _a_fresh_process():
    auth.reset_for_tests()
    center_service.reset_for_tests()
    yield
    auth.reset_for_tests()
    center_service.reset_for_tests()


@pytest.fixture
def installed(monkeypatch):
    """This copy is the installed app: started by its window (D237)."""
    monkeypatch.setenv("TGSELL_WINDOW_SHELL", "electron")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def fake(center_gateway):
    center_gateway.member(EMAIL, PASSWORD)
    return center_gateway


def _signed_in(fake) -> TestClient:
    ensure_schema()
    client = TestClient(create_app(), base_url="http://127.0.0.1:8765")
    answer = client.post(
        "/api/v1/auth/login",
        json={"identifier": EMAIL, "password": PASSWORD, "code": fake.code(EMAIL)},
        headers=HEADERS,
    )
    assert answer.status_code == 200, answer.text
    return client


def _check() -> dict:
    with session_scope() as session:
        return updates.check(session)


def _state() -> dict | None:
    with session_scope() as session:
        return updates.state(session)


def _out_since(hours: float) -> str:
    return (utcnow() - timedelta(hours=hours)).isoformat()


# ------------------------------------------------------------------ fetched, and checked


def test_a_newer_version_out_an_hour_is_fetched_and_checked(installed, fake) -> None:
    client = _signed_in(fake)
    fake.offer(NEWER, INSTALLER, released_at=_out_since(2))

    assert _check() == {"downloaded": NEWER}

    kept = _state()
    assert kept is not None and kept["install"] is False
    assert Path(kept["path"]).read_bytes() == INSTALLER
    assert kept["sha256"] == hashlib.sha256(INSTALLER).hexdigest()
    asked = [request for request in fake.sent if request.url.path.endswith("/update/installer")]
    assert asked and asked[0].headers["authorization"].startswith("DPoP "), "this PC's session"
    said = client.get("/api/v1/system/update").json()
    assert (said["ready"], said["version"], said["install"]) == (True, NEWER, False)
    assert _check() == {"ready": NEWER}, "fetched once"


def test_the_bell_says_it_is_ready(installed, fake) -> None:
    _signed_in(fake)
    fake.offer(NEWER, INSTALLER, released_at=_out_since(2))
    _check()

    with session_scope() as session:
        notice = next(n for n in notifications.collect(session) if n["key"] == "update_ready")

    assert notice["title"] == f"Saba Center {NEWER} is ready"
    assert notice["to"] == "/settings"


def test_a_version_out_less_than_an_hour_waits(installed, fake) -> None:
    """The team's time to withdraw a version that should not have gone out."""
    _signed_in(fake)
    fake.offer(NEWER, INSTALLER, released_at=_out_since(0.25))

    found = _check()

    assert found["waiting"] == NEWER
    assert _state() is None
    assert not any(r.url.path.endswith("/update/installer") for r in fake.sent)


@pytest.mark.parametrize("offered", [__version__, "0.0.1"])
def test_the_same_or_an_older_version_is_not_fetched(installed, fake, offered: str) -> None:
    _signed_in(fake)
    fake.offer(offered, INSTALLER, released_at=_out_since(2))

    assert _check() == {"current": __version__}
    assert _state() is None


def test_nothing_offered_is_nothing_to_fetch(installed, fake) -> None:
    _signed_in(fake)

    assert _check() == {"current": __version__}


def test_an_installer_that_is_not_the_one_named_is_not_kept(installed, fake) -> None:
    _signed_in(fake)
    fake.offer(NEWER, INSTALLER, released_at=_out_since(2), sha256="0" * 64)

    with pytest.raises(gateway.CenterUnreachable, match="SHA-256"):
        _check()

    assert _state() is None
    folder = updates.folder()
    assert not folder.exists() or list(folder.iterdir()) == [], "nothing that looks finished"


# ------------------------------------------------------------------ only the installed app


def test_a_start_bat_install_does_not_update_itself(fake) -> None:
    _signed_in(fake)
    fake.offer(NEWER, INSTALLER, released_at=_out_since(2))

    assert _check() == {"skipped": "only the installed app updates itself"}
    assert not any(r.url.path.endswith("/update") for r in fake.sent)


def test_nobody_signed_in_is_nothing_to_ask(installed, fake) -> None:
    ensure_schema()

    assert _check() == {"skipped": "nobody is signed in here with this PC's key"}


# ------------------------------------------------------------------ restart to update


def test_restart_to_update_asks_the_window_to_install(installed, fake) -> None:
    client = _signed_in(fake)
    fake.offer(NEWER, INSTALLER, released_at=_out_since(2))
    _check()

    asked = client.post("/api/v1/system/update/install", headers=HEADERS)

    assert asked.status_code == 200, asked.text
    assert client.get("/api/v1/system/update").json()["install"] is True


def test_restart_to_update_is_refused_while_a_run_is_live(installed, fake, monkeypatch) -> None:
    """A restart ends a selling run, and a buyer may be waiting on its code."""
    client = _signed_in(fake)
    fake.offer(NEWER, INSTALLER, released_at=_out_since(2))
    _check()
    monkeypatch.setattr(code_freshness, "live_runs", lambda _session: 1)

    asked = client.post("/api/v1/system/update/install", headers=HEADERS)

    assert asked.status_code == 409, asked.text
    assert client.get("/api/v1/system/update").json()["install"] is False


def test_with_no_update_ready_restart_to_update_is_not_found(installed, fake) -> None:
    client = _signed_in(fake)

    assert client.post("/api/v1/system/update/install", headers=HEADERS).status_code == 404
    said = client.get("/api/v1/system/update").json()
    assert (said["ready"], said["path"], said["install"]) == (False, None, False)


def test_once_installed_the_note_and_the_file_are_cleared(installed, fake) -> None:
    """The app that starts after the update is that version: what was kept for it goes."""
    _signed_in(fake)
    folder = updates.folder()
    folder.mkdir(parents=True, exist_ok=True)
    left = folder / f"Saba-Center-Setup-{__version__}.exe"
    left.write_bytes(INSTALLER)
    with session_scope() as session:
        session.add(
            SettingRow(
                key=updates.KEY,
                value=json.dumps({"version": __version__, "path": str(left), "sha256": "x"}),
                updated_by="test",
            )
        )

    assert _state() is None
    assert not left.exists()


# ------------------------------------------------------------------ where it runs


def test_the_job_runs_every_six_hours_and_after_a_sign_in() -> None:
    job = next(job for job in jobs.JOBS if job.kind == "check_for_update")

    assert job.every == timedelta(hours=6)
    assert job.needs_vault is True, "re-armed when the vault opens, so it runs after a sign-in"
    assert jobs.enabled("check_for_update")


def test_the_job_waits_its_turn_in_housekeeping() -> None:
    assert lanes.lane_of("check_for_update").name == "maintenance"


def test_versions_are_ranked_as_semver() -> None:
    assert updates.newer("0.2.3", "0.2.2")
    assert updates.newer("0.10.0", "0.9.9")
    assert updates.newer("1.0.0", "1.0.0-rc.1")
    assert not updates.newer("1.0.0-rc.1", "1.0.0")
    assert not updates.newer("0.2.2", "0.2.2")
    assert not updates.newer("not a version", "0.2.2")


# ------------------------------------------------------------------ before the sign-in (2026-12-09)


def test_update_now_needs_no_sign_in(installed, fake) -> None:
    """The sign-in screen offers a ready update before anybody has signed in: the same file the
    window installs when the app is closed."""
    _signed_in(fake)
    fake.offer(NEWER, INSTALLER, released_at=_out_since(2))
    _check()
    nobody = TestClient(create_app(), base_url="http://127.0.0.1:8765")

    asked = nobody.post("/api/v1/system/update/install", headers=HEADERS)

    assert asked.status_code == 200, asked.text
    assert nobody.get("/api/v1/system/update").json()["install"] is True


def _seen(version: str | None) -> None:
    with session_scope() as session:
        if version is not None:
            session.add(SettingRow(key=updates.SEEN_KEY, value=version, updated_by="test"))


def _note() -> dict | None:
    with session_scope() as session:
        return updates.note_this_version(session)


def test_the_first_start_of_an_update_is_said_once(installed) -> None:
    ensure_schema()
    _seen("0.0.1")

    assert _note() == {"version": __version__, "from": "0.0.1"}
    client = TestClient(create_app(), base_url="http://127.0.0.1:8765")
    said = client.get("/api/v1/system/update").json()
    assert said["installed"] == {"version": __version__, "previous": "0.0.1"}
    assert said["current"] == __version__

    client.post("/api/v1/system/update/installed/seen", headers=HEADERS)

    assert client.get("/api/v1/system/update").json()["installed"] is None
    assert _note() is None, "the next start of the same version is not an update"


def test_a_first_start_with_nothing_seen_is_not_an_update(installed) -> None:
    ensure_schema()

    assert _note() is None
    assert _note() is None


def test_the_update_noted_as_ready_is_this_version_so_this_is_its_first_start(installed) -> None:
    """The update that brings the version note finds none seen: the installer it was noted as
    ready is this version, which says the same."""
    ensure_schema()
    with session_scope() as session:
        session.add(
            SettingRow(
                key=updates.KEY,
                value=json.dumps({"version": __version__, "path": "x.exe", "sha256": "x"}),
                updated_by="test",
            )
        )

    assert _note() == {"version": __version__, "from": None}


def test_the_copy_on_a_server_notes_nothing() -> None:
    ensure_schema()
    _seen("0.0.1")

    assert _note() is None
