"""The "one import of a folder at a time" guard compares against every in-flight import.

It read only the newest PENDING/LEASED ``import_path`` task, so with two folders queued a
repeat of the first was compared against the second alone and queued a third time — the
exact second run over one folder the guard exists to stop.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.server.infra.db import session_scope
from app.server.infra.models import Task
from app.server.infra.secrets import secret_box
from app.server.main import create_app

LOCAL = {"host": "127.0.0.1:8765"}


@pytest.fixture
def client():
    from app.server.schema import ensure_schema

    ensure_schema()
    secret_box.unlock(b"12345678901234567890123456789012")
    yield TestClient(create_app(), base_url="http://127.0.0.1:8765")
    secret_box.lock()


def _key() -> str:
    from app.server.services import api_keys

    with session_scope() as session:
        return api_keys.mint(session, name="importer", scopes=["imports.run"]).token


def test_a_repeat_of_an_older_queued_folder_returns_its_task(client, tmp_path):
    token = _key()
    headers = {**LOCAL, "x-api-key": token}
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()

    a = client.post("/api/v1/imports", json={"source_path": str(first)}, headers=headers)
    b = client.post("/api/v1/imports", json={"source_path": str(second)}, headers=headers)
    assert a.status_code == 202 and b.status_code == 202
    assert a.json()["id"] != b.json()["id"]

    # `first` is no longer the newest in-flight task; it is still in flight.
    again = client.post("/api/v1/imports", json={"source_path": str(first)}, headers=headers)
    assert again.status_code == 202
    assert again.json()["id"] == a.json()["id"]

    with session_scope() as session:
        assert session.scalar(select(func.count(Task.id)).where(Task.kind == "import_path")) == 2
