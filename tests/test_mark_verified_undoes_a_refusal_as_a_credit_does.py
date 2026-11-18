# ruff: noqa: F811 — see the import of `env` below
"""*Mark verified* on a refused sale undoes the refusal the way a buyer's credit does (the review
of the merge of the sell-workflow fixes, 2026-11-18, finding 2).

A buyer's refusal after the hand-over (`refusals.apply`, **D62**) writes three things: the sale
is void (``rejected_at``), the offer reads the buyer's word — *rejected*, at $0 — and a number
handed back as spam is set aside as *frozen*. Money that lands afterwards overrules it. The
buyer's own credit (`reconciliation._finalize_sale`) put the offer back to *sold* and the record
pass took the account off the frozen pile; a person's *Mark verified* (`/sales/{id}/verify`)
cleared ``rejected_at`` and nothing else, so the sale read paid while its offer still read
refused at $0 and the number sat set aside as a spam refusal. The two now share one step
(`refusals.overrule`), and the credit's own gap went with it: a credit at the booked figure
left the offer at the refusal's $0.

A real run against the in-memory Telegram makes the sale; the record pass applies the buyer's
refusal and credit as it does from the chat.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from test_run_offers_end_to_end import _run, _seed, env, tglion_credit, tglion_receipt  # noqa: F401

from app.server.api.routes import sales as sales_routes
from app.server.domain.states import AccountDisposition, Availability, Verdict
from app.server.infra.db import utcnow
from app.server.infra.models import Account, Buyer, Offer, Sale, SellRun
from app.server.services import reconciliation
from app.server.services.refusals import REFUSED_AFTER_HANDOVER

A = "526862462272"


def _spam(phone: str) -> str:
    """TG GET's words for a number it took and handed back, edited over its own receipt."""
    return f"\U0001f4f5 | Number +{phone} \U0001f1f2\U0001f1fd rejected due to spam!\n\U0001f513 : TGX0gQ"


def _record(env, text: str) -> None:
    """The buyer's message, applied the way the record pass applies it."""
    with env["sf"]() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == "tglion"))
        reconciliation.ingest(session, buyer, [(text, utcnow())], actor="test")
        session.commit()


async def _sold_and_handed_back(env) -> int:
    token = _seed(env, scripts={A: [tglion_receipt(A, price="0.45")]})
    outcome = await _run(env, token, [A])
    assert outcome.stop_reason == "completed", [o.detail for o in outcome.offers]
    _record(env, _spam(A))
    with env["sf"]() as session:
        sale = session.scalar(select(Sale).where(Sale.account_phone == A))
        offer = session.get(Offer, sale.offer_id)
        account = session.scalar(select(Account).where(Account.phone == A))
        # The premise: the refusal did all three of its things.
        assert sale.rejected_at is not None
        assert (offer.verdict, offer.price_cents) == (Verdict.REJECTED, 0)
        assert (account.availability, account.disposition) == (
            Availability.QUARANTINED,
            AccountDisposition.FROZEN,
        )
        return sale.id


def _mark_verified(env, sale_id: int) -> None:
    with env["sf"]() as session:
        sales_routes.verify_sale(sale_id, session=session, _="t")
        session.commit()


def _credit(env, sale_id: int) -> None:
    _record(env, tglion_credit(A, price="0.45"))


@pytest.mark.parametrize("money_came", [_mark_verified, _credit], ids=["mark_verified", "credit"])
@pytest.mark.asyncio
async def test_money_that_lands_after_a_refusal_undoes_all_of_it(env, money_came):
    sale_id = await _sold_and_handed_back(env)

    money_came(env, sale_id)

    with env["sf"]() as session:
        sale = session.get(Sale, sale_id)
        offer = session.get(Offer, sale.offer_id)
        account = session.scalar(select(Account).where(Account.phone == A))
        run = session.get(SellRun, offer.run_id)
        assert sale.verified_at is not None and sale.rejected_at is None
        assert offer.verdict is Verdict.SOLD, "the offer still reads refused"
        assert offer.price_cents == 45, "the offer still reads the refusal's $0"
        assert offer.error_code != REFUSED_AFTER_HANDOVER, "the offer still says it was refused"
        assert account.availability is Availability.SOLD, "the number is still set aside as spam"
        assert account.disposition is None
        assert account.sold_offer_id == offer.id
        assert (run.sold, run.failed, run.earned_cents) == (1, 0, 45), "the run still counts it"


@pytest.mark.asyncio
async def test_a_number_a_person_moved_since_the_refusal_is_left_where_they_put_it(env):
    """*Where the refusal set it*: a person who released the number, or set it aside under
    another fate since, made the account's last move, and *Mark verified* does not undo it."""
    sale_id = await _sold_and_handed_back(env)
    with env["sf"]() as session:
        from app.server.services import inventory

        account = session.scalar(select(Account).where(Account.phone == A))
        inventory.set_availability(
            session,
            account,
            Availability.QUARANTINED,
            disposition=AccountDisposition.DEAD,
            actor="operator",
        )
        session.commit()

    _mark_verified(env, sale_id)

    with env["sf"]() as session:
        account = session.scalar(select(Account).where(Account.phone == A))
        assert (account.availability, account.disposition) == (
            Availability.QUARANTINED,
            AccountDisposition.DEAD,
        )
