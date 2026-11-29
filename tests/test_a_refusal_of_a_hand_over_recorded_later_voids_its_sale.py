# ruff: noqa: F811 — see the import of `env` below
"""A refusal of a hand-over that was written down after it happened voids its sale (the review of
the merge of the sell-workflow fixes, 2026-11-18, finding 7).

`refusals.about_an_earlier_hand_over` keeps a refusal read late from voiding a sale re-opened
for a *later* hand-over (the money audit of 2026-11-18): a refusal dated before the sale's own
offer began is about the hand-over before it. It measured from ``offer.queued_at`` — right for
an offer written as its hand-over began (a run's, a hand sale opened in the drawer), and wrong
for one written after: a sale recorded by hand without the drawer, or an offer rebuilt from the
buyer's chat, is written once the number is already the buyer's. TG GET refuses by **editing**
its receipt (**D62**), and the edit keeps the receipt's date — before the offer was written — so
the refusal of that very hand-over was taken for an earlier one's, and the sale was never voided:
money shown as owed that will never come, and since **D140** a number held back from every buyer.

Now an offer written after its hand-over is measured by what the record matched the refusal to
(`reconciliation._find_offer`, by the number, the buyer and the time): matched to the sale's own
offer, it is about that hand-over.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from test_run_offers_end_to_end import _seed, env  # noqa: F401

from app.server.infra.db import utcnow
from app.server.infra.models import Buyer, Offer, Sale
from app.server.services import manual_sales, reconciliation

A = "526862462272"


def _spam(phone: str) -> str:
    """TG GET's refusal, edited over its own receipt — so dated when the receipt was."""
    return f"\U0001f4f5 | Number +{phone} \U0001f1f2\U0001f1fd rejected due to spam!\n\U0001f513 : TGX0gQ"


def _record(env, text: str, at) -> None:
    with env["sf"]() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == "tg_get2"))
        reconciliation.ingest(session, buyer, [(text, at)], actor="test")
        session.commit()


def test_a_refusal_of_a_hand_sale_recorded_after_its_receipt_voids_the_sale(env):
    _seed(env, buyer_key="tg_get2", scripts={A: []})
    # Sold by hand in the buyer's chat, and written down here five minutes later, without the
    # drawer: the offer is written now, after the receipt.
    receipt_at = utcnow() - timedelta(minutes=5)
    with env["sf"]() as session:
        booked = manual_sales.record(session, A, buyer_key="tg_get2", price_cents=40)
        session.commit()

    # TG GET edits that receipt into its refusal; the record pass reads it with the receipt's date.
    _record(env, _spam(A), receipt_at)

    with env["sf"]() as session:
        sale = session.get(Sale, booked["sale_id"])
        offer = session.get(Offer, booked["offer_id"])
        assert offer.queued_at > receipt_at, "the premise: the offer was written after the receipt"
        assert sale.rejected_at is not None, (
            "the buyer's refusal of this hand-over was taken for an earlier one's"
        )


def test_a_refusal_older_than_a_day_before_the_record_is_still_not_this_ones(env):
    """The guard the rule exists for, on an offer written late: a refusal the record pass
    matched to an earlier offer of the number, dated before this one was written, voids nothing
    here."""
    _seed(env, buyer_key="tg_get2", scripts={A: []})
    long_ago = utcnow() - timedelta(days=9)
    with env["sf"]() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == "tg_get2"))
        session.add(
            Offer(
                account_phone=A,
                buyer_id=buyer.id,
                dry_run=False,
                handover_ack_at=long_ago,
                queued_at=long_ago,
                settled_at=long_ago,
            )
        )
        session.commit()
    with env["sf"]() as session:
        booked = manual_sales.record(session, A, buyer_key="tg_get2", price_cents=40)
        session.commit()

    _record(env, _spam(A), long_ago + timedelta(minutes=1))

    with env["sf"]() as session:
        assert session.get(Sale, booked["sale_id"]).rejected_at is None
