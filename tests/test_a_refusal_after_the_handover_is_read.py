"""A buyer's refusal after the hand-over is read, and a spam refusal is a fate (D62).

TG GET takes the number, asks for the code, signs in, says *"Account received … Price ( 0.40 )"*
— and then **edits that bubble** into

    📵 | Number +447932325217 🇬🇧 rejected due to spam!
    🔓 : TGX0gQ

a few seconds to a minute later. On 2026-09-05 nine of twelve accounts in one run ended this
way, every one still "Signed out" on the console, `sold` in Inventory and $0.40 *pending* on the
Sales page: the parser wanted the word "is" (BOT - STAR's wording), and the run had already moved
on to the next number. Seventeen such messages sat on the record with no event kind at all.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from app.server import config
from app.server.domain.buyer_messages import EventKind, parse_event
from app.server.domain.classifier import DEFAULT_MARKERS, Marker, classify
from app.server.domain.states import (
    AccountDisposition,
    Availability,
    Liveness,
    OfferStage,
    OfferState,
    TaskState,
    Verdict,
)
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import (
    Account,
    AuditEvent,
    BuyerMessage,
    Offer,
    Sale,
    SellerAccount,
    SellRun,
    Task,
)
from app.server.infra.telegram import VerifyOutcome, set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.services import (
    app_settings,
    inventory,
    manual_sales,
    notifications,
    possession,
    reconciliation,
    refusals,
    selling,
    settlement,
)
from app.server.services import buyers as buyers_service
from app.server.services.buyer_history import _annotate
from app.server.services.buyers import get_buyer, seed_buyers
from app.server.services.importing import Importer
from app.server.services.settlement import SettlementRefused
from tests.conftest import TGGET_PEER, make_pair

PHONE = "447932325217"
OTHER = "447894634117"
SELLER = "10000000000"
BUYER = "tg_get2"

PROCESSING = "🔄 Processing, please wait..."
CODE_SENT = f"🇬🇧 The code sent to number +{PHONE}\n\n/cancel"
RECEIPT = (
    f"- Account received \n- Number • +{PHONE} [ 🇬🇧 ] \n- Price ( 0.40 )\n"
    "! Account will be automatically verified after 21600 seconds •"
)
SPAM = f"📵 | Number +{PHONE} 🇬🇧 rejected due to spam!\n\n🔓 : TGX0gQ"
SPAM_OTHER = f"📵 | Number +{OTHER} 🇬🇧 rejected due to spam!\n\n🔓 : 4jgh58"
BOTSTAR_SPAM = "📵 | The number +584146015673 🇻🇪 is rejected due to spam!"
EXPIRED = (
    "⚠️ Number verification expired.. \n"
    f"- Number: +{PHONE}\n"
    "- Nothing was added to your balance..\n"
    "- Reason: Number deleted or withdrawn.."
)


# ------------------------------------------------------------------- the parser


def test_tg_gets_spam_refusal_reads_as_a_rejection_with_its_code() -> None:
    event = parse_event(SPAM)
    assert event is not None
    assert event.kind is EventKind.REJECTED
    assert event.phone == PHONE
    assert event.price_cents == 0
    assert event.code == "TGX0gQ"
    assert "spam" in event.detail and "TGX0gQ" in event.detail
    assert refusals.is_spam(event)


def test_bot_stars_wording_still_reads_and_carries_no_code() -> None:
    event = parse_event(BOTSTAR_SPAM)
    assert event is not None
    assert event.kind is EventKind.REJECTED
    assert event.phone == "584146015673"
    assert event.code == ""


def test_the_receipt_is_still_a_receipt() -> None:
    """The refusal replaces the receipt on the same bubble; the two must not read alike."""
    event = parse_event(RECEIPT)
    assert event is not None
    assert event.kind is EventKind.RECEIVED
    assert event.price_cents == 40


def test_the_record_stamps_it_as_a_rejection() -> None:
    """What the migration and every history sync store: the kind, the number, the price."""
    assert _annotate(SPAM) == ("rejected", PHONE, 0)


def test_the_refusal_is_a_verdict_inside_a_dialogue() -> None:
    markers = [
        Marker(id=i, kind=s["kind"], pattern=s["pattern"], is_regex=bool(s.get("is_regex")))
        for i, s in enumerate(DEFAULT_MARKERS["tg_get2"], 1)
    ]
    assert classify(SPAM, markers, expect_phone=PHONE).verdict is Verdict.REJECTED
    # Somebody else's refusal, landing in our window, says nothing about this number.
    assert classify(SPAM_OTHER, markers, expect_phone=PHONE).verdict is Verdict.UNKNOWN


# ---------------------------------------------------------------- from the record


@pytest.fixture()
def sold_to_tg_get(data_dir: Path, tmp_path: Path) -> int:
    """A sale on the books, the account `sold`: what every one of the seventeen looked like."""
    source = tmp_path / "delivery"
    make_pair(source, PHONE)
    Importer().run(source, verify_after=False, check_proxies=False)
    with session_scope() as session:
        seed_buyers(session)
        session.scalar(
            select(Account).where(Account.phone == PHONE)
        ).availability = Availability.SELLABLE
        result = manual_sales.record(
            session, PHONE, buyer_key=BUYER, price_cents=40, sign_out=False
        )
    return result["sale_id"]


def _ingest(*messages: str) -> None:
    with session_scope() as session:
        reconciliation.ingest(session, get_buyer(session, BUYER), list(messages))


def _account() -> Account:
    with session_scope() as session:
        account = inventory.get_account(session, PHONE)
        session.expunge(account)
        return account


def test_a_spam_refusal_voids_the_sale_and_sets_the_account_aside(sold_to_tg_get: int) -> None:
    _ingest(SPAM)

    with session_scope() as session:
        sale = session.get(Sale, sold_to_tg_get)
        assert sale.rejected_at is not None, "money that will never come is not pending"
        assert sale.verified_at is None
        offer = session.scalar(select(Offer).where(Offer.account_phone == PHONE))
        assert offer.verdict is Verdict.REJECTED
        assert offer.error_code == refusals.REFUSED_AFTER_HANDOVER
        assert "TGX0gQ" in (offer.error_detail or "")
        actions = set(session.scalars(select(AuditEvent.action)))
        assert "account.frozen" in actions and "offer.refused_after_handover" in actions

    account = _account()
    assert account.availability is Availability.QUARANTINED
    assert account.disposition is AccountDisposition.FROZEN, "the operator's own word for it"
    assert "TG GET refused this number as spam after the hand-over" in (account.notes or "")
    assert "🔓 TGX0gQ" in account.notes
    assert "sale is void" in account.notes


def test_a_second_reading_changes_nothing(sold_to_tg_get: int) -> None:
    _ingest(SPAM)
    _ingest(SPAM)

    account = _account()
    assert account.notes.count("refused this number as spam") == 1
    with session_scope() as session:
        assert (
            session.scalar(select(AuditEvent).where(AuditEvent.action == "account.frozen").limit(2))
            is not None
        )
        frozen = session.scalars(
            select(AuditEvent.id).where(AuditEvent.action == "account.frozen")
        ).all()
        assert len(frozen) == 1, "the same message read twice is one fate, not two"


def test_a_refusal_for_another_reason_voids_the_sale_and_leaves_the_account(
    sold_to_tg_get: int,
) -> None:
    """*Number verification expired* is a refusal too, and it has always voided the sale. It is
    not a spam verdict, so the account is not filed as one — that decision stays a person's."""
    _ingest(EXPIRED)

    with session_scope() as session:
        assert session.get(Sale, sold_to_tg_get).rejected_at is not None
    assert _account().availability is Availability.SOLD


