"""The hub's real-time WebSocket channel (H-14; D186, D191, D202, D206).

Every connected desktop app holds one persistent WebSocket at ``/hub/v1/connect``:

* **At the door:** the upgrade request carries ``Authorization: DPoP <token>`` and ``DPoP: <proof>``
  for ``GET /hub/v1/connect``, checked against the website's published Ed25519 keys, the replay
  store, the revocations table, and the installation registry — identical to the HTTP routes. A
  handshake that fails any check is closed with code ``4401`` before ``accept()``.
* **Envelope (v1):** every frame in either direction is a JSON object
  ``{"v": 1, "id": str, "type": str, "seq": int, "ts": ISO-8601, "data": dict}``.
* **Presence & heartbeat:** the client sends ``hello`` on connect and ``heartbeat`` every
  ``HEARTBEAT_SECONDS`` (30s); an installation silent for more than ``OFFLINE_AFTER_SECONDS``
  (90s) is considered offline. When the access token has ``TOKEN_EXPIRING_SECONDS`` (120s) or
  less to live, the hub pushes ``token.expiring`` so the client can refresh and send ``reauth``
  in-band without dropping the socket.
* **Events & commands:** ``events.batch`` appends to the hash-chained ``events`` log under
  row-level security and answers with ``events.ack`` carrying the highest contiguous sequence;
  server-pushed commands are acknowledged with ``command.ack``.
* **Instant revocation kill-switch:** when ``POST /hub/v1/revocations`` records a revoked
  installation or session, any live socket for it is immediately sent ``device.revoked`` and
  closed with code ``4401``.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import threading
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import structlog
from fastapi import WebSocket, WebSocketDisconnect
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.hub.auth.dpop import verify_proof
from app.hub.auth.errors import Refused
from app.hub.auth.tokens import ProgramClaims, verify_access_token
from app.hub.db import as_team, as_tenant
from app.hub.events import Incoming, append_batch
from app.hub.installations import record_contact, reported_version
from app.hub.revocations import Revoked, refuse_if_revoked

if TYPE_CHECKING:
    from app.hub.main import HubState

log = structlog.get_logger(__name__)

ENVELOPE_VERSION = 1
HEARTBEAT_SECONDS = 30
OFFLINE_AFTER_SECONDS = 90
TOKEN_EXPIRING_SECONDS = 120
MIN_CLIENT_VERSION = "0.1.0"

CLOSE_UNAUTHORIZED = 4401
CLOSE_REPLACED = 4000
CLOSE_PROTOCOL_ERROR = 4400

_ID_PATTERN = r"^[A-Za-z0-9_.:-]{1,64}$"
_TYPE_PATTERN = r"^[a-z][a-z0-9_.]{1,63}$"
_PLATFORM_PATTERN = r"^[a-z][a-z0-9_-]{1,31}$"


class EnvelopeIn(BaseModel):
    """One v1 frame sent by a connected installation (spec §6.6)."""

    model_config = ConfigDict(extra="forbid")

    v: int
    id: str = Field(pattern=_ID_PATTERN)
    type: str = Field(pattern=_TYPE_PATTERN)
    seq: int = Field(ge=1, le=2**53)
    ts: AwareDatetime
    data: dict[str, Any] = Field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class CommandAck:
    command_id: str
    status: str
    detail: str | None
    acked_at: datetime


@dataclass(frozen=True, slots=True)
class PresenceSnapshot:
    installation_id: str
    session_id: uuid.UUID
    account_id: uuid.UUID
    kind: str
    tenant: str | None
    version: str | None
    platform: str | None
    connected_at: datetime
    last_seen_at: datetime
    online: bool
    last_command_id: str | None
    acked_commands: dict[str, CommandAck]


@dataclass(slots=True)
class _QueuedFrame:
    envelope: dict[str, Any]
    close_code: int | None = None
    close_reason: str = ""
    done: asyncio.Event = field(default_factory=asyncio.Event)


@dataclass(slots=True)
class LiveConnection:
    """One active WebSocket connection held by the hub."""

    websocket: WebSocket
    claims: ProgramClaims
    address: str | None
    version: str | None
    platform: str | None = None
    connected_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    last_seen_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    server_seq: int = 0
    client_seq: int = 0
    last_command_id: str | None = None
    acked_commands: dict[str, CommandAck] = field(default_factory=dict)
    inbox: asyncio.Queue[_QueuedFrame] = field(default_factory=asyncio.Queue)
    closed: bool = False

    def next_envelope(
        self, msg_type: str, data: dict[str, Any], *, msg_id: str | None = None
    ) -> dict[str, Any]:
        self.server_seq += 1
        return {
            "v": ENVELOPE_VERSION,
            "id": msg_id or uuid.uuid4().hex,
            "type": msg_type,
            "seq": self.server_seq,
            "ts": datetime.now(UTC).isoformat(),
            "data": data,
        }

    def snapshot(self, *, now: datetime | None = None) -> PresenceSnapshot:
        current = now or datetime.now(UTC)
        age = (current - self.last_seen_at).total_seconds()
        return PresenceSnapshot(
            installation_id=self.claims.installation_id,
            session_id=self.claims.session_id,
            account_id=self.claims.account_id,
            kind=self.claims.kind,
            tenant=self.claims.tenant,
            version=self.version,
            platform=self.platform,
            connected_at=self.connected_at,
            last_seen_at=self.last_seen_at,
            online=(not self.closed) and age <= OFFLINE_AFTER_SECONDS,
            last_command_id=self.last_command_id,
            acked_commands=dict(self.acked_commands),
        )


class ConnectionRegistry:
    """Tracks live installation sockets, their 90-second presence window, command delivery,
    and immediate revocation teardown."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active: dict[str, LiveConnection] = {}
        self._last_presence: dict[str, PresenceSnapshot] = {}

    def __len__(self) -> int:
        with self._lock:
            return len(self._active)

    async def register(self, conn: LiveConnection) -> None:
        previous: LiveConnection | None = None
        with self._lock:
            previous = self._active.get(conn.claims.installation_id)
            self._active[conn.claims.installation_id] = conn
            self._last_presence[conn.claims.installation_id] = conn.snapshot()
        if previous is not None and previous is not conn and not previous.closed:
            await self._enqueue(
                previous,
                previous.next_envelope(
                    "error",
                    {
                        "code": "replaced",
                        "message": "Another connection for this installation took over.",
                    },
                ),
                close_code=CLOSE_REPLACED,
                close_reason="replaced",
            )

    def unregister(self, conn: LiveConnection) -> None:
        conn.closed = True
        with self._lock:
            snap = conn.snapshot()
            self._last_presence[conn.claims.installation_id] = PresenceSnapshot(
                installation_id=snap.installation_id,
                session_id=snap.session_id,
                account_id=snap.account_id,
                kind=snap.kind,
                tenant=snap.tenant,
                version=snap.version,
                platform=snap.platform,
                connected_at=snap.connected_at,
                last_seen_at=snap.last_seen_at,
                online=False,
                last_command_id=snap.last_command_id,
                acked_commands=snap.acked_commands,
            )
            if self._active.get(conn.claims.installation_id) is conn:
                self._active.pop(conn.claims.installation_id, None)

    def touch(self, conn: LiveConnection, *, now: datetime | None = None) -> None:
        conn.last_seen_at = now or datetime.now(UTC)
        with self._lock:
            self._last_presence[conn.claims.installation_id] = conn.snapshot(now=conn.last_seen_at)

    def presence(
        self, installation_id: str, *, now: datetime | None = None
    ) -> PresenceSnapshot | None:
        with self._lock:
            conn = self._active.get(installation_id)
            if conn is not None:
                return conn.snapshot(now=now)
            snap = self._last_presence.get(installation_id)
        return snap

    def is_online(self, installation_id: str, *, now: datetime | None = None) -> bool:
        snap = self.presence(installation_id, now=now)
        return bool(snap is not None and snap.online)

    async def send_command(
        self,
        installation_id: str,
        command_type: str,
        data: dict[str, Any],
        *,
        command_id: str | None = None,
    ) -> str | None:
        """Push a command envelope to a connected installation; returns its ``id`` or ``None`` if offline."""
        with self._lock:
            conn = self._active.get(installation_id)
        if conn is None or conn.closed:
            return None
        cid = command_id or uuid.uuid4().hex
        envelope = conn.next_envelope(command_type, data, msg_id=cid)
        delivered = await self._enqueue(conn, envelope)
        return cid if delivered else None

    async def revoke(self, revoked: Sequence[Revoked]) -> int:
        """Immediately notify and close any open socket whose installation or session was revoked."""
        installations = {item.subject_id for item in revoked if item.kind == "installation"}
        sessions = {item.subject_id for item in revoked if item.kind == "session"}
        if not installations and not sessions:
            return 0
        doomed: list[tuple[LiveConnection, str]] = []
        with self._lock:
            for conn in list(self._active.values()):
                if conn.closed:
                    continue
                if conn.claims.installation_id in installations:
                    doomed.append((conn, "installation"))
                elif str(conn.claims.session_id) in sessions:
                    doomed.append((conn, "session"))
        closed = 0
        for conn, kind in doomed:
            envelope = conn.next_envelope(
                "device.revoked",
                {"kind": kind, "reason": "revoked_on_the_website"},
            )
            if await self._enqueue(
                conn,
                envelope,
                close_code=CLOSE_UNAUTHORIZED,
                close_reason="revoked",
            ):
                closed += 1
        return closed

    async def _enqueue(
        self,
        conn: LiveConnection,
        envelope: dict[str, Any],
        *,
        close_code: int | None = None,
        close_reason: str = "",
    ) -> bool:
        if conn.closed:
            return False
        item = _QueuedFrame(envelope=envelope, close_code=close_code, close_reason=close_reason)
        conn.inbox.put_nowait(item)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(item.done.wait(), timeout=2.0)
        return True


