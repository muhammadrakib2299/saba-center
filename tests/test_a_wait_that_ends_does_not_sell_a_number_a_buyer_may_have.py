"""A *Waiting* that ends does not put a number a buyer may have back on sale (**D98**).

A number is *held* when its login code went to a buyer and nobody could read the answer. Its
offer stays open, and only a person's word puts the number back on sale. *Waiting* went round
that: the click asked nothing, the date passed, the hourly pass put the number on sale, and the
next run could give it to a second buyer (2026-12-26, `todo.md` §53.1).

Every test here has a throwaway database of its own and never opens the app's `data/`. Nothing is
dialled: the list and the hourly pass write rows and queue tasks, and no worker runs.
"""

from __future__ import annotations

import shutil
from datetime import timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select

from app.server.api.routes.accounts import bulk
from app.server.api.schemas import BulkAction
from app.server.config import get_settings, reset_settings_cache
from app.server.domain.errors import ConflictError
from app.server.domain.states import AccountDisposition, Availability, Liveness, OfferState
from app.server.infra.db import reset_engine, session_scope, utcnow
from app.server.infra.models import Account, AuditEvent, Buyer, Offer, Proxy, Task
from app.server.schema import ensure_schema
from app.server.services import (
    audit,
    cloud_password,
    inventory,
    manual_sales,
    possession,
    scrubbing,
)

PHONE = "4915550000001"  # made up


@pytest.fixture(scope="module")
def an_empty_database(tmp_path_factory) -> Path:
    """One database at head, made once: running every migration for every test is slow."""
    folder = tmp_path_factory.mktemp("migrated") / "data"
    with pytest.MonkeyPatch.context() as patch:
        _use(patch, folder)
        ensure_schema()
        reset_engine()
    reset_settings_cache()
    return folder


@pytest.fixture(autouse=True)
def a_throwaway_database(an_empty_database, tmp_path, monkeypatch):
    folder = tmp_path / "own" / "data"
    shutil.copytree(an_empty_database, folder)
    _use(monkeypatch, folder)
    with session_scope() as session:
        for key, name in (("first", "First Buyer"), ("second", "Second Buyer")):
            session.add(Buyer(key=key, display_name=name, bot_handle=f"{key}_bot", active=True))
    yield
    reset_engine()
    reset_settings_cache()


def _use(patch, folder: Path) -> None:
    patch.setenv("TGSELL_DATA_DIR", str(folder))
    patch.setenv("TGSELL_TELEGRAM_FAKE", "true")
    reset_engine()
    reset_settings_cache()
    assert Path(get_settings().data_dir).resolve() == folder.resolve()


# ------------------------------------------------------------------ the stock, and the clicks


@pytest.fixture(autouse=True)
def in_stock(a_throwaway_database) -> None:
    """One number for sale that could be dialled: with credentials, and an exit of its own."""
    with session_scope() as session:
        exit_ = Proxy(kind="socks5", host="exit.invalid", port=1080)
        session.add(exit_)
        session.flush()
        session.add(
            Account(
                phone=PHONE,
                vault_path=f"vault/{PHONE}",
                availability=Availability.SELLABLE,
                liveness=Liveness.ALIVE,
                api_id=1,
                api_hash_enc=b"-",
                proxy_id=exit_.id,
            )
        )


def an_offer(state: OfferState, *, to: str = "first") -> int:
    with session_scope() as session:
        account = inventory.get_account(session, PHONE)
        buyer = session.scalar(select(Buyer).where(Buyer.key == to))
        offer = Offer(
            account_id=account.id,
            account_phone=PHONE,
            buyer_id=buyer.id,
            state=state,
            dry_run=False,
        )
        session.add(offer)
        session.flush()
        return offer.id


