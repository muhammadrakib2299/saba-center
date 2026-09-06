"""Prices have a history, and the browser hears about a move as it happens (D58).

``buyer_price_history`` took a row on every observation since June and was drawn nowhere
(**M13**). These tests hold the three readings of it — a country's price as a step through
time with the sales made there dotted on the same axis, the last move per buyer × country, and
a daily close per cell — and the live stream that turns a new row into a refetch within
seconds instead of a two-minute timer.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.server.domain.states import RunState
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import BuyerPriceHistory, Sale, SellRun
from app.server.services import buyers as buyers_service
from app.server.services import live, price_history, pricing

HEADERS = {"X-Requested-With": "tg-sell"}
SPAIN_100 = "🇪🇸+34–ES: 1$"
SPAIN_70 = "🇪🇸+34–ES: 0.70$"
GERMANY_150 = "🇩🇪+49–DE: 1.5$"


@pytest.fixture()
def seeded(data_dir):
    with session_scope() as session:
        buyers_service.seed_buyers(session)


def _ingest(text: str, key: str = "tglion") -> None:
    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, key)
        pricing.ingest_price_list(session, buyer, text)


def _unlock(client) -> None:
    from tests.conftest import TEST_PASSPHRASE

    response = client.post(
        "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=HEADERS
    )
    assert response.status_code == 200, response.text


# ----------------------------------------------------------------- the readings


def test_a_series_is_made_of_moves_not_observations(seeded) -> None:
    for _ in range(3):
        _ingest(SPAIN_100)
    _ingest(SPAIN_70)
    _ingest(SPAIN_70)

    with session_scope() as session:
        data = price_history.series(session, country_iso="ES", days=30)

    assert data["country_iso"] == "es"
    (series,) = [s for s in data["series"] if s["buyer"] == "tglion"]
    prices = [p["price_cents"] for p in series["points"]]
    # First observation, the one move, and the present — five rows, three points.
    assert prices == [100, 70, 70]
    assert series["points"][-1]["source"] == "current"
    assert series["first_cents"] == 100 and series["current_cents"] == 70
    assert series["change_cents"] == -30
    assert series["changed_at"] is not None


def test_one_buyer_can_be_asked_for_on_its_own(seeded) -> None:
    _ingest(SPAIN_100)
    _ingest("🇪🇸ES +34 → $0.5", key="tg_get2")
    with session_scope() as session:
        every = price_history.series(session, country_iso="es")
        one = price_history.series(session, country_iso="es", buyer_keys=["tg_get2"])
    assert {s["buyer"] for s in every["series"]} == {"tglion", "tg_get2"}
    assert [s["buyer"] for s in one["series"]] == ["tg_get2"]


def test_the_sale_dots_are_what_we_were_paid(seeded) -> None:
    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, "tglion")
        session.add(
            Sale(
                account_phone="34600333214",
                account_country_iso="es",
                buyer_id=buyer.id,
                price_cents=90,
                quoted_price_cents=100,
                price_source="marker",
                source="app",
                verified_at=utcnow(),
            )
        )
        session.add(
            Sale(
                account_phone="34600333215",
                account_country_iso="es",
                buyer_id=buyer.id,
                price_cents=0,
                price_source="unstated",
                source="buyer_history",
            )
        )
        session.flush()
        dots = price_history.sales_points(session, country_iso="es", days=30)
    assert len(dots) == 1, "a sale with no stated amount is not a price"
    assert dots[0]["price_cents"] == 90 and dots[0]["quoted_price_cents"] == 100
    assert dots[0]["verified"] is True and dots[0]["buyer"] == "tglion"


def test_changes_report_the_last_move_per_key(seeded) -> None:
    _ingest(SPAIN_100)
    _ingest(GERMANY_150)
    _ingest(GERMANY_150)
    _ingest(SPAIN_70)
    with session_scope() as session:
        moves = price_history.changes(session, hours=24)
    assert [
        (m["buyer"], m["country_iso"], m["from_cents"], m["to_cents"], m["direction"])
        for m in moves
    ] == [("tglion", "es", 100, 70, "down")]


def test_moves_report_every_move_newest_first(seeded) -> None:
    """`changes` keeps one move per key; the pulse strip wants all of them (§169)."""
    _ingest(SPAIN_100)
    _ingest(GERMANY_150)
    _ingest(SPAIN_70)
    _ingest(SPAIN_70)
    _ingest(SPAIN_100)
    with session_scope() as session:
        beats = price_history.moves(session, hours=24)
    assert [
        (m["buyer"], m["country_iso"], m["from_cents"], m["to_cents"], m["direction"])
        for m in beats
    ] == [
        ("tglion", "es", 70, 100, "up"),
        ("tglion", "es", 100, 70, "down"),
    ], "two moves for Spain, none for Germany, newest first; equal reads are not beats"
    assert beats[0]["display_name"] and beats[0]["source"] == "command"
    with session_scope() as session:
        assert len(price_history.moves(session, hours=24, limit=1)) == 1


def test_a_move_in_the_windows_first_hour_is_read_against_the_row_before_it(seeded) -> None:
    now = utcnow()
    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, "tglion")
        for hours_ago, cents in ((30, 100), (2, 70)):
            session.add(
                BuyerPriceHistory(
                    buyer_id=buyer.id,
                    country_iso="es",
                    price_cents=cents,
                    source="channel",
                    seen_at=now - timedelta(hours=hours_ago),
                )
            )
        session.flush()
        beats = price_history.moves(session, hours=24)
    assert [(m["from_cents"], m["to_cents"]) for m in beats] == [(100, 70)], (
        "the day-old row is what the move is measured from, though it is outside the window"
    )


def test_sparklines_carry_the_close_forward(seeded) -> None:
    now = utcnow()
    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, "tglion")
        for days_ago, cents in ((3, 100), (1, 70)):
            session.add(
                BuyerPriceHistory(
                    buyer_id=buyer.id,
                    country_iso="es",
                    price_cents=cents,
                    source="command",
                    seen_at=now - timedelta(days=days_ago),
                )
            )
        session.flush()
        lines = price_history.sparklines(session, days=5)
    line = lines["tglion:es"]
    # day-3 close, carried through day-2, day-1's move, carried into today.
    assert line == [100, 100, 70, 70]


# ----------------------------------------------------------------- the routes


def test_the_history_route_answers_and_refuses_a_bad_country(seeded, client) -> None:
    _unlock(client)
    _ingest(SPAIN_100)
    body = client.get("/api/v1/prices/history", params={"country": "ES", "days": 7}).json()
    assert body["country_iso"] == "es" and body["country_name"]
    assert body["series"][0]["buyer"] == "tglion"
    assert body["sales"] == []
    assert client.get("/api/v1/prices/history", params={"country": "spain"}).status_code == 409


def test_the_changes_and_sparklines_routes(seeded, client) -> None:
    _unlock(client)
    _ingest(SPAIN_100)
    _ingest(SPAIN_70)
    moves = client.get("/api/v1/prices/changes", params={"hours": 24}).json()
    assert moves and moves[0]["country_iso"] == "es" and moves[0]["direction"] == "down"
    lines = client.get("/api/v1/prices/sparklines", params={"days": 30}).json()
    assert isinstance(lines, dict)


# ----------------------------------------------------------------- the pulse


def test_the_moves_route(seeded, client) -> None:
    _ingest(SPAIN_100)
    _ingest(SPAIN_70)
    _unlock(client)
    response = client.get("/api/v1/prices/moves?hours=24&limit=10")
    assert response.status_code == 200, response.text
    (beat,) = response.json()
    assert beat["country_name"] == "Spain" and beat["direction"] == "down"
    assert set(beat) == {
        "buyer",
        "display_name",
        "country_iso",
        "country_name",
        "from_cents",
        "to_cents",
        "at",
        "direction",
        "source",
    }


def test_the_live_cursor_forwards_only_what_moved(seeded) -> None:
    _ingest(SPAIN_100)
    with session_scope() as session:
        cursor = live.open_cursor(session)

    # The same price again is an observation, not a move: nothing to tell the browser.
    _ingest(SPAIN_100)
    with session_scope() as session:
        assert live.poll(session, cursor) == []

    _ingest(SPAIN_70)
    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, "tglion")
        session.add(
            Sale(
                account_phone="34600333214",
                account_country_iso="es",
                buyer_id=buyer.id,
                price_cents=70,
                price_source="marker",
                source="app",
            )
        )
        session.add(
            SellRun(
                buyer_id=buyer.id,
                state=RunState.COMPLETED,
                dry_run=False,
                params={},
                sold=1,
                earned_cents=70,
                ended_at=utcnow() + timedelta(seconds=1),
            )
        )
        session.flush()
        events = live.poll(session, cursor)

    kinds = [event["type"] for event in events]
    assert kinds == ["price.updated", "price.alert", "sale.recorded", "run.finished"]
    move = events[0]
    assert (move["buyer"], move["country"], move["from_cents"], move["price_cents"]) == (
        "tglion",
        "es",
        100,
        70,
    )
    assert events[1]["code"] == "price_drop"
    assert events[2]["phone_masked"] != "34600333214"
    assert events[3]["sold"] == 1

    with session_scope() as session:
        assert live.poll(session, cursor) == [], "a cursor never replays"


def test_a_frame_is_one_event_line_and_one_data_line() -> None:
    frame = live.encode({"type": "price.updated", "buyer": "tglion"}).decode()
    assert frame == 'event: price.updated\ndata: {"type": "price.updated", "buyer": "tglion"}\n\n'


@pytest.mark.asyncio
async def test_the_stream_says_hello_then_stops_when_the_browser_leaves(
    seeded, monkeypatch
) -> None:
    """The generator itself: a hello frame first, a ping in the quiet, and a clean end the
    moment the connection is gone — a stream that never checks is a thread that never ends."""
    monkeypatch.setattr(live, "POLL_SECONDS", 0.01)
    monkeypatch.setattr(live, "PING_SECONDS", 0.02)
    seen = {"checks": 0}

    async def gone() -> bool:
        seen["checks"] += 1
        return seen["checks"] > 4

    frames = [frame async for frame in live.stream(gone)]
    assert frames[0].startswith(b"event: hello\ndata: ")
    assert b": ping\n\n" in frames
    assert seen["checks"] == 5


def test_the_stream_needs_a_signed_in_person(seeded, client) -> None:
    response = client.get("/api/v1/events")
    assert response.status_code in (401, 423)


def test_nothing_in_a_history_row_is_a_secret(seeded, client) -> None:
    _unlock(client)
    _ingest(SPAIN_100)
    text = client.get("/api/v1/prices/history", params={"country": "es"}).text
    with session_scope() as session:
        rows = session.scalars(select(BuyerPriceHistory)).all()
    assert rows and "api_hash" not in text and "password" not in text
