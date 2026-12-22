# ruff: noqa: F811 — see the import of `env` below
"""A NodeMaven account goes through either of its gateways, and nobody has to pick one.

NodeMaven takes the same login on two doors into one pool: SOCKS5 on 1080 and HTTP on 8080
(docs/nodemaven/DYNAMIC_PROXY.md). The exit's country and its sticky IP are in the username,
so the door decides nothing except whether this machine's network lets the dial through. The
connect dialog still made the operator choose one — *"why … our system must be capable both
ports"* (2026-11-09) — and that choice then decided the connect test, the card's *Check
gateway* and every exit the app composes from the account.

What is held here:

* the dialog asks for no protocol, and the API ignores one sent by an older client;
* the connect test dials both doors at once and says what each answered;
* connecting uses SOCKS5 when it answers and HTTP when only HTTP answers;
* *Check gateway* moves to the door that answers and remembers the change;
* if every fresh exit in a move fails because its door is shut, the move tries the other door once;
* a guard: an imported account was never part of the choice. Each is dialled by its own
  exit's port (``domain/proxy_kind.py``), including in a folder that carries both ports.

No network: the probe is stubbed, and Telegram is the in-memory one.
"""

from __future__ import annotations

import json
import re
import threading
import urllib.request
from pathlib import Path

import pytest
from sqlalchemy import select

# The end-to-end rig and the provider-exit helpers, reused — imported as the top-level modules
# pytest loads them as, never via `tests.…`. `env` is a fixture (F811).
from test_provider_exits import A, _connect_nodemaven, _probes, _put_on
from test_run_offers_end_to_end import (
    _seed,
    env,  # noqa: F401
)

from app.server.api.schemas import NodeMavenIn
from app.server.domain.sidecar import parse_sidecar
from app.server.domain.telegram_hello import DataCentre
from app.server.infra.models import Account, Proxy, SettingRow
from app.server.infra.telegram.gateway import ProxySpec
from app.server.infra.telegram.telethon_gateway import _proxy_tuple
from app.server.infra.vault import Vault
from app.server.services import provider_accounts, provider_exits, proxy_provider
from app.server.services import proxies as proxy_service
from app.server.services.proxies import ProxyProbe

WEB = Path(__file__).resolve().parents[1] / "app" / "web" / "src"
NM_HOST = "gate.nodemaven.com"

SHUT = ProxyProbe(False, "unreachable", "could not reach the exit: connection refused")
REFUSED = ProxyProbe(False, "auth_failed", "the exit rejected the credentials: 407")
#: The door is open and took the login; the address behind it did not carry Telegram.
NO_TELEGRAM = ProxyProbe(False, "no_telegram", "it closed the connection")


def _ok(ms: int) -> ProxyProbe:
    return ProxyProbe(True, "reachable", f"reached Telegram through the exit in {ms} ms", ms)


@pytest.fixture(autouse=True)
def _forget():
    proxy_provider.reset()
    provider_accounts.reset()
    yield
    proxy_provider.reset()
    provider_accounts.reset()


class _Answer:
    def __init__(self, body: dict) -> None:
        self.body = json.dumps(body).encode()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self) -> bytes:
        return self.body


def _nodemaven_api(monkeypatch) -> None:
    """The account API: a good key, traffic allowed, and the gateway login on /users/me."""

    def urlopen(request, timeout=None):
        if request.full_url.endswith("/users/me"):
            return _Answer({"proxy_username": "operator_user", "proxy_password": "gateway-pass"})
        return _Answer(
            {"traffic_allowed": True, "reason": "ok", "balance": {"traffic_remaining": 10**9}}
        )

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)


def _doors(monkeypatch, socks5: ProxyProbe, http: ProxyProbe) -> list[tuple]:
    """One exit dial answers ``socks5`` on 1080 and ``http`` on 8080; returns what was dialled."""
    dialled: list[tuple] = []

    def probe(value, timeout_s=None):
        dialled.append((value.kind, value.port, value.username))
        return socks5 if value.port == 1080 else http

    monkeypatch.setattr(proxy_service, "probe", probe)
    return dialled


# --------------------------------------------------------------- nobody picks a door


