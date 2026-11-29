# ruff: noqa: F811 — see the import of `client` below
"""An import puts every account on the proxy account its own file names, and says when that
account cannot carry it.

Asked on 2026-11-09: *"some accounts files are kookey proxy and some are nodemaven and also
nodemaven have both ports, user selected as default kookey proxy then when accounts will be
imports … our system use both proxy accounts based on accounts files … if don't have balance
then also notify to add balance in proxy account"*.

* **A guard.** With kookeey made the default, a folder of kookeey, NodeMaven 1080 and NodeMaven
  8080 pairs imports each on its own provider and port, and NodeMaven's port is its protocol.
  This was already true. The default is an ordering (**D97**) and never outranks a file.
* **The Review says it.** When the folder's exits go through a proxy account with no balance
  left, or close to none, or through one that is not connected here when they need it, the
  preview names the account and how many of the folder's accounts it carries, before a byte is
  copied. A refusal for want of balance otherwise reads as a bad password at the probe.
"""

from __future__ import annotations

import time

import pytest
from sqlalchemy import select
from test_the_registrator_reset_timer_is_read_at_import import (
    _pair,
    _run_import,
    client,  # noqa: F401
)

from app.server.infra.db import session_scope
from app.server.infra.models import Account, Proxy, SettingRow, Task
from app.server.services import importing, provider_accounts, proxy_provider


def _exit(host: str, port: int, user: str, password: str) -> list:
    """A registrator's proxy array: type (2, written on every port), host, port, rdns, login."""
    return [2, host, port, True, user, password]


#: The logins the registrator writes: kookeey's and NodeMaven's password *templates*, resolved at
#: every dial with the identity connected here.
KOOKEEY_EXIT = _exit("gate.kookeey.info", 1000, "8851089-secName01", "KOOKEEY_AUTHPWD-GD-40343079")
NM_USER, NM_TEMPLATE = "rakib_tgsell-country-gd", "NODEMAVEN_PROXYPWD"
NM_1080 = _exit("gate.nodemaven.com", 1080, f"{NM_USER}-sid-0123456789abc", NM_TEMPLATE)
NM_8080 = _exit("gate.nodemaven.com", 8080, f"{NM_USER}-sid-0123456789abd", NM_TEMPLATE)

#: Two balance reads as the providers answer them: NodeMaven overdrawn, kookeey with plenty.
DRY = {"can_dial": False, "reason": "traffic_limit_reached", "traffic": {"left_bytes": -18_671_428}}
PLENTY = {"can_dial": True, "traffic": {"left_bytes": 3_000_000_000}}


@pytest.fixture(autouse=True)
def _forget():
    proxy_provider.reset()
    provider_accounts.reset()
    yield
    proxy_provider.reset()
    provider_accounts.reset()


def _connect(*, kookeey: bool = True, nodemaven: bool = True) -> None:
    """What *Connect* seals on Connects → Proxy, without the round trips it makes to get there."""
    seal = proxy_provider._seal
    nm = proxy_provider.KEY_NODEMAVEN
    with session_scope() as session:
        if kookeey:
            value = {
                "security_name": seal("secName01", "security_name"),
                "security_pass": seal("secPass0123", "security_pass"),
                "developer_id": "8851089",
            }
            session.add(SettingRow(key=proxy_provider.KEY, value=value, updated_by="test"))
        if nodemaven:
            value = {
                "provider": "nodemaven",
                "api_key": seal("an-api-key-of-sixteen", "api_key", column=nm),
                "proxy_username": seal("rakib_tgsell", "proxy_username", column=nm),
                "proxy_password": seal("nmPass123secret", "proxy_password", column=nm),
                "gateway_host": "gate.nodemaven.com",
                "gateway_port": 1080,
                "gateway_scheme": "socks5",
            }
            session.add(SettingRow(key=nm, value=value, updated_by="test"))
        session.flush()
        proxy_provider.load(session)


def _balance(provider: str, **read) -> None:
    """A balance read, kept in memory as the scheduled one keeps it."""
    with provider_accounts._lock:
        provider_accounts._cache[provider] = (time.monotonic(), {"ok": True, **read})


