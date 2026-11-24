"""The hub's real-time WebSocket channel (H-14; D186, D191, D202, D217).

Every connected desktop app holds one persistent WebSocket at ``/hub/v1/connect``:

* **At the door:** the upgrade request carries ``Authorization: DPoP <token>`` and ``DPoP: <proof>``
  for ``GET /hub/v1/connect``, checked against the website's published Ed25519 keys, the replay
  store, the revocations table, and the installation registry -- identical to the HTTP routes. A
  handshake that fails any check is closed with code ``4401`` before ``accept()``. The checks run
  off the event loop: a key fetch or a database wait must not stall every other socket (D217).
* **Envelope (v1):** every frame in either direction is a JSON object
  ``{"v": 1, "id": str, "type": str, "seq": int, "ts": ISO-8601, "data": dict}``. Text frames
  only, at most ``MAX_FRAME_CHARS``, nested at most ``MAX_DEPTH`` deep, no NUL character in any
  string; anything else is answered with an ``error`` envelope, never a dropped socket (D217).
* **Hello first:** the first frame is ``hello`` (``reauth`` may come before it). A program older
  than ``MIN_CLIENT_VERSION`` is told ``update_required`` and closed with ``4426``.
* **Presence & heartbeat:** ``heartbeat`` every ``HEARTBEAT_SECONDS`` (30 s); an installation
  silent for more than ``OFFLINE_AFTER_SECONDS`` (90 s) is offline **and its socket is closed**
  (``4408``). When the access token has ``TOKEN_EXPIRING_SECONDS`` (120 s) or less to live the
  hub pushes ``token.expiring`` (with the heartbeat's answer, or by itself to a quiet socket) so
  the client can send ``reauth`` in-band; a token that runs out is closed with ``4401`` by the
  hub's own clock, whether or not the client says anything (D217).
* **Events & commands:** ``events.batch`` appends to the hash-chained ``events`` log under
  row-level security and answers with ``events.ack`` carrying the highest contiguous sequence;
  a command the hub pushes is acknowledged with ``command.ack``, accepted only for a command this
  connection was sent, and the acknowledgements kept are bounded (D217).
* **Instant revocation kill-switch:** when ``POST /hub/v1/revocations`` records a revoked
  installation or session, any live socket for it is immediately sent ``device.revoked`` (with
  the kind that was revoked) and closed with ``4401``. A revocation that lands while a socket is
  being opened is caught by a second check once it is registered (D217). One process only: a
  second hub process would need the revocation pushed to it too (D193).
* **Rate:** at most ``FRAMES_PER_WINDOW`` frames each ``WINDOW_SECONDS``; more closes the socket
  with ``4429``.
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import json
import re
import threading
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import structlog
from fastapi import WebSocket, WebSocketDisconnect
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.hub.auth.dpop import verify_proof
from app.hub.auth.errors import Refused
from app.hub.auth.tokens import ProgramClaims, verify_access_token
from app.hub.db import as_team, as_tenant
from app.hub.events import Incoming, append_batch
from app.hub.installations import record_contact, reported_version
from app.hub.revocations import Revoked, RevokedRefused, refuse_if_revoked

if TYPE_CHECKING:
    from app.hub.main import HubState

log = structlog.get_logger(__name__)

ENVELOPE_VERSION = 1
HEARTBEAT_SECONDS = 30
OFFLINE_AFTER_SECONDS = 90
TOKEN_EXPIRING_SECONDS = 120
MIN_CLIENT_VERSION = "0.1.0"

#: The largest text frame read: an events batch is at most 500 events of 8 KiB of data each.
MAX_FRAME_CHARS = 5 * 1024 * 1024
#: The deepest a frame's JSON may nest.
MAX_DEPTH = 32
#: At most this many frames in each window, per socket.
FRAMES_PER_WINDOW = 120
WINDOW_SECONDS = 10.0
#: Command acknowledgements kept per installation, and commands awaiting one.
ACKS_KEPT = 100
PENDING_COMMANDS_MAX = 1000
#: How long a sender waits for its frame to reach the socket before calling it undelivered.
DELIVERY_WAIT_SECONDS = 2.0

CLOSE_UNAUTHORIZED = 4401
CLOSE_REPLACED = 4000
CLOSE_PROTOCOL_ERROR = 4400
CLOSE_IDLE = 4408
CLOSE_UPDATE_REQUIRED = 4426
CLOSE_TOO_FAST = 4429

_ID_PATTERN = r"^[A-Za-z0-9_.:-]{1,64}$"
_TYPE_PATTERN = r"^[a-z][a-z0-9_.]{1,63}$"
_PLATFORM_PATTERN = r"^[a-z][a-z0-9_-]{1,31}$"
_VERSION_PART = re.compile(r"^(\d+)\.(\d+)\.(\d+)")

#: Frames a connection may send before ``hello``.
_BEFORE_HELLO = frozenset({"hello", "reauth"})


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
    delivered: bool = False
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
    greeted: bool = False
    last_command_id: str | None = None
    #: Commands this connection was sent and has not acknowledged, by id: when each was sent.
    pending_commands: dict[str, datetime] = field(default_factory=dict)
    #: The latest ``ACKS_KEPT`` acknowledgements, oldest first.
    acked_commands: dict[str, CommandAck] = field(default_factory=dict)
    #: The token expiry a ``token.expiring`` warning was already sent for.
    warned_for: datetime | None = None
    window_started: float = field(default_factory=time.monotonic)
    frames_in_window: int = 0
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

    def acknowledge(self, ack: CommandAck) -> None:
        """Keep ``ack``, dropping the oldest beyond ``ACKS_KEPT``."""
        self.acked_commands.pop(ack.command_id, None)
        self.acked_commands[ack.command_id] = ack
        while len(self.acked_commands) > ACKS_KEPT:
            self.acked_commands.pop(next(iter(self.acked_commands)))

    def too_fast(self) -> bool:
        """Count one frame; True once the window holds more than ``FRAMES_PER_WINDOW``."""
        now = time.monotonic()
        if now - self.window_started >= WINDOW_SECONDS:
            self.window_started, self.frames_in_window = now, 0
        self.frames_in_window += 1
        return self.frames_in_window > FRAMES_PER_WINDOW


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
        """Push a command envelope to a connected installation; its ``id`` once it reached the
        socket, or ``None`` if the installation is offline, has too many unacknowledged
        commands, or the frame was not delivered."""
        with self._lock:
            conn = self._active.get(installation_id)
        if conn is None or conn.closed or len(conn.pending_commands) >= PENDING_COMMANDS_MAX:
            return None
        cid = command_id or uuid.uuid4().hex
        conn.pending_commands[cid] = datetime.now(UTC)
        envelope = conn.next_envelope(command_type, data, msg_id=cid)
        if await self._enqueue(conn, envelope):
            return cid
        conn.pending_commands.pop(cid, None)
        return None

    async def revoke(self, revoked: Sequence[Revoked]) -> int:
        """Immediately notify and close any open socket whose installation or session was
        revoked. The sockets are told at once, side by side, not one after another."""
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
        results = await asyncio.gather(
            *(
                self._enqueue(
                    conn,
                    _revoked_envelope(conn, kind),
                    close_code=CLOSE_UNAUTHORIZED,
                    close_reason="revoked",
                )
                for conn, kind in doomed
            )
        )
        return sum(1 for delivered in results if delivered)

    async def _enqueue(
        self,
        conn: LiveConnection,
        envelope: dict[str, Any],
        *,
        close_code: int | None = None,
        close_reason: str = "",
    ) -> bool:
        """Hand ``envelope`` to the connection's loop and wait for it to be sent: True only if
        it reached the socket."""
        if conn.closed:
            return False
        item = _QueuedFrame(envelope=envelope, close_code=close_code, close_reason=close_reason)
        conn.inbox.put_nowait(item)
        try:
            await asyncio.wait_for(item.done.wait(), timeout=DELIVERY_WAIT_SECONDS)
        except TimeoutError:
            return False
        return item.delivered


def _revoked_envelope(conn: LiveConnection, kind: str) -> dict[str, Any]:
    """``device.revoked`` for what was revoked: an installation (sign out and wipe) or a session
    (sign in again)."""
    return conn.next_envelope("device.revoked", {"kind": kind, "reason": "revoked_on_the_website"})


def _authenticate_handshake(
    websocket: WebSocket, state: HubState
) -> tuple[ProgramClaims, str | None]:
    """The upgrade's checks. Blocking (a key fetch, the replay store, the database): it runs on
    a worker thread, never on the event loop (D217)."""
    from app.hub.kill import fleet_stopped
    from app.hub.main import CLIENT_VERSION

    if fleet_stopped(state.database):
        raise Refused("every computer is stopped at the hub")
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


def _contact(
    state: HubState, conn: LiveConnection, claims: ProgramClaims, *, cursor: bool = False
) -> int:
    """Refuse a revoked token, record the contact, and (``cursor``) read the acked sequence --
    one transaction, on a worker thread."""
    if state.database is None:
        return 0
    from app.hub.kill import fleet_stopped

    if fleet_stopped(state.database):
        raise Refused("every computer is stopped at the hub")
    with state.database.session() as db:
        refuse_if_revoked(db, claims)
        record_contact(db, claims, address=conn.address, version=conn.version)
        acked = _acked_sequence(db, claims) if cursor else 0
        db.commit()
    return acked


def _renew_leases(state: HubState, claims: ProgramClaims, lease_ids: list[Any]) -> dict[str, Any]:
    """The leases a heartbeat names, renewed (H-30): the same as ``POST /hub/v1/leases/renew``."""
    from app.hub.leases import LeaseRefused, renew

    if state.database is None:
        return {"renewed": [], "lost": [str(each) for each in lease_ids]}
    try:
        with state.database.session() as db:
            answer = renew(db, claims, lease_ids)
            db.commit()
    except LeaseRefused as refused:
        return {"renewed": [], "lost": [], "error": refused.code}
    return answer


def _still_allowed(state: HubState, claims: ProgramClaims) -> None:
    if state.database is None:
        return
    with state.database.session() as db:
        refuse_if_revoked(db, claims)


async def handle_connect(websocket: WebSocket, state: HubState) -> None:
    """The `/hub/v1/connect` WebSocket lifecycle."""
    try:
        claims, version = await asyncio.to_thread(_authenticate_handshake, websocket, state)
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
    receive_task: asyncio.Task[dict[str, Any]] | None = None
    inbox_task: asyncio.Task[_QueuedFrame] | None = None
    try:
        # A revocation that landed after the handshake's check and before `register` was not
        # seen by `ConnectionRegistry.revoke`: asked once more now that it would be.
        try:
            await asyncio.to_thread(_still_allowed, state, claims)
        except RevokedRefused as refused:
            await websocket.send_json(_revoked_envelope(conn, refused.kind))
            conn.closed = True
            await websocket.close(code=CLOSE_UNAUTHORIZED, reason="revoked")
            return
        while not conn.closed:
            if receive_task is None:
                receive_task = asyncio.create_task(websocket.receive())
            if inbox_task is None:
                inbox_task = asyncio.create_task(conn.inbox.get())
            done, _ = await asyncio.wait(
                {receive_task, inbox_task},
                timeout=_seconds_to_next_check(conn, datetime.now(UTC)),
                return_when=asyncio.FIRST_COMPLETED,
            )
            if inbox_task in done:
                queued = inbox_task.result()
                inbox_task = None
                try:
                    await websocket.send_json(queued.envelope)
                    queued.delivered = True
                    if queued.close_code is not None:
                        conn.closed = True
                        await websocket.close(code=queued.close_code, reason=queued.close_reason)
                finally:
                    queued.done.set()
                if conn.closed:
                    break
            if receive_task in done:
                message = receive_task.result()
                receive_task = None
                if message.get("type") == "websocket.disconnect":
                    break
                should_close = await _handle_message(conn, state, message)
                if should_close is not None:
                    conn.closed = True
                    await websocket.close(code=should_close[0], reason=should_close[1])
                    break
            if not done:
                should_close = await _on_tick(conn, state, datetime.now(UTC))
                if should_close is not None:
                    conn.closed = True
                    await websocket.close(code=should_close[0], reason=should_close[1])
                    break
    except WebSocketDisconnect:
        pass
    finally:
        conn.closed = True
        for task in (receive_task, inbox_task):
            if task is not None and not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, WebSocketDisconnect, Exception):
                    await task
        # Whoever waits on a frame this socket will never send is answered now, not in 2 s.
        while not conn.inbox.empty():
            conn.inbox.get_nowait().done.set()
        state.connections.unregister(conn)


def _seconds_to_next_check(conn: LiveConnection, now: datetime) -> float:
    """When the hub's own clock next has something to do for this socket: the token running
    out, the socket falling silent, or a quiet socket's expiry warning."""
    deadlines = [
        conn.claims.expires_at,
        conn.last_seen_at + timedelta(seconds=OFFLINE_AFTER_SECONDS),
    ]
    if conn.greeted and conn.warned_for != conn.claims.expires_at:
        deadlines.append(
            max(
                conn.claims.expires_at - timedelta(seconds=TOKEN_EXPIRING_SECONDS),
                conn.last_seen_at + timedelta(seconds=HEARTBEAT_SECONDS),
            )
        )
    return max(0.05, min((deadline - now).total_seconds() for deadline in deadlines))


