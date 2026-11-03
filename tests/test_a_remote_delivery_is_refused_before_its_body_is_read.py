"""A delivery from another device is judged on its headers, before a byte of its body is read.

FastAPI reads a request's body before it resolves a route's dependencies, so the key check on
``POST /imports/upload`` and ``POST /imports/push`` used to run only once the whole body — from
anyone at all, through the saved tunnel — had been spooled into memory or ``%TEMP%``. The
route's own ``Content-Length`` check came later still and never saw a chunked body.
``DeliveryGuard`` asks the three questions a middleware can ask of the headers alone, and
wraps ``receive`` so a body that outgrows its own header is cut off at the ceiling.
"""

from __future__ import annotations

import asyncio
import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from app.server.main import create_app
from app.server.services import incoming_deliveries

LAN = {"host": "192.168.10.9:8765"}
LOCAL = {"host": "127.0.0.1:8765"}
MULTIPART = {"content-type": "multipart/form-data; boundary=tgsell"}
UPLOAD = "/api/v1/imports/upload"


@pytest.fixture
def app():
    from app.server.schema import ensure_schema

    ensure_schema()
    return create_app()


@pytest.fixture
def client(app):
    return TestClient(app, base_url="http://127.0.0.1:8765")


@pytest.fixture
def handler_untouched(monkeypatch):
    """The first thing the route does with a body it has read. If this runs, the guard let
    the body through."""
    entered: list[dict] = []

    def stage(**kwargs):
        entered.append(kwargs)
        raise AssertionError("the delivery handler ran")

    monkeypatch.setattr(incoming_deliveries, "stage_incoming_delivery", stage)
    return entered


def _key(scopes: list[str] | None = None) -> str:
    from app.server.infra.db import session_scope
    from app.server.services import api_keys

    with session_scope() as session:
        return api_keys.mint(session, name="friend", scopes=scopes or ["imports.run"]).token


def _zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("19998887776.session", b"dummy-telethon-session-bytes")
        zf.writestr("19998887776.json", json.dumps({"phone": "19998887776"}))
    return buf.getvalue()


def _ask(app, headers: dict[str, str], body: bytes = b"") -> tuple[int, dict, int]:
    """Call the ASGI app directly, counting how often it asked for the body.

    The strongest form of "before the body is read": the test client would hand the body
    over whether or not anything asked; this reports whether anything asked.
    """
    reads = 0
    sent: list[dict] = []

    async def receive():
        nonlocal reads
        reads += 1
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": UPLOAD,
        "raw_path": UPLOAD.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
        "client": ("192.168.10.20", 51234),
        "server": ("192.168.10.9", 8765),
    }
    asyncio.run(app(scope, receive, send))
    start = next(m for m in sent if m["type"] == "http.response.start")
    raw = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return start["status"], json.loads(raw), reads


def test_no_key_and_a_huge_declared_body_is_refused_without_reading_it(app, handler_untouched):
    status, problem, reads = _ask(
        app, {**LAN, **MULTIPART, "content-length": str(50 * 2**30)}, body=b"x" * 64
    )
    assert status == 401
    assert problem["code"] == "auth.api_key"
    assert reads == 0
    assert handler_untouched == []


def test_a_declared_body_over_the_ceiling_is_refused_on_the_header(app, handler_untouched):
    token = _key()
    too_big = str(incoming_deliveries.MAX_DELIVERY_BYTES + 2 * 2**20)
    status, problem, reads = _ask(
        app, {**LAN, **MULTIPART, "x-api-key": token, "content-length": too_big}, body=b"x" * 64
    )
    assert status == 413
    assert problem["code"] == "delivery.too_large"
    assert reads == 0
    assert handler_untouched == []


def test_a_body_with_no_length_is_refused_from_another_device(app, handler_untouched):
    token = _key()
    status, problem, reads = _ask(
        app,
        {**LAN, **MULTIPART, "authorization": f"Bearer {token}", "transfer-encoding": "chunked"},
        body=b"x" * 64,
    )
    assert status == 411
    assert problem["code"] == "delivery.length_required"
    assert reads == 0
    assert handler_untouched == []


def test_a_body_that_outgrows_its_own_header_is_cut_off_at_the_ceiling(
    app, handler_untouched, monkeypatch
):
    monkeypatch.setattr(incoming_deliveries, "MAX_DELIVERY_BYTES", 1024)
    token = _key()
    # The header says 100 bytes; what arrives is a megabyte more than the ceiling allows.
    status, problem, reads = _ask(
        app,
        {**LAN, **MULTIPART, "x-api-key": token, "content-length": "100"},
        body=b"x" * (1024 + 2**20 + 1),
    )
    assert status == 413
    assert problem["code"] == "delivery.too_large"
    assert reads == 1  # it took one look at the body, and that was the end of it
    assert handler_untouched == []


def test_a_key_that_is_not_shaped_like_ours_is_not_a_key(app, handler_untouched):
    status, problem, reads = _ask(
        app,
        {**LAN, **MULTIPART, "x-api-key": "letmein", "content-length": "64"},
        body=b"x" * 64,
    )
    assert status == 401
    assert problem["code"] == "auth.api_key"
    assert reads == 0
    assert handler_untouched == []


def test_a_delivery_from_this_machine_is_not_asked_any_of_it(client):
    """Local callers are behind the loopback guard and their own sign-in; the headers rule is
    for the one caller that reaches these routes from outside. A chunked local upload — no
    ``Content-Length`` at all — still reaches the route and is staged."""
    token = _key()
    archive = _zip()
    boundary = "tgsellboundary"
    body = (
        (
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="file"; filename="a.zip"\r\n'
            "Content-Type: application/zip\r\n\r\n"
        ).encode()
        + archive
        + f"\r\n--{boundary}--\r\n".encode()
    )

    def chunks():
        yield body

    res = client.post(
        UPLOAD,
        content=chunks(),
        headers={
            **LOCAL,
            "x-api-key": token,
            "content-type": f"multipart/form-data; boundary={boundary}",
        },
    )
    assert res.status_code == 202, res.text
    assert res.json()["pairs_count"] == 1

    # The same request from the WiFi is turned away on the missing length, before the body.
    res = client.post(
        UPLOAD,
        content=chunks(),
        headers={
            **LAN,
            "x-api-key": token,
            "content-type": f"multipart/form-data; boundary={boundary}",
        },
    )
    assert res.status_code == 411
    assert len(incoming_deliveries.list_incoming_deliveries()) == 1


def test_an_honest_remote_delivery_still_lands(client):
    token = _key()
    res = client.post(
        UPLOAD,
        files={"file": ("a.zip", _zip(), "application/zip")},
        headers={**LAN, "x-api-key": token},
    )
    assert res.status_code == 202, res.text
    assert res.json()["status"] == "pending_acceptance"
