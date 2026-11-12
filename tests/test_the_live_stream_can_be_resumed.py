"""A live stream that drops can be picked up where it left off.

Review §7, item 4 (`docs/REVIEW-2026-11-11.md`), the fourth piece of *the base for programs*.
`GET /events` is the real-time half of this API: prices, sales, runs, as they happen. A
frame carried no `id:`, and a stream began at *now* — so a program that lost its connection
for ten seconds reconnected to a stream that knew nothing of those ten seconds. A price
change, a sale, a finished run: gone, with nothing to say they had been missed. A browser
does not mind, because every screen also refetches on a timer. A program following prices
has no timer; the stream is its only source.

Every frame now says where the stream is (`id:`), and a stream opened with that position
(`Last-Event-ID`, as a browser sends it by itself, or `?last_event_id=`) carries on from it.

Delivery is **at least once**: a batch cut short is sent again whole, so nothing is lost and
something may arrive twice. Two kinds of event are found by comparing states rather than by
reading a log — a sale that was paid, an account that was checked — and those cannot be
replayed; a resumed stream says so, so the caller reads those two lists once.
"""

from __future__ import annotations

import asyncio
import json
from datetime import timedelta

import pytest
from sqlalchemy import update

from app.server.domain.states import Transport
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import (
    Account,
    Buyer,
    BuyerCountryPrice,
    BuyerPriceHistory,
    PriceAlert,
    Sale,
)
from app.server.schema import ensure_schema
from app.server.services import live


@pytest.fixture
def buyer() -> int:
    ensure_schema()
    live.reopen_streams()
    with session_scope() as session:
        row = Buyer(
            key="tglion",
            display_name="TG-Lion",
            bot_handle="tglion_bot",
            active=True,
            transport=Transport.BOT_CHAT,
        )
        session.add(row)
        session.flush()
        return row.id


def _price(buyer: int, iso: str, cents: int) -> None:
    """The buyer's price for a country, as a price pass writes it: the row and its history."""
    with session_scope() as session:
        current = session.get(BuyerCountryPrice, (buyer, iso))
        if current is None:
            session.add(
                BuyerCountryPrice(
                    buyer_id=buyer, country_iso=iso, price_cents=cents, observed_at=utcnow()
                )
            )
        else:
            current.price_cents = cents
        session.add(BuyerPriceHistory(buyer_id=buyer, country_iso=iso, price_cents=cents))


def _position() -> str:
    """Where a stream opened now would be."""
    with session_scope() as session:
        return live.token(live.open_cursor(session))


def _since(position: str) -> tuple[list[dict], str, bool]:
    """What a stream resumed at ``position`` is told at its first look, and where it then is."""
    with session_scope() as session:
        cursor, resumed = live.resume(session, position)
        events = live.poll(session, cursor)
        return events, live.token(cursor), resumed


def _kinds(events: list[dict]) -> list[str]:
    return sorted(event["type"] for event in events)


# ------------------------------------------------------------------ what was missed arrives


def test_what_happened_while_away_is_delivered_on_return(buyer) -> None:
    _price(buyer, "mx", 90)
    position = _position()

    # …the connection is gone. Meanwhile:
    _price(buyer, "mx", 70)
    with session_scope() as session:
        session.add(PriceAlert(buyer_id=buyer, country_iso="mx", code="price_drop", detail="-22%"))
        session.add(Account(phone="526862462272", country_iso="MX", vault_path="unused"))

    events, _after, resumed = _since(position)

    assert resumed is True
    assert _kinds(events) == ["account.updated", "price.alert", "price.updated"]


def test_a_stream_that_starts_now_knows_nothing_of_it(buyer) -> None:
    """As it always was — and the reason the position matters."""
    _price(buyer, "mx", 90)
    _price(buyer, "mx", 70)

    events, _after, _resumed = _since(_position())

    assert events == []


def test_a_price_that_moved_while_away_says_what_it_moved_from(buyer) -> None:
    """`from_cents` is the price at the position, not whatever the table holds today."""
    _price(buyer, "mx", 90)
    position = _position()
    _price(buyer, "mx", 70)
    _price(buyer, "mx", 60)

    events, _after, _resumed = _since(position)

    moves = [(e["from_cents"], e["price_cents"]) for e in events if e["type"] == "price.updated"]
    assert moves == [(90, 70), (70, 60)]


def test_what_was_delivered_is_not_delivered_again(buyer) -> None:
    position = _position()
    _price(buyer, "mx", 70)
    events, after, _resumed = _since(position)
    assert _kinds(events) == ["price.updated"]

    again, _after, resumed = _since(after)

    assert resumed is True and again == []


def test_a_new_sale_while_away_is_news_on_return(buyer) -> None:
    position = _position()
    with session_scope() as session:
        session.add(Sale(buyer_id=buyer, account_phone="526862462272", price_cents=45))

    events, _after, _resumed = _since(position)

    assert _kinds(events) == ["sale.recorded"]


# ------------------------------------------------------------------ a position that is no use


@pytest.mark.parametrize(
    "position",
    ["", "garbage", "1.2.3", "1.a.b.c.d.e.f.g.h.i.j.k", "9.0.0.0.0.0.0.0.0.0.0.0"],
    ids=["empty", "words", "too_short", "not_numbers", "another_version"],
)
def test_a_position_nobody_gave_starts_at_now(buyer, position) -> None:
    _price(buyer, "mx", 90)

    events, _after, resumed = _since(position)

    assert resumed is False and events == []