async def _on_tick(conn: LiveConnection, state: HubState, now: datetime) -> tuple[int, str] | None:
    """The hub's clock, for a socket that said nothing: a token that ran out is closed, a
    socket silent past ``OFFLINE_AFTER_SECONDS`` is closed, and a quiet socket whose token is
    about to run out is warned once (a talking one is warned with its heartbeat's answer)."""
    if conn.claims.expires_at <= now:
        await _send_error(conn, None, "token_expired", "Sign in again.")
        return (CLOSE_UNAUTHORIZED, "token_expired")
    if (now - conn.last_seen_at).total_seconds() > OFFLINE_AFTER_SECONDS:
        await _send_error(conn, None, "silent", "No heartbeat: connect again.")
        return (CLOSE_IDLE, "silent")
    if (
        conn.greeted
        and conn.warned_for != conn.claims.expires_at
        and (conn.claims.expires_at - now).total_seconds() <= TOKEN_EXPIRING_SECONDS
        and (now - conn.last_seen_at).total_seconds() >= HEARTBEAT_SECONDS
    ):
        await _warn_expiring(conn, now)
    return None


async def _warn_expiring(conn: LiveConnection, now: datetime) -> None:
    seconds_left = (conn.claims.expires_at - now).total_seconds()
    conn.warned_for = conn.claims.expires_at
    await conn.websocket.send_json(
        conn.next_envelope(
            "token.expiring",
            {
                "expires_at": conn.claims.expires_at.isoformat(),
                "seconds_left": max(0, int(seconds_left)),
            },
        )
    )


