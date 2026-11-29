# ruff: noqa: F811 — see the import of `client` below
"""A proxy account with no balance left is said in the bell, without anyone opening its card.

Asked on 2026-11-09: *"if don't have balance then also notify to add balance in proxy account"*.
Until then a proxy account's balance was read only while Connects → Proxy was open (the card
asks every two minutes), so an account that ran dry overnight said nothing anywhere else. Every
dial through it was refused — at an import's probe, at the health scan, at a sale — and the
refusal read like a bad password.

Now the balances are read on a schedule: every thirty minutes, and as soon as the vault opens.
The bell carries one notice per proxy account that cannot carry traffic (*critical*), or that is
under the card's own amber line of 200 MB (*warning*). Both point at Connects → Proxy. The bell
reads what the last check found and never asks a provider's API itself. A balance nobody has
read yet is not news.
"""

from __future__ import annotations

import time
from datetime import timedelta

import pytest
from test_an_import_keeps_each_files_own_proxy_account import DRY, PLENTY, _balance, _connect
from test_the_registrator_reset_timer_is_read_at_import import client  # noqa: F401

from app.server import jobs, lanes, worker
from app.server.infra.db import session_scope
from app.server.services import notifications, provider_accounts, proxy_provider


@pytest.fixture(autouse=True)
def _forget():
    proxy_provider.reset()
    provider_accounts.reset()
    yield
    proxy_provider.reset()
    provider_accounts.reset()


def _bell() -> dict[str, dict]:
    with session_scope() as session:
        return {notice["key"]: notice for notice in notifications.collect(session)}


def test_a_proxy_account_with_no_balance_is_in_the_bell(client):
    _connect()
    _balance("nodemaven", **DRY)
    _balance("kookeey", can_dial=True, traffic={"left_bytes": 150_000_000})

    bell = _bell()

    empty = bell["proxy_balance_nodemaven"]
    assert empty["severity"] == "critical"
    assert empty["title"] == "NodeMaven has no balance left"
    assert "traffic_limit_reached" in empty["detail"] and "Add balance" in empty["detail"]
    assert empty["to"] == "/profile?tab=proxy"
    low = bell["proxy_balance_kookeey"]
    assert low["severity"] == "warning"
    assert low["title"] == "Kookeey is running low"
    assert "150 MB left" in low["detail"]


def test_balance_left_or_nothing_known_is_not_news(client):
    _connect()
    _balance("nodemaven", can_dial=True, traffic={"left_bytes": 5_000_000_000})
    # kookeey has never been read: unknown, and an unknown is not news.

    assert not [key for key in _bell() if key.startswith("proxy_balance_")]


def test_a_proxy_account_not_connected_is_not_said_for_its_last_balance(client):
    """Disconnected, its last read is history; *no proxy account* is the bell's word for that."""
    _connect(nodemaven=False)
    _balance("nodemaven", **DRY)

    assert "proxy_balance_nodemaven" not in _bell()


def test_the_balances_are_read_every_half_hour_and_as_the_vault_opens():
    job = next(job for job in jobs.JOBS if job.kind == "read_proxy_balances")
    assert job.every <= timedelta(minutes=30)
    assert job.needs_vault is True, "re-armed by the unlock, so it runs as soon as it can"
    assert lanes.lane_of("read_proxy_balances").name == "maintenance"
    assert "read_proxy_balances" in lanes.named_kinds()
    assert "read_proxy_balances" in worker._handlers


def test_the_scheduled_read_asks_each_connected_account_afresh(client, monkeypatch):
    _connect()
    # A read from a minute ago that still says all is well — the schedule must not trust it.
    _balance("nodemaven", can_dial=True, traffic={"left_bytes": 5_000_000_000})

    def read(_session, provider):
        return {"ok": True, **(DRY if provider == "nodemaven" else PLENTY)}

    monkeypatch.setattr(provider_accounts, "_read", read)
    with session_scope() as session:
        result = provider_accounts.read_balances(session)

    assert result == {"kookeey": "ok", "nodemaven": "empty"}
    assert provider_accounts.last_read("nodemaven")["can_dial"] is False
    assert time.monotonic() - provider_accounts._cache["nodemaven"][0] < 5
