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

import contextlib
import json
import shutil
import tempfile
from dataclasses import replace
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
from app.server.infra.miniapp import MiniAppAuthError, MiniAppError, set_miniapp
from app.server.infra.miniapp.fake import FakeMiniApp, FakeMiniAppGateway, FakeMiniAppSession
from app.server.infra.miniapp.gateway import Channel, Membership, Permissions, SellSession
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
from app.server.infra.telegram.fake import FakeAccount, FakeAccountSession, FakeGateway
from app.server.infra.vault import Vault
from app.server.services import settlement
from app.server.services.miniapp_selling import MiniAppSessionCache, run_exchange
from app.server.services.selling import run_offers, seed_markers
from app.server.services.settlement import SettlementRefused, issue_confirm_token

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


# ------------------------------------------------------- an exchange that threw
#
# `run_exchange` returns a verdict for everything the buyer's app can answer. What it cannot
# answer for is a call that dies under it: the HTTP client, the account's own connection while
# the login code is read, a request for a fresh code. Those leave `run_exchange` as an
# exception, and the caller used to build a *fresh* exchange to file — one that had submitted
# nothing — so the number went back to stock and the conversation was wiped from the row
# (review **S1**, 2026-11-11, the last path).


class _PowerCut(BaseException):
    """The process dying mid-exchange. Not an `Exception`, so nothing files the offer."""


def _the_sign_in_call_breaks(env, monkeypatch) -> None:
    """The call that carries the login code dies in the client, not in the buyer's answer."""

    async def sign_in(self, session_uuid, *, phone_code, password, idempotency_key):
        self._record("sign_in", session_uuid, idempotency_key[:8])
        raise RuntimeError("Cannot send a request, as the client has been closed.")

    monkeypatch.setattr(FakeMiniAppSession, "sign_in", sign_in)


def _a_fresh_code_cannot_be_asked_for(env, monkeypatch) -> None:
    """The buyer refuses the first code as expired, and asking for another one times out."""
    env["app"].sign_in_error = "phone_code_expired"

    async def resend_code(self, session_uuid, *, idempotency_key):
        self._record("resend_code", session_uuid, idempotency_key[:8])
        raise MiniAppError("The buyer's app did not answer: timed out")

    monkeypatch.setattr(FakeMiniAppSession, "resend_code", resend_code)


def _offer_and_transcript(session, phone: str) -> tuple[Offer, list[dict]]:
    offer = session.scalar(select(Offer).where(Offer.account_phone == phone))
    assert offer is not None
    transcript = session.scalar(select(Transcript).where(Transcript.offer_id == offer.id))
    return offer, list(transcript.messages) if transcript is not None else []


def _the_number_is_in_what_we_sent(messages: list[dict], phone: str) -> bool:
    return any(
        phone in "".join(ch for ch in str(m.get("text") or "") if ch.isdigit())
        for m in messages
        if m.get("direction") == "out"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "breaks",
    [_the_sign_in_call_breaks, _a_fresh_code_cannot_be_asked_for],
    ids=["the_sign_in_call_broke", "a_fresh_code_could_not_be_asked_for"],
)
async def test_an_exchange_that_throws_after_the_code_holds_the_number(env, monkeypatch, breaks):
    """The login code went to the buyer's app, and the exchange then died under the run.

    The buyer can be signed in. The offer waits for a person and the account is held — the
    question a thrown chat conversation is already asked — and the row keeps what the exchange
    said, because that is what the person reads before deciding.
    """
    phone = "5215512340061"
    token = _seed(env, [phone])
    breaks(env, monkeypatch)

    outcome = await _run(env, token, [phone])

    verbs = [verb for verb, _ in env["app"].sell_calls]
    assert "sign_in" in verbs, "the test is about what happens after the code"
    assert outcome.offers[0].verdict is Verdict.FAILED
    assert outcome.offers[0].error is True
    assert env["gw"].logged_out == [], "nothing is signed out on an exchange that broke"
    with env["sf"]() as session:
        account = _account(session, phone)
        assert account.availability is Availability.HELD
        assert BUYER["display_name"] in (account.held_reason or "")
        assert "after the number was sent" in (account.held_reason or "")
        offer, messages = _offer_and_transcript(session, phone)
        assert offer.state is OfferState.NEEDS_ATTENTION
        assert offer.error_code == "run.offer_error"
        assert offer.signed_out is False
        assert _the_number_is_in_what_we_sent(messages, phone), "the exchange's own record"
        assert messages[-1]["text"].startswith("run failed:")
        assert session.scalar(select(Sale)) is None


