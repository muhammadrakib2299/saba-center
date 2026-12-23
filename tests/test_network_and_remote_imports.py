"""The door, and deliveries from another machine.

Since D219 (2026-11-24) a PC opens no door: another device -- on its WiFi, or through a
tunnel -- reaches nothing, and a partner delivers to center.sabamobela.com, through its
proxy (`tests/the_site.py`). The delivery tests here send to the site.

Every test here runs on a database migrated from nothing in a throwaway folder (``conftest``):
these tests used to mint live keys into the operator's own ``data/app.db``.
"""

from __future__ import annotations

import base64
import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from app.server.api.deps import host_allowed, is_local_request
from app.server.api.routes.network import get_lan_ip
from app.server.config import get_settings
from app.server.infra.secrets import secret_box
from app.server.main import SecurityHeaders, create_app
from app.server.services import incoming_deliveries, window
from app.server.services.upload_portal import PORTAL_POLICY
from tests.the_site import REMOTE

LOCAL = {"host": "127.0.0.1:8765"}
#: A device on the PC's WiFi: refused by a PC since D219.
LAN = {"host": "192.168.10.9:8765"}
SIDECAR = {
    "app_id": 2040,
    "app_hash": "b18441a1ff607e10a989891a5462e627",
    "sdk": "Windows 11",
    "app_version": "5.0.1",
    "device": "PC 64bit",
    "twoFA": "",
}


@pytest.fixture
def client():
    from app.server.schema import ensure_schema

    ensure_schema()
    secret_box.unlock(b"12345678901234567890123456789012")
    yield TestClient(create_app(), base_url="http://127.0.0.1:8765")
    secret_box.lock()


def _key(scopes: list[str] | None = None, name: str = "friend") -> str:
    from app.server.infra.db import session_scope
    from app.server.services import api_keys

    with session_scope() as session:
        return api_keys.mint(session, name=name, scopes=scopes or ["imports.run"]).token


def _zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _pair(phone: str, folder: str = "") -> dict[str, bytes]:
    prefix = f"{folder}/" if folder else ""
    return {
        f"{prefix}{phone}.session": b"dummy-telethon-session-bytes",
        f"{prefix}{phone}.json": json.dumps({"phone": phone, **SIDECAR}).encode(),
    }


def test_lan_ip_detection(a_network):
    assert get_lan_ip() == "192.168.1.20", "the address of the way out, not the one asked for"
    assert len(a_network) == 1


def test_with_no_way_out_it_is_this_pc_alone(outside_connections):
    assert get_lan_ip() == "127.0.0.1"
    outside_connections.clear()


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


def test_local_means_this_machine_addressed_as_this_machine():
    assert is_local_request("127.0.0.1", "127.0.0.1:8765") is True
    assert is_local_request("::1", "[::1]:8765") is True
    assert is_local_request("::ffff:127.0.0.1", "localhost:8765") is True
    # The test client is not an address; the Host decides for it.
    assert is_local_request("testclient", "127.0.0.1:8765") is True
    # A device on the WiFi naming this machine as loopback is still a device on the WiFi.
    assert is_local_request("192.168.10.20", "127.0.0.1:8765") is False
    # A tunnel arrives from the tunnel's local process, under the tunnel's own name.
    assert is_local_request("127.0.0.1", "abc.trycloudflare.com") is False
    assert is_local_request("127.0.0.1", "192.168.10.9:8765") is False


def test_network_info_needs_a_signed_in_operator_on_this_machine(client):
    assert client.get("/api/v1/system/network-info").status_code == 401
    assert client.get("/api/v1/system/network-info", headers=LAN).status_code == 403


