"""Whoever may start an import may cancel or retry it.

Starting one needs ``imports.run``; *Cancel* and *Retry* on the same task demanded
``inventory.write``, so the wizard offered the person who had just started a run two buttons
that answered *"Your role cannot do this. It needs: Change stock"*. ``inventory.write`` still
acts on any background task, as it always has; an import's own permission is enough for an
import, and for nothing else.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.server import worker
from app.server.infra.db import session_scope
from app.server.main import create_app

LOCAL = {"host": "127.0.0.1:8765"}


@pytest.fixture
def client():
    from app.server.schema import ensure_schema

    ensure_schema()
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


def _key(name: str, scopes: list[str]) -> str:
    from app.server.services import api_keys

    with session_scope() as session:
        return api_keys.mint(session, name=name, scopes=scopes).token


def _tasks(tmp_path) -> tuple[int, int]:
    with session_scope() as session:
        imp = worker.enqueue(session, "import_path", {"source_path": str(tmp_path)}).id
        scan = worker.enqueue(session, "conversation_scan", {"scan_id": 1}).id
    return imp, scan


def test_imports_run_is_enough_for_an_import_task_and_for_nothing_else(client, tmp_path):
    importer = {**LOCAL, "x-api-key": _key("importer", ["imports.run"])}
    imp, scan = _tasks(tmp_path)

    cancelled = client.post(f"/api/v1/tasks/{imp}/cancel", headers=importer)
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["state"] == "dead"

    retried = client.post(f"/api/v1/tasks/{imp}/retry", headers=importer)
    assert retried.status_code == 200, retried.text
    assert retried.json()["state"] == "pending"

    # A conversation scan is not the importer's.
    refused = client.post(f"/api/v1/tasks/{scan}/cancel", headers=importer)
    assert refused.status_code == 403
    assert "Change stock" in refused.json()["detail"]


def test_inventory_write_still_acts_on_every_task(client, tmp_path):
    stock = {**LOCAL, "x-api-key": _key("stock", ["inventory.write"])}
    imp, scan = _tasks(tmp_path)
    assert client.post(f"/api/v1/tasks/{imp}/cancel", headers=stock).status_code == 200
    assert client.post(f"/api/v1/tasks/{scan}/cancel", headers=stock).status_code == 200
    assert client.post(f"/api/v1/tasks/{imp}/retry", headers=stock).status_code == 200


def test_a_key_with_neither_does_nothing(client, tmp_path):
    reader = {**LOCAL, "x-api-key": _key("reader", [])}
    imp, _scan = _tasks(tmp_path)
    assert client.post(f"/api/v1/tasks/{imp}/cancel", headers=reader).status_code == 403
    assert client.post(f"/api/v1/tasks/{imp}/retry", headers=reader).status_code == 403
