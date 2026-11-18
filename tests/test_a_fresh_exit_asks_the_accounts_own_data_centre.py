# ruff: noqa: F811 — see the imports of `env` below
"""*Fresh exit* asks the exit what the account will ask of it: whether it carries Telegram.

Found on the operator's PC, 2026-11-18 (counts only). Two freshly registered Kookeey accounts
failed every verification with the same miss — *"the connection through its exit
(gate.kookeey.info:1000) was closed as soon as it opened, before Telegram answered"* — while 29
others on the same gateway and the same data centres verified fine. The fault was in those two
exits. ``reproxy_and_verify`` asked each exit first (review **T1**) with ``proxies.probe``, a TCP
connect to ``api.telegram.org:443`` through it: the Bot API's web front, which answered in about
370 ms. So the exit was kept, the account verified through it again, and missed again — and the
hourly ladder would repeat that for fourteen days, then propose the account dead.

The question *T1* asks is "does the exit carry Telegram?", and it is now asked the way the account
uses the exit, without the account's key: one unencrypted ``req_pq_multi`` to the account's own
data centre through the exit (the first step of a sign-in, ``authenticator.do_authentication``),
answered with ``res_pq`` — through the gateway, so the tests use the in-memory one.

* ``res_pq`` comes back → the exit is kept (T1, pinned);
* closed with nothing, a web page, a reset (``[WinError 64]``), refused, timed out → the miss is
  the exit's: fresh sessions are composed and asked the same way, and the first that answers
  takes the account;
* none answers → the account keeps its exit, the trail and the row say what was asked, and the
  attempt count does not move;
* a wait Telegram named asks nothing (T3, pinned);
* the words name the account's own provider — they said *kookeey* for every account.

No network: the gateway is the in-memory one, and the real adapter's connection is a double.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from test_provider_exits import _connect_kookeey, _connect_nodemaven, _probes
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
from test_the_registrator_reset_timer_is_read_at_import import _forge_session

from app.server.config import get_settings
from app.server.infra.db import utcnow
from app.server.infra.models import Account, AuditEvent, Proxy
from app.server.infra.telegram import VerifyOutcome
from app.server.infra.telegram import gateway as port
from app.server.infra.telegram.fake import FakeAccount
from app.server.infra.telegram.gateway import ProxySpec
from app.server.services import proxies as proxy_service
from app.server.services import proxy_provider, reproxy
from app.server.services.proxies import ProxyProbe
from app.server.services.verification import verify_account

A = "5215512340001"
DC = 4

#: A wait Telegram named, and an exit that did not carry the connection.
A_FLOOD_WAIT = {"detail": "A wait of 3600 seconds is required", "retry_after_s": 3600}
A_CLOSED_LINE = {
    "detail": "the connection through its exit (gate.nodemaven.com:8080) was closed as soon as "
    "it opened, before Telegram answered"
}


@pytest.fixture(autouse=True)
def _providers(monkeypatch):
    monkeypatch.delenv("TGSELL_KOOKEEY_MASTER_PASSWORD", raising=False)
    monkeypatch.delenv("TGSELL_KOOKEEY_SECURITY_NAME", raising=False)
    get_settings.cache_clear()
    proxy_provider.reset()
    yield
    proxy_provider.reset()


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    """No exit is dialled for real. The old question — ``proxies.probe``, a TCP connect through
    the exit — meets a socket that cannot connect, so a path that still asks it stays here."""
    import socks

    class _NoSocket:
        def settimeout(self, _seconds) -> None:
            pass

        def set_proxy(self, *_args, **_kwargs) -> None:
            pass

        def connect(self, _target) -> None:
            raise OSError("tests do not dial an exit")

        def close(self) -> None:
            pass

    monkeypatch.setattr(socks, "socksocket", _NoSocket)


def _exit_check():
    """The gateway's answer to *does this exit carry Telegram?* — there was none to give."""
    check = getattr(port, "ExitCheck", None)
    assert check is not None, "nothing can ask an exit whether it carries Telegram"
    return check


def _answered(ms: int = 412):
    return _exit_check()(
        ok=True,
        code="answered",
        dc_id=DC,
        ms=ms,
        detail=f"Telegram's data centre {DC} answered through the exit in {ms} ms",
    )


