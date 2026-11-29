# ruff: noqa: F811 — see the imports of `db` and `echo_target` below
"""Each account's bridge keeps one port, says what it carries, and goes when its Telegram has
(`docs/TODO.md`, the TG Lab review, T5 — the P1 half).

* **A port that does not move.** The bridge bound a random port on every open, so the proxy
  Telegram had saved in the account's profile pointed at nothing the next time, and the operator
  enabled a new one on every open. Now each account and client — Portable, Android — has its own
  port, written down in ``data/tglab/bridges.json`` and never given to another account: a port
  saved in one account's Telegram must never be served with another account's exit.
* **What it carried.** Connections, how many the exit accepted and refused, the last refusal in
  words, bytes, how long it has been idle — the *connected through the exit* light, from the one
  place that knows. And once the exit has carried a Portable profile's Telegram, that profile has
  the proxy saved: the next open need not offer it again.
* **Gone when its Telegram is.** A bridge with nothing on it for a quarter of an hour stops.
"""

from __future__ import annotations

import json
import socket

import pytest
from test_exit_bridge import _socks5_fetch, _write_sidecar, db, echo_target  # noqa: F401

from app.server.config import get_settings
from app.server.services import exit_bridge

EXIT = [2, "exit.example.net", 1080, True, "u", "p"]


def _direct(monkeypatch) -> None:
    async def through(exit_value, host, port):
        return socket.create_connection((host, port))

    monkeypatch.setattr(exit_bridge, "_open_upstream", through)


def _registry() -> dict:
    return json.loads((get_settings().data_dir / "tglab" / "bridges.json").read_text("utf-8"))


def test_an_account_keeps_its_port_across_opens_and_restarts(monkeypatch):
    _direct(monkeypatch)
    _write_sidecar("111", EXIT)

    first = exit_bridge.start_bridge("111")
    exit_bridge.stop_all()  # what a restart of the app does to every bridge
    again = exit_bridge.start_bridge("111")

    assert again["port"] == first["port"]
    assert exit_bridge.PORT_LO <= first["port"] < exit_bridge.PORT_LO + exit_bridge.PORT_SPAN
    assert _registry()["111"]["portable"]["port"] == first["port"]


def test_no_two_accounts_and_no_two_clients_share_a_port(monkeypatch):
    _direct(monkeypatch)
    phones = [f"5215500000{n:03d}" for n in range(24)]
    for phone in phones:
        _write_sidecar(phone, EXIT)

    ports = [exit_bridge.start_bridge(phone)["port"] for phone in phones]
    android = exit_bridge.start_bridge(phones[0], "android")["port"]

    assert len(set(ports)) == len(ports)
    assert android not in ports


def test_a_port_another_program_holds_moves_and_the_proxy_is_offered_again(monkeypatch):
    _direct(monkeypatch)
    _write_sidecar("222", EXIT)
    first = exit_bridge.start_bridge("222")
    exit_bridge._confirm("222", "portable")  # its Telegram had used the proxy
    exit_bridge.stop_all()

    squatter = socket.socket()
    squatter.bind(("127.0.0.1", first["port"]))
    squatter.listen(1)
    try:
        moved = exit_bridge.start_bridge("222")
    finally:
        squatter.close()

    assert moved["port"] != first["port"]
    assert moved["proxy_confirmed"] is False, "the saved proxy points at a port it no longer has"
    assert _registry()["222"]["portable"] == {
        "port": moved["port"],
        "confirmed": False,
        "retired": [first["port"]],
    }


def test_a_port_an_account_moved_off_is_never_handed_to_another(monkeypatch):
    """Its Telegram may still have the old port saved. Served with another account's exit, that
    Telegram would leave through the wrong exit — so a retired port is nobody's, for good."""
    _direct(monkeypatch)
    _write_sidecar("777", EXIT)
    _write_sidecar("888", EXIT)
    natural = next(exit_bridge._candidates("888", "portable", set()))  # 888's own first choice
    path = get_settings().data_dir / "tglab" / "bridges.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"777": {"portable": {"port": 41000, "confirmed": True, "retired": [natural]}}}),
        "utf-8",
    )

    given = exit_bridge.start_bridge("888")

    assert given["port"] != natural


