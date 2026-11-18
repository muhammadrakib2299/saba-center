# ruff: noqa: F811 — see the imports of `env` and `echo_target` below
"""TG Lab's Telegram, *Fresh exit* and every dial leave through **one** exit: the account's own,
as it is now (`docs/TODO.md`, the TG Lab review, T1).

The exit bridge read the account's exit from its sidecar — the file the registrator wrote at
import — while every dial reads the account's row (`account.proxy_id`). The two part the moment
anything changes the exit: *Fresh exit*, *Change proxy*, a move to NodeMaven. From then on the GUI
Telegram left through the old exit (dead, often) while TG Lab's own *Live OTP* read the code
through the new one — one sign-in, two IPs.

*Fresh exit* (`reproxy`) had the same root: it composed the fresh sessions from the sidecar, so an
account moved to NodeMaven was rotated from its old kookeey template — straight back onto
kookeey, by the hourly unreachable ladder, with nobody asking. And an account the operator had put
on a saved exit of their own was moved off it the same way.

Now the row is the exit, everywhere. The sidecar's template is still what a kookeey rotation is
composed from while the account is on the provider it was imported with: it resolves with today's
provider password, where a row a past rotation wrote keeps the password of its day.

No network: the upstream and the probe are seams, and Telegram is the in-memory one.
"""

from __future__ import annotations

import json
import socket

import pytest
from sqlalchemy import select
from test_exit_bridge import _socks5_fetch, echo_target  # noqa: F401
from test_provider_exits import NM_PASS, _connect_kookeey, _connect_nodemaven
from test_run_offers_end_to_end import (
    _seed,
    env,  # noqa: F401
)

from app.server.domain.errors import ConflictError
from app.server.infra.models import Account, Proxy
from app.server.infra.secrets import secret_box
from app.server.infra.telegram.gateway import ExitCheck
from app.server.services import exit_bridge, proxy_provider, reproxy
from app.server.services import proxies as proxy_service
from app.server.services.verification import build_credential

A = "5215512340001"

#: What the registrator wrote: a kookeey exit in the account's own country, as a template.
KOOKEEY_SIDECAR = [
    2,
    "gate.kookeey.info",
    1000,
    True,
    "8851089-oldName",
    "KOOKEEY_AUTHPWD-MX-40343079",
]

NM_USERNAME = "rakib_tgsell-country-mx-sid-0123456789abc-filter-medium"


@pytest.fixture(autouse=True)
def _forget_providers():
    proxy_provider.reset()
    yield
    proxy_provider.reset()
    exit_bridge.stop_all()


def _sidecar(env, phone: str, proxy: list | None) -> None:
    data: dict = {"phone": phone}
    if proxy is not None:
        data["proxy"] = proxy
    (env["vault"].account_dir(phone) / "sidecar.json").write_text(json.dumps(data), "utf-8")


def _point_at(env, phone: str, **row) -> int | None:
    """Put the account on a new exit row — what *Change proxy*, *Fresh exit* or a move write —
    or on none at all (``host=None``)."""
    with env["sf"]() as session:
        account = session.scalar(select(Account).where(Account.phone == phone))
        if row.get("host") is None:
            account.proxy_id = None
            session.commit()
            return None
        password = row.pop("password", None)
        proxy = Proxy(health="ok", **row)
        if password is not None:
            proxy.password_enc = secret_box.encrypt(
                password, table="proxies", column="password", row=f"{row['host']}:{row['port']}"
            )
        session.add(proxy)
        session.flush()
        account.proxy_id = proxy.id
        session.commit()
        return proxy.id


def _on_nodemaven(env, phone: str = A) -> int | None:
    return _point_at(
        env,
        phone,
        kind="http",
        host="gate.nodemaven.com",
        port=8080,
        username=NM_USERNAME,
        password="NODEMAVEN_PROXYPWD",
    )


def _upstream_recorder(monkeypatch) -> list:
    """Stand in for the exit: connect straight to the target, and remember which exit was asked."""
    asked: list = []

    async def through(exit_value, host, port):
        asked.append(exit_value)
        return socket.create_connection((host, port))

    monkeypatch.setattr(exit_bridge, "_open_upstream", through)
    return asked


# ------------------------------------------------------------------------- the bridge


def test_the_bridge_leaves_through_the_exit_the_account_is_on_now(env, monkeypatch, echo_target):
    _seed(env, scripts={A: []})
    _connect_nodemaven(env)
    _sidecar(env, A, KOOKEEY_SIDECAR)  # the import's exit, since replaced
    _on_nodemaven(env)
    asked = _upstream_recorder(monkeypatch)

    packet = exit_bridge.start_bridge(A)
    echoed = _socks5_fetch("127.0.0.1", int(packet["port"]), "127.0.0.1", echo_target, b"hi")

    assert echoed == b"hi"
    (used,) = asked
    assert (used.kind, used.host, used.port) == ("http", "gate.nodemaven.com", 8080)
    assert used.username == NM_USERNAME
    assert used.password == NM_PASS, "the template resolved, exactly as a dial resolves it"
    assert packet["exit_kind"] == "http"


def test_the_bridge_and_a_dial_resolve_the_same_exit(env):
    """One resolution, not two that agree today: the bridge asks the function the dialer asks."""
    _seed(env, scripts={A: []})
    _connect_nodemaven(env)
    _sidecar(env, A, KOOKEEY_SIDECAR)
    _on_nodemaven(env)

    with env["sf"]() as session:
        account = session.scalar(select(Account).where(Account.phone == A))
        dialled = build_credential(session, account).proxy
    bridged = exit_bridge._exit_for(A)

    assert (bridged.kind, bridged.host, bridged.port, bridged.username, bridged.password) == (
        dialled.kind,
        dialled.host,
        dialled.port,
        dialled.username,
        dialled.password,
    )


