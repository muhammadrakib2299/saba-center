"""A run's own counters, while it is still running.

Every figure on the `sell_runs` row — `offered`, `sold`, `duplicate`, `failed`, `unknown`,
`earned_cents` — was written **once**, after the loop. So for the whole of a live run they all
read zero, and the console's header said this over the operator's own screen:

    0 of 3 offered · 1 sold · $0.90 pending

A sale it had already booked, above a count that had not moved. Both numbers come from the same
run row; one of them simply was not being kept. The board (`GET /sell/runs/live`) reads the same
columns and had the same hole — every card showed `0 sent` until its run ended.

So the tally is published after each account. It is commentary on the work, not the work, and
these tests pin both halves of that: the counters move, and a failure to write them never costs
an account.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.server.domain.states import RunState, Verdict
from app.server.infra.db import session_scope
from app.server.infra.models import SellRun
from app.server.services import selling
from tests.conftest import TGLION_PEER, safe_mode_off

pytestmark = pytest.mark.asyncio

SECOND = "34643850914"


def _second_account(tmp_path, phone: str = SECOND, iso: str = "sy") -> None:
    """A second sellable account, so the run has somewhere to be when the row is read."""
    from app.server.domain.states import Availability, Liveness
    from app.server.services import inventory
    from app.server.services.importing import Importer
    from tests.conftest import make_pair

    source = tmp_path / f"pair-{phone}"
    make_pair(source, phone, reg_country=iso)
    Importer().run(source)
    with session_scope() as session:
        account = inventory.get_account(session, phone)
        inventory.record_verification(
            session,
            account,
            liveness=Liveness.ALIVE,
            availability=Availability.SELLABLE,
            result="alive",
        )


def _allow_live() -> None:
    from app.server.services import buyers as buyers_service

    with session_scope() as session:
        buyers_service.get_buyer(session, "tglion").live_runs_enabled = True


def _token(phones: list[str]) -> str:
    from app.server.services import settlement

    with session_scope() as session:
        token, _ = settlement.issue_confirm_token(session, buyer_key="tglion", phones=phones)
    return token


def _run_row() -> SellRun:
    with session_scope() as session:
        return session.scalars(select(SellRun).order_by(SellRun.id.desc())).first()


async def test_the_counters_are_written_while_the_run_is_still_going(
    selling_world, monkeypatch, tmp_path
) -> None:
    """The bug, caught where it happened rather than at the end.

    **Two accounts**, and the row is read from inside the second one's settlement. That is the
    only shape that proves anything: with one account, `settle` runs before the account is
    appended, so `offered` is legitimately 0 at that moment and a passing assertion would be
    measuring nothing. On the second, the first is already through — so a row still reading 0
    is the bug, and a row reading 1 is the fix.

    Read from a separate session, the way an API request reads it.
    """
    from tests.conftest import SELL_PHONE

    safe_mode_off(monkeypatch)
    _second_account(tmp_path)
    _allow_live()
    selling_world.chat(TGLION_PEER).default_reply = ["\U0001f389 Congrats Add 1$"]

    seen: list[tuple[int, str]] = []
    from app.server.services import settlement

    original = settlement.settle

    async def spy(offer_id: int, *, actor: str = "worker", lease_owner: str | None = None):
        result = await original(offer_id, actor=actor, lease_owner=lease_owner)
        row = _run_row()
        seen.append((row.offered, str(row.state)))
        return result

    monkeypatch.setattr(settlement, "settle", spy)

    phones = [SELL_PHONE, SECOND]
    outcome = await selling.run_offers(
        buyer_key="tglion", phones=phones, dry_run=False, confirm_token=_token(phones)
    )

    assert len(outcome.offers) == 2, f"both accounts were offered: {outcome.offers}"
    assert len(seen) == 2, "the spy ran for each"
    # The first: nothing appended yet, so 0 is correct and says nothing either way.
    # The second: the first account is through, and the row must know it.
    assert seen[1][0] == 1, (
        f"the row still read {seen[1][0]} offered while the second account was settling — "
        "the counters are not being published as the run goes"
    )
    assert seen[1][1] == "running", "and it was read while the run was still running"


async def test_progress_never_marks_a_running_run_as_finished(selling_world, monkeypatch) -> None:
    """The counters move; the ending does not.

    `state`, `stop_reason` and `ended_at` are the ending's business. Writing them from the
    progress hook would make a run that is still selling look finished — on the board, in the
    *Live runs* count, and to `sellers_running`, which is what stops two runs sharing an
    account.
    """
    from tests.conftest import SELL_PHONE

    safe_mode_off(monkeypatch)
    _allow_live()
    selling_world.chat(TGLION_PEER).default_reply = [f"\U0001f389 Congrats +{SELL_PHONE} Add 1$"]

    states: list[str] = []
    from app.server.services import settlement

    original = settlement.settle

    async def spy(offer_id: int, *, actor: str = "worker", lease_owner: str | None = None):
        result = await original(offer_id, actor=actor, lease_owner=lease_owner)
        row = _run_row()
        states.append(str(row.state))
        assert row.ended_at is None, "a run that is still going has not ended"
        assert row.stop_reason is None, "and has no reason for stopping"
        return result

    monkeypatch.setattr(settlement, "settle", spy)
    await selling.run_offers(
        buyer_key="tglion",
        phones=[SELL_PHONE],
        dry_run=False,
        confirm_token=_token([SELL_PHONE]),
    )

    assert states == ["running"]
    finished = _run_row()
    assert finished.state is RunState.COMPLETED, "and the ending still writes itself"
    assert finished.ended_at is not None


async def test_a_failed_progress_write_does_not_cost_an_account(selling_world, monkeypatch) -> None:
    """The accounts are the work; this is the commentary.

    A run must never fail because a counter could not be written. The whole point of the hook
    is a screen that reads better, and a screen is not worth an account.
    """
    from tests.conftest import SELL_PHONE

    safe_mode_off(monkeypatch)
    _allow_live()
    selling_world.chat(TGLION_PEER).default_reply = [f"\U0001f389 Congrats +{SELL_PHONE} Add 1$"]

    def explode(_run_id, _outcome):
        raise RuntimeError("the database went away")

    monkeypatch.setattr(selling, "_publish_progress", explode)

    outcome = await selling.run_offers(
        buyer_key="tglion",
        phones=[SELL_PHONE],
        dry_run=False,
        confirm_token=_token([SELL_PHONE]),
    )

    assert outcome.offers[0].verdict is Verdict.SOLD, "the sale still happened"
    assert selling_world.logged_out == [SELL_PHONE], "and the account still went"


async def test_the_final_figures_are_still_the_final_figures(selling_world, monkeypatch) -> None:
    """Publishing as it goes must not change what the row says at the end — the ledger, the
    Sales page and the Dashboard all read these."""
    from tests.conftest import SELL_PHONE

    safe_mode_off(monkeypatch)
    _allow_live()
    selling_world.chat(TGLION_PEER).default_reply = [f"\U0001f389 Congrats +{SELL_PHONE} Add 1$"]

    await selling.run_offers(
        buyer_key="tglion",
        phones=[SELL_PHONE],
        dry_run=False,
        confirm_token=_token([SELL_PHONE]),
    )

    row = _run_row()
    assert row.offered == 1
    assert row.candidate_count == 1
    assert row.state is RunState.COMPLETED
    assert row.earned_cents >= 0


# ------------------------------------------------- the console knows its account


async def test_the_console_says_which_account_it_speaks_through(
    selling_world, monkeypatch, client
) -> None:
    """With one run at a time this was merely missing. Now that runs overlap one per connected
    account (§148), it is the fact that tells two open consoles apart — same buyer, same
    minute, different account."""
    from tests.conftest import SELL_PHONE, TEST_PASSPHRASE

    safe_mode_off(monkeypatch)
    _allow_live()
    selling_world.chat(TGLION_PEER).default_reply = [f"\U0001f389 Congrats +{SELL_PHONE} Add 1$"]
    await selling.run_offers(
        buyer_key="tglion",
        phones=[SELL_PHONE],
        dry_run=False,
        confirm_token=_token([SELL_PHONE]),
    )
    run_id = _run_row().id

    client.post(
        "/api/v1/auth/unlock",
        json={"passphrase": TEST_PASSPHRASE},
        headers={"X-Requested-With": "tg-sell"},
    )
    live = client.get(f"/api/v1/sell/runs/{run_id}/live")

    assert live.status_code == 200, live.text
    body = live.json()
    assert "seller_phone" in body and "seller_label" in body
    assert body["seller_phone"] == "10000000000", "the connected account the fixture runs through"
