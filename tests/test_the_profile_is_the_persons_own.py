"""My account: what a person may read and change about themselves, and nothing else.

The page is scoped by construction — there is no id to get wrong — and what it cannot do is
as important as what it can: no role, no standing, no other person. The password change
proves it is you with the old one, holds the new one to the policy, and ends every other
session you hold. And every change made anywhere while signed in is written down under the
signed-in name, not under "operator".
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.server.infra.db import session_scope
from app.server.infra.models import AuditEvent
from tests.conftest import TEST_PASSPHRASE

CSRF = {"X-Requested-With": "tg-sell"}
BASE = "http://127.0.0.1:8765"
TEST_OWNER_PASSWORD = "Keeper-Pass-2026-x1"
TEST_MEMBER_PASSWORD = "Crew-Pass-2026-x3"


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
            "full_name": "The Owner",
        },
        headers=CSRF,
    )
    return client


def _member(owner: TestClient) -> TestClient:
    owner.post(
        "/api/v1/users",
        json={
            "username": "sam",
            "email": "sam@example.com",
            "password": TEST_MEMBER_PASSWORD,
            "must_change_password": False,
        },
        headers=CSRF,
    )
    sam = TestClient(owner.app, base_url=BASE)
    signed = sam.post(
        "/api/v1/auth/login",
        json={"identifier": "sam", "password": TEST_MEMBER_PASSWORD},
        headers=CSRF,
    )
    assert signed.status_code == 200, signed.text
    return sam


def test_the_profile_carries_everything_the_page_shows_and_no_secret(owner) -> None:
    me = owner.get("/api/v1/me").json()
    assert me["username"] == "owner"
    assert me["full_name"] == "The Owner"
    assert me["email"] == "owner@example.com"
    assert me["phone"] == "+447911123456"
    assert me["role"] == "owner"
    assert me["active"] is True
    assert me["twofa_enrolled"] is False
    assert me["created_at"] and me["last_login_at"] and me["login_count"] == 1
    assert me["teams"] == []
    assert not {"password", "password_hash", "twofa_enc"} & set(me)


def test_a_person_edits_their_own_details_within_the_same_rules(owner) -> None:
    sam = _member(owner)
    edited = sam.patch(
        "/api/v1/me",
        json={"full_name": "Sam Lee", "phone": "+44 7911 222333", "username": "samlee"},
        headers=CSRF,
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["username"] == "samlee"
    assert edited.json()["phone"] == "+447911222333"
    # The session follows the rename; the audit line carries the new name.
    assert sam.get("/api/v1/auth/session").json()["user"]["username"] == "samlee"

    taken = sam.patch("/api/v1/me", json={"email": "OWNER@example.com"}, headers=CSRF)
    assert taken.status_code == 409
    bad_phone = sam.patch("/api/v1/me", json={"phone": "12"}, headers=CSRF)
    assert bad_phone.status_code == 422


def test_changing_the_password_needs_the_old_one_and_ends_other_sessions(owner) -> None:
    sam = _member(owner)
    elsewhere = TestClient(owner.app, base_url=BASE)
    elsewhere.post(
        "/api/v1/auth/login",
        json={"identifier": "sam", "password": TEST_MEMBER_PASSWORD},
        headers=CSRF,
    )
    assert elsewhere.get("/api/v1/me").status_code == 200
    assert len(sam.get("/api/v1/auth/sessions").json()) == 2

    wrong = sam.post(
        "/api/v1/me/password",
        json={"current_password": "not-it-1234", "new_password": "Brand-New-Pass-2026"},
        headers=CSRF,
    )
    assert wrong.status_code == 422
    weak = sam.post(
        "/api/v1/me/password",
        json={"current_password": TEST_MEMBER_PASSWORD, "new_password": "short1"},
        headers=CSRF,
    )
    assert weak.status_code == 422
    same = sam.post(
        "/api/v1/me/password",
        json={"current_password": TEST_MEMBER_PASSWORD, "new_password": TEST_MEMBER_PASSWORD},
        headers=CSRF,
    )
    assert same.status_code == 422

    changed = sam.post(
        "/api/v1/me/password",
        json={"current_password": TEST_MEMBER_PASSWORD, "new_password": "Brand-New-Pass-2026"},
        headers=CSRF,
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["password_changed_at"]
    assert sam.get("/api/v1/me").status_code == 200, "this session survives"
    assert elsewhere.get("/api/v1/me").status_code == 401, "the other one does not"

    again = TestClient(owner.app, base_url=BASE)
    old = again.post(
        "/api/v1/auth/login",
        json={"identifier": "sam", "password": TEST_MEMBER_PASSWORD},
        headers=CSRF,
    )
    assert old.status_code == 401
    new = again.post(
        "/api/v1/auth/login",
        json={"identifier": "sam", "password": "Brand-New-Pass-2026"},
        headers=CSRF,
    )
    assert new.status_code == 200


def test_sign_out_everywhere_else(owner) -> None:
    sam = _member(owner)
    elsewhere = TestClient(owner.app, base_url=BASE)
    elsewhere.post(
        "/api/v1/auth/login",
        json={"identifier": "sam", "password": TEST_MEMBER_PASSWORD},
        headers=CSRF,
    )
    revoked = sam.post("/api/v1/auth/sessions/revoke-others", headers=CSRF)
    assert revoked.status_code == 200 and revoked.json()["revoked"] == 1
    assert elsewhere.get("/api/v1/me").status_code == 401
    assert sam.get("/api/v1/me").status_code == 200
    assert len(sam.get("/api/v1/auth/sessions").json()) == 1


def test_everything_done_while_signed_in_is_audited_under_the_persons_name(owner) -> None:
    """The routes that pass ``actor="operator"`` have always meant *whoever is signed in*."""
    sam = _member(owner)
    owner.patch(
        f"/api/v1/users/{sam.get('/api/v1/me').json()['id']}",
        json={"extra_permissions": ["settings.manage"]},
        headers=CSRF,
    )
    assert (
        sam.put("/api/v1/settings/backup_keep", json={"value": 21}, headers=CSRF).status_code == 200
    )
    with session_scope() as session:
        row = (
            session.query(AuditEvent)
            .filter_by(action="settings.update")
            .order_by(AuditEvent.id.desc())
            .first()
        )
        assert row is not None and row.actor == "sam"
    setting = next(r for r in sam.get("/api/v1/settings").json() if r["key"] == "backup_keep")
    assert setting["updated_by"] == "sam"


def test_a_passphrase_only_session_is_still_the_operator(client) -> None:
    client.post("/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF)
    assert client.get("/api/v1/me").status_code == 409
    client.put("/api/v1/settings/backup_keep", json={"value": 21}, headers=CSRF)
    with session_scope() as session:
        row = (
            session.query(AuditEvent)
            .filter_by(action="settings.update")
            .order_by(AuditEvent.id.desc())
            .first()
        )
        assert row is not None and row.actor == "operator"
