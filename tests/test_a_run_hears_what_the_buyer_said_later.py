"""A run's row says what its buyers said about its numbers — including what they said later.

A run writes its counters while it is alive: after each account, and once more when it ends. A
buyer does not answer on the run's clock. TG-LioN acknowledges a number with its receipt and
credits it **eighteen hours later**; TG GET can edit a receipt into a spam refusal a minute after
the run has moved on. Reconciliation reads those later words and writes them onto the **offer**
(`offer.verdict = sold`, `rejected`) — and nothing ever carried them to the run.

So a run's `sold` said what the buyer had said *by the time the run finished*, which for TG-LioN
is nothing, for ever. The manual-work audit (§255) found it on the operator's other machine: all
28 runs read `sold = 0` while 21 of their offers had been credited. On this machine, 2026-09-18:
**30 runs, stored `sold` totalling 3, while the buyers had since credited 31 of their offers** —
14 rows out of date, in `sold`, `unknown`, `failed` and `earned_cents`.

No screen was misled — the console and the Dashboard count ``booked`` from the sales since §131 —
but the API is (`RunOut.sold`, the live stream, ``GET /state``), and a scheduled plan will report
*sold today* from it. The fix is one arithmetic, from the offers as they stand, applied whenever a
buyer's later word lands on a run that has finished.

``earned_cents`` is read from the **sale** where one stands, not from the offer. A credit that
matches the booked price leaves ``offer.price_cents`` exactly as the run left it — on a TG-LioN
hand-over that is NULL, because its receipt names a price the run classifies as *unknown* — so an
arithmetic over the offer alone would count the sale and none of its money.
"""

from __future__ import annotations

import importlib.util
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select, text

from app.server.domain.states import (
    Availability,
    CountrySource,
    Liveness,
    OfferStage,
    OfferState,
    RunState,
    Verdict,
)
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, Offer, Sale, SellerAccount, SellRun
from app.server.services import reconciliation, selling
from app.server.services.buyers import get_buyer, seed_buyers

PHONE = "584244951134"
"""A Venezuelan number, the country most of this installation's stock comes from."""

MINE = "8801611345818"
"""The connected Telegram account the run spoke through."""

CREDIT = f"\U0001f389 Congrats +{PHONE} Add 0.9$"
"""TG-LioN's credit, eighteen hours after its receipt — the words that make a sale money."""

CREDIT_MORE = f"\U0001f389 Congrats +{PHONE} Add 1$"
"""The same credit, paying more than the receipt quoted (a SaleAdjustment, **B19**)."""

FREEZE = f"❄️ Freeze +{PHONE} No Add"
"""TG-LioN's refusal after signing in: the sale is void and the offer closes on its word."""


def _run(session, *, state: RunState = RunState.COMPLETED, manual: bool = False) -> SellRun:
    """One finished run, with the counters it wrote the moment it finished.

    Its one offer ended *unknown* — TG-LioN's receipt says *Account Received … 0.90 USD*, which is
    not a verdict — and settlement booked a pending sale at the quoted price. That is exactly the
    state every TG-LioN run on the operator's machine ended in.
    """
    buyer = get_buyer(session, "tglion")
    seller = session.scalar(select(SellerAccount).where(SellerAccount.phone == MINE))
    if seller is None:
        seller = SellerAccount(
            phone=MINE, authorized=True, active=True, is_default=True, label="Md. Rakib"
        )
        session.add(seller)
        session.flush()
    session.add(
        Account(
            phone=PHONE,
            availability=Availability.SOLD,
            liveness=Liveness.DEAD,
            country_iso="ve",
            country_source=CountrySource.E164,
            vault_path="",
        )
    )
    started = utcnow() - timedelta(hours=20)
    run = SellRun(
        buyer_id=buyer.id,
        seller_account_id=seller.id,
        state=state,
        stop_reason="manual" if manual else ("completed" if state is RunState.COMPLETED else None),
        dry_run=False,
        params={"phones": [PHONE]},
        candidate_count=1,
        offered=1,
        sold=0,
        unknown=1,
        earned_cents=0,
        started_at=started,
        ended_at=None if state in selling.LIVE_RUN_STATES else started + timedelta(minutes=2),
    )
    session.add(run)
    session.flush()
    offer = Offer(
        run_id=run.id,
        account_phone=PHONE,
        buyer_id=buyer.id,
        seller_account_id=seller.id,
        state=OfferState.SETTLED,
        stage=OfferStage.DONE,
        verdict=Verdict.UNKNOWN,
        dry_run=False,
        quoted_price_cents=90,
        handover_ack_at=started + timedelta(minutes=1),
        signed_out=True,
        queued_at=started,
        settled_at=started + timedelta(minutes=1),
        source="manual" if manual else "app",
    )
    session.add(offer)
    session.flush()
    session.add(
        Sale(
            offer_id=offer.id,
            buyer_id=buyer.id,
            account_phone=PHONE,
            account_country_iso="ve",
            price_cents=90,
            quoted_price_cents=90,
            price_source="bot_field",
            sold_at=started + timedelta(minutes=1),
            source="manual" if manual else "app",
        )
    )
    session.flush()
    return run


