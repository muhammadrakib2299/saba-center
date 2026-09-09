"""A number that was never ours: handed over before, held by another device, dead the moment
we showed up.

Batch 8 (2026-09-06, `D:\\Deepseek\\AC files`): seventeen old files, thirteen of them dead at
verification, and the one that still answered — `+447585086117` — had been handed to TG GET nine
days earlier and refused as spam (`🔓 : ZN3ujA`). Two other devices were on it, one of them the
buyer's login from that evening, and a cloud password the sidecar did not mention. Verification
called it *alive · sellable*; the operator ticked it; four minutes later the run's first request
answered *"The key is not registered in the system"* — our session had been terminated from
another device — and the console read *Buyer: Answered* about a buyer that never heard of it,
while the row stayed in *Sellable* for the next run to trip over.

Three things the app now does: the run queues a verification when a session turns out to be
revoked, so Telegram's own answer takes the number out of inventory (**D41**); the console says
*Not contacted*; and the import asks the record about every number it takes in, so a number that
was handed over before arrives with that on its note.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.server import config
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, AuditEvent, BuyerMessage, Offer, SellerAccount, Task
from app.server.infra.telegram import VerifyOutcome
from app.server.services import app_settings, inventory, selling, settlement, verification
from app.server.services import buyers as buyers_service
from app.server.services.buyers import get_buyer, seed_buyers
from app.server.services.importing import Importer
from tests.conftest import SELL_PHONE, TEST_PASSPHRASE, make_pair

CSRF = {"X-Requested-With": "tg-sell"}
DEVICE = "Vostro 3510 / Dragon / 1.2.3.4"
REVOKED = "The key is not registered in the system (caused by GetAuthorizationsRequest)"
RESOLD = "447585086117"
SPAM = f"📵 | Number +{RESOLD} 🇬🇧 rejected due to spam!\n\n🔓 : ZN3ujA"


async def _run_live(monkeypatch, phones: list[str]):
    monkeypatch.setenv("TGSELL_SAFE_MODE", "false")
    config.reset_settings_cache()
    app_settings.reset_cache()
    with session_scope() as session:
        buyers_service.get_buyer(session, "tglion").live_runs_enabled = True
        token, _ = settlement.issue_confirm_token(session, buyer_key="tglion", phones=phones)
    return await selling.run_offers(
        buyer_key="tglion", phones=phones, dry_run=False, confirm_token=token
    )


def _unlock(client) -> None:
    response = client.post(
        "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF
    )
    assert response.status_code == 200, response.text


@pytest.mark.asyncio
async def test_a_revoked_session_at_pre_flight_queues_verification_and_says_why(
    selling_world, monkeypatch, client
) -> None:
    selling_world.set_account(
        SELL_PHONE,
        outcome=VerifyOutcome.ALIVE,
        other_authorizations=[DEVICE],
        authorizations_raise=REVOKED,
    )

    outcome = await _run_live(monkeypatch, [SELL_PHONE])

    assert outcome.counts() == {"failed": 1}
    assert selling_world.logged_out == []
    with session_scope() as session:
        offer = session.scalar(select(Offer).where(Offer.account_phone == SELL_PHONE))
        assert "no longer registered at Telegram" in offer.error_detail
        assert "Verification is queued" in offer.error_detail
        assert offer.sent_at is None, "nothing reached the buyer"
        queued = session.scalar(
            select(Task).where(Task.kind == "verify_account", Task.state == "pending")
        )
        assert queued is not None and queued.payload["phone"] == SELL_PHONE
        account = inventory.get_account(session, SELL_PHONE)
        assert account.availability.value == "sellable", "until Telegram has answered"

    # The console: a buyer that never heard of the number is not a buyer that answered.
    _unlock(client)
    live = client.get(f"/api/v1/sell/runs/{outcome.run_id}/live").json()
    assert live["offers"][0]["contacted"] is False
    assert live["offers"][0]["verdict"] == "failed"

    # Telegram's own answer then takes the number out of *stock* — and since **D69** leaves it
    # on screen: set aside as dead, with Telegram's own sentence on the row, where the operator
    # already looks for numbers that cannot be sold.
    selling_world.set_account(SELL_PHONE, outcome=VerifyOutcome.DEAD, authorizations_raise=None)
    await verification.verify_account(SELL_PHONE)
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == SELL_PHONE))
        assert account is not None, "the row stays (D69)"
        assert account.availability.value == "quarantined", "and it is not stock"
        assert account.disposition is not None and account.disposition.value == "dead"
        assert "Telegram answered dead" in (account.notes or "")


def test_a_number_the_record_knows_arrives_with_its_history_on_its_note(data_dir, tmp_path) -> None:
    with session_scope() as session:
        seed_buyers(session)
        buyer = get_buyer(session, "tg_get2")
        seller = SellerAccount(phone="8801000000000", authorized=True, active=True, label="op")
        session.add(seller)
        session.flush()
        session.add(
            BuyerMessage(
                buyer_id=buyer.id,
                seller_account_id=seller.id,
                peer_id=int(buyer.peer_id),
                message_id=7,
                sent_at=utcnow() - timedelta(days=9),
                outgoing=False,
                text=SPAM,
                event_kind="rejected",
                event_phone=RESOLD,
                price_cents=0,
            )
        )

    source = tmp_path / "delivery"
    make_pair(source, RESOLD)
    Importer().run(source, verify_after=False, check_proxies=False)

    with session_scope() as session:
        account = inventory.get_account(session, RESOLD)
        assert account.notes is not None
        assert account.notes.startswith("Handed over before: TG GET refused it on ")
        assert "🔓 : ZN3ujA" in account.notes
        assert "Imported again" in account.notes
        assert (
            session.scalar(select(AuditEvent).where(AuditEvent.action == "account.sold_before"))
            is not None
        )


def test_a_fresh_number_gets_no_such_note(data_dir, tmp_path) -> None:
    with session_scope() as session:
        seed_buyers(session)
    source = tmp_path / "delivery"
    make_pair(source, SELL_PHONE)
    Importer().run(source, verify_after=False, check_proxies=False)
    with session_scope() as session:
        assert inventory.get_account(session, SELL_PHONE).notes is None
