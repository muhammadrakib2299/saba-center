"""The buyer takes the account and says so — and the run must finish the sale.

This is the path every completed sale goes through, and it was broken end to end:

    - Account received
    - Number • +5354852174 [ 🇨🇺 ]
    - Price ( 0.40 )
    ! Account will be automatically verified after 7200 seconds •

A receipt like that always classifies as **`unknown`**. The markers that read `sold` match the
buyer's later *credit* — TG GET's "has been verified and … has been added", TG-LioN's
"Congrats … Add" — and never the acknowledgement that arrives hours before it. That is correct,
and it is exactly why `Offer.handover_ack_at` exists as a fact rather than a verdict: its own
docstring says "no marker sets it, and no classification can".

`15834df` then added `Verdict.UNKNOWN` to the list of verdicts that forbid a sign-out, which
made `owed_sign_out` false for every receipt there is. The account was never signed out, and
TG GET will not credit while our session is live (**B7b**, **N16**) — so no automated sale
could complete at all.

The tests below pin the three facts that together make the sale work: the operator's real
receipts parse into a price and a window, they classify as `unknown`, and an offer in exactly
that shape settles.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.server.config import Settings
from app.server.domain.buyer_messages import EventKind, parse_event
from app.server.domain.classifier import DEFAULT_MARKERS, Marker, classify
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
from app.server.services.settlement import check_sign_out_eligibility, settle

# The operator's own wording, 2026-10-12, verbatim.
TG_GET_RECEIPT = (
    "- Account received \n"
    "- Number • +5354852174 [ \U0001f1e8\U0001f1fa ] \n"
    "- Price ( 0.40 )\n"
    "! Account will be automatically verified after 7200 seconds •"
)

TGLION_RECEIPT = (
    "Account Received completed-[ \U0001f1f2\U0001f1fd ]\n"
    "⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯\n"
    "• Number: +526862462272\n"
    "• Sell price: 0.45 USD ✓\n"
    "• Country wait time: 18 hrs ✓"
)


def _markers(key: str) -> list[Marker]:
    return [
        Marker(id=i, kind=m["kind"], pattern=m["pattern"], is_regex=m["is_regex"])
        for i, m in enumerate(DEFAULT_MARKERS[key], 1)
    ]


# --------------------------------------------------------------- the receipts


@pytest.mark.parametrize(
    "text,phone,cents,seconds",
    [
        (TG_GET_RECEIPT, "5354852174", 40, 7200),
        (TGLION_RECEIPT, "526862462272", 45, 18 * 3600),
    ],
    ids=["tg_get", "tglion"],
)
def test_a_real_receipt_yields_a_price_and_a_window(text, phone, cents, seconds):
    """Both facts the door needs come off the buyer's own message."""
    event = parse_event(text)
    assert event is not None, "the receipt did not parse at all"
    assert event.kind is EventKind.RECEIVED
    assert event.phone == phone
    assert event.price_cents == cents
    assert event.verification_seconds == seconds


@pytest.mark.parametrize(
    "text,key,phone",
    [
        (TG_GET_RECEIPT, "tg_get2", "5354852174"),
        (TGLION_RECEIPT, "tglion", "526862462272"),
    ],
    ids=["tg_get", "tglion"],
)
def test_a_receipt_classifies_as_unknown_and_that_is_correct(text, key, phone):
    """The fact that made the regression fatal, stated outright.

    A receipt is not a credit. No `sold` marker matches it, so the verdict is `unknown` — and
    any rule that treats `unknown` as disqualifying therefore disqualifies **every** sale.
    The price and the window still come through, on `quoted_price_cents`, which is what the
    hand-over is judged on.
    """
    result = classify(text, _markers(key), expect_phone=phone)
    assert result.verdict is Verdict.UNKNOWN
    assert result.is_destructive is False
    assert result.quoted_price_cents is not None and result.quoted_price_cents > 0
    assert result.verification_seconds is not None and result.verification_seconds > 0


def test_a_receipt_about_another_number_is_not_this_account_s(the_other="5354852174"):
    """The guard that must survive the fix: both buyers confirm unprompted, one line each."""
    result = classify(TG_GET_RECEIPT, _markers("tg_get2"), expect_phone="19998887777")
    assert result.verdict is Verdict.UNKNOWN
    assert the_other in result.phone
    assert "not" in result.reason


# ------------------------------------------------------------------- the door


