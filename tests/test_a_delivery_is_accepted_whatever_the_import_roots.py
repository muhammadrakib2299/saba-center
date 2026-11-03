"""The app's own staging folders are importable whatever ``import_allowed_roots`` says, and a
delivery the importer refuses stays pending.

``validate_source`` judged the allowed roots against the folder a delivery was *extracted
into* — ``deliveries/upload_<id>/``, or ``deliveries/extracted_zips/`` for a ``.zip`` — so an
installation that had set roots refused every delivery and every archive. And the route
flipped the manifest to ``accepted`` before asking, so the refusal left a delivery that read
"accepted" with no task behind it and no way to accept it again.
"""

from __future__ import annotations

import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from app.server.config import get_settings
from app.server.domain.errors import ImportPathError
from app.server.infra.secrets import secret_box
from app.server.main import create_app
from app.server.services import importing, incoming_deliveries

LOCAL = {"host": "127.0.0.1:8765"}
LAN = {"host": "192.168.10.9:8765"}


@pytest.fixture
def roots(tmp_path, monkeypatch):
    """Roots configured, somewhere that is not the staging area."""
    root = tmp_path / "deliveries-from-the-registrator"
    root.mkdir()
    monkeypatch.setenv("TGSELL_IMPORT_ALLOWED_ROOTS", json.dumps([str(root)]))
    get_settings.cache_clear()
    assert get_settings().import_allowed_roots == [str(root)]
    return root


@pytest.fixture
def client(roots):
    from app.server.schema import ensure_schema

    ensure_schema()
    secret_box.unlock(b"12345678901234567890123456789012")
    yield TestClient(create_app(), base_url="http://127.0.0.1:8765")
    secret_box.lock()


def _key() -> str:
    from app.server.infra.db import session_scope
    from app.server.services import api_keys

    with session_scope() as session:
        return api_keys.mint(session, name="friend", scopes=["imports.run"]).token


def _zip(phone: str = "19998887776") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(f"{phone}.session", b"dummy-telethon-session-bytes")
        zf.writestr(f"{phone}.json", json.dumps({"phone": phone}))
    return buf.getvalue()


def _stage(client, token: str) -> str:
    res = client.post(
        "/api/v1/imports/upload",
        files={"file": ("a.zip", _zip(), "application/zip")},
        headers={**LAN, "x-api-key": token},
    )
    assert res.status_code == 202, res.text
    return res.json()["delivery_id"]


def test_a_delivery_is_accepted_with_roots_configured(client):
    token = _key()
    delivery_id = _stage(client, token)

    res = client.post(
        f"/api/v1/imports/incoming/{delivery_id}/accept", headers={**LOCAL, "x-api-key": token}
    )
    assert res.status_code == 200, res.text
    assert res.json()["task_id"] is not None
    assert incoming_deliveries.get_incoming_delivery(delivery_id)["status"] == "accepted"


def test_a_zip_is_judged_where_it_sits_not_where_it_is_unpacked(roots, tmp_path):
    inside = roots / "batch.zip"
    inside.write_bytes(_zip())
    extracted = importing.validate_source(str(inside))
    assert extracted.is_dir()
    assert incoming_deliveries.is_staged_source(extracted)

    outside = tmp_path / "elsewhere.zip"
    outside.write_bytes(_zip())
    with pytest.raises(ImportPathError, match="outside the allowed import roots"):
        importing.validate_source(str(outside))

    # The operator's own folder outside the roots is still refused — the roots mean something.
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    with pytest.raises(ImportPathError, match="outside the allowed import roots"):
        importing.validate_source(str(elsewhere))


def test_a_refused_delivery_stays_pending(client, monkeypatch):
    token = _key()
    delivery_id = _stage(client, token)

    def refuse(path: str):
        raise ImportPathError("Refusing to import the vault into itself.")

    monkeypatch.setattr(importing, "validate_source", refuse)
    res = client.post(
        f"/api/v1/imports/incoming/{delivery_id}/accept", headers={**LOCAL, "x-api-key": token}
    )
    assert res.status_code == 422
    assert res.json()["code"] == "import.path_invalid"

    manifest = incoming_deliveries.get_incoming_delivery(delivery_id)
    assert manifest["status"] == "pending"
    assert manifest["task_id"] is None
    assert not (incoming_deliveries.staging_root() / f"upload_{delivery_id}").exists()

    # Once the cause is fixed, the same delivery accepts — nothing was consumed by the refusal.
    monkeypatch.undo()
    res = client.post(
        f"/api/v1/imports/incoming/{delivery_id}/accept", headers={**LOCAL, "x-api-key": token}
    )
    assert res.status_code == 200, res.text
    assert incoming_deliveries.get_incoming_delivery(delivery_id)["status"] == "accepted"