def a_buyer_may_have_it(*, to: str = "first") -> int:
    """What a run leaves when the code went and it could not read the answer (**D98**).

    The device beside ours is the buyer's own sign-in, as far as anybody can tell.
    """
    offer_id = an_offer(OfferState.NEEDS_ATTENTION, to=to)
    with session_scope() as session:
        account = inventory.get_account(session, PHONE)
        account.other_sessions = 1
        inventory.set_availability(
            session, account, Availability.HELD, reason="the code went and the answer was not read"
        )
    return offer_id


def click(action: str, **more) -> dict:
    """One press in the list's menu: the request the page sends."""
    with session_scope() as session:
        payload = BulkAction(action=action, phones=[PHONE], **more)
        return bulk(payload, session=session, actor="operator", principal=None)


def already_waiting() -> None:
    """*Waiting* with nobody asked, the way the app filed it before it asked."""
    with session_scope() as session:
        account = inventory.get_account(session, PHONE)
        inventory.set_availability(
            session, account, Availability.QUARANTINED, disposition=AccountDisposition.WAITING
        )


def the_wait_ends() -> dict:
    """The hourly pass, a day after the seven that *Waiting* gives."""
    with session_scope() as session:
        return possession.sweep(session, now=utcnow() + timedelta(days=8))


def now_it_is() -> tuple[Availability, AccountDisposition | None, str]:
    with session_scope() as session:
        account = inventory.get_account(session, PHONE)
        return account.availability, account.disposition, account.held_reason or ""


def tasks() -> int:
    with session_scope() as session:
        return session.scalar(select(func.count(Task.id))) or 0


# ------------------------------------------------------------------ the click


def test_waiting_asks_first_when_a_buyer_may_have_the_number():
    offer_id = a_buyer_may_have_it()

    answer = click("waiting")

    assert answer["changed"] == 0
    asked = answer["skipped"][0]
    assert asked["code"] == possession.WITH_A_BUYER
    assert (asked["buyer"], asked["offer_id"]) == ("First Buyer", offer_id)
    assert "wait" in asked["reason"], "it says what this click would do, not what a release does"
    where, fate, why = now_it_is()
    assert (where, fate) == (Availability.HELD, None)
    assert why == "the code went and the answer was not read"


def test_with_a_persons_word_it_waits_and_comes_back_on_sale():
    offer_id = a_buyer_may_have_it()

    assert click("waiting", buyer_does_not_have_it=True)["changed"] == 1

    assert now_it_is()[1] is AccountDisposition.WAITING
    with session_scope() as session:
        word = session.scalar(
            select(AuditEvent).where(AuditEvent.action == "account.released_from_a_buyer")
        )
        assert word.entity_id == PHONE and word.after["offer_id"] == offer_id
    the_wait_ends()
    assert now_it_is()[0] is Availability.SELLABLE


@pytest.mark.parametrize("fate", ["frozen", "banned", "dead", "deleted", "duplicate", "quarantine"])
def test_a_move_that_does_not_end_by_itself_asks_nothing(fate):
    a_buyer_may_have_it()
    assert click(fate)["changed"] == 1


def test_the_word_is_read_by_the_two_moves_that_end_on_sale():
    for action in ("release", "waiting"):
        BulkAction(action=action, phones=[PHONE], buyer_does_not_have_it=True)
    with pytest.raises(ValidationError, match="only read by release"):
        BulkAction(action="hold", phones=[PHONE], buyer_does_not_have_it=True)


# ------------------------------------------------------------------ the wait's end


def test_a_number_nobody_answered_for_goes_back_to_held():
    offer_id = a_buyer_may_have_it()
    already_waiting()

    passed = the_wait_ends()

    where, fate, why = now_it_is()
    assert (where, fate) == (Availability.HELD, None)
    assert "First Buyer" in why and f"#{offer_id}" in why
    assert passed["released"] == [] and passed["left_alone"] == [PHONE]
    assert tasks() == 0, "a number a buyer may be signed in to is not dialled"
    # And on sale only by the door that asks.
    assert click("release")["skipped"][0]["code"] == possession.WITH_A_BUYER