@pytest.fixture
def test_env(monkeypatch):
    temp_dir = tempfile.mkdtemp(prefix="tgsell_receipt_test_")
    db_path = Path(temp_dir) / "test.db"
    vault_dir = Path(temp_dir) / "vault"
    (vault_dir / "accounts").mkdir(parents=True, exist_ok=True)

    db_url = f"sqlite:///{db_path.as_posix()}"
    settings = Settings(data_dir=Path(temp_dir), vault_dir=vault_dir, database_url=db_url)
    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    monkeypatch.setattr("app.server.infra.db._engine", engine)
    monkeypatch.setattr("app.server.infra.db._SessionFactory", session_factory)
    monkeypatch.setattr("app.server.config.get_settings", lambda: settings)
    monkeypatch.setattr("app.server.services.settlement.get_settings", lambda: settings)
    monkeypatch.setattr("app.server.infra.vault.get_settings", lambda: settings)
    monkeypatch.setattr("app.server.services.verification.get_settings", lambda: settings)
    # Safe mode refuses ahead of the eligibility reasoning this file is about; see bugs.md §17.
    monkeypatch.setattr("app.server.services.app_settings.safe_mode", lambda: False)

    gateway = FakeGateway()
    set_gateway(gateway)
    secret_box.unlock(b"12345678901234567890123456789012")

    yield {
        "settings": settings,
        "vault": Vault(settings),
        "session_factory": session_factory,
        "gateway": gateway,
    }

    set_gateway(None)
    secret_box.lock()
    shutil.rmtree(temp_dir, ignore_errors=True)


def _seed(session_factory, vault: Vault, phone: str) -> None:
    folder = vault.account_dir(phone)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "account.session").write_bytes(b"the-auth-key-that-is-the-account")
    (folder / "sidecar.json").write_text(json.dumps({"phone": phone}), encoding="utf-8")
    with session_factory() as session:
        # The sign-out dials through the account's exit; with none it is refused (review T2).
        exit_ = Proxy(kind="socks5", host="127.0.0.1", port=1080, health="ok")
        session.add(exit_)
        session.flush()
        session.add(
            Account(
                phone=phone,
                country_iso="CU",
                availability=Availability.OFFERED,
                liveness=Liveness.ALIVE,
                proxy_id=exit_.id,
                vault_path=str(folder),
                api_id=12345,
                api_hash_enc=secret_box.encrypt(
                    "test_api_hash_abc", table="accounts", column="api_hash", row=phone
                ),
            )
        )
        session.commit()


def _offer_in_receipt_shape(session_factory, phone: str, **overrides) -> int:
    """An offer exactly as `_offer_one` leaves it after a receipt: the verdict is `unknown`,
    the acknowledgement is a fact, and the price and deadline came off the buyer's message."""
    with session_factory() as session:
        buyer = Buyer(
            key="tg_get2",
            display_name="TG GET",
            bot_handle="@tg_get2_bot",
            requires_sign_out=True,
            supports_automated_settlement=True,
            verification_seconds=3600,
        )
        session.add(buyer)
        session.flush()
        run = SellRun(
            buyer_id=buyer.id,
            dry_run=False,
            confirm_token_hash="x" * 64,
            params={"phones": [phone]},
        )
        session.add(run)
        session.flush()
        fields = {
            "run_id": run.id,
            "account_phone": phone,
            "buyer_id": buyer.id,
            "state": OfferState.CLASSIFIED,
            "stage": OfferStage.CLASSIFYING,
            "dry_run": False,
            "verdict": Verdict.UNKNOWN,
            "quoted_price_cents": 40,
            "handover_ack_at": utcnow(),
            "verification_deadline_at": utcnow() + timedelta(seconds=7200),
        }
        fields.update(overrides)
        offer = Offer(**fields)
        session.add(offer)
        session.commit()
        return offer.id


def test_an_acknowledged_receipt_is_eligible_to_settle(test_env):
    """`unknown` + a receipt + a price + a window is the shape of every real sale."""
    phone = "5354852174"
    _seed(test_env["session_factory"], test_env["vault"], phone)
    offer_id = _offer_in_receipt_shape(test_env["session_factory"], phone)

    with test_env["session_factory"]() as session:
        eligibility = check_sign_out_eligibility(session, session.get(Offer, offer_id))
        assert eligibility.eligible, eligibility.reason
        assert eligibility.price_cents == 40
        assert eligibility.verification_deadline_at is not None


@pytest.mark.asyncio
async def test_the_account_is_signed_out_and_the_sale_booked(test_env):
    """The whole point: the buyer has it, so our session goes, and the money is on the books."""
    phone = "5354852174"
    _seed(test_env["session_factory"], test_env["vault"], phone)
    offer_id = _offer_in_receipt_shape(test_env["session_factory"], phone)
    test_env["gateway"].accounts[phone] = FakeAccount()

    result = await settle(offer_id)

    assert result.signed_out is True
    assert phone in test_env["gateway"].logged_out
    assert result.price_cents == 40

    with test_env["session_factory"]() as session:
        offer = session.get(Offer, offer_id)
        assert offer.signed_out is True
        assert offer.state is OfferState.SETTLED
        sale = session.scalar(select(Sale).where(Sale.offer_id == offer_id))
        assert sale is not None and sale.price_cents == 40
        account = session.scalar(select(Account).where(Account.phone == phone))
        assert account.availability is Availability.SOLD


