"""The account the app speaks through when nothing else is named.

There has always been a default. It was never a choice: `sellers_for` ordered by `created_at`
and every caller took the first row, so the *oldest* connected account read the prices, mirrored
the books and sent the offers — decided by the order the operator happened to connect them in.
§127 found the sharp end of it (with two accounts connected the newer would never have sold
anything) and made the sell dialog *name* the account it had resolved. This makes it something
the operator sets.

The rule these tests exist to hold: **the default changes who is asked first, never who is
eligible.** A default that is paused, unauthorised or in a flood wait is skipped exactly as
before and the others still answer — otherwise choosing a default could stop the app working,
which is the opposite of what it is for.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.server.domain.errors import ConflictError, NotFoundError
from app.server.domain.states import SellerRole
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import SellerAccount
from app.server.services import sellers as sellers_service
from app.server.services.price_sync import seller_choices, sellers_for

OLDER = "10000000001"
NEWER = "10000000002"


@pytest.fixture()
def two_accounts(data_dir: Path):
    """Two connected accounts, `OLDER` created first — the implicit default before this."""
    with session_scope() as session:
        session.add(
            SellerAccount(phone=OLDER, authorized=True, active=True, label="Older", role="both")
        )
        session.flush()
        session.add(
            SellerAccount(phone=NEWER, authorized=True, active=True, label="Newer", role="both")
        )
    return OLDER, NEWER


def _phones(role=SellerRole.OFFERS) -> list[str]:
    with session_scope() as session:
        return [row.phone for row in sellers_for(session, role)]


def test_without_a_choice_the_oldest_still_leads(two_accounts) -> None:
    """The premise, and the behaviour an installation that never chooses keeps."""
    assert _phones() == [OLDER, NEWER]


def test_the_chosen_account_leads(two_accounts) -> None:
    with session_scope() as session:
        sellers_service.set_default(session, NEWER)
    assert _phones() == [NEWER, OLDER], "a run with no explicit choice speaks through this one"


def test_exactly_one_account_is_the_default(two_accounts) -> None:
    """The invariant a column cannot state on its own."""
    with session_scope() as session:
        sellers_service.set_default(session, NEWER)
        sellers_service.set_default(session, OLDER)
    with session_scope() as session:
        defaults = [
            row.phone
            for row in session.scalars(select(SellerAccount).where(SellerAccount.is_default))
        ]
    assert defaults == [OLDER]


def test_a_paused_default_is_skipped_and_the_other_still_answers(two_accounts) -> None:
    """Ordering, not permission. Choosing a default must never be able to stop a run."""
    with session_scope() as session:
        sellers_service.set_default(session, NEWER)
        session.scalar(select(SellerAccount).where(SellerAccount.phone == NEWER)).active = False

    assert _phones() == [OLDER], "the paused default is out; the other one still sells"


def test_a_default_in_a_flood_wait_is_skipped(two_accounts) -> None:
    from datetime import timedelta

    with session_scope() as session:
        sellers_service.set_default(session, NEWER)
        row = session.scalar(select(SellerAccount).where(SellerAccount.phone == NEWER))
        row.cooldown_until = utcnow() + timedelta(hours=1)

    assert _phones() == [OLDER]


def test_a_default_whose_role_does_not_cover_the_job_is_skipped(two_accounts) -> None:
    with session_scope() as session:
        sellers_service.set_default(session, NEWER)
        session.scalar(
            select(SellerAccount).where(SellerAccount.phone == NEWER)
        ).role = SellerRole.PRICES

    assert _phones(SellerRole.OFFERS) == [OLDER]
    assert _phones(SellerRole.PRICES) == [NEWER, OLDER], "still the default for what it can do"


def test_the_picker_lists_the_default_first_and_says_which_it_is(two_accounts) -> None:
    """`seller_choices` shows every account, eligible or not — a picker that omits the one the
    operator is looking for gives the one answer a screen must never give."""
    with session_scope() as session:
        sellers_service.set_default(session, NEWER)
        choices = seller_choices(session, SellerRole.OFFERS)
        listed = [(row.phone, ok, row.is_default) for row, ok, _ in choices]

    assert listed == [(NEWER, True, True), (OLDER, True, False)]


def test_a_paused_default_still_leads_the_picker_with_its_reason(two_accounts) -> None:
    """It is out of `sellers_for` but must stay visible and stay marked, or the operator
    cannot see why the run chose somebody else."""
    with session_scope() as session:
        sellers_service.set_default(session, NEWER)
        session.scalar(select(SellerAccount).where(SellerAccount.phone == NEWER)).active = False
        choices = seller_choices(session, SellerRole.OFFERS)
        listed = [(row.phone, ok, reason, row.is_default) for row, ok, reason in choices]

    assert listed[0] == (NEWER, False, "paused", True)
    assert listed[1][:2] == (OLDER, True)


def test_an_account_that_is_not_signed_in_cannot_be_made_the_default(two_accounts) -> None:
    with session_scope() as session:
        session.scalar(select(SellerAccount).where(SellerAccount.phone == NEWER)).authorized = False
    with session_scope() as session, pytest.raises(ConflictError):
        sellers_service.set_default(session, NEWER)


def test_an_unknown_number_is_refused(two_accounts) -> None:
    with session_scope() as session, pytest.raises(NotFoundError):
        sellers_service.set_default(session, "99999999999")


def test_sales_can_be_asked_for_one_account(two_accounts) -> None:
    """`seller=<phone>` is the question a page following the default asks.

    `earned_here()` answers *"any account this app still holds"*, which is the right question
    for keeping a deleted account's takings apart. Once the operator has named a default, the
    narrower one — *whose* — has to be answerable too, and an unattributed sale still belongs
    to neither.
    """
    from app.server.infra.models import Buyer, Offer, Sale

    with session_scope() as session:
        buyer = Buyer(key="b", display_name="B", bot_handle="@b", peer_id=1, active=True)
        session.add(buyer)
        session.flush()
        older = session.scalar(select(SellerAccount).where(SellerAccount.phone == OLDER))
        newer = session.scalar(select(SellerAccount).where(SellerAccount.phone == NEWER))
        for seller_id, phone, cents in (
            (older.id, "111", 100),
            (newer.id, "222", 200),
            (None, "333", 300),  # a hand sale: nobody observed who made it
        ):
            offer = Offer(
                account_phone=phone, buyer_id=buyer.id, seller_account_id=seller_id, dry_run=False
            )
            session.add(offer)
            session.flush()
            session.add(
                Sale(
                    offer_id=offer.id,
                    buyer_id=buyer.id,
                    account_phone=phone,
                    price_cents=cents,
                    sold_at=utcnow(),
                    source="app",
                )
            )

    from app.server.services import reconciliation

    def total(condition) -> int:
        with session_scope() as session:
            return int(
                session.scalar(
                    select(func.coalesce(func.sum(Sale.price_cents), 0)).where(condition)
                )
                or 0
            )

    assert total(reconciliation.earned_by(OLDER)) == 100
    assert total(reconciliation.earned_by(NEWER)) == 200
    assert total(reconciliation.earned_here()) == 300, "both held accounts, not the hand sale"
    assert total(reconciliation.earned_by("99999999999")) == 0, "an account we do not hold"


def test_deleting_the_default_takes_the_default_with_it(two_accounts) -> None:
    """Why this is a column and not a stored phone number in `settings`: a settings row would
    outlive the account it names and point at nothing."""
    with session_scope() as session:
        sellers_service.set_default(session, NEWER)
        sellers_service.delete_account(session, NEWER)

    with session_scope() as session:
        assert session.scalars(select(SellerAccount).where(SellerAccount.is_default)).all() == []
    assert _phones() == [OLDER], "the survivor is what a run resolves to"
