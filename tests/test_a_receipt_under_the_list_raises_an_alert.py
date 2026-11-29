# ruff: noqa: F811 — see the import of `env` below
"""The listed price is recorded, and a low receipt raises an alert (**D141**, the owner,
2026-11-18).

TG GET and TG-LioN ask for the login code before they quote anything: the receipt names the
price, and any positive figure is accepted — the account is signed out on it (**D29**). The
price the operator was shown when the number went was stored nowhere: `sell_runs.expected_
revenue_cents` and `routing_reason` are never written, a hand sale keeps the list price in
`quoted_price_cents` and a run sale keeps the receipt's there. So a buyer that listed $0.80 and
receipted $0.40 was a sale like any other, and nothing anywhere said so.

Now the offer carries ``listed_price_cents`` from pre-flight, and a receipt below it by more
than the price-drop threshold (Site Settings, ``price_drop_alert_percent``) writes a price alert
of its own code, which the bell shows. Nothing is priced, ranked, sent or signed out
differently: the sale is the receipt's, as before.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from test_run_offers_end_to_end import _offer, _run, _seed, env, tglion_receipt  # noqa: F401

from app.server.infra.db import utcnow
from app.server.infra.models import Buyer, BuyerCountryPrice, PriceAlert, Sale
from app.server.services import notifications

PHONE = "526862462272"


def _listed(env, cents: int) -> None:
    with env["sf"]() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == "tglion"))
        session.add(
            BuyerCountryPrice(
                buyer_id=buyer.id, country_iso="MX", price_cents=cents, observed_at=utcnow()
            )
        )
        session.commit()


def _alerts(env) -> list[PriceAlert]:
    with env["sf"]() as session:
        return list(
            session.scalars(select(PriceAlert).where(PriceAlert.code == "receipt_below_list"))
        )


@pytest.mark.asyncio
async def test_the_price_the_operator_was_shown_is_on_the_offer(env):
    token = _seed(env, scripts={PHONE: [tglion_receipt(PHONE, price="0.75")]})
    _listed(env, 80)

    outcome = await _run(env, token, [PHONE])

    assert outcome.stop_reason == "completed"
    with env["sf"]() as session:
        offer = _offer(session, PHONE)
        assert offer.listed_price_cents == 80, "the price shown was stored nowhere"
        assert offer.quoted_price_cents == 75, "the receipt's own figure, as before"
    assert _alerts(env) == [], "6% under the list is not an alert"


@pytest.mark.asyncio
async def test_a_receipt_far_under_the_list_raises_an_alert_and_changes_nothing_else(env):
    token = _seed(env, scripts={PHONE: [tglion_receipt(PHONE, price="0.40")]})
    _listed(env, 80)

    outcome = await _run(env, token, [PHONE])

    assert outcome.stop_reason == "completed"
    assert env["gw"].logged_out == [PHONE], "the receipt is accepted, as it always was (D29)"
    alerts = _alerts(env)
    assert len(alerts) == 1, "a receipt at half the list raised nothing"
    (alert,) = alerts
    assert (alert.from_cents, alert.to_cents, alert.country_iso) == (80, 40, "MX")
    assert "50%" in alert.detail
    with env["sf"]() as session:
        sale = session.scalar(select(Sale))
        assert sale.price_cents == 40 and sale.quoted_price_cents == 40, "no price is changed"
        notice = next(
            n for n in notifications.collect(session) if n["key"] == "receipts_below_list"
        )
        assert notice["alert_ids"] == [alert.id], "read in the bell, it is acknowledged"


@pytest.mark.asyncio
async def test_no_listed_price_is_no_alert(env):
    token = _seed(env, scripts={PHONE: [tglion_receipt(PHONE, price="0.40")]})

    await _run(env, token, [PHONE])

    with env["sf"]() as session:
        assert _offer(session, PHONE).listed_price_cents is None
    assert _alerts(env) == []