def _closed(host: str = "gate.nodemaven.com", port_: int = 8080):
    return _exit_check()(
        ok=False,
        code="closed",
        dc_id=DC,
        detail=(
            f"the connection through its exit ({host}:{port_}) was closed as soon as it opened, "
            "before Telegram answered"
        ),
    )


def _script(env, answer) -> list[ProxySpec]:
    """Answer the gateway's exit check with ``answer(proxy)`` — an answer, or an error to raise —
    and keep every exit it was asked about."""
    _exit_check()
    env["gw"].exit_answer = answer
    return env["gw"].exits_checked


def _the_bot_api_answers_everything(monkeypatch) -> list:
    """The old question: a TCP connect to `api.telegram.org`, which reached every exit here."""
    asked: list = []

    def answer(value):
        asked.append(value)
        return ProxyProbe(True, "reachable", "reached Telegram through the exit in 370 ms", 370)

    monkeypatch.setattr(proxy_service, "probe_many", _probes(answer))
    return asked


def _on_a_nodemaven_exit(env) -> int:
    _seed(env, scripts={A: []})
    _connect_nodemaven(env)
    exit_id = _on_nodemaven(env)
    assert exit_id is not None
    return exit_id


async def _miss_once(env, *, detail: str, retry_after_s: int | None = None) -> None:
    """One real verification that did not reach an answer: the account is in a streak."""
    env["gw"].accounts[A] = FakeAccount(
        outcome=VerifyOutcome.UNREACHABLE, detail=detail, retry_after_s=retry_after_s
    )
    report = await verify_account(A, owner="test")
    assert report.outcome == "unreachable"
    env["gw"].accounts[A] = FakeAccount()
    if retry_after_s:
        with env["sf"]() as session:
            account = _account(session)
            account.flood_until = utcnow() - timedelta(seconds=1)  # the wait is over
            session.commit()


def _account(session) -> Account:
    account = session.scalar(select(Account).where(Account.phone == A))
    assert account is not None
    return account


def _exit_of(env) -> tuple[int | None, str | None, str | None]:
    with env["sf"]() as session:
        account = _account(session)
        row = session.get(Proxy, account.proxy_id) if account.proxy_id else None
        return (
            account.proxy_id,
            row.username if row is not None else None,
            row.host if row is not None else None,
        )


def _trail(env, action: str) -> list[dict]:
    with env["sf"]() as session:
        return [
            dict(event.after or {})
            for event in session.scalars(
                select(AuditEvent).where(
                    AuditEvent.entity_type == "account",
                    AuditEvent.entity_id == A,
                    AuditEvent.action == action,
                )
            )
        ]


# ------------------------------------------------------------------ the question T1 asks


async def test_an_exit_the_bot_api_reaches_but_telegram_cannot_is_replaced(env, monkeypatch):
    """The operator's two accounts: the probe reached the web front in 370 ms, the account's own
    data centre was never reached. A fresh session that carries Telegram takes the account."""
    was = _on_a_nodemaven_exit(env)
    _the_bot_api_answers_everything(monkeypatch)
    await _miss_once(env, **A_CLOSED_LINE)
    asked = _script(env, lambda proxy: _closed() if proxy.username == NM_USERNAME else _answered())

    report = await reproxy.reproxy_and_verify(A, owner="test")

    exit_id, username, host = _exit_of(env)
    assert exit_id != was, "an exit that cannot carry Telegram was kept"
    assert host == "gate.nodemaven.com" and "-country-mx-" in (username or "")
    assert report.outcome == "alive", report.detail
    # Asked the way the account uses the exit: its own, then the fresh ones.
    assert asked[0].username == NM_USERNAME
    assert any(proxy.username == username for proxy in asked[1:])
    # …and verified through the one that answered.
    assert env["gw"].opened_through[-1][1].username == username
    (refreshed,) = _trail(env, "account.exit_refreshed")
    assert f"data centre {DC} answered" in refreshed["detail"], refreshed


