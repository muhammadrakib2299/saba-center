# ruff: noqa: F811 — see the import of `env` below
"""What a buyer says it still wants is honoured by every estimate (`docs/TODO.md`, the
whole-project read, finding 3 — and F5's fill, which is that finding done properly).

Buyers publish how many of a country they still want (``×5`` on the Prices page). It was parsed,
stored, drawn — and ``BuyerQuote`` had no quantity at all, so ``routing.plan()`` priced a country
as *best price × every account held*. Two costs: the Dashboard's worth, the Prices overview and
the Sell dialog's estimate **over-stated the money** whenever a buyer wanted fewer than were held;
and the plan sent a whole country to one buyer when the runner-up could take the rest.

Now the plan fills: the best buyer up to what it wants, then the next, best price first (the
sold-rate breaking a tie, as everywhere). What nobody wants right now earns nothing in the
estimate and is said. ``None`` — not published — is no limit, and never read as *none wanted*.
"""

from __future__ import annotations

from people import a_person
from sqlalchemy import select
from test_run_offers_end_to_end import (
    _seed,
    env,  # noqa: F401
    tglion_receipt,
)

from app.server.api.routes.selling import preview_run
from app.server.api.schemas import RunPreviewRequest
from app.server.domain.routing import BuyerQuote, plan
from app.server.domain.states import Transport
from app.server.infra.db import utcnow
from app.server.infra.models import Account, Buyer, BuyerCountryPrice
from app.server.services import pricing


def _quotes(*rows) -> dict[str, list[BuyerQuote]]:
    return {
        "mx": [
            BuyerQuote(key, cents, qty_wanted=wanted, sold_rate=rate)
            for key, cents, wanted, rate in rows
        ]
    }


# ------------------------------------------------------------------------- plan()


def test_the_best_buyer_takes_what_it_wants_and_the_next_takes_the_rest():
    rows, total = plan({"mx": 40}, _quotes(("tglion", 45, 5, None), ("tg_get2", 40, None, None)))

    (row,) = rows
    assert row.buyer_key == "tglion" and row.price_cents == 45, "still the recommendation"
    assert [(s.buyer_key, s.count, s.price_cents) for s in row.allocation] == [
        ("tglion", 5, 45),
        ("tg_get2", 35, 40),
    ]
    assert row.expected_cents == total == 5 * 45 + 35 * 40, "not 40 × 45"
    assert row.unplaced == 0
    assert "wants 5 of 40" in row.reason and "35 to tg_get2" in row.reason


def test_what_nobody_wants_now_earns_nothing_and_is_said():
    rows, total = plan({"mx": 40}, _quotes(("tglion", 45, 5, None), ("tg_get2", 40, 10, None)))

    (row,) = rows
    assert [(s.buyer_key, s.count) for s in row.allocation] == [("tglion", 5), ("tg_get2", 10)]
    assert total == 5 * 45 + 10 * 40
    assert row.unplaced == 25
    assert "25 wanted by nobody now" in row.reason


def test_a_quantity_nobody_published_is_no_limit():
    """The guard: ``None`` is *not said*, never *none wanted* — the estimate is as it was."""
    rows, total = plan({"mx": 40}, _quotes(("tglion", 45, None, None), ("tg_get2", 40, None, None)))

    (row,) = rows
    assert [(s.buyer_key, s.count) for s in row.allocation] == [("tglion", 40)]
    assert total == 40 * 45 and row.unplaced == 0
    assert "wants" not in row.reason


def test_the_fill_breaks_a_price_tie_by_sold_rate_like_the_recommendation():
    rows, _total = plan({"mx": 12}, _quotes(("botstar", 45, 10, 0.6), ("tglion", 45, 10, 0.9)))

    (row,) = rows
    assert row.buyer_key == "tglion"
    assert [(s.buyer_key, s.count) for s in row.allocation] == [("tglion", 10), ("botstar", 2)]


# ------------------------------------------------------------ the screens that read it


def _buyer_prices(env, *rows) -> None:
    """``(key, iso, cents, wanted, delisted)`` — onto the buyers `_seed` made, or new ones."""
    with env["sf"]() as session:
        for key, iso, cents, wanted, delisted in rows:
            buyer = session.scalar(select(Buyer).where(Buyer.key == key))
            if buyer is None:
                buyer = Buyer(
                    key=key,
                    display_name=key,
                    bot_handle=f"@{key}_bot",
                    active=True,
                    transport=Transport.BOT_CHAT,
                )
                session.add(buyer)
                session.flush()
            session.add(
                BuyerCountryPrice(
                    buyer_id=buyer.id,
                    country_iso=iso,
                    price_cents=cents,
                    qty_wanted=wanted,
                    observed_at=utcnow(),
                    delisted_at=utcnow() if delisted else None,
                )
            )
        session.commit()


def test_the_overview_is_honest_about_what_will_be_taken(env):
    _seed(env, scripts={})
    _buyer_prices(env, ("tglion", "mx", 45, 5, False), ("tg_get2", "mx", 40, None, False))

    with env["sf"]() as session:
        quotes = pricing.quotes_for(session, ["mx"])
        assert {q.buyer_key: q.qty_wanted for q in quotes["mx"]} == {"tglion": 5, "tg_get2": None}
        grid = pricing.matrix(session, {"mx": 40})

    assert grid["expected_total_cents"] == 5 * 45 + 35 * 40
    (country,) = grid["countries"]
    assert country["allocation"] == [
        {"buyer": "tglion", "count": 5, "price_cents": 45},
        {"buyer": "tg_get2", "count": 35, "price_cents": 40},
    ]
    assert country["unplaced"] == 0
    assert {b["buyer"]: b["qty_wanted"] for b in country["per_buyer"]} == {
        "tglion": 5,
        "tg_get2": None,
    }


def test_the_sell_dialog_estimates_what_this_buyer_wants_and_names_the_rest(env):
    phones = [f"52155123400{n:02d}" for n in range(8)]
    _seed(env, scripts={phone: [tglion_receipt(phone)] for phone in phones})
    with env["sf"]() as session:  # the rig seeds "MX"; every live table holds lowercase codes
        for account in session.scalars(select(Account)):
            account.country_iso = "mx"
        session.commit()
    # MX: the buyer wants 5 of the 8 ticked. CO: a price the buyer has since delisted.
    _buyer_prices(env, ("tglion", "mx", 45, 5, False), ("tglion", "co", 90, None, True))

    with env["sf"]() as session:
        out = preview_run(
            RunPreviewRequest(buyer="tglion", phones=phones, dry_run=True),
            session=session,
            principal=a_person(),
        )

    assert out.count == 8
    assert out.expected_revenue_cents == 5 * 45, "what TG-LioN said it wants, not all eight"
    assert any("wants 5 MX" in line and "3 more" in line for line in out.warnings), out.warnings


def test_a_delisted_price_is_not_money_in_the_estimate(env):
    phones = ["5715512340001", "5715512340002"]
    _seed(env, scripts={phone: [] for phone in phones})
    with env["sf"]() as session:
        for account in session.scalars(select(Account)):
            account.country_iso = "co"
        session.commit()
    _buyer_prices(env, ("tglion", "co", 90, None, True))

    with env["sf"]() as session:
        out = preview_run(
            RunPreviewRequest(buyer="tglion", phones=phones, dry_run=True),
            session=session,
            principal=a_person(),
        )

    assert out.expected_revenue_cents == 0, "the buyer stopped listing CO"
    assert any("no price for co" in line for line in out.warnings), out.warnings