import contextlib  # noqa: E402


def _authenticate_handshake(
    websocket: WebSocket, state: HubState
) -> tuple[ProgramClaims, str | None]:
    from app.hub.main import CLIENT_VERSION

    authorization = websocket.headers.getlist("authorization")
    if len(authorization) != 1:
        raise Refused("not exactly one Authorization header")
    scheme, _, token = authorization[0].partition(" ")
    token = token.strip()
    if scheme.lower() != "dpop" or not token:
        raise Refused("not a DPoP-bound token")
    proofs = websocket.headers.getlist("dpop")
    if len(proofs) != 1:
        raise Refused("not exactly one DPoP proof", proof=True)
    claims = verify_access_token(
        token, keys=state.keys, issuer=state.settings.issuer, audience=state.settings.audience
    )
    verify_proof(
        proofs[0],
        method="GET",
        url=state.settings.public_url + websocket.url.path,
        access_token=token,
        expected_jkt=claims.jkt,
        replay=state.replay,
        max_age=state.settings.dpop_max_age_seconds,
        clock_skew=state.settings.dpop_clock_skew_seconds,
    )
    version = reported_version(websocket.headers.get(CLIENT_VERSION))
    address = websocket.client.host if websocket.client else None
    if state.database is not None:
        with state.database.session() as db:
            refuse_if_revoked(db, claims)
            record_contact(db, claims, address=address, version=version)
            db.commit()
    return claims, version


