"""A run that sells reports that it sold something.

`sell_runs.sold` counts a **sold verdict** — the buyer saying it has *paid*. TG-Lion says that
eighteen hours after the receipt, and its receipt ("Account Received completed … Sell price:
0.20 USD") carries no `sold` marker at all, so `classify` returns `unknown` and
`_handover_acknowledged` is what opens the door. That is deliberate (**D29**, migration
`f1c9a4e7b382`): a receipt is not payment, and this ledger will not call it one.

The consequence nobody had measured is that a run's *own scoreboard* then reads zero. On the
operator's machine nine runs handed over sixteen accounts, signed every one of them out and
booked $7.55 — and every one of those runs stored `sold = 0 · earned_cents = 0`. The console
worked around it in the browser; the Dashboard did not, and printed **"0/1 sold"** over a real
sale.

`booked` is the missing count, computed once on the server from the sales the run's offers
actually produced, so both screens answer the question the same way.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.server.domain.states import Verdict
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Offer, Sale, SellRun
from app.server.services import buyers as buyers_service
from app.server.services import selling, settlement
from tests.conftest import SELL_PHONE, TEST_PASSPHRASE, safe_mode_off, script

CSRF = {"X-Requested-With": "tg-sell"}

#: TG-Lion's real receipt. No `sold` marker matches it, on purpose.
RECEIPT = (
    "Account Received completed-[ 🇪🇸 ]\n"
    f"• Number: +{SELL_PHONE}\n"
    "• Sell price: 0.70 USD ✓\n"
    "• Country wait time: 18 hrs ✓"
)


async def _run_one(world, monkeypatch) -> int:
    """One live run of one account, ending on TG-Lion's receipt."""
    safe_mode_off(monkeypatch)
    script(world, RECEIPT)
    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, "tglion")
        selling.seed_markers(session, buyer)
        buyer.live_runs_enabled = True
        token, _ = settlement.issue_confirm_token(session, buyer_key="tglion", phones=[SELL_PHONE])
    await selling.run_offers(
        buyer_key="tglion", phones=[SELL_PHONE], dry_run=False, confirm_token=token
    )
    with session_scope() as session:
        run = session.scalars(select(SellRun).order_by(SellRun.id.desc())).first()
        assert run is not None
        return run.id


def _unlock(client):
    client.post("/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF)
    return client


@pytest.mark.asyncio
async def test_the_receipt_still_classifies_as_unknown(selling_world, monkeypatch) -> None:
    """The premise. If this ever starts passing as `sold`, the rest of this file is moot."""
    await _run_one(selling_world, monkeypatch)
    with session_scope() as session:
        offer = session.scalars(select(Offer).order_by(Offer.id.desc())).first()
        assert offer is not None
        assert offer.verdict is Verdict.UNKNOWN
        assert offer.handover_ack_at is not None, "the receipt was not recognised at all"


@pytest.mark.asyncio
async def test_booked_counts_the_sale_the_run_actually_made(
    selling_world, client, monkeypatch
) -> None:
    run_id = await _run_one(selling_world, monkeypatch)

    with session_scope() as session:
        run = session.get(SellRun, run_id)
        sale = session.scalar(
            select(Sale).join(Offer, Offer.id == Sale.offer_id).where(Offer.run_id == run_id)
        )
        assert sale is not None, "the run booked no sale, so this proves nothing"
        assert run.sold == 0, "the premise: the ledger's own counter reads zero"
        price = sale.price_cents

    rows = _unlock(client).get("/api/v1/sell/runs").json()
    row = next(r for r in rows if r["id"] == run_id)

    assert row["sold"] == 0, "`sold` is left alone — it is right about what it counts"
    assert row["booked"] == 1
    assert row["booked_cents"] == price


@pytest.mark.asyncio
async def test_the_console_and_the_list_agree(selling_world, client, monkeypatch) -> None:
    """One question, one answer. The two screens disagreeing is the bug this closes."""
    run_id = await _run_one(selling_world, monkeypatch)
    _unlock(client)

    live = client.get(f"/api/v1/sell/runs/{run_id}/live").json()
    listed = next(r for r in client.get("/api/v1/sell/runs").json() if r["id"] == run_id)

    assert (live["booked"], live["booked_cents"]) == (listed["booked"], listed["booked_cents"])
    assert live["booked"] == 1


@pytest.mark.asyncio
async def test_a_refused_sale_is_not_booked(selling_world, client, monkeypatch) -> None:
    """§271, and **D62**: the buyer's word outranks our sign-out. An account the buyer handed
    back keeps its sale row, stamped `rejected_at`, and earned nothing — `recount` has said so
    since §257. Counted as booked, the console read *1 sold · $1.20 pending* over one $0.60
    sale, and the bell said *1 booked · 1 failed* about one account."""
    run_id = await _run_one(selling_world, monkeypatch)
    with session_scope() as session:
        sale = session.scalar(
            select(Sale).join(Offer, Offer.id == Sale.offer_id).where(Offer.run_id == run_id)
        )
        assert sale is not None, "the run booked no sale, so this proves nothing"
        # What `refusals.apply` writes for a refusal after the hand-over.
        sale.rejected_at = utcnow()
        session.get(Offer, sale.offer_id).verdict = Verdict.REJECTED
    _unlock(client)

    live = client.get(f"/api/v1/sell/runs/{run_id}/live").json()
    listed = next(r for r in client.get("/api/v1/sell/runs").json() if r["id"] == run_id)

    assert (live["booked"], live["booked_cents"]) == (0, 0)
    assert (listed["booked"], listed["booked_cents"]) == (0, 0)
    with session_scope() as session:
        assert selling.booked_by_run(session, [run_id]) == {}


def test_a_run_that_sold_nothing_books_nothing(client) -> None:
    """No sales, no rows — and `booked` is 0 rather than absent."""
    rows = _unlock(client).get("/api/v1/sell/runs").json()
    for row in rows:
        assert row["booked"] == 0
        assert row["booked_cents"] == 0