def test_the_connect_dialog_asks_no_protocol_and_the_api_takes_none():
    modal = (WEB / "features" / "profile" / "ProxyModals.tsx").read_text(encoding="utf-8")
    for gone in ("SOCKS5 · 1080", "HTTP · 8080", "gateway_scheme", "gateway_port", "nmScheme"):
        assert gone not in modal, gone
    client = (WEB / "api" / "client.ts").read_text(encoding="utf-8")
    body = re.search(r"export type NodeMavenInput = \{(.*?)\};", client, re.S)
    assert body is not None
    assert "gateway_scheme" not in body.group(1) and "gateway_port" not in body.group(1)

    # An older client that still sends a choice is not refused — and is not obeyed either.
    sent = NodeMavenIn.model_validate(
        {"api_key": "an-api-key", "gateway_port": 8080, "gateway_scheme": "http"}
    ).model_dump()
    assert "gateway_scheme" not in sent and "gateway_port" not in sent


# --------------------------------------------------------------- the connect test


def test_the_connect_test_dials_both_doors_and_says_what_each_answered(monkeypatch):
    _nodemaven_api(monkeypatch)
    dialled = _doors(monkeypatch, _ok(382), _ok(410))

    result = proxy_provider.try_nodemaven(None, api_key="nm-key")

    assert sorted((kind, port) for kind, port, _user in dialled) == [
        ("http", 8080),
        ("socks5", 1080),
    ]
    assert {user for *_rest, user in dialled} == {"operator_user-country-any"}
    assert result.ok is True and result.code == "reachable"
    assert result.ms == 382, "the door that will be used — the dialog prints it (it read 0 ms)"
    assert "SOCKS5 1080 answered in 382 ms" in result.detail
    assert "HTTP 8080 answered in 410 ms" in result.detail


def test_one_door_answering_is_enough_and_the_other_is_named(monkeypatch):
    _nodemaven_api(monkeypatch)
    _doors(monkeypatch, SHUT, _ok(410))

    result = proxy_provider.try_nodemaven(None, api_key="nm-key")

    assert result.ok is True and result.code == "reachable" and result.ms == 410
    assert "HTTP 8080 answered in 410 ms" in result.detail
    assert "SOCKS5 1080: could not reach the exit" in result.detail


def test_neither_door_answering_is_said_and_the_key_may_still_connect(monkeypatch):
    _nodemaven_api(monkeypatch)
    _doors(monkeypatch, SHUT, ProxyProbe(False, "unreachable", "timed out"))

    result = proxy_provider.try_nodemaven(None, api_key="nm-key")

    assert result.ok is True and result.code == "api_only"
    assert "the gateway did not answer" in result.detail
    assert "SOCKS5 1080: could not reach the exit" in result.detail
    assert "HTTP 8080: timed out" in result.detail


def test_a_password_the_gateway_refuses_is_said_as_such(monkeypatch):
    _nodemaven_api(monkeypatch)
    _doors(monkeypatch, REFUSED, REFUSED)

    result = proxy_provider.try_nodemaven(None, api_key="nm-key")

    assert result.ok is False and result.code == "auth_failed"
    assert "rejected the proxy password" in result.detail


# --------------------------------------------------------------- connecting


@pytest.mark.parametrize(
    ("socks5", "http", "door"),
    [
        (_ok(382), _ok(410), ("socks5", 1080)),
        (SHUT, _ok(410), ("http", 8080)),
        (SHUT, SHUT, ("socks5", 1080)),
    ],
    ids=["both-answer", "only-http", "neither"],
)
def test_connecting_keeps_the_door_that_answers(env, monkeypatch, socks5, http, door):
    _nodemaven_api(monkeypatch)
    _doors(monkeypatch, socks5, http)

    with env["sf"]() as session:
        state = proxy_provider.connect_nodemaven(session, api_key="nm-key", actor="test")
        session.commit()
        stored = session.get(SettingRow, proxy_provider.KEY_NODEMAVEN).value

    assert (stored["gateway_scheme"], stored["gateway_port"]) == door
    assert {key: entry["ok"] for key, entry in stored["gateways"].items()} == {
        "socks5": socks5.ok,
        "http": http.ok,
    }
    assert proxy_provider.nodemaven_gateway() == (NM_HOST, door[1], door[0])
    assert provider_exits._gateway("nodemaven") == (NM_HOST, door[1], door[0]), "exits follow"
    card = next(p for p in state["providers"] if p["id"] == "nodemaven")
    assert card["gateway_scheme"] == door[0]
    assert card["gateways"]["http"]["ok"] is http.ok


# --------------------------------------------------------------- the card's check