def _acked_sequence(db: Session, claims: ProgramClaims) -> int:
    if claims.kind == "client":
        as_tenant(db, claims.tenant or "")
    else:
        as_team(db)
    row = db.execute(
        text("select acked_sequence from device_cursors where installation_id = :id"),
        {"id": claims.installation_id},
    ).scalar_one_or_none()
    return int(row) if row is not None else 0


async def handle_connect(websocket: WebSocket, state: HubState) -> None:
    """The `/hub/v1/connect` WebSocket lifecycle."""
    try:
        claims, version = _authenticate_handshake(websocket, state)
    except Refused as refused:
        log.info("hub.connect.refused", reason=refused.reason)
        await websocket.close(code=CLOSE_UNAUTHORIZED, reason="unauthorized")
        return

    await websocket.accept()
    conn = LiveConnection(
        websocket=websocket,
        claims=claims,
        address=websocket.client.host if websocket.client else None,
        version=version,
    )
    await state.connections.register(conn)
    receive_task: asyncio.Task[str] | None = None
    inbox_task: asyncio.Task[_QueuedFrame] | None = None
    try:
        while not conn.closed:
            if receive_task is None:
                receive_task = asyncio.create_task(websocket.receive_text())
            if inbox_task is None:
                inbox_task = asyncio.create_task(conn.inbox.get())
            done, _ = await asyncio.wait(
                {receive_task, inbox_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            if inbox_task in done:
                queued = inbox_task.result()
                inbox_task = None
                try:
                    await websocket.send_json(queued.envelope)
                    if queued.close_code is not None:
                        conn.closed = True
                        await websocket.close(code=queued.close_code, reason=queued.close_reason)
                finally:
                    queued.done.set()
                if conn.closed:
                    break
            if receive_task in done:
                raw = receive_task.result()
                receive_task = None
                should_close = await _handle_raw_frame(conn, state, raw)
                if should_close is not None:
                    conn.closed = True
                    await websocket.close(code=should_close[0], reason=should_close[1])
                    break
    except WebSocketDisconnect:
        pass
    finally:
        for task in (receive_task, inbox_task):
            if task is not None and not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, WebSocketDisconnect, Exception):
                    await task
        state.connections.unregister(conn)


async def _handle_raw_frame(
    conn: LiveConnection, state: HubState, raw: str
) -> tuple[int, str] | None:
    reply_id: str | None = None
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict) and isinstance(parsed.get("id"), str):
            reply_id = parsed["id"][:64]
        envelope = EnvelopeIn.model_validate(parsed)
    except (json.JSONDecodeError, ValidationError):
        await conn.websocket.send_json(
            conn.next_envelope(
                "error",
                {
                    "reply_to": reply_id,
                    "code": "invalid_envelope",
                    "message": "Frame is not a valid v1 envelope.",
                },
            )
        )
        return None

    if envelope.v != ENVELOPE_VERSION:
        await conn.websocket.send_json(
            conn.next_envelope(
                "error",
                {
                    "reply_to": envelope.id,
                    "code": "unsupported_version",
                    "message": f"Only envelope v{ENVELOPE_VERSION} is supported.",
                },
            )
        )
        return None

    conn.client_seq = envelope.seq
    now = datetime.now(UTC)

    # Except for `reauth`, an expired access token cannot be used to act on the socket.
    if envelope.type != "reauth" and conn.claims.expires_at <= now:
        await conn.websocket.send_json(
            conn.next_envelope(
                "error",
                {
                    "reply_to": envelope.id,
                    "code": "token_expired",
                    "message": "Sign in again.",
                },
            )
        )
        return (CLOSE_UNAUTHORIZED, "token_expired")

    if envelope.type == "hello":
        return await _on_hello(conn, state, envelope, now)
    if envelope.type == "heartbeat":
        return await _on_heartbeat(conn, state, envelope, now)
    if envelope.type == "events.batch":
        return await _on_events_batch(conn, state, envelope, now)
    if envelope.type == "command.ack":
        return await _on_command_ack(conn, state, envelope, now)
    if envelope.type == "reauth":
        return await _on_reauth(conn, state, envelope, now)

    await conn.websocket.send_json(
        conn.next_envelope(
            "error",
            {
                "reply_to": envelope.id,
                "code": "unknown_type",
                "message": f"Unknown message type: {envelope.type}",
            },
        )
    )
    return None


