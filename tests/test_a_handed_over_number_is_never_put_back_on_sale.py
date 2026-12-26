"""A number the buyer may be holding is never put back on sale by itself.

Found by the 2026-11-11 review (`docs/REVIEW-2026-11-11.md`, **S1** and **S2**), in three places
that each answered the same question differently:

* **A conversation that ended properly.** `_offer_one` held the account only when a sign-out was
  owed — a receipt *and* a price *and* a window. Every other ending went back to `sellable`,
  including a reply nobody could read after the login code had already gone to the buyer. The
  next run reads who else is signed in and hands the number over anyway (**D83**), so a second
  buyer could be given a number the first one was signed in to.
* **A conversation cut short by a power cut.** A run's offer keeps the state `precheck` from
  the first message to the filing; only its stage moves. Start-up recovery read the state, saw
  `precheck`, and wrote *aborted, sellable* — which also takes the offer out of the
  one-offer-per-buyer count (**B6**).
* **A conversation that threw** was already right: `_offer_failed_mid_dialogue` asks *had the
  number gone over?* and holds the account when it had. That is the rule the other two now keep.

The dialogue here carries the login-code round trip, which the in-memory Telegram can answer:
the buyer asks for the code, the code is read from the account and sent, and only then does the
buyer answer. Everything runs against the in-memory Telegram and a scratch data directory.
"""

from __future__ import annotations

import contextlib
import json
import shutil
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from app.server.config import Settings
from app.server.domain.states import (
    HANDED_OVER_STAGES,
    Availability,
    Liveness,
    OfferStage,
    OfferState,
    SellerRole,
    Transport,
    Verdict,
)
from app.server.infra.db import utcnow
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
from app.server.infra.telegram import set_gateway
from app.server.infra.telegram.fake import FakeAccount, FakeGateway, FakeSellerSession
from app.server.infra.vault import Vault
from app.server.services import settlement
from app.server.services.selling import run_offers, seed_markers
from app.server.services.settlement import SettlementRefused, issue_confirm_token

SELLER = "8801600000000"
PHONE = "526862462272"
CODE = "12345"
BUYER = {
    "key": "tglion",
    "display_name": "TG-LioN | API",
    "bot_handle": "@TGLionAPI_bot",
    "peer_id": 7407502440,
}

#: TG-LioN asking for the login code, in its own words.
ASKS_FOR_THE_CODE = f"[\U0001f1f2\U0001f1fd]-Send Code +{PHONE}"

#: The operator's script with the login-code round trip in it: the number, the buyer's request
#: for the code, the code, and then whatever the buyer says about the account.
DIALOGUE = [
    {"step": "submit_account"},
    {"step": "await", "kind": "code_requested", "timeout_s": 5},
    {"step": "read_otp", "delay_s": 0},
    {"step": "await", "kind": "received", "timeout_s": 5},
    {"step": "sign_out_required"},
    {"step": "await_final", "timeout_s": 2},
    {"step": "classify"},
]


class _PowerCut(BaseException):
    """The process dying mid-conversation. Not an `Exception`, so nothing files the offer."""


# --------------------------------------------------------------------- the rig


@pytest.fixture
def env(monkeypatch):
    temp_dir = tempfile.mkdtemp(prefix="tgsell_handed_over_")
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
        "app.server.services.settlement",
        "app.server.services.verification",
        "app.server.infra.vault",
    ):
        monkeypatch.setattr(f"{module}.get_settings", lambda: settings)
    # Safe mode stays on, as it is in production (bugs.md §17).
    monkeypatch.setattr("app.server.services.app_settings.safe_mode", lambda: True)

    gateway = FakeGateway()
    set_gateway(gateway)
    secret_box.unlock(b"12345678901234567890123456789012")

    yield {"settings": settings, "vault": Vault(settings), "sf": session_factory, "gw": gateway}

    set_gateway(None)
    secret_box.lock()
    shutil.rmtree(temp_dir, ignore_errors=True)


