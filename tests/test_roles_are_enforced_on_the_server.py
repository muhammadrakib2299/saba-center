"""Owner, admin, member — decided on the server, whatever the browser draws.

The permission matrix lives in `services/permissions.py`; these tests say what it must mean
at the HTTP surface, so the mapping from a key to a route cannot drift without a red test.
Three people, three clients, and every assertion is a status code.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tests.conftest import TEST_PASSPHRASE

CSRF = {"X-Requested-With": "tg-sell"}
BASE = "http://127.0.0.1:8765"

TEST_OWNER_PASSWORD = "Keeper-Pass-2026-x1"
TEST_ADMIN_PASSWORD = "Deputy-Pass-2026-x2"
TEST_MEMBER_PASSWORD = "Crew-Pass-2026-x3"


def _login(client: TestClient, identifier: str, password: str) -> dict:
    response = client.post(
        "/api/v1/auth/login",
        json={"identifier": identifier, "password": password},
        headers=CSRF,
    )
    assert response.status_code == 200, response.text
    return response.json()


def _create(owner: TestClient, username: str, role: str, password: str, **extra) -> dict:
    response = owner.post(
        "/api/v1/users",
        json={
            "username": username,
            "email": f"{username}@example.com",
            "password": password,
            "role": role,
            "must_change_password": False,
            **extra,
        },
        headers=CSRF,
    )
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture()
def people(client: TestClient) -> dict:
    """An owner who claimed the installation, an admin, and a member — each signed in."""
    client.post("/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF)
    claimed = client.post(
        "/api/v1/auth/claim",
        json={
            "username": "owner",
            "email": "owner@example.com",
            "phone": "+44 7911 123456",
            "password": TEST_OWNER_PASSWORD,
        },
        headers=CSRF,
    )
    assert claimed.status_code == 200, claimed.text
    admin_row = _create(client, "admin", "admin", TEST_ADMIN_PASSWORD)
    member_row = _create(client, "member", "member", TEST_MEMBER_PASSWORD)

    admin = TestClient(client.app, base_url=BASE)
    member = TestClient(client.app, base_url=BASE)
    _login(admin, "admin", TEST_ADMIN_PASSWORD)
    _login(member, "member", TEST_MEMBER_PASSWORD)
    return {
        "owner": client,
        "admin": admin,
        "member": member,
        "owner_id": claimed.json()["user"]["id"],
        "admin_id": admin_row["id"],
        "member_id": member_row["id"],
    }


# ------------------------------------------------------------------ members


def test_a_member_reads_the_screens_and_changes_nothing_consequential(people) -> None:
    member = people["member"]
    assert member.get("/api/v1/accounts").status_code == 200
    assert member.get("/api/v1/health").status_code == 200
    assert member.get("/api/v1/me").status_code == 200
    assert member.get("/api/v1/settings").status_code == 200

    forbidden = [
        ("PUT", "/api/v1/settings/session_ttl_minutes", {"value": 30}),
        ("POST", "/api/v1/imports/preview", {"source_path": "C:/nowhere"}),
        ("POST", "/api/v1/sell/runs/preview", {"buyer_key": "tglion", "phones": ["1"]}),
        ("POST", "/api/v1/accounts/bulk", {"action": "hold", "phones": ["1"]}),
        ("POST", "/api/v1/backup", None),
        ("POST", "/api/v1/users", {"username": "x", "email": "x@x.io", "password": "p"}),
        ("POST", "/api/v1/teams", {"name": "x"}),
    ]
    for method, path, body in forbidden:
        response = member.request(method, path, json=body, headers=CSRF)
        assert response.status_code == 403, (method, path, response.text)
        assert response.json()["code"] == "auth.forbidden"

    for path in ("/api/v1/users", "/api/v1/teams", "/api/v1/audit", "/api/v1/login-history"):
        assert member.get(path).status_code == 403, path


def test_a_member_cannot_see_or_touch_another_person(people) -> None:
    member, owner_id = people["member"], people["owner_id"]
    assert member.get(f"/api/v1/users/{owner_id}").status_code == 403
    assert member.get(f"/api/v1/users/{owner_id}/login-history").status_code == 403
    assert member.get(f"/api/v1/users/{owner_id}/login-stats").status_code == 403
    assert (
        member.patch(f"/api/v1/users/{owner_id}", json={"full_name": "x"}, headers=CSRF).status_code
        == 403
    )
    # Not even their own row through the management route — that is what /me is for.
    me = people["member_id"]
    assert (
        member.patch(f"/api/v1/users/{me}", json={"role": "owner"}, headers=CSRF).status_code == 403
    )


def test_a_member_cannot_promote_themselves_through_their_own_profile(people) -> None:
    member = people["member"]
    response = member.patch(
        "/api/v1/me",
        json={"full_name": "Still a member", "role": "owner", "extra_permissions": ["sell.run"]},
        headers=CSRF,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["role"] == "member"
    assert body["extra_permissions"] == []
    assert "sell.run" not in body["permissions"]


def test_a_grant_lets_a_member_do_one_more_thing(people) -> None:
    owner, member, member_id = people["owner"], people["member"], people["member_id"]
    assert member.post("/api/v1/prices/refresh", headers=CSRF).status_code == 403
    granted = owner.patch(
        f"/api/v1/users/{member_id}", json={"extra_permissions": ["sell.run"]}, headers=CSRF
    )
    assert granted.status_code == 200, granted.text
    assert "sell.run" in granted.json()["permissions"]
    # Immediately, on the next request — no sign-out required.
    assert member.post("/api/v1/prices/refresh", headers=CSRF).status_code != 403
    assert member.post("/api/v1/backup", headers=CSRF).status_code == 403


# ------------------------------------------------------------------- admins


def test_an_admin_manages_members_and_settings_but_not_admins_or_the_guard(people) -> None:
    admin = people["admin"]
    created = admin.post(
        "/api/v1/users",
        json={"username": "newbie", "email": "newbie@example.com", "password": "Fresh-Pass-99"},
        headers=CSRF,
    )
    assert created.status_code == 201, created.text
    assert (
        admin.put(
            "/api/v1/settings/session_ttl_minutes", json={"value": 45}, headers=CSRF
        ).status_code
        == 200
    )
    assert admin.get("/api/v1/audit").status_code == 200
    assert admin.get("/api/v1/login-history").status_code == 200

    as_admin = admin.post(
        "/api/v1/users",
        json={
            "username": "another",
            "email": "another@example.com",
            "password": "Second-Pass-99",
            "role": "admin",
        },
        headers=CSRF,
    )
    assert as_admin.status_code == 403
    assert as_admin.json()["code"] == "auth.forbidden"

    promote = admin.patch(
        f"/api/v1/users/{created.json()['id']}", json={"role": "owner"}, headers=CSRF
    )
    assert promote.status_code == 403

    grant = admin.patch(
        f"/api/v1/users/{created.json()['id']}",
        json={"extra_permissions": ["sell.run"]},
        headers=CSRF,
    )
    assert grant.status_code == 403

    other_admin = admin.patch(
        f"/api/v1/users/{people['admin_id']}", json={"full_name": "me"}, headers=CSRF
    )
    assert other_admin.status_code == 403, "not even themselves, through the management route"

    guard_off = admin.put("/api/v1/settings/safe_mode", json={"value": False}, headers=CSRF)
    assert guard_off.status_code == 403
    assert "owner" in guard_off.json()["detail"].lower()
    assert admin.get("/api/v1/settings").json()[0]["value"] is True


def test_an_admin_cannot_touch_an_owner(people) -> None:
    admin, owner_id = people["admin"], people["owner_id"]
    assert admin.post(f"/api/v1/users/{owner_id}/deactivate", headers=CSRF).status_code == 403
    assert admin.delete(f"/api/v1/users/{owner_id}", headers=CSRF).status_code == 403
    assert admin.post(f"/api/v1/users/{owner_id}/reset-password", headers=CSRF).status_code == 403


# ------------------------------------------------------------------- owners


def test_the_owner_may_turn_the_guard_off_and_it_is_audited_under_their_name(people) -> None:
    owner = people["owner"]
    off = owner.put("/api/v1/settings/safe_mode", json={"value": False}, headers=CSRF)
    assert off.status_code == 200
    assert off.json()["updated_by"] == "owner"
    audit = owner.get("/api/v1/audit", params={"action": "settings.update"}).json()
    assert audit["items"][0]["actor"] == "owner"
    owner.put("/api/v1/settings/safe_mode", json={"value": True}, headers=CSRF)


def test_the_last_owner_cannot_be_removed_and_nobody_edits_their_own_standing(people) -> None:
    owner, owner_id, admin_id = people["owner"], people["owner_id"], people["admin_id"]
    assert owner.post(f"/api/v1/users/{owner_id}/deactivate", headers=CSRF).status_code == 403
    assert owner.delete(f"/api/v1/users/{owner_id}", headers=CSRF).status_code == 403

    # A second owner may exist; then the first can step down — but not before.
    second = owner.patch(f"/api/v1/users/{admin_id}", json={"role": "owner"}, headers=CSRF)
    assert second.status_code == 200, second.text
    assert second.json()["role"] == "owner"
    admin = people["admin"]
    demote_first = admin.patch(f"/api/v1/users/{owner_id}", json={"role": "member"}, headers=CSRF)
    assert demote_first.status_code == 200, demote_first.text
    demote_last = owner.patch(f"/api/v1/users/{admin_id}", json={"role": "member"}, headers=CSRF)
    assert demote_last.status_code in (403, 409)


def test_deactivation_ends_a_live_session_at_once(people) -> None:
    owner, member, member_id = people["owner"], people["member"], people["member_id"]
    assert member.get("/api/v1/me").status_code == 200
    assert owner.post(f"/api/v1/users/{member_id}/deactivate", headers=CSRF).status_code == 200
    assert member.get("/api/v1/me").status_code == 401
    assert member.get("/api/v1/accounts").status_code == 401


def test_a_role_change_takes_effect_on_the_next_request(people) -> None:
    owner, member, member_id = people["owner"], people["member"], people["member_id"]
    assert member.get("/api/v1/users").status_code == 403
    owner.patch(f"/api/v1/users/{member_id}", json={"role": "admin"}, headers=CSRF)
    assert member.get("/api/v1/users").status_code == 200
    assert member.get("/api/v1/auth/session").json()["user"]["role"] == "admin"
