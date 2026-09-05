"""Selling twenty German numbers and thirty Venezuelan ones at the same time.

The operator wants two runs at once: a set of accounts, a buyer and a connected Telegram
account; then another set, another bot, another account. Most of what that needs was already
here — `sell_runs.seller_account_id`, a `seller_phone` argument, a picker in the modal — and
what was missing was that the worker ran one task at a time.

Lifting that alone would have been a bug, not a feature. Two runs sharing one connected
account interleave in the **same buyer chat**: `/sell`, a number, a code, two scripts, one
conversation. So concurrency is bounded by the thing that actually collides — at most one live
run per connected account — and these are the tests for that boundary.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.server.domain.errors import ConflictError
from app.server.domain.states import RunState, SellerRole
from app.server.infra.db import session_scope
from app.server.infra.models import Buyer, SellerAccount, SellRun
from app.server.services import buyers as buyers_service
from app.server.services import selling
from app.server.services.price_sync import seller_choices


def _seller(session, phone: str, *, default: bool = False) -> SellerAccount:
    row = SellerAccount(
        phone=phone,
        authorized=True,
        active=True,
        is_default=default,
        label=f"acct {phone[-4:]}",
        session_path=f"/vault/sellers/{phone}.session",
    )
    session.add(row)
    session.flush()
    return row


def _buyer_id(session) -> int:
    return session.scalar(select(Buyer.id).order_by(Buyer.id))


def _run(session, seller_id: int | None, *, state: RunState = RunState.RUNNING) -> SellRun:
    run = SellRun(
        buyer_id=_buyer_id(session),
        seller_account_id=seller_id,
        state=state,
        dry_run=False,
        params={},
    )
    session.add(run)
    session.flush()
    return run


@pytest.fixture()
def two_sellers(data_dir):
    with session_scope() as session:
        buyers_service.seed_buyers(session)
        _seller(session, "8801351643115", default=True)
        _seller(session, "8801325075611")
    yield


# ------------------------------------------------------------------ who is busy


def test_nobody_is_running_to_begin_with(two_sellers) -> None:
    with session_scope() as session:
        assert selling.sellers_running(session) == {}


def test_a_live_run_holds_its_own_account_and_no_other(two_sellers) -> None:
    """The whole point: one account busy, the other free to start a second run."""
    with session_scope() as session:
        first = session.scalar(select(SellerAccount).where(SellerAccount.is_default.is_(True)))
        other = session.scalar(select(SellerAccount).where(SellerAccount.is_default.is_(False)))
        run = _run(session, first.id)
        busy = selling.sellers_running(session)

        assert busy == {first.id: run.id}
        assert other.id not in busy, "the second account is free — that is the feature"


def test_a_finished_run_holds_nothing(two_sellers) -> None:
    """Only `running` counts. A completed run leaves its account free, or an operator who ran
    once could never run again."""
    with session_scope() as session:
        seller = session.scalar(select(SellerAccount))
        for state in (RunState.COMPLETED, RunState.STOPPED, RunState.FAILED):
            _run(session, seller.id, state=state)

        assert selling.sellers_running(session) == {}


def test_the_run_named_is_the_first_one(two_sellers) -> None:
    """Two live runs on one account should be impossible, but if the database ever holds them
    the error names the oldest — the one to wait for, not whichever came back first."""
    with session_scope() as session:
        seller = session.scalar(select(SellerAccount))
        first = _run(session, seller.id)
        _run(session, seller.id)

        assert selling.sellers_running(session)[seller.id] == first.id


def test_a_run_with_no_seller_holds_nothing(two_sellers) -> None:
    """`seller_account_id` is nullable, and a null must not key the map."""
    with session_scope() as session:
        _run(session, None)

        assert selling.sellers_running(session) == {}


# ------------------------------------------------- the picker says so before it is picked


def test_a_busy_account_is_offered_as_ineligible_not_hidden(two_sellers) -> None:
    """ "It is not in the list" is the one answer a picker must never give. A busy account is
    still shown, with the run that holds it as the reason — the same shape a cooldown or a
    lost authorisation already uses."""
    with session_scope() as session:
        first = session.scalar(select(SellerAccount).where(SellerAccount.is_default.is_(True)))
        run = _run(session, first.id)
        busy = selling.sellers_running(session)
        choices = seller_choices(session, SellerRole.OFFERS)

        shown = {row.phone: (ok and row.id not in busy) for row, ok, _ in choices}
        assert len(choices) == 2, "both accounts are still listed"
        assert shown[first.phone] is False
        assert shown["8801325075611"] is True
        assert busy[first.id] == run.id, "and the reason can name the run"


# ------------------------------------------------------------------ the worker


def test_a_run_may_share_the_worker_with_another_run() -> None:
    """Safe **because of the guard, not despite it**. Without one live run per account this
    line would let two scripts interleave in one conversation."""
    from app.server import worker

    assert "sell_run" in worker.PARALLEL_KINDS


def test_a_run_still_outranks_background_work() -> None:
    """Concurrency must not cost a run its priority — an operator watches this one hardest."""
    from app.server import worker

    assert "sell_run" in worker.INTERACTIVE_KINDS


# ------------------------------------------------------------------ the guard refuses


@pytest.mark.asyncio
async def test_a_second_run_on_a_busy_account_is_refused_by_name(selling_world) -> None:
    """The guard itself, through `run_offers`.

    It refuses *before* writing a run row or touching an account, and the message names the run
    the operator is waiting for — "busy" without a number is a dead end.
    """
    from tests.conftest import SELL_PHONE

    with session_scope() as session:
        seller = session.scalar(select(SellerAccount))
        held = _run(session, seller.id)
        run_id = held.id
        before = len(list(session.scalars(select(SellRun))))

    with pytest.raises(ConflictError, match=f"#{run_id}"):
        await selling.run_offers(
            buyer_key="tglion",
            phones=[SELL_PHONE],
            dry_run=True,
            seller_phone=seller.phone,
        )

    with session_scope() as session:
        after = len(list(session.scalars(select(SellRun))))
        assert after == before, "refused before a run row was written"


@pytest.mark.asyncio
async def test_a_finished_run_frees_its_account_for_the_next(selling_world) -> None:
    """The other half: the guard must let go, or one run would be all an operator ever got."""
    from tests.conftest import SELL_PHONE

    with session_scope() as session:
        seller = session.scalar(select(SellerAccount))
        _run(session, seller.id, state=RunState.COMPLETED)

    # No refusal — a completed run holds nothing.
    outcome = await selling.run_offers(
        buyer_key="tglion", phones=[SELL_PHONE], dry_run=True, seller_phone=seller.phone
    )
    assert outcome is not None


@pytest.mark.asyncio
async def test_asking_for_no_account_in_particular_takes_a_free_one(selling_world) -> None:
    """*Whichever is free* — which the modal has always called this option, and which only
    became true when runs could overlap.

    `sellers_for` knows about roles, cooldowns and lost authorisations; it did not know who was
    mid-run. Without this the second run an operator starts without naming an account would
    pick the default, find it busy, and refuse — on the one path taken by an operator who does
    not care which account is used.
    """
    from tests.conftest import SELL_PHONE

    with session_scope() as session:
        default = session.scalar(select(SellerAccount))
        # A second connected account, free.
        spare = _seller(session, "8801325075611")
        _run(session, default.id)
        spare_id = spare.id

    outcome = await selling.run_offers(buyer_key="tglion", phones=[SELL_PHONE], dry_run=True)

    assert outcome is not None
    with session_scope() as session:
        newest = session.scalars(select(SellRun).order_by(SellRun.id.desc())).first()
        assert newest.seller_account_id == spare_id, "it took the account that was free"