def test_a_refusal_the_buyer_never_held_leaves_the_account_alone(data_dir, tmp_path) -> None:
    """No receipt, no sign-out, no sale: whatever the message says, nothing was spent."""
    source = tmp_path / "delivery"
    make_pair(source, PHONE)
    Importer().run(source, verify_after=False, check_proxies=False)
    with session_scope() as session:
        seed_buyers(session)
        session.scalar(
            select(Account).where(Account.phone == PHONE)
        ).availability = Availability.SELLABLE

    _ingest(SPAM)

    assert _account().availability is Availability.SELLABLE
    assert _account().disposition is None


def test_a_failed_sign_out_is_closed_by_the_refusal_not_retried(sold_to_tg_get: int) -> None:
    """The shape of +447581858715 on 2026-09-05: the receipt came, the sign-out timed out, the
    offer waited for a person to *settle it again* — and then the buyer refused the number.
    Settling it now would destroy an account nobody will pay for."""
    with session_scope() as session:
        offer = session.scalar(select(Offer).where(Offer.account_phone == PHONE))
        offer.state = OfferState.NEEDS_ATTENTION
        offer.stage = OfferStage.SIGNING_OUT
        offer.error_code = "settlement.logout_failed"
        offer.handover_ack_at = utcnow()
        offer.signed_out = False
        account = inventory.get_account(session, PHONE)
        account.availability = Availability.HELD
        account.held_reason = "TG GET acknowledged this number and is holding it; awaiting sign-out"
        offer_id = offer.id

    _ingest(SPAM)

    with session_scope() as session:
        offer = session.get(Offer, offer_id)
        assert offer.state is OfferState.SETTLED, "closed on the buyer's word"
        assert offer.stage is OfferStage.DONE
        assert offer.error_code == refusals.REFUSED_AFTER_HANDOVER
        assert offer.verdict is Verdict.REJECTED
    account = _account()
    assert account.availability is Availability.QUARANTINED
    assert account.disposition is AccountDisposition.FROZEN
    assert account.held_reason is None
    assert "still ours" in account.notes, "the note says our session was never signed out"


