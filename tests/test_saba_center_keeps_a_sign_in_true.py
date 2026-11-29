"""A sign-in through Saba Center stays true while the app is open (**D115**, A6).

The gateway checks a sign-in once; a session here can last all day. So every five minutes the
``center_keep_alive`` job asks it again about everybody signed in — and a team manager switching
Saba Center off for a member, or suspending them, signs them out here within minutes rather than at
their next sign-in. Seven days without an answer sign them out too. These tests run the job's
own function against ``tests/fake_center.py``.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.server import jobs, lanes
from app.server.infra import center as gateway
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import AuditEvent, User
from app.server.infra.secrets import secret_box
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import auth, center_keepalive
from app.server.services import center as center_service

HEADERS = {"X-Requested-With": "tg-sell"}
EMAIL = "member@example.test"
PASSWORD = "the-member-passw0rd"


@pytest.fixture(autouse=True)
def _a_fresh_process():
    auth.reset_for_tests()
    center_service.reset_for_tests()
    yield
    auth.reset_for_tests()
    center_service.reset_for_tests()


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


def _run() -> dict:
    with session_scope() as session:
        return center_keepalive.run(session)


def _user() -> User:
    with session_scope() as session:
        user = session.scalar(select(User).where(User.email_key == EMAIL))
        session.expunge(user)
        return user


def _signed_out_events() -> list[dict]:
    with session_scope() as session:
        return [
            row.after
            for row in session.scalars(
                select(AuditEvent).where(AuditEvent.action == "auth.center_signed_out")
            )
        ]


def _signed_out_notes() -> list[str]:
    """The same events as a person reads them in the activity log."""
    with session_scope() as session:
        return [
            row.note or ""
            for row in session.scalars(
                select(AuditEvent).where(AuditEvent.action == "auth.center_signed_out")
            )
        ]


# ------------------------------------------------------------------ the gateway says no


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"switched_on": False}, "center_forbidden"),
        ({"suspended": True}, "center_account_suspended"),
    ],
)
def test_switched_off_or_suspended_on_the_website_is_signed_out_here(fake, change, reason) -> None:
    """``/me`` stops answering for the token (401), and the refresh — the gateway's own re-check
    of the account and the switch — says why."""
    client = _signed_in(fake)
    for key, value in change.items():
        setattr(fake.members[EMAIL], key, value)

    report = _run()

    assert report["signed_out"] == 1
    assert client.get("/api/v1/auth/session").json()["authenticated"] is False
    assert auth.signed_in_people() == set()
    assert _user().center_refresh_enc is None
    (event,) = _signed_out_events()
    assert event == {"reason": reason, "sessions": 1}
    # D116: this app is Saba Center, so the note calls the gateway "the sign-in server".
    (note,) = _signed_out_notes()
    assert "sign-in server" in note and "Saba Center" not in note, note


def test_a_refusal_at_the_refresh_signs_out_too(fake) -> None:
    """The access token has run out; the refresh is the gateway's re-check, and it says no."""
    client = _signed_in(fake)
    center_service._access.clear()  # the access token's ten minutes are up
    fake.members[EMAIL].switched_on = False

    assert _run()["signed_out"] == 1
    assert client.get("/api/v1/auth/session").json()["authenticated"] is False
    assert _signed_out_events()[0]["reason"] == "center_forbidden"


def test_a_session_ended_on_the_website_is_ended_here(fake) -> None:
    client = _signed_in(fake)
    for session in fake.sessions.values():
        session.status = "revoked"

    assert _run()["signed_out"] == 1
    assert client.get("/api/v1/auth/session").json()["authenticated"] is False


# ------------------------------------------------------------------ the gateway says yes


def test_a_yes_moves_the_last_contact_on(fake) -> None:
    _signed_in(fake)
    with session_scope() as session:
        user = session.scalar(select(User).where(User.email_key == EMAIL))
        user.center_contact_at = utcnow() - timedelta(days=3)

    assert _run() == {"checked": 1, "online": 1, "offline": 0, "signed_out": 0}
    assert utcnow() - _user().center_contact_at < timedelta(minutes=1)