@pytest.mark.asyncio
async def test_without_the_buyer_s_acknowledgement_nothing_is_signed_out(test_env):
    """`unknown` on its own still settles nothing — the receipt is what opens the door."""
    from app.server.services.settlement import SettlementRefused

    phone = "5354852174"
    _seed(test_env["session_factory"], test_env["vault"], phone)
    offer_id = _offer_in_receipt_shape(test_env["session_factory"], phone, handover_ack_at=None)
    test_env["gateway"].accounts[phone] = FakeAccount()

    with pytest.raises(SettlementRefused):
        await settle(offer_id)

    assert phone not in test_env["gateway"].logged_out
    vault_file = test_env["vault"].account_dir(phone) / "account.session"
    assert vault_file.read_bytes() == b"the-auth-key-that-is-the-account"


@pytest.mark.asyncio
@pytest.mark.parametrize("missing", ["price", "window"])
async def test_an_acknowledgement_without_the_money_or_the_clock_settles_nothing(test_env, missing):
    """todo §18's rule, kept: acceptance alone is not enough."""
    from app.server.services.settlement import SettlementRefused

    phone = "5354852174"
    _seed(test_env["session_factory"], test_env["vault"], phone)
    overrides = (
        {"quoted_price_cents": 0} if missing == "price" else {"verification_deadline_at": None}
    )
    offer_id = _offer_in_receipt_shape(test_env["session_factory"], phone, **overrides)
    test_env["gateway"].accounts[phone] = FakeAccount()

    if missing == "window":
        # The buyer's own standing window is the fallback; remove it so none is known at all.
        with test_env["session_factory"]() as session:
            session.get(Offer, offer_id)
            buyer = session.scalar(select(Buyer).where(Buyer.key == "tg_get2"))
            buyer.verification_seconds = None
            session.commit()

    with pytest.raises(SettlementRefused):
        await settle(offer_id)

    assert phone not in test_env["gateway"].logged_out


@pytest.mark.asyncio
async def test_a_sale_signs_the_session_out_and_deletes_no_account(test_env):
    """The operator's rule, pinned: **sign out, never delete.**

    The buyer pays on a clock — "verified after 21600 seconds", "country wait time: 18 hrs" —
    and pays nothing for a number it cannot check at the end of it. So the one thing the door
    may destroy is *our session*. The Telegram account itself, the inventory row and the sale
    record all have to outlive the sign-out, or the money never arrives.

    Four separate things could quietly break that, and this asserts all four: no account
    deletion at Telegram, no row deleted or soft-deleted here, the sale readable with the
    price and the deadline the buyer will pay against, and the credential preserved in the
    archive. The last line closes the loop with the 7-day cleanup: payment is not verified
    yet, so the folder is not eligible to go.
    """
    from app.server.services.cleanup import evaluate_account_eligibility

    phone = "5354852174"
    _seed(test_env["session_factory"], test_env["vault"], phone)
    offer_id = _offer_in_receipt_shape(test_env["session_factory"], phone)
    test_env["gateway"].accounts[phone] = FakeAccount()

    result = await settle(offer_id)
    assert result.signed_out is True

    # 1. The session is gone — and that is the *only* destructive effect.
    assert phone in test_env["gateway"].logged_out

    # 2. The Telegram account was never deleted: it is still there, still not flagged
    #    deleted, and merely dead to us. Nothing in this codebase calls DeleteAccount.
    still_there = test_env["gateway"].accounts[phone]
    assert still_there.deleted is False, "the Telegram account must survive the sale"
    assert still_there.identity(phone).deleted is False

    with test_env["session_factory"]() as session:
        # 3. The inventory row survives, sold rather than deleted or soft-deleted.
        account = session.scalar(select(Account).where(Account.phone == phone))
        assert account is not None, "the account row must not be deleted on a sale"
        assert account.deleted_at is None, "a sold account is not a deleted account"
        assert account.availability is Availability.SOLD
        assert account.liveness is Liveness.DEAD

        # 4. The money the buyer owes is on the books, with the clock it owes it on.
        sale = session.scalar(select(Sale).where(Sale.offer_id == offer_id))
        assert sale is not None
        assert sale.price_cents == 40
        assert sale.verification_deadline_at is not None
        assert sale.verified_at is None, "payment is not confirmed at sign-out, only owed"

    # The credential is preserved, hash-verified, for the length of the buyer's window.
    archived = test_env["vault"].account_dir(phone) / "sold" / "account.session"
    assert archived.read_bytes() == b"the-auth-key-that-is-the-account"

    # And the 7-day cleanup refuses it: the buyer has not confirmed payment yet.
    with test_env["session_factory"]() as session:
        eligible, reason, _sale = evaluate_account_eligibility(session, phone)
        assert eligible is False
        assert reason == "payment_unverified"
