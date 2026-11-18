# ruff: noqa: F811 — see the import of `env` below
"""One check for the Sell preview and the pre-flight (**D143**, the owner, 2026-11-18).

The preview (`selling.eligible`) asked a few of the pre-flight's questions and not the rest, so
it admitted numbers the run's pre-flight then stopped for free — never verified, verified too
long ago, no exit, an exit whose last dial never reached Telegram, the buyer's own prefix rule
for the country, a clear still owed. The Sell dialog's count, its *Worth* and the confirmation
the operator gave all covered numbers the run would not offer, and each one became an aborted
offer on the run's console.

Now both call one function (`selling.stop_for`): the preview takes exactly what the run will
offer and names every other number with the reason the pre-flight would have stopped it with.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from people import a_person
from sqlalchemy import func, select
from test_run_offers_end_to_end import _run, _seed, env, tglion_receipt  # noqa: F401

from app.server.api.routes import selling as selling_routes
from app.server.api.schemas import RunPreviewRequest
from app.server.domain.states import OfferState
from app.server.infra.db import utcnow
from app.server.infra.models import Account, Buyer, BuyerCountryPrice, Offer
from app.server.services import selling

READY = "526862462272"
NEVER, STALE, NO_EXIT, UNREACHABLE = (
    "5215500000001",
    "5215500000002",
    "5215500000003",
    "5215500000004",
)
PREFIX, CLEAR = "77015550000", "5215500000006"
ALL = [READY, NEVER, STALE, NO_EXIT, UNREACHABLE, PREFIX, CLEAR]


@pytest.fixture
def stock(env, monkeypatch):
    """Seven numbers; one the run would offer, and one of each free stop."""
    monkeypatch.setattr("app.server.services.scrubbing.automatic", lambda: True)
    _seed(env, scripts={phone: [tglion_receipt(phone)] for phone in ALL})
    with env["sf"]() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == "tglion"))
        rows = {a.phone: a for a in session.scalars(select(Account))}
        for account in rows.values():
            account.scrubbed_at = utcnow()  # cleared, but for the one below
        rows[NEVER].last_verified_at = None
        rows[STALE].last_verified_at = utcnow() - timedelta(days=60)
        rows[NO_EXIT].proxy_id = None
        rows[UNREACHABLE].verify_result = "unreachable"
        rows[PREFIX].country_iso = "KZ"  # TG-LioN takes only +77…, and this is +770…
        rows[CLEAR].scrubbed_at = None
        session.add_all(
            [
                BuyerCountryPrice(
                    buyer_id=buyer.id, country_iso="MX", price_cents=45, observed_at=utcnow()
                ),
                BuyerCountryPrice(
                    buyer_id=buyer.id,
                    country_iso="KZ",
                    price_cents=90,
                    required_prefix="+771",
                    observed_at=utcnow(),
                ),
            ]
        )
        session.commit()
    return env


def test_the_preview_takes_only_what_the_pre_flight_would_offer(stock):
    with stock["sf"]() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == "tglion"))
        taken, skipped = selling.eligible(session, buyer, ALL)

        assert [account.phone for account in taken] == [READY], "the preview admitted free stops"
        named = dict(skipped)
        assert set(named) == set(ALL) - {READY}
        # Each with the pre-flight's own words: one check, two readers.
        for phone, reason in named.items():
            account = session.scalar(select(Account).where(Account.phone == phone))
            check = selling.preflight(session, account, buyer, dry_run=False)
            assert check.ok is False
            assert reason.text == check.detail, phone
        assert named[NEVER].kind == "never_verified"
        assert named[PREFIX].kind == "prefix"


def test_the_dialogs_count_worth_and_confirmation_cover_only_those(stock):
    with stock["sf"]() as session:
        answer = selling_routes.preview_run(
            RunPreviewRequest(buyer="tglion", phones=ALL, dry_run=False),
            session=session,
            principal=a_person(),
        )
        session.commit()

    assert answer.count == 1
    assert answer.expected_revenue_cents == 45, "Worth counted numbers the run skips"
    assert answer.eligible_phones == [READY]
    assert {row.kind for row in answer.skipped} >= {"never_verified", "stale", "no_exit"}


@pytest.mark.asyncio
async def test_the_run_writes_no_aborted_offer_for_a_number_the_preview_left_out(stock):
    with stock["sf"]() as session:
        answer = selling_routes.preview_run(
            RunPreviewRequest(buyer="tglion", phones=ALL, dry_run=False),
            session=session,
            principal=a_person(),
        )
        session.commit()

    outcome = await _run(stock, answer.confirm_token, ALL)

    assert outcome.stop_reason == "completed", [o.detail for o in outcome.offers]
    assert [o.phone for o in outcome.offers] == [READY]
    with stock["sf"]() as session:
        aborted = session.scalar(
            select(func.count(Offer.id)).where(Offer.state == OfferState.ABORTED)
        )
        assert aborted == 0
