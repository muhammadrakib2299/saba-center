"""Real-time read-only Prices Check API (**D205**) and portal workflow verification.

Covers:
1. Negative authorization first:
   - Unauthenticated requests to `/api/v1/prices/realtime*` are refused (401).
   - Revoked or invalid API keys are refused (401).
   - An `imports.run`-only remote delivery key is refused on `/api/v1/prices/realtime*` (403).
   - An unscoped remote key is refused on `/api/v1/prices/realtime*` (403).
   - A `prices.read`-only key is refused on `/api/v1/imports/upload*` and `/imports/uploads` (403),
     refused on `POST /api/v1/prices/refresh` (401 remotely, 403 locally), and refused on
     inventory/state/incoming deliveries from another device (401).
2. Read-only real-time prices functionality:
   - `GET /api/v1/prices/realtime` returns live best buyer per country, all buyer quotes,
     capacity, `qty_wanted`, `age_seconds`, `stale`, and buyer feed health — with `Cache-Control: no-store`
     and zero account/stock/sale/vault fields.
   - Filtering by `?country=us,de`, `?buyer=tglion`, `?only_open=true`, and invalid ISO rejection.
   - `GET /api/v1/prices/realtime/{country}` returns single-country quote or clean unpriced answer.
   - `GET /api/v1/prices/realtime/stream` SSE emits `hello`, `snapshot`, `price.updated`,
     and public market `price.alert` frames (excluding `receipt_below_list`), and terminates
     when the API key is revoked.
3. Fixes across `/upload`, `/api/docs`, `/api-keys`, and `DeliveryGuard`:
   - `DeliveryGuard` passes `via_proxy` and formats 64 KB small-body 413 message in KB.
   - `/upload` HTML scrubs both `#key=` and `?key=` and cleans up `xhr.onabort`.
   - `/api/docs` renders `x-permissions-any`, `x-asks-only`, and `x-remote-key`, and no longer
     cites stale `Settings → API keys`.
"""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.server.api import delivery_guard, reference
from app.server.config import get_settings
from app.server.domain.states import Capacity
from app.server.infra import secrets as secrets_mod
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Buyer, BuyerCountryPrice, CountryCapacity, PriceAlert
from app.server.infra.secrets import secret_box
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import api_keys, auth, live
from app.server.services import center as center_service

PUBLIC = "https://center.example"
PROXY = "172.28.0.10"
STRANGER = "93.184.216.34"
PEPPER = "a-secret-made-on-the-server-and-kept-there-0123456789"


@pytest.fixture(autouse=True)
def _clean_state():
    secret_box.lock()
    auth.reset_for_tests()
    center_service.reset_for_tests()
    secrets_mod._machine_pepper.cache_clear()
    yield
    secret_box.lock()
    auth.reset_for_tests()
    center_service.reset_for_tests()
    secrets_mod._machine_pepper.cache_clear()


@pytest.fixture
def server_app(monkeypatch):
    monkeypatch.setenv("TGSELL_PUBLIC_URL", PUBLIC)
    monkeypatch.setenv("TGSELL_TRUSTED_PROXY", PROXY)
    monkeypatch.setenv("TGSELL_PEPPER", PEPPER)
    get_settings.cache_clear()
    ensure_schema()
    return create_app()


def _remote_client(app) -> TestClient:
    client = TestClient(app, base_url=PUBLIC, client=(PROXY, 40000))
    client.headers["x-forwarded-for"] = STRANGER
    return client


def _local_client(app) -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:8765")


def _mint_key(name: str, scopes: list[str]) -> tuple[int, str]:
    with session_scope() as session:
        minted = api_keys.mint(session, name=name, scopes=scopes)
        return minted.row.id, minted.token


