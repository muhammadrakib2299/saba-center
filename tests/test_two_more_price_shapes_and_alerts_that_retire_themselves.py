"""Two more price shapes, read; and an unreadable line that is learned retires its alert (§172).

The Prices page had a *Needs a look* strip with two lines on it, both real posts from 2026-09-05:

    +963 | Syrian  0.85$ | 🇸🇾            NewOne — the name and the amount share a column
    [ $0.7 | Quantity: +300000 ]          BOT - STAR — the price line of a post whose country
                                          is two lines up: "Saudi Arabia [ 🇸🇦 - +966 ] Open now."

The operator's answer was that no such strip should exist: read the lines, and let the table
update itself. The parser reads both now, and an alert about a line the parser has since
learned to read is retired by the next pass that reads it — the channel poll re-reads the same
posts every minute, so that is a minute after the parser learns.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from app.server.domain.price_parsers import parse_line, parse_price_list
from app.server.infra.db import session_scope
from app.server.infra.models import BuyerCountryPrice, PriceAlert
from app.server.services import buyers as buyers_service
from app.server.services import pricing

SYRIA = "+963 | Syrian  0.85$ | 🇸🇾"
SAUDI_POST = (
    "Saudi Arabia [ 🇸🇦 - +966 ] Open now.\n"
    "\n"
    "[ $0.7 | Quantity: +300000 ]\n"
    "\n"
    "Confirmation Time: [ 3600 ] seconds.\n"
    "\n"
    "It will be updated here if the price changes."
)
OLDER_POST = (
    "-Dominican Republic: 🇩🇴 - $0.50 - +1\n"
    "---------------------------------------------------------\n"
    "-Quantity: +500  - Code: DO - time 3600"
)


# ------------------------------------------------------------------------------ the parser


def test_a_name_and_an_amount_in_one_column_is_still_a_price() -> None:
    quote = parse_line(SYRIA)
    assert quote is not None
    assert (quote.country_iso, quote.dial_code, quote.price_cents) == ("sy", "+963", 85)


def test_botstars_post_is_one_country_across_three_lines() -> None:
    result = parse_price_list(SAUDI_POST)
    (quote,) = result.quotes
    assert (quote.country_iso, quote.dial_code, quote.price_cents) == ("sa", "+966", 70)
    assert quote.qty_wanted == 300_000, "a million is still a quantity"
    assert quote.raw == "Saudi Arabia [ 🇸🇦 - +966 ] Open now. · [ $0.7 | Quantity: +300000 ]"
    assert result.unparsed == [], "the bracket line is not unreadable under its header"


def test_the_bracket_line_alone_is_still_unreadable() -> None:
    result = parse_price_list("[ $0.7 | Quantity: +300000 ]")
    assert result.quotes == [] and result.unparsed == ["[ $0.7 | Quantity: +300000 ]"]


def test_the_older_posts_quantity_line_is_attached_to_the_price_above_it() -> None:
    (quote,) = parse_price_list(OLDER_POST).quotes
    assert (quote.country_iso, quote.price_cents, quote.qty_wanted) == ("do", 50, 500)


def test_a_quantity_line_whose_code_disagrees_is_left_alone() -> None:
    (quote,) = parse_price_list(OLDER_POST.replace("Code: DO", "Code: PR")).quotes
    assert quote.qty_wanted is None


def test_a_header_with_no_price_line_is_not_a_quote() -> None:
    result = parse_price_list("Saudi Arabia [ 🇸🇦 - +966 ] Open now.\n\nClosed for now.")
    assert result.quotes == [] and result.unparsed == []


# ------------------------------------------------------------------------------ the alerts


@pytest.fixture()
def seeded(data_dir: Path):
    with session_scope() as session:
        buyers_service.seed_buyers(session)


def _ingest(text: str, key: str):
    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, key)
        return pricing.ingest_price_list(session, buyer, text)


def _open_alerts(key: str) -> list[str]:
    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, key)
        return list(
            session.scalars(
                select(PriceAlert.detail).where(
                    PriceAlert.buyer_id == buyer.id,
                    PriceAlert.code == "parse_failed",
                    PriceAlert.acknowledged_at.is_(None),
                )
            )
        )


def test_an_alert_about_a_line_the_parser_has_learned_retires_on_the_next_pass(seeded) -> None:
    # The alert as the operator saw it: written when the shape was unknown.
    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, "botstar")
        session.add(
            PriceAlert(
                buyer_id=buyer.id, code="parse_failed", detail="[ $0.7 | Quantity: +300000 ]"
            )
        )
    assert _open_alerts("botstar") == ["[ $0.7 | Quantity: +300000 ]"]

    report = _ingest(SAUDI_POST, "botstar")
    assert report.parsed == 1 and report.unparsed == []
    assert _open_alerts("botstar") == [], (
        "the line came through and was read: the alert is answered"
    )
    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, "botstar")
        row = session.get(BuyerCountryPrice, (buyer.id, "sa"))
        assert row is not None and row.price_cents == 70 and row.qty_wanted == 300_000


def test_an_alert_about_a_line_that_is_still_unreadable_stays(seeded) -> None:
    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, "botstar")
        session.add(PriceAlert(buyer_id=buyer.id, code="parse_failed", detail="~~ $9 quatloos ~~"))
    _ingest(SAUDI_POST + "\n~~ $9 quatloos ~~", "botstar")
    assert _open_alerts("botstar") == ["~~ $9 quatloos ~~"]


def test_a_pass_that_does_not_carry_the_line_leaves_its_alert_alone(seeded) -> None:
    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, "botstar")
        session.add(
            PriceAlert(
                buyer_id=buyer.id, code="parse_failed", detail="[ $0.7 | Quantity: +300000 ]"
            )
        )
    _ingest("1-🇫🇰 +500-FK: $8", "botstar")
    assert _open_alerts("botstar") == ["[ $0.7 | Quantity: +300000 ]"], (
        "another post saying nothing about that line is not evidence it is read"
    )