# ------------------------------------------------------------------- the door


@pytest.mark.asyncio
async def test_settlement_refuses_a_refused_number_even_with_the_receipt_on_it(
    sold_to_tg_get: int,
) -> None:
    with session_scope() as session:
        offer = session.scalar(select(Offer).where(Offer.account_phone == PHONE))
        offer.verdict = Verdict.REJECTED
        offer.handover_ack_at = utcnow()
        offer.signed_out = False
        offer_id = offer.id

    with pytest.raises(SettlementRefused) as refused:
        await settlement.settle(offer_id, actor="test")
    assert refused.value.code == "settlement.refused_by_buyer"


# ---------------------------------------------------------------------- a run


@pytest.fixture()
def tgget_world(data_dir: Path, tmp_path: Path, monkeypatch):
    """One verified, sellable account and a scripted TG GET, ready for a live run."""
    fake = FakeGateway()
    set_gateway(fake)

    source = tmp_path / "delivery"
    make_pair(source, PHONE)
    make_pair(source, OTHER)
    Importer().run(source)

    with session_scope() as session:
        buyers_service.seed_buyers(session)
        buyer = buyers_service.get_buyer(session, BUYER)
        selling.seed_markers(session, buyer)
        buyer.live_runs_enabled = True
        for phone in (PHONE, OTHER):
            inventory.record_verification(
                session,
                inventory.get_account(session, phone),
                liveness=Liveness.ALIVE,
                availability=Availability.SELLABLE,
                result="alive",
            )
        session.add(SellerAccount(phone=SELLER, authorized=True, active=True, label="seller"))

    chat = fake.add_chat(TGGET_PEER, handle="@tg_get2_bot")
    chat.replies = {
        "/start": ["Welcome to the account receiving bot!"],
        f"+{PHONE}": [PROCESSING, CODE_SENT],
        f"+{OTHER}": [PROCESSING, f"🇬🇧 The code sent to number +{OTHER}\n\n/cancel"],
        "12345": [RECEIPT],
    }
    fake.set_account(PHONE, outcome=VerifyOutcome.ALIVE)
    fake.set_account(OTHER, outcome=VerifyOutcome.ALIVE)

    monkeypatch.setenv("TGSELL_SAFE_MODE", "false")
    config.reset_settings_cache()
    app_settings.reset_cache()
    yield fake
    set_gateway(None)


