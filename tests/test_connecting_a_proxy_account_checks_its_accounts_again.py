# ruff: noqa: F811 — see the import of `env` below
"""Connecting a proxy account checks again the accounts it was missing for — its own, and no others.

After the import of 2026-11-18 the 49 NodeMaven accounts sat *unreachable* for want of a NodeMaven
account (`bugs.md`, the entry before this one). Connecting one is what makes them dialable, and
nothing then asked them again: ``proxy_provider.unreachable_accounts`` read Kookeey's exits alone
(``func.lower(Proxy.host).like("%kookeey%")``), so *Verify them now* on the connect dialog's last
step re-checked Kookeey's accounts whichever account was connected — and the dialog hid it for
NodeMaven, with a count of nought. Nor did a connect ask by itself: it was a button or nothing.

Now:

* **a connect asks by itself** — Kookeey's once its identity is accepted, NodeMaven's once its
  gateway has answered — for every account that provider's exits left unreachable;
* **the button** does the same for the provider it is pressed for, and the card counts each
  provider's waiting accounts;
* **each provider's own**: a NodeMaven connect leaves Kookeey's accounts alone, and the other way
  round;
* **through the same door as today** (``inventory.refuse_dial``): a sold account is skipped with
  its reason, and one already being verified is not queued a second time;
* **a provider that cannot fill an exit in here is refused** in words, with nothing queued — each
  verification would only answer *not connected*.

No network: the provider's API and the gateway probe are stubbed.
"""

from __future__ import annotations

import contextlib
import inspect

import pytest
from sqlalchemy import select
from test_a_nodemaven_account_uses_either_gateway import REFUSED, _doors, _nodemaven_api, _ok
from test_provider_exits import _connect_kookeey, _connect_nodemaven
from test_run_offers_end_to_end import (
    _seed,
    env,  # noqa: F401
)

from app.server.api.routes import ops
from app.server.config import get_settings
from app.server.domain.errors import ConflictError, ValidationError
from app.server.domain.states import Availability
from app.server.infra.models import Account, Proxy, SettingRow, Task
from app.server.infra.secrets import secret_box
from app.server.services import provider_accounts, proxy_provider
from app.server.services import proxies as proxy_service
from app.server.services.proxies import ProxyProbe

#: Two NodeMaven accounts stranded for want of NodeMaven, one Kookeey account stranded for want
#: of Kookeey, and a NodeMaven account that is fine.
NM_1, NM_2, KK, NM_ALIVE = "5215512340101", "5215512340102", "5215512340103", "5215512340104"

EXITS = {
    "nodemaven": ("http", "gate.nodemaven.com", 8080, "operator_user-country-mx-sid-{}"),
    "kookeey": ("socks5", "gate.kookeey.info", 1000, "8851089-oldName"),
}
PLACEHOLDERS = {"nodemaven": "NODEMAVEN_PROXYPWD", "kookeey": "KOOKEEY_AUTHPWD-MX-{}"}


@pytest.fixture(autouse=True)
def _nothing_connected(monkeypatch):
    """Nothing connected here and nothing in the process environment, whatever the machine."""
    monkeypatch.delenv("TGSELL_KOOKEEY_MASTER_PASSWORD", raising=False)
    monkeypatch.delenv("TGSELL_KOOKEEY_SECURITY_NAME", raising=False)
    get_settings.cache_clear()
    proxy_provider.reset()
    provider_accounts.reset()
    yield
    proxy_provider.reset()
    provider_accounts.reset()


def _on(env, phone: str, provider: str, *, verdict: str = "unreachable") -> None:
    """Put ``phone`` on an exit of its own on ``provider`` — the placeholder kept, as the import
    keeps it — with ``verdict`` as its last one."""
    kind, host, port, user = EXITS[provider]
    password = PLACEHOLDERS[provider].format(phone[-8:])
    with env["sf"]() as session:
        account = session.scalar(select(Account).where(Account.phone == phone))
        row = Proxy(kind=kind, host=host, port=port, username=user.format(phone[-6:]))
        row.password_enc = secret_box.encrypt(
            password, table="proxies", column="password", row=f"{host}:{port}"
        )
        session.add(row)
        session.flush()
        account.proxy_id = row.id
        account.verify_result = verdict
        session.commit()


def _stock(env) -> None:
    _seed(env, scripts={NM_1: [], NM_2: [], KK: [], NM_ALIVE: []})
    _on(env, NM_1, "nodemaven")
    _on(env, NM_2, "nodemaven")
    _on(env, KK, "kookeey")
    _on(env, NM_ALIVE, "nodemaven", verdict="alive")


def _queued(env) -> list[str]:
    """Every number a verification is queued for, once per task."""
    with env["sf"]() as session:
        tasks = session.scalars(select(Task).where(Task.kind == "verify_account")).all()
        phones = {
            account.id: account.phone
            for account in session.scalars(
                select(Account).where(Account.id.in_([task.account_id for task in tasks]))
            )
        }
        return sorted(phones[task.account_id] for task in tasks)


def _reverify(session, provider: str) -> dict:
    """The button, pressed for ``provider``."""
    assert "provider" in inspect.signature(proxy_provider.reverify).parameters, (
        "the button can only check Kookeey's accounts again"
    )
    return proxy_provider.reverify(session, actor="test", provider=provider)


# ------------------------------------------------------------------ a connect asks by itself


def test_connecting_nodemaven_checks_its_stranded_accounts_and_no_others(env, monkeypatch):
    _stock(env)
    _nodemaven_api(monkeypatch)
    _doors(monkeypatch, _ok(380), _ok(410))

    with env["sf"]() as session:
        state = proxy_provider.connect_nodemaven(session, api_key="nm-key", actor="test")
        session.commit()

    assert _queued(env) == [NM_1, NM_2], "connecting NodeMaven checked nothing it was missing for"
    assert state.get("reverified") == {"provider": "nodemaven", "queued": 2, "skipped": []}


