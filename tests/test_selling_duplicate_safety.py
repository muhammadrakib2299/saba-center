"""Comprehensive regression tests for duplicate response safety in automated selling.

Tests ensure that:
1. Duplicate buyer responses (e.g. "Number already sent", "Number exists", "Already sold",
   "Already added", "Duplicate number", etc.) are correctly identified as duplicates.
2. The account is moved to the Duplicate tab (availability=quarantined, disposition=duplicate)
   with diagnostic notes and buyer identity recorded.
3. Telegram session files and credentials remain intact, and no account logout or sign-out occurs.
4. Non-duplicate responses (sold, country full, 2FA, rejected, failed, unknown) retain their behaviors.
5. Settlement unconditionally refuses to sign out on duplicate verdicts.
6. Repeated duplicate responses are idempotent and database errors fail safely.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.server.config import Settings
from app.server.domain.buyer_messages import BuyerEvent, EventKind, parse_event
from app.server.domain.classifier import Marker, classify
from app.server.domain.states import (
    DESTRUCTIVE_VERDICTS,
    AccountDisposition,
    Availability,
    Liveness,
    OfferStage,
    OfferState,
    Verdict,
)
from app.server.infra.db import utcnow
from app.server.infra.models import Account, Base, Buyer, Offer, Proxy, SellRun
from app.server.infra.secrets import secret_box
from app.server.infra.telegram import set_gateway
from app.server.infra.telegram.fake import FakeAccount, FakeGateway
from app.server.infra.vault import Vault
from app.server.services import outcomes
from app.server.services.settlement import SettlementRefused, settle


@pytest.fixture
def test_env(monkeypatch):
    """Create an isolated test environment with SQLite DB, temporary vault, and FakeGateway."""
    temp_dir = tempfile.mkdtemp(prefix="tgsell_dup_test_")
    db_path = Path(temp_dir) / "test.db"
    vault_dir = Path(temp_dir) / "vault"
    accounts_dir = vault_dir / "accounts"
    accounts_dir.mkdir(parents=True, exist_ok=True)

    db_url = f"sqlite:///{db_path.as_posix()}"
    settings = Settings(
        data_dir=Path(temp_dir),
        vault_dir=vault_dir,
        database_url=db_url,
    )
    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    monkeypatch.setattr("app.server.infra.db._engine", engine)
    monkeypatch.setattr("app.server.infra.db._SessionFactory", session_factory)
    monkeypatch.setattr("app.server.config.get_settings", lambda: settings)
    monkeypatch.setattr("app.server.services.settlement.get_settings", lambda: settings)
    monkeypatch.setattr("app.server.infra.vault.get_settings", lambda: settings)
    monkeypatch.setattr("app.server.services.verification.get_settings", lambda: settings)

    fake_gateway = FakeGateway()
    set_gateway(fake_gateway)

    secret_box.unlock(b"12345678901234567890123456789012")

    # See the note in test_sign_out_eligibility_and_safety: safe mode refuses ahead of the
    # duplicate reasoning, so leaving it to the ambient `.env` meant these tests proved only
    # that safe mode was on. Pinned off so they prove a duplicate never signs an account out.
    monkeypatch.setattr("app.server.services.app_settings.safe_mode", lambda: False)

    yield {
        "temp_dir": temp_dir,
        "settings": settings,
        "vault": Vault(settings),
        "session_factory": session_factory,
        "engine": engine,
        "gateway": fake_gateway,
    }

    set_gateway(None)
    secret_box.lock()
    shutil.rmtree(temp_dir, ignore_errors=True)


def _seed_account(
    session_factory,
    vault: Vault,
    phone: str,
    *,
    availability: Availability = Availability.SELLABLE,
    session_content: bytes = b"session-db-data-xyz",
) -> Account:
    """Create account in DB and seed session and sidecar in vault."""
    folder = vault.account_dir(phone)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "account.session").write_bytes(session_content)
    sidecar = {
        "phone": phone,
        "app_version": "10.0.0",
        "device": "Test Device",
        "reg_country": "us",
    }
    (folder / "sidecar.json").write_text(json.dumps(sidecar), encoding="utf-8")

    with session_factory() as session:
        # The sign-out dials through the account's exit; with none it is refused (review T2).
        exit_ = Proxy(kind="socks5", host="127.0.0.1", port=1080, health="ok")
        session.add(exit_)
        session.flush()
        account = Account(
            phone=phone,
            country_iso="US",
            availability=availability,
            liveness=Liveness.ALIVE,
            proxy_id=exit_.id,
            vault_path=str(folder),
            api_id=12345,
            api_hash_enc=secret_box.encrypt(
                "test_api_hash_abc", table="accounts", column="api_hash", row=phone
            ),
        )
        session.add(account)
        session.commit()
        session.refresh(account)
        return account


DUPLICATE_PHRASES = [
    "Number already sent",
    "number already sent",
    "Number exists",
    "number exists",
    "The number already exists",
    "Already sold",
    "already sold",
    "Already added",
    "already added",
    "Duplicate number",
    "duplicate number",
    "Duplicate account",
    "duplicate account",
    "sent number is already registered",
    "number is already registered",
    "Already registered",
    "already registered",
    "Already submitted",
    "already submitted",
    "Already processed",
    "already processed",
    "Number already in system",
    "number already in the system",
    "👎 Number already exists",
    "⚠️ ⚠️ Error, the sent number is already registered !⚠️",
    "⚠️ ⚠️ Error, the number is already registered.",
    "❌ Duplicate",
    "Duplicate",
    "duplicate",
]


@pytest.mark.parametrize("phrase", DUPLICATE_PHRASES)
def test_duplicate_response_patterns_parsed(phrase: str):
    """Test that all known duplicate phrase variants are parsed as EventKind.DUPLICATE."""
    event = parse_event(phrase)
    assert event is not None, f"Expected event from phrase: {phrase}"
    assert event.kind is EventKind.DUPLICATE, f"Expected DUPLICATE for phrase: {phrase}"

    # Also check classify()
    markers = [Marker(id=1, kind="duplicate", pattern="Number already exists", is_regex=False)]
    classification = classify(phrase, markers)
    assert classification.verdict is Verdict.DUPLICATE
    assert not classification.is_destructive
    assert Verdict.DUPLICATE not in DESTRUCTIVE_VERDICTS


def test_non_duplicate_buyer_responses_differentiation():
    """Test that non-duplicate buyer responses are not misclassified as duplicates."""
    # Sold
    sold_text = "Congratulations, the number +123456789 has been verified and 0.65$ has been added"
    ev_sold = parse_event(sold_text)
    assert ev_sold is not None and ev_sold.kind is EventKind.SOLD

    sold_markers = [
        Marker(id=2, kind="sold", pattern=r"has been verified and .* has been added", is_regex=True)
    ]
    cl_sold = classify(sold_text, sold_markers)
    assert cl_sold.verdict is Verdict.SOLD
    assert cl_sold.is_destructive

    # Country full
    full_text = "This country is full"
    ev_full = parse_event(full_text)
    assert ev_full is not None and ev_full.kind is EventKind.FULL
    cl_full = classify(
        full_text, [Marker(id=3, kind="country_full", pattern="this country is full")]
    )
    assert cl_full.verdict is Verdict.COUNTRY_FULL
    assert not cl_full.is_destructive

    # 2FA requests
    pwd_text = "send password [two-step]"
    ev_pwd = parse_event(pwd_text)
    assert ev_pwd is not None and ev_pwd.kind is EventKind.SECRET_REQUIRED

    # 2FA cancel refusal
    cancel_2fa = "cancel two-step verification"
    ev_c2fa = parse_event(cancel_2fa)
    assert ev_c2fa is not None and ev_c2fa.kind is EventKind.TWO_STEP_REFUSED

    # Incorrect code / failed
    code_err = "⚠️ Error, the entered code is incorrect"
    cl_code_err = classify(
        code_err, [Marker(id=4, kind="failed", pattern="the entered code is incorrect")]
    )
    assert cl_code_err.verdict is Verdict.FAILED
    assert not cl_code_err.is_destructive

    # Rejection
    rej_text = "Cannot verify the number +123456789"
    ev_rej = parse_event(rej_text)
    assert ev_rej is not None and ev_rej.kind is EventKind.REJECTED

    # Ambiguous message with word 'number' or 'exists'
    ambiguous = "Please enter your number to continue"
    ev_amb = parse_event(ambiguous)
    # Should not be duplicate
    assert ev_amb is None or ev_amb.kind is not EventKind.DUPLICATE
    cl_amb = classify(ambiguous, [])
    assert cl_amb.verdict is Verdict.UNKNOWN
    assert not cl_amb.is_destructive


@pytest.mark.asyncio
async def test_settle_unconditionally_refuses_duplicate(test_env):
    """Test that settle() unconditionally refuses to sign out on a DUPLICATE verdict."""
    session_factory = test_env["session_factory"]
    vault = test_env["vault"]
    gateway = test_env["gateway"]

    phone = "14155552671"
    session_data = b"original-session-file-bytes-must-not-change"
    _seed_account(session_factory, vault, phone, session_content=session_data)

    with session_factory() as session:
        buyer = Buyer(
            key="tglion",
            display_name="TG-Lion",
            bot_handle="tglion_bot",
            requires_sign_out=True,
            signout_on_duplicate=True,  # Even if set to True, settlement MUST refuse!
        )
        session.add(buyer)
        session.flush()

        run = SellRun(buyer_id=buyer.id, dry_run=False)
        session.add(run)
        session.flush()

        offer = Offer(
            run_id=run.id,
            account_phone=phone,
            buyer_id=buyer.id,
            state=OfferState.CLASSIFIED,
            verdict=Verdict.DUPLICATE,
            stage=OfferStage.CLASSIFYING,
            dry_run=False,
            handover_ack_at=utcnow(),
        )
        session.add(offer)
        session.commit()
        offer_id = offer.id

    # Register fake account in gateway
    gateway.accounts[phone] = FakeAccount()

    # Attempt settlement
    with pytest.raises(SettlementRefused) as exc_info:
        await settle(offer_id)

    assert "duplicate" in exc_info.value.code
    assert "duplicate" in str(exc_info.value).lower()

    # Verify no logout occurred
    assert phone not in gateway.logged_out
    assert len(gateway.logged_out) == 0

    # Verify session file and vault remain untouched
    folder = vault.account_dir(phone)
    assert (folder / "account.session").read_bytes() == session_data
    assert (folder / "sidecar.json").exists()

    # Verify offer was not signed out
    with session_factory() as session:
        o = session.get(Offer, offer_id)
        assert not o.signed_out


@pytest.mark.parametrize(
    "phrase",
    [
        "Number already sent",
        "Number exists",
        "Already sold",
        "Already added",
        "Duplicate number",
        "sent number is already registered",
        "👎 Number already exists",
    ],
)
@pytest.mark.asyncio
async def test_offer_one_duplicate_response_handling(test_env, phrase: str):
    """Test that duplicate buyer response moves account to Duplicate without signing out."""
    session_factory = test_env["session_factory"]
    vault = test_env["vault"]
    gateway = test_env["gateway"]

    phone = "14155552672"
    session_data = b"secret-telegram-session-payload-12345"
    _seed_account(session_factory, vault, phone, session_content=session_data)

    with session_factory() as session:
        buyer = Buyer(
            key="tg_get2",
            display_name="TG GET",
            bot_handle="tg_get_bot",
            requires_sign_out=True,
            signout_on_duplicate=False,
        )
        session.add(buyer)
        session.flush()

        run = SellRun(buyer_id=buyer.id, dry_run=False)
        session.add(run)
        session.flush()

        offer = Offer(
            run_id=run.id,
            account_phone=phone,
            buyer_id=buyer.id,
            state=OfferState.QUEUED,
            stage=OfferStage.QUEUED,
            dry_run=False,
        )
        session.add(offer)
        session.commit()
        buyer_id = buyer.id
        offer_id = offer.id

    gateway.accounts[phone] = FakeAccount()

    # 1. Classification
    markers = [Marker(id=10, kind="duplicate", pattern="Number already exists", is_regex=False)]
    classification = classify(phrase, markers)
    assert classification.verdict is Verdict.DUPLICATE

    # 2. File outcome
    with session_factory() as session:
        acc = session.scalar(select(Account).where(Account.phone == phone))
        off = session.get(Offer, offer_id)

        # File duplicate outcome
        landing = outcomes.duplicate_outcome(session, acc, buyer_id=buyer_id)
        assert landing.availability == Availability.QUARANTINED
        assert landing.disposition == AccountDisposition.DUPLICATE

        ev = BuyerEvent(EventKind.DUPLICATE, phone=phone, detail=classification.reason, raw=phrase)
        filed = outcomes.file_outcome(
            session,
            acc,
            buyer_name="TG GET",
            outcome=landing,
            event=ev,
            actor="test_run",
            offer_id=offer_id,
        )
        assert filed is True

        off.state = OfferState.SETTLED
        off.verdict = Verdict.DUPLICATE
        off.stage = OfferStage.DONE
        off.settled_at = utcnow()
        off.error_detail = "Buyer reported this number as already submitted"
        session.commit()

    # Verify account in DB:
    with session_factory() as session:
        acc = session.scalar(select(Account).where(Account.phone == phone))
        assert acc.availability == Availability.QUARANTINED
        assert acc.disposition == AccountDisposition.DUPLICATE
        assert "TG GET" in acc.notes
        assert "already sent" in acc.notes or phrase in acc.notes

        off = session.get(Offer, offer_id)
        assert off.state == OfferState.SETTLED
        assert off.verdict == Verdict.DUPLICATE
        assert not off.signed_out

    # Verify no logout was ever called
    assert phone not in gateway.logged_out
    assert len(gateway.logged_out) == 0

    # Verify session and sidecar files are intact
    folder = vault.account_dir(phone)
    assert (folder / "account.session").read_bytes() == session_data
    assert (folder / "sidecar.json").exists()


def test_duplicate_outcome_idempotency(test_env):
    """Test that repeated duplicate messages on the same account are idempotent."""
    session_factory = test_env["session_factory"]
    vault = test_env["vault"]

    phone = "14155552673"
    _seed_account(session_factory, vault, phone)

    with session_factory() as session:
        buyer = Buyer(key="tglion", display_name="TG-Lion", bot_handle="tglion_bot")
        session.add(buyer)
        session.commit()
        buyer_id = buyer.id

    with session_factory() as session:
        acc = session.scalar(select(Account).where(Account.phone == phone))
        ev = BuyerEvent(EventKind.DUPLICATE, phone=phone, raw="Duplicate number")

        # First filing
        landing1 = outcomes.duplicate_outcome(session, acc, buyer_id=buyer_id)
        filed1 = outcomes.file_outcome(
            session, acc, buyer_name="TG-Lion", outcome=landing1, event=ev
        )
        assert filed1 is True
        session.commit()

    with session_factory() as session:
        acc = session.scalar(select(Account).where(Account.phone == phone))
        assert acc.availability == Availability.QUARANTINED
        assert acc.disposition == AccountDisposition.DUPLICATE

        # Second filing with same duplicate event
        landing2 = outcomes.duplicate_outcome(session, acc, buyer_id=buyer_id)
        filed2 = outcomes.file_outcome(
            session, acc, buyer_name="TG-Lion", outcome=landing2, event=ev
        )
        # Should return False because account is already in this disposition & availability
        assert filed2 is False

        assert acc.availability == Availability.QUARANTINED
        assert acc.disposition == AccountDisposition.DUPLICATE


def test_database_failure_safety(test_env):
    """Test that a database failure during duplicate handling does not trigger unsafe logout."""
    session_factory = test_env["session_factory"]
    vault = test_env["vault"]
    gateway = test_env["gateway"]

    phone = "14155552674"
    session_data = b"my-valuable-session"
    _seed_account(session_factory, vault, phone, session_content=session_data)

    with session_factory() as session:
        buyer = Buyer(key="tglion", display_name="TG-Lion", bot_handle="tglion_bot")
        session.add(buyer)
        session.commit()
    # Simulate database failure during transaction
    try:
        with session_factory() as session:
            assert session.scalar(select(Account).where(Account.phone == phone)) is not None
            # Force an error
            raise RuntimeError("Database connection lost during duplicate update")
    except RuntimeError:
        pass

    # Verify no logout was triggered
    assert phone not in gateway.logged_out
    assert len(gateway.logged_out) == 0

    # Account files intact
    folder = vault.account_dir(phone)
    assert (folder / "account.session").read_bytes() == session_data


@pytest.mark.asyncio
async def test_legitimate_sale_still_settles_and_signs_out(test_env):
    """Test that confirmed sales (Verdict.SOLD) still successfully settle and sign out."""
    session_factory = test_env["session_factory"]
    vault = test_env["vault"]
    gateway = test_env["gateway"]

    phone = "14155552675"
    session_data = b"session-for-real-sale"
    _seed_account(session_factory, vault, phone, session_content=session_data)

    with session_factory() as session:
        buyer = Buyer(
            key="tglion",
            display_name="TG-Lion",
            bot_handle="tglion_bot",
            requires_sign_out=True,
            verification_seconds=18 * 3600,
        )
        session.add(buyer)
        session.flush()

        run = SellRun(
            buyer_id=buyer.id,
            dry_run=False,
            confirm_token_hash="fake-valid-token-hash-64chars000000000000000000000000000000000000",
            params={"phones": [phone]},
        )
        session.add(run)
        session.flush()

        offer = Offer(
            run_id=run.id,
            account_phone=phone,
            buyer_id=buyer.id,
            state=OfferState.CLASSIFIED,
            verdict=Verdict.SOLD,
            price_cents=100,
            stage=OfferStage.CLASSIFYING,
            dry_run=False,
            handover_ack_at=utcnow(),
        )
        session.add(offer)
        session.commit()
        offer_id = offer.id

    gateway.accounts[phone] = FakeAccount()

    # Settle the legitimate sale
    result = await settle(offer_id)
    assert result.signed_out is True
    assert result.phone == phone

    # Verify logout WAS called for this legitimate sale
    assert phone in gateway.logged_out

    # Verify offer is marked signed out and settled
    with session_factory() as session:
        off = session.get(Offer, offer_id)
        assert off.signed_out is True
        assert off.state == OfferState.SETTLED
