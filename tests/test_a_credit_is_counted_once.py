# ruff: noqa: F811 — see the import of `env` below
"""A credit is counted once (**B19**): the figure booked first stays, a correction is its own row,
and every screen that shows the money reads the two together.

``reconciliation._finalize_sale`` did both halves of two different designs at once. It wrote the
credit's difference from the receipt as a ``SaleAdjustment`` **and** overwrote
``sale.price_cents`` with the credit. Every figure that honours B19 — the Sales row's *net*, the
Sales summary's net, the Dashboard's *earned* — adds the adjustments to the price, so a receipt
of 0.45 credited at 0.50 read **0.55**: the difference counted twice. The figures that ignore
adjustments — *received* and *pending* on the Sales page, the run's own tally, the buyer card,
the bell — read the credit only by the accident of that overwrite, and an operator's own
correction (``POST /sales/{id}/adjust``, the one B19 was written for) never reached them at all.

Now the credit is restated through ``ledger.restate`` — the booked figure stays, the difference
is one row, measured against the *net* — and the money readers read ``ledger.net_sql()``.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

# The end-to-end rig, reused — imported as the top-level module pytest loads it as, never via
# `tests.…` (see `test_sign_out_at_end_of_batch.py`). `env` is a fixture (F811).
from test_run_offers_end_to_end import (
    _run,
    _seed,
    env,  # noqa: F401
    tglion_credit,
    tglion_receipt,
)

from app.server.api.routes.buyers import _to_out
from app.server.api.routes.sales import adjust_sale, list_sales, summary
from app.server.api.schemas import SaleAdjustRequest
from app.server.infra.models import Buyer, Offer, Sale, SaleAdjustment, SellRun
from app.server.services import ledger, notifications, reporting
from app.server.services.reconciliation import ingest
from app.server.services.selling import booked_by_run

A = "526862462272"


def _credit(env, text: str) -> None:
    with env["sf"]() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == "tglion"))
        report = ingest(session, buyer, [text], actor="test")
        assert report.events_parsed == 1
        session.commit()


def _adjustments(session, sale: Sale) -> list[int]:
    return list(
        session.scalars(
            select(SaleAdjustment.delta_cents)
            .where(SaleAdjustment.sale_id == sale.id)
            .order_by(SaleAdjustment.id)
        )
    )


def _every_money_figure(session, run_id: int) -> dict[str, int]:
    """The same sale's money, as each screen that shows it reads it."""
    buyer = session.scalar(select(Buyer).where(Buyer.key == "tglion"))
    totals = summary(from_=None, to=None, seller=None, session=session, _="test")
    (row,) = list_sales(session=session, _="test").items
    board = reporting.dashboard(session)
    return {
        "row net": row.net_cents,
        "summary net": totals.net_cents,
        "summary received": totals.verified_cents,
        "dashboard earned": board["earned_week_cents"],
        "dashboard received": board["verified_week_cents"],
        "run earned": session.get(SellRun, run_id).earned_cents,
        "run booked": booked_by_run(session, [run_id])[run_id][1],
        "buyer card": _to_out(session, buyer).revenue_cents,
    }


@pytest.mark.asyncio
async def test_a_credit_above_the_receipt_is_counted_once_everywhere(env):
    """Receipt 0.45, credit 0.50, eighteen hours later: the sale is worth 0.50 on every screen."""
    token = _seed(env, scripts={A: [tglion_receipt(A, price="0.45")]})
    outcome = await _run(env, token, [A])
    assert outcome.stop_reason == "completed", outcome.offers[0].detail

    _credit(env, tglion_credit(A, price="0.50"))

    with env["sf"]() as session:
        sale = session.scalar(select(Sale))
        assert sale.verified_at is not None
        assert sale.price_cents == 45, "B19: the figure booked first is never edited"
        assert _adjustments(session, sale) == [5], "the difference, once, as its own row"
        assert ledger.net_cents(session, sale) == 50
        offer = session.scalar(select(Offer).where(Offer.id == sale.offer_id))
        assert offer.price_cents == 50, "the offer shows what the buyer paid"

        figures = _every_money_figure(session, outcome.run_id)
        assert figures == dict.fromkeys(figures, 50), figures

        credited = [n for n in notifications.news(session) if n.key.startswith("credited:")]
        assert len(credited) == 1 and "$0.50" in credited[0].title, credited


@pytest.mark.asyncio
async def test_an_operator_correction_reaches_every_money_figure(env):
    """The adjust route is the correction B19 was written for, and half the screens ignored it."""
    token = _seed(env, scripts={A: [tglion_receipt(A), tglion_credit(A, price="0.45")]})
    outcome = await _run(env, token, [A])
    assert outcome.stop_reason == "completed", outcome.offers[0].detail

    with env["sf"]() as session:
        sale = session.scalar(select(Sale))
        assert sale.price_cents == 45 and sale.verified_at is not None
        adjust_sale(
            sale.id,
            SaleAdjustRequest(delta_cents=-5, reason="the buyer paid 0.40, not 0.45"),
            session=session,
            _="test",
        )
        session.commit()

    with env["sf"]() as session:
        figures = _every_money_figure(session, outcome.run_id)
        # The run's own tally is written when a run finishes or a buyer's word lands — not on
        # an operator's correction — so it is the one figure here allowed to lag. `booked`,
        # which every screen that shows a run reads, is computed live and must not.
        assert figures.pop("run earned") == 45
        assert figures == dict.fromkeys(figures, 40), figures


@pytest.mark.asyncio
async def test_a_credit_that_matches_a_corrected_net_adds_nothing(env):
    """Booked 0.45, corrected by hand to 0.40, then credited 0.40: nothing left to correct.

    Measured against the booked figure, the credit wrote a second −5 and the sale read 0.30.
    """
    token = _seed(env, scripts={A: [tglion_receipt(A, price="0.45")]})
    await _run(env, token, [A])
    with env["sf"]() as session:
        sale = session.scalar(select(Sale))
        adjust_sale(
            sale.id,
            SaleAdjustRequest(delta_cents=-5, reason="corrected by hand"),
            session=session,
            _="test",
        )
        session.commit()

    _credit(env, tglion_credit(A, price="0.40"))

    with env["sf"]() as session:
        sale = session.scalar(select(Sale))
        assert sale.verified_at is not None
        assert _adjustments(session, sale) == [-5]
        assert ledger.net_cents(session, sale) == 40


@pytest.mark.asyncio
async def test_a_credit_on_a_sale_with_no_figure_fills_the_blank(env):
    """A buyer that never named a figure booked nothing to protect: the credit is the figure.

    Written as a correction of a zero nobody said, the sale read 0.70 + 0.70.
    """
    token = _seed(env, scripts={A: [tglion_receipt(A, price="0.45")]})
    await _run(env, token, [A])
    with env["sf"]() as session:
        sale = session.scalar(select(Sale))
        sale.price_cents, sale.price_source = 0, ledger.UNSTATED
        session.commit()

    _credit(env, tglion_credit(A, price="0.70"))

    with env["sf"]() as session:
        sale = session.scalar(select(Sale))
        assert sale.price_cents == 70
        assert sale.price_source == "bot_field"
        assert _adjustments(session, sale) == []
        assert ledger.net_cents(session, sale) == 70