async def _send_error(
    conn: LiveConnection, reply_to: str | None, code: str, message: str, **extra: Any
) -> None:
    await conn.websocket.send_json(
        conn.next_envelope(
            "error", {"reply_to": reply_to, "code": code, "message": message, **extra}
        )
    )


def _clean(value: Any) -> bool:
    """Whether a parsed frame nests at most ``MAX_DEPTH`` deep and no string in it, key or
    value, holds a NUL character (PostgreSQL's JSON refuses one). Walked without recursion."""
    stack: list[tuple[Any, int]] = [(value, 1)]
    while stack:
        item, depth = stack.pop()
        if depth > MAX_DEPTH:
            return False
        if isinstance(item, str):
            if "\x00" in item:
                return False
        elif isinstance(item, dict):
            for key, child in item.items():
                if "\x00" in key:
                    return False
                stack.append((child, depth + 1))
        elif isinstance(item, list):
            stack.extend((child, depth + 1) for child in item)
    return True


async def _handle_message(
    conn: LiveConnection, state: HubState, message: dict[str, Any]
) -> tuple[int, str] | None:
    """One ASGI message from the socket: a text frame is read; a binary one is answered."""
    if conn.too_fast():
        await _send_error(conn, None, "rate_limited", "Too many frames: slow down.")
        return (CLOSE_TOO_FAST, "too_fast")
    raw = message.get("text")
    if raw is None:
        await _send_error(conn, None, "text_only", "Send each frame as text JSON.")
        return None
    if len(raw) > MAX_FRAME_CHARS:
        await _send_error(conn, None, "too_large", "The frame is larger than the hub reads.")
        return (CLOSE_PROTOCOL_ERROR, "too_large")
    return await _handle_raw_frame(conn, state, raw)


