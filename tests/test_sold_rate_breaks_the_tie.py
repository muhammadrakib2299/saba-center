# ruff: noqa: F811 — see the import of `env` below
"""``Buyer.sold_rate`` — the routing tie-break — is computed (`docs/TODO.md`, the whole-project
read, finding 2).

``routing.best_buyer`` ranks on ``(price, sold_rate)`` and its docstring says why: *"the highest
advertised price is worthless if that buyer refuses half of what it is sent"*. ``DATABASE.md``,
``ARCHITECTURE.md`` and ``BUYERS.md`` all repeat it. Nothing ever wrote the column — ``NULL`` for
all four buyers on the operator's machine — so ``sold_rate or 0.0`` was ``0.0`` for every buyer
and a tie went to whichever buyer the list happened to name first.

The evidence was in ``offers`` all along. A buyer's rate is its own word about the numbers it was
sent — **kept** (``sold``) against **refused** or **already had it** (``rejected``,
``duplicate``) — over live offers that were not aborted. A dial that failed is ours, silence is
nobody's, a full country is capacity: none of them is the buyer's decision. Shrunk toward the
pooled rate (weight 10), so six lucky offers cannot outrank five hundred and fifty.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from test_run_offers_end_to_end import env  # noqa: F401 — the scratch database, reused

from app.server.domain.routing import best_buyer
from app.server.domain.states import OfferState, Transport, Verdict
from app.server.infra.db import utcnow
from app.server.infra.models import Buyer, BuyerCountryPrice, Offer
from app.server.services import pricing


def _buyer(session, key: str, cents: int | None = 45) -> Buyer:
    buyer = Buyer(
        key=key,
        display_name=key,
        bot_handle=f"@{key}_bot",
        active=True,
        transport=Transport.BOT_CHAT,
    )
    session.add(buyer)
    session.flush()
    if cents is not None:
        session.add(
            BuyerCountryPrice(
                buyer_id=buyer.id, country_iso="mx", price_cents=cents, observed_at=utcnow()
            )
        )
    return buyer


def _offers(session, buyer: Buyer, verdict: Verdict, count: int, **extra) -> None:
    for n in range(count):
        session.add(
            Offer(
                account_phone=f"52{buyer.id}{verdict.value[:2]}{n:05d}",
                buyer_id=buyer.id,
                dry_run=extra.get("dry_run", False),
                state=extra.get("state", OfferState.SETTLED),
                verdict=verdict,
            )
        )


def _history(env) -> None:
    """botstar keeps 6 of 10; tglion keeps 9 of 10 — plus noise that is nobody's decision."""
    with env["sf"]() as session:
        botstar, tglion = _buyer(session, "botstar"), _buyer(session, "tglion")
        _buyer(session, "newone", cents=None)  # never sent anything
        _offers(session, botstar, Verdict.SOLD, 6)
        _offers(session, botstar, Verdict.REJECTED, 3)
        _offers(session, botstar, Verdict.DUPLICATE, 1)
        _offers(session, tglion, Verdict.SOLD, 9)
        _offers(session, tglion, Verdict.REJECTED, 1)
        for buyer in (botstar, tglion):
            _offers(session, buyer, Verdict.FAILED, 5)  # our dial
            _offers(session, buyer, Verdict.UNKNOWN, 5)  # nobody's word
            _offers(session, buyer, Verdict.COUNTRY_FULL, 5)  # capacity
            _offers(session, buyer, Verdict.REJECTED, 5, dry_run=True)  # a rehearsal
            _offers(session, buyer, Verdict.SOLD, 5, state=OfferState.ABORTED)  # superseded
        session.commit()


def test_each_buyers_rate_is_its_own_word_shrunk_toward_everyones(env):
    _history(env)
    with env["sf"]() as session:
        rates = pricing.refresh_sold_rates(session)
        session.commit()

    # pooled = 15 kept / 20 decided = 0.75; weight 10
    assert rates == {"botstar": 0.675, "tglion": 0.825, "newone": 0.75}
    with env["sf"]() as session:
        stored = dict(session.execute(select(Buyer.key, Buyer.sold_rate)).all())
    assert stored == rates, "written to the column routing reads"


def test_a_tie_on_price_goes_to_the_buyer_that_keeps_more(env):
    """Before: both rates NULL, so the tie went to whichever buyer `quotes_for` listed first —
    `botstar`, alphabetically — over the buyer that keeps nine in ten."""
    _history(env)
    with env["sf"]() as session:
        pricing.refresh_sold_rates(session)
        session.commit()

    with env["sf"]() as session:
        pick = best_buyer("mx", pricing.quotes_for(session, ["mx"])["mx"])

    assert pick.buyer_key == "tglion"
    assert "better sold-rate" in pick.reason


def test_with_no_history_at_all_nothing_is_invented(env):
    with env["sf"]() as session:
        _buyer(session, "tglion")
        session.commit()
        assert pricing.refresh_sold_rates(session) == {"tglion": None}


@pytest.mark.parametrize("where", ["jobs", "handler", "lane"])
def test_the_rate_is_kept_fresh_by_a_job_that_is_registered_everywhere(where):
    from app.server import jobs, lanes, worker

    kind = "buyer_stats"
    if where == "jobs":
        job = next(job for job in jobs.JOBS if job.kind == kind)
        assert not job.needs_vault, "an aggregate over offers needs nothing decrypted"
    elif where == "handler":
        assert kind in worker._handlers
    else:
        assert any(kind in lane.kinds for lane in lanes.LANES)