def test_a_password_reset_is_not_finished_on_such_a_number():
    a_buyer_may_have_it()
    with session_scope() as session:
        account = inventory.get_account(session, PHONE)
        cloud_password.park(session, account, utcnow() + timedelta(days=7), actor="worker")

    the_wait_ends()

    assert now_it_is()[0] is Availability.HELD
    assert tasks() == 0


@pytest.mark.parametrize("closed", [OfferState.SETTLED, OfferState.ABORTED, None])
def test_an_ordinary_wait_still_ends_on_sale(closed):
    if closed is not None:
        an_offer(closed)
    assert click("waiting")["changed"] == 1

    passed = the_wait_ends()

    assert now_it_is()[0] is Availability.SELLABLE
    assert passed["released"] == [PHONE]


# ------------------------------------------------------------------ a person's earlier word


def test_a_released_number_is_not_asked_about_again():
    a_buyer_may_have_it()
    assert click("release", buyer_does_not_have_it=True)["changed"] == 1
    assert click("waiting")["changed"] == 1

    the_wait_ends()

    assert now_it_is()[0] is Availability.SELLABLE


def test_a_released_number_a_run_parked_comes_back_by_itself():
    a_buyer_may_have_it()
    click("release", buyer_does_not_have_it=True)
    with session_scope() as session:
        account = inventory.get_account(session, PHONE)
        possession.park_until_alone(session, account, None, actor="run")

    the_wait_ends()

    assert now_it_is()[0] is Availability.SELLABLE


def test_that_word_answers_for_the_offers_before_it_too():
    a_buyer_may_have_it()
    newest = a_buyer_may_have_it(to="second")
    click("release", buyer_does_not_have_it=True)
    with session_scope() as session:
        session.get(Offer, newest).state = OfferState.SETTLED
    already_waiting()

    the_wait_ends()

    assert now_it_is()[0] is Availability.SELLABLE


def test_a_hand_over_after_that_word_is_a_new_question():
    a_buyer_may_have_it()
    click("release", buyer_does_not_have_it=True)
    a_buyer_may_have_it(to="second")
    already_waiting()

    the_wait_ends()

    where, _, why = now_it_is()
    assert where is Availability.HELD and "Second Buyer" in why


# ------------------------------------------------------------------ the buyer's own sign-in


@pytest.mark.parametrize("fate", ["duplicate", "dead", "quarantine"])
def test_set_aside_its_other_devices_are_still_left_alone(fate):
    a_buyer_may_have_it()
    click(fate)

    with session_scope() as session, pytest.raises(ConflictError) as refused:
        manual_sales.end_other_sessions_now(session, PHONE, actor="operator")
    assert refused.value.code == possession.WITH_A_BUYER
    with session_scope() as session, pytest.raises(ConflictError, match="First Buyer"):
        scrubbing.queue(session, PHONE, actor="operator")
    assert tasks() == 0


def test_set_aside_after_a_persons_word_it_can_be_cleared():
    a_buyer_may_have_it()
    click("release", buyer_does_not_have_it=True)
    click("duplicate")

    with session_scope() as session:
        scrubbing.queue(session, PHONE, actor="operator")
    assert tasks() == 1


# ------------------------------------------------------------------ the sale window's own buttons


def a_hand_sale() -> None:
    with session_scope() as session:
        manual_sales.start(session, PHONE, "first")


def a_code_is_read() -> None:
    """The line the reader leaves on the trail. From here on the buyer may be signed in."""
    with session_scope() as session:
        audit.record(
            session,
            action=manual_sales.CODE_READ,
            actor="worker",
            entity_type="account",
            entity_id=PHONE,
        )


def a_hand_sale_that_ends_in(recorded: str, *, a_code_was_read: bool = True) -> dict:
    """*Sell by hand*, then *Didn't sell? Record what happened*, then the window closes."""
    a_hand_sale()
    if a_code_was_read:
        a_code_is_read()
    assert click(recorded)["changed"] == 1
    with session_scope() as session:
        return manual_sales.cancel(session, PHONE)