def test_connecting_kookeey_checks_its_stranded_accounts_and_no_others(env, monkeypatch):
    _stock(env)
    monkeypatch.setattr(
        proxy_service, "probe", lambda value, **_: ProxyProbe(True, "reachable", "ok", 400)
    )

    with env["sf"]() as session:
        state = proxy_provider.connect(
            session,
            security_name="secName01",
            security_pass="secPass0123",
            developer_id="8851089",
            actor="test",
        )
        session.commit()

    assert _queued(env) == [KK], "connecting Kookeey checked nothing it was missing for"
    assert state.get("reverified") == {"provider": "kookeey", "queued": 1, "skipped": []}


def test_a_nodemaven_connect_whose_gateway_refused_its_password_queues_nothing(env, monkeypatch):
    """A guard: each verification would dial with a password NodeMaven has just turned away —
    the failed logins this branch exists to stop. The button is still there for later."""
    _stock(env)
    _nodemaven_api(monkeypatch)
    _doors(monkeypatch, REFUSED, REFUSED)

    with env["sf"]() as session:
        state = proxy_provider.connect_nodemaven(session, api_key="nm-key", actor="test")
        session.commit()

    assert _queued(env) == []
    assert state.get("reverified") is None


# ------------------------------------------------------------------ the button


def test_the_button_checks_the_provider_it_is_pressed_for(env):
    _stock(env)
    _connect_nodemaven(env)
    _connect_kookeey(env)

    with env["sf"]() as session:
        nodemaven = _reverify(session, "nodemaven")
        session.commit()
    assert _queued(env) == [NM_1, NM_2]
    assert (nodemaven["provider"], nodemaven["queued"]) == ("nodemaven", 2)

    with env["sf"]() as session:
        kookeey = _reverify(session, "kookeey")
        session.commit()
    assert _queued(env) == [NM_1, NM_2, KK]
    assert (kookeey["provider"], kookeey["queued"]) == ("kookeey", 1)


def test_the_route_passes_the_provider_through(env):
    """``POST /proxy-provider/reverify?provider=nodemaven`` — and Kookeey when none is named,
    which is what an older page sends."""
    _stock(env)
    _connect_nodemaven(env)
    _connect_kookeey(env)
    assert "provider" in inspect.signature(ops.reverify_proxy_provider).parameters, (
        "the route can only check Kookeey's accounts again"
    )

    with env["sf"]() as session:
        answer = ops.reverify_proxy_provider(provider="nodemaven", session=session, actor="test")
        session.commit()
    assert (answer.provider, answer.queued) == ("nodemaven", 2)

    with env["sf"]() as session:
        answer = ops.reverify_proxy_provider(session=session, actor="test")
        session.commit()
    assert (answer.provider, answer.queued) == ("kookeey", 1)


def test_the_card_counts_each_providers_waiting_accounts(env):
    _stock(env)

    with env["sf"]() as session:
        cards = {card["id"]: card for card in proxy_provider.state(session)["providers"]}

    assert cards["nodemaven"]["unreachable_accounts"] == 2
    assert cards["kookeey"]["unreachable_accounts"] == 1


def test_through_the_same_door_and_never_twice(env):
    """A sold number is skipped with the door's own reason; a number already being verified is
    not queued a second time — two verifications are two dials through the provider."""
    _stock(env)
    _connect_nodemaven(env)
    with env["sf"]() as session:
        sold = session.scalar(select(Account).where(Account.phone == NM_2))
        sold.availability = Availability.SOLD
        waiting = session.scalar(select(Account).where(Account.phone == NM_1))
        session.add(Task(kind="verify_account", payload={"phone": NM_1}, account_id=waiting.id))
        session.commit()

    with env["sf"]() as session:
        answer = _reverify(session, "nodemaven")
        session.commit()

    assert _queued(env) == [NM_1], "a number was queued twice, or a sold one at all"
    assert answer["queued"] == 0
    reasons = {skip["phone"]: skip["reason"] for skip in answer["skipped"]}
    assert "sold" in reasons[NM_2]
    assert "already" in reasons[NM_1]


def test_a_provider_that_cannot_fill_an_exit_in_is_refused_in_words(env):
    _stock(env)

    with env["sf"]() as session, pytest.raises(ConflictError) as refused:
        _reverify(session, "nodemaven")

    assert refused.value.code == "proxy_provider.not_connected"
    assert refused.value.message == (
        "NodeMaven is not connected here — connect it on Connects → Proxy first, and its "
        "accounts are checked again."
    )
    assert _queued(env) == []


@pytest.mark.parametrize(("code", "kept"), [("no_telegram", True), ("auth_failed", False)])
def test_only_an_identity_the_gateway_took_is_kept(env, monkeypatch, code, kept):
    """An exit that took the login and then carried no Telegram says nothing against the login
    (`bugs.md`, 2026-12-23): refused for it, a good account could not be connected at all."""
    monkeypatch.setattr(
        proxy_provider,
        "try_identity",
        lambda *_a, **_k: ProxyProbe(ok=False, code=code, detail="x"),
    )
    refused = contextlib.nullcontext() if kept else pytest.raises(ValidationError, match="Not conn")
    with env["sf"]() as session:
        with refused:
            proxy_provider.connect(
                session,
                security_name="secName01",
                security_pass="secPass0123",
                developer_id="8851089",
                actor="test",
            )
        assert (session.get(SettingRow, proxy_provider.KEY) is not None) is kept
