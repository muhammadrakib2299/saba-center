"""Every buyer's price list is read — the lines that decide routing, under test again.

``domain/price_parsers.py`` turns what each buyer publishes into integer-cent quotes, and routing
ranks the buyers on nothing else. No test had imported it since the 2026-10-08 purge, and some
time before 2026-11-05 BOT - STAR's ``/cap`` changed shape: ``🇫🇰+500 FK → $8`` — TG GET's arrow
with the two codes the other way round. Not one of its lines matched any pattern, so the
installation that found it (machine *Combosoft*, 2026-11-09) held **0** BOT - STAR prices and 245
*unreadable* alerts, and a buyer that out-paid the other three in sixteen countries — Iraq $1.70
against TG-Lion's $1.20 — was invisible to routing.

Each fixture is the buyer's own text, verbatim (``tests/fixtures/transcripts/README.md``).
``botstar_cap.txt`` is the 212 lines of BOT - STAR's ``/cap`` reply of 2026-11-05, exactly as the
price sync stored them in ``price_alerts`` when it could not read them.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.server.domain.price_parsers import parse_line, parse_price_list
from app.server.domain.states import Capacity, Transport
from app.server.infra.models import Base, Buyer, BuyerCountryPrice, PriceAlert
from app.server.services import pricing

FIXTURES = Path(__file__).parent / "fixtures" / "prices"


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def _by_iso(text: str) -> dict:
    return {q.country_iso: q for q in parse_price_list(text).quotes}


# ------------------------------------------------------------------ BOT - STAR's /cap, now


def test_botstar_cap_in_its_arrow_form_is_read_whole():
    result = parse_price_list(_fixture("botstar_cap.txt"))

    assert result.unparsed == [], "every line of the reply is a price the parser now reads"
    assert len(result.quotes) == 212
    quotes = {q.country_iso: q for q in result.quotes}
    assert (quotes["fk"].dial_code, quotes["fk"].price_cents) == ("+500", 800)
    assert (quotes["xk"].dial_code, quotes["xk"].price_cents) == ("+383", 110)
    assert (quotes["sn"].dial_code, quotes["sn"].price_cents) == ("+221", 17)
    assert (quotes["ch"].dial_code, quotes["ch"].price_cents) == ("+41", 185)
    assert quotes["fk"].raw == "🇫🇰+500 FK → $8", "the line as published is kept"
    # The list says nothing about capacity or quantity — not *open*, not *none wanted*.
    assert quotes["fk"].capacity is Capacity.UNKNOWN and quotes["fk"].qty_wanted is None


def test_a_glyph_where_the_flag_goes_does_not_lose_the_line():
    """BOT - STAR prints Israel with 💩 where its flag goes, as TG GET does; the dial code and
    the letters still say the country, and they still have to agree."""
    quote = parse_line("💩+972 IL → $0.35")

    assert quote is not None
    assert (quote.country_iso, quote.dial_code, quote.price_cents) == ("il", "+972", 35)
    tg_get = parse_line("💩IL +972 → $0.20")
    assert tg_get is not None and tg_get.price_cents == 20, "TG GET's own form, unchanged"


def test_an_arrow_line_whose_two_codes_disagree_is_refused_not_guessed():
    """+380 is Ukraine. A line that says RU beside it has been misread, and a misread price
    routes stock to the wrong buyer — so it is reported, never filed under either country."""
    assert parse_line("🇷🇺+380 RU → $1") is None
    result = parse_price_list("🇷🇺+380 RU → $1\n🇺🇦+380 UA → $1.60")
    assert [q.country_iso for q in result.quotes] == ["ua"]
    assert result.unparsed == ["🇷🇺+380 RU → $1"]


def test_botstar_cap_in_its_older_form_still_reads():
    quote = parse_line("1-🇫🇰 +500-FK: $8")

    assert quote is not None
    assert (quote.country_iso, quote.dial_code, quote.price_cents) == ("fk", "+500", 800)


# ------------------------------------------------------------- every other captured list


@pytest.mark.parametrize(
    ("name", "quotes", "first"),
    [
        ("tglion_list_sell.txt", 184, ("uz", "+998", 40)),
        ("tglion_channel.txt", 4, ("ru", "+7", 140)),
        ("tg_get2_cap.txt", 19, ("fk", "+500", 800)),
        ("newone_channel.txt", 25, ("ua", "+380", 160)),
    ],
)
def test_each_captured_list_reads_as_it_did(name, quotes, first):
    """A guard: what each buyer's own text reads as on 2026-11-09, pinned whole, so a pattern
    added for one buyer cannot quietly take a line from another."""
    result = parse_price_list(_fixture(name))

    assert result.unparsed == []
    assert len(result.quotes) == quotes
    head = result.quotes[0]
    assert (head.country_iso, head.dial_code, head.price_cents) == first


def test_botstar_channel_posts_still_read():
    one_line = parse_line("-Croatia: 🇭🇷 - $0.80 - +385")
    assert one_line is not None
    assert (one_line.country_iso, one_line.dial_code, one_line.price_cents) == ("hr", "+385", 80)

    post = _by_iso("Saudi Arabia [ 🇸🇦 - +966 ] Open now.\n\n[ $0.7 | Quantity: +300000 ]")
    assert (post["sa"].dial_code, post["sa"].price_cents, post["sa"].qty_wanted) == (
        "+966",
        70,
        300000,
    )


# ------------------------------------------------------------- the alerts it left behind


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        yield s
    engine.dispose()


def _botstar(session: Session) -> Buyer:
    buyer = Buyer(
        key="botstar",
        display_name="BOT - STAR",
        bot_handle="@STTAR1_BOT",
        transport=Transport.BOT_CHAT,
    )
    session.add(buyer)
    session.flush()
    return buyer


def test_an_unreadable_alert_retires_once_its_line_is_read_even_after_the_list_moved_on(
    session,
):
    """The parser learning a shape retires the alerts it raised about that shape.

    ``_retire_learned`` already did that for a line that came back in the next pass. A line whose
    price changed in the meantime never comes back verbatim, so on the installation that found
    this, 33 of 245 alerts would have stayed open for ever, each about a line the parser now
    reads. A line that is still unreadable keeps its alert.
    """
    buyer = _botstar(session)
    still_listed = "🇫🇰+500 FK → $8"
    moved_on = "🇬🇪+995 GE → $0.30"  # verbatim from the 2026-11-09 reply; this text has $0.40
    still_wrong = "🇷🇺+380 RU → $1"
    for line in (still_listed, moved_on, still_wrong):
        session.add(PriceAlert(buyer_id=buyer.id, code="parse_failed", detail=line))
    session.flush()

    report = pricing.ingest_price_list(
        session, buyer, _fixture("botstar_cap.txt"), source="command", full_list=True
    )

    assert report.parsed == 212 and report.unparsed == []
    open_alerts = session.scalars(
        select(PriceAlert.detail).where(
            PriceAlert.buyer_id == buyer.id, PriceAlert.acknowledged_at.is_(None)
        )
    ).all()
    assert open_alerts == [still_wrong]
    iraq = session.scalar(
        select(BuyerCountryPrice.price_cents).where(
            BuyerCountryPrice.buyer_id == buyer.id, BuyerCountryPrice.country_iso == "iq"
        )
    )
    assert iraq == 170, "the price routing could not see: $1.70, against TG-Lion's $1.20"
