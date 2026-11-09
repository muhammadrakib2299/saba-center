"""A connected proxy account shows what it has left — read from the provider, never invented.

Asked on 2026-11-09: the Connects → Proxy card should show each account's current balance, in
GB or MB or money. ``services/provider_accounts`` reads NodeMaven's ``/account/`` with the sealed
API key and kookeey's developer API (``/package``, ``/info``) signed with the sealed developer
token. Nothing touches the network here: ``_get_json`` is the one seam, and every test says what
the provider answered.
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request

import pytest
from fastapi.testclient import TestClient

from app.server.main import create_app
from app.server.services import provider_accounts, proxies, proxy_provider
from app.server.services.proxies import ProxyProbe


@pytest.fixture(autouse=True)
def _fresh():
    provider_accounts.reset()
    yield
    provider_accounts.reset()


def _envelope(data: dict, code: int = 0, msg: str = "操作成功") -> dict:
    return {"success": code == 0, "data": data, "msg": msg, "code": code}


# --------------------------------------------------------------------------- kookeey


def test_kookeey_signs_the_way_its_documentation_does() -> None:
    # The documentation's own sample: key 1234567ABCDEFG over "g=433&ts=1609430400".
    assert (
        provider_accounts.sign("1234567ABCDEFG", "g=433&ts=1609430400")
        == "ZDQyNmExY2FiOWZhNDdiMjAzNTYyYmFhZDZmMWIyNzM4N2FjM2JmMA=="
    )


def test_kookeey_reads_traffic_funds_and_plan(monkeypatch) -> None:
    asked: list[str] = []

    def answer(url, headers=None):
        asked.append(url)
        if "/package?" in url:
            return 200, _envelope(
                {
                    "package": {"id": 1, "name": "Starter", "traffic": 2},
                    "traffic_left": 1.58,
                    "traffic_total": 2,
                    "expire_time": 4102444800,  # 2100-01-01
                }
            )
        return 200, _envelope({"balance": 176, "uncount": 10})

    monkeypatch.setattr(provider_accounts, "_get_json", answer)
    read = provider_accounts.kookeey_account("8851089", "secret-token-value")

    assert read["ok"] is True
    assert read["traffic"]["left_bytes"] == 1_580_000_000
    assert read["traffic"]["total_bytes"] == 2_000_000_000
    assert read["funds"] == {"cents": 176, "currency": "CNY", "unbilled_cents": 10}
    assert read["plan"]["name"] == "Starter"
    assert read["plan"]["valid_until"].startswith("2100-01-01")
    assert read["can_dial"] is True and read["reason"] is None

    # Signed as documented: the parameters in URL order with ts last, then accessid and the
    # signature over exactly that string.
    package_url = next(url for url in asked if "/package?" in url)
    query = package_url.split("?", 1)[1]
    signed, _, _rest = query.partition("&accessid=")
    assert signed.startswith("u=8851089&t=2&ts=")
    fields = dict(urllib.parse.parse_qsl(query))
    assert fields["accessid"] == "8851089"
    assert fields["signature"] == provider_accounts.sign("secret-token-value", signed)
    assert "secret-token-value" not in package_url, "the token signs; it never travels"


def test_kookeey_tries_the_next_base_and_remembers_the_one_that_answered(monkeypatch) -> None:
    asked: list[str] = []

    def answer(url, headers=None):
        asked.append(url)
        if url.startswith(provider_accounts.KOOKEEY_BASES[0]):
            return 404, None  # an HTML page, not kookeey's envelope
        return 200, _envelope({"balance": 5, "uncount": 0, "traffic_left": 1})

    monkeypatch.setattr(provider_accounts, "_get_json", answer)
    provider_accounts.kookeey_account("8851089", "token")
    second = provider_accounts.KOOKEEY_BASES[1]
    assert asked[0].startswith(provider_accounts.KOOKEEY_BASES[0])
    assert asked[1].startswith(second)
    assert all(url.startswith(second) for url in asked[2:]), "the base that answered is kept"


def test_a_kookeey_refusal_is_said_with_its_own_code(monkeypatch) -> None:
    monkeypatch.setattr(
        provider_accounts,
        "_get_json",
        lambda url, headers=None: (
            200,
            _envelope({}, code=10059, msg="Signature error or timeout"),
        ),
    )
    read = provider_accounts.kookeey_account("8851089", "token")
    assert read["ok"] is False
    assert read["error"] == "kookeey answered 10059: Signature error or timeout"


def test_kookeey_without_a_developer_token_asks_for_one() -> None:
    read = provider_accounts.kookeey_account("8851089", None)
    assert read["ok"] is False and read["needs"] == "developer_token"


def test_kookeey_with_no_traffic_left_cannot_dial(monkeypatch) -> None:
    def answer(url, headers=None):
        if "/package?" in url:
            return 200, _envelope(
                {"traffic_left": 0, "traffic_total": 1, "expire_time": 4102444800}
            )
        return 200, _envelope({"balance": 0})

    monkeypatch.setattr(provider_accounts, "_get_json", answer)
    read = provider_accounts.kookeey_account("8851089", "token")
    assert read["can_dial"] is False
    assert read["reason"] == "No residential traffic left"


# --------------------------------------------------------------------------- NodeMaven


def test_nodemaven_reads_traffic_and_plan(monkeypatch) -> None:
    seen: dict = {}

    def answer(url, headers=None):
        seen["url"], seen["headers"] = url, headers
        return 200, {
            "traffic_allowed": True,
            "reason_code": "ok",
            "reason": "Proxy requests are allowed.",
            "subscription": {
                "status": "active",
                "plan_name": "Start",
                "valid_until": "2026-11-18T13:43:00Z",
            },
            "balance": {"traffic_remaining": 999_686_292, "updated_at": "2026-11-09T00:20:00Z"},
        }

    monkeypatch.setattr(provider_accounts, "_get_json", answer)
    read = provider_accounts.nodemaven_account("nm-key")
    assert seen["url"] == provider_accounts.NODEMAVEN_ACCOUNT_URL
    assert seen["headers"] == {"Authorization": "x-api-key nm-key"}
    assert read["ok"] is True
    assert read["traffic"]["left_bytes"] == 999_686_292
    assert read["plan"] == {
        "name": "Start",
        "status": "active",
        "valid_until": "2026-11-18T13:43:00Z",
    }
    assert read["can_dial"] is True and read["reason"] == "Proxy requests are allowed."


def test_nodemaven_overdrawn_reads_negative_and_cannot_dial(monkeypatch) -> None:
    monkeypatch.setattr(
        provider_accounts,
        "_get_json",
        lambda url, headers=None: (
            200,
            {
                "traffic_allowed": False,
                "reason": "Traffic limit reached. Top up or raise the limit.",
                "subscription": {"status": "unknown", "plan_name": ""},
                "balance": {"traffic_remaining": -18_671_428},
            },
        ),
    )
    read = provider_accounts.nodemaven_account("nm-key")
    assert read["traffic"]["left_bytes"] == -18_671_428
    assert read["can_dial"] is False
    assert read["plan"]["name"] is None


def test_a_refused_nodemaven_key_is_said(monkeypatch) -> None:
    monkeypatch.setattr(
        provider_accounts, "_get_json", lambda url, headers=None: (401, {"code": "invalid_api_key"})
    )
    read = provider_accounts.nodemaven_account("bad-key")
    assert read == {"ok": False, "error": "NodeMaven refused the API key (HTTP 401)"}


# --------------------------------------------------------------------------- the view


def test_a_read_is_reused_for_two_minutes_and_refresh_asks_again(monkeypatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr(provider_accounts, "_connected", lambda provider: True)
    monkeypatch.setattr(provider_accounts, "_sealed_but_locked", lambda provider: False)
    monkeypatch.setattr(
        provider_accounts, "_read", lambda session, provider: calls.append(provider) or {"ok": True}
    )
    first = provider_accounts.account(None, "nodemaven")
    provider_accounts.account(None, "nodemaven")
    assert calls == ["nodemaven"] and first["connected"] is True and first["checked_at"]
    provider_accounts.account(None, "nodemaven", refresh=True)
    assert calls == ["nodemaven", "nodemaven"]


def test_a_provider_not_connected_reads_nothing(monkeypatch) -> None:
    monkeypatch.setattr(provider_accounts, "_connected", lambda provider: False)
    monkeypatch.setattr(provider_accounts, "_sealed_but_locked", lambda provider: False)
    monkeypatch.setattr(
        provider_accounts, "_read", lambda *a: pytest.fail("asked a provider nobody connected")
    )
    assert provider_accounts.account(None, "kookeey") == {
        "provider": "kookeey",
        "connected": False,
        "ok": False,
        "gateway_check": None,
    }


def test_the_nodemaven_gateway_check_dials_with_the_sealed_login(monkeypatch) -> None:
    monkeypatch.setattr(provider_accounts, "_connected", lambda provider: True)
    monkeypatch.setattr(provider_accounts, "_sealed_but_locked", lambda provider: False)
    monkeypatch.setattr(proxy_provider, "connected_nodemaven_user", lambda: "operator_user")
    monkeypatch.setattr(proxy_provider, "connected_nodemaven_pass", lambda: "gateway-pass")
    monkeypatch.setattr(
        proxy_provider, "nodemaven_gateway", lambda: ("gate.nodemaven.com", 1080, "socks5")
    )
    dialled = []

    def probe(value, timeout_s):
        dialled.append(value)
        return ProxyProbe(ok=True, code="reachable", detail="through", ms=382)

    monkeypatch.setattr(proxies, "probe", probe)
    result = provider_accounts.check_gateway(None, "nodemaven")

    # Both of NodeMaven's doors, with the sealed login — until 2026-11-09 it was the one door
    # the connect dialog had the operator pick (tests/test_a_nodemaven_account_uses_either_gateway.py).
    assert {value.username for value in dialled} == {"operator_user-country-any"}
    assert sorted((value.host, value.port, value.kind) for value in dialled) == [
        ("gate.nodemaven.com", 1080, "socks5"),
        ("gate.nodemaven.com", 8080, "http"),
    ]
    assert result["ok"] is True and result["ms"] == 382 and result["checked_at"]
    monkeypatch.setattr(provider_accounts, "_read", lambda session, provider: {"ok": True})
    assert provider_accounts.account(None, "nodemaven")["gateway_check"] == result


def test_a_locked_vault_is_said_not_dialled(monkeypatch) -> None:
    monkeypatch.setattr(provider_accounts, "_sealed_but_locked", lambda provider: True)
    monkeypatch.setattr(
        proxies, "probe", lambda *a, **k: pytest.fail("dialled with a locked vault")
    )
    assert provider_accounts.check_gateway(None, "nodemaven")["code"] == "locked"


# --------------------------------------------------------------------------- the routes


def test_the_routes_need_a_signed_in_person() -> None:
    client = TestClient(create_app(), base_url="http://127.0.0.1:8765")
    assert client.get("/api/v1/proxy-provider/accounts").status_code == 401
    assert client.post("/api/v1/proxy-provider/nodemaven/check").status_code == 401


# --------------------------------------------------------------------------- the connect test


class _Answer:
    def __init__(self, body: dict) -> None:
        self.body = json.dumps(body).encode()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self) -> bytes:
        return self.body


def test_the_nodemaven_test_says_when_the_gateway_did_not_answer(monkeypatch) -> None:
    """It used to pass silently: a dial that timed out fell through to "reachable", and the
    connect dialog headlined *NodeMaven gateway answered* over it (found 2026-11-09)."""

    def urlopen(request, timeout=None):
        if request.full_url.endswith("/users/me"):
            return _Answer({"proxy_username": "operator_user", "proxy_password": "gateway-pass"})
        return _Answer(
            {"traffic_allowed": True, "reason": "ok", "balance": {"traffic_remaining": 10**9}}
        )

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(
        proxies,
        "probe",
        lambda value, timeout_s: ProxyProbe(ok=False, code="unreachable", detail="timed out"),
    )
    result = proxy_provider.try_nodemaven(None, api_key="nm-key")
    assert result.ok is True, "the key is good; connecting is still allowed"
    assert result.code == "api_only"
    assert "the gateway did not answer" in result.detail
    # Each of the two doors is named with what it said (2026-11-09).
    assert "SOCKS5 1080: timed out" in result.detail and "HTTP 8080: timed out" in result.detail
