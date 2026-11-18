# ruff: noqa: F811 — see the import of `env` below
"""A stop before contact is not *this buyer already has it* (the money audit, finding 3).

**B6** — one number, one offer, per buyer — is asked in four places, and the run's own
pre-flight is the one that decides: it counts an offer only when it reached the buyer (not an
``aborted`` pre-flight stop) and it finds the offer by the **number** (`selling.py`, the
pre-flight's B6 check). Three other readers asked a different question:

* ``readiness`` (the *Ready* column, *Worth*, the import report) counted every offer, aborted
  ones included, and found them by ``account_id``;
* ``outcomes.buyers_left_for`` and ``duplicate_outcome`` (the note a *Duplicate* gets, which
  is the only thing behind its *Release*) did the same.

So a number stopped once at pre-flight — *exit not working*, *never verified*, *held* — read
*every buyer has been offered it* for good, and dropped out of *Ready* for that buyer though the
run would offer it; and a sale rebuilt from a buyer's chat, whose offer names no account row,
was missed: the row went on naming a buyer that already had the number as its best.
"""

from __future__ import annotations

from sqlalchemy import select
from test_run_offers_end_to_end import _seed, env  # noqa: F401 — the scratch database, reused

from app.server.domain.states import OfferState, Transport, Verdict
from app.server.infra.db import utcnow
from app.server.infra.models import Account, Buyer, BuyerCountryPrice, Offer
from app.server.services import outcomes, readiness

A = "526862462272"


def _stock(env, *, aborted: bool = False, rebuilt: bool = False) -> None:
    """One sellable number in a country TG-LioN prices, and what is on record about it."""
    _seed(env, scripts={A: []})
    with env["sf"]() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == "tglion"))
        account = session.scalar(select(Account).where(Account.phone == A))
        account.country_iso = "mx"  # the live data's case (lessons.md §26)
        session.add(
            BuyerCountryPrice(
                buyer_id=buyer.id, country_iso="mx", price_cents=45, observed_at=utcnow()
            )
        )
        if aborted:
            # What a pre-flight stop writes: nothing was sent, and the run does not count it.
            session.add(
                Offer(
                    account_id=account.id,
                    account_phone=A,
                    buyer_id=buyer.id,
                    dry_run=False,
                    state=OfferState.ABORTED,
                    verdict=Verdict.FAILED,
                    error_detail="exit not working — give it a fresh exit, then re-verify",
                )
            )
        if rebuilt:
            # A sale read back from the buyer's own chat, for a number this machine did not
            # hold then: the offer names the number and no account row.
            session.add(
                Offer(
                    account_id=None,
                    account_phone=A,
                    buyer_id=buyer.id,
                    dry_run=False,
                    state=OfferState.SETTLED,
                    verdict=Verdict.SOLD,
                    source="buyer_history",
                )
            )
        session.commit()


def _account(session) -> Account:
    return session.scalar(select(Account).where(Account.phone == A))


def test_a_number_stopped_at_pre_flight_is_still_ready_for_that_buyer(env):
    _stock(env, aborted=True)

    with env["sf"]() as session:
        report = readiness.for_account(session, _account(session))
        assert report.ready, report.blocker
        assert report.best_buyer == "tglion"
        assert outcomes.buyers_left_for(session, _account(session)) == ["tglion"]


def test_a_sale_rebuilt_from_the_buyers_chat_is_that_buyer_having_it(env):
    _stock(env, rebuilt=True)

    with env["sf"]() as session:
        report = readiness.for_account(session, _account(session))
        assert report.best_buyer is None, "the row named the buyer that already has the number"
        assert not report.ready
        assert outcomes.buyers_left_for(session, _account(session)) == []


def test_the_duplicate_note_does_not_count_a_stop_as_a_buyer_that_saw_it(env):
    """The note's second half: a buyer that prices the country, cannot be run, and was only
    ever stopped at pre-flight is a hand sale still to make — not a buyer that has seen it."""
    _stock(env, aborted=True)
    with env["sf"]() as session:
        tglion = session.scalar(select(Buyer).where(Buyer.key == "tglion"))
        tglion.live_runs_enabled = False
        other = Buyer(
            key="tg_get2",
            display_name="TG GET",
            bot_handle="@tg_get2_bot",
            active=True,
            transport=Transport.BOT_CHAT,
        )
        session.add(other)
        session.commit()
        said = outcomes.duplicate_outcome(session, _account(session), buyer_id=other.id)

    assert said.words == "already sent — by hand only: TG-LioN | API"
