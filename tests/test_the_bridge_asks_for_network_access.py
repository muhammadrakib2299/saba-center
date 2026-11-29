"""The exit bridge is gated on *Network Access*, the capability that describes what it does.

It was gated on *Remote Access* — "Accept account deliveries over a tunnel": inbound, and nothing
to do with a loopback SOCKS5 front that reaches Telegram through the account's proxy. An operator
who withheld that box had every TG Lab *Open* refused. *Network Access* — "Reach Telegram,
proxies and buyer bots" — is the bridge's own job in the capability's own words, and its
availability probe (the network) is the one that is honest about it.
"""

from __future__ import annotations

import pytest
from test_exit_bridge import _write_sidecar, db  # noqa: F401
from test_tglab_opens_in_one_click import EXIT, PHONE

from app.server.services import device_permissions, exit_bridge


def test_without_network_access_the_bridge_refuses(monkeypatch):
    _write_sidecar(PHONE, EXIT)
    monkeypatch.setattr(
        device_permissions, "is_capability_granted", lambda name: name != "Network Access"
    )

    with pytest.raises(device_permissions.CapabilityDenied, match="Network Access"):
        exit_bridge.start_bridge(PHONE)
    assert exit_bridge.status(PHONE)["portable"]["running"] is False


def test_remote_access_withheld_no_longer_refuses_an_open(monkeypatch):
    _write_sidecar(PHONE, EXIT)
    monkeypatch.setattr(
        device_permissions, "is_capability_granted", lambda name: name != "Remote Access"
    )

    packet = exit_bridge.start_bridge(PHONE)

    assert packet["host"] == "127.0.0.1" and int(packet["port"]) > 0
    assert exit_bridge.status(PHONE)["portable"]["running"] is True
