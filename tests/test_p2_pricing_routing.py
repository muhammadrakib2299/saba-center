"""P2: reading prices and choosing where stock goes.

The parsers are tested against the buyers' captured lists, including the awkward parts —
`→ Full` inline, an en dash, `$0.0`, and calling codes shared by several countries.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from app.server.domain.price_parsers import parse_line, parse_price_list
from app.server.domain.routing import BuyerQuote, best_buyer, plan
from app.server.domain.states import Capacity
from app.server.infra.db import session_scope
from app.server.infra.models import Buyer, BuyerCountryPrice, CountryCapacity, PriceAlert
from app.server.services import buyers as buyers_service
from app.server.services import pricing

FIXTURES = Path(__file__).parent / "fixtures" / "prices"


class TestParsers:
    def test_tglion_list_line(self) -> None:
        """TG-Lion brackets its flags. Stripping the flag leaves ``[]`` in front of the
        ``+``, and an anchored pattern then matches nothing — which is exactly how the
        whole list read as zero prices *and* zero complaints for a day."""
        quote = parse_line("[🇺🇿]+998–UZ: 0.40$")
        assert (quote.country_iso, quote.dial_code, quote.price_cents) == ("uz", "+998", 40)
        assert quote.capacity is Capacity.OPEN

    def test_tglion_full_marker_is_capacity_not_price(self) -> None:
        """N17: TG-Lion publishes capacity inside the price list."""
        quote = parse_line("[🇰🇬]+996–KG: 0.80$ → Full")
        assert quote.price_cents == 80
        assert quote.capacity is Capacity.FULL

    def test_a_nanp_area_code_is_agreement_not_disagreement(self) -> None:
        """TG-Lion prints Puerto Rico as ``+1787`` and Bermuda as ``+14``. The letters are
        unambiguous and ``+1`` is still the prefix, so rejecting these would drop two real
        prices to guard against a misread that cannot happen."""
        assert parse_line("[🇵🇷]+1787–PR: 0.45$").country_iso == "pr"
        assert parse_line("[🇵🇷]+1787–PR: 0.45$").dial_code == "+1"
        assert parse_line("[🇧🇲]+14–BM: 0.40$").country_iso == "bm"

    def test_tg_get2_cap_line(self) -> None:
        quote = parse_line("🇽🇰XK +383 → $1")
        assert (quote.country_iso, quote.price_cents) == ("xk", 100)

    def test_channel_line_reads_the_iso_out_of_the_flag(self) -> None:
        """+7 is both RU and KZ; the flag emoji carries the letters, so it is not a guess."""
        quote = parse_line("+7 | 🇷🇺 | Russia | 1.4$")
        assert (quote.country_iso, quote.dial_code, quote.price_cents) == ("ru", "+7", 140)

    def test_channel_line_with_an_unambiguous_code(self) -> None:
        quote = parse_line("+968 | 🇴🇲 | Oman | 1$")
        assert (quote.country_iso, quote.price_cents) == ("om", 100)

    def test_the_same_columns_in_a_different_order_are_the_same_line(self) -> None:
        """NewOne puts the flag last where TG-Lion puts the amount last. Counting from
        either end reads one of them and silently rejects the other, which is why NewOne
        had 68 unreadable lines and not a single price."""
        quote = parse_line("+964 | Iraq | 2.00$ | 🇮🇶")
        assert (quote.country_iso, quote.dial_code, quote.price_cents) == ("iq", "+964", 200)

    def test_channel_prints_the_dial_code_without_a_plus(self) -> None:
        """TG-Lion's price channel drops the ``+``: ``62 | 🇮🇩 | Indonesia | 0.20$``. The pipe
        reader must still find the dial code, and the leading-junk trim must not eat it (a bare
        digit is not junk here). Without this, every channel line was silently discarded — not
        even filed as unreadable — so the channel published nothing at all."""
        quote = parse_line("62 | 🇮🇩 | Indonesia | 0.20$")
        assert quote is not None
        assert (quote.country_iso, quote.dial_code, quote.price_cents) == ("id", "+62", 20)
        # No flag either, but a code that belongs to exactly one country still resolves.
        bare = parse_line("977 | Nepal | 0.35$")
        assert bare is not None and (bare.country_iso, bare.price_cents) == ("np", 35)
        # The rule of dashes the channel pads posts with is not a price and is not flagged.
        result = parse_price_list("62 | 🇮🇩 | Indonesia | 0.20$\n+----------+----------+---------|")
        assert [q.country_iso for q in result.quotes] == ["id"]
        assert result.unparsed == []

    def test_a_dial_code_that_disagrees_with_its_iso_is_rejected(self) -> None:
        """A misread price routes stock to the wrong buyer, so disagreement fails closed."""
        assert parse_line("[🇪🇸]+998–ES: 1$") is None
        assert parse_line("ES +998 → $1") is None
        assert parse_line("+998 | Spain | 1$ | 🇪🇸") is None

    def test_a_stray_leading_glyph_does_not_sink_the_line(self) -> None:
        """TG GET posts ``💩IL +972 → $0.20`` — a bare emoji before the ISO letters.

        The glyph is not a flag (which would be stripped) and not a country code; before the
        fix it broke the ``^ISO`` anchor and the line, a clear $0.20 for Israel, was filed as
        *unreadable* and shown three times on the Prices screen. Leading non-letter, non-\``+``
        junk is now trimmed, so the price reads.
        """
        quote = parse_line("💩IL +972 → $0.20")
        assert quote is not None
        assert (quote.country_iso, quote.dial_code, quote.price_cents) == ("il", "+972", 20)
        # A pipe line with a leading bullet reads too.
        pipe = parse_line("• +370 | Lithuania | 0.85$ | 🇱🇹")
        assert pipe is not None and (pipe.country_iso, pipe.price_cents) == ("lt", 85)

    def test_zero_is_a_price_and_not_a_missing_one(self) -> None:
        quote = parse_line("🇪🇬EG +20 → $0.0")
        assert quote is not None and quote.price_cents == 0

    def test_prose_is_ignored_silently(self) -> None:
        assert parse_line("We buy from you → (Video)") is None
        assert parse_line("") is None

    def test_a_country_with_no_dial_code_is_skipped_without_complaint(self) -> None:
        """TG GET prices thirteen flag-only territories at ``+0`` — Antarctica, the EU, the
        UN. No phone number can carry one, so they are not a misread and flagging them just
        buries the lines that are."""
        result = parse_price_list("🇦🇶AQ +0 → $1\n🇺🇳UN +0 → $0.70\n🇽🇰XK +383 → $1")
        assert [q.country_iso for q in result.quotes] == ["xk"]
        assert result.unparsed == []

    def test_the_captured_lists_parse(self) -> None:
        for path in sorted(FIXTURES.glob("*.txt")):
            result = parse_price_list(path.read_text(encoding="utf-8"))
            assert result.ok, f"{path.name} produced no prices"
            assert not result.unparsed, f"{path.name}: {result.unparsed}"

    def test_the_real_tglion_list_prices_match_what_was_observed(self) -> None:
        result = parse_price_list((FIXTURES / "tglion_list_sell.txt").read_text(encoding="utf-8"))
        prices = {q.country_iso: q.price_cents for q in result.quotes}
        assert len(result.quotes) == 184
        assert prices["es"] == 100
        assert prices["sy"] == 20
        assert prices["de"] == 130
        assert prices["fk"] == 800
        assert prices["pr"] == 45  # published as +1787
        full = {q.country_iso for q in result.quotes if q.capacity is Capacity.FULL}
        assert {"kg", "br", "bs", "om"} <= full
        assert "tr" not in full  # 0.80$ and open on 2026-08-25

    def test_the_real_newone_channel_prices_match(self) -> None:
        result = parse_price_list((FIXTURES / "newone_channel.txt").read_text(encoding="utf-8"))
        prices = {q.country_iso: q.price_cents for q in result.quotes}
        assert prices["iq"] == 200  # last post wins; the country moved 2.85 → 2.00 in a day
        assert prices["ua"] == 160
        assert prices["la"] == 75

    def test_the_real_tg_get2_list_prices_match(self) -> None:
        result = parse_price_list((FIXTURES / "tg_get2_cap.txt").read_text(encoding="utf-8"))
        prices = {q.country_iso: q.price_cents for q in result.quotes}
        assert prices["es"] == 75
        assert prices["sy"] == 55
        assert prices["ua"] == 160
        assert prices["eg"] == 0

    def test_an_unreadable_price_line_is_reported_not_swallowed(self) -> None:
        result = parse_price_list("[🇪🇸]+34–ES: 1$\nsomething +99 that looks like 0.50$ but is not")
        assert len(result.quotes) == 1
        assert len(result.unparsed) == 1


class TestRouting:
    def test_the_highest_payer_wins(self) -> None:
        rec = best_buyer(
            "sy",
            [
                BuyerQuote("tglion", 20, Capacity.OPEN, 60),
                BuyerQuote("tg_get2", 55, Capacity.OPEN, 60),
            ],
        )
        assert rec.buyer_key == "tg_get2"
        assert rec.price_cents == 55
        assert "0.35 more" in rec.reason

    def test_a_full_country_is_not_offered(self) -> None:
        rec = best_buyer(
            "es",
            [
                BuyerQuote("tglion", 100, Capacity.FULL, 60),
                BuyerQuote("tg_get2", 75, Capacity.OPEN, 60),
            ],
        )
        assert rec.buyer_key == "tg_get2"

    def test_a_stale_price_is_refused(self) -> None:
        rec = best_buyer(
            "es",
            [BuyerQuote("tglion", 100, Capacity.OPEN, price_age_seconds=48 * 3600)],
            max_price_age_seconds=6 * 3600,
        )
        assert rec.buyer_key is None
        assert rec.alternatives[0]["blocked_reason"].endswith("min old")

    def test_reasons_are_attached_to_every_alternative(self) -> None:
        rec = best_buyer(
            "gb",
            [
                BuyerQuote("tglion", 35, already_offered=True),
                BuyerQuote("tg_get2", 40, Capacity.OPEN, 60),
                BuyerQuote("botstar", 90, active=False),
            ],
        )
        assert rec.buyer_key == "tg_get2"
        reasons = {a["buyer"]: a["blocked_reason"] for a in rec.alternatives}
        assert reasons["tglion"] == "already offered"
        assert reasons["botstar"] == "buyer inactive"

    def test_ties_break_on_the_historical_sold_rate(self) -> None:
        rec = best_buyer(
            "fj",
            [
                BuyerQuote("tglion", 50, Capacity.OPEN, 60, sold_rate=0.4),
                BuyerQuote("tg_get2", 50, Capacity.OPEN, 60, sold_rate=0.9),
            ],
        )
        assert rec.buyer_key == "tg_get2"

    def test_the_operators_real_stock_routes_to_more_money(self) -> None:
        """The number that justifies the whole price engine.

        Stock and prices are the ones captured on 2026-08-24.
        """
        stock = {
            "es": 7,
            "cu": 5,
            "fj": 5,
            "gb": 3,
            "sy": 3,
            "cv": 2,
            "ba": 1,
            "de": 1,
            "fr": 1,
            "mx": 1,
            "sr": 1,
            "ua": 1,
        }
        tglion = {
            "es": 100,
            "cu": 30,
            "fj": 50,
            "gb": 35,
            "sy": 20,
            "cv": 60,
            "ba": 60,
            "de": 130,
            "fr": 70,
            "mx": 45,
            "sr": 70,
            "ua": 60,
        }
        tgget = {
            "es": 75,
            "cu": 35,
            "fj": 50,
            "gb": 40,
            "sy": 55,
            "cv": 55,
            "ba": 50,
            "de": 100,
            "fr": 90,
            "mx": 40,
            "sr": 70,
            "ua": 160,
        }

        quotes = {
            iso: [
                BuyerQuote("tglion", tglion[iso], Capacity.OPEN, 60),
                BuyerQuote("tg_get2", tgget[iso], Capacity.OPEN, 60),
            ]
            for iso in stock
        }
        _rows, routed = plan(stock, quotes)

        all_tglion = sum(tglion[iso] * n for iso, n in stock.items())
        all_tgget = sum(tgget[iso] * n for iso, n in stock.items())

        assert all_tglion == 1820  # $18.20
        assert all_tgget == 1855  # $18.55
        assert routed == 2085  # $20.85
        assert routed > max(all_tglion, all_tgget)
        assert round((routed / max(all_tglion, all_tgget) - 1) * 100) == 12


class TestPriceIngest:
    @pytest.fixture()
    def seeded(self, data_dir: Path):
        with session_scope() as session:
            buyers_service.seed_buyers(session)

    def _ingest(self, text: str, key: str = "tglion"):
        with session_scope() as session:
            buyer = buyers_service.get_buyer(session, key)
            return pricing.ingest_price_list(session, buyer, text)

    def test_prices_are_stored_and_historied(self, seeded) -> None:
        report = self._ingest("🇪🇸+34–ES: 1$\n🇸🇾+963–SY: 0.20$")
        assert report.parsed == 2
        assert report.updated == 2

        with session_scope() as session:
            rows = {r.country_iso: r for r in session.scalars(select(BuyerCountryPrice))}
            assert rows["es"].price_cents == 100
            assert rows["sy"].price_cents == 20

    def test_full_creates_a_capacity_record_with_an_expiry(self, seeded) -> None:
        self._ingest("🇰🇬+996–KG: 0.80$ → Full")
        with session_scope() as session:
            row = session.scalar(select(CountryCapacity))
            assert row.country_iso == "kg"
            assert row.reopen_after_at is not None

    def test_a_country_reopening_clears_its_capacity_block(self, seeded) -> None:
        self._ingest("🇰🇬+996–KG: 0.80$ → Full")
        self._ingest("🇰🇬+996–KG: 0.80$")
        with session_scope() as session:
            assert session.scalar(select(CountryCapacity)) is None

    def test_a_big_drop_raises_an_alert(self, seeded) -> None:
        self._ingest("🇪🇸+34–ES: 1$")
        report = self._ingest("🇪🇸+34–ES: 0.40$")
        assert any(a["code"] == "price_drop" for a in report.alerts)
        with session_scope() as session:
            alert = session.scalar(select(PriceAlert).where(PriceAlert.code == "price_drop"))
            assert (alert.from_cents, alert.to_cents) == (100, 40)

    def test_an_unreadable_line_never_overwrites_a_good_price(self, seeded) -> None:
        """B29 — the rule that makes a bad feed harmless."""
        self._ingest("🇪🇸+34–ES: 1$")
        report = self._ingest("ES +999 → $0.05")  # dial code disagrees; must be rejected

        assert report.updated == 0
        with session_scope() as session:
            row = session.scalar(select(BuyerCountryPrice))
            assert row.price_cents == 100  # unchanged

    def test_the_matrix_reports_expected_revenue_and_blocked_cells(self, seeded) -> None:
        with session_scope() as session:
            tglion = buyers_service.get_buyer(session, "tglion")
            pricing.ingest_price_list(session, tglion, "🇪🇸+34–ES: 1$\n🇸🇾+963–SY: 0.20$")
            tgget = buyers_service.get_buyer(session, "tg_get2")
            pricing.ingest_price_list(session, tgget, "🇪🇸ES +34 → $0.75\n🇸🇾SY +963 → $0.55")

        with session_scope() as session:
            grid = pricing.matrix(session, {"es": 7, "sy": 3})

        by_country = {row["country"]: row for row in grid["countries"]}
        assert by_country["es"]["best_buyer"] == "tglion"
        assert by_country["sy"]["best_buyer"] == "tg_get2"
        assert grid["expected_total_cents"] == 7 * 100 + 3 * 55


# ------------------------------------------------- when a buyer stops buying a country
#
# Observed 2026-08-25 (SESSION.md §24): TG GET dropped CU, FJ and GB — 13 of the operator's
# 31 accounts — having bought Cuba at $0.35 in §15. Not buying is a different fact from
# paying less, and the stale row would keep routing stock to a buyer that has said no.


def _buyer(session, key="tg_get2", **kw):
    from app.server.infra.models import Buyer

    row = Buyer(key=key, display_name=key, bot_handle=f"@{key}", peer_id=1, active=True, **kw)
    session.add(row)
    session.flush()
    return row


def test_a_country_missing_from_a_full_list_is_delisted(data_dir) -> None:
    from app.server.infra.models import BuyerCountryPrice
    from app.server.services import pricing

    with session_scope() as session:
        buyer = _buyer(session)
        pricing.ingest_price_list(session, buyer, "CU +53 → $0.35\nES +34 → $0.75", full_list=True)

    with session_scope() as session:
        rows = {r.country_iso: r for r in session.scalars(select(BuyerCountryPrice))}
        assert rows["cu"].delisted_at is None

    # The next complete list simply does not mention Cuba any more.
    with session_scope() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == "tg_get2"))
        report = pricing.ingest_price_list(session, buyer, "ES +34 → $0.75", full_list=True)
        assert report.delisted == ["cu"]

    with session_scope() as session:
        rows = {r.country_iso: r for r in session.scalars(select(BuyerCountryPrice))}
        assert rows["cu"].delisted_at is not None, "Cuba is no longer bought"
        assert rows["cu"].price_cents == 35, "but what they used to pay is still on record"
        assert rows["es"].delisted_at is None


def test_a_partial_paste_never_delists_anything(data_dir) -> None:
    """A pasted fragment or a channel post is not evidence that everything missing is gone."""
    from app.server.infra.models import BuyerCountryPrice
    from app.server.services import pricing

    with session_scope() as session:
        buyer = _buyer(session)
        pricing.ingest_price_list(session, buyer, "CU +53 → $0.35\nES +34 → $0.75", full_list=True)

    with session_scope() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == "tg_get2"))
        report = pricing.ingest_price_list(session, buyer, "ES +34 → $0.80")  # default: partial
        assert report.delisted == []

    with session_scope() as session:
        rows = {r.country_iso: r for r in session.scalars(select(BuyerCountryPrice))}
        assert rows["cu"].delisted_at is None


def test_routing_will_not_quote_a_delisted_country(data_dir) -> None:
    """The whole point: a buyer that stopped listing a country must not win it on a stale price."""
    from app.server.services import pricing

    with session_scope() as session:
        dropped = _buyer(session, key="tg_get2")
        keeps = _buyer(session, key="tglion")
        pricing.ingest_price_list(session, dropped, "CU +53 → $0.35", full_list=True)
        pricing.ingest_price_list(session, keeps, "CU +53 → $0.30", full_list=True)

    with session_scope() as session:
        quotes = pricing.quotes_for(session, ["cu"])
        best = {q.buyer_key: q.price_cents for q in quotes["cu"]}
        assert best == {"tg_get2": 35, "tglion": 30}, "before: the higher bid wins"

    # tg_get2 publishes a complete list without Cuba.
    with session_scope() as session:
        dropped = session.scalar(select(Buyer).where(Buyer.key == "tg_get2"))
        pricing.ingest_price_list(session, dropped, "ES +34 → $0.75", full_list=True)

    with session_scope() as session:
        quotes = pricing.quotes_for(session, ["cu"])
        best = {q.buyer_key: q.price_cents for q in quotes["cu"]}
        assert best == {"tg_get2": None, "tglion": 30}, "after: only the buyer still listing it"


def test_a_country_that_comes_back_is_relisted(data_dir) -> None:
    from app.server.infra.models import BuyerCountryPrice
    from app.server.services import pricing

    with session_scope() as session:
        buyer = _buyer(session)
        pricing.ingest_price_list(session, buyer, "CU +53 → $0.35", full_list=True)
    with session_scope() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == "tg_get2"))
        pricing.ingest_price_list(session, buyer, "ES +34 → $0.75", full_list=True)
    with session_scope() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == "tg_get2"))
        report = pricing.ingest_price_list(
            session, buyer, "CU +53 → $0.40\nES +34 → $0.75", full_list=True
        )
        assert report.relisted == ["cu"]

    with session_scope() as session:
        rows = {r.country_iso: r for r in session.scalars(select(BuyerCountryPrice))}
        assert rows["cu"].delisted_at is None
        assert rows["cu"].price_cents == 40
