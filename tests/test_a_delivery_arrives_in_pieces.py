"""D198: a delivery of up to 250,000 account files arrives in pieces, from another device.

The owner, 2026-11-20: *"user upload at time 1- 100000 acounts files, so that url capbable to
imports and also it will be must be too much faster"*. A delivery used to be one request: a form
of at most 1,000 files (Starlette's ``max_files``), read whole into memory. Now it is opened,
filled a few hundred files at a time (or a ZIP in chunks that resume), and finished — and every
piece is a delivery route, reached with the key that opened it and nothing else.
"""

from __future__ import annotations

import io
import json
import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.server.api import delivery_guard
from app.server.api.deps import is_remote_route
from app.server.api.routes import network
from app.server.infra.secrets import secret_box
from app.server.main import create_app
from app.server.services import delivery_uploads, incoming_deliveries

LOCAL = {"host": "127.0.0.1:8765"}
LAN = {"host": "192.168.10.9:8765"}
SIDECAR = {"app_id": 2040, "app_hash": "b18441a1ff607e10a989891a5462e627", "twoFA": ""}
API = "/api/v1/imports/uploads"


@pytest.fixture
def client():
    from app.server.schema import ensure_schema

    ensure_schema()
    network.invalidate_tunnel_cache()
    secret_box.unlock(b"12345678901234567890123456789012")
    yield TestClient(create_app(), base_url="http://127.0.0.1:8765")
    secret_box.lock()
    network.invalidate_tunnel_cache()


def _key(name: str = "friend", scopes: list[str] | None = None) -> str:
    from app.server.infra.db import session_scope
    from app.server.services import api_keys

    with session_scope() as session:
        return api_keys.mint(session, name=name, scopes=scopes or ["imports.run"]).token


def _as(token: str, where: dict[str, str] = LAN) -> dict[str, str]:
    return {**where, "x-api-key": token}


def _pair(phone: str, folder: str = "BD") -> list[tuple[str, bytes]]:
    return [
        (f"{folder}/{phone}.session", b"telethon-session-bytes-" + phone.encode()),
        (f"{folder}/{phone}.json", json.dumps({"phone": phone, **SIDECAR}).encode()),
    ]


def _parts(files: list[tuple[str, bytes]]) -> list[tuple[str, tuple[str, bytes, str]]]:
    return [("files", (name, data, "application/octet-stream")) for name, data in files]


def _open(client: TestClient, token: str, kind: str = "files", **extra) -> str:
    response = client.post(API, json={"kind": kind, **extra}, headers=_as(token))
    assert response.status_code == 201, response.text
    return response.json()["upload_id"]


def test_a_folder_of_more_than_a_thousand_files_arrives_in_batches(client):
    """1,200 files — beyond the 1,000 one form could carry — in three batches, then staged as a
    folder delivery that waits for the team, and accepted into the import's working folder."""
    token = _key()
    upload = _open(client, token, note="Batch 12")
    files = [part for n in range(600) for part in _pair(f"8801{n:07d}", folder=f"c{n % 3}")]

    for start in range(0, len(files), 400):
        sent = client.post(
            f"{API}/{upload}/files", files=_parts(files[start : start + 400]), headers=_as(token)
        )
        assert sent.status_code == 200, sent.text
        assert sent.json()["kept"] == 400

    finished = client.post(f"{API}/{upload}/finish", headers=_as(token))
    assert finished.status_code == 202, finished.text
    body = finished.json()
    assert (body["status"], body["file_count"], body["pairs_count"]) == (
        "pending_acceptance",
        1200,
        600,
    )
    assert body["note"] == "Batch 12"

    incoming = client.get("/api/v1/imports/incoming", headers=_as(token, LOCAL)).json()
    (delivery,) = [d for d in incoming if d["id"] == body["delivery_id"]]
    assert (delivery["status"], delivery["layout"], delivery["large"]) == ("pending", "files", True)

    accepted = client.post(
        f"/api/v1/imports/incoming/{body['delivery_id']}/accept", headers=_as(token, LOCAL)
    )
    assert accepted.status_code == 200, accepted.text
    work = Path(accepted.json()["source_path"])
    assert len(list(work.rglob("*.session"))) == 600
    # The delivery keeps its own files: an import that does not finish can be accepted again.
    kept = incoming_deliveries.get_incoming_dir() / body["delivery_id"] / "files"
    assert len(list(kept.rglob("*"))) >= 1200
    # And nothing of the open delivery is left behind.
    assert not (delivery_uploads.receiving_root() / upload).exists()


