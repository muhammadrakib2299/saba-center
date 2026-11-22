# ruff: noqa: F811 — see the imports of `env` below
"""Cross-account Kookeey developer_id resolution, rotation, and move handling.

When imported sidecars carry a Kookeey exit registered under a different Kookeey account
(e.g. ``3094056-theirName99``) while Saba Center has our own Kookeey account connected
(e.g. ``8851089-secName01``):

* ``resolve_username`` must rewrite **both** ``developer_id`` and ``security_name`` to the
  connected Kookeey account so we never mix a foreign ``developer_id`` with our ``security_name``
  and trigger ``407 Proxy Authentication Required``;
* ``resolved_value``, ``storable_value``, ``current_exit``, and ``_as_value`` preserve protocol,
  country, and sticky session while resolving to the connected Kookeey credentials;
* ``fresh_exit_candidates`` rotates both placeholder-password and literal-password foreign
  Kookeey templates onto the connected Kookeey identity;
* ``reproxy.reproxy_and_verify`` dials the connected ``developer_id`` on both current-exit checks
  and fresh candidates;
* ``proxy_provider._test_value`` prefers the connected ``developer_id`` over a foreign row in
  ``proxies``;
* ``provider_exits.refuse_move`` and ``preview`` allow moving an account on a foreign
  ``developer_id`` onto the connected Kookeey account, while still refusing one already on it.
"""

from __future__ import annotations

import re

import pytest
from sqlalchemy import select
from test_a_fresh_exit_asks_the_accounts_own_data_centre import (
    _answered,
    _closed,
    _exit_of,
    _miss_once,
    _script,
)
from test_provider_exits import _connect_kookeey
from test_run_offers_end_to_end import (
    _seed,
    env,  # noqa: F401
)
from test_tglab_uses_the_current_exit import _point_at, _sidecar

from app.server.config import get_settings
from app.server.domain.errors import ConflictError
from app.server.domain.sidecar import Proxy as ProxyValue
from app.server.domain.states import Liveness
from app.server.infra.models import Account, Proxy, SettingRow
from app.server.infra.secrets import secret_box
from app.server.services import provider_exits, proxy_provider, reproxy
from app.server.services import proxies as proxy_service

A = "5215512340001"
B = "5215512340002"
C = "5215512340003"

FOREIGN_KOOKEEY_SIDECAR = [
    3,
    "gate.kookeey.info",
    1000,
    True,
    "3094056-theirName99",
    "KOOKEEY_AUTHPWD-RO-52763166",
]


@pytest.fixture(autouse=True)
def _clean_kookeey_env(monkeypatch):
    monkeypatch.delenv("TGSELL_KOOKEEY_MASTER_PASSWORD", raising=False)
    monkeypatch.delenv("TGSELL_KOOKEEY_SECURITY_NAME", raising=False)
    get_settings.cache_clear()
    proxy_provider.reset()
    yield
    proxy_provider.reset()
    get_settings.cache_clear()


def _connect_kookeey_without_developer_id(env) -> None:
    seal = proxy_provider._seal
    value = {
        "security_name": seal("secName01", "security_name"),
        "security_pass": seal("secPass0123", "security_pass"),
    }
    with env["sf"]() as session:
        session.add(SettingRow(key=proxy_provider.KEY, value=value, updated_by="test"))
        session.commit()
        proxy_provider.load(session)