async def test_an_exit_that_carries_telegram_is_kept(env):
    """T1, pinned: whatever made the last dial miss, an exit that carries Telegram stays."""
    was = _on_a_nodemaven_exit(env)
    await _miss_once(env, detail="Telegram did not answer within 20s after the exit connected")
    asked = _script(env, lambda proxy: _answered())

    report = await reproxy.reproxy_and_verify(A, owner="test")

    assert report.outcome == "alive", report.detail
    assert _exit_of(env)[0] == was, "a working exit was changed"
    assert [proxy.username for proxy in asked] == [NM_USERNAME], "a fresh exit was composed"
    (kept,) = _trail(env, "account.exit_kept")
    assert kept["detail"] == f"Telegram's data centre {DC} answered through the exit in 412 ms"


async def test_a_reset_line_is_the_exits_miss_as_a_closed_one_is(env):
    """`[WinError 64] The specified network name is no longer available` — the connect's
    `OSError | ConnectionError` branch, met by the same account on a fresh Kookeey exit."""
    was = _on_a_nodemaven_exit(env)
    await _miss_once(env, **A_CLOSED_LINE)

    def answer(proxy):
        if proxy.username == NM_USERNAME:
            return OSError(64, "The specified network name is no longer available")
        return _answered()

    _script(env, answer)

    report = await reproxy.reproxy_and_verify(A, owner="test")

    assert report.outcome == "alive", report.detail
    assert _exit_of(env)[0] != was, "a reset exit was kept"


async def test_when_no_fresh_exit_carries_telegram_the_account_keeps_its_own(env):
    """Said with what was asked, and no attempt charged: the provider's miss, not the account's."""
    was = _on_a_nodemaven_exit(env)
    await _miss_once(env, **A_CLOSED_LINE)
    asked = _script(env, lambda proxy: _closed())

    report = await reproxy.reproxy_and_verify(A, owner="test")

    assert report.outcome == "unreachable"
    assert _exit_of(env)[0] == was
    assert len(asked) == 1 + reproxy.DEFAULT_TRIES, [proxy.username for proxy in asked]
    assert f"data centre {DC}" in report.detail, report.detail
    with env["sf"]() as session:
        assert _account(session).unreachable_attempts == 1, "an attempt was charged"
    (failed,) = _trail(env, "account.exit_refresh_failed")
    assert f"data centre {DC}" in failed["detail"]


async def test_a_wait_telegram_named_asks_no_exit_at_all(env):
    """T3, pinned: the exit carried Telegram's own answer, so nothing is asked of it."""
    was = _on_a_nodemaven_exit(env)
    await _miss_once(env, **A_FLOOD_WAIT)
    asked = _script(env, lambda proxy: _closed())

    report = await reproxy.reproxy_and_verify(A, owner="test")

    assert report.outcome == "alive", report.detail
    assert asked == [], "an exit was asked about a miss that was Telegram's"
    assert _exit_of(env)[0] == was


# ------------------------------------------------------------------ the words


async def test_the_words_name_the_accounts_own_provider(env):
    """A NodeMaven account in Iraq read *"the country's kookeey pool may be down"*."""
    _on_a_nodemaven_exit(env)
    await _miss_once(env, **A_CLOSED_LINE)
    _script(env, lambda proxy: _closed())

    report = await reproxy.reproxy_and_verify(A, owner="test")

    assert "NodeMaven" in report.detail, report.detail
    assert "kookeey" not in report.detail.lower(), report.detail


async def test_a_refused_fresh_exit_points_at_its_own_providers_connection(env):
    auth_failed = _exit_check()(
        ok=False, code="auth_failed", dc_id=DC, detail="the exit rejected the credentials"
    )
    _on_a_nodemaven_exit(env)
    await _miss_once(env, **A_CLOSED_LINE)
    _script(env, lambda proxy: auth_failed)

    report = await reproxy.reproxy_and_verify(A, owner="test")

    assert "NodeMaven" in report.detail and "Connects → Proxy" in report.detail, report.detail
    assert "kookeey" not in report.detail.lower(), report.detail