async def _run_live(phones: list[str]):
    with session_scope() as session:
        token, _ = settlement.issue_confirm_token(session, buyer_key=BUYER, phones=phones)
    return await selling.run_offers(
        buyer_key=BUYER, phones=phones, dry_run=False, confirm_token=token
    )


@pytest.mark.asyncio
async def test_a_refusal_edited_over_the_receipt_is_read_back_after_the_sign_out(
    tgget_world,
) -> None:
    """The real sequence: receipt → our sign-out → the bubble becomes the refusal."""
    tgget_world.chat(TGGET_PEER).edits = {RECEIPT: SPAM}

    outcome = await _run_live([PHONE])

    assert PHONE in tgget_world.logged_out, "the sign-out came first, as designed (D29)"
    assert outcome.counts() == {"rejected": 1}
    with session_scope() as session:
        offer = session.scalar(select(Offer).where(Offer.account_phone == PHONE))
        assert offer.signed_out is True
        assert offer.verdict is Verdict.REJECTED
        assert offer.error_code == refusals.REFUSED_AFTER_HANDOVER
        sale = session.scalar(select(Sale).where(Sale.offer_id == offer.id))
        assert sale is not None and sale.rejected_at is not None
        run = session.get(SellRun, outcome.run_id)
        assert (run.failed, run.unknown, run.sold) == (1, 0, 0)
        stored = session.scalar(select(BuyerMessage).where(BuyerMessage.event_kind == "rejected"))
        assert stored is not None and stored.reconciled_at is not None, "read and applied"

    account = _account()
    assert account.availability is Availability.QUARANTINED
    assert account.disposition is AccountDisposition.FROZEN
    assert "already been signed out" in account.notes
    assert "🔓 TGX0gQ" in account.notes


@pytest.mark.asyncio
async def test_a_refusal_that_lands_between_two_read_backs_is_still_read(tgget_world) -> None:
    """The common timing. The first read-back, seconds after the sign-out, stores the receipt;
    the buyer edits it a little later; the next read-back — after the next account — must
    re-read the same bubble rather than skip an id it has already seen."""
    chat = tgget_world.chat(TGGET_PEER)
    chat.edits = {RECEIPT: SPAM}
    chat.edits_after = 1

    outcome = await _run_live([PHONE, OTHER])

    assert PHONE in tgget_world.logged_out
    assert outcome.counts().get("rejected") == 1
    with session_scope() as session:
        stored = session.scalars(
            select(BuyerMessage).where(BuyerMessage.event_phone == PHONE)
        ).all()
        assert any(row.text == SPAM and row.event_kind == "rejected" for row in stored), (
            "the edited bubble was re-read, and its new words replaced the receipt's"
        )
        offer = session.scalar(select(Offer).where(Offer.account_phone == PHONE))
        assert offer.verdict is Verdict.REJECTED and offer.signed_out is True
    account = _account()
    assert account.availability is Availability.QUARANTINED
    assert account.disposition is AccountDisposition.FROZEN


@pytest.mark.asyncio
async def test_a_refusal_inside_the_dialogue_keeps_the_account_and_signs_nothing_out(
    tgget_world,
) -> None:
    """When the edit is quick enough to land before the dialogue ends, the marker names it and
    the door never opens: nothing is owed on a refusal."""
    tgget_world.chat(TGGET_PEER).replies["12345"] = [RECEIPT, SPAM]

    outcome = await _run_live([PHONE])

    assert tgget_world.logged_out == []
    assert outcome.counts() == {"rejected": 1}
    with session_scope() as session:
        offer = session.scalar(select(Offer).where(Offer.account_phone == PHONE))
        assert offer.verdict is Verdict.REJECTED
        assert offer.signed_out is False
        assert offer.handover_ack_at is None, "an acknowledgement the buyer withdrew owes nothing"
        assert session.scalar(select(Sale).where(Sale.offer_id == offer.id)) is None
    account = _account()
    assert account.availability is Availability.QUARANTINED
    assert account.disposition is AccountDisposition.FROZEN
    assert "still ours" in account.notes


