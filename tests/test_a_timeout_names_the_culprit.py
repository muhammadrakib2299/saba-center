"""A dial that never completes must not blame the exit on no evidence.

Three real accounts timed out reporting *"its exit did not answer within 45s"*. Every word
after "its exit" was false: the exit answered in about 350 ms, the MTProto DC named in the
session file accepted a connection through it, and raising the budget to 150s changed
nothing. Telegram simply never finished the handshake for those three auth keys.

An operator reading that sentence goes hunting a proxy fault that does not exist. This
project has already paid for that mistake once — three sessions spent on a "provider outage"
that was a stale credential the code could not express — so a message that assigns blame now
has to have asked first.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.server.infra.telegram import telethon_gateway as tg
from app.server.services.proxies import ProxyProbe

SPEC = SimpleNamespace(
    kind="socks5", host="gate.kookeey.info", port=1000, username="u", password="p", rdns=True
)


def _credential(proxy):
    return SimpleNamespace(phone="6792425814", proxy=proxy)


def test_a_healthy_exit_is_exonerated_by_name(monkeypatch):
    """The real case: the exit answered in 350 ms and Telegram stayed silent."""
    monkeypatch.setattr(
        "app.server.services.proxies.probe",
        lambda *_a, **_k: ProxyProbe(True, "reachable", "reached Telegram", 350),
    )
    said = tg._who_stalled(_credential(SPEC), 45)
    assert "the exit is fine" in said
    assert "gate.kookeey.info:1000" in said
    assert "350 ms" in said
    assert "Telegram did not finish the sign-in within 45s" in said
    assert "its exit did not answer" not in said


def test_a_failing_exit_is_still_named(monkeypatch):
    """The control. Exonerating a healthy exit must not exonerate a broken one."""
    monkeypatch.setattr(
        "app.server.services.proxies.probe",
        lambda *_a, **_k: ProxyProbe(False, "auth_failed", "the exit rejected the credentials"),
    )
    said = tg._who_stalled(_credential(SPEC), 45)
    assert "its exit did not answer within 45s" in said
    assert "auth_failed" in said
    assert "the exit is fine" not in said


def test_an_account_with_no_exit_says_so(monkeypatch):
    """No exit configured means the dial went out over the operator's own IP. Blaming a
    proxy that does not exist would be worse than saying nothing."""
    called = []
    monkeypatch.setattr(
        "app.server.services.proxies.probe",
        lambda *a, **k: called.append(1) or ProxyProbe(True, "reachable", ""),
    )
    said = tg._who_stalled(_credential(None), 45)
    assert "no exit configured" in said
    assert not called, "there is nothing to probe"


@pytest.mark.parametrize("code", ["unreachable", "refused", "dns_failed", "auth_failed"])
def test_every_failure_code_reaches_the_operator(monkeypatch, code):
    monkeypatch.setattr(
        "app.server.services.proxies.probe", lambda *_a, **_k: ProxyProbe(False, code, "")
    )
    assert code in tg._who_stalled(_credential(SPEC), 45)


def test_the_service_layer_timeout_no_longer_blames_the_exit():
    """`whoami` and `snapshot` both run *after* the exit has carried a connection, so that
    message never had grounds to accuse it either."""
    import inspect

    from app.server.services import verification

    source = inspect.getsource(verification.verify_account)
    assert "the exit did not answer" not in source
    assert "after the exit connected" in source
