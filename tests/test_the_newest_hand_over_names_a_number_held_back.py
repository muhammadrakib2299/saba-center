"""The newest hand-over names a number a buyer has (the review of the merge of the sell-workflow
fixes, 2026-11-18, finding 6).

`ledger.sold_before` answers **D140**'s question — which buyer has this number — and its own
words are *"The newest one names the number."* The sales were read oldest first and each later
one replaced the one before; the open receipts were read oldest first too, but kept with
``setdefault``, so the **oldest** receipt named the number: the reason on an import's set-aside
row, and in its note, pointed at a buyer the number had moved on from.
"""

from __future__ import annotations

import shutil
import tempfile
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.server.domain.states import OfferState, Transport, Verdict
from app.server.infra.db import utcnow
from app.server.infra.models import Base, Buyer, Offer, Sale
from app.server.services import ledger

PHONE = "526862462272"


@pytest.fixture
def db(monkeypatch):
    temp_dir = tempfile.mkdtemp(prefix="tgsell_newest_hand_over_")
    engine = create_engine(
        f"sqlite:///{(Path(temp_dir) / 'test.db').as_posix()}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr("app.server.infra.db._engine", engine)
    monkeypatch.setattr("app.server.infra.db._SessionFactory", factory)
    yield factory
    shutil.rmtree(temp_dir, ignore_errors=True)


def _buyer(session, key: str, name: str) -> Buyer:
    buyer = Buyer(key=key, display_name=name, bot_handle=f"@{key}_bot", active=True)
    buyer.transport = Transport.BOT_CHAT
    session.add(buyer)
    session.flush()
    return buyer


def _an_open_receipt(session, buyer: Buyer, days_ago: int) -> Offer:
    """The buyer acknowledged the number, and nothing has closed the hand-over since."""
    when = utcnow() - timedelta(days=days_ago)
    offer = Offer(
        account_phone=PHONE,
        buyer_id=buyer.id,
        dry_run=False,
        state=OfferState.NEEDS_ATTENTION,
        verdict=Verdict.UNKNOWN,
        handover_ack_at=when,
        queued_at=when,
    )
    session.add(offer)
    session.flush()
    return offer


def test_of_two_open_receipts_the_newer_names_the_number(db) -> None:
    with db() as session:
        before = _an_open_receipt(session, _buyer(session, "tglion", "TG-LioN"), days_ago=9)
        latest = _an_open_receipt(session, _buyer(session, "tg_get2", "TG GET"), days_ago=2)

        held = ledger.sold_before(session, [PHONE])[PHONE]

    assert held.offer_id == latest.id, (
        f"the oldest receipt named the number: {held.words} (not offer #{latest.id}; "
        f"#{before.id} is the older)"
    )
    assert "TG GET" in held.words


def test_a_receipt_newer_than_a_sale_names_the_number(db) -> None:
    """*The newest one*: a number sold to one buyer and handed to another since is named by the
    later hand-over — the one a person has to look at first."""
    with db() as session:
        tglion = _buyer(session, "tglion", "TG-LioN")
        session.add(
            Sale(
                buyer_id=tglion.id,
                account_phone=PHONE,
                price_cents=45,
                sold_at=utcnow() - timedelta(days=9),
                source="app",
            )
        )
        latest = _an_open_receipt(session, _buyer(session, "tg_get2", "TG GET"), days_ago=2)

        held = ledger.sold_before(session, [PHONE])[PHONE]

    assert held.offer_id == latest.id, held.words


def test_a_sale_newer_than_a_receipt_still_names_the_number(db) -> None:
    with db() as session:
        _an_open_receipt(session, _buyer(session, "tglion", "TG-LioN"), days_ago=9)
        tg_get = _buyer(session, "tg_get2", "TG GET")
        sale = Sale(
            buyer_id=tg_get.id,
            account_phone=PHONE,
            price_cents=40,
            sold_at=utcnow() - timedelta(days=2),
            source="app",
        )
        session.add(sale)
        session.flush()

        held = ledger.sold_before(session, [PHONE])[PHONE]

    assert held.sale_id == sale.id, held.words