def _seed(
    env,
    *,
    after_the_code: list[str],
    login_code: str | None = CODE,
    verification_seconds: int | None = 64800,
) -> str:
    """One sellable account, one connected seller, and TG-LioN with its real markers.

    The buyer answers the number by asking for the code, and answers the code with
    ``after_the_code``. ``login_code=None`` is an account whose code never arrives.
    """
    vault, sf, gw = env["vault"], env["sf"], env["gw"]
    (env["settings"].vault_dir / "sellers" / f"{SELLER}.session").write_bytes(b"seller")

    with sf() as session:
        exit_ = Proxy(kind="socks5", host="127.0.0.1", port=1080, health="ok")
        session.add(exit_)
        session.flush()
        folder = vault.account_dir(PHONE)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "account.session").write_bytes(b"the-auth-key-that-is-the-account")
        (folder / "sidecar.json").write_text(json.dumps({"phone": PHONE}), encoding="utf-8")
        session.add(
            Account(
                phone=PHONE,
                country_iso="MX",
                availability=Availability.SELLABLE,
                liveness=Liveness.ALIVE,
                proxy_id=exit_.id,
                last_verified_at=utcnow(),
                vault_path=str(folder),
                api_id=12345,
                api_hash_enc=secret_box.encrypt(
                    "test_api_hash_abc", table="accounts", column="api_hash", row=PHONE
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
        buyer = Buyer(
            key=BUYER["key"],
            display_name=BUYER["display_name"],
            bot_handle=BUYER["bot_handle"],
            peer_id=BUYER["peer_id"],
            active=True,
            live_runs_enabled=True,
            requires_sign_out=True,
            supports_automated_settlement=True,
            transport=Transport.BOT_CHAT,
            verification_seconds=verification_seconds,
            code_attempts=1,
            code_wait_seconds=1,
            dialogue=DIALOGUE,
        )
        session.add(buyer)
        session.flush()
        assert seed_markers(session, buyer) > 0
        token, _ = issue_confirm_token(session, buyer_key=BUYER["key"], phones=[PHONE])
        session.commit()

    chat = gw.add_chat(BUYER["peer_id"], handle=BUYER["bot_handle"])
    chat.replies = {PHONE: [ASKS_FOR_THE_CODE], CODE: list(after_the_code)}
    gw.accounts[PHONE] = FakeAccount(login_code=login_code)
    gw.set_seller(SELLER, authorized=True)
    return token


async def _run(token: str):
    return await run_offers(
        buyer_key=BUYER["key"],
        phones=[PHONE],
        dry_run=False,
        seller_phone=SELLER,
        actor="test",
        confirm_token=token,
    )


def _rows(session) -> tuple[Offer, Account]:
    offer = session.scalar(select(Offer).where(Offer.account_phone == PHONE))
    account = session.scalar(select(Account).where(Account.phone == PHONE))
    assert offer is not None and account is not None
    return offer, account


def _code_went_to_the_buyer(env) -> bool:
    return (BUYER["peer_id"], CODE) in env["gw"].sent


# ------------------------------------------------- a conversation that ended properly


@pytest.mark.parametrize(
    "after_the_code,window",
    [
        (["something no marker in this app has ever been taught to read"], 64800),
        ([], 64800),
        ([f"Account Received completed-[ \U0001f1f2\U0001f1fd ]\n• Number: +{PHONE}"], 64800),
        ([f"\U0001f389 Congrats +{PHONE} Add"], 64800),
        (
            [
                "Account Received completed-[ \U0001f1f2\U0001f1fd ]\n"
                f"• Number: +{PHONE}\n"
                "• Sell price: 0.45 USD ✓"
            ],
            None,
        ),
    ],
    ids=[
        "unreadable",
        "silence",
        "a_receipt_with_no_price",
        "sold_with_no_price",
        "a_receipt_with_no_window",
    ],
)
async def test_an_answer_that_settles_nothing_after_the_code_holds_the_account(
    env, after_the_code, window
):
    """The login code went over, and nothing that came back says where the account is.

    The buyer can be signed in. Nothing is signed out on such an answer — that door needs a
    receipt, a price and a window — but the number does not go back to stock either: it waits,
    held, for a person to read the buyer's chat.
    """
    token = _seed(env, after_the_code=after_the_code, verification_seconds=window)

    outcome = await _run(token)

    assert _code_went_to_the_buyer(env), "the test is about what happens after the code"
    assert outcome.offers[0].handover_ack is False
    assert env["gw"].logged_out == [], "nothing is signed out on an answer that settles nothing"
    with env["sf"]() as session:
        offer, account = _rows(session)
        assert account.availability is Availability.HELD
        assert BUYER["display_name"] in (account.held_reason or "")
        assert "login code" in (account.held_reason or "")
        assert offer.state is OfferState.NEEDS_ATTENTION
        assert offer.error_code == "handover.unconfirmed"
        assert offer.signed_out is False
        assert offer.handover_ack_at is None
        assert session.scalar(select(func.count(Sale.id))) == 0
    assert "login code" in outcome.offers[0].detail


async def test_a_held_number_is_not_offered_to_a_second_buyer(env):
    """The double sale itself: the first buyer may be signed in, and a second is offered it.

    One offer per buyer (**B6**) only ever stopped the *same* buyer. A run for another buyer
    took the number because it was `sellable`, read who else was signed in, and handed it over
    as it was (**D83**).
    """
    token = _seed(env, after_the_code=["nothing this app can read"])
    await _run(token)

    second = {"key": "tg_get2", "peer_id": 7727979280, "bot_handle": "@tg_get2_bot"}
    with env["sf"]() as session:
        buyer = Buyer(
            key=second["key"],
            display_name="TG GET",
            bot_handle=second["bot_handle"],
            peer_id=second["peer_id"],
            active=True,
            live_runs_enabled=True,
            requires_sign_out=True,
            supports_automated_settlement=True,
            transport=Transport.BOT_CHAT,
            verification_seconds=3600,
            code_attempts=1,
            code_wait_seconds=1,
            dialogue=DIALOGUE,
        )
        session.add(buyer)
        session.flush()
        assert seed_markers(session, buyer) > 0
        token, _ = issue_confirm_token(session, buyer_key=second["key"], phones=[PHONE])
        session.commit()
    chat = env["gw"].add_chat(second["peer_id"], handle=second["bot_handle"])
    chat.replies = {PHONE: [f"\U0001f1f2\U0001f1fd The code sent to number +{PHONE} /cancel"]}

    # A held number is no longer in the set the operator confirmed, so the run is refused at
    # its first step. What matters here is what the second buyer was sent, whichever door shut.
    with contextlib.suppress(SettlementRefused):
        await run_offers(
            buyer_key=second["key"],
            phones=[PHONE],
            dry_run=False,
            seller_phone=SELLER,
            actor="test",
            confirm_token=token,
        )

    reached_the_second_buyer = [text for peer, text in env["gw"].sent if peer == second["peer_id"]]
    assert reached_the_second_buyer == [], "a held number must not reach another buyer"


# ------------------------------------------------------- what must stay as it was


async def test_a_code_that_never_came_leaves_the_number_for_sale(env):
    """No code was sent, so the buyer cannot be signed in: the number is still ours to sell."""
    token = _seed(env, after_the_code=[], login_code=None)

    await _run(token)

    assert not _code_went_to_the_buyer(env)
    with env["sf"]() as session:
        offer, account = _rows(session)
        assert account.availability is Availability.SELLABLE
        assert offer.state is OfferState.SETTLED
        assert offer.error_code != "handover.unconfirmed"


@pytest.mark.parametrize(
    "refusal,verdict",
    [
        (f"❄️ Freeze +{PHONE} No Add", Verdict.REJECTED),
        ("\U0001f44e Number already exists", Verdict.DUPLICATE),
        ("[⚠️]-Send Password [two-step]", Verdict.NEEDS_2FA),
    ],
    ids=["refused", "duplicate", "needs_2fa"],
)
async def test_the_buyers_own_refusal_after_the_code_is_filed_as_the_buyer_said(
    env, refusal, verdict
):
    """A refusal is an answer. It is filed where that answer belongs, not held as unread."""
    token = _seed(env, after_the_code=[refusal])

    outcome = await _run(token)

    assert _code_went_to_the_buyer(env)
    assert outcome.offers[0].verdict is verdict
    with env["sf"]() as session:
        offer, account = _rows(session)
        assert offer.error_code != "handover.unconfirmed"
        assert "login code went to" not in (account.held_reason or "")


# --------------------------- a receipt for this number, then a line that names nobody

#: TG-LioN's receipt for this number, priced and with a window: the sign-out is owed on it.
RECEIPT = (
    "Account Received completed-[ \U0001f1f2\U0001f1fd ]\n"
    f"• Number: +{PHONE}\n"
    "• Sell price: 0.45 USD ✓\n"
    "• Country wait time: 18 hrs ✓"
)


@pytest.mark.parametrize(
    "late_line,verdict",
    [
        ("\U0001f44e Number already exists", Verdict.DUPLICATE),
        ("This country is full", Verdict.COUNTRY_FULL),
        ("[⚠️]-Send Password [two-step]", Verdict.NEEDS_2FA),
    ],
    ids=["duplicate", "country_full", "needs_2fa"],
)
async def test_a_line_naming_nobody_after_this_numbers_receipt_holds_it(env, late_line, verdict):
    """The code went, the buyer sent its receipt for this number, and then a line that names
    no number at all.

    Which number it is about the line does not say, and the bots post per-number lines out
    of order. The receipt does say: the buyer has this one. Filed on the late line, the
    number went back to stock or to the Duplicate tab, one *Release* from a second buyer. It
    waits for a person instead (**D98**, amended 2026-11-18), and nothing is signed out on
    it: the door does not open on a refusal.
    """
    token = _seed(env, after_the_code=[RECEIPT, late_line])

    outcome = await _run(token)

    assert _code_went_to_the_buyer(env)
    assert outcome.offers[0].verdict is verdict
    assert env["gw"].logged_out == []
    with env["sf"]() as session:
        offer, account = _rows(session)
        assert account.availability is Availability.HELD, account.availability
        assert offer.state is OfferState.NEEDS_ATTENTION
        assert offer.error_code == "handover.unconfirmed"
        assert "receipt" in (account.held_reason or "")
        assert session.scalar(select(func.count(Sale.id))) == 0


async def test_this_numbers_own_refusal_after_its_receipt_is_still_the_buyers_word(env):
    """The same order with a refusal that names this number: that is the buyer's word about
    this one, and it is filed as said — set aside, never held as unread (**D62**)."""
    token = _seed(env, after_the_code=[RECEIPT, f"❄️ Freeze +{PHONE} No Add"])

    outcome = await _run(token)

    assert outcome.offers[0].verdict is Verdict.REJECTED
    with env["sf"]() as session:
        offer, account = _rows(session)
        assert offer.error_code != "handover.unconfirmed"
        assert account.availability is not Availability.HELD


# --------------------------------------------- a login code from before this number went


async def test_a_login_code_from_before_this_number_went_over_is_not_handed_over(env):
    """A code is sitting in the account's chat, 200 seconds old, when this buyer asks.

    It is not this sale's: the number went over a moment ago, and the buyer's sign-in is what
    makes Telegram send this sale's code. It is the code of an earlier sign-in — a previous
    buyer, a sale by hand, Account Lab — inside the five minutes the chat read allowed. Sent,
    it is a dead code to this buyer, and the one-code rule then keeps the real one back: the
    offer is spent (**B6**) and the number held as unconfirmed for nothing (2026-11-18).
    """
    token = _seed(env, after_the_code=[])
    env["gw"].accounts[PHONE] = FakeAccount(
        login_code=None, recent_login_code="99999", recent_login_code_age_s=200
    )

    await _run(token)

    assert (BUYER["peer_id"], "99999") not in env["gw"].sent


async def test_a_login_code_that_came_after_this_number_went_over_is_still_sent(env):
    """The ordinary case: the code arrived after the number, and it is in the chat first."""
    token = _seed(env, after_the_code=[])
    env["gw"].accounts[PHONE] = FakeAccount(
        login_code=None, recent_login_code=CODE, recent_login_code_age_s=3
    )

    await _run(token)

    assert _code_went_to_the_buyer(env)


# ------------------------------------- the buyer says it is down, after the number went

#: TG GET's own sentence, 2026-09-10 (**D70**).
MAINTENANCE = "-The bot is under maintenance, please be patient.."


async def test_a_maintenance_line_after_the_code_holds_the_number_and_stops_the_run(env):
    """The code went, and then the buyer said it is under maintenance.

    The run stops on it, as **D70** says: the next number would be answered the same way. But
    this number is not *nothing was sent*. The buyer was handed the number and its login code
    and can be signed in, so it waits for a person (**D98**) — it used to be filed as a
    pre-flight stop, aborted, and put straight back on sale.
    """
    token = _seed(env, after_the_code=[MAINTENANCE])

    outcome = await _run(token)

    assert _code_went_to_the_buyer(env)
    assert outcome.stop_reason == "buyer_unavailable"
    assert env["gw"].logged_out == []
    with env["sf"]() as session:
        offer, account = _rows(session)
        assert account.availability is Availability.HELD
        assert offer.state is OfferState.NEEDS_ATTENTION
        assert offer.error_code == "handover.unconfirmed"
        transcript = session.scalar(select(Transcript).where(Transcript.offer_id == offer.id))
        lines = " ".join(str(line.get("text")) for line in transcript.messages)
    assert "the number was not sent" not in lines


async def test_a_maintenance_line_after_the_number_is_filed_as_the_buyer_answered_it(env):
    """The number went, the code did not, and the buyer said it is under maintenance.

    Nothing can be signed in without the code, so the number stays for sale (**D98**). But the
    buyer was shown it: the offer stands as it answered (**D70**, amended 2026-11-11, *after the
    number*), rather than an aborted row that says nothing was sent.
    """
    token = _seed(env, after_the_code=[])
    env["gw"].chat(BUYER["peer_id"]).replies = {PHONE: [MAINTENANCE]}

    outcome = await _run(token)

    assert not _code_went_to_the_buyer(env)
    assert outcome.stop_reason == "buyer_unavailable"
    with env["sf"]() as session:
        offer, account = _rows(session)
        assert offer.state is not OfferState.ABORTED, offer.error_detail
        assert account.availability is Availability.SELLABLE
        transcript = session.scalar(select(Transcript).where(Transcript.offer_id == offer.id))
        lines = " ".join(str(line.get("text")) for line in transcript.messages)
    assert "the number was not sent" not in lines


#: SuperReceiver's answer to `/start`, 2026-12-26, to an account that is not in its channel.
JOIN_FIRST = (
    "🖐 Hello Dear\n\n⚠️ You must joined this channels below to using this bot , Thank you! (:"
)


@pytest.mark.parametrize(
    ("line", "why"), [(MAINTENANCE, "under maintenance"), (JOIN_FIRST, "join its channel")]
)
async def test_a_buyer_that_takes_nothing_is_sent_no_number(env, line, why):
    """What **D70** was written for, kept: the buyer says it is down in answer to the opener.

    The number never leaves; the offer is aborted, out of **B6**'s count, and back in stock;
    the run stops on this first one. A bot that wants its channel joined first is the same: its
    line read as nothing at all until 2026-12-26, and the number was sent after it.
    """
    token = _seed(env, after_the_code=[])
    with env["sf"]() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == BUYER["key"]))
        buyer.dialogue = [
            {"step": "send", "text": "/sell"},
            {"step": "await", "kind": "prompt", "timeout_s": 5},
            *DIALOGUE,
        ]
        session.commit()
    env["gw"].chat(BUYER["peer_id"]).replies = {"/sell": [line]}

    outcome = await _run(token)

    assert outcome.stop_reason == "buyer_unavailable"
    assert [text for _peer, text in env["gw"].sent] == ["/sell"], "the number never left"
    with env["sf"]() as session:
        offer, account = _rows(session)
        assert offer.state is OfferState.ABORTED
        assert why in offer.error_detail, "and the row says which of the two it was"
        assert account.availability is Availability.SELLABLE


# ------------------------------------------------- a conversation cut short by a crash


def _cut_the_power(monkeypatch, env, *, once) -> None:
    """Kill the run inside the buyer's chat, the first time ``once(gateway)`` is true."""
    real = FakeSellerSession.await_reply

    async def await_reply(self, peer, after_id, timeout_s):
        if once(env["gw"]):
            raise _PowerCut
        return await real(self, peer, after_id, timeout_s)

    monkeypatch.setattr(FakeSellerSession, "await_reply", await_reply)


async def test_a_power_cut_after_the_code_holds_the_account_at_the_next_start(env, monkeypatch):
    """The process dies while waiting for the receipt. The buyer has the code."""
    token = _seed(env, after_the_code=["never read: the power went first"])
    _cut_the_power(monkeypatch, env, once=lambda gw: (BUYER["peer_id"], CODE) in gw.sent)

    with pytest.raises(_PowerCut):
        await _run(token)

    # What a dead process leaves behind: the offer still `precheck`, its stage past the code.
    with env["sf"]() as session:
        offer, account = _rows(session)
        assert offer.state is OfferState.PRECHECK
        assert offer.stage in HANDED_OVER_STAGES
        assert account.availability is Availability.OFFERED

    found = settlement.recover()

    with env["sf"]() as session:
        offer, account = _rows(session)
        assert offer.state is OfferState.NEEDS_ATTENTION
        assert offer.error_code == "run.interrupted_after_handover"
        assert account.availability is Availability.HELD
        assert BUYER["display_name"] in (account.held_reason or "")
        assert offer.id in found["needs_attention"]
        assert offer.id not in found["aborted"]


async def test_a_power_cut_after_the_number_went_out_holds_the_account_too(env, monkeypatch):
    """The number is with the buyer and the code may or may not be: a person has to look.

    A conversation that was cut short cannot say how far it got in the moment it died, so the
    question is the one a thrown conversation is already asked — *had the number gone over?*
    """
    token = _seed(env, after_the_code=[])
    _cut_the_power(monkeypatch, env, once=lambda gw: (BUYER["peer_id"], f"+{PHONE}") in gw.sent)

    with pytest.raises(_PowerCut):
        await _run(token)

    with env["sf"]() as session:
        offer, account = _rows(session)
        assert offer.state is OfferState.PRECHECK
        assert offer.stage is OfferStage.AWAITING_OTP_REQUEST
        assert account.availability is Availability.OFFERED

    found = settlement.recover()

    with env["sf"]() as session:
        offer, account = _rows(session)
        assert offer.state is OfferState.NEEDS_ATTENTION
        assert offer.error_code == "run.interrupted_after_handover"
        assert account.availability is Availability.HELD
        assert offer.id in found["needs_attention"]


async def test_a_power_cut_before_the_number_went_out_gives_it_back(env, monkeypatch):
    """Nothing reached the buyer, so nothing is held: the number is offered again later."""
    token = _seed(env, after_the_code=[])
    real = FakeSellerSession.send

    async def send(self, peer, text):
        raise _PowerCut

    monkeypatch.setattr(FakeSellerSession, "send", send)
    with pytest.raises(_PowerCut):
        await _run(token)
    monkeypatch.setattr(FakeSellerSession, "send", real)

    with env["sf"]() as session:
        offer, account = _rows(session)
        assert offer.state is OfferState.PRECHECK
        assert account.availability is Availability.OFFERED

    found = settlement.recover()

    with env["sf"]() as session:
        offer, account = _rows(session)
        assert offer.state is OfferState.ABORTED
        assert offer.error_code == "run.interrupted"
        assert account.availability is Availability.SELLABLE
        assert offer.id in found["aborted"]
