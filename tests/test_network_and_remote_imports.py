"""Tests for local network (WiFi) API access, LAN host validation, and remote account imports."""

from __future__ import annotations

import base64
import io
import json
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from app.server.api.deps import host_allowed
from app.server.api.routes.network import get_lan_ip
from app.server.infra.secrets import secret_box
from app.server.main import create_app


def test_lan_ip_detection():
    ip = get_lan_ip()
    assert isinstance(ip, str)
    assert len(ip.split(".")) == 4


def test_host_allowed_lan_and_loopback():
    # Loopback
    assert host_allowed("127.0.0.1") is True
    assert host_allowed("127.0.0.1:8765") is True
    assert host_allowed("localhost") is True
    assert host_allowed("localhost:8765") is True
    assert host_allowed("[::1]") is True
    assert host_allowed("[::1]:8765") is True

    # Private LAN (WiFi / Ethernet subnets)
    assert host_allowed("192.168.1.5") is True
    assert host_allowed("192.168.10.9:8765") is True
    assert host_allowed("10.0.0.2") is True
    assert host_allowed("172.16.0.10:8765") is True

    # Public domains and attacker hosts strictly refused
    assert host_allowed("evil.attacker.com") is False
    assert host_allowed("attacker.com:8765") is False
    assert host_allowed("8.8.8.8") is False
    assert host_allowed("") is False
    assert host_allowed(None) is False


def test_network_info_endpoint():
    app = create_app()
    client = TestClient(app, base_url="http://127.0.0.1:8765")

    # Access via loopback
    res = client.get("/api/v1/system/network-info")
    assert res.status_code == 200
    data = res.json()
    assert "lan_ip" in data
    assert "lan_url" in data
    assert "port" in data
    assert data["port"] == 8765
    assert "upload_endpoint" in data
    assert "push_endpoint" in data

    # Access via LAN host header (simulating friend on same WiFi)
    res_lan = client.get("/api/v1/system/network-info", headers={"host": "192.168.10.9:8765"})
    assert res_lan.status_code == 200
    assert res_lan.json()["port"] == 8765


def test_upload_import_zip_staged_and_accepted(tmp_path: Path):
    app = create_app()
    client = TestClient(app, base_url="http://127.0.0.1:8765")

    # Create dummy session and sidecar pair
    phone = "19998887776"
    sidecar_data = {
        "phone": phone,
        "app_id": 2040,
        "app_hash": "b18441a1ff607e10a989891a5462e627",
        "sdk": "Windows 11",
        "app_version": "5.0.1",
        "device": "PC 64bit",
        "twoFA": "",
    }

    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w") as zf:
        zf.writestr(f"{phone}.session", b"dummy-telethon-session-bytes")
        zf.writestr(f"{phone}.json", json.dumps(sidecar_data))
    zip_buffer.seek(0)

    if not secret_box.unlocked:
        secret_box.unlock(b"12345678901234567890123456789012")

    from app.server.infra.db import session_scope
    from app.server.services import api_keys

    with session_scope() as session:
        minted = api_keys.mint(session, name="test-friend-key", scopes=["imports.run"])
        token = minted.token

    # 1. Post zip file with note from friend's machine on same WiFi
    res = client.post(
        "/api/v1/imports/upload",
        files={"file": ("accounts.zip", zip_buffer, "application/zip")},
        data={"note": "Batch from friend on WiFi"},
        headers={"host": "192.168.10.9:8765", "x-api-key": token},
    )
    # Staged for operator acceptance
    assert res.status_code == 202
    data = res.json()
    assert data["ok"] is True
    assert data["status"] == "pending_acceptance"
    assert "delivery_id" in data
    delivery_id = data["delivery_id"]
    assert data["note"] == "Batch from friend on WiFi"
    assert data["file_count"] == 2
    assert data["pairs_count"] == 1

    # 2. Incoming deliveries list shows pending delivery on Imports page
    incoming_res = client.get(
        "/api/v1/imports/incoming",
        headers={"host": "127.0.0.1:8765", "x-api-key": token},
    )
    assert incoming_res.status_code == 200
    incoming_list = incoming_res.json()
    found = [d for d in incoming_list if d["id"] == delivery_id]
    assert len(found) == 1
    assert found[0]["status"] == "pending"
    assert found[0]["note"] == "Batch from friend on WiFi"

    # 3. Operator clicks "Accept & Import" on the Imports screen
    accept_res = client.post(
        f"/api/v1/imports/incoming/{delivery_id}/accept",
        headers={"host": "127.0.0.1:8765", "x-api-key": token},
    )
    assert accept_res.status_code == 200
    accept_data = accept_res.json()
    assert accept_data["ok"] is True
    assert accept_data["status"] == "accepted"
    assert "task_id" in accept_data
    assert accept_data["task_id"] is not None

    # 4. Clean up / delete delivery
    del_res = client.delete(
        f"/api/v1/imports/incoming/{delivery_id}",
        headers={"host": "127.0.0.1:8765", "x-api-key": token},
    )
    assert del_res.status_code == 200
    assert del_res.json()["deleted"] is True


