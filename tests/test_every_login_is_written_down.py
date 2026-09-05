"""Every sign-in attempt is a row, and the sums a person or an owner reads off them add up.

Success, failure, a lockout, an unknown name — one row each, with the address and the device
it came from, the reason when it failed, and the sign-out stamped back onto the row that
opened the session. The counters on the person's row agree with the table.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import LoginEvent, User
from app.server.services import auth, login_history
from app.server.worker import run_once
from tests.conftest import TEST_PASSPHRASE

CSRF = {"X-Requested-With": "tg-sell"}
BASE = "http://127.0.0.1:8765"
TEST_OWNER_PASSWORD = "Keeper-Pass-2026-x1"
TEST_MEMBER_PASSWORD = "Crew-Pass-2026-x3"
CHROME = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/128.0.0.0 Safari/537.36"
)


@pytest.fixture()
def owner(client: TestClient) -> TestClient:
    client.post("/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF)
    client.post(
        "/api/v1/auth/claim",
        json={
            "username": "owner",
            "email": "owner@example.com",
            "phone": "+44 7911 123456",
            "password": TEST_OWNER_PASSWORD,
        },
        headers=CSRF,
    )
    client.post(
        "/api/v1/users",
        json={
            "username": "sam",
            "email": "sam@example.com",
            "password": TEST_MEMBER_PASSWORD,
            "must_change_password": False,
        },
        headers=CSRF,
    )
    return client


def _login(client: TestClient, identifier: str, password: str, ua: str = CHROME):
    return client.post(
        "/api/v1/auth/login",
        json={"identifier": identifier, "password": password},
        headers={**CSRF, "User-Agent": ua},
    )


def _rows() -> list[LoginEvent]:
    with session_scope() as session:
        return list(session.query(LoginEvent).order_by(LoginEvent.id).all())


def test_a_successful_sign_in_is_recorded_with_where_it_came_from(owner) -> None:
    sam = TestClient(owner.app, base_url=BASE)
    assert _login(sam, "SAM@example.com", TEST_MEMBER_PASSWORD).status_code == 200
    row = _rows()[-1]
    assert row.status.value == "success"
    assert row.username == "sam"
    assert row.email == "sam@example.com"
    assert row.identifier == "sam@example.com"
    assert row.ip
    assert row.browser.startswith("Chrome")
    assert row.os == "Windows"
    assert row.device == "desktop"
    assert row.session_id
    assert row.logout_at is None

    with session_scope() as session:
        user = session.query(User).filter_by(username_key="sam").one()
        assert user.login_count == 1
        assert user.first_login_at is not None
        assert user.last_login_at is not None
        assert user.last_login_ip == row.ip


def test_a_failure_is_recorded_with_its_reason_and_never_the_password(owner) -> None:
    sam = TestClient(owner.app, base_url=BASE)
    assert _login(sam, "sam", "wrong-one-99").status_code == 401
    assert _login(sam, "ghost", "wrong-one-99").status_code == 401
    rows = _rows()[-2:]
    assert rows[0].status.value == "failed" and rows[0].reason == "bad_password"
    assert rows[0].user_id is not None
    assert rows[1].status.value == "failed" and rows[1].reason == "unknown_user"
    assert rows[1].user_id is None and rows[1].identifier == "ghost"
    for row in rows:
        for column in ("identifier", "username", "email", "user_agent", "reason", "ip"):
            assert "wrong-one-99" not in (getattr(row, column) or "")
    with session_scope() as session:
        user = session.query(User).filter_by(username_key="sam").one()
        assert user.failed_login_count == 1
        assert user.last_failed_at is not None


def test_signing_out_stamps_the_row_that_opened_the_session(owner) -> None:
    sam = TestClient(owner.app, base_url=BASE)
    _login(sam, "sam", TEST_MEMBER_PASSWORD)
    sam.post("/api/v1/auth/logout", headers=CSRF)
    row = [r for r in _rows() if r.username == "sam" and r.status.value == "success"][-1]
    assert row.logout_at is not None
    assert row.logout_reason == "logout"


def test_the_persons_own_activity_is_theirs_alone(owner) -> None:
    sam = TestClient(owner.app, base_url=BASE)
    _login(sam, "sam", "nope-nope-1")
    _login(sam, "sam", TEST_MEMBER_PASSWORD)
    activity = sam.get("/api/v1/me/login-activity")
    assert activity.status_code == 200, activity.text
    body = activity.json()
    assert body["stats"]["username"] == "sam"
    assert body["stats"]["total_success"] == 1
    assert body["stats"]["total_failed"] == 1
    assert body["stats"]["last_failed_reason"] == "bad_password"
    assert body["stats"]["last_success_ip"]
    assert body["stats"]["first_login_at"] == body["stats"]["last_success_at"]
    assert body["stats"]["account_created_at"]
    assert {row["username"] for row in body["recent"]} == {"sam"}
    assert body["stats"]["recent_devices"][0]["browser"].startswith("Chrome")
    assert len(body["sessions"]) == 1 and body["sessions"][0]["current"] is True
    # Thirty days, oldest first, every day present — and today carries both attempts.
    daily = body["stats"]["daily"]
    assert len(daily) == 30
    assert daily == sorted(daily, key=lambda d: d["day"])
    assert daily[-1]["success"] == 1 and daily[-1]["failed"] == 1
    assert all(d["success"] == 0 and d["failed"] == 0 for d in daily[:-1])


def test_the_owner_reads_everyones_history_and_the_totals(owner) -> None:
    sam = TestClient(owner.app, base_url=BASE)
    _login(sam, "sam", "nope-nope-1")
    _login(sam, "sam", TEST_MEMBER_PASSWORD)
    _login(sam, "ghost", "nope-nope-1")

    everything = owner.get("/api/v1/login-history").json()
    assert everything["total"] >= 4  # the owner's own claim sign-in, and sam's three
    failed = owner.get("/api/v1/login-history", params={"status": "failed"}).json()
    assert failed["total"] == 2
    assert {row["reason"] for row in failed["items"]} == {"bad_password", "unknown_user"}
    ghosts = owner.get("/api/v1/login-history", params={"q": "ghost"}).json()
    assert ghosts["total"] == 1

    with session_scope() as session:
        sam_id = session.query(User).filter_by(username_key="sam").one().id
    theirs = owner.get(f"/api/v1/users/{sam_id}/login-history").json()
    assert theirs["total"] == 2
    stats = owner.get(f"/api/v1/users/{sam_id}/login-stats").json()
    assert stats["total_success"] == 1 and stats["total_failed"] == 1

    overview = owner.get("/api/v1/login-history/stats").json()
    assert overview["failed_24h"] == 2
    assert overview["unknown_names_7d"] == 1
    assert overview["people_signed_in_7d"] == 2
    assert overview["success_total"] >= 2


def test_a_lockout_is_its_own_kind_of_row(owner) -> None:
    sam = TestClient(owner.app, base_url=BASE)
    for _ in range(auth._limits()[0]):
        _login(sam, "sam", "nope-nope-1")
    assert _login(sam, "sam", TEST_MEMBER_PASSWORD).status_code == 429
    statuses = [r.status.value for r in _rows() if r.identifier == "sam"]
    assert statuses[-1] == "locked"
    assert statuses.count("failed") == auth._limits()[0]
    stats = owner.get("/api/v1/login-history/stats").json()
    assert stats["locked_24h"] == 1


def test_old_attempts_are_pruned_by_the_daily_job_and_the_totals_stay(owner) -> None:
    sam = TestClient(owner.app, base_url=BASE)
    _login(sam, "sam", TEST_MEMBER_PASSWORD)
    with session_scope() as session:
        old = session.query(LoginEvent).filter_by(username="sam").one()
        old.at = utcnow() - timedelta(days=400)
        recent_count = session.query(LoginEvent).count()

    from app.server.worker import enqueue

    with session_scope() as session:
        enqueue(session, "prune_login_history", {})
    assert run_once() is True
    with session_scope() as session:
        assert session.query(LoginEvent).count() == recent_count - 1
        user = session.query(User).filter_by(username_key="sam").one()
        assert user.login_count == 1, "the counter outlives the row"
        assert login_history.stats_for(session, user)["total_success"] == 1


def test_the_setting_that_governs_retention_is_a_site_setting(owner) -> None:
    rows = owner.get("/api/v1/settings").json()
    keys = {row["key"]: row for row in rows}
    assert keys["login_history_days"]["value"] == 365
    assert keys["login_max_failures"]["value"] == 5
    assert keys["login_lockout_minutes"]["value"] == 15
    changed = owner.put("/api/v1/settings/login_max_failures", json={"value": 3}, headers=CSRF)
    assert changed.status_code == 200
    assert auth._limits()[0] == 3