@pytest.mark.asyncio
async def test_a_run_whose_buyer_says_nothing_more_ends_as_before(tgget_world) -> None:
    """The control: a receipt with no refusal behind it is the happy path, unchanged."""
    outcome = await _run_live([PHONE])

    assert PHONE in tgget_world.logged_out
    assert outcome.counts() == {"unknown": 1}
    assert _account().availability is Availability.SOLD


# ------------------------------------------------------------------ the notices


def _keys(session) -> dict[str, dict]:
    return {notice["key"]: notice for notice in notifications.collect(session)}


def test_the_hand_over_alarm_names_the_number_and_drops_a_refused_one(
    sold_to_tg_get: int,
) -> None:
    with session_scope() as session:
        offer = session.scalar(select(Offer).where(Offer.account_phone == PHONE))
        offer.sign_out_required = True
        offer.signed_out = False
        offer.handover_ack_at = utcnow()
        offer.source = "manual"

    with session_scope() as session:
        notice = _keys(session)["sold_not_signed_out"]
    assert f"+{PHONE}" in notice["detail"]
    assert notice["phones"] == [PHONE]

    _ingest(SPAM)

    with session_scope() as session:
        assert "sold_not_signed_out" not in _keys(session), "a refusal is not owed a sign-out"


def test_the_hand_over_alarm_drops_a_superseded_attempt(sold_to_tg_get: int) -> None:
    """A sign-out that failed once and was finished by a later offer is not still owed."""
    with session_scope() as session:
        offer = session.scalar(select(Offer).where(Offer.account_phone == PHONE))
        offer.sign_out_required = True
        offer.signed_out = False
        offer.handover_ack_at = utcnow()
        offer.source = "manual"
        offer.state = OfferState.ABORTED
        offer.error_code = "offer.superseded"

    with session_scope() as session:
        assert "sold_not_signed_out" not in _keys(session)


def test_the_other_notices_name_their_numbers(sold_to_tg_get: int) -> None:
    with session_scope() as session:
        offer = session.scalar(select(Offer).where(Offer.account_phone == PHONE))
        offer.state = OfferState.NEEDS_ATTENTION
        offer.verdict = Verdict.UNKNOWN
        offer.reviewed_at = None
        offer.handover_ack_at = None
        session.add(
            Task(
                kind="end_other_sessions",
                payload={"phone": OTHER, "reason": "the hourly sweep found another device"},
                state=TaskState.DEAD,
                attempts=3,
                max_attempts=3,
                last_error="The authorization has been invalidated",
            )
        )

    with session_scope() as session:
        keys = _keys(session)
    assert f"+{PHONE}" in keys["offers_need_attention"]["detail"]
    assert keys["offers_need_attention"]["phones"] == [PHONE]
    assert f"+{PHONE}" in keys["unknown_replies"]["detail"]
    assert f"end_other_sessions for +{OTHER}" in keys["dead_tasks"]["detail"]
    assert keys["dead_tasks"]["phones"] == [OTHER]


# --------------------------------------------------------- a revoked session


@pytest.mark.asyncio
async def test_a_revoked_session_queues_a_verification_instead_of_dying(tgget_world) -> None:
    """Ten dead `end_other_sessions` tasks on two numbers in one afternoon, every one *"The
    authorization has been invalidated, because of the user terminating all sessions"*. A
    session that no longer exists is a dead account (D41), not work to retry every hour."""
    tgget_world.set_account(
        PHONE,
        other_authorizations=["Xiaomi Pad 5 / Telegram Android / 1.2.3.4"],
        authorizations_raise=(
            "The authorization has been invalidated, because of the user terminating all "
            "sessions (caused by GetAuthorizationsRequest)"
        ),
    )

    result = await possession.end_other_sessions_task(PHONE, owner="test", reason="test")

    assert result["detail"].startswith("the session is revoked")
    with session_scope() as session:
        queued = session.scalar(
            select(Task).where(Task.kind == "verify_account", Task.state == TaskState.PENDING)
        )
        assert queued is not None and queued.payload["phone"] == PHONE
        account = inventory.get_account(session, PHONE)
        assert account.lease_owner is None, "the lease is released either way"