def test_push_import_json_staged_and_accepted():
    app = create_app()
    client = TestClient(app, base_url="http://127.0.0.1:8765")

    phone = "19995554443"
    sidecar_data = {
        "phone": phone,
        "app_id": 2040,
        "app_hash": "b18441a1ff607e10a989891a5462e627",
        "sdk": "Windows 11",
        "app_version": "5.0.1",
        "device": "PC 64bit",
        "twoFA": "",
    }
    dummy_session_b64 = base64.b64encode(b"dummy-session-bytes-push").decode()

    if not secret_box.unlocked:
        secret_box.unlock(b"12345678901234567890123456789012")

    from app.server.infra.db import session_scope
    from app.server.services import api_keys

    with session_scope() as session:
        minted = api_keys.mint(session, name="test-push-key", scopes=["imports.run"])
        token = minted.token

    payload = {
        "note": "Pushed via friend script",
        "accounts": [
            {
                "phone": phone,
                "session_base64": dummy_session_b64,
                "json_data": sidecar_data,
            }
        ],
    }

    res = client.post(
        "/api/v1/imports/push",
        json=payload,
        headers={"host": "192.168.10.9:8765", "x-api-key": token},
    )
    assert res.status_code == 202
    data = res.json()
    assert data["ok"] is True
    assert data["status"] == "pending_acceptance"
    assert "delivery_id" in data
    delivery_id = data["delivery_id"]

    # Delete delivery
    client.delete(
        f"/api/v1/imports/incoming/{delivery_id}",
        headers={"host": "127.0.0.1:8765", "x-api-key": token},
    )


def test_api_key_create_revoke_and_purge():
    if not secret_box.unlocked:
        secret_box.unlock(b"12345678901234567890123456789012")

    from app.server.infra.db import session_scope
    from app.server.services import api_keys

    # Mint a key
    with session_scope() as session:
        minted = api_keys.mint(session, name="temporary-purge-key", scopes=["imports.run"])
        key_id = minted.row.id

    # Revoke key
    with session_scope() as session:
        revoked_row = api_keys.revoke(session, key_id, actor="operator")
        assert revoked_row.revoked_at is not None

    # Delete (purge) key permanently
    with session_scope() as session:
        api_keys.delete_key(session, key_id, actor="operator")

    # Confirm key is gone
    with session_scope() as session:
        keys_list = api_keys.listing(session, include_revoked=True)
        assert not any(k.id == key_id for k in keys_list)


def test_system_stop_endpoint():
    app = create_app()
    client = TestClient(app)

    res = client.post("/api/v1/system/window/stop", headers={"host": "127.0.0.1:8765"})
    assert res.status_code == 200
    data = res.json()
    assert data["ok"] is True
    assert data["action"] == "stopping_project"


def test_browser_upload_portal_html_rendering():
    app = create_app()
    client = TestClient(app, base_url="http://127.0.0.1:8765")

    # 1. GET /api/v1/imports/upload
    res = client.get("/api/v1/imports/upload")
    assert res.status_code == 200
    assert "text/html" in res.headers["content-type"]
    assert "TG Sell Automations" in res.text
    assert "Deliver Accounts to Operator" in res.text
    assert "Note for Operator" in res.text

    # 2. GET /api/v1/imports/upload?key=tgs_test_123 pre-fills key
    res_key = client.get("/api/v1/imports/upload?key=tgs_test_123")
    assert res_key.status_code == 200
    assert 'value="tgs_test_123"' in res_key.text

    # 3. GET /upload shortcut
    res_shortcut = client.get("/upload")
    assert res_shortcut.status_code == 200
    assert "TG Sell Automations" in res_shortcut.text

    # 4. Access via LAN IP host header
    res_lan = client.get("/api/v1/imports/upload", headers={"host": "192.168.10.9:8765"})
    assert res_lan.status_code == 200
    assert "text/html" in res_lan.headers["content-type"]


def test_upload_import_with_query_key():
    app = create_app()
    client = TestClient(app, base_url="http://127.0.0.1:8765")

    if not secret_box.unlocked:
        secret_box.unlock(b"12345678901234567890123456789012")

    from app.server.infra.db import session_scope
    from app.server.services import api_keys

    with session_scope() as session:
        minted = api_keys.mint(session, name="query-key-test", scopes=["imports.run"])
        token = minted.token

    phone = "18887776655"
    sidecar_data = {"phone": phone, "app_id": 2040, "app_hash": "b18441a1ff607e10a989891a5462e627"}

    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w") as zf:
        zf.writestr(f"{phone}.session", b"telethon-bytes")
        zf.writestr(f"{phone}.json", json.dumps(sidecar_data))
    zip_buffer.seek(0)

    # Post with ?key= query param instead of header
    res = client.post(
        f"/api/v1/imports/upload?key={token}",
        files={"file": ("batch.zip", zip_buffer.getvalue(), "application/zip")},
        data={"note": "Note from browser upload test"},
        headers={"host": "192.168.10.9:8765"},
    )
    assert res.status_code == 202
    data = res.json()
    assert data["ok"] is True
    assert data["note"] == "Note from browser upload test"
    delivery_id = data["delivery_id"]

    # Clean up
    client.delete(f"/api/v1/imports/incoming/{delivery_id}", headers={"x-api-key": token})
