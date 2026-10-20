"""A loopback SOCKS5 front for one account's exit, so a GUI Telegram dials through that exit.

TG Lab opens the **real** Telegram (Portable, or Android in an emulator) for the operator to
register or sign in an account by hand. That client must reach Telegram through the account's
own exit — opening it from this machine's own IP is the new-IP exposure that gets keys revoked —
but two things stop us from just handing the exit to Telegram:

* Telegram's proxy settings and its ``tg://socks`` deep link take **SOCKS5 only**, while this
  stock's exits are SOCKS5 **and** HTTP (the operator's NodeMaven is HTTP :8080).
* The exit's credentials are never displayed (**I7**), so they must not be typed into Telegram
  or carried in a deep link.

So this binds a tiny SOCKS5 server on loopback that Telegram can point at with no credentials
(``127.0.0.1:<port>``), and forwards every connection through the account's real exit —
HTTP or SOCKS5 — with the credentials kept here. One bridge per account, reused, and it
**refuses to exist without an exit**: there is no direct-dial fallback, exactly as the dialer
has none (``telethon_gateway._proxy_tuple``).

Loopback and ``CONNECT``-only by design. It is not a general proxy: the only client is the
Telegram the operator just launched on the same machine (or the emulator on it), and the only
thing it does is carry that client to its account's exit.
"""

from __future__ import annotations

import asyncio
import socket
import threading
from dataclasses import dataclass, field

from python_socks import ProxyType
from python_socks.async_.asyncio import Proxy as UpstreamProxy

from ..domain.errors import ConflictError
from ..domain.sidecar import Proxy as ProxyValue
from ..infra.db import utcnow
from ..infra.logging import get_logger

log = get_logger("exit_bridge")

#: The account-exit kinds this bridge can forward through, mapped to python_socks' upstream
#: types. SOCKS4 is accepted because the sidecar format allows it, though no exit here uses it.
_UPSTREAM: dict[str, ProxyType] = {
    "socks5": ProxyType.SOCKS5,
    "socks4": ProxyType.SOCKS4,
    "http": ProxyType.HTTP,
}

#: How long a bridge waits for the exit to complete each CONNECT before giving up. A residential
#: SOCKS5 exit drawing a fresh peer can take a second or two (measured on NodeMaven), so this is
#: generous; it only bounds a hung exit, not a slow one.
UPSTREAM_TIMEOUT_S = 20.0


def _exit_for(phone: str) -> ProxyValue:
    """The account's exit, resolved exactly as a dial resolves it, or a refusal.

    **The** exit a dial goes through — ``proxies.current_exit``, the function the dialer itself
    asks — so a kookeey template or a NodeMaven shared password is the real credential and the
    protocol is the one the exit actually speaks (``domain.proxy_kind``). It used to come from
    the sidecar, which names the exit the account was *imported* with: after a Fresh exit, a
    Change proxy or a move to NodeMaven, the GUI left through the old one while Live OTP read the
    code through the new (``docs/TODO.md``, T1). No exit is a hard stop: this bridge never dials
    direct, and an account whose exit was cleared is not given its old one back.
    """
    from ..infra.db import session_scope
    from . import proxies as proxy_service
    from .inventory import get_account

    with session_scope() as session:
        resolved = proxy_service.current_exit(session, get_account(session, phone))
    if resolved is None:
        raise ConflictError(
            f"{phone} carries no exit; a real client would dial from this machine's own IP, "
            "which is refused. Give the account an exit first.",
            code="tglab.no_exit",
        )
    if resolved.kind not in _UPSTREAM:
        raise ConflictError(
            f"{phone}'s exit speaks {resolved.kind!r}, which this bridge cannot forward.",
            code="tglab.exit_unsupported",
        )
    return resolved


@dataclass
class _Bridge:
    phone: str
    exit_value: ProxyValue
    bind_host: str
    loop: asyncio.AbstractEventLoop | None = None
    thread: threading.Thread | None = None
    server: asyncio.AbstractServer | None = None
    port: int = 0
    started_at: object = field(default_factory=utcnow)

    def start(self) -> None:
        ready = threading.Event()
        error: list[BaseException] = []

        def run() -> None:
            self.loop = asyncio.new_event_loop()
            asyncio.set_event_loop(self.loop)
            try:
                self.server = self.loop.run_until_complete(
                    asyncio.start_server(self._handle, self.bind_host, self.port)
                )
                self.port = self.server.sockets[0].getsockname()[1]
            except BaseException as exc:  # pragma: no cover - bind failure is environmental
                error.append(exc)
                ready.set()
                return
            ready.set()
            try:
                self.loop.run_forever()  # start_server is already accepting; serve until stopped
            finally:
                self.server.close()
                self.loop.close()

        self.thread = threading.Thread(
            target=run, name=f"exit-bridge-{self.phone[-4:]}", daemon=True
        )
        self.thread.start()
        if not ready.wait(timeout=10) or error:
            raise ConflictError(
                "Could not open the local exit bridge." + (f" ({error[0]})" if error else ""),
                code="tglab.bridge_failed",
            )

    def stop(self) -> None:
        loop, server = self.loop, self.server
        if loop is None or server is None:
            return

        def _shutdown() -> None:
            server.close()
            loop.stop()

        loop.call_soon_threadsafe(_shutdown)
        if self.thread is not None:
            self.thread.join(timeout=5)

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        upstream_w: asyncio.StreamWriter | None = None
        try:
            target = await _socks5_accept(reader, writer)
            if target is None:
                return
            host, port = target
            try:
                sock = await _open_upstream(self.exit_value, host, port)
            except Exception as exc:
                log.info("exit_bridge.upstream_failed", phone=self.phone, error=str(exc)[:120])
                await _socks5_reply(writer, 0x05)  # connection refused
                return
            up_reader, upstream_w = await asyncio.open_connection(sock=sock)
            await _socks5_reply(writer, 0x00)  # succeeded
            await asyncio.gather(
                _pipe(reader, upstream_w),
                _pipe(up_reader, writer),
            )
        except (ConnectionError, asyncio.IncompleteReadError, OSError):
            pass
        finally:
            for w in (writer, upstream_w):
                if w is not None:
                    with _suppress():
                        w.close()


