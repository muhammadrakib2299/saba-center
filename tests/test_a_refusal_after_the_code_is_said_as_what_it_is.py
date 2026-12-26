"""A refusal that comes after the code is said as what it is, not as a wrong code (the sign-in
review's SI2, **D246**).

The website reads a team member's switch for Saba Center only once the code is proven, so a
member whose switch is off types the email, the password and a right code, and is refused then.
The app passed that on as the generic ``auth.center_refused``, and the code screen drew every
refusal as a wrong code: six red cells, emptied, under a sentence that was about something else,
inviting another code that would be refused the same way. A refusal like this has a code of its
own now, and the app's own sentence, which names where the switch is in the Admin Portal (SI8).

These tests sign in through ``tests/fake_center.py``, which answers as the website's gateway
does.
"""

from __future__ import annotations

import re
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.server.infra.db import session_scope
from app.server.infra.models import LoginEvent
from app.server.infra.secrets import secret_box
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import auth
from app.server.services import center as center_service

HEADERS = {"X-Requested-With": "tg-sell"}
OWNER = "owner@example.test"
PASSWORD = "the-owner-passw0rd"


@pytest.fixture(autouse=True)
def _a_fresh_process():
    _restart()
    yield
    _restart()


@pytest.fixture
def fake(center_gateway):
    center_gateway.member(OWNER, PASSWORD, display_name="Pat Owner")
    return center_gateway


def _restart() -> None:
    secret_box.lock()
    auth.reset_for_tests()
    center_service.reset_for_tests()


def _client() -> TestClient:
    ensure_schema()
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


def _sign_in(client: TestClient, code: str | None) -> httpx.Response:
    body = {"identifier": OWNER, "password": PASSWORD}
    if code is not None:
        body["code"] = code
    return client.post("/api/v1/auth/login", json=body, headers=HEADERS)


def _failures() -> list[str]:
    with session_scope() as session:
        rows = session.scalars(select(LoginEvent.reason).where(LoginEvent.identifier == OWNER))
        return [reason for reason in rows if reason]


def test_a_switch_that_is_off_is_its_own_refusal_and_names_where_it_is_switched_on(fake) -> None:
    fake.members[OWNER].switched_on = False
    client = _client()

    # The first screen is not told: the website reads the switch only after the code.
    assert _sign_in(client, None).json()["code_required"] is True

    answer = _sign_in(client, fake.code(OWNER))

    assert answer.status_code == 403
    assert answer.json()["code"] == "auth.not_switched_on"
    detail = answer.json()["detail"]
    assert "not switched on for Saba Center" in detail
    # One name for where it is switched on, the Admin Portal's own (SI8), and never the name
    # the gateway's sentence used, which no page in the Admin Portal carries.
    assert "Admin Portal, under Users & permissions" in detail
    assert "Team Management" not in detail
    # Written down, and not counted toward the lockout: the code was right.
    assert _failures() == ["not_switched_on"]
    with session_scope() as session:
        assert session.scalar(text("select count(*) from users")) == 0


def test_a_switch_that_is_off_never_locks_the_name(fake) -> None:
    fake.members[OWNER].switched_on = False
    client = _client()
    # More than the lockout allows wrong passwords (`login_max_failures`, five by default).
    for _ in range(6):
        assert _sign_in(client, fake.code(OWNER)).json()["code"] == "auth.not_switched_on"

    fake.members[OWNER].switched_on = True
    assert _sign_in(client, fake.code(OWNER)).status_code == 200


def test_the_refusal_and_the_sign_in_screens_foot_name_the_switch_in_one_sentence() -> None:
    """SI8: the screen's foot and the refusal a person gets send them to one place."""
    source = (
        Path(__file__).resolve().parents[1] / "app/web/src/features/account/gateFace.ts"
    ).read_text(encoding="utf-8")
    found = re.search(r'export const ACCESS_SWITCH =\s*"([^"]+)";', source)
    assert found is not None
    assert auth.NOT_SWITCHED_ON.endswith(" " + found.group(1))


def test_a_no_before_the_code_is_said_in_the_sign_in_servers_words(fake, monkeypatch) -> None:
    """The website reads the switch only once the code is proven, so a *no* before it is about
    something else, and this app's sentence about the switch would send the person to the wrong
    place (``todo.md`` §27)."""

    def refused(**_):
        raise auth.gateway.CenterRefusal(403, "FORBIDDEN", "This address may not sign in.")

    monkeypatch.setattr(auth.gateway, "sign_in", refused)

    answer = _sign_in(_client(), None)

    assert answer.status_code == 403
    assert answer.json()["code"] == "auth.center_refused"
    assert answer.json()["detail"] == "This address may not sign in."
