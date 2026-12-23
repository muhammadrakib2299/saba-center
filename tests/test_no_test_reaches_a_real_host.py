"""No test reaches a host outside this PC, and one that tries fails (``tests/conftest.py``).

The app is made to go on without a network, so an attempt that is only refused shows nowhere. Each
way the app has out is tried here: a socket of its own, a look-up of a name, PySocks to a proxy, and
an ``asyncio`` connection, which on Windows does not use ``socket.connect`` at all.

``192.0.2.1`` is kept for documents (RFC 5737): nobody has it.
"""

from __future__ import annotations

import asyncio
import contextlib
import socket

import pytest
from conftest import no_host_outside

NOBODY = "192.0.2.1"


def _a_socket() -> None:
    with socket.socket() as sock:
        sock.connect((NOBODY, 443))


def _a_socket_that_answers_in_numbers() -> None:
    with socket.socket() as sock:
        sock.connect_ex((NOBODY, 443))


def _an_address_learned_from_a_socket() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.connect((NOBODY, 443))


def _a_proxy() -> None:
    import socks

    sock = socks.socksocket()
    sock.set_proxy(socks.SOCKS5, NOBODY, 443)
    try:
        sock.connect(("127.0.0.1", 1))
    finally:
        sock.close()


def _asyncio() -> None:
    async def go() -> None:
        await asyncio.wait_for(asyncio.open_connection(NOBODY, 443), timeout=2)

    asyncio.run(go())


WAYS_OUT = [
    _a_socket,
    _a_socket_that_answers_in_numbers,
    _an_address_learned_from_a_socket,
    _a_proxy,
    _asyncio,
]


@pytest.mark.parametrize("way", WAYS_OUT, ids=lambda way: way.__name__.strip("_"))
def test_every_way_out_is_written_down(way, outside_connections):
    with contextlib.suppress(Exception):
        way()

    assert outside_connections == [f"{NOBODY}:443"]
    outside_connections.clear()


def test_a_test_that_tried_fails_though_the_app_went_on():
    said = pytest.raises(pytest.fail.Exception, match=f"a real host: {NOBODY}:443")
    with said, no_host_outside(), contextlib.suppress(OSError):
        _a_socket()


def test_a_look_up_of_a_name_is_a_way_out_too(outside_connections):
    with pytest.raises(OSError, match="does not reach"):
        socket.getaddrinfo("example.invalid", 443)

    assert outside_connections == ["example.invalid:443"]
    outside_connections.clear()


def test_this_pc_itself_is_reached(outside_connections):
    with socket.socket() as server, socket.socket() as sock:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        sock.connect(server.getsockname())
    assert socket.getaddrinfo("localhost", 80) and socket.getaddrinfo("127.0.0.1", 80)

    assert outside_connections == []
