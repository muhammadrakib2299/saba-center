# ruff: noqa: F811 — see the import of `env` below
"""Telegram's verdict about the session does not move a number that is with a buyer.

Found by the 2026-11-11 review (`docs/REVIEW-2026-11-11.md`, **I2**). An offer in flight is
the ledger's fact, and a refusal must never touch it (`inventory.NEVER_REJECT`). Verification
kept the first half of that: the refusal — the note, the fate, the trail — is skipped for an
*offered* account. The line after it was not guarded, and it wrote the verdict's own
availability onto the row: *quarantined*.

In a hand sale that is the ordinary case, not an edge. The buyer signs in with the login code,
and that ends our session; *Verify now* or *Scan again* on the row then hears *dead* from
Telegram — which is the sale working. The number was set aside in the middle of it, and
recording the sale the buyer had paid for was refused: *"A quarantined account cannot be
recorded as sold."*

The offer keeps the number. What Telegram said is still written — it is a fact, and the row
shows it — and when a hand sale is closed without a sale after such a verdict, the number is
verified again at once, so the verdict is applied by the door that owns it rather than
discovered by the next run.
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

from app.server.domain.states import AccountDisposition, Availability, Liveness, TaskState
from app.server.infra.models import Sale, Task
from app.server.infra.telegram import VerifyOutcome
from app.server.infra.telegram.fake import FakeAccount
from app.server.services import manual_sales, verification

#: What Telegram answers once the buyer has signed in and ended our session.
GONE = {
    "dead": (
        VerifyOutcome.DEAD,
        "Telegram no longer knows this session's key (AUTH_KEY_UNREGISTERED)",
    ),
    "banned": (VerifyOutcome.BANNED, "Telegram has banned this account (USER_DEACTIVATED_BAN)"),
}
VERDICTS = pytest.mark.parametrize("verdict", sorted(GONE))


def _with_a_buyer_by_hand(env) -> int:
    """A hand sale is open on the number: reserved, the drawer in front of the operator."""
    _seed(env, after_the_code=[])
    with env["sf"]() as session:
        opened = manual_sales.start(session, PHONE, BUYER["key"], actor="operator")
        session.commit()
        _, account = _rows_without_an_offer(session)
        assert account.availability is Availability.OFFERED
        return int(opened["offer_id"])


def _telegram_now_says(env, verdict: str) -> None:
    outcome, detail = GONE[verdict]
    env["gw"].accounts[PHONE] = FakeAccount(outcome=outcome, detail=detail)


def _account(env):
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        session.expunge(account)
        return account


@VERDICTS
async def test_the_verdict_leaves_the_number_with_its_offer(env, verdict):
    _with_a_buyer_by_hand(env)
    _telegram_now_says(env, verdict)

    report = await verification.verify_account(PHONE, owner="operator")

    account = _account(env)
    assert account.availability is Availability.OFFERED, (
        f"a number with a buyer was moved to {account.availability.value} by a verification"
    )
    assert account.disposition is None, "…and filed under a fate"
    assert report.rejected is False
    assert report.availability == "offered"


@VERDICTS
async def test_what_telegram_said_is_still_on_the_row(env, verdict):
    """Not hidden: the session *is* gone, and the row and the trail say so."""
    _with_a_buyer_by_hand(env)
    _telegram_now_says(env, verdict)

    await verification.verify_account(PHONE, owner="operator")

    account = _account(env)
    assert account.verify_result == verdict
    assert account.liveness is (Liveness.DEAD if verdict == "dead" else Liveness.BANNED)


async def test_the_sale_the_buyer_paid_for_can_still_be_recorded(env):
    """The review's own ending: *recording the paid sale then fails*."""
    offer_id = _with_a_buyer_by_hand(env)
    _telegram_now_says(env, "dead")
    await verification.verify_account(PHONE, owner="operator")

    with env["sf"]() as session:
        result = manual_sales.record(
            session, PHONE, buyer_key=BUYER["key"], price_cents=45, offer_id=offer_id
        )
        session.commit()

    assert result["availability"] == "sold"
    with env["sf"]() as session:
        assert session.scalar(select(Sale).where(Sale.account_phone == PHONE)) is not None
    assert _account(env).availability is Availability.SOLD


async def test_a_hand_sale_closed_after_the_verdict_has_the_number_verified_again(env):
    """Closed with no sale, the number goes back where it was — carrying a verdict nothing
    has applied. The door that owns it is asked at once."""
    _with_a_buyer_by_hand(env)
    _telegram_now_says(env, "dead")
    await verification.verify_account(PHONE, owner="operator")

    with env["sf"]() as session:
        manual_sales.cancel(session, PHONE, actor="operator")
        session.commit()
        queued = list(
            session.scalars(
                select(Task).where(Task.kind == "verify_account", Task.state == TaskState.PENDING)
            )
        )
    assert len(queued) == 1, "nothing was asked to apply the verdict"

    # …and when it runs, the number is filed as any other dead one is.
    report = await verification.verify_account(PHONE, owner="worker-test")
    account = _account(env)
    assert report.rejected is True
    assert account.availability is Availability.QUARANTINED
    assert account.disposition is AccountDisposition.DEAD


async def test_a_hand_sale_closed_on_a_number_that_still_signs_in_queues_nothing(env):
    _with_a_buyer_by_hand(env)

    with env["sf"]() as session:
        manual_sales.cancel(session, PHONE, actor="operator")
        session.commit()
        queued = session.scalars(select(Task).where(Task.kind == "verify_account")).all()

    assert queued == []


@VERDICTS
async def test_a_number_in_stock_is_still_set_aside_by_the_verdict(env, verdict):
    """What must not change: this is only about a number that is with a buyer."""
    _seed(env, after_the_code=[])
    _telegram_now_says(env, verdict)

    report = await verification.verify_account(PHONE, owner="worker-test")

    account = _account(env)
    assert report.rejected is True
    assert account.availability is Availability.QUARANTINED
    assert account.disposition is AccountDisposition(verdict)