async def _handle_raw_frame(
    conn: LiveConnection, state: HubState, raw: str
) -> tuple[int, str] | None:
    reply_id: str | None = None
    try:
        parsed = json.loads(raw)
        if not _clean(parsed):
            raise ValueError("too deep, or a NUL character")
        if isinstance(parsed, dict) and isinstance(parsed.get("id"), str):
            reply_id = parsed["id"][:64]
        envelope = EnvelopeIn.model_validate(parsed)
    except (ValueError, RecursionError, ValidationError):
        await _send_error(conn, reply_id, "invalid_envelope", "Frame is not a valid v1 envelope.")
        return None

    if envelope.v != ENVELOPE_VERSION:
        await _send_error(
            conn,
            envelope.id,
            "unsupported_version",
            f"Only envelope v{ENVELOPE_VERSION} is supported.",
        )
        return None

    conn.client_seq = envelope.seq
    now = datetime.now(UTC)

    # Except for `reauth`, an expired access token cannot be used to act on the socket.
    if envelope.type != "reauth" and conn.claims.expires_at <= now:
        await _send_error(conn, envelope.id, "token_expired", "Sign in again.")
        return (CLOSE_UNAUTHORIZED, "token_expired")

    if not conn.greeted and envelope.type not in _BEFORE_HELLO:
        await _send_error(conn, envelope.id, "hello_first", "Send hello first.")
        return None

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

    await _send_error(conn, envelope.id, "unknown_type", f"Unknown message type: {envelope.type}")
    return None