def test_an_account_with_no_exit_now_is_refused_whatever_its_file_says(env):
    """The dial refuses an account whose exit was cleared, so the GUI must too — the sidecar's
    old exit is not a fallback, it is the exit somebody took away."""
    _seed(env, scripts={A: []})
    _sidecar(env, A, KOOKEEY_SIDECAR)
    _point_at(env, A, host=None)

    with pytest.raises(ConflictError) as refused:
        exit_bridge.start_bridge(A)
    assert refused.value.code == "tglab.no_exit"


def test_a_running_bridge_follows_a_new_exit_on_the_same_port(env, monkeypatch, echo_target):
    """Telegram keeps the proxy it was given — this port. An exit changed while it runs (a Fresh
    exit from Inventory, say) is picked up by the next open without moving the port under it."""
    _seed(env, scripts={A: []})
    _connect_nodemaven(env)
    asked = _upstream_recorder(monkeypatch)

    first = exit_bridge.start_bridge(A)  # the rig's own socks5 exit
    _on_nodemaven(env)
    again = exit_bridge.start_bridge(A)
    _socks5_fetch("127.0.0.1", int(again["port"]), "127.0.0.1", echo_target, b"x")

    assert again["port"] == first["port"]
    assert asked[-1].host == "gate.nodemaven.com"


# ------------------------------------------------------------------------- Fresh exit


@pytest.mark.asyncio
async def test_a_fresh_exit_for_an_account_moved_to_nodemaven_stays_on_nodemaven(env, monkeypatch):
    _seed(env, scripts={A: []})
    _connect_nodemaven(env)
    _connect_kookeey(env)  # connected too, so composing from the old template *would* work
    _sidecar(env, A, KOOKEEY_SIDECAR)
    was = _on_nodemaven(env)

    def answer(proxy):
        # The exit it is on has stopped carrying Telegram — the only reason a fresh one is
        # composed (review T1, 2026-11-11). Until then this scripted *every* exit as reachable,
        # and the test passed because the current one was never asked. Asked through the
        # gateway's exit check since 2026-11-18, not a TCP probe.
        if proxy.username == NM_USERNAME:
            return ExitCheck(False, "closed", "the exit did not carry Telegram", dc_id=2)
        return ExitCheck(True, "answered", "data centre 2 answered in 300 ms", dc_id=2, ms=300)

    env["gw"].exit_answer = answer
    probed = env["gw"].exits_checked

    report = await reproxy.reproxy_and_verify(A, owner="test")

    assert report.outcome == "alive", report.detail
    assert probed and {value.host for value in probed} == {"gate.nodemaven.com"}
    with env["sf"]() as session:
        account = session.scalar(select(Account).where(Account.phone == A))
        row = session.get(Proxy, account.proxy_id)
    assert row.id != was and row.host == "gate.nodemaven.com"
    assert "-country-mx-" in row.username and "-sid-0123456789abc-" not in row.username


@pytest.mark.asyncio
async def test_a_fresh_exit_never_moves_an_account_off_an_exit_chosen_by_hand(env, monkeypatch):
    """Not a rotating provider, so nothing to compose: it is a re-verify, as the module says."""
    _seed(env, scripts={A: []})
    _connect_kookeey(env)
    _sidecar(env, A, KOOKEEY_SIDECAR)
    mine = _point_at(env, A, kind="socks5", host="203.0.113.7", port=1080)

    def no_probe(*_args, **_kwargs):
        pytest.fail("a fresh exit was composed for an account on a hand-picked exit")

    monkeypatch.setattr(proxy_service, "probe_many", no_probe)
    env["gw"].exit_answer = no_probe

    report = await reproxy.reproxy_and_verify(A, owner="test")

    assert report.outcome == "alive", report.detail
    with env["sf"]() as session:
        account = session.scalar(select(Account).where(Account.phone == A))
        assert account.proxy_id == mine


@pytest.mark.asyncio
async def test_an_account_still_on_its_imported_kookeey_exit_rotates_from_the_template(
    env, monkeypatch
):
    """Unchanged, and on purpose: the sidecar's template resolves with today's kookeey password."""
    _seed(env, scripts={A: []})
    _connect_kookeey(env)
    _sidecar(env, A, KOOKEEY_SIDECAR)
    _point_at(
        env,
        A,
        kind="socks5",
        host="gate.kookeey.info",
        port=1000,
        username="8851089-oldName",
        # A row an earlier rotation wrote: the security password of *its* day, resolved.
        password="anOldSecPass-MX-11111111",
    )
    probed: list = []

    def answer(proxy):
        # The row an earlier rotation wrote carries the security password of its day, and
        # kookeey no longer takes it: that is why this account needs a fresh exit at all
        # (review T1, 2026-11-11 — the exit it is on is asked first now).
        if proxy.password == "anOldSecPass-MX-11111111":
            return ExitCheck(False, "auth_failed", "the exit refused the credentials", dc_id=2)
        probed.append(proxy)
        return ExitCheck(True, "answered", "data centre 2 answered in 300 ms", dc_id=2, ms=300)

    env["gw"].exit_answer = answer

    report = await reproxy.reproxy_and_verify(A, owner="test")

    assert report.outcome == "alive", report.detail
    assert probed and all(value.host == "gate.kookeey.info" for value in probed)
    assert all(value.password.startswith("secPass0123-MX-") for value in probed), [
        value.password for value in probed
    ]