def test_the_bridge_counts_what_it_carries_and_learns_the_proxy_is_saved(monkeypatch, echo_target):
    _direct(monkeypatch)
    _write_sidecar("333", EXIT)
    packet = exit_bridge.start_bridge("333")
    assert packet["proxy_confirmed"] is False

    _socks5_fetch("127.0.0.1", int(packet["port"]), "127.0.0.1", echo_target, b"through")
    state = _wait_until_closed("333")

    assert state["running"] is True
    assert (state["connections"], state["carried"], state["refused"]) == (1, 1, 0)
    assert state["bytes_up"] >= len(b"through") and state["bytes_down"] >= len(b"through")
    assert state["proxy_confirmed"] is True
    assert _registry()["333"]["portable"]["confirmed"] is True


def test_an_exit_that_refuses_is_said_in_its_own_words(monkeypatch):
    async def refused(exit_value, host, port):
        raise ConnectionRefusedError("407 Proxy Authentication Required")

    monkeypatch.setattr(exit_bridge, "_open_upstream", refused)
    _write_sidecar("444", EXIT)
    packet = exit_bridge.start_bridge("444")

    with pytest.raises(AssertionError):  # the bridge answers the client "connection refused"
        _socks5_fetch("127.0.0.1", int(packet["port"]), "127.0.0.1", 9, b"x")
    state = _wait_until_closed("444")

    assert (state["carried"], state["refused"]) == (0, 1)
    assert "407" in state["last_error"]
    assert state["proxy_confirmed"] is False


def test_stopping_a_bridge_cuts_the_connections_on_it_and_the_port_comes_back(
    monkeypatch, echo_target
):
    """*Close* means the Telegram stops leaving through that exit — not that it may go on using a
    connection it already has. And the port is the account's, so it binds again at once."""
    import struct

    _direct(monkeypatch)
    _write_sidecar("999", EXIT)
    packet = exit_bridge.start_bridge("999")
    held = socket.create_connection(("127.0.0.1", int(packet["port"])), timeout=5)
    held.settimeout(5)
    held.sendall(bytes([0x05, 0x01, 0x00]))
    assert held.recv(2) == bytes([0x05, 0x00])
    target = b"127.0.0.1"
    held.sendall(
        bytes([0x05, 0x01, 0x00, 0x03, len(target)]) + target + struct.pack(">H", echo_target)
    )
    assert held.recv(10)[1] == 0x00

    exit_bridge.stop_bridge("999")

    try:
        cut = held.recv(4096) == b""
    except OSError:
        cut = True
    finally:
        held.close()
    assert cut, "the connection outlived its bridge"
    assert exit_bridge.start_bridge("999")["port"] == packet["port"]


def test_an_idle_bridge_is_stopped_and_one_in_use_is_not(monkeypatch):
    _direct(monkeypatch)
    _write_sidecar("555", EXIT)
    _write_sidecar("666", EXIT)
    exit_bridge.start_bridge("555")
    exit_bridge.start_bridge("666")
    busy = exit_bridge._bridges[("666", "portable")]
    busy.active = 1  # Telegram holds a connection open for as long as it runs

    later = busy.last_activity + exit_bridge.IDLE_STOP_S + 1
    stopped = exit_bridge._reap(now=later)

    assert stopped == [("555", "portable")]
    assert exit_bridge.status("555")["portable"]["running"] is False
    assert exit_bridge.status("666")["portable"]["running"] is True
    busy.active = 0


def _wait_until_closed(phone: str, client: str = "portable") -> dict:
    """The connection is closed by the time the client has read its echo — but the bridge's own
    bookkeeping runs on its loop, a moment later."""
    import time

    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        state = exit_bridge.status(phone)[client]
        if state["connections"] and state["active"] == 0:
            return state
        time.sleep(0.02)
    return exit_bridge.status(phone)[client]