def _folder(tmp_path, *pairs):
    folder = tmp_path / "mixed"
    folder.mkdir()
    for phone, proxy in pairs:
        _pair(folder, phone, proxy=proxy)
    return folder


# --------------------------------------------------------------- each file's own account


def test_with_kookeey_the_default_each_account_keeps_its_own_proxy_account(client, tmp_path):
    _connect()
    with session_scope() as session:
        proxy_provider.set_default(session, "kookeey", actor="owner")
    folder = _folder(
        tmp_path,
        ("14730000301", KOOKEEY_EXIT),
        ("14730000302", NM_1080),
        ("14730000303", NM_8080),
    )

    _run_import(folder)

    with session_scope() as session:
        dials = {
            account.phone: (proxy.host, proxy.port, proxy.kind)
            for account in session.scalars(select(Account))
            if (proxy := session.get(Proxy, account.proxy_id)) is not None
        }
        moves = session.scalars(select(Task).where(Task.kind == "provider_exit_and_verify")).all()
        default = proxy_provider.default_provider(session)
    assert dials == {
        "14730000301": ("gate.kookeey.info", 1000, "socks5"),
        "14730000302": ("gate.nodemaven.com", 1080, "socks5"),
        "14730000303": ("gate.nodemaven.com", 8080, "http"),
    }
    assert moves == [], "the default moved nobody"
    assert default == "kookeey"


# --------------------------------------------------------------- the Review says it


def test_the_review_names_a_proxy_account_with_no_balance(client, tmp_path):
    _connect()
    _balance("nodemaven", **DRY)
    _balance("kookeey", **PLENTY)
    folder = _folder(
        tmp_path,
        ("14730000311", KOOKEEY_EXIT),
        ("14730000312", NM_1080),
        ("14730000313", NM_8080),
    )

    report = importing.preview(folder, check_proxies=False)

    said = [w for w in report.warnings if "NodeMaven" in w]
    assert len(said) == 1, report.warnings
    assert "2 accounts dial through NodeMaven, which has no balance left" in said[0]
    assert "traffic_limit_reached" in said[0] and "add balance" in said[0]
    assert not [w for w in report.warnings if "Kookeey" in w], "kookeey has balance: not news"


def test_the_review_says_a_proxy_account_is_running_low(client, tmp_path):
    _connect()
    _balance("kookeey", can_dial=True, traffic={"left_bytes": 150_000_000})
    folder = _folder(tmp_path, ("14730000321", KOOKEEY_EXIT))

    report = importing.preview(folder, check_proxies=False)

    assert any(
        "1 account dials through Kookeey, which is running low" in w and "150 MB" in w
        for w in report.warnings
    ), report.warnings


def test_the_review_names_a_proxy_account_the_folder_needs_and_is_not_connected(client, tmp_path):
    """NodeMaven's template password is resolved with the account connected here, so a folder of
    such exits needs it connected. An exit carrying its own NodeMaven password does not."""
    _connect(nodemaven=False)
    own_login = [2, "gate.nodemaven.com", 8080, True, "someone-country-gd", "its-own-password"]
    folder = _folder(tmp_path, ("14730000331", NM_1080), ("14730000332", own_login))

    report = importing.preview(folder, check_proxies=False)

    said = [w for w in report.warnings if "NodeMaven" in w]
    assert said == [
        "1 account dials through NodeMaven, which is not connected here — connect it on "
        "Connects → Proxy, or every dial through it is refused."
    ]


def test_a_folder_on_proxy_accounts_with_balance_has_nothing_to_say(client, tmp_path):
    _connect()
    _balance("nodemaven", can_dial=True, traffic={"left_bytes": 5_000_000_000})
    folder = _folder(tmp_path, ("14730000341", KOOKEEY_EXIT), ("14730000342", NM_8080))

    report = importing.preview(folder, check_proxies=False)

    assert not [w for w in report.warnings if "Kookeey" in w or "NodeMaven" in w], report.warnings
