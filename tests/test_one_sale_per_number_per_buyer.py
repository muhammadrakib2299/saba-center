# ruff: noqa: F811 — see the import of `env` below
"""One number, one sale, per buyer — and the re-sale that meets it (`docs/TODO.md`, the
whole-project read, finding 1).

`sales` carries a unique index on ``(buyer_id, account_phone)`` (migration ``b8d4f6a20c37``), and
the door looked a sale up by ``offer_id`` alone. So a *second* offer of one number to one buyer
wrote a second row, met the index, and raised ``IntegrityError`` **after** the number and its
login code had gone over. Both ways there are documented operator workflows:

* a refusal after the hand-over (the sale voided, ``rejected_at``) → the fate released →
  re-offered under *already offered* (**B6**) → it sells this time;
* a sign-out that failed (``settlement.logout_failed``: the sale written, still pending) →
  released → re-offered → it sells.

``IntegrityError`` is not ``SettlementRefused``, so the run's own handler missed it: the run was
marked **failed** with a SQL string for a reason, the rest of the batch was never offered, and the
account sat *held · awaiting sign-out* for ever — every retry met the same index.

Now the pair's one row is **re-opened** for the offer that sold it, and a price that differs is
booked as an adjustment (**B19**). A number the buyer has already **paid** for is refused at
pre-flight, before a byte is sent; at the door the same fact is a refusal in words — never a
constraint that takes the run down.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import func, select

# The end-to-end rig, reused — imported as the top-level module pytest loads it as, never via
# `tests.…` (see `test_sign_out_at_end_of_batch.py`). `env` is a fixture, so it lands under that
# name here and every test's `env` parameter "redefines" it (F811).
from test_run_offers_end_to_end import (
    SELLER,
    _seed,
    env,  # noqa: F401
    tglion_credit,
    tglion_receipt,
)

from app.server.domain.errors import ConflictError
from app.server.domain.states import (
    Availability,
    OfferState,
    RunState,
    Verdict,
)
from app.server.infra.db import utcnow
from app.server.infra.models import (
    Account,
    AuditEvent,
    Buyer,
    Offer,
    Sale,
    SaleAdjustment,
    SellRun,
)
from app.server.services import selling
from app.server.services.settlement import issue_confirm_token

A, B = "526862462272", "5215512345678"


def _prior(env, phone: str, shape: str, *, price_cents: int = 40) -> tuple[int, int]:
    """An earlier live offer of ``phone`` to TG-LioN, and the sale it left on the books.

    ``voided``  — the buyer took it and handed it back (``refusals.apply``): offer *rejected*,
                  sale ``rejected_at``.
    ``pending`` — the receipt was read, the sale written, and the sign-out failed: offer waiting
                  on a person (``settlement.logout_failed``), sale neither verified nor refused.
    ``paid``    — the buyer credited it: offer settled and signed out, sale ``verified_at``.

    The account itself is left *sellable* — released by the operator, or re-imported — which is
    the only way a run can pick it up again. Returns ``(offer_id, sale_id)``.
    """
    now = utcnow()
    with env["sf"]() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == "tglion"))
        account = session.scalar(select(Account).where(Account.phone == phone))
        run = SellRun(
            buyer_id=buyer.id,
            state=RunState.COMPLETED,
            dry_run=False,
            params={"phones": [phone]},
            candidate_count=1,
            started_at=now - timedelta(days=9),
            ended_at=now - timedelta(days=9),
        )
        session.add(run)
        session.flush()
        offer = Offer(
            run_id=run.id,
            account_id=account.id,
            account_phone=phone,
            buyer_id=buyer.id,
            dry_run=False,
            handover_ack_at=now - timedelta(days=9),
            quoted_price_cents=price_cents,
            queued_at=now - timedelta(days=9),
        )
        sale = Sale(
            buyer_id=buyer.id,
            account_phone=phone,
            account_country_iso="MX",
            price_cents=price_cents,
            quoted_price_cents=price_cents,
            price_source="bot_field",
            sold_at=now - timedelta(days=9),
            source="app",
        )
        if shape == "voided":
            offer.state, offer.verdict = OfferState.SETTLED, Verdict.REJECTED
            offer.error_code = "buyer.refused_after_handover"
            sale.rejected_at = now - timedelta(days=8)
        elif shape == "pending":
            offer.state, offer.verdict = OfferState.NEEDS_ATTENTION, Verdict.UNKNOWN
            offer.error_code = "settlement.logout_failed"
        elif shape == "paid":
            offer.state, offer.verdict = OfferState.SETTLED, Verdict.SOLD
            offer.signed_out = True
            sale.verified_at = now - timedelta(days=8)
        else:  # pragma: no cover - a typo in a test
            raise AssertionError(shape)
        session.add(offer)
        session.flush()
        sale.offer_id = offer.id
        session.add(sale)
        session.commit()
        return offer.id, sale.id


async def _re_offer(env, token: str, phones: list[str]):
    """The deliberate re-offer **B6** reserves to the operator: *Offer again* in the Sell dialog."""
    return await selling.run_offers(
        buyer_key="tglion",
        phones=phones,
        dry_run=False,
        seller_phone=SELLER,
        actor="test",
        confirm_token=token,
        retry_tried=True,
    )


def _net(session, sale: Sale) -> int:
    adjustments = session.scalar(
        select(func.coalesce(func.sum(SaleAdjustment.delta_cents), 0)).where(
            SaleAdjustment.sale_id == sale.id
        )
    )
    return sale.price_cents + int(adjustments or 0)


def _the_pairs_sales(session, phone: str) -> list[Sale]:
    return list(session.scalars(select(Sale).where(Sale.account_phone == phone)))


def _run_offer(session, outcome, phone: str) -> Offer:
    """The offer *this* run made — never "the latest", since `_prior` can write one mid-run."""
    return session.scalar(
        select(Offer).where(Offer.account_phone == phone, Offer.run_id == outcome.run_id)
    )


# --------------------------------------------------------------- the two workflows


@pytest.mark.asyncio
async def test_a_number_refused_after_the_handover_sells_again_on_its_own_row(env):
    """Refused at 0.40, released, re-offered, sold at 0.45 — and the batch goes on behind it.

    Before: ``IntegrityError`` at the door, the run **failed**, the account stranded *held*, and
    the second number never offered.
    """
    token = _seed(env, scripts={A: [tglion_receipt(A, price="0.45")], B: [tglion_receipt(B)]})
    earlier_offer, earlier_sale = _prior(env, A, "voided", price_cents=40)

    outcome = await _re_offer(env, token, [A, B])

    assert outcome.stop_reason == "completed", [o.detail for o in outcome.offers]
    assert [o.phone for o in outcome.offers] == [A, B], "the rest of the batch is offered"
    assert sorted(env["gw"].logged_out) == sorted([A, B])

    with env["sf"]() as session:
        run = session.get(SellRun, outcome.run_id)
        assert run.state is RunState.COMPLETED
        assert "error" not in (run.params or {})

        sales = _the_pairs_sales(session, A)
        assert len(sales) == 1, "one number, one sale, per buyer"
        sale = sales[0]
        assert sale.id == earlier_sale, "the pair's own row, re-opened — not a second one"
        offer = _run_offer(session, outcome, A)
        assert offer.id != earlier_offer
        assert sale.offer_id == offer.id, "the row now belongs to the offer that sold it"
        assert sale.rejected_at is None, "the refusal was about the earlier hand-over"
        assert sale.verified_at is None, "nothing is verified until the buyer credits it"
        assert sale.verification_deadline_at is not None
        assert sale.verification_deadline_at > utcnow(), "the new receipt's clock, not the old"
        # **B19**: the figure booked the first time stays; the difference is its own row.
        assert sale.price_cents == 40
        assert _net(session, sale) == 45
        (adjustment,) = session.scalars(
            select(SaleAdjustment).where(SaleAdjustment.sale_id == sale.id)
        ).all()
        assert adjustment.delta_cents == 5
        assert f"#{offer.id}" in adjustment.reason and f"#{earlier_offer}" in adjustment.reason

        assert offer.signed_out is True
        assert offer.state is OfferState.SETTLED
        account = session.scalar(select(Account).where(Account.phone == A))
        assert account.availability is Availability.SOLD
        assert account.held_reason is None

        reopened = session.scalars(
            select(AuditEvent).where(AuditEvent.action == "settlement.sale_reopened")
        ).all()
        assert len(reopened) == 1
        assert reopened[0].after["sale_id"] == earlier_sale

        # And the second number sold on a row of its own, as it always would have.
        assert len(_the_pairs_sales(session, B)) == 1


@pytest.mark.asyncio
async def test_a_failed_sign_out_then_a_re_offer_settles_on_the_pending_sale(env):
    """The sign-out failed, the sale stood pending; the number was released and offered again.

    The re-offer completes the same sale rather than booking a second one, and the earlier
    offer — still asking a person to settle it — is closed as superseded, as it always was once
    a later offer signed the account out (**D62**).
    """
    token = _seed(env, scripts={A: [tglion_receipt(A, price="0.40")]})
    earlier_offer, earlier_sale = _prior(env, A, "pending", price_cents=40)

    outcome = await _re_offer(env, token, [A])

    assert outcome.stop_reason == "completed", [o.detail for o in outcome.offers]
    assert env["gw"].logged_out == [A]

    with env["sf"]() as session:
        (sale,) = _the_pairs_sales(session, A)
        assert sale.id == earlier_sale
        offer = _run_offer(session, outcome, A)
        assert sale.offer_id == offer.id
        assert _net(session, sale) == 40
        assert (
            session.scalar(
                select(func.count(SaleAdjustment.id)).where(SaleAdjustment.sale_id == sale.id)
            )
            == 0
        ), "the same price is not a correction"

        earlier = session.get(Offer, earlier_offer)
        assert earlier.state is OfferState.ABORTED
        assert earlier.error_code == "offer.superseded"
        account = session.scalar(select(Account).where(Account.phone == A))
        assert account.availability is Availability.SOLD


# ------------------------------------------------------ a number already paid for


@pytest.mark.asyncio
async def test_a_number_the_buyer_already_paid_for_is_never_sent_again(env):
    """A credit is the end of a pair's story: one number, one sale, per buyer.

    *Offer again* skips **B6**'s offer check on purpose, so the paid sale is asked about in its
    own right — by the preview, so the Sell dialog names it, and by pre-flight, so nothing is sent.
    The number is still sellable to every other buyer.
    """
    _seed(env, scripts={A: [tglion_receipt(A)], B: [tglion_receipt(B)]})
    _prior(env, A, "paid")

    with env["sf"]() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == "tglion"))
        taken, skipped = selling.eligible(session, buyer, [A, B], retry_tried=True)
        assert [account.phone for account in taken] == [B]
        assert [(phone, reason.kind) for phone, reason in skipped] == [(A, "already_sold")]
        assert "TG-LioN" in skipped[0][1].text

        account = session.scalar(select(Account).where(Account.phone == A))
        check = selling.preflight(session, account, buyer, dry_run=False, retry_tried=True)
        assert check.ok is False
        assert check.verdict is Verdict.SKIPPED_ALREADY_TRIED
        assert "already" in check.detail and "paid" in check.detail
        # The confirmation is minted over what the preview would take, as the modal does.
        token, _ = issue_confirm_token(session, buyer_key="tglion", phones=[B])
        session.commit()

    outcome = await _re_offer(env, token, [A, B])

    assert outcome.stop_reason == "completed", [o.detail for o in outcome.offers]
    assert [o.phone for o in outcome.offers] == [B]
    assert not any(A in text for _, text in env["gw"].sent), "nothing about A was sent"
    assert env["gw"].logged_out == [B]
    with env["sf"]() as session:
        assert len(_the_pairs_sales(session, A)) == 1


@pytest.mark.asyncio
async def test_at_the_door_a_paid_sale_is_a_refusal_in_words_not_a_crash(env, monkeypatch):
    """The pre-flight's brace has a belt: a credit for the pair can still land in between.

    Here the five-minute sync books the buyer's credit for this number under an older offer
    while the hand-over is in progress. The door must not write a second sale, must not rewrite
    a paid one, and must not sign anything out on the strength of it — it says so in words, the
    account waits for a person, and the batch goes on.
    """
    token = _seed(env, scripts={A: [tglion_receipt(A)], B: [tglion_receipt(B)]})
    offer_one = selling._offer_one

    async def a_credit_lands_during_the_handover(*args, **kwargs):
        result = await offer_one(*args, **kwargs)
        if result.phone == A:
            _prior(env, A, "paid")
        return result

    monkeypatch.setattr(selling, "_offer_one", a_credit_lands_during_the_handover)

    outcome = await _re_offer(env, token, [A, B])

    assert outcome.stop_reason == "completed", [o.detail for o in outcome.offers]
    assert [o.phone for o in outcome.offers] == [A, B]
    assert env["gw"].logged_out == [B], "nothing signed out on a sale that was not this one"
    assert "settlement refused" in outcome.offers[0].detail
    assert "IntegrityError" not in outcome.offers[0].detail

    with env["sf"]() as session:
        run = session.get(SellRun, outcome.run_id)
        assert run.state is RunState.COMPLETED
        (sale,) = _the_pairs_sales(session, A)
        assert sale.verified_at is not None, "the paid sale is left exactly as it was"
        offer = _run_offer(session, outcome, A)
        assert offer.signed_out is False
        assert offer.error_code == "settlement.already_sold_to_this_buyer"
        account = session.scalar(select(Account).where(Account.phone == A))
        assert account.availability is Availability.HELD, "the buyer has it; a person decides"


@pytest.mark.parametrize("blind", [1, 2], ids=["raced_once", "raced_twice"])
@pytest.mark.asyncio
async def test_a_race_for_the_pairs_row_is_asked_again_and_never_raised(env, monkeypatch, blind):
    """Another writer books the pair between the door's look-up and its write.

    SQLite takes one writer at a time, so this needs two jobs on one number at once — the
    worker's door and the record pass. The write meets the index; nothing is written; the door
    asks once more and answers from the row the other writer left. Raced twice, it gives up — in
    words, with the account held for a person, and the run goes on.
    """
    from app.server.services import ledger

    token = _seed(env, scripts={A: [tglion_receipt(A, price="0.45")], B: [tglion_receipt(B)]})
    _prior(env, A, "voided", price_cents=40)

    real_book, real_lookup = ledger.book, ledger.sale_for_pair
    attempts: list[str] = []

    def book_without_seeing_the_pair(session, **kwargs):
        attempts.append(kwargs["offer"].account_phone)
        if kwargs["offer"].account_phone == A and len(attempts) <= blind:
            monkeypatch.setattr(ledger, "sale_for_pair", lambda *_a, **_k: None)
            try:
                return real_book(session, **kwargs)
            finally:
                monkeypatch.setattr(ledger, "sale_for_pair", real_lookup)
        return real_book(session, **kwargs)

    monkeypatch.setattr(ledger, "book", book_without_seeing_the_pair)

    outcome = await _re_offer(env, token, [A, B])

    assert outcome.stop_reason == "completed", [o.detail for o in outcome.offers]
    assert [o.phone for o in outcome.offers] == [A, B]
    assert "IntegrityError" not in outcome.offers[0].detail
    with env["sf"]() as session:
        assert session.get(SellRun, outcome.run_id).state is RunState.COMPLETED
        (sale,) = _the_pairs_sales(session, A)
        offer = _run_offer(session, outcome, A)
        if blind == 1:
            assert attempts.count(A) == 2, "asked once more, and once only"
            assert A in env["gw"].logged_out
            assert sale.offer_id == offer.id and sale.rejected_at is None
        else:
            assert A not in env["gw"].logged_out
            assert offer.error_code == "settlement.sale_conflict"
            assert sale.offer_id != offer.id, "the other writer's row, untouched"
            account = session.scalar(select(Account).where(Account.phone == A))
            assert account.availability is Availability.HELD
    assert B in env["gw"].logged_out


# --------------------------------------------------------------- by hand, the same


def test_a_hand_sale_over_a_refused_one_reopens_it(env):
    """Recording a hand sale meets the same index, and answered it with a 500."""
    from app.server.services import manual_sales

    _seed(env, scripts={A: []})
    earlier_offer, earlier_sale = _prior(env, A, "voided", price_cents=40)

    with env["sf"]() as session:
        answer = manual_sales.record(
            session, A, buyer_key="tglion", price_cents=55, note="sold by hand", actor="test"
        )
        session.commit()

    with env["sf"]() as session:
        (sale,) = _the_pairs_sales(session, A)
        assert answer["sale_id"] == sale.id == earlier_sale
        assert sale.offer_id == answer["offer_id"] != earlier_offer
        assert sale.rejected_at is None
        assert sale.source == "manual"
        assert _net(session, sale) == 55


def test_a_hand_sale_of_a_number_the_buyer_paid_for_is_refused(env):
    from app.server.services import manual_sales

    _seed(env, scripts={A: []})
    _prior(env, A, "paid")

    with env["sf"]() as session:
        with pytest.raises(ConflictError) as refused:
            manual_sales.record(session, A, buyer_key="tglion", price_cents=55, actor="test")
        assert "already" in refused.value.message
        session.rollback()

    with env["sf"]() as session:
        (sale,) = _the_pairs_sales(session, A)
        assert sale.verified_at is not None


# ------------------------------------- a refusal, and what comes after it (the audit, 2026-11-18)


def _record(env, messages) -> None:
    """The buyer's own messages, applied the way the record pass applies them."""
    from app.server.services import reconciliation

    with env["sf"]() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == "tglion"))
        reconciliation.ingest(session, buyer, messages, actor="test")
        session.commit()