@pytest.fixture()
def finished_run(data_dir: Path) -> int:
    with session_scope() as session:
        seed_buyers(session)
        return _run(session).id


def _read(*messages: str) -> reconciliation.ReconcileReport:
    """TG-LioN's chat, read through the connected account the way a sync pass reads it."""
    with session_scope() as session:
        seller = session.scalar(select(SellerAccount).where(SellerAccount.phone == MINE))
        return reconciliation.ingest(
            session,
            get_buyer(session, "tglion"),
            [(message, utcnow()) for message in messages],
            seller_account_id=seller.id,
        )


def _counters(run_id: int) -> dict[str, int]:
    with session_scope() as session:
        run = session.get(SellRun, run_id)
        return {
            "offered": run.offered,
            "sold": run.sold,
            "duplicate": run.duplicate,
            "failed": run.failed,
            "unknown": run.unknown,
            "earned_cents": run.earned_cents,
        }


# ------------------------------------------------------------------ the later word lands


def test_a_credit_read_after_the_run_counts_as_sold(finished_run: int) -> None:
    """The whole finding: the buyer paid, and the run's row says so."""
    _read(CREDIT)

    assert _counters(finished_run) == {
        "offered": 1,
        "sold": 1,
        "duplicate": 0,
        "failed": 0,
        "unknown": 0,
        "earned_cents": 90,
    }


def test_the_money_is_what_the_buyer_credited(finished_run: int) -> None:
    """Paid more than quoted: the sale carries the credited amount, and so does the run."""
    _read(CREDIT_MORE)

    assert _counters(finished_run)["earned_cents"] == 100


def test_the_money_is_counted_when_the_offer_never_carried_it(finished_run: int) -> None:
    """A credit equal to the booked price leaves the offer's own price as the run left it.

    On a TG-LioN hand-over that is NULL. Counting ``earned_cents`` off the offer would have
    moved this sale into *sold* and none of its money into *earned* — which is the other half
    of what the operator's machine showed: three runs whose ``earned_cents`` disagreed with
    their credited sales.
    """
    _read(CREDIT)

    with session_scope() as session:
        offer = session.scalar(select(Offer).where(Offer.run_id == finished_run))
        assert offer.verdict is Verdict.SOLD
        assert offer.price_cents is None, "the premise: the credit did not touch the offer"
    assert _counters(finished_run)["earned_cents"] == 90


def test_a_refusal_read_after_the_run_counts_as_failed(finished_run: int) -> None:
    """The other direction: a buyer that signs in and refuses. Not money, and not unknown."""
    _read(FREEZE)

    counters = _counters(finished_run)
    assert counters["sold"] == 0
    assert counters["unknown"] == 0
    assert counters["failed"] == 1, "a refusal is counted where `rejected` always was"
    assert counters["earned_cents"] == 0


def test_reading_the_same_credit_twice_counts_it_once(finished_run: int) -> None:
    """A recount, not an increment: the record is read every five minutes (**D63**)."""
    _read(CREDIT)
    _read(CREDIT)

    assert _counters(finished_run)["sold"] == 1
    assert _counters(finished_run)["earned_cents"] == 90


def test_a_run_still_going_keeps_its_own_counters(data_dir: Path) -> None:
    """A live run's counters belong to its own task, which writes them after every account.

    A recount from here would race it. The run's closing count reads the offers as they stand,
    so a credit that lands mid-run is in the final tally all the same.
    """
    with session_scope() as session:
        seed_buyers(session)
        run_id = _run(session, state=RunState.RUNNING).id

    _read(CREDIT)

    counters = _counters(run_id)
    assert counters["sold"] == 0
    assert counters["unknown"] == 1

    with session_scope() as session:
        offer = session.scalar(select(Offer).where(Offer.run_id == run_id))
        assert offer.verdict is Verdict.SOLD, "the offer still hears it"
        assert selling.recount(session, session.get(SellRun, run_id))["sold"] == 1