@pytest.mark.asyncio
async def test_an_exchange_that_throws_after_the_number_holds_it_too(env, monkeypatch):
    """The number is with the buyer's app, and the read of the login code threw.

    The account's own connection can drop while the code is read: its exit, or a session
    Telegram has just revoked. The run cannot say what the buyer's app did with the number in
    the meantime, so a person looks — the rule the chat path keeps for a conversation that
    threw once the number had gone out.
    """
    phone = "5215512340071"
    token = _seed(env, [phone])

    async def recent_login_code(self, max_age_s):
        raise ConnectionError("the exit dropped the connection")

    monkeypatch.setattr(FakeAccountSession, "recent_login_code", recent_login_code)

    outcome = await _run(env, token, [phone])

    verbs = [verb for verb, _ in env["app"].sell_calls]
    assert verbs == ["send_code"], "the number went over, the code did not"
    assert outcome.offers[0].verdict is Verdict.FAILED
    assert env["gw"].logged_out == []
    with env["sf"]() as session:
        account = _account(session, phone)
        assert account.availability is Availability.HELD
        assert BUYER["display_name"] in (account.held_reason or "")
        offer, messages = _offer_and_transcript(session, phone)
        assert offer.state is OfferState.NEEDS_ATTENTION
        assert offer.error_code == "run.offer_error"
        assert _the_number_is_in_what_we_sent(messages, phone)
        assert session.scalar(select(Sale)) is None


@pytest.mark.asyncio
async def test_an_exchange_that_throws_before_the_number_gives_it_back(env, monkeypatch):
    """Nothing reached the buyer's app, so nothing is held: the number is still ours to sell."""
    phone = "5215512340081"
    token = _seed(env, [phone])

    async def membership(self):
        raise MiniAppError("The buyer's app did not answer: timed out")

    monkeypatch.setattr(FakeMiniAppSession, "membership", membership)

    outcome = await _run(env, token, [phone])

    assert env["app"].sell_calls == [], "the number never left"
    assert outcome.offers[0].verdict is Verdict.FAILED
    with env["sf"]() as session:
        account = _account(session, phone)
        assert account.availability is Availability.SELLABLE
        assert not account.held_reason
        offer, messages = _offer_and_transcript(session, phone)
        assert offer.state is OfferState.ABORTED
        assert offer.error_code == "run.offer_error"
        assert not _the_number_is_in_what_we_sent(messages, phone)


@pytest.mark.asyncio
async def test_a_number_held_after_a_broken_exchange_reaches_no_other_buyer(env, monkeypatch):
    """What the operator loses: the first buyer may be signed in, and a second is sent the number.

    One offer per buyer (**B6**) only ever stopped the *same* buyer. Back in stock, the number
    is taken by the next run for anybody else, which hands it over as it is (**D83**).
    """
    phone = "5215512340091"
    token = _seed(env, [phone])
    _the_sign_in_call_breaks(env, monkeypatch)
    await _run(env, token, [phone])

    second = {"key": "tglion", "peer_id": 7407502440, "bot_handle": "@TGLionAPI_bot"}
    with env["sf"]() as session:
        buyer = Buyer(
            key=second["key"],
            display_name="TG-LioN | API",
            bot_handle=second["bot_handle"],
            peer_id=second["peer_id"],
            active=True,
            live_runs_enabled=True,
            requires_sign_out=True,
            supports_automated_settlement=True,
            transport=Transport.BOT_CHAT,
            verification_seconds=64800,
            code_attempts=1,
            code_wait_seconds=1,
            dialogue=[
                {"step": "submit_account"},
                {"step": "await", "kind": "code_requested", "timeout_s": 5},
                {"step": "read_otp", "delay_s": 0},
                {"step": "await", "kind": "received", "timeout_s": 5},
                {"step": "sign_out_required"},
                {"step": "await_final", "timeout_s": 2},
                {"step": "classify"},
            ],
        )
        session.add(buyer)
        session.flush()
        assert seed_markers(session, buyer) > 0
        token, _ = issue_confirm_token(session, buyer_key=second["key"], phones=[phone])
        session.commit()
    chat = env["gw"].add_chat(second["peer_id"], handle=second["bot_handle"])
    chat.replies = {phone: [f"[\U0001f1f2\U0001f1fd]-Send Code +{phone}"]}

    # A held number is no longer in the set the operator confirmed, so the run is refused at
    # its first step. What matters here is what the second buyer was sent, whichever door shut.
    with contextlib.suppress(SettlementRefused):
        await run_offers(
            buyer_key=second["key"],
            phones=[phone],
            dry_run=False,
            seller_phone=SELLER,
            actor="test",
            confirm_token=token,
        )

    reached_the_second_buyer = [text for peer, text in env["gw"].sent if peer == second["peer_id"]]
    assert reached_the_second_buyer == [], "a held number must not reach another buyer"