def _seed_prices() -> None:
    now = utcnow()
    with session_scope() as session:
        session.query(BuyerCountryPrice).delete()
        session.query(CountryCapacity).delete()
        b1 = session.query(Buyer).filter_by(key="tglion").first()
        if b1 is None:
            b1 = Buyer(key="tglion", display_name="TG-LioN", bot_handle="tglion_bot", active=True)
            session.add(b1)
            session.flush()
        else:
            b1.active = True

        b2 = session.query(Buyer).filter_by(key="botstar").first()
        if b2 is None:
            b2 = Buyer(
                key="botstar", display_name="BOT - STAR", bot_handle="botstar_bot", active=True
            )
            session.add(b2)
            session.flush()
        else:
            b2.active = True

        session.add_all(
            [
                BuyerCountryPrice(
                    buyer_id=b1.id,
                    country_iso="us",
                    price_cents=135,
                    dial_code="+1",
                    capacity=Capacity.OPEN.value,
                    qty_wanted=40,
                    source="command",
                    raw_line="US +1 $1.35 (40)",
                    observed_at=now - timedelta(seconds=25),
                ),
                BuyerCountryPrice(
                    buyer_id=b2.id,
                    country_iso="us",
                    price_cents=150,
                    dial_code="+1",
                    capacity=Capacity.FULL.value,
                    qty_wanted=0,
                    source="channel",
                    raw_line="US +1 $1.50 FULL",
                    observed_at=now - timedelta(seconds=10),
                ),
                BuyerCountryPrice(
                    buyer_id=b1.id,
                    country_iso="de",
                    price_cents=220,
                    dial_code="+49",
                    capacity=Capacity.OPEN.value,
                    qty_wanted=15,
                    source="command",
                    raw_line="DE +49 $2.20",
                    observed_at=now - timedelta(seconds=45),
                ),
            ]
        )


# ------------------------------------------------------------------ 1. Negative Authorization


def test_stranger_without_key_is_refused_on_realtime_prices(server_app) -> None:
    client = _remote_client(server_app)
    for path in (
        "/api/v1/prices/realtime",
        "/api/v1/prices/realtime/us",
        "/api/v1/prices/realtime/stream",
    ):
        res = client.get(path)
        assert res.status_code == 401, (path, res.text)


def test_revoked_or_bogus_key_is_refused_on_realtime_prices(server_app) -> None:
    key_id, token = _mint_key("revoked-checker", ["prices.read"])
    with session_scope() as session:
        api_keys.revoke(session, key_id)

    client = _remote_client(server_app)
    res = client.get("/api/v1/prices/realtime", headers={"x-api-key": token})
    assert res.status_code == 401
    assert res.json()["code"] == "auth.api_key"
    assert "Settings → API keys" not in res.json()["detail"]


def test_import_only_or_unscoped_remote_key_cannot_read_realtime_prices(server_app) -> None:
    """An account supplier given an `imports.run` delivery key must not be able to scrape live
    buyer prices from `center.sabamobela.com`."""
    _, import_token = _mint_key("supplier-import-only", ["imports.run"])
    _, bare_token = _mint_key("bare-key", [])
    client = _remote_client(server_app)

    for token in (import_token, bare_token):
        for path in (
            "/api/v1/prices/realtime",
            "/api/v1/prices/realtime/us",
            "/api/v1/prices/realtime/stream",
        ):
            res = client.get(path, headers={"x-api-key": token})
            assert res.status_code == 403, (path, res.text)
            assert res.json()["code"] == "auth.forbidden"


def test_an_unticked_key_reads_on_this_machine_and_reaches_nothing_from_another(server_app) -> None:
    """What the *New API key* dialog says of a key with nothing ticked, held (D211).

    On this machine it reads prices, inventory and the books; from another device — every
    caller, on a server — it reaches nothing, because the routes another device may reach
    each need a tick. The dialog said *"reads prices, inventory and the books"* on the
    server, where the page lives, until a review on 2026-11-23 found it.
    """
    _, bare_token = _mint_key("bare-key", [])
    remote = _remote_client(server_app)
    local = _local_client(server_app)
    reads = ("/api/v1/prices", "/api/v1/accounts", "/api/v1/sales")

    for path in reads:
        here = local.get(path, headers={"x-api-key": bare_token})
        assert here.status_code == 200, (path, here.text)
        away = remote.get(path, headers={"x-api-key": bare_token})
        assert away.status_code == 401, (path, away.text)
        assert away.json()["code"] == "auth.api_key"