def test_check_gateway_moves_to_the_door_that_answers_and_remembers_it(env, monkeypatch):
    _connect_nodemaven(env, port=1080, scheme="socks5")
    _doors(monkeypatch, SHUT, _ok(410))

    with env["sf"]() as session:
        result = provider_accounts.check_gateway(session, "nodemaven")
        session.commit()

    assert result["ok"] is True and result["ms"] == 410
    assert "HTTP 8080 answered in 410 ms" in result["detail"]
    assert "SOCKS5 1080: could not reach the exit" in result["detail"]
    assert proxy_provider.nodemaven_gateway() == (NM_HOST, 8080, "http")
    with env["sf"]() as session:
        stored = session.get(SettingRow, proxy_provider.KEY_NODEMAVEN).value
    assert (stored["gateway_scheme"], stored["gateway_port"]) == ("http", 8080)
    assert stored["gateways"]["socks5"]["ok"] is False


def test_check_gateway_keeps_the_door_in_use_while_it_answers(env, monkeypatch):
    """Both answering is no reason to move: the door in use stays, so nothing flaps."""
    _connect_nodemaven(env, port=8080, scheme="http")
    _doors(monkeypatch, _ok(380), _ok(410))

    with env["sf"]() as session:
        result = provider_accounts.check_gateway(session, "nodemaven")
        session.commit()

    assert result["ok"] is True and result["ms"] == 410, "the door in use is the one reported"
    assert proxy_provider.nodemaven_gateway() == (NM_HOST, 8080, "http")


def test_an_address_that_does_not_carry_telegram_is_no_reason_to_change_doors(env, monkeypatch):
    """Both doors lead to one pool. The door answered; the next address behind it may carry it."""
    _connect_nodemaven(env, port=1080, scheme="socks5")
    _doors(monkeypatch, NO_TELEGRAM, _ok(400))

    dials = proxy_provider.dial_nodemaven_doors("u", "p")
    with env["sf"]() as session:
        assert proxy_provider.remember_nodemaven_doors(session, dials) == ("socks5", 1080)


def test_a_door_that_took_the_login_is_not_said_to_be_shut(monkeypatch):
    _nodemaven_api(monkeypatch)
    _doors(monkeypatch, NO_TELEGRAM, SHUT)

    result = proxy_provider.try_nodemaven(None, api_key="nm-key")

    assert result.ok and result.code == "reachable", result.detail
    assert "did not answer: " not in result.detail
    assert "SOCKS5 1080: it closed the connection" in result.detail


def test_a_disconnect_while_the_doors_are_dialled_is_said_not_a_500(env, monkeypatch):
    """*Check gateway* dials for up to 8 s per door; a *Disconnect* can land in between.

    Seen on 2026-11-22 16:22 UTC: the disconnect deleted the settings row, then the check's
    write of what the doors answered matched no row and the route answered 500
    (``StaleDataError``). The check now says the account is no longer connected, and the
    disconnect stands: nothing is written back.
    """
    _connect_nodemaven(env, port=1080, scheme="socks5")

    disconnected = threading.Event()

    def probe(value, timeout_s=None):
        if not disconnected.is_set():  # the two doors are dialled together; one disconnect
            disconnected.set()
            with env["sf"]() as other:
                proxy_provider.disconnect_nodemaven(other, actor="someone else")
                other.commit()
        return _ok(400)

    monkeypatch.setattr(proxy_service, "probe", probe)

    with env["sf"]() as session:
        # The request has read the row already and still holds it, as the one on 22 Nov did.
        held = session.get(SettingRow, proxy_provider.KEY_NODEMAVEN)
        assert held is not None
        result = provider_accounts.check_gateway(session, "nodemaven")
        session.commit()

    assert result["ok"] is False and result["code"] == "not_connected"
    with env["sf"]() as session:
        assert session.get(SettingRow, proxy_provider.KEY_NODEMAVEN) is None


# --------------------------------------------------------------- moving an account


@pytest.mark.asyncio
async def test_a_move_whose_door_is_shut_goes_through_the_other_door(env, monkeypatch):
    _seed(env, scripts={A: []})
    _connect_nodemaven(env, port=1080, scheme="socks5")
    _put_on(env, A, "gate.kookeey.info")
    monkeypatch.setattr(
        proxy_service, "probe_many", _probes(lambda value: _ok(400) if value.port == 8080 else SHUT)
    )

    report = await provider_exits.move_and_verify(A, "nodemaven", owner="test")

    assert report.outcome == "alive", report.detail
    with env["sf"]() as session:
        account = session.scalar(select(Account).where(Account.phone == A))
        row = session.get(Proxy, account.proxy_id)
        assert (row.host, row.port, row.kind) == (NM_HOST, 8080, "http")
        assert "-country-mx-" in row.username, "still its own country, still its own session"
    assert proxy_provider.nodemaven_gateway() == (NM_HOST, 8080, "http"), "and remembered"


