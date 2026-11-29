"""Tests for strict sign-out eligibility and session preservation rules.

INVARIANT:
An account may ONLY be signed out after explicit buyer acceptance, valid payment amount,
and valid payment/verification timeframe have all been verified and recorded.
For every other outcome, the Telegram account must remain logged in and its authentication
state completely untouched.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.server.config import Settings
from app.server.domain.states import (
    Availability,
    Liveness,
    OfferStage,
    OfferState,
    Verdict,
)
from app.server.infra.db import utcnow
from app.server.infra.models import Account, Base, Buyer, Offer, Proxy, Sale, SellRun
from app.server.infra.secrets import secret_box
from app.server.infra.telegram import set_gateway
from app.server.infra.telegram.fake import FakeAccount, FakeGateway
from app.server.infra.vault import Vault
from app.server.services.settlement import (
    SettlementRefused,
    check_sign_out_eligibility,
    settle,
)


@pytest.fixture
def test_env(monkeypatch):
    """Create an isolated test environment with SQLite DB, temporary vault, and FakeGateway."""
    temp_dir = tempfile.mkdtemp(prefix="tgsell_eligibility_test_")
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

    # Safe mode is the operator's blanket guard and it refuses *before* any of the eligibility
    # reasoning below is reached. It is read from the live settings — the repo `.env` on this
    # machine carries `TGSELL_SAFE_MODE=true` — so with it left alone every test here passed or
    # failed on whether safe mode happened to be on, and the invariant they exist to prove was
    # never actually exercised. Pinned off so these assert the sign-out rules themselves.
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
    session_content: bytes = b"valuable-telegram-session-bytes",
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


def _setup_offer(
    session_factory,
    phone: str,
    *,
    verdict: Verdict = Verdict.SOLD,
    price_cents: int | None = 100,
    quoted_price_cents: int | None = None,
    handover_ack: bool = True,
    buyer_requires_sign_out: bool = True,
    buyer_verification_seconds: int | None = 64800,
    offer_verification_deadline_at=None,
    dry_run: bool = False,
    source: str = "app",
):
    with session_factory() as session:
        buyer = Buyer(
            key="tglion",
            display_name="TG-Lion",
            bot_handle="tglion_bot",
            requires_sign_out=buyer_requires_sign_out,
            verification_seconds=buyer_verification_seconds,
        )
        session.add(buyer)
        session.flush()

        run = SellRun(
            buyer_id=buyer.id,
            dry_run=dry_run,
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
            verdict=verdict,
            price_cents=price_cents,
            quoted_price_cents=quoted_price_cents,
            stage=OfferStage.CLASSIFYING,
            dry_run=dry_run,
            source=source,
            handover_ack_at=utcnow() if handover_ack else None,
            verification_deadline_at=offer_verification_deadline_at,
        )
        session.add(offer)
        session.commit()
        return offer.id, buyer.id, run.id


# Scenario 1: Explicit acceptance with valid payment amount and timeframe signs out
@pytest.mark.asyncio
async def test_explicit_acceptance_with_valid_price_and_timeframe_signs_out(test_env):
    session_factory = test_env["session_factory"]
    vault = test_env["vault"]
    gateway = test_env["gateway"]
    phone = "14155551001"

    _seed_account(session_factory, vault, phone)
    gateway.accounts[phone] = FakeAccount()

    deadline = utcnow() + timedelta(hours=18)
    offer_id, _, _ = _setup_offer(
        session_factory,
        phone,
        verdict=Verdict.UNKNOWN,  # handover acknowledgment door
        quoted_price_cents=50,
        price_cents=None,
        handover_ack=True,
        buyer_requires_sign_out=True,
        buyer_verification_seconds=64800,
        offer_verification_deadline_at=deadline,
    )

    result = await settle(offer_id)
    assert result.signed_out is True
    assert result.phone == phone
    assert phone in gateway.logged_out


# Scenario 2: Duplicate responses never trigger sign-out
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "phrase",
    [
        "Number already sent",
        "Number exists",
        "Already sold",
        "Already added",
        "Duplicate number",
        "sent number is already registered",
        "⚠️ ⚠️ Error, the number is already registered.",
    ],
)
async def test_duplicate_responses_never_trigger_sign_out(test_env, phrase: str):
    session_factory = test_env["session_factory"]
    vault = test_env["vault"]
    gateway = test_env["gateway"]
    phone = "14155551002"

    _seed_account(session_factory, vault, phone, session_content=b"keep-logged-in-dup")
    gateway.accounts[phone] = FakeAccount()

    # Even if an acknowledgment was stamped earlier, verdict DUPLICATE forbids sign-out
    offer_id, _, _ = _setup_offer(
        session_factory,
        phone,
        verdict=Verdict.DUPLICATE,
        price_cents=0,
        handover_ack=True,
        buyer_verification_seconds=64800,
    )

    with pytest.raises(SettlementRefused) as exc_info:
        await settle(offer_id)

    assert "duplicate" in exc_info.value.code
    assert phone not in gateway.logged_out
    assert len(gateway.logged_out) == 0

    # Verify session file was untouched
    folder = vault.account_dir(phone)
    assert (folder / "account.session").read_bytes() == b"keep-logged-in-dup"


# Scenario 3: Rejected accounts remain logged in
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "verdict,detail",
    [
        (Verdict.REJECTED, "the buyer refused the number"),
        (Verdict.FAILED, "general failure"),
    ],
)
async def test_rejected_accounts_remain_logged_in(test_env, verdict: Verdict, detail: str):
    session_factory = test_env["session_factory"]
    vault = test_env["vault"]
    gateway = test_env["gateway"]
    phone = "14155551003"

    _seed_account(session_factory, vault, phone, session_content=b"keep-logged-in-rej")
    gateway.accounts[phone] = FakeAccount()

    offer_id, _, _ = _setup_offer(
        session_factory,
        phone,
        verdict=verdict,
        price_cents=0,
        handover_ack=True,
    )

    with pytest.raises(SettlementRefused):
        await settle(offer_id)

    assert phone not in gateway.logged_out
    assert len(gateway.logged_out) == 0
    assert (vault.account_dir(phone) / "account.session").read_bytes() == b"keep-logged-in-rej"


# Scenario 4: Country-capacity rejections do not trigger sign-out
@pytest.mark.asyncio
async def test_country_capacity_rejections_do_not_trigger_sign_out(test_env):
    session_factory = test_env["session_factory"]
    vault = test_env["vault"]
    gateway = test_env["gateway"]
    phone = "14155551004"

    _seed_account(session_factory, vault, phone)
    gateway.accounts[phone] = FakeAccount()

    offer_id, _, _ = _setup_offer(
        session_factory,
        phone,
        verdict=Verdict.COUNTRY_FULL,
        price_cents=None,
        handover_ack=False,
    )

    with pytest.raises(SettlementRefused) as exc_info:
        await settle(offer_id)

    assert exc_info.value.code in ("settlement.wrong_verdict", "settlement.ineligible_for_signout")
    assert phone not in gateway.logged_out


# Scenario 5: Timeouts and unknown responses do not trigger sign-out
@pytest.mark.asyncio
async def test_timeouts_and_unknown_responses_do_not_trigger_sign_out(test_env):
    session_factory = test_env["session_factory"]
    vault = test_env["vault"]
    gateway = test_env["gateway"]
    phone = "14155551005"

    _seed_account(session_factory, vault, phone)
    gateway.accounts[phone] = FakeAccount()

    offer_id, _, _ = _setup_offer(
        session_factory,
        phone,
        verdict=Verdict.UNKNOWN,
        price_cents=None,
        handover_ack=False,  # No handover acknowledged
    )

    with pytest.raises(SettlementRefused) as exc_info:
        await settle(offer_id)

    assert exc_info.value.code in ("settlement.wrong_verdict", "settlement.ineligible_for_signout")
    assert phone not in gateway.logged_out


# Scenario 6: Acceptance without a payment amount does not trigger sign-out
@pytest.mark.asyncio
@pytest.mark.parametrize("missing_price", [None, 0, -10])
async def test_acceptance_without_payment_amount_does_not_trigger_sign_out(test_env, missing_price):
    session_factory = test_env["session_factory"]
    vault = test_env["vault"]
    gateway = test_env["gateway"]
    phone = "14155551006"

    _seed_account(session_factory, vault, phone, session_content=b"no-price-bytes")
    gateway.accounts[phone] = FakeAccount()

    offer_id, _, _ = _setup_offer(
        session_factory,
        phone,
        verdict=Verdict.SOLD,
        price_cents=missing_price,
        quoted_price_cents=None,
        handover_ack=True,
        buyer_verification_seconds=3600,
    )

    with pytest.raises(SettlementRefused) as exc_info:
        await settle(offer_id)

    assert exc_info.value.code == "settlement.missing_payment_amount"
    assert "payment amount" in str(exc_info.value).lower()
    assert phone not in gateway.logged_out
    assert (vault.account_dir(phone) / "account.session").read_bytes() == b"no-price-bytes"


# Scenario 7: Acceptance without a payment/verification timeframe does not trigger sign-out
@pytest.mark.asyncio
async def test_acceptance_without_timeframe_does_not_trigger_sign_out(test_env):
    session_factory = test_env["session_factory"]
    vault = test_env["vault"]
    gateway = test_env["gateway"]
    phone = "14155551007"

    _seed_account(session_factory, vault, phone, session_content=b"no-timeframe-bytes")
    gateway.accounts[phone] = FakeAccount()

    # Valid price (100 cents), but NEITHER offer deadline NOR buyer verification_seconds
    offer_id, _, _ = _setup_offer(
        session_factory,
        phone,
        verdict=Verdict.SOLD,
        price_cents=100,
        handover_ack=True,
        buyer_verification_seconds=None,  # No buyer timeframe
        offer_verification_deadline_at=None,  # No offer timeframe
    )

    with pytest.raises(SettlementRefused) as exc_info:
        await settle(offer_id)

    assert exc_info.value.code == "settlement.missing_timeframe"
    assert "timeframe" in str(exc_info.value).lower()
    assert phone not in gateway.logged_out
    assert (vault.account_dir(phone) / "account.session").read_bytes() == b"no-timeframe-bytes"


# Scenario 8: Database persistence failure prevents sign-out
@pytest.mark.asyncio
async def test_database_persistence_failure_prevents_sign_out(test_env):
    session_factory = test_env["session_factory"]
    vault = test_env["vault"]
    gateway = test_env["gateway"]
    phone = "14155551008"

    _seed_account(session_factory, vault, phone, session_content=b"db-fail-bytes")
    gateway.accounts[phone] = FakeAccount()

    offer_id, _, _ = _setup_offer(
        session_factory,
        phone,
        verdict=Verdict.SOLD,
        price_cents=100,
        handover_ack=True,
        buyer_verification_seconds=3600,
    )

    # Force database failure during sale insert (step 2)
    with (
        patch("sqlalchemy.orm.Session.flush", side_effect=RuntimeError("Database write error")),
        pytest.raises(RuntimeError),
    ):
        await settle(offer_id)

    # Verification: client.log_out() was NEVER reached
    assert phone not in gateway.logged_out
    assert len(gateway.logged_out) == 0
    assert (vault.account_dir(phone) / "account.session").read_bytes() == b"db-fail-bytes"


# Scenario 9: Conflicting responses prevent sign-out
@pytest.mark.asyncio
async def test_conflicting_responses_prevent_sign_out(test_env):
    session_factory = test_env["session_factory"]
    vault = test_env["vault"]
    gateway = test_env["gateway"]
    phone = "14155551009"

    _seed_account(session_factory, vault, phone, session_content=b"conflict-bytes")
    gateway.accounts[phone] = FakeAccount()

    # Conflicting state: handover ack was recorded, but buyer later responded with duplicate rejection
    offer_id, _, _ = _setup_offer(
        session_factory,
        phone,
        verdict=Verdict.DUPLICATE,
        price_cents=50,
        handover_ack=True,
        buyer_verification_seconds=3600,
    )

    with pytest.raises(SettlementRefused) as exc_info:
        await settle(offer_id)

    assert "duplicate" in exc_info.value.code
    assert phone not in gateway.logged_out
    assert (vault.account_dir(phone) / "account.session").read_bytes() == b"conflict-bytes"


# Scenario 10: Existing successful-sale and settlement workflows remain correct
@pytest.mark.asyncio
async def test_existing_successful_sale_workflow_remains_correct(test_env):
    session_factory = test_env["session_factory"]
    vault = test_env["vault"]
    gateway = test_env["gateway"]
    phone = "14155551010"

    _seed_account(session_factory, vault, phone)
    gateway.accounts[phone] = FakeAccount()

    offer_id, _, _ = _setup_offer(
        session_factory,
        phone,
        verdict=Verdict.SOLD,
        price_cents=200,
        handover_ack=True,
        buyer_verification_seconds=3600,
    )

    result = await settle(offer_id)
    assert result.signed_out is True
    assert result.price_cents == 200
    assert phone in gateway.logged_out

    # Verify Sale record in database
    with session_factory() as session:
        sale = session.scalar(select(Sale).where(Sale.offer_id == offer_id))
        assert sale is not None
        assert sale.price_cents == 200
        assert sale.account_phone == phone
        assert sale.verification_deadline_at is not None

        off = session.get(Offer, offer_id)
        assert off.signed_out is True
        assert off.state == OfferState.SETTLED

        acc = session.scalar(select(Account).where(Account.phone == phone))
        assert acc.availability == Availability.SOLD
        assert acc.disposition is None


# Scenario 11: Repeated messages do not trigger unintended repeated sign-out
@pytest.mark.asyncio
async def test_repeated_messages_do_not_trigger_repeated_sign_out(test_env):
    session_factory = test_env["session_factory"]
    vault = test_env["vault"]
    gateway = test_env["gateway"]
    phone = "14155551011"

    _seed_account(session_factory, vault, phone)
    gateway.accounts[phone] = FakeAccount()

    offer_id, _, _ = _setup_offer(
        session_factory,
        phone,
        verdict=Verdict.SOLD,
        price_cents=150,
        handover_ack=True,
        buyer_verification_seconds=3600,
    )

    # First settlement succeeds
    res1 = await settle(offer_id)
    assert res1.signed_out is True
    assert gateway.logged_out.count(phone) == 1

    # Second settlement attempt (e.g. repeated message or retry)
    res2 = await settle(offer_id)
    assert res2.step_reached == "already_settled"
    assert res2.signed_out is True
    # Verify log_out was NOT invoked a second time
    assert gateway.logged_out.count(phone) == 1


# Scenario 12: Account session and authentication state remain unchanged when not authorized
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "verdict,price,timeframe",
    [
        (Verdict.UNKNOWN, None, None),
        (Verdict.COUNTRY_FULL, None, None),
        (Verdict.NEEDS_2FA, None, None),
        (Verdict.SOLD, 0, 3600),
        (Verdict.SOLD, 100, None),
        (Verdict.DUPLICATE, 100, 3600),
    ],
)
async def test_session_files_untouched_when_not_authorized(
    test_env, verdict: Verdict, price: int | None, timeframe: int | None
):
    session_factory = test_env["session_factory"]
    vault = test_env["vault"]
    gateway = test_env["gateway"]
    phone = "14155551012"

    original_session = b"critical-auth-key-0123456789"
    _seed_account(session_factory, vault, phone, session_content=original_session)
    gateway.accounts[phone] = FakeAccount()

    folder = vault.account_dir(phone)
    session_file = folder / "account.session"
    sidecar_file = folder / "sidecar.json"
    sidecar_orig = sidecar_file.read_text(encoding="utf-8")

    offer_id, _, _ = _setup_offer(
        session_factory,
        phone,
        verdict=verdict,
        price_cents=price,
        handover_ack=False,
        buyer_verification_seconds=timeframe,
    )

    with pytest.raises(SettlementRefused):
        await settle(offer_id)

    # Invariants:
    # 1. No logout call
    assert phone not in gateway.logged_out
    # 2. Session file untouched
    assert session_file.exists()
    assert session_file.read_bytes() == original_session
    # 3. Sidecar JSON untouched
    assert sidecar_file.exists()
    assert sidecar_file.read_text(encoding="utf-8") == sidecar_orig


def test_direct_check_sign_out_eligibility_logic(test_env):
    """Direct unit testing of the centralized check_sign_out_eligibility function."""
    session_factory = test_env["session_factory"]
    phone = "14155551013"

    with session_factory() as session:
        buyer = Buyer(
            key="tglion",
            display_name="TG-Lion",
            bot_handle="tglion_bot",
            requires_sign_out=True,
            verification_seconds=64800,
        )
        session.add(buyer)
        session.flush()

        offer = Offer(
            account_phone=phone,
            buyer_id=buyer.id,
            state=OfferState.CLASSIFIED,
            verdict=Verdict.SOLD,
            price_cents=100,
            handover_ack_at=utcnow(),
            dry_run=False,
        )
        session.add(offer)
        session.commit()

        # Eligible case
        el = check_sign_out_eligibility(session, offer, buyer)
        assert el.eligible is True
        assert el.price_cents == 100
        assert el.verification_deadline_at is not None

        # Ineligible: duplicate
        offer.verdict = Verdict.DUPLICATE
        el = check_sign_out_eligibility(session, offer, buyer)
        assert el.eligible is False
        assert el.code == "settlement.duplicate_rejection"

        # Ineligible: rejected
        offer.verdict = Verdict.REJECTED
        el = check_sign_out_eligibility(session, offer, buyer)
        assert el.eligible is False
        assert el.code == "settlement.refused_by_buyer"

        # Ineligible: missing price
        offer.verdict = Verdict.SOLD
        offer.price_cents = 0
        offer.quoted_price_cents = None
        el = check_sign_out_eligibility(session, offer, buyer)
        assert el.eligible is False
        assert el.code == "settlement.missing_payment_amount"

        # Ineligible: missing timeframe
        offer.price_cents = 100
        offer.verification_deadline_at = None
        buyer.verification_seconds = None
        el = check_sign_out_eligibility(session, offer, buyer)
        assert el.eligible is False
        assert el.code == "settlement.missing_timeframe"
