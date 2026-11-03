"""Several ZIPs, or ZIPs and loose files together, arrive as one staged delivery.

The Imports page lets the operator pick more than one archive and sends every selection
through the repeated ``files`` field. The route handled exactly one ZIP there: a second was
silently dropped, and two together answered *"No valid .session or .json files found"* over a
perfectly good delivery. Each archive's members now go in under a folder named after it, so
the same number in two archives stays two pairs, and loose files sit at the top as before.
"""

from __future__ import annotations

import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from app.server.infra.secrets import secret_box
from app.server.main import create_app
from app.server.services import incoming_deliveries

LAN = {"host": "192.168.10.9:8765"}


@pytest.fixture
def client():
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


def _pair(phone: str, folder: str = "") -> dict[str, bytes]:
    prefix = f"{folder}/" if folder else ""
    return {
        f"{prefix}{phone}.session": b"dummy-telethon-session-bytes",
        f"{prefix}{phone}.json": json.dumps({"phone": phone}).encode(),
    }


def _zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _extracted(delivery_id: str) -> list[str]:
    _manifest, dest = incoming_deliveries.extract_and_accept_delivery(delivery_id)
    return sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file())


def test_two_zips_and_loose_files_become_one_delivery(client):
    token = _key()
    loose = _pair("19998887772")
    res = client.post(
        "/api/v1/imports/upload",
        files=[
            ("files", ("one.zip", _zip(_pair("19998887771")), "application/zip")),
            ("files", ("two.zip", _zip(_pair("19998887771", "US")), "application/zip")),
            (
                "files",
                ("19998887772.session", loose["19998887772.session"], "application/octet-stream"),
            ),
            ("files", ("19998887772.json", loose["19998887772.json"], "application/json")),
            ("files", (".DS_Store", b"noise", "application/octet-stream")),
        ],
        headers={**LAN, "x-api-key": token},
    )
    assert res.status_code == 202, res.text
    assert res.json()["file_count"] == 6
    assert res.json()["pairs_count"] == 3

    assert _extracted(res.json()["delivery_id"]) == [
        "19998887772.json",
        "19998887772.session",
        "one/19998887771.json",
        "one/19998887771.session",
        "two/US/19998887771.json",
        "two/US/19998887771.session",
    ]


def test_two_archives_with_the_same_name_stay_apart(client):
    token = _key()
    res = client.post(
        "/api/v1/imports/upload",
        files=[
            ("files", ("accounts.zip", _zip(_pair("19998887771")), "application/zip")),
            ("files", ("accounts.zip", _zip(_pair("19998887771")), "application/zip")),
        ],
        headers={**LAN, "x-api-key": token},
    )
    assert res.status_code == 202, res.text
    assert res.json()["pairs_count"] == 2
    assert _extracted(res.json()["delivery_id"]) == [
        "accounts-2/19998887771.json",
        "accounts-2/19998887771.session",
        "accounts/19998887771.json",
        "accounts/19998887771.session",
    ]


def test_a_single_zip_is_staged_as_it_is(client):
    """One archive keeps its own layout — the folder-per-archive is for telling several apart."""
    token = _key()
    res = client.post(
        "/api/v1/imports/upload",
        files=[("files", ("one.zip", _zip(_pair("19998887771", "BD")), "application/zip"))],
        headers={**LAN, "x-api-key": token},
    )
    assert res.status_code == 202, res.text
    assert _extracted(res.json()["delivery_id"]) == [
        "BD/19998887771.json",
        "BD/19998887771.session",
    ]


def test_a_file_that_is_not_an_archive_is_named(client):
    token = _key()
    res = client.post(
        "/api/v1/imports/upload",
        files=[
            ("files", ("one.zip", _zip(_pair("19998887771")), "application/zip")),
            ("files", ("broken.zip", b"PK\x03\x04not really", "application/zip")),
        ],
        headers={**LAN, "x-api-key": token},
    )
    assert res.status_code == 422
    assert res.json()["detail"] == "broken.zip is not a valid ZIP archive."
    assert incoming_deliveries.list_incoming_deliveries() == []


def test_nothing_usable_says_what_is_accepted(client):
    token = _key()
    res = client.post(
        "/api/v1/imports/upload",
        files=[
            ("files", ("notes.txt", b"hello", "text/plain")),
            ("files", ("empty.zip", _zip({"readme.txt": b"nothing"}), "application/zip")),
        ],
        headers={**LAN, "x-api-key": token},
    )
    assert res.status_code == 422
    assert "ZIP archives containing them" in res.json()["detail"]
