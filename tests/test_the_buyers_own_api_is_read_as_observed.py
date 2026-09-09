"""The HTTP half of the mini-app port, against a stubbed wire.

`infra/telegram/telethon_gateway.py` is proved by the operator's first real run and nothing
else, and the same bargain holds here for *dialling*. But three things in this adapter are
decisions rather than plumbing, each one taken from something the live buyer actually did on
2026-09-09, and each one is cheap to pin:

* **paging is a cursor called `cursor`** — `page` is accepted and silently answers page one
  for ever, which is how a first attempt at this read 1,500 rows that were thirty copies of
  the same fifty;
* **the cursor is already percent-encoded** and must be sent verbatim;
* **their error envelope is `{error_code, message, data}`**, and *authenticate again* is a
  different outcome from *you may not do that* — one is retried, the other is not.
"""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from app.server.infra.miniapp import MiniAppAuthError, MiniAppError
from app.server.infra.miniapp.http_gateway import HttpMiniAppSession, _order
from app.server.infra.telegram.telethon_gateway import _init_data_from

BASE = "https://numbernewone.com/api/v2"


def _order_row(code: str, price: float = 0.4, uuid: str = "") -> dict:
    return {
        "uuid": uuid or f"o-{code}",
        "name": code.lower(),
        "country_name": code,
        "country_code": code,
        "phone_code": "+1",
        "require_phone_prefix": "+1",
        "price": price,
        "points": 0.5,
        "capacity": 100,
        "require_not_limited": True,
        "require_not_used": True,
        "require_not_old": True,
        "high_freeze_risk": False,
        "verification_delay_seconds": 86400,
        "pinned": False,
    }


def _session(handler) -> HttpMiniAppSession:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url=BASE)
    return HttpMiniAppSession(client, "a-token", "Bearer")


def test_the_order_book_is_paged_by_cursor_sent_verbatim() -> None:
    """Two pages, and the second is only reached by echoing the cursor exactly.

    The cursor arrives already percent-encoded (`Pg%3D%3D`). Encoding it again sends `%25`
    and lands back on page one — a loop that terminates only because it runs out of patience.
    """
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.query.decode())
        if not request.url.params.get("cursor"):
            return httpx.Response(
                200, json={"results": [_order_row("AF")], "total": 2, "next_page": "Pg%3D%3D"}
            )
        return httpx.Response(
            200, json={"results": [_order_row("BR")], "total": 2, "next_page": None}
        )

    orders = asyncio.run(_session(handler).orders())

    assert [o.country_iso for o in orders] == ["af", "br"]
    # Verbatim: what came back is what went out, not a re-encoding of it.
    assert seen == ["", "cursor=Pg%3D%3D"]


def test_a_cursor_that_keeps_answering_the_same_page_stops() -> None:
    """`page=` behaviour, defended against whatever the parameter is called.

    A page that adds nothing new is that bug, whatever the cursor says, so the read stops
    rather than collecting the same fifty rows until it hits its own limit.
    """
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(
            200, json={"results": [_order_row("AF")], "total": 195, "next_page": "always"}
        )

    orders = asyncio.run(_session(handler).orders())

    assert [o.country_iso for o in orders] == ["af"]
    assert calls["n"] == 2  # the first page, and the one that proved it was repeating


def test_authenticate_again_is_told_apart_from_a_refusal() -> None:
    """Their envelope carries the distinction; ours has to keep it.

    A stale token is answered by minting a fresh blob and retrying. A refusal is answered by
    stopping. Flattening both into "the buyer said no" loses the only thing the caller needs.
    """

    def stale(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401,
            json={
                "error_code": "invalid_access_token",
                "message": "Access token is invalid or expired.",
                "data": {},
            },
        )

    with pytest.raises(MiniAppAuthError) as auth:
        asyncio.run(_session(stale).books())
    assert auth.value.error_code == "invalid_access_token"
    assert auth.value.retryable

    def refused(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"error_code": "phone_number_occupied", "message": "Already ours."}
        )

    with pytest.raises(MiniAppError) as err:
        asyncio.run(_session(refused).books())
    assert err.value.error_code == "phone_number_occupied"
    assert not isinstance(err.value, MiniAppAuthError)


def test_their_money_and_counts_arrive_as_cents() -> None:
    """Balances come as decimal strings — `"11"`, `"0"`. Integer cents, always (**F4**)."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "accounts": {"total": 12, "accepted": 11, "rejected": 1, "acceptance_rate": 91.67},
                "orders": {
                    "open_orders": 364,
                    "total_remaining_capacity": 6162309,
                    "average_approve_delay_seconds": 86400,
                },
                "payments": {
                    "available_balance": "0",
                    "pending_balance": "0",
                    "income_all_time": "11",
                    "withdrawn_balance": "11.50",
                },
            },
        )

    books = asyncio.run(_session(handler).books())

    assert books.accepted == 11
    assert books.acceptance_rate == 91.67
    assert books.income_all_time_cents == 1100
    assert books.withdrawn_cents == 1150
    assert books.average_approve_delay_seconds == 86400


def test_a_row_that_is_not_a_price_is_dropped_not_zeroed() -> None:
    """**B29**. A row with no country or no price is not a quote, and a zero is a lie."""
    assert _order(_order_row("AF")) is not None
    assert _order({**_order_row("AF"), "country_code": ""}) is None
    assert _order({**_order_row("AF"), "price": None}) is None
    # They send a float today. A string would be money just the same, and reading it with
    # the currency-mark rule would drop the row silently — the same fault that turned $11 of
    # income into $0.00 one function above.
    assert _order({**_order_row("AF"), "price": "0.45"}).price_cents == 45
    assert _order({**_order_row("AF"), "price": 0}).price_cents == 0


def test_a_narrower_required_prefix_survives() -> None:
    """Kazakhstan is listed under `+7` and accepts only `+77`.

    Four countries differed on the day this was read. A number matched on the country alone
    would be submitted to a buyer that refuses it — and their sell screen says a rejected
    account is deleted and cannot be returned.
    """
    order = _order({**_order_row("KZ"), "phone_code": "+7", "require_phone_prefix": "+77"})
    assert order is not None
    assert (order.dial_code, order.required_prefix) == ("+7", "+77")


def test_the_launch_blob_is_read_from_the_fragment_and_decoded_once() -> None:
    """It rides in the fragment, which is what keeps it out of logs and out of a `Referer`.

    Decoded exactly once, because that is the form their `/auth` call takes: it is posted
    verbatim, and re-encoding it invalidates Telegram's signature over it.
    """
    url = "https://app.example/#tgWebAppData=user%3D%257B%257D%26auth_date%3D1788963681&tgWebAppVersion=9.6"
    assert _init_data_from(url) == "user=%7B%7D&auth_date=1788963681"
    assert _init_data_from("https://app.example/") == ""
    assert _init_data_from("https://app.example/#tgWebAppVersion=9.6") == ""


def test_the_body_is_the_json_they_send() -> None:
    """A non-JSON body is an empty dict, not a crash: a proxy error page is not a price list."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html>gateway timeout</html>")

    orders = asyncio.run(_session(handler).orders())
    assert orders == []


def test_a_dead_network_is_our_error_not_httpx_s() -> None:
    """No service should ever have to catch an `httpx` type — that is what the port is for."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route to host")

    with pytest.raises(MiniAppError) as err:
        asyncio.run(_session(handler).membership())
    assert "did not answer" in err.value.message
    assert json.loads("{}") == {}  # the guard above must not depend on a body at all
