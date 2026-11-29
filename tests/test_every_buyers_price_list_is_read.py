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

from app.server.domain.price_parsers import looks_like_price, parse_line, parse_price_list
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

    assert result.unparsed == [], "every line of the reply is one the parser now reads"
    # 212 lines and 211 prices: Morocco's is ``🇲🇦+212 MA → $0.0``, read whole and not a price.
    # BOT - STAR pays nothing there, so it is not buying there (2026-11-29).
    assert len(result.quotes) == 211
    quotes = {q.country_iso: q for q in result.quotes}
    assert "ma" not in quotes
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
        # 19 lines and 18 prices: Egypt's ``🇪🇬EG +20 → $0.0`` is read and is not a price.
        ("tg_get2_cap.txt", 18, ("fk", "+500", 800)),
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

    assert report.parsed == 211 and report.unparsed == []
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


# ---------------------------------------------------------- what is not a price at all


#: TG-LioN's channel, verbatim, as center.sabamobela.com held them on 2026-11-29: every open
#: *parse_failed* alert there, and not one of them a price -- a reward, a leaders' contest and a
#: bulk-sale advert. Each has a dollar figure; none has a country.
TGLION_PROSE = [
    "I only received $5, which means I'm not among the top 100 leaders 😟",
    "✈ The total amount to be distributed among the buy and sell leaders is $4100. This will be "
    "divided into $2050 for the sell leaders and $2050 for the buy leaders",
    "Available in bulk. Spam pieces. Price $0.18. Minimum purchase 1000 sessions (If you buy "
    "more than 3000 pieces, the price will be only $0.15)",
]


def _tglion(session: Session) -> Buyer:
    buyer = Buyer(
        key="tglion",
        display_name="TG-LioN | API",
        bot_handle="@TGLionAPI_bot",
        transport=Transport.BOT_CHAT,
    )
    session.add(buyer)
    session.flush()
    return buyer


@pytest.mark.parametrize("line", TGLION_PROSE)
def test_a_dollar_figure_with_no_country_is_prose_not_an_unreadable_price(line):
    """The rule was always *a currency mark and a dial code*; the pattern took any dollar figure,
    so a buyer's channel talking about money reached the operator as price lines the parser could
    not read -- every one of them, on center, on the day this was found."""
    result = parse_price_list(line)

    assert result.quotes == [] and result.unparsed == []
    assert not looks_like_price(line)


def test_what_meant_to_be_a_price_is_still_reported():
    """The other half of the rule. A figure beside a calling code that does not read is a line
    to look at, and so is BOT - STAR's price line arriving without the country above it."""
    assert parse_price_list("+212 Morocco 0.30$").unparsed == ["+212 Morocco 0.30$"]
    assert looks_like_price("🇷🇺+380 RU → $1"), "misread, not prose: +380 is Ukraine"
    orphan = "[ $0.7 | Quantity: +300000 ]"
    assert parse_price_list(orphan).unparsed == [orphan], "its country is another line, by design"


@pytest.mark.parametrize("line", ["🇲🇦+212 MA → $0.0", "🇪🇬EG +20 → $0.0"])
def test_a_price_of_nothing_is_read_and_is_not_a_price(line):
    """BOT - STAR's ``/cap`` and TG GET's print a country at ``$0.0``. Read as a price it was one
    on the books, at zero: drawn *unreadable* by the Prices page's own guard, and there for
    routing to rank. A buyer that pays nothing for a country is not buying it. The line reads
    whole, so it is no complaint either."""
    assert parse_line(line) is None
    result = parse_price_list(line)
    assert result.quotes == [] and result.unparsed == []


def test_a_country_priced_at_nothing_is_delisted_not_booked_at_zero(session):
    """center.sabamobela.com held BOT - STAR's Morocco at 0 cents, from ``🇲🇦+212 MA → $0.0``.
    A whole list that prices a country at nothing has stopped buying it: the sweep delists it
    quietly, keeps what it last paid (B19), and lists it again when a price comes back (D67)."""
    buyer = _botstar(session)

    def answer(morocco: str):
        return pricing.ingest_price_list(
            session,
            buyer,
            f"🇫🇰+500 FK → $8\n🇲🇦+212 MA → ${morocco}",
            source="command",
            full_list=True,
        )

    answer("0.30")
    report = answer("0.0")

    morocco = session.scalar(
        select(BuyerCountryPrice).where(
            BuyerCountryPrice.buyer_id == buyer.id, BuyerCountryPrice.country_iso == "ma"
        )
    )
    assert morocco.delisted_at is not None, "a buyer paying nothing is not buying"
    assert morocco.price_cents == 30, "what it last paid stays on the row, never a zero"
    assert report.delisted == ["ma"] and report.unparsed == []
    codes = session.scalars(select(PriceAlert.code).where(PriceAlert.buyer_id == buyer.id)).all()
    assert codes == ["delisted"], "a delisting, and no line that could not be read"

    answer("0.35")

    session.refresh(morocco)
    assert (morocco.delisted_at, morocco.price_cents) == (None, 35), "back, at its new price"


def test_an_alert_about_prose_retires_though_its_post_has_scrolled_away(session):
    """The three alerts on center were TG-LioN's channel posts. They come back in no later pass
    and will never parse, so neither of the two ways an alert already retired would ever have
    answered them; the rule knowing they are not prices does. A line still unreadable keeps
    its alert."""
    buyer = _tglion(session)
    still_wrong = "🇷🇺+380 RU → $1"
    for line in [*TGLION_PROSE, still_wrong]:
        session.add(PriceAlert(buyer_id=buyer.id, code="parse_failed", detail=line))
    session.flush()

    pricing.ingest_price_list(
        session, buyer, "[🇺🇿]+998–UZ: 0.40$", source="command", full_list=True
    )

    open_alerts = session.scalars(
        select(PriceAlert.detail).where(
            PriceAlert.buyer_id == buyer.id, PriceAlert.acknowledged_at.is_(None)
        )
    ).all()
    assert open_alerts == [still_wrong]