async def _open_upstream(exit_value: ProxyValue, host: str, port: int) -> socket.socket:
    """A socket to ``host:port`` opened **through the account's exit**. A seam, so a test can
    drive the SOCKS5 front without a live exit."""
    proxy = UpstreamProxy.create(
        _UPSTREAM[exit_value.kind],
        exit_value.host,
        exit_value.port,
        username=exit_value.username,
        password=exit_value.password,
        rdns=exit_value.rdns,
    )
    return await proxy.connect(host, port, timeout=UPSTREAM_TIMEOUT_S)


async def _socks5_accept(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter
) -> tuple[str, int] | None:
    """The no-auth SOCKS5 greeting and one ``CONNECT`` request → the target, or ``None``."""
    greeting = await reader.readexactly(2)
    if greeting[0] != 0x05:
        return None
    await reader.readexactly(greeting[1])  # the method list, which we do not need
    writer.write(bytes([0x05, 0x00]))  # version 5, no authentication
    await writer.drain()

    header = await reader.readexactly(4)
    ver, cmd, _rsv, atyp = header
    if ver != 0x05 or cmd != 0x01:  # CONNECT only
        await _socks5_reply(writer, 0x07)  # command not supported
        return None
    if atyp == 0x01:
        host = socket.inet_ntoa(await reader.readexactly(4))
    elif atyp == 0x03:
        length = (await reader.readexactly(1))[0]
        # SOCKS5 domain names are already ASCII (an IDN arrives punycode-encoded); the upstream
        # proxy resolves it. `idna` would be wrong — it rejects an `errors=` arg and chokes on a
        # bare IP sent as a name.
        host = (await reader.readexactly(length)).decode("ascii", errors="ignore")
    elif atyp == 0x04:
        host = socket.inet_ntop(socket.AF_INET6, await reader.readexactly(16))
    else:
        await _socks5_reply(writer, 0x08)  # address type not supported
        return None
    port = int.from_bytes(await reader.readexactly(2), "big")
    return host, port


async def _socks5_reply(writer: asyncio.StreamWriter, code: int) -> None:
    """A SOCKS5 reply with a zero bind address — all this client ever needs to read."""
    with _suppress():
        writer.write(bytes([0x05, code, 0x00, 0x01, 0, 0, 0, 0, 0, 0]))
        await writer.drain()


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except (ConnectionError, OSError):
        pass
    finally:
        with _suppress():
            writer.write_eof()


class _suppress:
    def __enter__(self) -> None:
        return None

    def __exit__(self, *exc: object) -> bool:
        return True


_lock = threading.Lock()
_bridges: dict[str, _Bridge] = {}


def start_bridge(phone: str, *, bind_host: str = "127.0.0.1") -> dict[str, object]:
    """Open (or reuse) the loopback SOCKS5 bridge for ``phone``'s exit; return where to point
    Telegram. Refuses when the account has no exit — there is no direct-dial fallback."""
    from . import device_permissions

    device_permissions.require_capability("Remote Access")
    exit_value = _exit_for(phone)
    with _lock:
        existing = _bridges.get(phone)
        port = 0
        if existing is not None and existing.thread is not None and existing.thread.is_alive():
            if existing.bind_host == bind_host and existing.exit_value == exit_value:
                return _packet(existing)
            # The account's exit changed while its Telegram runs (a Fresh exit from Inventory,
            # say). Telegram keeps the proxy it was handed — this port — so the bridge comes back
            # on it, carrying the new exit, rather than moving the port out from under it.
            port = existing.port if existing.bind_host == bind_host else 0
            existing.stop()
        bridge = _Bridge(phone=phone, exit_value=exit_value, bind_host=bind_host, port=port)
        bridge.start()
        _bridges[phone] = bridge
    log.info(
        "exit_bridge.started",
        phone=phone,
        port=bridge.port,
        exit=f"{exit_value.host}:{exit_value.port}",
        kind=exit_value.kind,
    )
    return _packet(bridge)


def stop_bridge(phone: str) -> bool:
    with _lock:
        bridge = _bridges.pop(phone, None)
    if bridge is None:
        return False
    bridge.stop()
    log.info("exit_bridge.stopped", phone=phone)
    return True


def stop_all() -> None:
    with _lock:
        bridges = list(_bridges.values())
        _bridges.clear()
    for bridge in bridges:
        bridge.stop()


def _packet(bridge: _Bridge) -> dict[str, object]:
    """What a caller needs to point a client at the bridge — never the exit's credentials."""
    return {
        "host": bridge.bind_host,
        "port": bridge.port,
        "socks_url": f"tg://socks?server={bridge.bind_host}&port={bridge.port}",
        "exit_kind": bridge.exit_value.kind,
    }