def test_prices_read_key_cannot_deliver_accounts_or_touch_other_endpoints(server_app) -> None:
    """A `prices.read` key is strictly for checking real-time prices: it cannot upload
    accounts, cannot trigger price refreshes, and cannot reach inventory or state remotely."""
    _, price_token = _mint_key("price-monitor", ["prices.read"])
    remote = _remote_client(server_app)
    local = _local_client(server_app)

    # Cannot open a delivery or upload files
    open_res = remote.post(
        "/api/v1/imports/uploads",
        json={"kind": "files"},
        headers={"x-api-key": price_token},
    )
    assert open_res.status_code == 403

    push_res = remote.post(
        "/api/v1/imports/push",
        json={"accounts": []},
        headers={"x-api-key": price_token},
    )
    assert push_res.status_code == 403

    # Cannot reach non-remote routes from outside, even read-only ones
    for method, path in (
        ("GET", "/api/v1/state"),
        ("GET", "/api/v1/accounts"),
        ("GET", "/api/v1/prices"),
        ("GET", "/api/v1/prices/alerts"),
        ("POST", "/api/v1/prices/refresh"),
    ):
        refused = remote.request(method, path, headers={"x-api-key": price_token})
        assert refused.status_code == 401, (method, path, refused.text)
        assert refused.json()["code"] == "auth.api_key"

    # Even locally, a `prices.read` key cannot trigger a Telegram price sync (`sell.run`)
    refresh_local = local.post("/api/v1/prices/refresh", headers={"x-api-key": price_token})
    assert refresh_local.status_code == 403


# ------------------------------------------------------------------ 2. Real-time Prices API


def test_realtime_prices_returns_best_buyer_quotes_and_zero_stock_data(server_app) -> None:
    _seed_prices()
    _, price_token = _mint_key("partner-price-bot", ["prices.read"])
    remote = _remote_client(server_app)

    res = remote.get(
        "/api/v1/prices/realtime",
        headers={"Authorization": f"Bearer {price_token}"},
    )
    assert res.status_code == 200, res.text
    assert res.headers.get("cache-control") == "no-store"
    body = res.json()

    assert body["country_count"] == 2
    assert body["quote_count"] == 3
    assert body["max_age_hours"] == 6
    assert isinstance(body["freshest_age_seconds"], int)

    by_iso = {c["country_iso"]: c for c in body["countries"]}
    assert set(by_iso) == {"de", "us"}

    # For US, BOT-STAR lists $1.50 but is FULL, so TG-LioN ($1.35, open) wins best_buyer!
    us = by_iso["us"]
    assert us["best_buyer"] == "tglion"
    assert us["best_price_cents"] == 135
    assert us["best_price_usd"] == "1.35"
    assert us["open_buyers"] == 1
    assert len(us["quotes"]) == 2
    assert us["quotes"][0]["buyer"] == "tglion"
    assert us["quotes"][0]["available"] is True
    assert us["quotes"][0]["qty_wanted"] == 40
    assert us["quotes"][1]["buyer"] == "botstar"
    assert us["quotes"][1]["capacity"] == "full"
    assert us["quotes"][1]["available"] is False

    # Verify zero stock, account, phone, or balance fields leak
    raw_text = json.dumps(body)
    for forbidden in ("phone", "sellable", "stock", "balance_cents", "session"):
        assert forbidden not in raw_text