async def test_a_kookeey_account_is_still_rotated_from_its_template(env):
    """A guard for the Kookeey half: the sidecar's template, today's security pass."""
    _seed(env, scripts={A: []})
    _connect_kookeey(env)
    _sidecar(env, A, KOOKEEY_SIDECAR)
    was = _point_at(
        env,
        A,
        kind="socks5",
        host="gate.kookeey.info",
        port=1000,
        username="8851089-oldName",
        password="anOldSecPass-MX-11111111",
    )
    await _miss_once(
        env,
        detail="the connection through its exit (gate.kookeey.info:1000) was closed as soon as "
        "it opened, before Telegram answered",
    )
    asked = _script(
        env,
        lambda proxy: (
            _closed("gate.kookeey.info", 1000)
            if proxy.password == "anOldSecPass-MX-11111111"
            else _answered()
        ),
    )

    report = await reproxy.reproxy_and_verify(A, owner="test")

    assert report.outcome == "alive", report.detail
    assert _exit_of(env)[0] != was
    assert all(proxy.host == "gate.kookeey.info" for proxy in asked)
    assert all(proxy.password.startswith("secPass0123-MX-") for proxy in asked[1:])


# ------------------------------------------------------------------ the real adapter


def _a_session(tmp_path: Path) -> Path:
    path = tmp_path / "account.session"
    _forge_session(path)  # data centre 2, 149.154.167.51:443
    return path


SPEC = ProxySpec(
    kind="socks5",
    host="gate.kookeey.info",
    port=1000,
    username="8851089-secName01",
    password="secPass0123-MX-40343079",
)


async def _ask_the_adapter(tmp_path: Path):
    from app.server.infra.telegram.telethon_gateway import TelethonGateway

    gateway = TelethonGateway()
    assert hasattr(gateway, "exit_carries_telegram"), (
        "nothing can ask an exit whether it carries Telegram"
    )
    return await gateway.exit_carries_telegram(_a_session(tmp_path), SPEC, timeout_s=2)


async def test_the_adapter_asks_the_accounts_own_data_centre_through_the_exit(
    tmp_path: Path, monkeypatch
):
    """`req_pq_multi` → `res_pq`, plain, to the address and data centre in the account's own
    session, through the exit as the dial would speak to it."""
    from telethon.network import connection as connections
    from telethon.network.mtprotoplainsender import MTProtoPlainSender
    from telethon.tl.functions import ReqPqMultiRequest
    from telethon.tl.types import ResPQ

    opened: list[tuple] = []
    asked: list = []

    async def connect(self, timeout=None, ssl=None):
        opened.append((self._ip, self._port, self._dc_id, self._proxy))

    async def send(self, request):
        asked.append(request)
        return ResPQ(
            nonce=request.nonce, server_nonce=7, pq=b"\x17\xed", server_public_key_fingerprints=[]
        )

    monkeypatch.setattr(connections.ConnectionTcpFull, "connect", connect)
    monkeypatch.setattr(MTProtoPlainSender, "send", send)

    answer = await _ask_the_adapter(tmp_path)

    assert opened == [
        (
            "149.154.167.51",
            443,
            2,
            (2, "gate.kookeey.info", 1000, True, "8851089-secName01", "secPass0123-MX-40343079"),
        )
    ]
    assert len(asked) == 1 and isinstance(asked[0], ReqPqMultiRequest)
    assert (answer.ok, answer.dc_id) == (True, 2)
    assert answer.detail.startswith("Telegram's data centre 2 answered through the exit in ")


@pytest.mark.parametrize(
    ("failure", "words"),
    [
        (asyncio.IncompleteReadError(b"", 8), "closed as soon as it opened"),
        (OSError(64, "The specified network name is no longer available"), "network name"),
        (ConnectionResetError(10054, "An existing connection was forcibly closed"), "forcibly"),
        (TimeoutError(), "did not answer"),
    ],
    ids=["closed", "winerror-64", "reset", "timed-out"],
)
async def test_the_adapter_says_each_miss_is_the_exits(tmp_path: Path, monkeypatch, failure, words):
    from telethon.network import connection as connections

    async def connect(self, timeout=None, ssl=None):
        raise failure

    monkeypatch.setattr(connections.ConnectionTcpFull, "connect", connect)

    answer = await _ask_the_adapter(tmp_path)

    assert answer.ok is False
    assert answer.exits_miss is True, answer
    assert words in answer.detail, answer.detail
