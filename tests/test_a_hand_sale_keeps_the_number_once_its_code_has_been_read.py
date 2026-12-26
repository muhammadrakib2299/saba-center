# ruff: noqa: F811 — see the import of `env` below
"""A number sold by hand is not put back on sale by a restart, or by closing the drawer.

Found by the second read of **S3** (2026-11-11), and by the review's own **S5**
(`docs/REVIEW-2026-11-11.md`). A hand-sale is a reservation: an offer with `source="manual"`
that has no verdict yet, and an account moved to `offered` so no run takes it mid-sale. Three
things ended one without asking how far it had got:

* **Start-up recovery** read the reservation as a run's offer the process had died on, wrote
  `aborted`, and set the account `sellable` — whatever it had been before the drawer opened
  (unverified, held, behind a cloud password), and whether or not the buyer had its code.
* **Closing the drawer** gives the number back. That is right before the buyer has anything
  to sign in with. After a login code has been read for the sale, the buyer may be on the
  account, and the number went back to stock for the next run to hand to somebody else.
* **The reaper** does the same to a drawer left open for an hour.

And one door was open the other way (**S5**): a number held because one buyer may have it
could be sold by hand to a second buyer.

The login code is read by the real reader against the in-memory Telegram, so the line on the
trail that the hold reads is the one the reader writes.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

# The rig, reused — imported as the top-level module pytest loads it as, never via `tests.…`
# (see `test_one_sale_per_number_per_buyer.py`). `env` is a fixture, so it lands under that
# name here and every test's `env` parameter "redefines" it (F811).
from test_the_buyers_own_sign_in_is_never_ended import (
    BUYER,
    CODE,
    PHONE,
    _an_answer_nobody_could_read,
    _rows,
    _rows_without_an_offer,
    _seed,
    _with_the_buyer,
    env,  # noqa: F401
)

from app.server.domain.errors import ConflictError
from app.server.domain.states import (
    AccountDisposition,
    Availability,
    OfferStage,
    OfferState,
    Verdict,
)
from app.server.infra.db import utcnow
from app.server.infra.models import Buyer, Offer, Sale
from app.server.services import (
    inventory,
    manual_sales,
    possession,
    settlement,
    verification,
)

ANOTHER_BUYER = {"key": "tg_get2", "display_name": "TG GET", "bot_handle": "@tg_get2_bot"}


def _open(env, *, was: Availability = Availability.SELLABLE) -> int:
    """The drawer opened on a number that was `was`, and a hand-sale reserved for TG-LioN."""
    _seed(env, after_the_code=[])
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        account.availability = was
        session.commit()
    with env["sf"]() as session:
        offer_id = manual_sales.start(session, PHONE, BUYER["key"], actor="operator")["offer_id"]
        session.commit()
    return offer_id


async def _read_the_code() -> None:
    """*The buyer asked — get the code*: the worker's read, which the operator then pastes."""
    report = await verification.read_login_code(PHONE, owner="worker-test")
    assert report.code == CODE


def _another_buyer(session) -> Buyer:
    buyer = Buyer(peer_id=7000000001, active=True, **ANOTHER_BUYER)
    session.add(buyer)
    session.flush()
    return buyer


# ------------------------------------------------------------------ a restart


async def test_a_restart_leaves_an_open_hand_sale_as_it_is(env):
    """The sale is between the operator and the buyer, in the operator's own Telegram. The
    app stopping does not interrupt it, and the drawer finds it again when it is back."""
    offer_id = _open(env)

    found = settlement.recover()

    with env["sf"]() as session:
        offer, account = _rows(session)
        assert offer.id == offer_id and offer.state is OfferState.PRECHECK
        assert account.availability is Availability.OFFERED
        assert manual_sales.open_reservation(session, account) is not None
    assert found["aborted"] == []


@pytest.mark.parametrize(
    "was",
    [Availability.UNVERIFIED, Availability.HELD, Availability.LOCKED_2FA],
    ids=lambda was: was.value,
)
async def test_a_restart_does_not_put_a_number_that_was_not_for_sale_on_sale(env, was):
    """A hand-sale may start from a number no run would take. Recovery made each `sellable`."""
    _open(env, was=was)

    settlement.recover()

    with env["sf"]() as session:
        _, account = _rows(session)
        assert account.availability is not Availability.SELLABLE
        # …and closing the drawer still puts it back where it was.
        manual_sales.cancel(session, PHONE, actor="operator")
        assert account.availability is was


