# ruff: noqa: F811 — see the imports of `env` below
"""A stuck account whose own provider has no exit in its country gets one from the other.

**D175**, step 3 — the owner's *"Auto-fix stuck accounts"* of 2026-11-18. On the operator's PC
that day a person did this by hand, twice: two Kookeey accounts whose every exit closed the line
before Telegram answered were moved to NodeMaven with *Change proxy → From a proxy account*, and
both were alive within seconds. A third (Iraq) had no NodeMaven exit at all and was moved the
other way by hand.

``reproxy_and_verify`` already asks the exit the account is on, then four fresh ones from the same
provider in the same country, each with a real Telegram handshake (step 2, the test file beside
this one). When none of those carries Telegram it stopped there, and the account waited for a
person. Now:

* the other connected provider is asked the same question, in the account's own country, and the
  first exit that answers takes the account — which is then verified through it;
* it is asked **only** when the account's own provider had nothing there: an own exit that
  carries Telegram is always the one used;
* when neither provider carries Telegram there, the account keeps its exit, the words name both,
  and no attempt is charged (the providers' miss, never the account's — §260);
* a provider account that is stale (``auth_failed``) is mended by connecting it again, not by
  moving its stock to the other provider;
* an account with no country on record is not given another provider's exit — an exit in the
  wrong country is not the one Telegram registered it from.

No network: the gateway is the in-memory one.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from test_a_fresh_exit_asks_the_accounts_own_data_centre import (
    A_CLOSED_LINE,
    DC,
    A,
    _answered,
    _closed,
    _exit_check,
    _exit_of,
    _miss_once,
    _script,
    _trail,
)
from test_provider_exits import _connect_kookeey, _connect_nodemaven
from test_run_offers_end_to_end import (
    _seed,
    env,  # noqa: F401
)
from test_tglab_uses_the_current_exit import (
    KOOKEEY_SIDECAR,
    NM_USERNAME,
    _on_nodemaven,
    _point_at,
    _sidecar,
)

from app.server.config import get_settings
from app.server.infra.models import Account
from app.server.services import proxy_provider, reproxy

NODEMAVEN_HOST = "gate.nodemaven.com"
KOOKEEY_HOST = "gate.kookeey.info"


@pytest.fixture(autouse=True)
def _providers(monkeypatch):
    monkeypatch.delenv("TGSELL_KOOKEEY_MASTER_PASSWORD", raising=False)
    monkeypatch.delenv("TGSELL_KOOKEEY_SECURITY_NAME", raising=False)
    get_settings.cache_clear()
    proxy_provider.reset()
    yield
    proxy_provider.reset()


def _on_a_nodemaven_exit(env, *, kookeey_too: bool = True) -> int:
    _seed(env, scripts={A: []})
    _connect_nodemaven(env)
    if kookeey_too:
        _connect_kookeey(env)
    exit_id = _on_nodemaven(env)
    assert exit_id is not None
    return exit_id


def _on_a_kookeey_exit(env, *, nodemaven_too: bool = True) -> int:
    _seed(env, scripts={A: []})
    _connect_kookeey(env)
    if nodemaven_too:
        _connect_nodemaven(env)
    _sidecar(env, A, KOOKEEY_SIDECAR)
    exit_id = _point_at(
        env,
        A,
        kind="socks5",
        host=KOOKEEY_HOST,
        port=1000,
        username="8851089-secName01",
        password="secPass0123-MX-11111111",
    )
    assert exit_id is not None
    return exit_id


def _only(host: str):
    """Telegram is carried by exits on ``host`` and by no other."""
    return lambda proxy: _answered() if proxy.host == host else _closed(proxy.host, proxy.port)


# ------------------------------------------------------------------ the move


async def test_the_other_provider_takes_an_account_its_own_has_no_exit_for(env):
    """Iraq, 2026-11-18: no NodeMaven exit in the country carried Telegram. Kookeey's does."""
    was = _on_a_nodemaven_exit(env)
    await _miss_once(env, **A_CLOSED_LINE)
    asked = _script(env, _only(KOOKEEY_HOST))

    report = await reproxy.reproxy_and_verify(A, owner="test")

    exit_id, _username, host = _exit_of(env)
    assert host == KOOKEEY_HOST, f"left on {host}: {report.detail}"
    assert exit_id != was
    assert report.outcome == "alive", report.detail
    # Its own exit first, then its own provider's fresh ones, and only then the other's.
    hosts = [proxy.host for proxy in asked]
    assert hosts[0] == NODEMAVEN_HOST and asked[0].username == NM_USERNAME
    assert hosts[1 : 1 + reproxy.DEFAULT_TRIES] == [NODEMAVEN_HOST] * reproxy.DEFAULT_TRIES
    assert set(hosts[1 + reproxy.DEFAULT_TRIES :]) == {KOOKEEY_HOST}
    # In the account's own country, with today's security pass — never the template itself.
    assert all(
        proxy.password.startswith("secPass0123-MX-")
        for proxy in asked
        if proxy.host == KOOKEEY_HOST
    )
    # …and verified through the exit that answered.
    assert env["gw"].opened_through[-1][1].host == KOOKEEY_HOST


