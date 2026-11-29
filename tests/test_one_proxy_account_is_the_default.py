# ruff: noqa: F811 — see the import of `env` below
"""One proxy account is the default — the operator's choice, made once, on Connects → Proxy.

Asked on 2026-11-09: *"also in proxy account user can set default proxy account"*. A default
proxy account follows the default Telegram account's rule (**D56**). It is an ordering, not a
permission. It is the one offered first wherever a proxy account is picked: today that is
*Change proxy → From a proxy account*. It moves no account and composes no exit on its own.
With two usable accounts and no default, the dialog still preselects nothing. The operator
chooses, never the app (asked for on 2026-10-20). A default the operator set is that choice,
made in advance.

What is held here:

* only a connected proxy account can be the default, and the choice is audited;
* the card state and the *Change proxy* preview both say which account it is;
* *Disconnect* forgets it, and *Edit*, which connects the account again, keeps it;
* the route needs a signed-in person.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_a_nodemaven_account_uses_either_gateway import _doors, _nodemaven_api, _ok
from test_provider_exits import A, _connect_kookeey, _connect_nodemaven
from test_run_offers_end_to_end import (
    _seed,
    env,  # noqa: F401
)

from app.server.domain.errors import ConflictError, ValidationError
from app.server.infra.models import AuditEvent, SettingRow
from app.server.main import create_app
from app.server.services import provider_accounts, provider_exits, proxy_provider


@pytest.fixture(autouse=True)
def _forget():
    proxy_provider.reset()
    provider_accounts.reset()
    yield
    proxy_provider.reset()
    provider_accounts.reset()


def _card(state: dict, vendor: str) -> dict:
    return next(p for p in state["providers"] if p["id"] == vendor)


def test_a_connected_proxy_account_can_be_made_the_default(env):
    _connect_kookeey(env)
    _connect_nodemaven(env)

    with env["sf"]() as session:
        assert proxy_provider.state(session)["default"] is None, "none until the operator says"
        state = proxy_provider.set_default(session, "nodemaven", actor="owner")
        session.commit()

    assert state["default"] == "nodemaven"
    assert _card(state, "nodemaven")["is_default"] is True
    assert _card(state, "kookeey")["is_default"] is False
    with env["sf"]() as session:
        event = session.scalar(
            select(AuditEvent).where(AuditEvent.action == "proxy_provider.default_set")
        )
        assert event is not None and event.actor == "owner"
        assert (event.before, event.after) == ({"default": None}, {"default": "nodemaven"})

        # Moving it to the other one is the same act, and says where it came from.
        proxy_provider.set_default(session, "kookeey", actor="owner")
        session.commit()
        assert proxy_provider.default_provider(session) == "kookeey"


def test_only_a_connected_proxy_account_can_be_the_default(env):
    _connect_kookeey(env)

    with env["sf"]() as session:
        with pytest.raises(ConflictError, match="not connected"):
            proxy_provider.set_default(session, "nodemaven", actor="owner")
        with pytest.raises(ValidationError):
            proxy_provider.set_default(session, "oxylabs", actor="owner")
        assert session.get(SettingRow, proxy_provider.KEY_DEFAULT) is None


def test_change_proxy_offers_the_default_first(env):
    _seed(env, scripts={A: []})
    _connect_kookeey(env)
    _connect_nodemaven(env)
    with env["sf"]() as session:
        before = {row.key: row.is_default for row in provider_exits.choices(session)}
        proxy_provider.set_default(session, "kookeey", actor="owner")
        session.commit()
        offered = provider_exits.preview(session, [A])["providers"]
        after = {row["key"]: row["is_default"] for row in offered}

    assert before == {"nodemaven": False, "kookeey": False}, "no default, no preference"
    assert after == {"nodemaven": False, "kookeey": True}


def test_disconnecting_the_default_forgets_it(env):
    _connect_kookeey(env)
    _connect_nodemaven(env)
    with env["sf"]() as session:
        proxy_provider.set_default(session, "nodemaven", actor="owner")
        state = proxy_provider.disconnect_nodemaven(session, actor="owner")
        session.commit()

    assert state["default"] is None
    with env["sf"]() as session:
        assert session.get(SettingRow, proxy_provider.KEY_DEFAULT) is None

    _connect_nodemaven(env)
    with env["sf"]() as session:
        assert proxy_provider.default_provider(session) is None, "connected again, not default"


def test_editing_the_default_keeps_it(env, monkeypatch):
    """*Edit* on the card is *Connect* again with the same account — a new key or login, not a
    new choice of which account leads."""
    _connect_kookeey(env)
    _connect_nodemaven(env)
    _nodemaven_api(monkeypatch)
    _doors(monkeypatch, _ok(382), _ok(410))
    with env["sf"]() as session:
        proxy_provider.set_default(session, "nodemaven", actor="owner")
        proxy_provider.connect_nodemaven(session, api_key="a-new-key", actor="owner")
        session.commit()
        assert proxy_provider.default_provider(session) == "nodemaven"


def test_the_route_needs_a_signed_in_person():
    client = TestClient(create_app(), base_url="http://127.0.0.1:8765")
    response = client.post(
        "/api/v1/proxy-provider/nodemaven/default", headers={"X-Requested-With": "tg-sell"}
    )
    assert response.status_code == 401