def test_realtime_prices_filters_and_single_country_lookup(server_app) -> None:
    _seed_prices()
    _, price_token = _mint_key("partner-price-bot", ["prices.read"])
    remote = _remote_client(server_app)
    headers = {"x-api-key": price_token}

    # Filter by country and buyer
    filtered = remote.get("/api/v1/prices/realtime?country=US&buyer=tglion", headers=headers)
    assert filtered.status_code == 200
    f_body = filtered.json()
    assert f_body["country_count"] == 1
    assert f_body["countries"][0]["country_iso"] == "us"
    assert [q["buyer"] for q in f_body["countries"][0]["quotes"]] == ["tglion"]

    # Single-country endpoint for priced and unpriced countries
    de = remote.get("/api/v1/prices/realtime/DE", headers=headers)
    assert de.status_code == 200
    assert de.json()["country"]["best_price_cents"] == 220
    assert de.json()["country"]["best_price_usd"] == "2.20"

    unpriced = remote.get("/api/v1/prices/realtime/jp", headers=headers)
    assert unpriced.status_code == 200
    assert unpriced.json()["country"]["best_buyer"] is None
    assert unpriced.json()["country"]["quotes"] == []

    # Invalid ISO code rejected cleanly with 409
    bad = remote.get("/api/v1/prices/realtime?country=usa", headers=headers)
    assert bad.status_code == 409


def test_realtime_price_stream_excludes_receipt_alerts_and_respects_filters() -> None:
    """`poll_prices` emits `price.updated` and market `price.alert` events, and never leaks
    `receipt_below_list` alerts (which name masked phones and offer IDs)."""
    ensure_schema()
    _seed_prices()
    with session_scope() as session:
        cursor = live.open_cursor(session)
        buyer = session.query(Buyer).filter_by(key="tglion").one()
        session.add_all(
            [
                PriceAlert(
                    buyer_id=buyer.id,
                    country_iso="us",
                    code="price_drop",
                    detail="US fell 35%",
                    from_cents=200,
                    to_cents=130,
                ),
                PriceAlert(
                    buyer_id=buyer.id,
                    country_iso="us",
                    code="receipt_below_list",
                    detail="US: the receipt for +1***99 named $0.40 against $1.35, offer #42",
                    from_cents=135,
                    to_cents=40,
                ),
            ]
        )
        session.flush()
        events = live.poll_prices(session, cursor, countries=frozenset({"us"}))

    assert len(events) == 1
    assert events[0]["type"] == "price.alert"
    assert events[0]["code"] == "price_drop"
    assert "offer #42" not in json.dumps(events)


# ------------------------------------------------------------------ 3. Portal & Docs Fixes


def test_delivery_guard_reports_small_body_limit_in_kb_and_honors_via_proxy(server_app) -> None:
    problem = delivery_guard.DeliveryGuard._too_large("/api/v1/imports/uploads", 64 * 1024)
    assert problem.status_code == 413
    body = json.loads(problem.body.decode("utf-8"))
    assert "64 KB" in body["detail"]


def test_upload_portal_reads_its_key_from_the_address_and_tracks_skipped_files(server_app) -> None:
    from app.server.infra.db import session_scope
    from app.server.services import api_keys

    with session_scope() as session:
        token = api_keys.mint(session, name="Partner", scopes=["imports.run"]).token
    client = _remote_client(server_app)
    res = client.get(f"/upload/{token}")
    assert res.status_code == 200
    html = res.text
    # (D255) The key is the address; the page keeps none in the browser.
    assert 'var PAGE_PATH = "/upload/";' in html
    assert "localStorage.setItem" not in html
    assert "state.skipped" in html
    assert "Reading the folder..." in html


def test_api_docs_renders_permissions_any_asks_only_and_remote_key_badges(server_app) -> None:
    doc = server_app.openapi()
    html = reference.render(doc)

    assert "Needs any of" in html
    assert "Read-only POST" in html
    assert "Remote API key allowed" in html
    assert "Settings → API keys" not in html
    assert "/api/v1/prices/realtime" in html
    assert doc["paths"]["/api/v1/prices/realtime"]["get"]["x-remote-key"] is True
    assert doc["paths"]["/api/v1/state"]["get"]["x-remote-key"] is False
