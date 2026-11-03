"""A request the server could not accept says which field, in the sentence every toast prints.

The field and its message were in ``errors[]``, which almost nothing in the app reads, and
``detail`` was "One or more fields are invalid." — all an operator saw of *username: String
should have at least 3 characters*.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.server.main import create_app


def test_the_detail_carries_the_field_and_its_sentence() -> None:
    client = TestClient(create_app(), base_url="http://127.0.0.1:8765")
    answer = client.post(
        "/api/v1/auth/login",
        json={"identifier": "owner"},
        headers={"X-Requested-With": "tg-sell"},
    )
    assert answer.status_code == 422
    body = answer.json()
    assert body["code"] == "request.invalid"
    assert body["detail"].startswith("password: ")
    assert body["errors"][0]["field"] == "password"
