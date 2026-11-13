"""A loopback SOCKS5 front for one account's exit, so a GUI Telegram dials through that exit.

TG Lab opens the **real** Telegram (Portable, or Android on a device over ADB) for the operator to
register or sign in an account by hand. That client must reach Telegram through the account's
own exit — opening it from this machine's own IP is the new-IP exposure that gets keys revoked —
but two things stop us from just handing the exit to Telegram:

* Telegram's proxy settings and its ``tg://socks`` deep link take **SOCKS5 only**, while this
  stock's exits are SOCKS5 **and** HTTP (the operator's NodeMaven is HTTP :8080).
* The exit's credentials are never displayed (**I7**), so they must not be typed into Telegram
  or carried in a deep link.

So this binds a tiny SOCKS5 server on loopback that Telegram can point at with no credentials
(``127.0.0.1:<port>``), and forwards every connection through the account's real exit —
HTTP or SOCKS5 — with the credentials kept here. One bridge per account and client, reused, and
it **refuses to exist without an exit**: there is no direct-dial fallback, exactly as the dialer
has none (``telethon_gateway._proxy_tuple``).

**One port per account and client, for good** (2026-10-20, ``docs/TODO.md``, the TG Lab review,
T5). Telegram keeps the proxy it is handed. A bridge on a random port broke it on the very next
open, so every open asked the operator to enable a new proxy. The port now comes from
``data/tglab/bridges.json`` and is never given to another account — not even one an account has
moved off: a port saved in one account's Telegram must never be served with another account's
exit. Each bridge also says what it carries (the page's *connected through the exit* light) and
stops itself once nothing has used it for :data:`IDLE_STOP_S`.

Loopback and ``CONNECT``-only by design. It is not a general proxy: the only client is the
Telegram the operator just launched on the same machine (or the device attached to it), and the only
thing it does is carry that client to its account's exit.
"""

from __future__ import annotations

import asyncio
import hashlib
import itertools
import json
import socket
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

from python_socks import ProxyType
from python_socks.async_.asyncio import Proxy as UpstreamProxy

from ..config import get_settings
from ..domain.errors import ConflictError
from ..domain.sidecar import Proxy as ProxyValue
from ..infra.logging import get_logger
from ..infra.vault import atomic_write_bytes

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

#: The clients a bridge serves, each on a port of its own. Android's is reached through
#: ``adb reverse``; Portable's only from the account's own profile — so a connection on the
#: Portable port is always that profile's Telegram, which is what lets it count as proof the
#: proxy is saved there.
CLIENTS = ("portable", "android")

#: Where the ports live: below Windows' dynamic range (49152+) and the ranges Hyper-V reserves
#: inside it, so a port free today is free tomorrow.
PORT_LO = 41000
PORT_SPAN = 8000

#: A bridge nothing has used for this long is stopped. Telegram holds a connection open for as
#: long as it runs, so this only ever closes the bridge of a Telegram that has gone.
IDLE_STOP_S = 15 * 60

#: How often the idle check runs.
_REAP_EVERY_S = 30

#: A port that will not bind is tried this many more times — a bridge just stopped can leave it
#: held for a moment — before the account is moved to another.
_REBIND_TRIES = 3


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


