"""One rule for which protocol an exit speaks — parser, probe and dial agree (`domain.proxy_kind`).

The import page showed "the exit refused the connection" for SOCKS5 accounts that were alive and
sellable. Three rules in three files had each decided the protocol, and two overrode the sidecar:
a SOCKS5 exit on 80/3128/8080/8888 was stored and dialled as HTTP; NodeMaven was remapped on
seven ports instead of its documented ranges; a ``socks5h`` exit was unknown, and the dial
answered unknown with *no proxy* — a direct dial from the operator's IP. And the probe gave a
SOCKS5 exit 4 s, then called the timeout a refusal.
"""

from __future__ import annotations

import socket
import threading
import time

import pytest

from app.server.domain.proxy_kind import kind_for
from app.server.domain.sidecar import Proxy as ProxyValue
from app.server.domain.sidecar import _parse_proxy
from app.server.infra.telegram import TelegramError
from app.server.infra.telegram.gateway import ProxySpec
from app.server.infra.telegram.telethon_gateway import _proxy_tuple
from app.server.services import proxies

SOCKS4, SOCKS5, HTTP = 1, 2, 3


def _dialled(raw) -> int:
    """What the app would actually speak to the exit a sidecar carries, end to end."""
    stored = proxies.resolved_value(_parse_proxy(raw))
    return _proxy_tuple(ProxySpec(kind=stored.kind, host=stored.host, port=stored.port))[0]


@pytest.mark.parametrize("port", [80, 3128, 8080, 8888])
def test_a_declared_socks5_exit_is_dialled_as_socks5_on_any_port(port):
    assert _dialled([2, "socks.example.net", port, True, "u", "p"]) == SOCKS5
    assert proxies.normalize_proxy_kind("socks5", "socks.example.net", port) == "socks5"


@pytest.mark.parametrize(
    ("port", "expected"),
    [(1080, SOCKS5), (1500, SOCKS5), (2080, SOCKS5), (8080, HTTP), (8500, HTTP), (9080, HTTP)],
)
def test_nodemaven_speaks_what_its_port_range_says_whatever_was_declared(port, expected):
    for declared in (2, 3):
        assert _dialled([declared, "gate.nodemaven.com", port, True, "u", "p"]) == expected


def test_an_exit_that_declares_nothing_is_guessed_from_its_port():
    assert _dialled("proxy.example.com:8080:u:p") == HTTP
    assert _dialled("proxy.example.com:1000:u:p") == SOCKS5
    assert kind_for("", "proxy.example.com", 3128) == "http"


@pytest.mark.parametrize("declared", ["socks5h", "SOCKS5H", "socks"])
def test_socks5h_is_socks5(declared):
    assert kind_for(declared, "proxy.example.com", 1080) == "socks5"
    assert _dialled(f"{declared}://u:p@proxy.example.com:1080") == SOCKS5


def test_an_exit_it_cannot_speak_to_is_refused_never_dialled_direct():
    with pytest.raises(TelegramError, match="refusing to dial Telegram directly"):
        _proxy_tuple(ProxySpec(kind="unknown:7", host="proxy.example.com", port=1080))
    assert _proxy_tuple(None) is None  # no exit configured is a different, explicit state


def test_a_corrected_kind_sticks():
    """`_apply` writes the protocol a probe found; a declared kind is what every dial speaks,
    so the correction is not overridden on the next one."""
    assert proxies.normalize_proxy_kind("http", "proxy.example.com", 1080) == "http"
    assert proxies.normalize_proxy_kind("socks5", "proxy.example.com", 8080) == "socks5"


@pytest.fixture
def silent_exit():
    """An exit that accepts the connection and then says nothing at all."""
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(8)
    held: list[socket.socket] = []
    stop = threading.Event()

    def accept() -> None:
        server.settimeout(0.2)
        while not stop.is_set():
            try:
                conn, _ = server.accept()
                held.append(conn)
            except OSError:
                continue

    thread = threading.Thread(target=accept, daemon=True)
    thread.start()
    yield server.getsockname()[1]
    stop.set()
    thread.join(timeout=2)
    for conn in held:
        conn.close()
    server.close()


def test_a_slow_exit_is_unreachable_not_refused_and_gets_the_whole_budget(silent_exit):
    started = time.monotonic()
    result = proxies.probe(
        ProxyValue(kind="socks5", host="127.0.0.1", port=silent_exit), timeout_s=1.5
    )
    took = time.monotonic() - started
    assert result.ok is False
    assert result.code == "unreachable"
    assert "did not answer within 1.5 s" in result.detail
    assert "refused" not in result.detail
    assert took >= 1.4, "the declared protocol is given the whole budget"