async def test_a_restart_after_the_code_does_not_put_the_number_back_on_sale(env):
    """What the operator loses otherwise: the buyer signs in, and the next run sells the
    number to somebody else."""
    _open(env)
    await _read_the_code()

    settlement.recover()

    with env["sf"]() as session:
        offer, account = _rows(session)
        assert account.availability is Availability.OFFERED
        assert offer.state is not OfferState.ABORTED


async def test_a_recorded_hand_sale_that_stopped_in_the_door_is_still_recovered(env, monkeypatch):
    """Only a reservation is left alone. A hand-sale that was recorded and then stopped inside
    the sign-out door is an offer the door can be entered for again, as a run's is."""
    offer_id = _open(env)
    with env["sf"]() as session:
        preview = manual_sales.preview(session, PHONE, BUYER["key"], sign_out=True)
        manual_sales.record(
            session,
            PHONE,
            buyer_key=BUYER["key"],
            price_cents=45,
            sign_out=True,
            confirm_token=preview["confirm_token"],
            offer_id=offer_id,
        )
        session.commit()
    readings = iter(range(1_000_000))
    monkeypatch.setattr(settlement, "sha256_file", lambda path: f"reading {next(readings)}")
    with pytest.raises(settlement.SettlementRefused):
        await settlement.settle(offer_id)

    found = settlement.recover()

    assert found["resumable"] == [offer_id]


# ------------------------------------------------------------------ closing the drawer


async def test_closing_the_drawer_after_a_code_was_read_holds_the_number(env):
    """The buyer may be signed in with it. The number waits for a person (**D98**)."""
    offer_id = _open(env)
    await _read_the_code()

    with env["sf"]() as session:
        answer = manual_sales.cancel(session, PHONE, actor="operator")
        session.commit()

    with env["sf"]() as session:
        offer, account = _rows(session)
        assert account.availability is Availability.HELD
        assert BUYER["display_name"] in (account.held_reason or "")
        assert offer.id == offer_id
        assert offer.state is OfferState.NEEDS_ATTENTION
        assert offer.error_code == manual_sales.CLOSED_AFTER_THE_CODE
        # The guard for the buyer's own sign-in reads the same fact, and names the same buyer.
        assert BUYER["display_name"] in (possession.with_a_buyer(session, account) or "")
    assert answer["cancelled"] is True
    assert answer["availability"] == Availability.HELD.value
    assert BUYER["display_name"] in answer["detail"]


async def test_closing_the_drawer_before_any_code_gives_the_number_back(env):
    """Unchanged: nothing was handed over, so nothing is kept from the operator."""
    _open(env)

    with env["sf"]() as session:
        answer = manual_sales.cancel(session, PHONE, actor="operator")
        session.commit()

    with env["sf"]() as session:
        offer, account = _rows(session)
        assert account.availability is Availability.SELLABLE
        assert offer.state is OfferState.ABORTED
    assert answer["cancelled"] is True
    assert answer["availability"] == Availability.SELLABLE.value


async def test_a_fate_the_operator_recorded_is_kept_when_the_drawer_closes(env):
    """The drawer can end with the number marked frozen or banned. Closing it leaves that.

    The fate is what closes the offer (**D42**). Set aside with none, the offer waits for a
    person since 2026-12-26 (**D98**):
    `test_a_wait_that_ends_does_not_sell_a_number_a_buyer_may_have.py` holds that.
    """
    _open(env)
    await _read_the_code()
    with env["sf"]() as session:
        _, account = _rows(session)
        account.availability = Availability.QUARANTINED
        account.disposition = AccountDisposition.FROZEN
        session.commit()

    with env["sf"]() as session:
        manual_sales.cancel(session, PHONE, actor="operator")
        session.commit()

    with env["sf"]() as session:
        offer, account = _rows(session)
        assert account.availability is Availability.QUARANTINED
        assert offer.state is OfferState.ABORTED


async def test_a_drawer_left_open_for_an_hour_holds_the_number_once_its_code_was_read(env):
    """The reaper closes what nobody finished. It asks the same question first."""
    _open(env)
    await _read_the_code()
    with env["sf"]() as session:
        offer, _ = _rows(session)
        offer.queued_at = utcnow() - timedelta(minutes=61)
        session.commit()

    with env["sf"]() as session:
        released = manual_sales.release_abandoned(session)
        session.commit()

    with env["sf"]() as session:
        offer, account = _rows(session)
        assert account.availability is Availability.HELD
        assert offer.state is OfferState.NEEDS_ATTENTION
    assert released == 1