async def _refused(conn: LiveConnection, envelope: EnvelopeIn, refused: Refused) -> tuple[int, str]:
    """A refusal mid-connection: a revocation is told by its kind; anything else is only
    ``unauthorized``, which tells the app to sign in again and wipes nothing."""
    if isinstance(refused, RevokedRefused):
        await conn.websocket.send_json(_revoked_envelope(conn, refused.kind))
        return (CLOSE_UNAUTHORIZED, "revoked")
    log.info("hub.connect.refused_mid_connection", reason=refused.reason)
    await _send_error(conn, envelope.id, "unauthorized", "Sign in again.")
    return (CLOSE_UNAUTHORIZED, "unauthorized")


def _older_than(version: str | None, minimum: str) -> bool:
    """Whether ``version`` is older than ``minimum`` by its three numbers. A version that cannot
    be read is not judged."""
    if version is None:
        return False
    have, need = _VERSION_PART.match(version), _VERSION_PART.match(minimum)
    if have is None or need is None:
        return False
    return tuple(int(part) for part in have.groups()) < tuple(int(part) for part in need.groups())


async def _on_hello(
    conn: LiveConnection, state: HubState, envelope: EnvelopeIn, now: datetime
) -> tuple[int, str] | None:
    raw_version = envelope.data.get("version")
    if isinstance(raw_version, str):
        checked_version = reported_version(raw_version)
        if checked_version is not None:
            conn.version = checked_version
    raw_platform = envelope.data.get("platform")
    if isinstance(raw_platform, str) and re.fullmatch(_PLATFORM_PATTERN, raw_platform):
        conn.platform = raw_platform
    last_cmd = envelope.data.get("last_command_id")
    if isinstance(last_cmd, str) and 1 <= len(last_cmd) <= 64:
        conn.last_command_id = last_cmd

    if _older_than(conn.version, MIN_CLIENT_VERSION):
        await _send_error(
            conn,
            envelope.id,
            "update_required",
            "This version is too old: update the app.",
            min_client_version=MIN_CLIENT_VERSION,
        )
        return (CLOSE_UPDATE_REQUIRED, "update_required")

    try:
        acked_seq = await asyncio.to_thread(_contact, state, conn, conn.claims, cursor=True)
    except Refused as refused:
        return await _refused(conn, envelope, refused)

    conn.greeted = True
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
    try:
        await asyncio.to_thread(_contact, state, conn, conn.claims)
    except Refused as refused:
        return await _refused(conn, envelope, refused)

    state.connections.touch(conn, now=now)
    answer: dict[str, Any] = {
        "reply_to": envelope.id,
        "server_time": now.isoformat(),
        "token_expires_at": conn.claims.expires_at.isoformat(),
    }
    # The leases the program holds, renewed with every heartbeat (H-30, the spec's 6.6).
    held = envelope.data.get("leases")
    if isinstance(held, list) and held and conn.claims.allows("hub:assignments"):
        answer["leases"] = await asyncio.to_thread(_renew_leases, state, conn.claims, held)
    await conn.websocket.send_json(conn.next_envelope("heartbeat.ok", answer))
    seconds_left = (conn.claims.expires_at - now).total_seconds()
    if 0 < seconds_left <= TOKEN_EXPIRING_SECONDS and conn.warned_for != conn.claims.expires_at:
        await _warn_expiring(conn, now)
    return None


