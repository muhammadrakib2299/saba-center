"""A run whose process died is closed the next time the app starts.

A run's ending is written by the run's **own task**, in the block after its loop. A process that
dies mid-run never reaches it — a power cut here, or the window closed — so the row keeps
whatever live state it held and nothing ever looks at it again. §211 gave back the leases such a
death leaves behind and §212 the half-finished settlements; the run row had no owner at all.

It is not cosmetic, which is what made it worth a fix rather than a note:

* the board and the console poll a live run every 1.5s, for ever;
* Inventory badges a pulsing *Live runs · 1* that never goes out;
* and ``sellers.delete`` refuses to remove the connected Telegram account while one stands —
  *"A sale (run 25) is still using …. Let it finish, or stop it, then delete the account."*
  Neither is possible: *stop* asks a process that is gone, and ``request_stop`` on a run already
  ``stopping`` sets it to ``stopping`` again.

Found on the operator's own machine, 2026-09-11: **run 25 had stood in `stopping` for nineteen
hours**, nineteen hours after the last of its four offers settled, with all four accounts long
since resolved — three sold, one set aside.

The recovery closes the row *honestly*, which is the part with the detail in it: the counters are
recomputed from the offers (an abandoned run under-reports itself, because the final tally is the
closing block's job), and ``ended_at`` is the newest thing the run actually did rather than the
moment the app happened to restart.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.server.domain.states import (
    Availability,
    CountrySource,
    Liveness,
    OfferState,
    RunState,
    Verdict,
)
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, Buyer, Offer, SellRun
from app.server.services import selling

HEADERS = {"X-Requested-With": "tg-sell"}

SOLD_ONE = "584249590984"
SOLD_TWO = "584245358516"
UNKNOWN_ONE = "584242530564"


def _buyer(session) -> Buyer:
    buyer = session.scalar(select(Buyer).where(Buyer.key == "tglion"))
    if buyer is None:
        buyer = Buyer(
            key="tglion",
            display_name="TG-LioN | API",
            bot_handle="@TGLionAPI_bot",
            peer_id=7407502440,
            active=True,
        )
        session.add(buyer)
        session.flush()
    return buyer


def _account(session, phone: str) -> None:
    session.add(
        Account(
            phone=phone,
            availability=Availability.SOLD,
            liveness=Liveness.DEAD,
            country_iso="ve",
            country_source=CountrySource.E164,
            vault_path="",
        )
    )
    session.flush()


def _offer(session, run: SellRun, buyer: Buyer, phone: str, *, verdict: Verdict, minutes: int):
    when = run.started_at + timedelta(minutes=minutes)
    session.add(
        Offer(
            run_id=run.id,
            account_phone=phone,
            buyer_id=buyer.id,
            state=OfferState.SETTLED,
            verdict=verdict,
            dry_run=False,
            price_cents=40 if verdict is Verdict.SOLD else None,
            queued_at=when,
            settled_at=when,
        )
    )
    session.flush()
    return when


@pytest.fixture()
def abandoned(client):
    """Run 25's shape: asked to stop, three offers finished, then the process died.

    The row's counters are deliberately the wrong ones — `0 sold · 3 unknown` over two settled
    sales — because that is what `_publish_progress` leaves behind when the closing block never
    runs, and getting them right is half of what this recovery is for.
    """
    from tests.conftest import TEST_PASSPHRASE

    response = client.post(
        "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=HEADERS
    )
    assert response.status_code == 200, response.text

    with session_scope() as session:
        buyer = _buyer(session)
        started = utcnow() - timedelta(hours=19)
        run = SellRun(
            buyer_id=buyer.id,
            state=RunState.STOPPING,
            stop_reason="stop_requested",
            params={"phones": [SOLD_ONE, SOLD_TWO, UNKNOWN_ONE]},
            confirm_token_hash="x" * 64,
            candidate_count=3,
            offered=3,
            sold=0,
            unknown=3,
            earned_cents=0,
            dry_run=False,
            started_at=started,
        )
        session.add(run)
        session.flush()
        for phone in (SOLD_ONE, SOLD_TWO, UNKNOWN_ONE):
            _account(session, phone)
        _offer(session, run, buyer, SOLD_ONE, verdict=Verdict.SOLD, minutes=1)
        _offer(session, run, buyer, SOLD_TWO, verdict=Verdict.SOLD, minutes=2)
        last = _offer(session, run, buyer, UNKNOWN_ONE, verdict=Verdict.UNKNOWN, minutes=3)
        return {"run_id": run.id, "last": last, "started": started}


def _run(run_id: int) -> dict:
    with session_scope() as session:
        row = session.get(SellRun, run_id)
        assert row is not None
        return {
            "state": row.state,
            "stop_reason": row.stop_reason,
            "offered": row.offered,
            "sold": row.sold,
            "unknown": row.unknown,
            "failed": row.failed,
            "earned_cents": row.earned_cents,
            "ended_at": row.ended_at,
        }


def test_it_stands_open_until_something_closes_it(abandoned) -> None:
    """The fault, stated: nothing in the ordinary run of the app ever ends this row."""
    assert _run(abandoned["run_id"])["state"] is RunState.STOPPING


def test_starting_up_closes_it(abandoned) -> None:
    """The ask. One pass, and the run is no longer claiming to be doing anything."""
    assert selling.recover_abandoned_runs() == [abandoned["run_id"]]
    assert _run(abandoned["run_id"])["state"] is RunState.STOPPED


def test_it_says_what_actually_happened(abandoned) -> None:
    """`interrupted`, not `stop_requested` — even though that is what the row already said.

    A run the operator asks to stop finishes the account it is on and then ends itself. This
    one did neither, and the audit keeps `run.stop_requested` where it happened.
    """
    selling.recover_abandoned_runs()
    assert _run(abandoned["run_id"])["stop_reason"] == "interrupted"


def test_the_counters_are_recomputed_from_the_offers(abandoned) -> None:
    """The row under-reported itself: `0 sold · 3 unknown` over two settled sales.

    `_publish_progress` writes the counters after each account and the *final* tally is the
    closing block's job, so an abandoned run's numbers are whatever they were mid-flight.
    """
    selling.recover_abandoned_runs()
    row = _run(abandoned["run_id"])
    assert (row["offered"], row["sold"], row["unknown"], row["failed"]) == (3, 2, 1, 0)
    assert row["earned_cents"] == 80


def test_it_ended_when_it_last_did_something_not_now(abandoned) -> None:
    """`ended_at` is the newest offer, not `utcnow()`.

    Stamping the restart would draw a nineteen-hour run on the board — the app noticing is not
    the run running.

    Compared against the stamp as **stored**, not the one handed to the fixture: `UtcDateTime`
    keeps milliseconds (`iso_millis`), so a `utcnow()` carrying microseconds does not come back
    the way it went in. That is the column's precision rather than anything this recovery does.
    """
    selling.recover_abandoned_runs()
    with session_scope() as session:
        newest = max(
            offer.settled_at
            for offer in session.scalars(
                select(Offer).where(Offer.run_id == abandoned["run_id"])
            ).all()
        )
    ended = _run(abandoned["run_id"])["ended_at"]
    assert ended == newest
    assert ended < utcnow() - timedelta(hours=18)


def test_a_finished_run_is_left_alone(abandoned) -> None:
    """It must only ever touch rows in a live state. A completed run is history."""
    with session_scope() as session:
        buyer = _buyer(session)
        done = SellRun(
            buyer_id=buyer.id,
            state=RunState.COMPLETED,
            stop_reason="completed",
            params={},
            confirm_token_hash="y" * 64,
            candidate_count=1,
            offered=1,
            sold=1,
            earned_cents=120,
            dry_run=False,
            started_at=utcnow() - timedelta(hours=2),
            ended_at=utcnow() - timedelta(hours=2),
        )
        session.add(done)
        session.flush()
        done_id = done.id

    assert selling.recover_abandoned_runs() == [abandoned["run_id"]]
    kept = _run(done_id)
    assert kept["state"] is RunState.COMPLETED
    assert kept["stop_reason"] == "completed"
    assert kept["sold"] == 1


def test_running_it_twice_changes_nothing(abandoned) -> None:
    """Every startup calls this. The second pass must find nothing left to close."""
    assert selling.recover_abandoned_runs() == [abandoned["run_id"]]
    assert selling.recover_abandoned_runs() == []


def test_the_connected_account_can_be_deleted_again(abandoned) -> None:
    """What the operator was actually stuck on.

    `sellers.delete` refuses while a run is live, and the run could not be stopped. Both sides
    read `selling.LIVE_RUN_STATES`, so closing the row is what lifts the refusal.
    """
    assert abandoned["run_id"] is not None
    with session_scope() as session:
        live_before = session.scalars(
            select(SellRun.id).where(SellRun.state.in_(selling.LIVE_RUN_STATES))
        ).all()
    assert live_before == [abandoned["run_id"]]

    selling.recover_abandoned_runs()

    with session_scope() as session:
        live_after = session.scalars(
            select(SellRun.id).where(SellRun.state.in_(selling.LIVE_RUN_STATES))
        ).all()
    assert live_after == []