async def _on_hello(
    conn: LiveConnection, state: HubState, envelope: EnvelopeIn, now: datetime
) -> tuple[int, str] | None:
    raw_version = envelope.data.get("version")
    if isinstance(raw_version, str):
        checked_version = reported_version(raw_version)
        if checked_version is not None:
            conn.version = checked_version
    raw_platform = envelope.data.get("platform")
    if isinstance(raw_platform, str) and 1 <= len(raw_platform) <= 32:
        conn.platform = raw_platform
    last_cmd = envelope.data.get("last_command_id")
    if isinstance(last_cmd, str) and 1 <= len(last_cmd) <= 64:
        conn.last_command_id = last_cmd

    acked_seq = 0
    if state.database is not None:
        try:
            with state.database.session() as db:
                refuse_if_revoked(db, conn.claims)
                record_contact(db, conn.claims, address=conn.address, version=conn.version)
                acked_seq = _acked_sequence(db, conn.claims)
                db.commit()
        except Refused:
            await conn.websocket.send_json(
                conn.next_envelope(
                    "device.revoked",
                    {"kind": "installation", "reason": "revoked_on_the_website"},
                )
            )
            return (CLOSE_UNAUTHORIZED, "revoked")

    state.connections.touch(conn, now=now)
    await conn.websocket.send_json(
        conn.next_envelope(
            "hello.ok",
            {
                "reply_to": envelope.id,
                "installation": conn.claims.installation_id,
                "kind": conn.claims.kind,
                "tenant": conn.claims.tenant,
                "acked_seq": acked_seq,
                "heartbeat_seconds": HEARTBEAT_SECONDS,
                "offline_after_seconds": OFFLINE_AFTER_SECONDS,
                "min_client_version": MIN_CLIENT_VERSION,
                "token_expires_at": conn.claims.expires_at.isoformat(),
            },
        )
    )
    return None