def test_resolve_username_rewrites_foreign_developer_id_when_connected_in_app(env, monkeypatch):
    _seed(env, scripts={A: []})
    _connect_kookeey(env)

    # Foreign sidecar and already-stored mixed username both resolve to connected 8851089-secName01.
    assert (
        proxy_service.resolve_username("3094056-theirName99", host="gate.kookeey.info")
        == "8851089-secName01"
    )
    assert (
        proxy_service.resolve_username("3094056-secName01", host="gate.kookeey.info")
        == "8851089-secName01"
    )

    # Non-kookeey hosts and usernames without '-' are untouched.
    assert (
        proxy_service.resolve_username("3094056-theirName99", host="gate.nodemaven.com")
        == "3094056-theirName99"
    )
    assert proxy_service.resolve_username("plainuser", host="gate.kookeey.info") == "plainuser"

    # Locked vault leaves raw untouched when no env security name is set.
    secret_box.lock()
    try:
        assert (
            proxy_service.resolve_username("3094056-theirName99", host="gate.kookeey.info")
            == "3094056-theirName99"
        )
    finally:
        secret_box.unlock(b"12345678901234567890123456789012")

    # When only env TGSELL_KOOKEEY_SECURITY_NAME is set (no app connection), keep 3094056.
    proxy_provider.reset()
    monkeypatch.setenv("TGSELL_KOOKEEY_SECURITY_NAME", "envName01")
    get_settings.cache_clear()
    assert (
        proxy_service.resolve_username("3094056-theirName99", host="gate.kookeey.info")
        == "3094056-envName01"
    )

    # When an app row has no developer_id stored, preserve the sidecar's developer_id.
    monkeypatch.delenv("TGSELL_KOOKEEY_SECURITY_NAME", raising=False)
    get_settings.cache_clear()
    with env["sf"]() as session:
        session.delete(session.get(SettingRow, proxy_provider.KEY))
        session.commit()
    _connect_kookeey_without_developer_id(env)
    assert (
        proxy_service.resolve_username("3094056-theirName99", host="gate.kookeey.info")
        == "3094056-secName01"
    )


def test_foreign_kookeey_exit_resolves_across_value_and_row_helpers(env):
    _seed(env, scripts={A: []})
    _connect_kookeey(env)
    raw = ProxyValue(
        kind="http",
        host="gate.kookeey.info",
        port=1000,
        rdns=True,
        username="3094056-theirName99",
        password="KOOKEEY_AUTHPWD-RO-52763166",
    )

    resolved = proxy_service.resolved_value(raw)
    storable = proxy_service.storable_value(raw)
    assert resolved is not None and storable is not None
    for value in (resolved, storable):
        assert value.kind == "http"
        assert value.host == "gate.kookeey.info"
        assert value.port == 1000
        assert value.username == "8851089-secName01"
        assert value.password == "secPass0123-RO-52763166"

    _point_at(
        env,
        A,
        kind="http",
        host="gate.kookeey.info",
        port=1000,
        username="3094056-theirName99",
        password="KOOKEEY_AUTHPWD-RO-52763166",
    )
    with env["sf"]() as session:
        account = session.scalar(select(Account).where(Account.phone == A))
        row = session.get(Proxy, account.proxy_id)
        cur = proxy_service.current_exit(session, account)
        as_val = proxy_service._as_value(row)
    assert cur is not None and as_val is not None
    assert (cur.kind, cur.username, cur.password) == (
        "http",
        "8851089-secName01",
        "secPass0123-RO-52763166",
    )
    assert (as_val.kind, as_val.username, as_val.password) == (
        "http",
        "8851089-secName01",
        "secPass0123-RO-52763166",
    )


def test_fresh_exit_candidates_rotates_placeholder_and_literal_foreign_templates(env):
    _seed(env, scripts={A: []})
    placeholder_tpl = ProxyValue(
        kind="http",
        host="gate.kookeey.info",
        port=1000,
        rdns=True,
        username="3094056-theirName99",
        password="KOOKEEY_AUTHPWD-CU-14705966",
    )
    literal_tpl = ProxyValue(
        kind="http",
        host="gate.kookeey.info",
        port=1000,
        rdns=True,
        username="3094056-theirName99",
        password="theirPass999-CU-14705966",
    )

    # Without a connected Kookeey account, a literal-password template keeps its own credentials.
    unconnected = proxy_service.fresh_exit_candidates(literal_tpl, count=2)
    assert len(unconnected) == 2
    assert all(c.username == "3094056-theirName99" for c in unconnected)
    assert all(re.match(r"^theirPass999-CU-\d{8}$", c.password or "") for c in unconnected)

    # Once connected, both placeholder and literal templates rotate onto 8851089-secName01 + secPass0123.
    _connect_kookeey(env)
    for tpl in (placeholder_tpl, literal_tpl):
        candidates = proxy_service.fresh_exit_candidates(tpl, count=3)
        assert len(candidates) == 3
        assert all(c.kind == "http" for c in candidates)
        assert all(c.username == "8851089-secName01" for c in candidates)
        assert all(re.match(r"^secPass0123-CU-\d{8}$", c.password or "") for c in candidates)
        assert all(c.password != "secPass0123-CU-14705966" for c in candidates)