@pytest.mark.asyncio
async def test_a_move_through_an_open_door_to_a_dry_country_does_not_try_again(env, monkeypatch):
    """The other door leads to the same pool. When the door answers and the country's exits do
    not, a second round would only repeat the same misses."""
    _seed(env, scripts={A: []})
    _connect_nodemaven(env, port=1080, scheme="socks5")
    _put_on(env, A, "gate.kookeey.info")
    rounds: list[int] = []

    def answer(value):
        if "-country-any" in (value.username or ""):
            return _ok(380)  # the doors themselves answer
        return ProxyProbe(False, "unreachable", "did not answer")

    def probe_many(values, **kwargs):
        rounds.append(len([v for v in values if v is not None]))
        return _probes(answer)(values)

    monkeypatch.setattr(proxy_service, "probe_many", probe_many)

    report = await provider_exits.move_and_verify(A, "nodemaven", owner="test")

    assert report.outcome == "unreachable"
    assert rounds == [provider_exits.DEFAULT_TRIES, 2], "one round of exits, one look at the doors"
    assert proxy_provider.nodemaven_gateway() == (NM_HOST, 1080, "socks5")


@pytest.mark.asyncio
async def test_a_move_asks_the_accounts_own_data_centre_in_both_rounds(env, monkeypatch):
    """An exit that carries another data centre says nothing about this account's: an Iraqi number
    was put by hand on an exit that reset every connection (``bugs.md``, 2026-11-18)."""
    _seed(env, scripts={A: []})
    _connect_nodemaven(env, port=1080, scheme="socks5")
    _put_on(env, A, "gate.kookeey.info")
    home = DataCentre(5, "91.108.56.130")
    its_file = Vault().session_path(A)
    monkeypatch.setattr(
        proxy_service, "data_centre", lambda path: home if path == its_file else None
    )
    asked: list[tuple[int, set[DataCentre | None]]] = []

    def probe_many(values, *, centres=None, **_kwargs):
        if not any("-country-any" in value.username for value in values):  # not the doors
            named = {(centres or {}).get(value.identity) for value in values}
            asked.append((values[0].port, named))
        return _probes(lambda value: _ok(400) if value.port == 8080 else SHUT)(values)

    monkeypatch.setattr(proxy_service, "probe_many", probe_many)

    report = await provider_exits.move_and_verify(A, "nodemaven", owner="test")

    assert report.outcome == "alive", report.detail
    assert asked == [(1080, {home}), (8080, {home})]


# --------------------------------------------------------------- imports (a guard)


#: The login a registrator writes into a NodeMaven sidecar: its own country and sticky session,
#: and the password *template* the dial resolves.
_SIDECAR_LOGIN = ["u-country-mx-sid-0123456789abc", "NODEMAVEN_PROXYPWD"]


@pytest.mark.parametrize(
    ("proxy", "kind", "dial_type"),
    [
        ([2, NM_HOST, 1080, True, *_SIDECAR_LOGIN], "socks5", 2),
        ([2, NM_HOST, 8080, True, *_SIDECAR_LOGIN], "http", 3),
        ({"proxy_type": "socks5", "addr": NM_HOST, "port": 8080, "username": "u"}, "http", 3),
        ({"proxy_type": "http", "addr": NM_HOST, "port": 1080, "username": "u"}, "socks5", 2),
    ],
    ids=["1080", "8080-labelled-socks5", "dict-8080", "dict-1080"],
)
def test_an_import_holding_both_nodemaven_ports_dials_each_by_its_own(proxy, kind, dial_type):
    """Already true, and kept that way: registrators write ``proxy_type: 2`` on 8080 regardless,
    so for NodeMaven the port is the protocol — at the parse, the probe and the dial alike."""
    parsed = parse_sidecar({"phone": "+5215512340001", "proxy": proxy}).proxy

    assert parsed is not None and parsed.kind == kind
    assert proxy_service.normalize_proxy_kind(parsed.kind, parsed.host, parsed.port) == kind
    spec = ProxySpec(
        kind=parsed.kind,
        host=parsed.host,
        port=parsed.port,
        username=parsed.username,
        password=parsed.password,
    )
    assert _proxy_tuple(spec)[0] == dial_type
