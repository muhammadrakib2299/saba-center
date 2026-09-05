"""The safety guard, and the three ways this application was undermining it.

**D48** settled what the guard is: safe mode stays on, and a confirmed sale opens a short,
account-scoped window for the one number it is selling. Nothing else, ever. The operator should
never have a reason to touch the switch — a hand-sale opens its own window, a live run opens one
per account, and both shut the instant they are done.

The audit log on the operator's own machine says otherwise. The guard was switched **off and
back on three times in two days** — 2026-09-04 18:25 (11 seconds), 20:05 (31 minutes),
2026-09-05 05:10 (27 seconds). That is not somebody changing a policy. That is somebody trying
a switch to see whether a screen changes, and the screen that sent them there is in here.

Three separate things, tested separately:

1. **The Getting Started checklist demanded the guard be off**, in a step whose own description
   said *"Safe mode stays on"*. A checklist that cannot be finished with the guard on is an
   instruction to turn it off.
2. **The gateway's own guard had no test at all.** `FakeGateway.log_out` signed out
   unconditionally, so the check in `TelethonAccountSession.log_out` — the last lock on the
   one door that cannot be reopened — could have been deleted with a green suite.
3. **The window was shorter than the queue it had to survive.** 90 seconds against a lease
   ceiling of 300.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.server.infra.db import session_scope
from app.server.infra.models import Buyer
from app.server.infra.telegram import SafeModeError, set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.services import app_settings, onboarding, safety
from app.server.services import buyers as buyers_service


def _credential(phone: str):
    """A dialable credential. Nothing here touches the vault — the fake never opens a file."""
    from pathlib import Path

    from app.server.infra.telegram.gateway import AccountCredential

    return AccountCredential(
        phone=phone, session_path=Path(f"/vault/{phone}.session"), api_id=6, api_hash="hash"
    )


@pytest.fixture()
def gateway(data_dir):
    """The in-memory Telegram — which, since 2026-09-05, enforces the guard like the real one."""
    fake = FakeGateway()
    set_gateway(fake)
    yield fake
    set_gateway(None)


# ================================================ 1. the checklist and the switch


def _steps(session) -> dict[str, dict]:
    return {step["key"]: step for step in onboarding.status(session)["steps"]}


def test_the_checklist_never_asks_for_the_guard_to_be_off(data_dir) -> None:
    """The bug, stated as the property it broke.

    Allowing a buyer to sell live is the whole of this step. With the guard **on** — which is
    where it is meant to live — the step must read done, because there is nothing else to do.
    It did not, and the operator was left with one unfinished item pointing at the one control
    standing between a mistake and an account that cannot be got back.
    """
    with session_scope() as session:
        buyers_service.seed_buyers(session)
        session.scalar(select(Buyer).order_by(Buyer.id)).live_runs_enabled = True

    assert app_settings.safe_mode() is True, "the premise: the guard is on, as it should be"

    with session_scope() as session:
        assert _steps(session)["live"]["done"] is True


def test_the_checklist_finishes_with_the_guard_on(data_dir, tmp_path) -> None:
    """The same thing one level up: `complete` is what the panel reads to disappear.

    While the `live` step depended on the guard, `complete` could never be true on a correctly
    configured machine — so the panel stayed on the Dashboard for ever, still asking.
    """
    from app.server.infra.db import utcnow
    from app.server.infra.models import BuyerCountryPrice, SellerAccount
    from app.server.services.importing import Importer
    from tests.conftest import make_pair

    with session_scope() as session:
        buyers_service.seed_buyers(session)
        buyer = session.scalar(select(Buyer).order_by(Buyer.id))
        buyer.live_runs_enabled = True
        session.add(
            SellerAccount(
                phone="8801351643115",
                authorized=True,
                active=True,
                session_path="/vault/sellers/x.session",
            )
        )
        session.add(
            BuyerCountryPrice(
                buyer_id=buyer.id, country_iso="DE", price_cents=100, observed_at=utcnow()
            )
        )

    make_pair(tmp_path / "d", "491625676616")
    Importer().run(tmp_path / "d")
    with session_scope() as session:
        from app.server.domain.states import Liveness
        from app.server.services import inventory

        inventory.get_account(session, "491625676616").liveness = Liveness.ALIVE

    with session_scope() as session:
        status = onboarding.status(session)

    assert app_settings.safe_mode() is True
    assert status["complete"] is True, (
        "every step done and the guard still on — which is the configuration this "
        f"application is supposed to run in. Undone: "
        f"{[s['key'] for s in status['steps'] if not s['done']]}"
    )


def test_no_step_reports_the_guard_at_all(data_dir) -> None:
    """The field went with the condition.

    `safe_mode` rode along on the `live` step and nothing on screen ever read it. A dead field
    carrying a retired idea is how the idea comes back.
    """
    with session_scope() as session:
        assert not any("safe_mode" in step for step in onboarding.status(session)["steps"])


# ================================================ 2. the last lock on the door


@pytest.mark.asyncio
async def test_the_gateway_refuses_a_sign_out_with_no_window_open(gateway) -> None:
    """Settlement checks safe mode long before here. This is the *second* lock.

    It exists because settlement is a hundred lines of ordering — archive, write the sale, sign
    out, purge — and a reordering that walked past its own check would find nothing else in the
    way. Until 2026-09-05 nothing tested it: the fake signed out unconditionally, so deleting
    the real check left the suite green.
    """
    session = await gateway.account_session(_credential("491625676616"))

    assert safety.active("491625676616") is True, "the premise: no window is open"
    with pytest.raises(SafeModeError):
        await session.log_out()
    assert gateway.logged_out == [], "and nothing was signed out"


@pytest.mark.asyncio
async def test_the_window_lets_that_one_account_through_and_no_other(gateway) -> None:
    """The other half. A guard that refuses everything is not a guard, it is a wall — the
    whole design is that a confirmed sale opens the door for **its own** number."""
    mine = _credential("491625676616")
    other = _credential("584244954614")

    safety.defuse("491625676616")
    try:
        await (await gateway.account_session(mine)).log_out()
        assert gateway.logged_out == ["491625676616"]

        with pytest.raises(SafeModeError):
            await (await gateway.account_session(other)).log_out()
        assert gateway.logged_out == ["491625676616"], "the second number is still guarded"
    finally:
        safety.relock("491625676616")


@pytest.mark.asyncio
async def test_the_door_shuts_again_the_moment_it_is_used(gateway) -> None:
    """`relock` is not a formality. Expiry is the backstop for a process that dies; the
    ordinary path closes the window explicitly, and this is the assertion that it does."""
    credential = _credential("491625676616")

    safety.defuse("491625676616")
    assert safety.active("491625676616") is False
    safety.relock("491625676616")

    with pytest.raises(SafeModeError):
        await (await gateway.account_session(credential)).log_out()


# ================================================ 3. the window and the queue


def test_the_window_outlasts_the_lease_that_can_hold_the_task() -> None:
    """The arithmetic nobody had done.

    `record_sold` opens the window and enqueues `settle_offer`; `settle` asks whether it is
    still open. Between them sits the queue, and **B23** makes `claim_one` skip a task whose
    account is already leased — so a sign-out queued while that same number is being verified
    waits for the other task to let go. A lease is `LEASE_SECONDS`, and a worker that dies
    mid-task holds it for the whole of that.

    At 90 seconds against a 300-second lease the window could lapse *during normal operation*:
    the sale written, the buyer already given the number, and the sign-out refused with
    `telegram.safe_mode`. A backstop that fires on the happy path is not a backstop.
    """
    from app.server import worker

    assert safety.DEFUSE_SECONDS > worker.LEASE_SECONDS, (
        f"the queue budget ({safety.DEFUSE_SECONDS}s) must outlast the lease that can hold the "
        f"task behind it ({worker.LEASE_SECONDS}s), or a busy account loses its own sign-out"
    )


def test_the_operation_budget_is_renewed_rather_than_assumed() -> None:
    """Settlement re-opens the window when it actually begins, because the queue wait has
    already eaten part of the first one. Both numbers exist; neither stands in for the other."""
    assert safety.OPERATION_SECONDS > 0
    assert safety.RUN_ACCOUNT_SECONDS > safety.OPERATION_SECONDS, (
        "a run's window has to cover the whole dialogue, not just the door"
    )


def test_defuse_extends_and_never_shortens() -> None:
    """A later caller must not be able to cut short a guarantee a sign-out already relies on."""
    safety.reset()
    safety.defuse("491625676616", seconds=300.0)
    safety.defuse("491625676616", seconds=1.0)

    assert safety.active("491625676616") is False, "the longer window still stands"
    safety.relock("491625676616")