def _append(state: HubState, conn: LiveConnection, incoming: list[Incoming]) -> int:
    """Refuse a revoked token, record the contact and append the batch: one transaction, on a
    worker thread (it may wait on the event chain's lock)."""
    assert state.database is not None
    with state.database.session() as db:
        refuse_if_revoked(db, conn.claims)
        record_contact(db, conn.claims, address=conn.address, version=conn.version)
        acked = append_batch(db, conn.claims, incoming)
        db.commit()
    return acked


async def _on_events_batch(
    conn: LiveConnection, state: HubState, envelope: EnvelopeIn, now: datetime
) -> tuple[int, str] | None:
    from app.hub.main import EventsIn

    if not conn.claims.allows("hub:events"):
        await _send_error(
            conn,
            envelope.id,
            "insufficient_scope",
            "This program may not send events.",
            scope="hub:events",
        )
        return None
    if state.database is None:
        await _send_error(conn, envelope.id, "unavailable", "The hub cannot keep this now.")
        return None
    try:
        batch = EventsIn.model_validate(envelope.data)
    except ValidationError:
        await _send_error(conn, envelope.id, "invalid_events", "Events batch is not valid.")
        return None

    incoming = [
        Incoming(
            sequence=event.seq,
            type=event.type,
            occurred_at=event.ts,
            subject=event.subject,
            data=event.data,
        )
        for event in batch.events
    ]
    try:
        acked = await asyncio.to_thread(_append, state, conn, incoming)
    except Refused as refused:
        return await _refused(conn, envelope, refused)
    except DBAPIError:
        log.warning("hub.connect.events_not_kept", installation=conn.claims.installation_id)
        await _send_error(conn, envelope.id, "invalid_events", "Events batch is not valid.")
        return None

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
        await _send_error(
            conn,
            envelope.id,
            "invalid_command_ack",
            "command.ack requires command_id and status ('ok' or 'rejected').",
        )
        return None
    # Only a command this connection was sent is acknowledged: anything else would let one
    # installation grow the hub's memory with ids it made up (D217).
    if conn.pending_commands.pop(command_id, None) is None:
        await _send_error(
            conn, envelope.id, "unknown_command", "No command with that id is waiting."
        )
        return None
    conn.last_command_id = command_id
    conn.acknowledge(
        CommandAck(
            command_id=command_id,
            status=status,
            detail=detail[:500] if isinstance(detail, str) else None,
            acked_at=now,
        )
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


def _reauthenticate(state: HubState, conn: LiveConnection, token: str, proof: str) -> ProgramClaims:
    """The checks of a fresh token and proof sent in-band; on a worker thread, as the
    handshake's are."""
    new_claims = verify_access_token(
        token,
        keys=state.keys,
        issuer=state.settings.issuer,
        audience=state.settings.audience,
    )
    verify_proof(
        proof,
        method="GET",
        url=state.settings.public_url + conn.websocket.url.path,
        access_token=token,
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
    return new_claims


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
        await _send_error(conn, envelope.id, "unauthorized", "Sign in again.")
        return (CLOSE_UNAUTHORIZED, "unauthorized")

    try:
        new_claims = await asyncio.to_thread(
            _reauthenticate, state, conn, token.strip(), proof.strip()
        )
    except RevokedRefused as refused:
        await conn.websocket.send_json(_revoked_envelope(conn, refused.kind))
        return (CLOSE_UNAUTHORIZED, "revoked")
    except Refused as refused:
        log.info("hub.connect.reauth_refused", reason=refused.reason)
        await _send_error(conn, envelope.id, "unauthorized", "Sign in again.")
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