def _cut_the_power(monkeypatch, call: str) -> None:
    """Kill the run inside one call to the buyer's app."""

    async def dies(self, *args, **kwargs):
        raise _PowerCut

    monkeypatch.setattr(FakeMiniAppSession, call, dies)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "call", ["send_code", "sign_in"], ids=["as_the_number_went", "as_the_code_went"]
)
async def test_a_power_cut_while_the_buyers_app_has_the_number_holds_it_at_the_next_start(
    env, monkeypatch, call
):
    """The process dies inside the exchange. Start-up recovery reads what the run wrote as it went.

    A mini-app exchange never reaches a handed-over *stage* before its last call returns, so
    what recovery has to go on is the conversation: the line that says the number was
    submitted, written before the call that carries it.
    """
    phone = "5215512340101"
    token = _seed(env, [phone])
    _cut_the_power(monkeypatch, call)

    with pytest.raises(_PowerCut):
        await _run(env, token, [phone])

    # What a dead process leaves behind: the offer still `precheck`, the account `offered`.
    with env["sf"]() as session:
        offer, messages = _offer_and_transcript(session, phone)
        assert offer.state is OfferState.PRECHECK
        assert _the_number_is_in_what_we_sent(messages, phone)
        assert _account(session, phone).availability is Availability.OFFERED

    found = settlement.recover()

    with env["sf"]() as session:
        offer, _ = _offer_and_transcript(session, phone)
        account = _account(session, phone)
        assert offer.state is OfferState.NEEDS_ATTENTION
        assert offer.error_code == "run.interrupted_after_handover"
        assert account.availability is Availability.HELD
        assert BUYER["display_name"] in (account.held_reason or "")
        assert offer.id in found["needs_attention"]
        assert offer.id not in found["aborted"]


@pytest.mark.asyncio
async def test_a_power_cut_before_the_number_reaches_the_buyers_app_gives_it_back(env, monkeypatch):
    """Nothing was submitted, so nothing is held: the number is offered again later."""
    phone = "5215512340111"
    token = _seed(env, [phone])
    _cut_the_power(monkeypatch, "membership")

    with pytest.raises(_PowerCut):
        await _run(env, token, [phone])

    with env["sf"]() as session:
        offer, messages = _offer_and_transcript(session, phone)
        assert offer.state is OfferState.PRECHECK
        assert not _the_number_is_in_what_we_sent(messages, phone)
        assert _account(session, phone).availability is Availability.OFFERED

    found = settlement.recover()

    with env["sf"]() as session:
        offer, _ = _offer_and_transcript(session, phone)
        assert offer.state is OfferState.ABORTED
        assert offer.error_code == "run.interrupted"
        assert _account(session, phone).availability is Availability.SELLABLE
        assert offer.id in found["aborted"]


