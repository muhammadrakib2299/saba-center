# ruff: noqa: F811 — see the import of `env` below
"""Routing recommends by price and capacity; arming a buyer for live runs is not its business
(`docs/TODO.md`, the whole-project read, finding 5).

``BuyerQuote.live_runs_enabled`` was filled in by ``pricing.quotes_for`` and read by nothing —
neither ``routing._blocked_reason`` nor ``readiness`` asked it, so the two agreed, and the next
reader had to prove that on purpose. Read it, or delete it.

Deleted, because routing answers *who pays most for this country*, and that answer still matters
for a buyer whose live runs are off: a hand sale to it is a sale, and Inventory's *worth* counts
it. The switch is enforced where a run is armed — ``run_offers`` refuses, and the Sell dialog names
it as a live blocker — not by routing quietly dropping the buyer.
"""

from __future__ import annotations

from dataclasses import fields

from sqlalchemy import select
from test_run_offers_end_to_end import env  # noqa: F401 — the scratch database, reused

from app.server.domain.routing import BuyerQuote, best_buyer
from app.server.domain.states import Transport
from app.server.infra.db import utcnow
from app.server.infra.models import Buyer, BuyerCountryPrice
from app.server.services import pricing


def test_the_quote_carries_no_switch_that_nothing_reads():
    assert "live_runs_enabled" not in {field.name for field in fields(BuyerQuote)}


def test_a_buyer_with_live_runs_off_still_prices_its_country(env):
    """The decision this file records — a guard, so routing never starts dropping it silently."""
    with env["sf"]() as session:
        for key, cents, live in (("tglion", 45, False), ("tg_get2", 40, True)):
            buyer = Buyer(
                key=key,
                display_name=key,
                bot_handle=f"@{key}_bot",
                active=True,
                live_runs_enabled=live,
                transport=Transport.BOT_CHAT,
            )
            session.add(buyer)
            session.flush()
            session.add(
                BuyerCountryPrice(
                    buyer_id=buyer.id, country_iso="mx", price_cents=cents, observed_at=utcnow()
                )
            )
        session.commit()

    with env["sf"]() as session:
        quotes = pricing.quotes_for(session, ["mx"])
        pick = best_buyer("mx", quotes["mx"])
        assert pick.buyer_key == "tglion" and pick.price_cents == 45
        assert session.scalar(select(Buyer.live_runs_enabled).where(Buyer.key == "tglion")) is False