async def _on_heartbeat(
    conn: LiveConnection, state: HubState, envelope: EnvelopeIn, now: datetime
) -> tuple[int, str] | None:
    if state.database is not None:
        try:
            with state.database.session() as db:
                refuse_if_revoked(db, conn.claims)
                record_contact(db, conn.claims, address=conn.address, version=conn.version)
                db.commit()
        except Refused:
            await conn.websocket.send_json(
                conn.next_envelope(
                    "device.revoked",
                    {"kind": "installation", "reason": "revoked_on_the_website"},
                )
            )
            return (CLOSE_UNAUTHORIZED, "revoked")

    state.connections.touch(conn, now=now)
    await conn.websocket.send_json(
        conn.next_envelope(
            "heartbeat.ok",
            {
                "reply_to": envelope.id,
                "server_time": now.isoformat(),
                "token_expires_at": conn.claims.expires_at.isoformat(),
            },
        )
    )
    seconds_left = (conn.claims.expires_at - now).total_seconds()
    if 0 < seconds_left <= TOKEN_EXPIRING_SECONDS:
        await conn.websocket.send_json(
            conn.next_envelope(
                "token.expiring",
                {
                    "expires_at": conn.claims.expires_at.isoformat(),
                    "seconds_left": max(0, int(seconds_left)),
                },
            )
        )
    return None


async def _on_events_batch(
    conn: LiveConnection, state: HubState, envelope: EnvelopeIn, now: datetime
) -> tuple[int, str] | None:
    from app.hub.main import EventsIn

    if not conn.claims.allows("hub:events"):
        await conn.websocket.send_json(
            conn.next_envelope(
                "error",
                {
                    "reply_to": envelope.id,
                    "code": "insufficient_scope",
                    "scope": "hub:events",
                    "message": "This program may not send events.",
                },
            )
        )
        return None
    if state.database is None:
        await conn.websocket.send_json(
            conn.next_envelope(
                "error",
                {
                    "reply_to": envelope.id,
                    "code": "unavailable",
                    "message": "The hub cannot keep this now.",
                },
            )
        )
        return None
    try:
        batch = EventsIn.model_validate(envelope.data)
    except ValidationError:
        await conn.websocket.send_json(
            conn.next_envelope(
                "error",
                {
                    "reply_to": envelope.id,
                    "code": "invalid_events",
                    "message": "Events batch is not valid.",
                },
            )
        )
        return None

    try:
        with state.database.session() as db:
            refuse_if_revoked(db, conn.claims)
            record_contact(db, conn.claims, address=conn.address, version=conn.version)
            acked = append_batch(
                db,
                conn.claims,
                [
                    Incoming(
                        sequence=event.seq,
                        type=event.type,
                        occurred_at=event.ts,
                        subject=event.subject,
                        data=event.data,
                    )
                    for event in batch.events
                ],
            )
            db.commit()
    except Refused:
        await conn.websocket.send_json(
            conn.next_envelope(
                "device.revoked",
                {"kind": "installation", "reason": "revoked_on_the_website"},
            )
        )
        return (CLOSE_UNAUTHORIZED, "revoked")

    state.connections.touch(conn, now=now)
    await conn.websocket.send_json(
        conn.next_envelope(
            "events.ack",
            {
                "reply_to": envelope.id,
                "acked": acked,
            },
        )
    )
    return None


