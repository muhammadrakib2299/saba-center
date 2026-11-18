"""The run console is told when the buyer refused a sale, so its money does not read *pending*.

TG GET refuses a spam-limited number by editing its own receipt after the sign-out (**D62**).
`refusals.apply` stamps the sale `rejected_at` — the money is not coming — and the console's
*Money* fact still read **Pending $0.40** under it: `GET /sell/runs/{id}/live` sent the sale's
deadline, its credit and its block, and not the one fact that ends it. The rest of the app
reads that fact on every screen that draws a sale (`components/sale.tsx`); the console could
not, because it was never sent.
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.server.api.routes.selling import live_run
from app.server.domain.states import OfferStage, OfferState, RunState, Transport, Verdict
from app.server.infra.db import utcnow
from app.server.infra.models import Base, Buyer, Offer, Sale, SellRun

PHONE = "447932325217"


@pytest.fixture
def db(monkeypatch):
    temp_dir = tempfile.mkdtemp(prefix="tgsell_console_refusal_")
    db_url = f"sqlite:///{(Path(temp_dir) / 'test.db').as_posix()}"
    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr("app.server.infra.db._engine", engine)
    monkeypatch.setattr("app.server.infra.db._SessionFactory", session_factory)
    yield session_factory
    shutil.rmtree(temp_dir, ignore_errors=True)


def _a_run_whose_sale_was_refused(session, *, refused: bool) -> int:
    buyer = Buyer(
        key="tg_get",
        display_name="TG GET",
        bot_handle="tg_get_bot",
        peer_id=7000000001,
        active=True,
        transport=Transport.BOT_CHAT,
    )
    session.add(buyer)
    session.flush()
    run = SellRun(buyer_id=buyer.id, state=RunState.COMPLETED, dry_run=False, candidate_count=1)
    session.add(run)
    session.flush()
    offer = Offer(
        run_id=run.id,
        account_phone=PHONE,
        buyer_id=buyer.id,
        state=OfferState.SETTLED,
        stage=OfferStage.DONE,
        verdict=Verdict.REJECTED if refused else Verdict.UNKNOWN,
        dry_run=False,
        handover_ack_at=utcnow(),
        signed_out=True,
        quoted_price_cents=40,
    )
    session.add(offer)
    session.flush()
    session.add(
        Sale(
            offer_id=offer.id,
            buyer_id=buyer.id,
            account_phone=PHONE,
            price_cents=40,
            rejected_at=utcnow() if refused else None,
        )
    )
    session.commit()
    return run.id


def _the_sale_as_the_console_reads_it(session, run_id: int) -> dict:
    answer = live_run(run_id, session=session, _="operator")
    # Exactly what the browser receives: the model as JSON.
    return answer.model_dump(mode="json")["offers"][0]["sale"]


def test_a_refused_sale_says_when_it_was_refused(db) -> None:
    with db() as session:
        run_id = _a_run_whose_sale_was_refused(session, refused=True)
        sale = _the_sale_as_the_console_reads_it(session, run_id)

    assert sale.get("rejected_at") is not None, sale


def test_a_sale_nobody_refused_says_so_with_nothing(db) -> None:
    with db() as session:
        run_id = _a_run_whose_sale_was_refused(session, refused=False)
        sale = _the_sale_as_the_console_reads_it(session, run_id)

    assert "rejected_at" in sale
    assert sale["rejected_at"] is None