def test_on_a_pc_another_device_reaches_nothing_not_even_the_delivery_routes(client, monkeypatch):
    """D219: a PC opens no door. A device on its WiFi -- with a key, for the upload page, for a
    delivery -- is turned away at the door, before any key is read."""
    stopped: list[bool] = []
    monkeypatch.setattr(window, "_shutdown_later", lambda: stopped.append(True))
    monkeypatch.setattr(window, "close_app_window", lambda hwnd=None: {"ok": False})
    token = _key(["imports.run", "inventory.write", "settings.manage"])

    for method, path in [
        ("GET", "/upload"),
        ("GET", f"/upload/{token}"),
        ("GET", "/api/v1/imports/upload"),
        ("POST", "/api/v1/imports/push"),
        ("POST", "/api/v1/imports/uploads"),
        ("GET", "/api/v1/prices/realtime"),
        ("GET", "/api/v1/accounts/stats"),
        ("GET", "/api/v1/health"),
        ("POST", "/api/v1/auth/login"),
        ("POST", "/api/v1/system/window/stop"),
        ("GET", "/"),
    ]:
        res = client.request(method, path, headers={**LAN, "x-api-key": token})
        assert res.status_code == 403, (method, path, res.status_code)
    assert stopped == []
    # A rebinding name gets nothing either, whatever the query string carries.
    for path in ["/api/v1/auth/session?key=x", "/api/v1/health?monkey=1", "/upload"]:
        assert client.get(path, headers={"host": "rebind.attacker.com"}).status_code == 403
    # Nor does a tunnel's: it arrives from this machine, under its own name, and that name is
    # nobody's here any more -- not even one a settings row from before still names.
    from app.server.infra.db import session_scope
    from app.server.infra.models import SettingRow

    with session_scope() as session:
        session.add(
            SettingRow(key="network.tunnel", value={"url": "https://abc.trycloudflare.com"})
        )
    tunnel = {"host": "abc.trycloudflare.com", "x-api-key": token}
    assert client.get("/upload", headers=tunnel).status_code == 403
    assert client.post("/api/v1/imports/push", json={}, headers=tunnel).status_code == 403


def test_through_the_site_a_key_reaches_the_delivery_routes_and_nothing_else(site):
    """Where a partner delivers now: center.sabamobela.com, through its proxy. A key from there
    opens the upload page and the delivery routes, and no screen of the operator's."""
    token = _key(["imports.run", "inventory.write", "settings.manage"])

    # (D255) The page is the key's own address; /upload alone shows nothing.
    assert site.get(f"/upload/{token}", headers=REMOTE).status_code == 200
    assert site.get("/upload", headers=REMOTE).status_code == 404
    for method, path in [
        ("GET", "/api/v1/accounts/stats"),
        ("GET", "/api/v1/imports/incoming"),
        ("POST", "/api/v1/system/window/stop"),
        ("POST", "/api/v1/system/permissions"),
    ]:
        res = site.request(method, path, headers={**REMOTE, "x-api-key": token})
        # 409 is a Windows part, refused on a server in one sentence before anything is read.
        assert res.status_code in (401, 403, 409), (method, path, res.status_code)
    # A delivery from a partner must carry a key.
    res = site.post(
        "/api/v1/imports/upload",
        files={"file": ("a.zip", _zip(_pair("19998887776")), "application/zip")},
        headers=REMOTE,
    )
    assert res.status_code == 401


