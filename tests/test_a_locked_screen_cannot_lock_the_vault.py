"""The curtain covers the vault lock too.

``POST /auth/lock`` resolved the principal itself and checked only ``vault.lock``; it never
asked whether the screen was locked. A stranger at the desk of a locked screen could lock
the vault and sign every operator out mid-run from the browser console — the one thing
**D80** says a locked screen must not allow: anything at all.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.server.main import create_app
from app.server.schema import ensure_schema

HEADERS = {"X-Requested-With": "tg-sell"}


def _client() -> TestClient:
    ensure_schema()
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


def test_the_vault_lock_waits_for_the_pin() -> None:
    client = _client()
    answer = client.post(
        "/api/v1/auth/setup",
        json={
            "passphrase": "a-vault-key-for-the-test",
            "username": "owner",
            "email": "owner@example.test",
            "phone": "+447911123456",
            "password": "Passw0rd-Test1",
            "pin": "24680",
        },
        headers=HEADERS,
    )
    assert answer.status_code == 200, answer.text
    if not answer.json().get("screen_locked"):
        assert client.post("/api/v1/auth/screen/lock", headers=HEADERS).status_code == 200

    refused = client.post("/api/v1/auth/lock", headers=HEADERS)
    assert refused.status_code == 403
    assert refused.json()["code"] == "auth.screen_locked"
    assert client.get("/api/v1/auth/session").json()["unlocked"] is True

    opened = client.post("/api/v1/auth/screen/unlock", json={"pin": "24680"}, headers=HEADERS)
    assert opened.status_code == 200, opened.text
    allowed = client.post("/api/v1/auth/lock", headers=HEADERS)
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["unlocked"] is False