def test_a_position_from_too_long_ago_starts_at_now(buyer) -> None:
    """A day of everything, replayed at once, is not a stream."""
    with session_scope() as session:
        cursor = live.open_cursor(session)
        cursor.at = utcnow() - live.RESUME_WINDOW - timedelta(minutes=1)
        old = live.token(cursor)
    _price(buyer, "mx", 90)

    events, _after, resumed = _since(old)

    assert resumed is False and events == []


def test_a_position_from_another_installation_starts_at_now(buyer) -> None:
    """Its numbers are ahead of every table here. Followed, the stream would say nothing
    until this installation caught up with a database it has never seen."""
    with session_scope() as session:
        cursor = live.open_cursor(session)
        cursor.history_id += 10_000
        foreign = live.token(cursor)
    _price(buyer, "mx", 90)

    events, _after, resumed = _since(foreign)

    assert resumed is False and events == []


def test_a_position_is_numbers_and_nothing_else(buyer) -> None:
    """It goes to the caller and comes back in a header: no phone, no name, no price."""
    _price(buyer, "mx", 90)

    position = _position()

    assert position.replace(".", "").isdigit(), position


# ------------------------------------------------------------------ on the wire


def _frames(position: str | None, *, looks: int = 1) -> list[dict]:
    """The frames a stream sends: its hello, then ``looks`` looks at the database."""

    async def collect() -> list[dict]:
        seen = 0

        async def gone() -> bool:
            nonlocal seen
            seen += 1
            return seen > looks

        frames: list[dict] = []
        async for raw in live.stream(gone, last_event_id=position):
            text = raw.decode()
            if text.startswith(":"):
                continue
            fields = dict(line.split(": ", 1) for line in text.strip().splitlines())
            frames.append({"id": fields.get("id"), **json.loads(fields["data"])})
        return frames

    return asyncio.run(collect())


def test_every_frame_says_where_the_stream_is(buyer, monkeypatch) -> None:
    monkeypatch.setattr(live, "POLL_SECONDS", 0.01)
    position = _position()
    _price(buyer, "mx", 70)

    frames = _frames(position)

    assert [frame["type"] for frame in frames] == ["hello", "price.updated"]
    assert all(frame["id"] for frame in frames), frames


def test_the_hello_says_whether_the_stream_carried_on(buyer, monkeypatch) -> None:
    monkeypatch.setattr(live, "POLL_SECONDS", 0.01)

    fresh = _frames(None, looks=0)[0]
    carried_on = _frames(_position(), looks=0)[0]
    refused = _frames("garbage", looks=0)[0]

    assert fresh["resumed"] is False
    assert carried_on["resumed"] is True
    assert refused["resumed"] is False
    # Found by comparing, not by reading a log: what changed while away is not replayed.
    assert carried_on["not_replayed"] == ["sale.updated", "seller.updated"]


def test_a_batch_cut_short_is_sent_again_whole(buyer, monkeypatch) -> None:
    """Two events from one look. A caller that got only the first holds the position from
    *before* the look, so both come again; one that got both holds the position after."""
    monkeypatch.setattr(live, "POLL_SECONDS", 0.01)
    position = _position()
    _price(buyer, "mx", 70)
    _price(buyer, "uz", 40)

    hello, first, last = _frames(position)

    assert first["id"] == hello["id"], "the first of two already claims the whole batch"
    assert last["id"] != hello["id"]
    assert _kinds(_since(first["id"])[0]) == ["price.updated", "price.updated"]
    assert _since(last["id"])[0] == []


def test_the_route_hands_the_position_to_the_stream(monkeypatch) -> None:
    """The header a browser sends by itself, and the query for a client that cannot set one."""
    from fastapi.testclient import TestClient

    from app.server.main import create_app
    from app.server.services import api_keys

    ensure_schema()
    live.reopen_streams()
    given: list[str | None] = []

    async def stand_in(is_disconnected, still_allowed=None, last_event_id=None):
        given.append(last_event_id)
        yield live.encode({"type": "hello"})

    monkeypatch.setattr(live, "stream", stand_in)
    with session_scope() as session:
        token = api_keys.mint(session, name="follower", scopes=[]).token
    client = TestClient(create_app(), base_url="http://127.0.0.1:8765")
    headers = {"x-requested-with": "tg-sell", "x-api-key": token}

    client.get("/api/v1/events", headers={**headers, "Last-Event-ID": "1.2.3"})
    client.get("/api/v1/events?last_event_id=4.5.6", headers=headers)
    client.get("/api/v1/events", headers=headers)

    assert given == ["1.2.3", "4.5.6", None]


def test_a_sale_paid_while_away_is_not_claimed_to_be_replayed(buyer) -> None:
    """The honest half: this one is found by comparing, so a resumed stream does not see it
    — which is why the hello says so. If this ever starts passing the other way, the hello's
    `not_replayed` is out of date."""
    with session_scope() as session:
        session.add(Sale(buyer_id=buyer, account_phone="526862462272", price_cents=45))
    position = _position()
    with session_scope() as session:
        session.execute(update(Sale).values(verified_at=utcnow()))

    events, _after, _resumed = _since(position)

    assert [event for event in events if event["type"] == "sale.updated"] == []