async def test_reproxy_and_verify_recovers_foreign_kookeey_row_with_connected_developer_id(env):
    _seed(env, scripts={A: []})
    _connect_kookeey(env)
    _sidecar(env, A, FOREIGN_KOOKEEY_SIDECAR)
    was = _point_at(
        env,
        A,
        kind="http",
        host="gate.kookeey.info",
        port=1000,
        username="3094056-secName01",
        password="KOOKEEY_AUTHPWD-RO-52763166",
    )
    await _miss_once(env, detail="407 Proxy Authentication Required")
    asked = _script(
        env,
        lambda proxy: (
            _closed("gate.kookeey.info", 1000)
            if (proxy.password or "").endswith("-52763166")
            else _answered()
        ),
    )

    report = await reproxy.reproxy_and_verify(A, owner="test")

    assert report.outcome == "alive", report.detail
    assert _exit_of(env)[0] != was
    assert asked, "expected current and fresh exit probes"
    assert all(proxy.username == "8851089-secName01" for proxy in asked)
    assert all((proxy.password or "").startswith("secPass0123-RO-") for proxy in asked)
    assert env["gw"].opened_through[-1][1].username == "8851089-secName01"


def test_test_value_prefers_connected_developer_id_over_foreign_proxy_row(env):
    _seed(env, scripts={A: []})
    _connect_kookeey(env)
    _point_at(
        env,
        A,
        kind="http",
        host="gate.kookeey.info",
        port=1000,
        username="3094056-theirName99",
        password="KOOKEEY_AUTHPWD-RO-52763166",
    )

    with env["sf"]() as session:
        probed = proxy_provider._test_value(session, "secName01", "secPass0123", None)

    assert probed.username == "8851089-secName01"
    assert re.match(r"^secPass0123-RO-\d{8}$", probed.password or "")


def test_provider_exits_allows_moving_foreign_kookeey_row_and_refuses_same_account(env):
    _seed(env, scripts={A: [], B: [], C: []})
    _connect_kookeey(env)

    _point_at(
        env,
        A,
        kind="http",
        host="gate.kookeey.info",
        port=1000,
        username="3094056-theirName99",
        password="KOOKEEY_AUTHPWD-RO-52763166",
    )
    _point_at(
        env,
        B,
        kind="http",
        host="gate.kookeey.info",
        port=1000,
        username="8851089-oldName",
        password="KOOKEEY_AUTHPWD-RO-11111111",
    )
    _point_at(
        env,
        C,
        kind="socks5",
        host="gate.kookeey.info",
        port=1000,
        username=f"u-{C}",
        password="somePassword-RO-22222222",
    )

    with env["sf"]() as session:
        for phone, iso in ((A, "ro"), (B, "ro"), (C, "ro")):
            account = session.scalar(select(Account).where(Account.phone == phone))
            account.country_iso = iso
            account.liveness = Liveness.UNKNOWN
        session.commit()

    with env["sf"]() as session:
        acc_a = session.scalar(select(Account).where(Account.phone == A))
        acc_b = session.scalar(select(Account).where(Account.phone == B))
        acc_c = session.scalar(select(Account).where(Account.phone == C))

        # Foreign developer_id can be moved onto connected Kookeey.
        provider_exits.refuse_move(session, acc_a, "kookeey")

        # Same developer_id and non-numeric usernames are still refused.
        for already in (acc_b, acc_c):
            with pytest.raises(ConflictError) as refused:
                provider_exits.refuse_move(session, already, "kookeey")
            assert refused.value.code == "account.exit_already_there"

        preview = provider_exits.preview(session, [A, B, C])

    kookeey = next(p for p in preview["providers"] if p["key"] == "kookeey")
    assert kookeey["usable"] is True
    assert kookeey["movable"] == 1
    assert kookeey["skipped"] == {"already on it": 2}