async def test_a_drawer_left_open_for_an_hour_before_any_code_is_given_back(env):
    _open(env)
    with env["sf"]() as session:
        offer, _ = _rows(session)
        offer.queued_at = utcnow() - timedelta(minutes=61)
        session.commit()

    with env["sf"]() as session:
        manual_sales.release_abandoned(session)
        session.commit()

    with env["sf"]() as session:
        offer, account = _rows(session)
        assert account.availability is Availability.SELLABLE
        assert offer.state is OfferState.ABORTED


async def test_a_number_held_this_way_is_finished_by_hand_with_the_same_buyer(env):
    """*Sell by hand* is how such a sale is finished (**D98**): the drawer opens again."""
    _open(env)
    await _read_the_code()
    with env["sf"]() as session:
        manual_sales.cancel(session, PHONE, actor="operator")
        session.commit()

    with env["sf"]() as session:
        again = manual_sales.start(session, PHONE, BUYER["key"], actor="operator")
        sold = manual_sales.record(
            session, PHONE, buyer_key=BUYER["key"], price_cents=45, offer_id=again["offer_id"]
        )
        session.commit()

    with env["sf"]() as session:
        _, account = _rows(session)
        assert account.availability is Availability.SOLD
        assert session.get(Sale, sold["sale_id"]).price_cents == 45


# ------------------------------------------------------------------ a second buyer


async def test_a_number_one_buyer_has_is_not_sold_by_hand_to_another(env, monkeypatch):
    """Held because TG-LioN may have it. The drawer's door, its preview and *Record* all say
    who has it, and none of them writes anything."""
    await _with_the_buyer(env, monkeypatch, _an_answer_nobody_could_read)
    with env["sf"]() as session:
        _another_buyer(session)
        session.commit()

    with env["sf"]() as session:
        preview = manual_sales.preview(session, PHONE, ANOTHER_BUYER["key"], sign_out=False)
        with pytest.raises(ConflictError) as at_the_door:
            manual_sales.start(session, PHONE, ANOTHER_BUYER["key"], actor="operator")
        with pytest.raises(ConflictError) as at_record:
            manual_sales.record(session, PHONE, buyer_key=ANOTHER_BUYER["key"], price_cents=40)

    assert any(BUYER["display_name"] in blocker for blocker in preview["blockers"])
    assert at_the_door.value.code == manual_sales.WITH_ANOTHER_BUYER
    assert BUYER["display_name"] in at_the_door.value.message
    assert at_record.value.code == manual_sales.WITH_ANOTHER_BUYER
    with env["sf"]() as session:
        _, account = _rows(session)
        assert account.availability is Availability.HELD
        assert session.scalar(select(Offer).where(Offer.source == "manual")) is None
        assert session.scalar(select(Sale)) is None


async def test_a_hand_sale_begun_with_the_buyer_that_has_it_is_not_recorded_for_another(
    env, monkeypatch
):
    """The drawer's buyer list can be changed after the reservation. The record is asked too."""
    await _with_the_buyer(env, monkeypatch, _an_answer_nobody_could_read)
    with env["sf"]() as session:
        _another_buyer(session)
        opened = manual_sales.start(session, PHONE, BUYER["key"], actor="operator")
        session.commit()

    with env["sf"]() as session, pytest.raises(ConflictError) as refused:
        manual_sales.record(
            session,
            PHONE,
            buyer_key=ANOTHER_BUYER["key"],
            price_cents=40,
            offer_id=opened["offer_id"],
        )

    assert refused.value.code == manual_sales.WITH_ANOTHER_BUYER


async def test_the_buyer_that_has_the_number_can_be_sold_it_by_hand(env, monkeypatch):
    """Unchanged, and the point of **D98**: the sale is finished with the buyer that has it."""
    await _with_the_buyer(env, monkeypatch, _an_answer_nobody_could_read)

    with env["sf"]() as session:
        opened = manual_sales.start(session, PHONE, BUYER["key"], actor="operator")
        sold = manual_sales.record(
            session, PHONE, buyer_key=BUYER["key"], price_cents=45, offer_id=opened["offer_id"]
        )
        session.commit()

    with env["sf"]() as session:
        offer = session.get(Offer, sold["offer_id"])
        assert offer.verdict is Verdict.SOLD and offer.stage is OfferStage.DONE


