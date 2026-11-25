# ruff: noqa: F811 — see the import of `client` below
"""Connecting NodeMaven at the journey's *Connect proxy* step finishes the step.

Found by the review of the installed app's first run (2026-11-25, S1). The journey offers two
proxy accounts, kookeey and NodeMaven, and the step counted kookeey's identity alone
(``proxy_provider.source()``). A person who chose NodeMaven, tested it and read *NodeMaven
connected* was put back on *Connect proxy* after *Done*, as often as they tried. The journey
stands in place of the shell (D118), so the only way into the app was to connect kookeey too.
The Dashboard's checklist never ticked the step, and the bell said *No proxy account is
connected* while one was.

Either account is one an import can dial through: an account goes out through the provider its
own file names (``importing``, ``proxy_provider.is_connected``). So either finishes the step,
and the step names which are in, for its line on the checklist.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from test_an_import_keeps_each_files_own_proxy_account import _connect
from test_the_registrator_reset_timer_is_read_at_import import client  # noqa: F401

from app.server.config import get_settings
from app.server.infra.db import session_scope
from app.server.services import notifications, provider_accounts, proxy_provider

LOCAL = {"x-requested-with": "tg-sell"}


@pytest.fixture(autouse=True)
def _forget():
    proxy_provider.reset()
    provider_accounts.reset()
    yield
    proxy_provider.reset()
    provider_accounts.reset()


def _proxy_step(client: TestClient) -> dict:
    from app.server.services import api_keys

    with session_scope() as session:
        token = api_keys.mint(session, name="reader", scopes=[]).token
    answer = client.get("/api/v1/onboarding", headers={**LOCAL, "x-api-key": token})
    assert answer.status_code == 200, answer.text
    return next(step for step in answer.json()["steps"] if step["key"] == "proxy")


def _bell() -> set[str]:
    with session_scope() as session:
        return {notice["key"] for notice in notifications.collect(session)}


def test_nodemaven_alone_finishes_the_proxy_step(client):
    _connect(kookeey=False, nodemaven=True)

    step = _proxy_step(client)

    assert step["done"] is True, "the journey would keep asking for a proxy account"
    assert step["providers"] == ["nodemaven"]
    assert step["count"] == 1
    # NodeMaven is only ever connected in the app.
    assert step["source"] == "app"
    assert "no_proxy_account" not in _bell(), "the bell said none was connected"


def test_kookeey_alone_still_finishes_it(client):
    _connect(kookeey=True, nodemaven=False)

    step = _proxy_step(client)

    assert (step["done"], step["providers"], step["count"], step["source"]) == (
        True,
        ["kookeey"],
        1,
        "app",
    )
    assert "no_proxy_account" not in _bell()


def test_both_are_counted_and_named_in_the_cards_order(client):
    _connect(kookeey=True, nodemaven=True)

    step = _proxy_step(client)

    assert (step["done"], step["providers"], step["count"]) == (True, ["kookeey", "nodemaven"], 2)


def test_kookeey_from_the_environment_says_so(client, monkeypatch):
    """The process environment can carry kookeey's identity; NodeMaven's is only connected here.
    ``source`` stays kookeey's, so the line can say which of them is not the app's."""
    monkeypatch.setenv("TGSELL_KOOKEEY_MASTER_PASSWORD", "secPass0123")
    monkeypatch.setenv("TGSELL_KOOKEEY_SECURITY_NAME", "secName01")
    get_settings.cache_clear()
    _connect(kookeey=False, nodemaven=True)

    step = _proxy_step(client)

    assert (step["done"], step["providers"], step["source"]) == (
        True,
        ["kookeey", "nodemaven"],
        "env",
    )


def test_with_neither_the_step_waits_and_the_bell_says_so(client):
    step = _proxy_step(client)

    assert (step["done"], step["providers"], step["count"], step["source"]) == (False, [], 0, None)
    assert "no_proxy_account" in _bell()


def test_a_sealed_nodemaven_account_counts_while_the_vault_is_locked(client):
    """As kookeey's does: a locked vault leaves an account connected, only unopened — the card
    says *locked*, and the journey has nothing to ask for."""
    from app.server.infra.secrets import secret_box

    _connect(kookeey=False, nodemaven=True)
    secret_box.lock()
    try:
        assert proxy_provider.connected_providers() == ["nodemaven"]
    finally:
        secret_box.unlock(b"12345678901234567890123456789012")