# ------------------------------------- an answer about the seller, not the number
#
# The buyer's app can refuse the *seller*: it has not joined the buyer's channel, it may not
# add accounts, or the app is throttling it. Every number in the selection would be answered
# the same way, so the run stops on the first one — the rule a chat buyer under maintenance
# already gets (**D70**). `run_exchange` has always raised the flag for these answers, and
# nothing read it unless the exchange had also failed (review **S6**, 2026-11-11).


def _not_a_member(env) -> None:
    env["app"].membership = Membership(
        is_member=False,
        channels=(Channel(channel_id=3962208686, url="t.me/+x", is_member=False, title="News"),),
    )


def _may_not_add_accounts(env) -> None:
    env["app"].account = replace(env["app"].account, permissions=Permissions(add_account=False))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "refuses,says",
    [(_not_a_member, "wants you to join"), (_may_not_add_accounts, "permission to add accounts")],
    ids=["not_a_member", "may_not_add_accounts"],
)
async def test_a_seller_the_buyers_app_will_not_sell_for_stops_the_run_before_any_number(
    env, refuses, says
):
    """Nothing is sent, nothing is spent, and the run stops on the first number."""
    phones = ["5215512340121", "5215512340122", "5215512340123"]
    token = _seed(env, phones)
    refuses(env)

    outcome = await _run(env, token, phones)

    assert env["app"].sell_calls == [], "no number went to the buyer's app"
    assert outcome.stop_reason == "buyer_unavailable"
    assert len(outcome.offers) == 1, "the run stopped on the first number"
    assert outcome.offers[0].buyer_unavailable is True
    assert says in outcome.offers[0].detail
    with env["sf"]() as session:
        assert [o.account_phone for o in session.scalars(select(Offer))] == [phones[0]]
        offer, messages = _offer_and_transcript(session, phones[0])
        # Aborted, the way a failed pre-flight is: not an offer this buyer has seen (**B6**).
        assert offer.state is OfferState.ABORTED
        assert says in (offer.error_detail or "")
        assert any(says in m["text"] for m in messages), "the buyer's sentence is on the row"
        for phone in phones:
            account = _account(session, phone)
            assert account.availability is Availability.SELLABLE
            assert not account.held_reason
        assert session.scalar(select(Sale)) is None


@pytest.mark.asyncio
async def test_numbers_the_buyers_app_never_saw_can_still_be_sold_to_it(env):
    """What the operator loses otherwise: the whole selection, at this buyer, for nothing.

    Filed `settled`, an offer counts as *already offered to this buyer* (**B6**). Three numbers
    that never left were each written down that way, so the run after the seller had joined
    the channel skipped all three.
    """
    phones = ["5215512340131", "5215512340132", "5215512340133"]
    token = _seed(env, phones)
    joined = env["app"].membership
    _not_a_member(env)
    await _run(env, token, phones)

    env["app"].membership = joined
    with env["sf"]() as session:
        token, _ = issue_confirm_token(session, buyer_key=BUYER["key"], phones=phones)
        session.commit()
    # Numbers already offered to this buyer are not in the set a run may be confirmed for, so
    # the second run is refused at its first step. What matters is what was sold.
    with contextlib.suppress(SettlementRefused):
        await _run(env, token, phones)

    with env["sf"]() as session:
        sold = session.scalars(select(Sale.account_phone).order_by(Sale.account_phone)).all()
    assert sold == phones, "the numbers never left, so this buyer can still be offered them"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "where", ["send_code", "sign_in"], ids=["as_the_number_goes", "as_the_code_goes"]
)
async def test_a_throttled_seller_stops_the_run_at_the_number_that_met_it(env, where):
    """`submit_throttled` is the app's answer to the seller. The next number would get it too.

    The number that met it did go over, so its offer stands as the buyer answered it. What
    stops is the run: no second number is submitted into the same answer.
    """
    phones = ["5215512340141", "5215512340142", "5215512340143"]
    token = _seed(env, phones)
    setattr(env["app"], f"{where}_error", "submit_throttled")

    outcome = await _run(env, token, phones)

    verbs = [verb for verb, _ in env["app"].sell_calls]
    assert verbs.count("send_code") == 1, "one number met the throttle, and no other was sent"
    assert outcome.stop_reason == "buyer_unavailable"
    assert len(outcome.offers) == 1
    assert outcome.offers[0].verdict is Verdict.FAILED
    assert outcome.offers[0].buyer_unavailable is True
    assert "submit_throttled" in outcome.offers[0].detail
    with env["sf"]() as session:
        assert [o.account_phone for o in session.scalars(select(Offer))] == [phones[0]]
        offer, _ = _offer_and_transcript(session, phones[0])
        assert offer.verdict is Verdict.FAILED
        assert offer.state is OfferState.SETTLED
        for phone in phones:
            assert _account(session, phone).availability is Availability.SELLABLE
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