async def test_a_number_a_person_released_can_be_sold_by_hand_to_anybody(env, monkeypatch):
    """A release is the person's word that the first buyer does not have it."""
    await _with_the_buyer(env, monkeypatch, _an_answer_nobody_could_read)
    with env["sf"]() as session:
        _another_buyer(session)
        _, account = _rows(session)
        inventory.set_availability(
            session, account, Availability.SELLABLE, reason="the buyer never took it"
        )
        session.commit()

    with env["sf"]() as session:
        opened = manual_sales.start(session, PHONE, ANOTHER_BUYER["key"], actor="operator")
        sold = manual_sales.record(
            session,
            PHONE,
            buyer_key=ANOTHER_BUYER["key"],
            price_cents=40,
            offer_id=opened["offer_id"],
        )
        session.commit()

    assert sold["availability"] == Availability.SOLD.value


async def test_a_number_the_operator_is_keeping_can_be_sold_by_hand_to_anybody(env):
    """*Held* with no offer open is stock a person set aside, as it always was."""
    _seed(env, after_the_code=[])
    with env["sf"]() as session:
        _another_buyer(session)
        _, account = _rows_without_an_offer(session)
        inventory.set_availability(
            session, account, Availability.HELD, reason="keeping this one", actor="operator"
        )
        session.commit()

    with env["sf"]() as session:
        opened = manual_sales.start(session, PHONE, ANOTHER_BUYER["key"], actor="operator")
        session.commit()

    assert opened["availability"] == Availability.OFFERED.value


async def test_a_held_number_opened_by_hand_and_closed_again_still_says_why(env, monkeypatch):
    """The reservation writes its own line over the reason. Closing it puts the reason back."""
    await _with_the_buyer(env, monkeypatch, _an_answer_nobody_could_read)
    with env["sf"]() as session:
        _, account = _rows(session)
        why = account.held_reason
        assert why and BUYER["display_name"] in why

    with env["sf"]() as session:
        manual_sales.start(session, PHONE, BUYER["key"], actor="operator")
        manual_sales.cancel(session, PHONE, actor="operator")
        session.commit()

    with env["sf"]() as session:
        _, account = _rows(session)
        assert account.availability is Availability.HELD
        assert account.held_reason == why


async def test_a_number_the_operator_was_keeping_is_given_back_with_no_reason_invented(env):
    """*Held* by a person, opened by hand, closed: held again, and nothing written for them."""
    _open(env, was=Availability.HELD)

    with env["sf"]() as session:
        manual_sales.cancel(session, PHONE, actor="operator")
        session.commit()

    with env["sf"]() as session:
        _, account = _rows(session)
        assert account.availability is Availability.HELD
        assert account.held_reason is None


async def test_a_released_number_opened_by_hand_and_closed_carries_no_old_reason(env, monkeypatch):
    """Its old offer is still open, and it is not what the row says: the number is in stock."""
    await _with_the_buyer(env, monkeypatch, _an_answer_nobody_could_read)
    with env["sf"]() as session:
        _, account = _rows(session)
        inventory.set_availability(
            session, account, Availability.SELLABLE, reason="the buyer never took it"
        )
        session.commit()

    with env["sf"]() as session:
        manual_sales.start(session, PHONE, BUYER["key"], actor="operator")
        manual_sales.cancel(session, PHONE, actor="operator")
        session.commit()

    with env["sf"]() as session:
        _, account = _rows(session)
        assert account.availability is Availability.SELLABLE
        assert account.held_reason is None


async def test_a_kept_number_opened_for_one_buyer_can_be_recorded_for_another(env):
    """The drawer's buyer can be changed after its reservation was made. For a number nobody
    has, that is the operator picking the right name, and the reservation is not a claim."""
    offer_id = _open(env, was=Availability.HELD)
    with env["sf"]() as session:
        _another_buyer(session)
        sold = manual_sales.record(
            session,
            PHONE,
            buyer_key=ANOTHER_BUYER["key"],
            price_cents=40,
            offer_id=offer_id,
        )
        session.commit()

    assert sold["availability"] == Availability.SOLD.value