def test_a_zip_arrives_in_chunks_and_resumes_where_the_server_got_to(client):
    token = _key()
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        for n in range(50):
            for name, data in _pair(f"7701{n:07d}"):
                zf.writestr(name, data)
    data = archive.getvalue()
    upload = _open(client, token, kind="zip", filename="partner/batch-7.zip")
    half = len(data) // 2

    first = client.put(f"{API}/{upload}/zip?offset=0", content=data[:half], headers=_as(token))
    assert first.status_code == 200 and first.json()["received"] == half
    # A retry of the first chunk after its answer was lost: refused, with where to resume.
    again = client.put(f"{API}/{upload}/zip?offset=0", content=data[:half], headers=_as(token))
    assert again.status_code == 409
    assert again.json()["errors"][0]["received"] == half
    rest = client.put(f"{API}/{upload}/zip?offset={half}", content=data[half:], headers=_as(token))
    assert rest.status_code == 200 and rest.json()["received"] == len(data)
    assert client.get(f"{API}/{upload}", headers=_as(token)).json()["bytes"] == len(data)

    finished = client.post(f"{API}/{upload}/finish", headers=_as(token))
    assert finished.status_code == 202, finished.text
    assert (finished.json()["filename"], finished.json()["pairs_count"]) == ("batch-7.zip", 50)
    accepted = client.post(
        f"/api/v1/imports/incoming/{finished.json()['delivery_id']}/accept",
        headers=_as(token, LOCAL),
    )
    assert accepted.status_code == 200, accepted.text


def test_an_open_delivery_is_the_key_that_opened_it_alone(client):
    mine, theirs = _key("partner-a"), _key("partner-b")
    upload = _open(client, mine)

    for method, path, kwargs in [
        ("GET", f"{API}/{upload}", {}),
        ("POST", f"{API}/{upload}/files", {"files": _parts(_pair("8801000000"))}),
        ("POST", f"{API}/{upload}/finish", {}),
        ("DELETE", f"{API}/{upload}", {}),
    ]:
        refused = client.request(method, path, headers=_as(theirs), **kwargs)
        assert refused.status_code == 404, (method, path, refused.text)
    assert client.get(f"{API}/{upload}", headers=_as(mine)).status_code == 200


def test_a_name_that_climbs_out_or_is_not_an_account_file_is_set_aside(client):
    token = _key()
    upload = _open(client, token)
    names = [
        "../../outside.session",
        "/etc/passwd.json",
        "C:/Windows/x.session",
        "folder/readme.txt",
        "folder/.hidden.session",
        "folder/CON.session",
        "a/b/c/d/e/f/g/h/i/deep.session",
        "good/8801700000000.session",
    ]
    sent = client.post(
        f"{API}/{upload}/files", files=_parts([(n, b"x") for n in names]), headers=_as(token)
    ).json()

    assert sent["kept"] == 1
    assert len(sent["skipped"]) == len(names) - 1
    root = delivery_uploads.receiving_root() / upload / "files"
    assert [p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()] == [
        "good/8801700000000.session"
    ]


def test_the_same_batch_sent_twice_is_the_same_files(client):
    """A batch whose answer was lost is sent again: kept once, counted once."""
    token = _key()
    upload = _open(client, token)
    batch = _parts(_pair("8801555555555"))

    first = client.post(f"{API}/{upload}/files", files=batch, headers=_as(token)).json()
    second = client.post(f"{API}/{upload}/files", files=batch, headers=_as(token)).json()

    assert (first["kept"], first["repeated"]) == (2, 0)
    assert (second["kept"], second["repeated"]) == (0, 2)
    assert second["files"] == 2


def test_from_another_device_a_key_reaches_the_pieces_and_nothing_more(client):
    token = _key()
    upload = _open(client, token)
    # Another route under the same delivery is not a delivery route.
    beside = client.post(f"{API}/{upload}/other", headers=_as(token))
    assert beside.status_code in (401, 403, 404)
    assert beside.status_code != 200
    # And the operator's screens stay closed to it, as before: on a PC the door refuses another
    # device (403) before the key is read; on a server the key is refused (401).
    assert client.get("/api/v1/imports/incoming", headers=_as(token)).status_code in (401, 403)