# ------------------------------------------------------------- a run that was stopped (S4)


def _stop_the_run(env, *, emergency: bool) -> None:
    from app.server.infra.models import SellRun
    from app.server.services import selling

    with env["sf"]() as session:
        run = session.scalar(select(SellRun))
        selling.request_stop(session, run.id, actor="operator", emergency=emergency)
        session.commit()


@pytest.mark.asyncio
@pytest.mark.parametrize("emergency", [True, False], ids=["emergency_stop", "stop"])
async def test_a_stop_before_the_number_goes_to_the_buyers_app_sends_nothing(
    env, monkeypatch, emergency
):
    """Review **S4**, the mini-app half: the stop was asked about before the login code was
    read and nowhere else, so a number whose own connection was being opened when the
    operator pressed the button was still submitted to the buyer's app."""
    from app.server.services import verification

    phone = "5215512340001"
    token = _seed(env, [phone])
    real = verification.open_account

    async def open_account(credential, **kwargs):
        _stop_the_run(env, emergency=emergency)
        return await real(credential, **kwargs)

    monkeypatch.setattr(verification, "open_account", open_account)

    await _run(env, token, [phone])

    assert [verb for verb, _ in env["app"].sell_calls] == [], "the number went to the buyer's app"
    with env["sf"]() as session:
        offer, _ = _offer_and_transcript(session, phone)
        assert offer.state is OfferState.ABORTED
        assert offer.verdict is Verdict.STOPPED
        assert _account(session, phone).availability is Availability.SELLABLE


def _stopped_while_the_code_is_read(env, monkeypatch, phone: str, *, emergency: bool) -> None:
    """The operator presses a stop while the run is listening for the code: the number is
    already with the buyer's app."""
    real = FakeAccountSession.recent_login_code

    async def recent_login_code(self, max_age_s):
        _stop_the_run(env, emergency=emergency)
        return await real(self, max_age_s)

    monkeypatch.setattr(FakeAccountSession, "recent_login_code", recent_login_code)
    env["gw"].accounts[phone].recent_login_code = "12345"


@pytest.mark.asyncio
async def test_an_emergency_stop_while_the_code_is_read_keeps_the_code_back(env, monkeypatch):
    """The stop was asked about *before* the read, and the read is up to forty seconds a try.
    One that landed during it was not seen, and the code went to the buyer's app. Since
    **D130** that is the emergency stop's alone: it cancels inside an offer."""
    phone = "5215512340001"
    token = _seed(env, [phone])
    _stopped_while_the_code_is_read(env, monkeypatch, phone, emergency=True)

    await _run(env, token, [phone])

    verbs = [verb for verb, _ in env["app"].sell_calls]
    assert verbs == ["send_code"], f"the login code went to the buyer's app: {verbs}"
    with env["sf"]() as session:
        _, messages = _offer_and_transcript(session, phone)
    assert any("not sent" in str(line.get("text", "")) for line in messages)


@pytest.mark.asyncio
async def test_an_ordinary_stop_while_the_code_is_read_lets_the_account_finish(env, monkeypatch):
    """**D130**, the mini-app half: once the number is with the buyer's app, an ordinary stop
    lets the account finish — the code goes — and the run stops after it."""
    phone = "5215512340001"
    token = _seed(env, [phone])
    _stopped_while_the_code_is_read(env, monkeypatch, phone, emergency=False)

    await _run(env, token, [phone])

    verbs = [verb for verb, _ in env["app"].sell_calls]
    assert verbs[:2] == ["send_code", "sign_in"], f"the login code was held back: {verbs}"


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