def test_an_access_token_that_ran_out_is_refreshed_and_the_new_pair_kept(fake) -> None:
    _signed_in(fake)
    before = _user().center_refresh_enc
    center_service._access.clear()

    assert _run()["online"] == 1
    assert _user().center_refresh_enc != before  # the spent token replaced by its successor
    assert center_service.access_token(_user().id) is not None
    # and the gateway saw exactly one refresh: no token spent twice
    assert [path for _m, path, _b in fake.requests].count("/token/refresh") == 1


# ------------------------------------------------------------------ the gateway does not answer


def test_without_an_answer_the_session_carries_on_marked_offline(fake) -> None:
    client = _signed_in(fake)
    fake.reachable = False

    assert _run()["offline"] == 1
    state = client.get("/api/v1/auth/session").json()
    assert state["authenticated"] is True
    assert state["signed_in_offline"] is True


def test_when_it_answers_again_the_session_is_online_again(fake) -> None:
    client = _signed_in(fake)
    fake.reachable = False
    _run()
    fake.reachable = True

    assert _run()["online"] == 1
    assert client.get("/api/v1/auth/session").json()["signed_in_offline"] is False


def test_seven_days_without_an_answer_sign_out(fake) -> None:
    client = _signed_in(fake)
    with session_scope() as session:
        user = session.scalar(select(User).where(User.email_key == EMAIL))
        user.center_contact_at = utcnow() - timedelta(days=gateway.OFFLINE_DAYS, minutes=1)
    fake.reachable = False

    assert _run()["signed_out"] == 1
    assert client.get("/api/v1/auth/session").json()["authenticated"] is False
    assert _signed_out_events()[0]["reason"] == "offline_too_long"


# ------------------------------------------------------------------ signing out


def test_signing_out_ends_this_pcs_session_at_the_gateway(fake) -> None:
    client = _signed_in(fake)
    assert len(fake.live_sessions(EMAIL)) == 1

    assert client.post("/api/v1/auth/logout", headers=HEADERS).status_code == 200

    assert fake.live_sessions(EMAIL) == []
    assert _user().center_refresh_enc is None


def test_signing_out_of_one_browser_leaves_the_others_signed_in(fake) -> None:
    first = _signed_in(fake)
    second_browser = TestClient(create_app(), base_url="http://127.0.0.1:8765")
    assert (
        second_browser.post(
            "/api/v1/auth/login",
            json={"identifier": EMAIL, "password": PASSWORD, "code": fake.code(EMAIL)},
            headers=HEADERS,
        ).status_code
        == 200
    )

    first.post("/api/v1/auth/logout", headers=HEADERS)

    assert second_browser.get("/api/v1/auth/session").json()["authenticated"] is True
    assert _run()["online"] == 1


def test_signing_out_without_the_gateway_still_signs_out(fake) -> None:
    client = _signed_in(fake)
    fake.reachable = False

    assert client.post("/api/v1/auth/logout", headers=HEADERS).status_code == 200
    assert client.get("/api/v1/auth/session").json()["authenticated"] is False
    assert secret_box.unlocked is False


# ------------------------------------------------------------------ where it runs


def test_the_job_runs_every_five_minutes_while_the_vault_is_open() -> None:
    job = next(job for job in jobs.JOBS if job.kind == "center_keep_alive")

    assert job.every == timedelta(minutes=5)
    assert job.needs_vault is True
    assert jobs.enabled("center_keep_alive")


def test_the_job_waits_its_turn_in_housekeeping() -> None:
    assert lanes.lane_of("center_keep_alive").name == "maintenance"


def test_nobody_signed_in_is_nothing_to_ask(fake) -> None:
    ensure_schema()

    assert _run() == {"checked": 0, "online": 0, "offline": 0, "signed_out": 0}
    assert fake.requests == []