def _spam(phone: str) -> str:
    """TG GET's refusal after the hand-over, edited over its own receipt (**D62**)."""
    return f"\U0001f4f5 | Number +{phone} \U0001f1f2\U0001f1fd rejected due to spam!\n\U0001f513 : TGX0gQ"


def test_a_credit_after_a_refusal_clears_the_refusal(env):
    """The buyer refused, then paid. The row read *verified* **and** *refused*.

    `_finalize_sale` wrote `verified_at` and left `rejected_at` standing, so the Sales page
    counted the sale in both tiles and the Dashboard, which leaves refused sales out, left its
    money out. A credit is the buyer's last word on the money.
    """
    from app.server.api.routes import sales as sales_routes

    _seed(env, scripts={A: []})
    _prior(env, A, "voided", price_cents=40)

    _record(env, [(tglion_credit(A, price="0.40"), utcnow())])

    with env["sf"]() as session:
        (sale,) = _the_pairs_sales(session, A)
        assert sale.verified_at is not None
        assert sale.rejected_at is None, "paid and refused at once"
        tiles = sales_routes.summary(from_=None, to=None, seller=None, session=session, _="t")
        assert (tiles.verified_count, tiles.rejected_count) == (1, 0)
        assert tiles.verified_cents == 40


def test_marking_a_refused_sale_paid_by_hand_clears_the_refusal(env):
    """*Mark verified* is the credit's counterpart (**B18**); the same row, the same rule."""
    from app.server.api.routes import sales as sales_routes

    _seed(env, scripts={A: []})
    _, sale_id = _prior(env, A, "voided", price_cents=40)

    with env["sf"]() as session:
        sales_routes.verify_sale(sale_id, session=session, _="t")
        session.commit()

    with env["sf"]() as session:
        sale = session.get(Sale, sale_id)
        assert sale.verified_at is not None
        assert sale.rejected_at is None
        (row,) = session.scalars(
            select(AuditEvent).where(AuditEvent.action == "sale.verified")
        ).all()
        assert row.before["rejected_at"] is not None, "what the person overruled is written down"