async def test_a_kookeey_account_goes_to_nodemaven_the_same_way(env):
    """The operator's two accounts: every Kookeey exit closed the line; NodeMaven's carried it."""
    was = _on_a_kookeey_exit(env)
    await _miss_once(
        env,
        detail="the connection through its exit (gate.kookeey.info:1000) was closed as soon as "
        "it opened, before Telegram answered",
    )
    _script(env, _only(NODEMAVEN_HOST))

    report = await reproxy.reproxy_and_verify(A, owner="test")

    exit_id, username, host = _exit_of(env)
    assert host == NODEMAVEN_HOST, f"left on {host}: {report.detail}"
    assert exit_id != was
    assert "-country-mx-" in (username or ""), "an exit in another country took the account"
    assert report.outcome == "alive", report.detail


async def test_the_trail_says_the_app_moved_it_and_why(env):
    """One line a person can read later: from where, to where, by the app, and what answered."""
    _on_a_nodemaven_exit(env)
    await _miss_once(env, **A_CLOSED_LINE)
    _script(env, _only(KOOKEEY_HOST))

    await reproxy.reproxy_and_verify(A, owner="test")

    (moved,) = _trail(env, "account.exit_moved")
    assert (moved["from"], moved["to"]) == ("nodemaven", "kookeey"), moved
    assert moved["automatic"] is True, "the trail does not say the app did this by itself"
    assert "NodeMaven" in moved["detail"] and "Kookeey" in moved["detail"], moved
    assert f"data centre {DC} answered" in moved["detail"], moved
    assert _trail(env, "account.exit_refresh_failed") == [], "a move was also filed as a failure"


# ------------------------------------------------------------------ when it is not asked


async def test_the_other_provider_is_not_asked_while_its_own_carries_telegram(env):
    """Step 2 before step 3: a fresh exit of its own provider is the one used."""
    _on_a_nodemaven_exit(env)
    await _miss_once(env, **A_CLOSED_LINE)
    asked = _script(env, lambda proxy: _closed() if proxy.username == NM_USERNAME else _answered())

    report = await reproxy.reproxy_and_verify(A, owner="test")

    assert report.outcome == "alive", report.detail
    assert _exit_of(env)[2] == NODEMAVEN_HOST
    assert {proxy.host for proxy in asked} == {NODEMAVEN_HOST}, "the other provider was asked"
    assert _trail(env, "account.exit_moved") == []


async def test_with_one_proxy_account_connected_nothing_changes(env):
    """Step 1's other half: a provider that is not connected is not dialled, and not named."""
    was = _on_a_nodemaven_exit(env, kookeey_too=False)
    await _miss_once(env, **A_CLOSED_LINE)
    asked = _script(env, lambda proxy: _closed())

    report = await reproxy.reproxy_and_verify(A, owner="test")

    assert report.outcome == "unreachable"
    assert _exit_of(env)[0] == was
    assert len(asked) == 1 + reproxy.DEFAULT_TRIES, [proxy.host for proxy in asked]
    assert "kookeey" not in report.detail.lower(), report.detail


