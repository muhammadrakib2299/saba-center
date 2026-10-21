"""The loopback SOCKS5 bridge TG Lab opens so a GUI Telegram dials through the account's exit.

The security-critical part — that it forwards through the exit and never direct, and refuses to
exist without one — is tested here. The upstream to the real exit is a seam (`_open_upstream`),
proven separately against NodeMaven; these tests drive the SOCKS5 front and the piping with a
local echo target so they are deterministic and offline.

The exit is the account's row, as every dial reads it — not its sidecar, which names the exit the
account was imported with (`test_tglab_uses_the_current_exit.py`, T1).
"""

from __future__ import annotations

import json
import socket
import struct
import threading

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.server.domain.errors import ConflictError, NotFoundError
from app.server.domain.sidecar import parse_sidecar
from app.server.domain.states import Availability, Liveness
from app.server.infra.models import Account, Base
from app.server.infra.secrets import secret_box
from app.server.services import exit_bridge
from app.server.services import proxies as proxy_service


@pytest.fixture(autouse=True)
def db(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr("app.server.infra.db._engine", engine)
    monkeypatch.setattr("app.server.infra.db._SessionFactory", factory)
    secret_box.unlock(b"12345678901234567890123456789012")
    yield factory
    exit_bridge.stop_all()
    secret_box.lock()


@pytest.fixture
def echo_target():
    """A plain TCP server that echoes back whatever it receives — the bridge's 'Telegram'."""
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(4)
    stop = threading.Event()

    def serve() -> None:
        server.settimeout(0.2)
        while not stop.is_set():
            try:
                conn, _ = server.accept()
            except OSError:
                continue
            threading.Thread(target=_echo, args=(conn,), daemon=True).start()

    def _echo(conn: socket.socket) -> None:
        with conn:
            while chunk := conn.recv(4096):
                conn.sendall(chunk)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    yield server.getsockname()[1]
    stop.set()
    thread.join(timeout=2)
    server.close()


def _write_sidecar(phone: str, proxy: list | None) -> None:
    """An account on the exit ``proxy`` (a sidecar's ``[kind, host, port, rdns, user, pass]``),
    or on none — written where a dial reads it, the account's exit row."""
    from app.server.infra.db import session_scope

    with session_scope() as session:
        row = None
        if proxy is not None:
            value = parse_sidecar(json.loads(json.dumps({"phone": phone, "proxy": proxy}))).proxy
            row = proxy_service.get_or_create(session, value)
        session.add(
            Account(
                phone=phone,
                availability=Availability.SELLABLE,
                liveness=Liveness.ALIVE,
                vault_path=f"accounts/{phone}",
                proxy_id=row.id if row is not None else None,
            )
        )


def _socks5_fetch(
    host: str, port: int, target_host: str, target_port: int, payload: bytes
) -> bytes:
    """Speak SOCKS5 to the bridge, CONNECT to the target, send payload, read the echo back."""
    s = socket.create_connection((host, port), timeout=5)
    s.settimeout(5)
    try:
        s.sendall(bytes([0x05, 0x01, 0x00]))  # one method: no auth
        assert s.recv(2) == bytes([0x05, 0x00])
        dst = target_host.encode()
        s.sendall(bytes([0x05, 0x01, 0x00, 0x03, len(dst)]) + dst + struct.pack(">H", target_port))
        reply = s.recv(10)
        assert reply[0] == 0x05 and reply[1] == 0x00, f"bridge refused: {reply!r}"
        s.sendall(payload)
        got = b""
        while len(got) < len(payload):
            got += s.recv(4096)
        return got
    finally:
        s.close()


def test_the_bridge_forwards_a_connection_through_to_the_target(echo_target, monkeypatch):
    # The upstream seam opens a *direct* socket to the target, standing in for "through the exit":
    # this exercises the SOCKS5 greeting, the CONNECT request, the success reply and the pipe.
    import asyncio

    async def direct_upstream(exit_value, host, port):
        return socket.create_connection((host, port))

    monkeypatch.setattr(exit_bridge, "_open_upstream", direct_upstream)
    _write_sidecar("111", [2, "exit.example.net", 1080, True, "u", "p"])

    packet = exit_bridge.start_bridge("111")
    try:
        assert packet["host"] == "127.0.0.1"
        assert packet["port"] > 0
        assert packet["socks_url"] == f"tg://socks?server=127.0.0.1&port={packet['port']}"
        echoed = _socks5_fetch(
            "127.0.0.1", packet["port"], "127.0.0.1", echo_target, b"hello telegram"
        )
        assert echoed == b"hello telegram"
    finally:
        exit_bridge.stop_bridge("111")
    assert asyncio  # keep import used if the body changes


def test_the_same_account_reuses_one_bridge_and_stop_closes_it(echo_target, monkeypatch):
    async def direct_upstream(exit_value, host, port):
        return socket.create_connection((host, port))

    monkeypatch.setattr(exit_bridge, "_open_upstream", direct_upstream)
    _write_sidecar("222", [2, "exit.example.net", 1080, True, "u", "p"])

    first = exit_bridge.start_bridge("222")
    second = exit_bridge.start_bridge("222")
    assert first["port"] == second["port"], "the same account must reuse one bridge"

    port = first["port"]
    assert exit_bridge.stop_bridge("222") is True
    assert exit_bridge.stop_bridge("222") is False  # already gone
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", port), timeout=2)


def test_an_account_with_no_exit_is_refused_never_dialled_direct():
    _write_sidecar("333", None)
    with pytest.raises(ConflictError) as err:
        exit_bridge.start_bridge("333")
    assert err.value.code == "tglab.no_exit"


def test_a_number_that_is_not_an_account_is_refused():
    with pytest.raises(NotFoundError):
        exit_bridge.start_bridge("444")  # nothing written


@pytest.mark.parametrize(
    ("proxy", "kind"),
    [
        ([2, "exit.example.net", 1080, True, "u", "p"], "socks5"),
        ([3, "exit.example.net", 8080, True, "u", "p"], "http"),
    ],
)
def test_the_bridge_forwards_through_http_and_socks5_exits(proxy, kind, monkeypatch):
    seen: list[str] = []

    async def record_kind(exit_value, host, port):
        seen.append(exit_value.kind)
        return socket.create_connection((host, port))

    monkeypatch.setattr(exit_bridge, "_open_upstream", record_kind)
    phone = f"55{kind}"
    _write_sidecar(phone, proxy)
    echo = socket.socket()
    echo.bind(("127.0.0.1", 0))
    echo.listen(1)
    threading.Thread(target=lambda: _accept_echo_once(echo), daemon=True).start()
    packet = exit_bridge.start_bridge(phone)
    try:
        _socks5_fetch("127.0.0.1", packet["port"], "127.0.0.1", echo.getsockname()[1], b"ping")
    finally:
        exit_bridge.stop_bridge(phone)
        echo.close()
    assert seen == [kind]


def _accept_echo_once(server: socket.socket) -> None:
    server.settimeout(5)
    try:
        conn, _ = server.accept()
    except OSError:
        return
    with conn:
        while chunk := conn.recv(4096):
            conn.sendall(chunk)
