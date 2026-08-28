"""The other half of a kookeey credential.

kookeey composes a gateway credential from two account-wide *security* values:

    username = <developer id>-<security name>
    password = <security pass>-<iso code>-<session>[-<rotate time>]

Only the password half was ever resolved. When the account's security identity changed,
every exit began rejecting every account, and the failure was indistinguishable from a
wrong password — so three sessions of work went looking for one.

Verified against the live exit on 2026-08-28: a password generated that minute by
kookeey's own Proxy Generator still failed under the sidecar's stale username, and the
sidecar's own country and session succeeded under the current one. The username was the
blocker; these tests pin that down.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.server.domain.sidecar import Proxy as ProxyValue
from app.server.services import proxies as proxy_service

GATEWAY = "gate.kookeey.info"
STALE = "8851089-45cd91858"


@pytest.fixture
def security(monkeypatch):
    """Configure a security identity without touching the operator's real .env."""

    def _set(name: str | None, password: str | None = "SECPASS"):
        monkeypatch.setattr(
            proxy_service,
            "get_settings",
            lambda: SimpleNamespace(kookeey_security_name=name, kookeey_master_password=password),
        )

    return _set


def test_the_stale_security_name_is_replaced(security):
    security("SECNAME")
    assert proxy_service.resolve_username(STALE, host=GATEWAY) == "8851089-SECNAME"


def test_the_developer_id_is_never_touched(security):
    """The prefix identifies the account. Only the name after it is account-wide state."""
    security("NEWNAME")
    assert proxy_service.resolve_username("9999999-whatever", host=GATEWAY) == "9999999-NEWNAME"


def test_resolution_is_idempotent(security):
    security("SECNAME")
    once = proxy_service.resolve_username(STALE, host=GATEWAY)
    assert proxy_service.resolve_username(once, host=GATEWAY) == once


def test_without_a_configured_name_the_username_is_left_alone(security):
    """Inert by default: an operator who has not configured this sees no change."""
    security(None)
    assert proxy_service.resolve_username(STALE, host=GATEWAY) == STALE


def test_only_kookeey_hosts_are_rewritten(security):
    """No other provider composes a username this way; rewriting theirs would break them."""
    security("SECNAME")
    assert proxy_service.resolve_username("user-name", host="proxy.example.com") == "user-name"
    assert proxy_service.resolve_username("user-name", host=None) == "user-name"


@pytest.mark.parametrize(
    "raw",
    [
        None,  # no proxy credential at all
        "",  # present but empty
        "8851089",  # no separator, so no name segment to replace
        "-orphaned",  # separator but no developer id in front
    ],
)
def test_a_username_that_cannot_be_parsed_is_returned_untouched(security, raw):
    """Anything not shaped like `<developer id>-<name>` is left exactly as it was."""
    security("SECNAME")
    assert proxy_service.resolve_username(raw, host=GATEWAY) == raw


def test_only_the_first_separator_splits_the_username(security):
    """A security name may itself contain a dash; the split must stay after the id."""
    security("SABA-MOBELA")
    assert (
        proxy_service.resolve_username("8851089-old-name-here", host=GATEWAY)
        == "8851089-SABA-MOBELA"
    )


def test_resolved_value_fixes_both_halves_at_once(security):
    """The regression that mattered: fixing only the password still could not dial."""
    security("SECNAME", "SECPASS")
    sidecar = ProxyValue(
        kind="socks5",
        host=GATEWAY,
        port=1000,
        username=STALE,
        password="KOOKEEY_AUTHPWD-CV-40343079",
    )
    out = proxy_service.resolved_value(sidecar)
    assert out.username == "8851089-SECNAME"
    assert out.password == "SECPASS-CV-40343079"
    # Endpoint is never invented; only the credential is resolved.
    assert (out.kind, out.host, out.port) == ("socks5", GATEWAY, 1000)


def test_a_changed_username_is_a_new_credential_identity(security):
    """`get_or_create` keys on identity, so the rewrite must move the account to a new row
    rather than silently reusing the one that was failing."""
    sidecar = ProxyValue(kind="socks5", host=GATEWAY, port=1000, username=STALE, password="p-CV-1")
    security(None)
    stale_identity = proxy_service.resolved_value(sidecar).identity
    security("SECNAME")
    fresh_identity = proxy_service.resolved_value(sidecar).identity
    assert stale_identity != fresh_identity
    assert fresh_identity[3] == "8851089-SECNAME"


def test_is_kookeey_recognises_the_gateway_and_nothing_else():
    assert proxy_service.is_kookeey("gate.kookeey.info")
    assert proxy_service.is_kookeey("GATE.KOOKEEY.INFO")
    assert not proxy_service.is_kookeey("gate.example.com")
    assert not proxy_service.is_kookeey(None)