async def test_a_stale_provider_account_is_not_answered_by_moving_its_stock(env):
    """``auth_failed`` is the provider account's fault. Connecting it again mends every account
    on it at once; moving them one by one to the other provider would spend its traffic on a
    setting."""
    auth_failed = _exit_check()(
        ok=False, code="auth_failed", dc_id=DC, detail="the exit rejected the credentials"
    )
    was = _on_a_nodemaven_exit(env)
    await _miss_once(env, **A_CLOSED_LINE)
    asked = _script(env, lambda proxy: auth_failed if proxy.host == NODEMAVEN_HOST else _answered())

    report = await reproxy.reproxy_and_verify(A, owner="test")

    assert report.outcome == "unreachable"
    assert _exit_of(env)[0] == was
    assert {proxy.host for proxy in asked} == {NODEMAVEN_HOST}, "the other provider was asked"
    assert "NodeMaven" in report.detail and "Connects → Proxy" in report.detail, report.detail


async def test_an_account_with_no_country_is_not_given_another_providers_exit(env):
    was = _on_a_nodemaven_exit(env)
    await _miss_once(env, **A_CLOSED_LINE)
    with env["sf"]() as session:
        account = session.scalar(select(Account).where(Account.phone == A))
        account.country_iso = None
        session.commit()
    asked = _script(env, _only(KOOKEEY_HOST))

    report = await reproxy.reproxy_and_verify(A, owner="test")

    assert report.outcome == "unreachable"
    assert _exit_of(env)[0] == was
    assert {proxy.host for proxy in asked} == {NODEMAVEN_HOST}, (
        "an exit was composed for no country"
    )


async def test_a_half_connected_other_provider_is_not_there_to_ask(env, monkeypatch):
    """Its exits cannot be composed — a placeholder nothing here fills in. That is *no other
    provider*, said with the account's own provider's words; never a task that fails and is
    retried into a dead one."""
    from app.server.domain.errors import ProxyAccountMissing
    from app.server.services import provider_exits
    from app.server.services import proxies as proxy_service

    was = _on_a_nodemaven_exit(env)
    await _miss_once(env, **A_CLOSED_LINE)
    asked = _script(env, lambda proxy: _closed())

    def cannot_compose(*_args, **_kwargs):
        raise proxy_service.account_missing("kookeey")

    assert isinstance(proxy_service.account_missing("kookeey"), ProxyAccountMissing)
    monkeypatch.setattr(provider_exits, "compose", cannot_compose)

    report = await reproxy.reproxy_and_verify(A, owner="test")

    assert report.outcome == "unreachable"
    assert _exit_of(env)[0] == was
    assert len(asked) == 1 + reproxy.DEFAULT_TRIES
    assert "kookeey" not in report.detail.lower(), report.detail


# ------------------------------------------------------------------ when neither carries it


async def test_when_neither_provider_carries_telegram_there_the_account_keeps_its_exit(env):
    """The providers' miss, said once with both names, and no attempt charged for it."""
    was = _on_a_nodemaven_exit(env)
    await _miss_once(env, **A_CLOSED_LINE)
    asked = _script(env, lambda proxy: _closed(proxy.host, proxy.port))

    report = await reproxy.reproxy_and_verify(A, owner="test")

    assert report.outcome == "unreachable"
    assert _exit_of(env)[0] == was
    assert len(asked) == 1 + 2 * reproxy.DEFAULT_TRIES, [proxy.host for proxy in asked]
    assert "NodeMaven" in report.detail and "Kookeey" in report.detail, report.detail
    assert "keeps its current exit" in report.detail, report.detail
    with env["sf"]() as session:
        account = session.scalar(select(Account).where(Account.phone == A))
        assert account.unreachable_attempts == 1, "an attempt was charged for the providers' miss"
    (failed,) = _trail(env, "account.exit_refresh_failed")
    assert failed["tried"] == 2 * reproxy.DEFAULT_TRIES, failed
    assert _trail(env, "account.exit_moved") == []