def test_window_routes_are_this_machine_only_and_never_cross_site(client, monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(window, "minimize_window", lambda: calls.append("min") or {"ok": True})

    assert client.post("/api/v1/system/window/minimize", headers=LAN).status_code == 403
    cross_site = {**LOCAL, "origin": "https://evil.example"}
    assert client.post("/api/v1/system/window/minimize", headers=cross_site).status_code == 403
    assert calls == []

    # The app's own page, and `curl` from start.bat (no Origin at all), both work.
    own_page = {**LOCAL, "origin": "http://127.0.0.1:8765"}
    assert client.post("/api/v1/system/window/minimize", headers=own_page).status_code == 200
    assert client.post("/api/v1/system/window/minimize", headers=LOCAL).status_code == 200
    assert calls == ["min", "min"]


def test_system_stop_endpoint(client, monkeypatch):
    # Never for real: it sends SIGTERM to the serving process — under pytest, pytest.
    stopped: list[bool] = []
    monkeypatch.setattr(window, "_shutdown_later", lambda: stopped.append(True))
    monkeypatch.setattr(window, "close_app_window", lambda hwnd=None: {"ok": False})

    res = client.post("/api/v1/system/window/stop", headers=LOCAL)
    assert res.status_code == 200
    data = res.json()
    assert data["ok"] is True
    assert data["action"] == "stopping_project"
    assert stopped == [True]


def test_upload_import_zip_staged_and_accepted(site):
    token = _key()

    # 1. Post zip file with note from a partner, through the site
    res = site.post(
        "/api/v1/imports/upload",
        files={"file": ("accounts.zip", _zip(_pair("19998887776")), "application/zip")},
        data={"note": "Batch from friend on WiFi"},
        headers={**REMOTE, "x-api-key": token},
    )
    # Staged for operator acceptance
    assert res.status_code == 202
    data = res.json()
    assert data["ok"] is True
    assert data["status"] == "pending_acceptance"
    delivery_id = data["delivery_id"]
    assert data["note"] == "Batch from friend on WiFi"
    assert data["file_count"] == 2
    assert data["pairs_count"] == 1

    # 2. Incoming deliveries list shows pending delivery on Imports page
    incoming = site.get("/api/v1/imports/incoming", headers={**LOCAL, "x-api-key": token})
    assert incoming.status_code == 200
    found = [d for d in incoming.json() if d["id"] == delivery_id]
    assert len(found) == 1
    assert found[0]["status"] == "pending"
    assert found[0]["note"] == "Batch from friend on WiFi"

    # 3. Operator clicks "Accept & Import" on the Imports screen
    accept = site.post(
        f"/api/v1/imports/incoming/{delivery_id}/accept", headers={**LOCAL, "x-api-key": token}
    )
    assert accept.status_code == 200
    assert accept.json()["status"] == "accepted"
    assert accept.json()["task_id"] is not None

    # … once: a second accept is refused rather than queueing a second import.
    again = site.post(
        f"/api/v1/imports/incoming/{delivery_id}/accept", headers={**LOCAL, "x-api-key": token}
    )
    assert again.status_code == 422

    # 4. Clean up / delete delivery
    deleted = site.delete(
        f"/api/v1/imports/incoming/{delivery_id}", headers={**LOCAL, "x-api-key": token}
    )
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True


def test_a_delivery_from_another_device_cannot_start_itself(site):
    token = _key()
    res = site.post(
        "/api/v1/imports/upload?auto_start=true",
        files={"file": ("a.zip", _zip(_pair("19998887776")), "application/zip")},
        headers={**REMOTE, "x-api-key": token},
    )
    assert res.status_code == 403
    assert incoming_deliveries.list_incoming_deliveries() == []


def test_a_delivery_id_cannot_walk_out_of_the_incoming_folder(client):
    token = _key()
    victim = get_settings().data_dir.parent / "victim"
    victim.mkdir(parents=True)
    (victim / "keep.txt").write_text("still here", encoding="utf-8")

    for delivery_id in ["..%5C..%5Cvictim", "..%5Cvictim", "%2E%2E", "del_x"]:
        res = client.delete(
            f"/api/v1/imports/incoming/{delivery_id}", headers={**LOCAL, "x-api-key": token}
        )
        assert res.status_code == 404, delivery_id
        res = client.post(
            f"/api/v1/imports/incoming/{delivery_id}/accept",
            headers={**LOCAL, "x-api-key": token},
        )
        assert res.status_code == 404, delivery_id
    assert (victim / "keep.txt").read_text(encoding="utf-8") == "still here"


def test_an_oversized_delivery_is_refused(site, monkeypatch):
    monkeypatch.setattr(incoming_deliveries, "MAX_DELIVERY_BYTES", 1024)
    token = _key()
    res = site.post(
        "/api/v1/imports/upload",
        files={"file": ("a.zip", b"PK\x03\x04" + b"0" * 4096, "application/zip")},
        headers={**REMOTE, "x-api-key": token},
    )
    assert res.status_code == 413
    assert incoming_deliveries.list_incoming_deliveries() == []


def test_a_delivery_keeps_its_folders_so_the_same_number_twice_survives(site):
    token = _key()
    archive = _zip({**_pair("19998887776", "BD"), **_pair("19998887776", "US")})
    res = site.post(
        "/api/v1/imports/upload",
        files={"file": ("two.zip", archive, "application/zip")},
        headers={**REMOTE, "x-api-key": token},
    )
    assert res.status_code == 202
    assert res.json()["pairs_count"] == 2

    _manifest, dest = incoming_deliveries.extract_and_accept_delivery(res.json()["delivery_id"])
    extracted = sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file())
    assert extracted == [
        "BD/19998887776.json",
        "BD/19998887776.session",
        "US/19998887776.json",
        "US/19998887776.session",
    ]