@pytest.mark.asyncio
async def test_a_refusal_of_the_earlier_hand_over_does_not_void_the_sale_that_stands(env):
    """Refused, released, sold again to the same buyer — then the first refusal is read.

    The pair has one row, and the re-sale re-opened it. A refusal read late — a sentence the
    parser learned since, a first sync paging ninety days back — landed on that one row with no
    date check: the sale standing now was voided and the account, sold since, was set aside.
    """
    token = _seed(env, scripts={A: [tglion_receipt(A, price="0.45")]})
    _prior(env, A, "voided", price_cents=40)
    outcome = await _re_offer(env, token, [A])
    assert outcome.stop_reason == "completed", [o.detail for o in outcome.offers]

    _record(env, [(_spam(A), utcnow() - timedelta(days=8))])

    with env["sf"]() as session:
        (sale,) = _the_pairs_sales(session, A)
        assert sale.rejected_at is None, "the earlier hand-over's refusal voided this sale"
        assert sale.offer_id == _run_offer(session, outcome, A).id
        account = session.scalar(select(Account).where(Account.phone == A))
        assert account.availability is Availability.SOLD


@pytest.mark.asyncio
async def test_a_refusal_of_this_hand_over_still_voids_it_though_it_predates_the_booking(env):
    """The guard is the hand-over, not the booking: TG GET's refusal is an *edit* of its
    receipt and keeps the receipt's date, which is before the sale was written (**D62**)."""
    token = _seed(env, scripts={A: [tglion_receipt(A, price="0.45")]})
    _prior(env, A, "voided", price_cents=40)
    outcome = await _re_offer(env, token, [A])

    with env["sf"]() as session:
        offer = _run_offer(session, outcome, A)
        (sale,) = _the_pairs_sales(session, A)
        # The in-memory buyer answers in moments: halfway between the number going out and the
        # sale being written is where the receipt — and so the refusal's date — falls.
        receipt_at = offer.queued_at + (sale.sold_at - offer.queued_at) / 2
        assert offer.queued_at < receipt_at < sale.sold_at

    _record(env, [(_spam(A), receipt_at)])

    with env["sf"]() as session:
        (sale,) = _the_pairs_sales(session, A)
        assert sale.rejected_at is not None
        account = session.scalar(select(Account).where(Account.phone == A))
        assert account.availability is Availability.QUARANTINED