@pytest.mark.parametrize(
    ("method", "path", "allowed"),
    [
        ("POST", API, True),
        ("GET", API, False),
        ("GET", f"{API}/upl_{'a' * 32}", True),
        ("DELETE", f"{API}/upl_{'a' * 32}", True),
        ("PUT", f"{API}/upl_{'a' * 32}/zip", True),
        ("POST", f"{API}/upl_{'a' * 32}/files", True),
        ("POST", f"{API}/upl_{'a' * 32}/finish", True),
        ("GET", f"{API}/upl_{'a' * 32}/files", False),
        ("PUT", f"{API}/upl_{'a' * 32}/files", False),
        ("POST", f"{API}/upl_{'a' * 31}/files", False),
        ("POST", f"{API}/upl_{'a' * 32}/files/extra", False),
        ("POST", f"{API}/../imports/incoming", False),
    ],
)
def test_the_piece_routes_are_exactly_these(method, path, allowed):
    assert is_remote_route(method, path) is allowed


def test_a_piece_larger_than_a_piece_is_refused_before_it_is_read(client, monkeypatch):
    monkeypatch.setattr(delivery_uploads, "MAX_PIECE_BYTES", 1024)
    token = _key()
    upload = _open(client, token, kind="zip")

    big = client.put(f"{API}/{upload}/zip?offset=0", content=b"x" * (3 * 2**20), headers=_as(token))

    assert big.status_code == 413
    assert delivery_guard.ceiling_for("PUT", f"{API}/{upload}/zip") == 1024 + 2**20


def test_a_delivery_holds_at_most_its_files(client, monkeypatch):
    monkeypatch.setattr(delivery_uploads, "MAX_FILES", 3)
    token = _key()
    upload = _open(client, token)

    over = client.post(
        f"{API}/{upload}/files",
        files=_parts(_pair("8801000000001") + _pair("8801000000002")),
        headers=_as(token),
    )

    assert over.status_code == 413
    assert over.json()["code"] == "delivery.too_many_files"


def test_a_cancelled_delivery_leaves_nothing(client):
    token = _key()
    upload = _open(client, token)
    client.post(f"{API}/{upload}/files", files=_parts(_pair("8801999999999")), headers=_as(token))

    assert client.delete(f"{API}/{upload}", headers=_as(token)).status_code == 200
    assert not (delivery_uploads.receiving_root() / upload).exists()
    assert client.get(f"{API}/{upload}", headers=_as(token)).status_code == 404


def test_a_delivery_nobody_added_to_for_a_day_is_swept(client):
    token = _key()
    upload = _open(client, token)

    assert delivery_uploads.sweep_abandoned(now=time.time() + 2 * 86400) == 1
    assert not (delivery_uploads.receiving_root() / upload).exists()


def test_a_folder_delivery_whose_import_did_not_finish_keeps_its_files(client):
    token = _key()
    upload = _open(client, token)
    client.post(f"{API}/{upload}/files", files=_parts(_pair("8801444444444")), headers=_as(token))
    delivery_id = client.post(f"{API}/{upload}/finish", headers=_as(token)).json()["delivery_id"]
    accepted = client.post(
        f"/api/v1/imports/incoming/{delivery_id}/accept", headers=_as(token, LOCAL)
    ).json()
    files = incoming_deliveries.get_incoming_dir() / delivery_id / "files"

    incoming_deliveries.tidy_staged_source(Path(accepted["source_path"]), finished=False)
    assert files.is_dir()
    assert incoming_deliveries.get_incoming_delivery(delivery_id)["status"] == "pending"

    accepted = client.post(
        f"/api/v1/imports/incoming/{delivery_id}/accept", headers=_as(token, LOCAL)
    ).json()
    incoming_deliveries.tidy_staged_source(Path(accepted["source_path"]), finished=True)
    assert not files.exists()


def test_a_zip_member_that_is_not_an_account_file_is_refused_at_finish(client):
    """Higher ceilings must not let a bomb in: a 'session' of zeros squeezed ten-thousandfold."""
    token = _key()
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("x/8801.session", b"\x00" * (12 * 2**20))
    upload = _open(client, token, kind="zip")
    client.put(f"{API}/{upload}/zip?offset=0", content=archive.getvalue(), headers=_as(token))

    finished = client.post(f"{API}/{upload}/finish", headers=_as(token))

    assert finished.status_code == 413
    assert finished.json()["code"] == "delivery.not_an_account_file"


def test_a_key_that_asks_too_often_is_told_when_to_ask_again(client, monkeypatch):
    """A folder of 100,000 accounts is hundreds of requests; when a key's bucket is empty the
    page waits as long as it is told (`Retry-After`) instead of guessing."""
    from app.server.api import deps

    monkeypatch.setattr(deps, "_spend_token", lambda prefix, now=None: False)
    token = _key()

    refused = client.post(API, json={"kind": "files"}, headers=_as(token))

    assert refused.status_code == 429
    assert refused.headers["retry-after"] == "1"
