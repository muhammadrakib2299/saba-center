# ruff: noqa: F811 — see the import of `env` below
"""A session Telegram says belongs to another number is not sold under this one.

Found by the 2026-11-11 review (`docs/REVIEW-2026-11-11.md`, **I7**). An account's number is
the name of its file (**B1**), and nothing ever asked Telegram whether that is the number the
session signs in as. Telegram says it on every verification — *who am I?* answers with a
phone — and the answer was thrown away. A pair saved under the wrong name is a live session,
so it verified *alive*, went *sellable*, and would be offered as the number in its file name:
the buyer asks Telegram for that number's login code, the code goes to that number's own
devices, and the session we hold never sees it. Every offer of it is spent learning that.

Telegram's own word settles it. When the number it reports is not the account's, the account
is set aside with both numbers on the row, and nothing offers it.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

# The rig, reused — imported as the top-level module pytest loads it as, never via `tests.…`
# (see `test_one_sale_per_number_per_buyer.py`). `env` is a fixture, so it lands under that
# name here and every test's `env` parameter "redefines" it (F811).
from test_the_buyers_own_sign_in_is_never_ended import (
    BUYER,
    PHONE,
    _rows_without_an_offer,
    _seed,
    env,  # noqa: F401
)

from app.server.domain.phones import same_number
from app.server.domain.states import Availability, Liveness
from app.server.infra.models import Buyer
from app.server.infra.telegram.fake import FakeAccount
from app.server.services import manual_sales, selling, verification

ANOTHER = "5215599999999"


def _account(env):
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        session.expunge(account)
        return account


def _telegram_says_it_is(env, phone: str | None) -> None:
    env["gw"].accounts[PHONE] = FakeAccount(reports_phone=phone)


async def test_a_session_that_answers_as_another_number_is_set_aside(env):
    _seed(env, after_the_code=[])
    _telegram_says_it_is(env, ANOTHER)

    report = await verification.verify_account(PHONE, owner="worker-test")

    assert report.outcome == "wrong_number"
    account = _account(env)
    assert account.availability is Availability.QUARANTINED, "it is still in stock"
    assert account.disposition is None, "not dead, banned or frozen: the session signs in"
    assert account.liveness is Liveness.ALIVE
    assert account.verify_result == "wrong_number"


async def test_the_row_names_both_numbers(env):
    """So the person reading it can put the file right."""
    _seed(env, after_the_code=[])
    _telegram_says_it_is(env, ANOTHER)

    report = await verification.verify_account(PHONE, owner="worker-test")

    for said in (report.detail, _account(env).notes or ""):
        assert f"+{ANOTHER}" in said and f"+{PHONE}" in said, said


async def test_nothing_offers_it(env):
    _seed(env, after_the_code=[])
    _telegram_says_it_is(env, ANOTHER)
    await verification.verify_account(PHONE, owner="worker-test")

    with env["sf"]() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == BUYER["key"]))
        taken, skipped = selling.eligible(session, buyer, [PHONE])

    assert taken == []
    assert [reason.kind for _phone, reason in skipped] == ["not_sellable"]


async def test_asked_again_it_stays_aside(env):
    _seed(env, after_the_code=[])
    _telegram_says_it_is(env, ANOTHER)
    await verification.verify_account(PHONE, owner="worker-test")

    again = await verification.verify_account(PHONE, owner="operator")

    assert again.outcome == "wrong_number"
    account = _account(env)
    assert account.availability is Availability.QUARANTINED
    assert (account.notes or "").count(f"+{ANOTHER}") == 1, "the same line was written twice"


@pytest.mark.parametrize(
    "reported",
    [
        PHONE,
        f"+{PHONE}",
        f"+{PHONE[:2]} {PHONE[2:5]} {PHONE[5:]}",
        f"{PHONE[:2]}1{PHONE[2:]}",
        "",
        None,
    ],
    ids=["the_same", "with_a_plus", "with_spaces", "with_mexico_s_1", "empty", "not_said"],
)
async def test_the_same_number_however_telegram_writes_it_is_the_same_number(env, reported):
    """…and a number Telegram does not say is nothing to conclude from.

    The stock here is Mexican, and a Mexican mobile is written two ways: ``52 686…`` and, on
    accounts older than 2019, ``52 1 686…``. Telegram writes whichever the account was made
    with. Setting good stock aside over that digit would cost far more than this check saves.
    """
    _seed(env, after_the_code=[])
    _telegram_says_it_is(env, reported)

    report = await verification.verify_account(PHONE, owner="worker-test")

    assert report.outcome == "alive"
    assert _account(env).availability is Availability.SELLABLE


async def test_a_number_with_a_buyer_is_left_with_its_offer_and_the_row_still_says_it(env):
    """The ledger's row (review I2): where it is belongs to the offer. What Telegram said is
    still written."""
    _seed(env, after_the_code=[])
    with env["sf"]() as session:
        manual_sales.start(session, PHONE, BUYER["key"], actor="operator")
        session.commit()
    _telegram_says_it_is(env, ANOTHER)

    report = await verification.verify_account(PHONE, owner="operator")

    account = _account(env)
    assert account.availability is Availability.OFFERED
    assert report.outcome == "wrong_number"
    assert f"+{ANOTHER}" in (account.notes or "")


@pytest.mark.parametrize(
    ("one", "other", "same"),
    [
        ("526862462272", "526862462272", True),
        ("526862462272", "+52 686 246 2272", True),
        ("526862462272", "5216862462272", True),  # Mexico's mobile 1
        ("5491112345678", "541112345678", True),  # Argentina's 9
        ("5511912345678", "551112345678", True),  # Brazil's ninth digit
        ("526862462272", "526862462299", False),  # the next SIM of the same batch
        ("526862462272", "905376195445", False),
        ("1234567", "1234567", True),
        ("91234567", "1234567", False),  # too short to call the same on its tail
    ],
)
def test_two_spellings_of_one_number(one, other, same):
    assert same_number(one, other) is same
    assert same_number(other, one) is same