async def _on_command_ack(
    conn: LiveConnection, state: HubState, envelope: EnvelopeIn, now: datetime
) -> tuple[int, str] | None:
    command_id = envelope.data.get("command_id")
    status = envelope.data.get("status")
    detail = envelope.data.get("detail")
    if (
        not isinstance(command_id, str)
        or not 1 <= len(command_id) <= 64
        or status not in {"ok", "rejected"}
        or (detail is not None and not isinstance(detail, str))
    ):
        await conn.websocket.send_json(
            conn.next_envelope(
                "error",
                {
                    "reply_to": envelope.id,
                    "code": "invalid_command_ack",
                    "message": "command.ack requires command_id and status ('ok' or 'rejected').",
                },
            )
        )
        return None
    conn.last_command_id = command_id
    conn.acked_commands[command_id] = CommandAck(
        command_id=command_id,
        status=status,
        detail=detail[:500] if isinstance(detail, str) else None,
        acked_at=now,
    )
    state.connections.touch(conn, now=now)
    await conn.websocket.send_json(
        conn.next_envelope(
            "command.ack.ok",
            {
                "reply_to": envelope.id,
                "command_id": command_id,
                "status": status,
            },
        )
    )
    return None


async def _on_reauth(
    conn: LiveConnection, state: HubState, envelope: EnvelopeIn, now: datetime
) -> tuple[int, str] | None:
    token = envelope.data.get("token")
    proof = envelope.data.get("dpop")
    if (
        not isinstance(token, str)
        or not token.strip()
        or not isinstance(proof, str)
        or not proof.strip()
    ):
        await conn.websocket.send_json(
            conn.next_envelope(
                "error",
                {
                    "reply_to": envelope.id,
                    "code": "unauthorized",
                    "message": "Sign in again.",
                },
            )
        )
        return (CLOSE_UNAUTHORIZED, "unauthorized")

    try:
        new_claims = verify_access_token(
            token.strip(),
            keys=state.keys,
            issuer=state.settings.issuer,
            audience=state.settings.audience,
        )
        verify_proof(
            proof.strip(),
            method="GET",
            url=state.settings.public_url + conn.websocket.url.path,
            access_token=token.strip(),
            expected_jkt=new_claims.jkt,
            replay=state.replay,
            max_age=state.settings.dpop_max_age_seconds,
            clock_skew=state.settings.dpop_clock_skew_seconds,
        )
        if (
            new_claims.installation_id != conn.claims.installation_id
            or not hmac.compare_digest(new_claims.jkt, conn.claims.jkt)
            or new_claims.kind != conn.claims.kind
            or new_claims.tenant != conn.claims.tenant
        ):
            raise Refused("reauth token does not match the connected installation")
        if state.database is not None:
            with state.database.session() as db:
                refuse_if_revoked(db, new_claims)
                record_contact(db, new_claims, address=conn.address, version=conn.version)
                db.commit()
    except Refused as refused:
        log.info("hub.connect.reauth_refused", reason=refused.reason)
        await conn.websocket.send_json(
            conn.next_envelope(
                "error",
                {
                    "reply_to": envelope.id,
                    "code": "unauthorized",
                    "message": "Sign in again.",
                },
            )
        )
        return (CLOSE_UNAUTHORIZED, "unauthorized")

    conn.claims = new_claims
    state.connections.touch(conn, now=now)
    await conn.websocket.send_json(
        conn.next_envelope(
            "reauth.ok",
            {
                "reply_to": envelope.id,
                "installation": new_claims.installation_id,
                "token_expires_at": new_claims.expires_at.isoformat(),
            },
        )
    )
    return None
