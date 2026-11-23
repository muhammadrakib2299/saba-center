"""The hub's real-time WebSocket channel (H-14; D186, D191, D202, D217).

Every test uses real Ed25519 keys, real DPoP proofs, and the real PostgreSQL schema (`h001`..`h004`)
with row-level security enforced. Negative authorization tests come first.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session
from starlette.websockets import WebSocketDisconnect

from app.hub import connect
from app.hub.auth.keys import WebsiteKeys
from app.hub.config import HubSettings
from app.hub.connect import (
    CLOSE_IDLE,
    CLOSE_REPLACED,
    CLOSE_TOO_FAST,
    CLOSE_UNAUTHORIZED,
    CLOSE_UPDATE_REQUIRED,
    OFFLINE_AFTER_SECONDS,
)
from app.hub.db import HubDatabase
from app.hub.events import read_chain
from app.hub.main import create_app
from app.hub.revocations import Revoked, apply_revocations
from tests.hub_database import as_the_hubs_role, fresh_database, needs_database
from tests.hub_fakes import AUDIENCE, HUB, ISSUER, Installation, Website

CONNECT = "/hub/v1/connect"
CONNECT_URL = HUB + CONNECT
REVOCATIONS = "/hub/v1/revocations"

pytestmark = needs_database


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    made = fresh_database()
    yield made
    made.dispose()


@pytest.fixture
def website() -> Website:
    return Website()


@pytest.fixture
def installation() -> Installation:
    return Installation()


@pytest.fixture
def client(website: Website, engine: Engine) -> Iterator[TestClient]:
    database = HubDatabase(as_the_hubs_role())
    settings = HubSettings(
        issuer=ISSUER,
        audience=AUDIENCE,
        public_url=HUB,
        jwks_url=f"https://{ISSUER}/.well-known/jwks.json",
    )
    app = create_app(settings, keys=WebsiteKeys(website.jwks), database=database)
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        database.dispose()
        with engine.begin() as connection:
            connection.execute(text("set local session_replication_role = replica"))
            for table in (
                "events",
                "event_receipts",
                "device_cursors",
                "revocations",
                "installations",
                "tenants",
                "proof_ids",
            ):
                connection.execute(text(f"delete from {table}"))
            connection.execute(
                text(
                    "update event_chain_head set last_chain_seq = 0, last_hash = :genesis "
                    "where id = 1"
                ),
                {"genesis": "0" * 64},
            )


def _headers(
    installation: Installation, token: str, *, version: str | None = "2026.11.0"
) -> dict[str, str]:
    headers = {
        "Authorization": f"DPoP {token}",
        "DPoP": installation.proof("GET", CONNECT_URL, token),
    }
    if version is not None:
        headers["Saba-Client-Version"] = version
    return headers


def _envelope(
    msg_type: str,
    data: dict[str, Any] | None = None,
    *,
    seq: int = 1,
    msg_id: str | None = None,
    v: int = 1,
) -> dict[str, Any]:
    return {
        "v": v,
        "id": msg_id or f"msg-{seq}",
        "type": msg_type,
        "seq": seq,
        "ts": datetime.now(UTC).isoformat(),
        "data": data or {},
    }


def _revoked(kind: str, subject_id: str, *, seq: int = 1) -> dict[str, Any]:
    return {
        "seq": seq,
        "kind": kind,
        "id": subject_id,
        "at": datetime.now(UTC).isoformat(),
    }


# ------------------------------------------------------------------ negative authorization tests


def test_connect_refuses_missing_or_bearer_token_or_wrong_dpop_proof(
    client: TestClient, website: Website, installation: Installation
) -> None:
    token = website.token(installation, did="DV-WS-NEG1")
    other_key = Installation()

    # 1. No Authorization header
    with pytest.raises(WebSocketDisconnect) as exc_info, client.websocket_connect(CONNECT):
        pass
    assert exc_info.value.code == CLOSE_UNAUTHORIZED

    # 2. Bearer token instead of DPoP
    with (
        pytest.raises(WebSocketDisconnect) as exc_info,
        client.websocket_connect(
            CONNECT,
            headers={
                "Authorization": f"Bearer {token}",
                "DPoP": installation.proof("GET", CONNECT_URL, token),
            },
        ),
    ):
        pass
    assert exc_info.value.code == CLOSE_UNAUTHORIZED

    # 3. Proof signed by a different installation key than token's cnf.jkt
    with (
        pytest.raises(WebSocketDisconnect) as exc_info,
        client.websocket_connect(
            CONNECT,
            headers={
                "Authorization": f"DPoP {token}",
                "DPoP": other_key.proof("GET", CONNECT_URL, token),
            },
        ),
    ):
        pass
    assert exc_info.value.code == CLOSE_UNAUTHORIZED

    # 4. Proof signed for another path
    with (
        pytest.raises(WebSocketDisconnect) as exc_info,
        client.websocket_connect(
            CONNECT,
            headers={
                "Authorization": f"DPoP {token}",
                "DPoP": installation.proof("GET", HUB + "/hub/v1/whoami", token),
            },
        ),
    ):
        pass
    assert exc_info.value.code == CLOSE_UNAUTHORIZED


def test_connect_refuses_replayed_dpop_proof_and_revoked_installation(
    client: TestClient, website: Website, installation: Installation
) -> None:
    token = website.token(installation, did="DV-WS-REPLAY")
    proof = installation.proof("GET", CONNECT_URL, token)
    headers = {"Authorization": f"DPoP {token}", "DPoP": proof}

    with client.websocket_connect(CONNECT, headers=headers) as ws:
        ws.send_json(_envelope("hello"))
        reply = ws.receive_json()
        assert reply["type"] == "hello.ok"

    # Replaying the exact same DPoP proof jti on a second handshake is refused.
    with (
        pytest.raises(WebSocketDisconnect) as exc_info,
        client.websocket_connect(CONNECT, headers=headers),
    ):
        pass
    assert exc_info.value.code == CLOSE_UNAUTHORIZED

    # Revoking the installation blocks future handshakes even with a fresh proof.
    batch = website.revocations([_revoked("installation", "DV-WS-REPLAY")])
    assert client.post(REVOCATIONS, json={"batch": batch}).status_code == 200

    with (
        pytest.raises(WebSocketDisconnect) as exc_info,
        client.websocket_connect(CONNECT, headers=_headers(installation, token)),
    ):
        pass
    assert exc_info.value.code == CLOSE_UNAUTHORIZED


def test_events_batch_over_websocket_refuses_token_without_events_scope(
    client: TestClient, website: Website, installation: Installation
) -> None:
    token = website.token(installation, did="DV-WS-NOSCOPE", scope="hub:assignments")
    with client.websocket_connect(CONNECT, headers=_headers(installation, token)) as ws:
        ws.send_json(_envelope("hello", {}, seq=1))
        assert ws.receive_json()["type"] == "hello.ok"
        ws.send_json(
            _envelope(
                "events.batch",
                {
                    "events": [
                        {
                            "seq": 1,
                            "type": "session.started",
                            "ts": "2026-11-22T09:00:00Z",
                            "data": {},
                        }
                    ]
                },
                seq=1,
            )
        )
        reply = ws.receive_json()
        assert reply["type"] == "error"
        assert reply["data"]["code"] == "insufficient_scope"
        assert reply["data"]["scope"] == "hub:events"


# ------------------------------------------------------------------ protocol & functional tests


def test_hello_heartbeat_presence_and_token_expiring_warning(
    client: TestClient, website: Website, installation: Installation
) -> None:
    now = int(time.time())
    # Token expires in 85 seconds (within the 120-second warning window).
    token = website.token(installation, did="DV-WS-HEART", exp=now + 85)
    registry = client.app.state.hub.connections  # type: ignore[attr-defined]

    with client.websocket_connect(CONNECT, headers=_headers(installation, token)) as ws:
        ws.send_json(
            _envelope(
                "hello",
                {"version": "2026.11.2", "platform": "windows", "last_command_id": "cmd-0"},
                seq=1,
            )
        )
        hello = ws.receive_json()
        assert hello["type"] == "hello.ok"
        assert hello["data"]["installation"] == "DV-WS-HEART"
        assert hello["data"]["acked_seq"] == 0
        assert hello["data"]["heartbeat_seconds"] == 30
        assert hello["data"]["offline_after_seconds"] == 90

        assert registry.is_online("DV-WS-HEART") is True
        future = datetime.now(UTC) + timedelta(seconds=OFFLINE_AFTER_SECONDS + 5)
        assert registry.is_online("DV-WS-HEART", now=future) is False

        ws.send_json(_envelope("heartbeat", {}, seq=2))
        hb = ws.receive_json()
        assert hb["type"] == "heartbeat.ok"
        assert hb["data"]["reply_to"] == "msg-2"

        expiring = ws.receive_json()
        assert expiring["type"] == "token.expiring"
        assert 0 <= expiring["data"]["seconds_left"] <= 120

    # Once disconnected, presence reports offline immediately.
    assert registry.is_online("DV-WS-HEART") is False


def test_events_batch_persists_hash_chain_and_hello_reports_acked_cursor(
    client: TestClient,
    website: Website,
    installation: Installation,
    engine: Engine,
) -> None:
    tenant = str(uuid.uuid4())
    token = website.token(
        installation,
        did="DV-WS-EVENTS",
        knd="client",
        ten=tenant,
        scope="hub:events",
    )

    with client.websocket_connect(CONNECT, headers=_headers(installation, token)) as ws:
        _greet(ws)
        ws.send_json(
            _envelope(
                "events.batch",
                {
                    "events": [
                        {
                            "seq": 1,
                            "type": "account.checked",
                            "ts": "2026-11-22T09:00:00Z",
                            "subject": "acc-1",
                            "data": {"ok": True},
                        },
                        {
                            "seq": 2,
                            "type": "price.quoted",
                            "ts": "2026-11-22T09:01:00Z",
                            "subject": "BD",
                            "data": {"usd": "1.25"},
                        },
                    ]
                },
                seq=1,
            )
        )
        ack = ws.receive_json()
        assert ack["type"] == "events.ack"
        assert ack["data"] == {"reply_to": "msg-1", "acked": 2}

        # Resending seq 2 and adding seq 4 (out of order, missing 3) keeps acked at 2.
        ws.send_json(
            _envelope(
                "events.batch",
                {
                    "events": [
                        {
                            "seq": 2,
                            "type": "price.quoted",
                            "ts": "2026-11-22T09:01:00Z",
                            "subject": "BD",
                            "data": {"usd": "1.25"},
                        },
                        {
                            "seq": 4,
                            "type": "order.settled",
                            "ts": "2026-11-22T09:03:00Z",
                            "data": {"count": 1},
                        },
                    ]
                },
                seq=2,
            )
        )
        ack2 = ws.receive_json()
        assert ack2["data"]["acked"] == 2

        # Re-sending hello reports the persisted acked_seq = 2.
        ws.send_json(_envelope("hello", {}, seq=3))
        hello = ws.receive_json()
        assert hello["type"] == "hello.ok"
        assert hello["data"]["acked_seq"] == 2

    with Session(engine) as db:
        assert read_chain(db) is None
        count = db.execute(
            text("select count(*) from events where installation_id = 'DV-WS-EVENTS'")
        ).scalar_one()
        assert int(count) == 3


def test_command_push_and_command_ack_round_trip(
    client: TestClient, website: Website, installation: Installation
) -> None:
    token = website.token(installation, did="DV-WS-CMD")
    registry = client.app.state.hub.connections  # type: ignore[attr-defined]

    with client.websocket_connect(CONNECT, headers=_headers(installation, token)) as ws:
        ws.send_json(_envelope("hello", {}, seq=1))
        assert ws.receive_json()["type"] == "hello.ok"

        assert client.portal is not None
        cmd_id = client.portal.call(
            partial(
                registry.send_command,
                "DV-WS-CMD",
                "command.sync_grants",
                {"reason": "plan_upgraded"},
                command_id="cmd-sync-1",
            )
        )
        assert cmd_id == "cmd-sync-1"

        pushed = ws.receive_json()
        assert pushed["id"] == "cmd-sync-1"
        assert pushed["type"] == "command.sync_grants"
        assert pushed["data"] == {"reason": "plan_upgraded"}

        ws.send_json(
            _envelope(
                "command.ack",
                {"command_id": "cmd-sync-1", "status": "ok", "detail": "applied"},
                seq=2,
            )
        )
        ack_ok = ws.receive_json()
        assert ack_ok["type"] == "command.ack.ok"
        assert ack_ok["data"] == {
            "reply_to": "msg-2",
            "command_id": "cmd-sync-1",
            "status": "ok",
        }

        snap = registry.presence("DV-WS-CMD")
        assert snap is not None
        assert snap.last_command_id == "cmd-sync-1"
        assert snap.acked_commands["cmd-sync-1"].status == "ok"


def test_reauth_rotates_token_in_band_and_refuses_mismatched_installation(
    client: TestClient, website: Website, installation: Installation
) -> None:
    now = int(time.time())
    first_token = website.token(installation, did="DV-WS-REAUTH", exp=now + 60)
    refreshed_token = website.token(installation, did="DV-WS-REAUTH", exp=now + 900)
    other_installation = Installation()
    wrong_token = website.token(other_installation, did="DV-WS-OTHER", exp=now + 900)

    with client.websocket_connect(CONNECT, headers=_headers(installation, first_token)) as ws:
        ws.send_json(
            _envelope(
                "reauth",
                {
                    "token": refreshed_token,
                    "dpop": installation.proof("GET", CONNECT_URL, refreshed_token),
                },
                seq=1,
            )
        )
        ok = ws.receive_json()
        assert ok["type"] == "reauth.ok"
        assert ok["data"]["installation"] == "DV-WS-REAUTH"

        # Attempting to reauth into a different installation/key over the same socket closes 4401.
        ws.send_json(
            _envelope(
                "reauth",
                {
                    "token": wrong_token,
                    "dpop": other_installation.proof("GET", CONNECT_URL, wrong_token),
                },
                seq=2,
            )
        )
        err = ws.receive_json()
        assert err["type"] == "error"
        assert err["data"]["code"] == "unauthorized"
        with pytest.raises(WebSocketDisconnect) as exc_info:
            ws.receive_json()
        assert exc_info.value.code == CLOSE_UNAUTHORIZED


def test_revocation_batch_immediately_pushes_device_revoked_and_closes_live_socket(
    client: TestClient, website: Website, installation: Installation
) -> None:
    session_id = str(uuid.uuid4())
    token = website.token(installation, did="DV-WS-KILL", sid=session_id)

    with client.websocket_connect(CONNECT, headers=_headers(installation, token)) as ws:
        ws.send_json(_envelope("hello", {}, seq=1))
        assert ws.receive_json()["type"] == "hello.ok"

        # Website pushes a signed revocation batch for this session while the socket is open.
        batch = website.revocations([_revoked("session", session_id)])
        response = client.post(REVOCATIONS, json={"batch": batch})
        assert response.status_code == 200
        assert response.json() == {"received": 1, "new": 1}

        revoked_msg = ws.receive_json()
        assert revoked_msg["type"] == "device.revoked"
        assert revoked_msg["data"] == {
            "kind": "session",
            "reason": "revoked_on_the_website",
        }
        with pytest.raises(WebSocketDisconnect) as exc_info:
            ws.receive_json()
        assert exc_info.value.code == CLOSE_UNAUTHORIZED


def test_second_connection_for_same_installation_replaces_first(
    client: TestClient, website: Website, installation: Installation
) -> None:
    token = website.token(installation, did="DV-WS-REPLACE")
    with client.websocket_connect(CONNECT, headers=_headers(installation, token)) as first_ws:
        first_ws.send_json(_envelope("hello", {}, seq=1))
        assert first_ws.receive_json()["type"] == "hello.ok"

        with client.websocket_connect(CONNECT, headers=_headers(installation, token)) as second_ws:
            replaced_msg = first_ws.receive_json()
            assert replaced_msg["type"] == "error"
            assert replaced_msg["data"]["code"] == "replaced"
            with pytest.raises(WebSocketDisconnect) as exc_info:
                first_ws.receive_json()
            assert exc_info.value.code == CLOSE_REPLACED

            second_ws.send_json(_envelope("hello", {}, seq=1))
            assert second_ws.receive_json()["type"] == "hello.ok"


# ------------------------------------------------------------- the hub's own clock and limits (D217)


def _greet(ws: Any) -> None:
    ws.send_json(_envelope("hello", {}, seq=1))
    assert ws.receive_json()["type"] == "hello.ok"


def _closed_with(ws: Any) -> int:
    with pytest.raises(WebSocketDisconnect) as exc_info:
        ws.receive_json()
    return int(exc_info.value.code)


def test_a_token_that_runs_out_is_closed_by_the_hubs_clock_with_nothing_sent(
    client: TestClient, website: Website, installation: Installation
) -> None:
    token = website.token(installation, did="DV-WS-CLOCK", exp=int(time.time()) + 3)
    registry = client.app.state.hub.connections  # type: ignore[attr-defined]
    with client.websocket_connect(CONNECT, headers=_headers(installation, token)) as ws:
        _greet(ws)

        expired = ws.receive_json()

        assert expired["data"]["code"] == "token_expired"
        assert _closed_with(ws) == CLOSE_UNAUTHORIZED
    assert registry.is_online("DV-WS-CLOCK") is False


def test_a_silent_socket_is_closed(
    client: TestClient, website: Website, installation: Installation, monkeypatch: Any
) -> None:
    monkeypatch.setattr(connect, "OFFLINE_AFTER_SECONDS", 1)
    token = website.token(installation, did="DV-WS-SILENT")
    with client.websocket_connect(CONNECT, headers=_headers(installation, token)) as ws:
        _greet(ws)

        silent = ws.receive_json()

        assert silent["data"]["code"] == "silent"
        assert _closed_with(ws) == CLOSE_IDLE


def test_only_a_command_that_was_sent_is_acknowledged(
    client: TestClient, website: Website, installation: Installation
) -> None:
    token = website.token(installation, did="DV-WS-ACKS")
    registry = client.app.state.hub.connections  # type: ignore[attr-defined]
    with client.websocket_connect(CONNECT, headers=_headers(installation, token)) as ws:
        _greet(ws)

        ws.send_json(_envelope("command.ack", {"command_id": "never-sent", "status": "ok"}, seq=2))

        assert ws.receive_json()["data"]["code"] == "unknown_command"
        snap = registry.presence("DV-WS-ACKS")
        assert snap is not None
        assert snap.acked_commands == {}


def test_a_command_to_a_socket_that_is_gone_is_not_delivered(
    client: TestClient, website: Website, installation: Installation
) -> None:
    token = website.token(installation, did="DV-WS-GONE")
    registry = client.app.state.hub.connections  # type: ignore[attr-defined]
    with client.websocket_connect(CONNECT, headers=_headers(installation, token)) as ws:
        _greet(ws)
    assert client.portal is not None

    started = time.monotonic()
    delivered = client.portal.call(partial(registry.send_command, "DV-WS-GONE", "command.x", {}))

    assert delivered is None
    assert time.monotonic() - started < 1.0


def test_frames_the_hub_cannot_read_are_answered_and_the_socket_stays(
    client: TestClient, website: Website, installation: Installation
) -> None:
    token = website.token(installation, did="DV-WS-JUNK")
    with client.websocket_connect(CONNECT, headers=_headers(installation, token)) as ws:
        ws.send_bytes(b"binary")
        assert ws.receive_json()["data"]["code"] == "text_only"
        ws.send_text("[" * 200 + "]" * 200)
        assert ws.receive_json()["data"]["code"] == "invalid_envelope"
        ws.send_json(_envelope("hello", {"platform": "a" + chr(0) + "b"}, seq=1))
        assert ws.receive_json()["data"]["code"] == "invalid_envelope"

        _greet(ws)


def test_hello_comes_first(
    client: TestClient, website: Website, installation: Installation
) -> None:
    token = website.token(installation, did="DV-WS-FIRST")
    with client.websocket_connect(CONNECT, headers=_headers(installation, token)) as ws:
        ws.send_json(_envelope("heartbeat", {}, seq=1))

        assert ws.receive_json()["data"]["code"] == "hello_first"

        _greet(ws)


def test_a_program_older_than_the_oldest_allowed_is_told_to_update(
    client: TestClient, website: Website, installation: Installation
) -> None:
    token = website.token(installation, did="DV-WS-OLD")
    with client.websocket_connect(CONNECT, headers=_headers(installation, token)) as ws:
        ws.send_json(_envelope("hello", {"version": "0.0.9"}, seq=1))

        told = ws.receive_json()

        assert told["data"]["code"] == "update_required"
        assert _closed_with(ws) == CLOSE_UPDATE_REQUIRED


def test_too_many_frames_close_the_socket(
    client: TestClient, website: Website, installation: Installation, monkeypatch: Any
) -> None:
    monkeypatch.setattr(connect, "FRAMES_PER_WINDOW", 3)
    token = website.token(installation, did="DV-WS-FAST")
    with client.websocket_connect(CONNECT, headers=_headers(installation, token)) as ws:
        for seq in range(1, 4):
            ws.send_json(_envelope("heartbeat", {}, seq=seq))
            assert ws.receive_json()["data"]["code"] == "hello_first"
        ws.send_json(_envelope("heartbeat", {}, seq=4))

        assert ws.receive_json()["data"]["code"] == "rate_limited"
        assert _closed_with(ws) == CLOSE_TOO_FAST


def test_a_revoked_session_is_told_as_a_session_not_an_installation(
    client: TestClient, website: Website, installation: Installation, engine: Engine
) -> None:
    """Found by the database on the next heartbeat (the registry was not told of it here): the
    app must be told to sign in again, not to wipe the installation (D217)."""
    session_id = str(uuid.uuid4())
    token = website.token(installation, did="DV-WS-SESSION", sid=session_id)
    with client.websocket_connect(CONNECT, headers=_headers(installation, token)) as ws:
        _greet(ws)
        with Session(engine) as db:
            apply_revocations(db, [Revoked("session", session_id, datetime.now(UTC))])
            db.commit()

        ws.send_json(_envelope("heartbeat", {}, seq=2))

        told = ws.receive_json()
        assert told["type"] == "device.revoked"
        assert told["data"]["kind"] == "session"
        assert _closed_with(ws) == CLOSE_UNAUTHORIZED
