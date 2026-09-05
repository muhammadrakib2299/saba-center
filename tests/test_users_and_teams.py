"""The Users and Teams pages, through the API: create, edit, group, stand down, reset.

Uniqueness is by lower-cased key, a phone is stored as E.164 or refused, a deleted name is
free again, and a reset hands out a temporary password that opens nothing but the page on
which it is changed.
"""

from __future__ import annotations

import io
import struct
import zlib

import pytest
from fastapi.testclient import TestClient

from tests.conftest import TEST_PASSPHRASE

CSRF = {"X-Requested-With": "tg-sell"}
BASE = "http://127.0.0.1:8765"
TEST_OWNER_PASSWORD = "Keeper-Pass-2026-x1"
TEST_MEMBER_PASSWORD = "Crew-Pass-2026-x3"


@pytest.fixture()
def owner(client: TestClient) -> TestClient:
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
    return client


def _create(owner: TestClient, **fields) -> dict:
    payload = {
        "username": "sam",
        "email": "sam@example.com",
        "password": TEST_MEMBER_PASSWORD,
        "must_change_password": False,
    }
    payload.update(fields)
    response = owner.post("/api/v1/users", json=payload, headers=CSRF)
    assert response.status_code == 201, response.text
    return response.json()


def _png(width: int = 2, height: int = 2) -> bytes:
    """A real, tiny PNG — checked by its bytes on the way in, so it has to be one."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return (
            struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
        )

    raw = b"".join(b"\x00" + b"\xff\x00\x00" * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


# ------------------------------------------------------------------- users


def test_create_lists_reads_and_edits_a_person(owner) -> None:
    created = _create(owner, phone="0044 7911 222333", full_name="  Sam   Lee ")
    assert created["role"] == "member"
    assert created["phone"] == "+447911222333"
    assert created["full_name"] == "Sam Lee"
    assert created["active"] is True
    assert created["permissions"] == []

    listed = owner.get("/api/v1/users").json()
    assert listed["total"] == 2
    assert {row["username"] for row in listed["items"]} == {"owner", "sam"}
    assert owner.get("/api/v1/users", params={"q": "lee"}).json()["total"] == 1
    assert owner.get("/api/v1/users", params={"role": "owner"}).json()["total"] == 1

    edited = owner.patch(
        f"/api/v1/users/{created['id']}",
        json={"email": "Sam.Lee@Example.com", "full_name": "Samuel Lee"},
        headers=CSRF,
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["email"] == "Sam.Lee@Example.com"
    assert owner.get(f"/api/v1/users/{created['id']}").json()["full_name"] == "Samuel Lee"


def test_a_username_and_an_email_are_unique_whatever_the_case(owner) -> None:
    _create(owner)
    same_name = owner.post(
        "/api/v1/users",
        json={"username": "SAM", "email": "other@example.com", "password": TEST_MEMBER_PASSWORD},
        headers=CSRF,
    )
    assert same_name.status_code == 409
    assert "username" in same_name.json()["detail"].lower()
    same_email = owner.post(
        "/api/v1/users",
        json={"username": "sam2", "email": "SAM@example.com", "password": TEST_MEMBER_PASSWORD},
        headers=CSRF,
    )
    assert same_email.status_code == 409
    assert "email" in same_email.json()["detail"].lower()


def test_fields_are_validated_and_the_password_never_echoes(owner) -> None:
    for bad in (
        {"username": "ab"},
        {"username": "-lead"},
        {"email": "sam"},
        {"phone": "12345"},
        {"phone": "+44 0000"},
        {"password": "tooshort1"},
        {"password": "sam-sam-sam-2026"},
        {"role": "king"},
        {"extra_permissions": ["not.a.permission"]},
        {"extra_permissions": ["permissions.manage"]},
    ):
        response = owner.post(
            "/api/v1/users",
            json={
                "username": "sam",
                "email": "sam@example.com",
                "password": TEST_MEMBER_PASSWORD,
                **bad,
            },
            headers=CSRF,
        )
        assert response.status_code in (403, 422), (bad, response.text)
        assert TEST_MEMBER_PASSWORD not in response.text


def test_deactivate_activate_and_delete(owner) -> None:
    user_id = _create(owner)["id"]
    off = owner.post(f"/api/v1/users/{user_id}/deactivate", headers=CSRF)
    assert off.status_code == 200 and off.json()["active"] is False
    assert owner.get("/api/v1/users", params={"status": "inactive"}).json()["total"] == 1
    on = owner.post(f"/api/v1/users/{user_id}/activate", headers=CSRF)
    assert on.status_code == 200 and on.json()["active"] is True

    gone = owner.delete(f"/api/v1/users/{user_id}", headers=CSRF)
    assert gone.status_code == 200
    assert gone.json()["deleted_at"] is not None
    assert owner.get(f"/api/v1/users/{user_id}").status_code == 404
    assert owner.get("/api/v1/users").json()["total"] == 1

    # The name is free again; the old row keeps what was written.
    again = _create(owner)
    assert again["id"] != user_id
    assert again["username"] == "sam"


def test_a_reset_password_opens_only_the_account_page_until_it_is_changed(owner) -> None:
    user_id = _create(owner)["id"]
    reset = owner.post(f"/api/v1/users/{user_id}/reset-password", headers=CSRF)
    assert reset.status_code == 200, reset.text
    temporary = reset.json()["temporary_password"]
    assert len(temporary) >= 12

    # The audit line says a reset happened and never what it minted.
    audit = owner.get("/api/v1/audit", params={"action": "auth.password_reset"}).json()
    assert audit["total"] == 1
    assert (
        temporary not in owner.get("/api/v1/audit", params={"action": "auth.password_reset"}).text
    )

    sam = TestClient(owner.app, base_url=BASE)
    signed = sam.post(
        "/api/v1/auth/login", json={"identifier": "sam", "password": temporary}, headers=CSRF
    )
    assert signed.status_code == 200, signed.text
    assert signed.json()["user"]["must_change_password"] is True
    blocked = sam.get("/api/v1/accounts")
    assert blocked.status_code == 403
    assert blocked.json()["code"] == "auth.password_change_required"
    assert sam.get("/api/v1/me").status_code == 200

    changed = sam.post(
        "/api/v1/me/password",
        json={"current_password": temporary, "new_password": "Fresh-New-Pass-2026"},
        headers=CSRF,
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["must_change_password"] is False
    assert sam.get("/api/v1/accounts").status_code == 200


def test_a_profile_picture_is_a_real_image_under_a_megabyte(owner) -> None:
    assert owner.get("/api/v1/me/avatar").status_code == 404
    bad = owner.put(
        "/api/v1/me/avatar", files={"file": ("x.png", b"not a picture", "image/png")}, headers=CSRF
    )
    assert bad.status_code == 422
    good = owner.put(
        "/api/v1/me/avatar", files={"file": ("me.png", _png(), "image/png")}, headers=CSRF
    )
    assert good.status_code == 200, good.text
    assert good.json()["avatar_at"] is not None
    picture = owner.get("/api/v1/me/avatar")
    assert picture.status_code == 200
    assert picture.headers["content-type"] == "image/png"
    owner_id = good.json()["id"]
    assert owner.get(f"/api/v1/users/{owner_id}/avatar").status_code == 200
    removed = owner.delete("/api/v1/me/avatar", headers=CSRF)
    assert removed.status_code == 200 and removed.json()["avatar_at"] is None
    assert owner.get("/api/v1/me/avatar").status_code == 404
    huge = io.BytesIO(_png() + b"\x00" * (1024 * 1024))
    assert (
        owner.put(
            "/api/v1/me/avatar", files={"file": ("big.png", huge, "image/png")}, headers=CSRF
        ).status_code
        == 422
    )


# ------------------------------------------------------------------- teams


def test_teams_group_people_and_nothing_more(owner) -> None:
    sam = _create(owner)
    created = owner.post(
        "/api/v1/teams",
        json={"name": " Night  shift ", "description": "sells after 22:00"},
        headers=CSRF,
    )
    assert created.status_code == 201, created.text
    team = created.json()
    assert team["name"] == "Night shift"
    assert team["member_count"] == 0

    dupe = owner.post("/api/v1/teams", json={"name": "night SHIFT"}, headers=CSRF)
    assert dupe.status_code == 409

    added = owner.post(
        f"/api/v1/teams/{team['id']}/members", json={"user_id": sam["id"]}, headers=CSRF
    )
    assert added.status_code == 200, added.text
    assert [m["username"] for m in added.json()["members"]] == ["sam"]
    assert owner.get(f"/api/v1/users/{sam['id']}").json()["teams"] == [
        {"id": team["id"], "name": "Night shift"}
    ]
    assert owner.get("/api/v1/users", params={"team_id": team["id"]}).json()["total"] == 1
    # Membership changes nothing about what sam may do.
    assert owner.get(f"/api/v1/users/{sam['id']}").json()["permissions"] == []

    renamed = owner.patch(f"/api/v1/teams/{team['id']}", json={"name": "Day shift"}, headers=CSRF)
    assert renamed.status_code == 200 and renamed.json()["name"] == "Day shift"

    removed = owner.delete(f"/api/v1/teams/{team['id']}/members/{sam['id']}", headers=CSRF)
    assert removed.status_code == 200 and removed.json()["member_count"] == 0
    assert (
        owner.delete(f"/api/v1/teams/{team['id']}/members/{sam['id']}", headers=CSRF).status_code
        == 404
    )

    owner.post(f"/api/v1/teams/{team['id']}/members", json={"user_id": sam["id"]}, headers=CSRF)
    deleted = owner.delete(f"/api/v1/teams/{team['id']}", headers=CSRF)
    assert deleted.status_code == 200
    assert owner.get("/api/v1/teams").json() == []
    assert owner.get(f"/api/v1/users/{sam['id']}").json()["teams"] == []
    assert owner.post("/api/v1/teams", json={"name": "Day shift"}, headers=CSRF).status_code == 201


def test_every_action_on_a_person_is_in_the_activity_log(owner) -> None:
    sam = _create(owner)
    owner.patch(f"/api/v1/users/{sam['id']}", json={"role": "admin"}, headers=CSRF)
    owner.patch(
        f"/api/v1/users/{sam['id']}", json={"extra_permissions": ["sell.run"]}, headers=CSRF
    )
    owner.post(f"/api/v1/users/{sam['id']}/deactivate", headers=CSRF)
    team = owner.post("/api/v1/teams", json={"name": "A"}, headers=CSRF).json()
    owner.post(f"/api/v1/teams/{team['id']}/members", json={"user_id": sam["id"]}, headers=CSRF)

    actions = set(owner.get("/api/v1/audit/actions").json())
    assert {
        "user.created",
        "user.role_changed",
        "user.permissions_changed",
        "user.deactivated",
        "team.created",
        "team.member_added",
        "installation.claimed",
        "auth.login",
    } <= actions
    rows = owner.get("/api/v1/audit", params={"action": "user."}).json()["items"]
    assert all(row["actor"] == "owner" for row in rows)