def test_push_import_json_staged_and_accepted(site):
    token = _key()
    payload = {
        "note": "Pushed via friend script",
        "accounts": [
            {
                "phone": "19995554443",
                "session_base64": base64.b64encode(b"dummy-session-bytes-push").decode(),
                "json_data": {"phone": "19995554443", **SIDECAR},
            }
        ],
    }
    res = site.post("/api/v1/imports/push", json=payload, headers={**REMOTE, "x-api-key": token})
    assert res.status_code == 202
    data = res.json()
    assert data["ok"] is True
    assert data["status"] == "pending_acceptance"


def test_api_key_create_revoke_and_purge(client):
    from app.server.infra.db import session_scope
    from app.server.services import api_keys

    with session_scope() as session:
        key_id = api_keys.mint(session, name="temporary-purge-key", scopes=["imports.run"]).row.id
    with session_scope() as session:
        assert api_keys.revoke(session, key_id, actor="operator").revoked_at is not None
    with session_scope() as session:
        api_keys.delete_key(session, key_id, actor="operator")
    with session_scope() as session:
        keys_list = api_keys.listing(session, include_revoked=True)
        assert not any(k.id == key_id for k in keys_list)


def test_browser_upload_portal_html_rendering(site):
    token = _key()
    res = site.get(f"/upload/{token}", headers=REMOTE)
    assert res.status_code == 200
    assert "text/html" in res.headers["content-type"]
    assert "Saba Center" in res.text
    assert "Deliver accounts" in res.text
    assert "Note for the team" in res.text
    # A folder of 100,000 accounts is chosen as a folder, and sent in pieces (D198).
    assert "webkitdirectory" in res.text
    assert "/api/v1/imports/uploads" in res.text
    # The page holds no key: its script reads it from the address (D255).
    assert token not in res.text

    # The old addresses of the page show nothing, a key in their query or not (D255).
    for path in ["/api/v1/imports/upload", f"/api/v1/imports/upload?key={token}", "/upload"]:
        old = site.get(path, headers=REMOTE)
        assert (old.status_code, old.text) == (404, "Not Found"), path


def test_the_portals_script_is_allowed_to_run(site):
    """The app's policy is `script-src 'self'`, and the portal is one inline script: served
    under that policy the form drew and *Deliver* did nothing. Its own nonce opens it."""
    token = _key()
    res = site.get(f"/upload/{token}", headers=REMOTE)
    policy = res.headers["content-security-policy"]
    nonce = policy.split("'nonce-", 1)[1].split("'", 1)[0]
    assert f'<script nonce="{nonce}">' in res.text
    assert res.text.count("<script") == 1
    # The key never goes in the address the portal posts to.
    assert "imports/upload?key=" not in res.text
    # Apart from the nonce, the portal's policy is the app's policy.
    app_policy = SecurityHeaders.HEADERS["content-security-policy"]
    assert PORTAL_POLICY.format(nonce="N").replace(" 'nonce-N'", "") == app_policy
    # A fresh nonce per response.
    assert site.get(f"/upload/{token}").headers["content-security-policy"] != policy


def test_a_key_in_the_query_string_is_not_a_key(site):
    """It was accepted here, and a key in a URL lands in browser history, link previews,
    ngrok's inspector and the access log — none of which the scrubber sees. The portal
    sends it as a header (``X-API-Key``), which is the only form there is now."""
    token = _key()
    res = site.post(
        f"/api/v1/imports/upload?key={token}",
        files={"file": ("batch.zip", _zip(_pair("18887776655")), "application/zip")},
        data={"note": "Note from browser upload test"},
        headers=REMOTE,
    )
    assert res.status_code == 401
    res = site.post(
        "/api/v1/imports/upload",
        files={"file": ("batch.zip", _zip(_pair("18887776655")), "application/zip")},
        data={"note": "Note from browser upload test"},
        headers={**REMOTE, "X-API-Key": token},
    )
    assert res.status_code == 202
    assert res.json()["note"] == "Note from browser upload test"