NOT_AN_ANSWER = ["waiting", "duplicate", "quarantine"]
"""The window's *not yet, or not its fault*: none of the three says what the buyer did."""


def test_waiting_in_the_sale_window_after_the_code_ends_in_held():
    a_hand_sale_that_ends_in("waiting")
    assert now_it_is()[1] is AccountDisposition.WAITING, "what the person chose stands until then"

    passed = the_wait_ends()

    where, _, why = now_it_is()
    assert where is Availability.HELD and "First Buyer" in why
    # No other device is known here, so it is the pass itself that lists the number.
    assert passed["left_alone"] == [PHONE]


@pytest.mark.parametrize("recorded", NOT_AN_ANSWER)
def test_after_the_code_whoever_puts_it_back_on_sale_is_asked(recorded):
    closed = a_hand_sale_that_ends_in(recorded)

    assert closed["availability"] == "quarantined", "what the person chose stands"
    for move in ("release", "waiting"):
        answer = click(move)
        assert answer["changed"] == 0, f"{move} asked nothing"
        assert answer["skipped"][0]["code"] == possession.WITH_A_BUYER
    with session_scope() as session, pytest.raises(ConflictError, match="First Buyer"):
        scrubbing.queue(session, PHONE, actor="operator")
    with session_scope() as session:
        closing = select(AuditEvent).where(AuditEvent.action == "sale.closed_after_code")
        assert session.scalar(closing).after["held"] is False
    assert "First Buyer does not have it" in (closed["detail"] or ""), (
        "the window says what is left"
    )


@pytest.mark.parametrize("verdict", ["frozen", "banned", "dead", "deleted"])
def test_a_verdict_recorded_in_the_window_is_the_answer(verdict):
    """*It will not be sold*: the buyer's word or Telegram's, written down by a person (**D42**)."""
    closed = a_hand_sale_that_ends_in(verdict)

    assert closed["detail"] is None
    assert click("release")["changed"] == 1, "a misclick costs one click"


@pytest.mark.parametrize("recorded", NOT_AN_ANSWER)
def test_before_any_code_the_window_leaves_no_question(recorded):
    closed = a_hand_sale_that_ends_in(recorded, a_code_was_read=False)

    assert closed["detail"] is None
    assert click("release")["changed"] == 1


def test_waiting_in_the_sale_window_before_any_code_still_ends_on_sale():
    a_hand_sale_that_ends_in("waiting", a_code_was_read=False)

    the_wait_ends()

    assert now_it_is()[0] is Availability.SELLABLE


def test_a_window_that_was_lost_is_cleaned_up_without_losing_the_buyer():
    """The app was off for a week: the wait ends first, and the clean-up comes after it."""
    a_hand_sale()
    a_code_is_read()
    click("waiting")
    the_wait_ends()
    assert now_it_is()[0] is Availability.HELD
    with session_scope() as session:
        session.scalar(select(Offer)).queued_at -= timedelta(hours=2)

    with session_scope() as session:
        assert manual_sales.release_abandoned(session) == 1

    answer = click("release")
    assert answer["changed"] == 0, "the clean-up forgot the buyer"
    assert answer["skipped"][0]["code"] == possession.WITH_A_BUYER


def test_a_hand_sale_nobody_read_a_code_for_has_no_buyer_signed_in():
    """Its window is still open. Its buyer has nothing to sign in with yet."""
    a_hand_sale()
    click("waiting")

    with session_scope() as session:
        scrubbing.queue(session, PHONE, actor="operator")  # not refused
    the_wait_ends()

    assert now_it_is()[0] is Availability.SELLABLE


def test_nor_does_it_hide_the_buyer_before_it():
    offer_id = a_buyer_may_have_it()
    a_hand_sale()
    click("waiting")

    the_wait_ends()

    where, _, why = now_it_is()
    assert where is Availability.HELD and f"#{offer_id}" in why