def test_a_hand_sales_row_follows_its_refusal(data_dir: Path) -> None:
    """A hand sale writes a run row of its own (``stop_reason = manual``) reading 1 sold.

    That was true when it was written — the operator recorded it — and it stops being true the
    moment the buyer refuses the number. The row follows, by the same arithmetic.
    """
    with session_scope() as session:
        seed_buyers(session)
        run = _run(session, manual=True)
        run.sold, run.unknown, run.earned_cents = 1, 0, 90
        offer = session.scalar(select(Offer).where(Offer.run_id == run.id))
        offer.verdict = Verdict.SOLD
        offer.price_cents = 90
        run_id = run.id

    _read(FREEZE)

    counters = _counters(run_id)
    assert counters["sold"] == 0
    assert counters["failed"] == 1
    assert counters["earned_cents"] == 0


# -------------------------------------------------------------- one arithmetic, three places


def test_the_startup_recovery_counts_the_same_way(data_dir: Path) -> None:
    """``recover_abandoned_runs`` recounted from the offers before this; it now asks ``recount``.

    One case the two used to disagree on: the credited sale whose offer carries no price.
    """
    with session_scope() as session:
        seed_buyers(session)
        run = _run(session, state=RunState.STOPPING)
        offer = session.scalar(select(Offer).where(Offer.run_id == run.id))
        offer.verdict = Verdict.SOLD
        sale = session.scalar(select(Sale).where(Sale.offer_id == offer.id))
        sale.verified_at = utcnow()
        run_id = run.id

    assert selling.recover_abandoned_runs() == [run_id]

    counters = _counters(run_id)
    assert counters["sold"] == 1
    assert counters["unknown"] == 0
    assert counters["earned_cents"] == 90


def _backfill_sql() -> str:
    """The migration's own statement, loaded from its file — not a copy of it."""
    versions = Path(__file__).resolve().parents[1] / "app" / "server" / "migrations" / "versions"
    [path] = versions.glob("*_a_run_counts_what_its_buyer_said_later.py")
    spec = importlib.util.spec_from_file_location("backfill", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module.RECOUNT


def test_the_backfill_says_what_the_service_says(finished_run: int) -> None:
    """The rows written before this change are repaired by a migration in plain SQL.

    A migration cannot call the service — it is frozen at the day it was written, and the
    service is not — so the arithmetic is written twice. This is what keeps the two honest:
    the migration's own statement, run over a credited sale and a refused one, lands on what
    ``recount`` says about the same rows.
    """
    with session_scope() as session:
        seed_buyers(session)
        # A second run, refused, beside the credited one — and both rows left as they were
        # written, which is what the migration will find on a real database.
        other = "584247813563"
        buyer = get_buyer(session, "tglion")
        session.add(
            Account(
                phone=other,
                availability=Availability.QUARANTINED,
                liveness=Liveness.DEAD,
                country_iso="ve",
                country_source=CountrySource.E164,
                vault_path="",
            )
        )
        refused = SellRun(
            buyer_id=buyer.id,
            state=RunState.COMPLETED,
            stop_reason="completed",
            dry_run=False,
            offered=1,
            unknown=1,
            started_at=utcnow() - timedelta(hours=3),
            ended_at=utcnow() - timedelta(hours=3),
        )
        session.add(refused)
        session.flush()
        session.add(
            Offer(
                run_id=refused.id,
                account_phone=other,
                buyer_id=buyer.id,
                state=OfferState.SETTLED,
                verdict=Verdict.REJECTED,
                dry_run=False,
            )
        )
        credited = session.scalar(select(Offer).where(Offer.run_id == finished_run))
        credited.verdict = Verdict.SOLD
        refused_id = refused.id

    statement = _backfill_sql()
    with session_scope() as session:
        session.execute(text(statement))

    with session_scope() as session:
        for run_id in (finished_run, refused_id):
            run = session.get(SellRun, run_id)
            stored = {
                "offered": run.offered,
                "sold": run.sold,
                "duplicate": run.duplicate,
                "failed": run.failed,
                "unknown": run.unknown,
                "earned_cents": run.earned_cents,
            }
            selling.recount(session, run)
            recounted = {
                "offered": run.offered,
                "sold": run.sold,
                "duplicate": run.duplicate,
                "failed": run.failed,
                "unknown": run.unknown,
                "earned_cents": run.earned_cents,
            }
            assert stored == recounted, f"run {run_id}"

    assert _counters(finished_run)["sold"] == 1
    assert _counters(finished_run)["earned_cents"] == 90
    assert _counters(refused_id)["failed"] == 1
    assert _counters(refused_id)["unknown"] == 0


def test_the_backfill_leaves_a_live_run_to_its_task(data_dir: Path) -> None:
    """Same rule as the service: a run still going is the run's own business."""
    with session_scope() as session:
        seed_buyers(session)
        run = _run(session, state=RunState.RUNNING)
        offer = session.scalar(select(Offer).where(Offer.run_id == run.id))
        offer.verdict = Verdict.SOLD
        run_id = run.id

    with session_scope() as session:
        session.execute(text(_backfill_sql()))

    assert _counters(run_id)["sold"] == 0
