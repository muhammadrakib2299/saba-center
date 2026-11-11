"""The mini-app sale (NewOne Receiver), driven end to end — and the three things a run of 57
showed it getting wrong (2026-11-09: *18 of 57 · 1 sold · 17 refused*, every refused number
filed deleted, the dialog reading *Nothing said yet* over a number mid-exchange).

Nothing in this suite drove `_offer_one_miniapp` before: `run_exchange` and the filing behind
it were covered only by the chat path's tests, which never reach them. Everything here runs
against the in-memory Telegram and the in-memory buyer app — no live account, no live buyer.

What is pinned:

* **A refusal before any code keeps the number.** `product_rejected` at `send-code` is the
  buyer declining a number it never signed in as; it cannot have deleted it. The row stays
  sellable, with the buyer's words on it. After the code — the buyer holds the account — a
  refusal *is* the buyer deleting it, and the row says so (as before). `phone_number_banned`
  is Telegram's word whenever it comes, and files the number banned.
* **One sign-in to the buyer's app per run.** Each account used to mint a blob through
  Telegram, authenticate and re-read the membership and the permissions. Now the run keeps one
  session, reopened only when the token is about to expire or the buyer refuses it.
* **The exchange is published line by line**, so the console can show the conversation while
  it is happening — not only at each stage change.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.server.config import Settings
from app.server.domain.states import (
    AccountDisposition,
    Availability,
    Liveness,
    OfferStage,
    OfferState,
    SellerRole,
    Transport,
    Verdict,
)
from app.server.infra.db import utcnow
from app.server.infra.miniapp import MiniAppAuthError, set_miniapp
from app.server.infra.miniapp.fake import FakeMiniApp, FakeMiniAppGateway, FakeMiniAppSession
from app.server.infra.miniapp.gateway import SellSession
from app.server.infra.models import (
    Account,
    Base,
    Buyer,
    Offer,
    Proxy,
    Sale,
    SellerAccount,
    Transcript,
)
from app.server.infra.secrets import secret_box
from app.server.infra.telegram import PinnedPeer, set_gateway
from app.server.infra.telegram.fake import FakeAccount, FakeGateway
from app.server.infra.vault import Vault
from app.server.services.miniapp_selling import MiniAppSessionCache, run_exchange
from app.server.services.selling import run_offers
from app.server.services.settlement import issue_confirm_token

SELLER = "8801600000000"
BUYER = {
    "key": "newone",
    "display_name": "NewOne Receiver",
    "handle": "@NewOneReceiverBot",
    "peer_id": 6507648134,
}


# --------------------------------------------------------------------- the rig


@pytest.fixture
def env(monkeypatch):
    temp_dir = tempfile.mkdtemp(prefix="tgsell_miniapp_e2e_")
    db_path = Path(temp_dir) / "test.db"
    vault_dir = Path(temp_dir) / "vault"
    (vault_dir / "accounts").mkdir(parents=True, exist_ok=True)
    (vault_dir / "sellers").mkdir(parents=True, exist_ok=True)

    db_url = f"sqlite:///{db_path.as_posix()}"
    settings = Settings(
        data_dir=Path(temp_dir), vault_dir=vault_dir, database_url=db_url, run_listen_seconds=0
    )
    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    monkeypatch.setattr("app.server.infra.db._engine", engine)
    monkeypatch.setattr("app.server.infra.db._SessionFactory", session_factory)
    for module in (
        "app.server.config",
        "app.server.services.selling",
        "app.server.services.miniapp_selling",
        "app.server.services.settlement",
        "app.server.services.verification",
        "app.server.infra.vault",
    ):
        monkeypatch.setattr(f"{module}.get_settings", lambda: settings)
    monkeypatch.setattr("app.server.services.app_settings.safe_mode", lambda: True)

    gateway = FakeGateway()
    set_gateway(gateway)
    app = FakeMiniApp()
    set_miniapp(FakeMiniAppGateway(app))
    secret_box.unlock(b"12345678901234567890123456789012")

    yield {
        "settings": settings,
        "vault": Vault(settings),
        "sf": session_factory,
        "gw": gateway,
        "app": app,
    }

    set_miniapp(None)
    set_gateway(None)
    secret_box.lock()
    shutil.rmtree(temp_dir, ignore_errors=True)


def _seed(env, phones: list[str]) -> str:
    """Sellable accounts, one connected seller, and the mini-app buyer as the app seeds it."""
    vault, sf, gw = env["vault"], env["sf"], env["gw"]
    (env["settings"].vault_dir / "sellers" / f"{SELLER}.session").write_bytes(b"seller")
    with sf() as session:
        exit_ = Proxy(kind="socks5", host="127.0.0.1", port=1080, health="ok")
        session.add(exit_)
        session.flush()
        for phone in phones:
            folder = vault.account_dir(phone)
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "account.session").write_bytes(b"the-auth-key-that-is-the-account")
            (folder / "sidecar.json").write_text(json.dumps({"phone": phone}), encoding="utf-8")
            session.add(
                Account(
                    phone=phone,
                    country_iso="MX",
                    availability=Availability.SELLABLE,
                    liveness=Liveness.ALIVE,
                    proxy_id=exit_.id,
                    last_verified_at=utcnow(),
                    vault_path=str(folder),
                    api_id=12345,
                    api_hash_enc=secret_box.encrypt(
                        "test_api_hash_abc", table="accounts", column="api_hash", row=phone
                    ),
                )
            )
        session.add(
            SellerAccount(
                phone=SELLER,
                label="the operator's own account",
                authorized=True,
                active=True,
                is_default=True,
                role=SellerRole.BOTH,
            )
        )
        session.add(
            Buyer(
                key=BUYER["key"],
                display_name=BUYER["display_name"],
                bot_handle=BUYER["handle"],
                peer_id=BUYER["peer_id"],
                active=True,
                live_runs_enabled=True,
                requires_sign_out=True,
                supports_automated_settlement=True,
                transport=Transport.MINI_APP,
                verification_seconds=24 * 3600,
                code_attempts=2,
                code_wait_seconds=1,
            )
        )
        session.flush()
        token, _ = issue_confirm_token(session, buyer_key=BUYER["key"], phones=list(phones))
        session.commit()
    gw.add_chat(BUYER["peer_id"], handle=BUYER["handle"])
    for phone in phones:
        gw.accounts[phone] = FakeAccount()
    gw.set_seller(SELLER, authorized=True)
    return token


async def _run(env, token: str, phones: list[str]):
    return await run_offers(
        buyer_key=BUYER["key"],
        phones=phones,
        dry_run=False,
        seller_phone=SELLER,
        actor="test",
        confirm_token=token,
    )


def _account(session, phone: str) -> Account:
    account = session.scalar(select(Account).where(Account.phone == phone))
    assert account is not None
    return account


# ------------------------------------------------------------------- the filing


@pytest.mark.asyncio
async def test_a_refusal_before_any_code_keeps_the_number(env):
    phones = ["5215512340001", "5215512340002"]
    token = _seed(env, phones)
    env["app"].send_code_error = "product_rejected"

    outcome = await _run(env, token, phones)

    assert [o.verdict for o in outcome.offers] == [Verdict.REJECTED, Verdict.REJECTED]
    with env["sf"]() as session:
        for phone in phones:
            account = _account(session, phone)
            # Never handed over, so never deleted: still ours, still sellable elsewhere.
            assert account.availability is Availability.SELLABLE
            assert account.disposition is None
            assert "refused the number before any code" in (account.notes or "")
            assert "product_rejected" in (account.notes or "")
            offer = session.scalar(select(Offer).where(Offer.account_phone == phone))
            assert offer is not None and offer.verdict is Verdict.REJECTED
            assert offer.handover_ack_at is None
            # The buyer's own answer is in the conversation, verbatim.
            transcript = session.scalar(select(Transcript).where(Transcript.offer_id == offer.id))
            assert transcript is not None
            said = [m["text"] for m in transcript.messages if m["direction"] == "in"]
            assert said and "product_rejected" in said[-1]
        assert session.scalar(select(Sale)) is None
    # The whole run signed in to the buyer's app once.
    assert env["app"].opened == 1


@pytest.mark.asyncio
async def test_a_refusal_after_the_code_is_the_buyer_deleting_the_account(env):
    phone = "5215512340011"
    token = _seed(env, [phone])
    env["app"].sign_in_error = "product_rejected"

    outcome = await _run(env, token, [phone])

    assert outcome.offers[0].verdict is Verdict.REJECTED
    with env["sf"]() as session:
        account = _account(session, phone)
        assert account.availability is Availability.QUARANTINED
        assert account.disposition is AccountDisposition.DELETED
        assert "deleted by the buyer" in (account.notes or "")


@pytest.mark.asyncio
async def test_a_banned_number_is_filed_banned_whenever_the_buyer_says_so(env):
    phone = "5215512340021"
    token = _seed(env, [phone])
    env["app"].send_code_error = "phone_number_banned"

    await _run(env, token, [phone])

    with env["sf"]() as session:
        account = _account(session, phone)
        assert account.availability is Availability.QUARANTINED
        assert account.disposition is AccountDisposition.BANNED


@pytest.mark.asyncio
async def test_an_answer_nobody_can_read_after_the_code_holds_the_number(env):
    """The code went to the buyer's app and its answer names a step this app does not know.

    The buyer can be signed in, so the number does not go back to stock for the next run to
    hand to someone else (review **S1**, 2026-11-11). Nothing is signed out: that still needs
    the buyer's own *account added*.
    """
    phone = "5215512340041"
    token = _seed(env, [phone])
    env["app"].sign_in_reply = SellSession(session_uuid="s-1", awaiting="something_new")

    outcome = await _run(env, token, [phone])

    assert outcome.offers[0].verdict is Verdict.UNKNOWN
    assert env["gw"].logged_out == []
    with env["sf"]() as session:
        account = _account(session, phone)
        assert account.availability is Availability.HELD
        assert BUYER["display_name"] in (account.held_reason or "")
        offer = session.scalar(select(Offer).where(Offer.account_phone == phone))
        assert offer is not None
        assert offer.state is OfferState.NEEDS_ATTENTION
        assert offer.error_code == "handover.unconfirmed"
        assert offer.signed_out is False
        assert session.scalar(select(Sale)) is None


# --------------------------------------------------------------- the sale, once


@pytest.mark.asyncio
async def test_three_sales_sign_in_to_the_buyers_app_once(env):
    phones = ["5215512340031", "5215512340032", "5215512340033"]
    token = _seed(env, phones)

    outcome = await _run(env, token, phones)

    assert [o.verdict for o in outcome.offers] == [Verdict.SOLD] * 3, outcome.offers[0].detail
    with env["sf"]() as session:
        assert session.scalar(select(Sale).where(Sale.account_phone == phones[0])) is not None
        assert len(session.scalars(select(Sale)).all()) == 3
        for phone in phones:
            assert _account(session, phone).availability is Availability.SOLD
    app = env["app"]
    # One blob minted, one authentication, one membership read, one permissions read — for
    # three accounts. Each used to do all four.
    assert app.opened == 1
    assert app.calls.count(("membership", "")) == 1
    assert app.calls.count(("account", "")) == 1
    assert env["gw"].seller_calls.count(("mini_app_init_data", str(BUYER["peer_id"]))) == 1
    # …and the session the run kept is closed when the run is over.
    assert app.calls.count(("close", "")) == 1


# ------------------------------------------------------------- the exchange


class _Seller:
    def __init__(self) -> None:
        self.minted = 0

    async def mini_app_init_data(self, peer) -> str:
        self.minted += 1
        return f"blob-{self.minted}"


class _AccountClient:
    async def recent_login_code(self, max_age_s: int) -> str | None:
        return "12345"

    async def wait_for_login_code(self, timeout_s: int) -> str | None:
        return "12345"

    async def service_chat_state(self):
        return SimpleNamespace(unreadable=False, code_age_s=1, newest_age_s=1)


BUYER_ROW = SimpleNamespace(display_name="NewOne Receiver", code_attempts=2, code_wait_seconds=1)
PEER = PinnedPeer(peer_id=BUYER["peer_id"], handle=BUYER["handle"])


@pytest.fixture
def app():
    fake = FakeMiniApp()
    set_miniapp(FakeMiniAppGateway(fake))
    yield fake
    set_miniapp(None)


@pytest.mark.asyncio
async def test_every_line_is_published_as_it_is_written(app):
    app.send_code_error = "product_rejected"
    seen: list[tuple[OfferStage, list[str]]] = []

    def on_stage(stage, transcript):
        seen.append((stage, [m["text"] for m in transcript]))

    ex = await run_exchange(
        seller_client=_Seller(),
        account_client=_AccountClient(),
        peer=PEER,
        buyer=BUYER_ROW,
        phone="5215512340041",
        dry_run=False,
        on_stage=on_stage,
        notes=[
            {"direction": "system", "text": "1 other device(s) signed in — left alone", "at": "x"}
        ],
    )

    assert ex.result.verdict is Verdict.REJECTED
    assert ex.code_sent is False
    assert ex.error_code == "product_rejected"
    # The refusal ended the exchange with no stage change after it, so the only way its line
    # reached a watcher is the per-line publication — and it did, under the stage it arrived in.
    assert any(
        stage is OfferStage.SUBMITTING_NUMBER and any("product_rejected" in t for t in texts)
        for stage, texts in seen
    )
    # Every publication opened with the preparation's own note.
    assert all(texts[0].startswith("1 other device") for _, texts in seen if texts)


@pytest.mark.asyncio
async def test_a_kept_session_is_reopened_before_its_token_runs_out(app):
    clock = [1000.0]
    cache = MiniAppSessionCache(now=lambda: clock[0])
    seller = _Seller()

    first = await cache.open(seller, PEER)
    assert cache.opens == 1 and not cache.stale
    assert await cache.open(seller, PEER) is first, "a good session is kept"
    assert seller.minted == 1

    clock[0] += app.token_expires_in - MiniAppSessionCache.MARGIN_S
    assert cache.stale
    second = await cache.open(seller, PEER)
    assert second is not first and cache.opens == 2 and seller.minted == 2
    assert first.closed == 1, "the old session was closed when it was replaced"

    await cache.close()
    assert second.closed == 1


@pytest.mark.asyncio
async def test_a_token_the_buyer_refuses_mid_run_is_renewed_once_and_the_sale_goes_on(
    app, monkeypatch
):
    refused = [True]
    original = FakeMiniAppSession.send_code

    async def send_code_once_refused(self, **kwargs):
        if refused[0]:
            refused[0] = False
            raise MiniAppAuthError("Sign in again.", error_code="expired_access_token")
        return await original(self, **kwargs)

    monkeypatch.setattr(FakeMiniAppSession, "send_code", send_code_once_refused)
    cache = MiniAppSessionCache()
    await cache.open(_Seller(), PEER)
    cache.checked = True

    ex = await run_exchange(
        seller_client=_Seller(),
        account_client=_AccountClient(),
        peer=PEER,
        buyer=BUYER_ROW,
        phone="5215512340051",
        dry_run=False,
        cache=cache,
    )

    assert ex.result.verdict is Verdict.SOLD, ex.result.reason
    assert ex.code_sent is True
    assert cache.opens == 2
    assert any("signing in again" in m["text"] for m in ex.transcript)
    # The exchange never closes the run's session; the run does.
    assert app.calls.count(("close", "")) == 1
    await cache.close()
    assert app.calls.count(("close", "")) == 2