@dataclass(eq=False)
class _Bridge:
    phone: str
    client: str
    exit_value: ProxyValue
    bind_host: str
    port: int = 0
    confirmed: bool = False
    """This client's Telegram has carried a connection through the exit on this port — so the
    proxy is saved in it. Written down (``bridges.json``) the first time, read on every open."""
    loop: asyncio.AbstractEventLoop | None = None
    thread: threading.Thread | None = None
    server: asyncio.AbstractServer | None = None
    # What it carried. Written on the bridge's own loop, read from anywhere — display only.
    active: int = 0
    connections: int = 0
    carried: int = 0
    refused: int = 0
    last_error: str | None = None
    bytes_up: int = 0
    bytes_down: int = 0
    last_activity: float = field(default_factory=time.monotonic)
    _writers: set[asyncio.StreamWriter] = field(default_factory=set)

    @property
    def alive(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def start(self) -> None:
        ready = threading.Event()
        error: list[BaseException] = []

        def run() -> None:
            loop = asyncio.new_event_loop()
            self.loop = loop
            asyncio.set_event_loop(loop)
            try:
                self.server = loop.run_until_complete(
                    asyncio.start_server(self._handle, self.bind_host, self.port)
                )
                self.port = self.server.sockets[0].getsockname()[1]
            except BaseException as exc:  # a port another program holds, or one Windows reserves
                error.append(exc)
                loop.close()
                ready.set()
                return
            self.last_activity = time.monotonic()
            ready.set()
            try:
                loop.run_forever()  # start_server is already accepting; serve until stopped
            finally:
                self.server.close()
                loop.close()

        self.thread = threading.Thread(
            target=run, name=f"exit-bridge-{self.client}-{self.phone[-4:]}", daemon=True
        )
        self.thread.start()
        if not ready.wait(timeout=10) or error:
            raise ConflictError(
                "Could not open the local exit bridge." + (f" ({error[0]})" if error else ""),
                code="tglab.bridge_failed",
            )

    def stop(self) -> None:
        """Close the listener **and every connection on it**, then the loop.

        Cutting the connections is the point of stopping: a Telegram must not go on using an exit
        the account no longer has, or a bridge the operator closed.
        """
        loop = self.loop
        if loop is None or loop.is_closed() or not self.alive:
            return
        # The loop may go first; then the join below is all that is left to do. It is stopped only
        # once the shutdown has *reported* done: a loop stopped from inside the coroutine exits
        # before the callback that hands the result over runs, and every stop waited out the
        # whole timeout.
        with _suppress():
            asyncio.run_coroutine_threadsafe(self._shutdown(), loop).result(timeout=5)
        with _suppress():
            loop.call_soon_threadsafe(loop.stop)
        if self.thread is not None:
            self.thread.join(timeout=5)

    async def _shutdown(self) -> None:
        if self.server is not None:
            self.server.close()
        for writer in list(self._writers):
            with _suppress():
                writer.close()
        current = asyncio.current_task()
        tasks = [task for task in asyncio.all_tasks() if task is not current]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.active += 1
        self.connections += 1
        self._writers.add(writer)
        upstream_w: asyncio.StreamWriter | None = None
        try:
            target = await _socks5_accept(reader, writer)
            if target is None:
                return
            host, port = target
            try:
                sock = await _open_upstream(self.exit_value, host, port)
            except Exception as exc:
                self.refused += 1
                self.last_error = (str(exc) or type(exc).__name__)[:200]
                log.info(
                    "exit_bridge.upstream_failed", phone=self.phone, error=self.last_error[:120]
                )
                await _socks5_reply(writer, 0x05)  # connection refused
                return
            self.carried += 1
            if not self.confirmed:
                self.confirmed = True
                _confirm(self.phone, self.client)
            up_reader, upstream_w = await asyncio.open_connection(sock=sock)
            self._writers.add(upstream_w)
            await _socks5_reply(writer, 0x00)  # succeeded
            await asyncio.gather(
                _pipe(reader, upstream_w, self._sent),
                _pipe(up_reader, writer, self._received),
            )
        except (ConnectionError, asyncio.IncompleteReadError, OSError):
            pass
        finally:
            for w in (writer, upstream_w):
                if w is not None:
                    self._writers.discard(w)
                    with _suppress():
                        w.close()
            self.active -= 1
            self.last_activity = time.monotonic()

    def _sent(self, count: int) -> None:
        self.bytes_up += count

    def _received(self, count: int) -> None:
        self.bytes_down += count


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


async def _pipe(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter, count: Callable[[int], None]
) -> None:
    try:
        while data := await reader.read(65536):
            count(len(data))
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


# --------------------------------------------------------------------------- the port registry
#
# ``{phone: {client: {"port": int, "confirmed": bool, "retired": [int, …]}}}``. ``retired`` keeps
# the ports an account was moved off: its Telegram may still have them saved, so they are never
# handed to anyone else.

_registry_lock = threading.Lock()


def _registry_path():
    return get_settings().data_dir / "tglab" / "bridges.json"


def _load() -> dict[str, Any]:
    path = _registry_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        # Fail closed: without the record, a port saved in one account's Telegram could be handed
        # to another account's bridge — and carry that Telegram out through the wrong exit.
        raise ConflictError(
            f"Account Lab's port record ({path}) cannot be read ({exc}). Restore it from a backup, or "
            "remove it and enable each account's proxy in Telegram again.",
            code="tglab.registry_unreadable",
        ) from exc
    return data if isinstance(data, dict) else {}


def _save(data: dict[str, Any]) -> None:
    atomic_write_bytes(_registry_path(), json.dumps(data, indent=1, sort_keys=True).encode())


def _confirm(phone: str, client: str) -> None:
    """This client's Telegram has used the proxy on its port: it is saved there. Never raises —
    a record that cannot be written costs one extra prompt on the next open, nothing more."""
    try:
        with _registry_lock:
            data = _load()
            entry = data.setdefault(phone, {}).setdefault(client, {})
            if entry.get("confirmed"):
                return
            entry["confirmed"] = True
            _save(data)
    except Exception as exc:
        log.warning(
            "exit_bridge.confirm_not_saved", phone=phone, client=client, error=str(exc)[:120]
        )


def _recorded_confirmed(phone: str, client: str, port: int) -> bool:
    with _registry_lock:
        entry = _load().get(phone, {}).get(client) or {}
    return bool(entry.get("confirmed")) and entry.get("port") == port


def _ports_held(data: dict[str, Any], *, besides: tuple[str, str]) -> set[int]:
    """Every port the record gives — or ever gave — to any other account or client."""
    held: set[int] = set()
    for phone, clients in data.items():
        if not isinstance(clients, dict):
            continue
        for client, entry in clients.items():
            if (phone, client) == besides or not isinstance(entry, dict):
                continue
            if entry.get("port"):
                held.add(int(entry["port"]))
            held.update(int(port) for port in entry.get("retired", ()))
    return held


def _candidates(phone: str, client: str, held: set[int]) -> Iterator[int]:
    """Ports for this account and client, in an order of their own — the same on every machine
    and every run, so a lost record gives most accounts their old ports back."""
    start = int(hashlib.sha256(f"{phone}:{client}".encode()).hexdigest(), 16) % PORT_SPAN
    for step in range(PORT_SPAN):
        port = PORT_LO + (start + step) % PORT_SPAN
        if port not in held:
            yield port


def _bind(phone: str, client: str, exit_value: ProxyValue, bind_host: str) -> _Bridge:
    """Start this account's bridge on its own port; give it one, and write it down, if it has none
    or another program holds it."""
    with _registry_lock:
        data = _load()
        mine = dict(data.get(phone, {}).get(client) or {})
        held = _ports_held(data, besides=(phone, client))
    own = int(mine["port"]) if mine.get("port") else None
    retired = {int(port) for port in mine.get("retired", ())}
    wanted = [own] * _REBIND_TRIES if own else []
    fresh = _candidates(phone, client, held | retired | ({own} if own else set()))

    for tried, port in enumerate(itertools.chain(wanted, itertools.islice(fresh, 32))):
        bridge = _Bridge(
            phone=phone,
            client=client,
            exit_value=exit_value,
            bind_host=bind_host,
            port=port,
            confirmed=bool(mine.get("confirmed")) and port == own,
        )
        try:
            bridge.start()
        except ConflictError:
            if port == own and tried < _REBIND_TRIES - 1:
                time.sleep(0.3)
            continue
        if port != own:
            with _registry_lock:
                data = _load()
                if own:
                    retired.add(own)
                data.setdefault(phone, {})[client] = {
                    "port": port,
                    "confirmed": False,
                    **({"retired": sorted(retired)} if retired else {}),
                }
                _save(data)
            if own:
                log.warning("exit_bridge.port_moved", phone=phone, client=client, was=own, now=port)
        return bridge
    raise ConflictError(
        "No free local port could be found for this account's exit bridge.",
        code="tglab.bridge_failed",
    )


# --------------------------------------------------------------------------- the bridges

_lock = threading.Lock()
_bridges: dict[tuple[str, str], _Bridge] = {}
_reaper: threading.Thread | None = None


def start_bridge(
    phone: str, client: str = "portable", *, bind_host: str = "127.0.0.1"
) -> dict[str, object]:
    """Open (or reuse) the loopback SOCKS5 bridge for ``phone``'s exit, for ``client``; return
    where to point Telegram. Refuses when the account has no exit — there is no direct-dial
    fallback."""
    from . import device_permissions

    # What this bridge does is reach Telegram through the account's proxy, from loopback — the
    # *Network Access* capability's own words. It was gated on *Remote Access* ("accept account
    # deliveries over a tunnel"): inbound, nothing to do with this, and an operator who withheld
    # that box had every TG Lab Open refused.
    device_permissions.require_capability("Network Access")
    if client not in CLIENTS:
        raise ValueError(f"{client!r} is not an Account Lab client ({', '.join(CLIENTS)}).")
    exit_value = _exit_for(phone)
    _ensure_reaper()
    key = (phone, client)
    with _lock:
        existing = _bridges.get(key)
        if existing is not None and existing.alive:
            if existing.bind_host == bind_host and existing.exit_value == exit_value:
                if not existing.confirmed:  # the record may have learnt it since this started
                    existing.confirmed = _recorded_confirmed(phone, client, existing.port)
                return _packet(existing)
            # The account's exit changed while its Telegram runs (a Fresh exit from Inventory,
            # say). Telegram keeps the proxy it was handed — this port — so the bridge comes back
            # on it, carrying the new exit, rather than moving the port out from under it.
            existing.stop()
        bridge = _bind(phone, client, exit_value, bind_host)
        _bridges[key] = bridge
    log.info(
        "exit_bridge.started",
        phone=phone,
        client=client,
        port=bridge.port,
        exit=f"{exit_value.host}:{exit_value.port}",
        kind=exit_value.kind,
    )
    return _packet(bridge)


def stop_bridge(phone: str, client: str | None = None) -> bool:
    """Close the account's bridge for ``client`` — or all of the account's, when ``None``."""
    with _lock:
        keys = [key for key in _bridges if key[0] == phone and client in (None, key[1])]
        bridges = [_bridges.pop(key) for key in keys]
    for bridge in bridges:
        bridge.stop()
        log.info("exit_bridge.stopped", phone=phone, client=bridge.client)
    return bool(bridges)


def stop_all() -> None:
    with _lock:
        bridges = list(_bridges.values())
        _bridges.clear()
    for bridge in bridges:
        bridge.stop()


def status(phone: str) -> dict[str, dict[str, Any]]:
    """What each of the account's bridges is doing — no subprocess, no network: the page asks
    every few seconds."""
    now = time.monotonic()
    with _lock:
        bridges = {client: _bridges.get((phone, client)) for client in CLIENTS}
    with _registry_lock:
        recorded = _load().get(phone, {})
    out: dict[str, dict[str, Any]] = {}
    for client, bridge in bridges.items():
        entry = recorded.get(client) or {}
        running = bridge is not None and bridge.alive
        out[client] = {
            "running": running,
            "port": bridge.port if running and bridge else entry.get("port"),
            "proxy_confirmed": bool(entry.get("confirmed")),
            "exit_kind": bridge.exit_value.kind if running and bridge else None,
            "active": bridge.active if running and bridge else 0,
            "connections": bridge.connections if running and bridge else 0,
            "carried": bridge.carried if running and bridge else 0,
            "refused": bridge.refused if running and bridge else 0,
            "last_error": bridge.last_error if running and bridge else None,
            "bytes_up": bridge.bytes_up if running and bridge else 0,
            "bytes_down": bridge.bytes_down if running and bridge else 0,
            "idle_s": int(now - bridge.last_activity)
            if running and bridge and bridge.active <= 0
            else 0,
        }
    return out


def _packet(bridge: _Bridge) -> dict[str, object]:
    """What a caller needs to point a client at the bridge — never the exit's credentials."""
    return {
        "client": bridge.client,
        "host": bridge.bind_host,
        "port": bridge.port,
        "socks_url": f"tg://socks?server={bridge.bind_host}&port={bridge.port}",
        "exit_kind": bridge.exit_value.kind,
        "proxy_confirmed": bridge.confirmed,
    }


def _ensure_reaper() -> None:
    global _reaper
    with _lock:
        if _reaper is not None and _reaper.is_alive():
            return
        _reaper = threading.Thread(target=_reap_forever, name="exit-bridge-reaper", daemon=True)
        _reaper.start()


def _reap_forever() -> None:
    while True:
        time.sleep(_REAP_EVERY_S)
        try:
            _reap()
        except Exception as exc:  # the next pass tries again; nothing here may kill the thread
            log.warning("exit_bridge.reap_failed", error=str(exc)[:120])


def _reap(now: float | None = None) -> list[tuple[str, str]]:
    """Stop every bridge nothing has used for :data:`IDLE_STOP_S` — its Telegram has gone."""
    now = time.monotonic() if now is None else now
    with _lock:
        idle = [
            key
            for key, bridge in _bridges.items()
            if bridge.active <= 0 and now - bridge.last_activity >= IDLE_STOP_S
        ]
        gone = [(key, _bridges.pop(key)) for key in idle]
    for (phone, client), bridge in gone:
        bridge.stop()
        log.info("exit_bridge.idle_stopped", phone=phone, client=client)
    return [key for key, _bridge in gone]
