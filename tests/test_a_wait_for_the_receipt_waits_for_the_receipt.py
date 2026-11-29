"""The wait for the buyer's receipt waits for the receipt.

Found by the 2026-11-18 read of the conversation and the money (`bugs.md`, 2026-11-18).

A buyer's script waits twice once the number has gone: for the buyer to **ask for the login
code** (`await kind=code_requested`), and — after the code has been read and sent — for the
buyer to say **it has the account** (`await kind=received`, 120 s for TG GET, 180 s for
TG-LioN). Both are *patient*: they listen past the bot's small talk, in five-second slices,
until the answer comes.

Their exit test was one shared flag, `buyer_acknowledged`. The code request sets it — it has
to, the code is read on its strength — so by the time the second wait began its own exit test
was already true, and it ended after its first slice: at most five seconds, receipt or not. What
the real `await_reply` hands back when a slice runs out is the chat as it stands, so the
code-request bubble was read a second time, written on the transcript again, and the live stage
went back from *code sent* to *the buyer asked for the code*. The receipt then had only
`await_final`, which ends on the first message of any kind.

The in-memory Telegram drains its script at once and has no clock, so nothing in the suite saw
time pass. The seller here keeps time the way Telegram does: a line scripted to come late is
not in hand before then, and a listen that hears nothing new answers with what the chat already
holds. Everything runs against the in-memory Telegram and a scratch data directory.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import sessionmaker

from app.server.config import Settings
from app.server.domain.states import (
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
from app.server.infra.telegram import Message, set_gateway
from app.server.infra.telegram.fake import FakeAccount, FakeGateway, FakeSellerSession
from app.server.infra.vault import Vault
from app.server.services import selling
from app.server.services.selling import run_offers, seed_markers
from app.server.services.settlement import issue_confirm_token

SELLER = "8801600000000"
PHONE = "526862462272"
CODE = "12345"

TGLION = {
    "key": "tglion",
    "display_name": "TG-LioN | API",
    "bot_handle": "@TGLionAPI_bot",
    "peer_id": 7407502440,
    "asks": f"[\U0001f1f2\U0001f1fd]-Send Code +{PHONE}",
    "verification_seconds": 64800,
}
TG_GET = {
    "key": "tg_get2",
    "display_name": "TG GET",
    "bot_handle": "@tg_get2_bot",
    "peer_id": 7727979280,
    "asks": f"\U0001f1f2\U0001f1fd The code sent to number +{PHONE} /cancel",
    "verification_seconds": 3600,
}

RECEIPT = (
    "Account Received completed-[ \U0001f1f2\U0001f1fd ]\n"
    f"• Number: +{PHONE}\n"
    "• Sell price: 0.45 USD ✓\n"
    "• Country wait time: 18 hrs ✓"
)

#: How long the script gives the buyer to say it has the account.
RECEIPT_WAIT = 60


def _dialogue(receipt_wait: int = RECEIPT_WAIT) -> list[dict]:
    """The operator's script with the login-code round trip in it."""
    return [
        {"step": "submit_account"},
        {"step": "await", "kind": "code_requested", "timeout_s": 5},
        {"step": "read_otp", "delay_s": 0},
        {"step": "await", "kind": "received", "timeout_s": receipt_wait},
        {"step": "sign_out_required"},
        {"step": "await_final", "timeout_s": 2},
        {"step": "classify"},
    ]


# --------------------------------------------------------------------- the rig


@pytest.fixture
def env(monkeypatch):
    temp_dir = tempfile.mkdtemp(prefix="tgsell_receipt_wait_")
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
    buyer: dict = TGLION,
    login_code: str | None = CODE,
    receipt_wait: int = RECEIPT_WAIT,
) -> str:
    """One sellable account, one connected seller, and a buyer with the markers it ships with.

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
        row = Buyer(
            key=buyer["key"],
            display_name=buyer["display_name"],
            bot_handle=buyer["bot_handle"],
            peer_id=buyer["peer_id"],
            active=True,
            live_runs_enabled=True,
            requires_sign_out=True,
            supports_automated_settlement=True,
            transport=Transport.BOT_CHAT,
            verification_seconds=buyer["verification_seconds"],
            code_attempts=1,
            code_wait_seconds=1,
            dialogue=_dialogue(receipt_wait),
        )
        session.add(row)
        session.flush()
        assert seed_markers(session, row) > 0
        token, _ = issue_confirm_token(session, buyer_key=buyer["key"], phones=[PHONE])
        session.commit()

    chat = gw.add_chat(buyer["peer_id"], handle=buyer["bot_handle"])
    chat.replies = {PHONE: [buyer["asks"]], CODE: list(after_the_code)}
    gw.accounts[PHONE] = FakeAccount(login_code=login_code)
    gw.set_seller(SELLER, authorized=True)
    return token


def _keep_time(monkeypatch, late: dict[str, int] | None = None) -> list[int]:
    """Make the in-memory seller keep time the way Telegram does.

    ``late`` is how many seconds of listening pass before a scripted line arrives; a line not
    named arrives at once. A listen that hears nothing new in its time answers with what the
    chat already holds from the number on — the history fallback of the real `await_reply`,
    and the reason one bubble could be read twice.

    Returns the list every listen writes its length to, in the order they were asked.
    """
    late = dict(late or {})
    waiting: list[list] = []
    asked: list[int] = []

    async def await_reply(self, peer, after_id, timeout_s, *, quiet_s=None):
        asked.append(timeout_s)
        chat = self._gateway.chat(peer.peer_id)
        for text in self._gateway.pending.pop(peer.peer_id, []) + chat.unprompted:
            waiting.append([late.get(text, 0), text])
        chat.unprompted = []
        in_time = [line for line in waiting if line[0] <= 0]
        if not in_time:
            for line in waiting:
                line[0] -= timeout_s
            return [m for m in chat.history if m.id >= after_id and not m.outgoing]
        out = []
        for line in in_time:
            waiting.remove(line)
            message = Message(id=self._next_id, peer_id=peer.peer_id, text=line[1], at="")
            self._next_id += 1
            chat.history.append(message)
            out.append(message)
        return out

    monkeypatch.setattr(FakeSellerSession, "await_reply", await_reply)
    return asked


def _watch_the_stage(monkeypatch) -> list[OfferStage]:
    """Every live stage the run publishes, in order."""
    stages: list[OfferStage] = []
    real = selling._stage_writer

    def writer(offer_id: int):
        write = real(offer_id)

        def watched(stage: OfferStage, transcript: list[dict]) -> None:
            if not stages or stages[-1] is not stage:
                stages.append(stage)
            write(stage, transcript)

        return watched

    monkeypatch.setattr(selling, "_stage_writer", writer)
    return stages


async def _run(token: str, buyer: dict = TGLION):
    return await run_offers(
        buyer_key=buyer["key"],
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


def _said_by_the_buyer(session, offer: Offer) -> list[str]:
    transcript = session.scalar(select(Transcript).where(Transcript.offer_id == offer.id))
    assert transcript is not None
    return [line["text"] for line in transcript.messages if line.get("direction") == "in"]


# ------------------------------------------------------------- the receipt, late


async def test_a_receipt_that_comes_twelve_seconds_after_the_code_is_waited_for(env, monkeypatch):
    """The buyer signs in with the code and takes twelve seconds to say so.

    The script gives it sixty. The account is the buyer's from the moment the code went, and
    neither buyer pays while our session is live — so the receipt is what the run is there to
    hear, and the sign-out follows it.
    """
    token = _seed(env, after_the_code=[RECEIPT])
    _keep_time(monkeypatch, late={RECEIPT: 12})

    outcome = await _run(token)

    result = outcome.offers[0]
    assert result.handover_ack is True, result.detail
    assert result.quoted_price_cents == 45
    assert PHONE in env["gw"].logged_out, "the buyer said it has the account; our session goes"
    with env["sf"]() as session:
        offer, account = _rows(session)
        assert offer.signed_out is True
        assert offer.state is OfferState.SETTLED
        assert account.availability is Availability.SOLD
        sale = session.scalar(select(Sale).where(Sale.offer_id == offer.id))
        assert sale is not None and sale.price_cents == 45 and sale.verified_at is None


async def test_a_receipt_for_another_number_does_not_end_the_wait(env, monkeypatch):
    """Both bots post one line per account, unprompted and out of order (**D31**).

    Someone else's receipt lands first. It answers nothing about this number, so the wait goes
    on listening, and this number's own receipt — twelve seconds on — is the one it ends on.
    """
    other = RECEIPT.replace(PHONE, "5215512345678")
    token = _seed(env, after_the_code=[other, RECEIPT])
    _keep_time(monkeypatch, late={RECEIPT: 12})

    outcome = await _run(token)

    assert outcome.offers[0].handover_ack is True, outcome.offers[0].detail
    assert PHONE in env["gw"].logged_out


async def test_the_buyers_request_for_the_code_is_on_the_transcript_once(env, monkeypatch):
    """A listen that runs out reads the chat back, and the chat still holds the code request.

    It was said once. It is written once: the transcript is the evidence a verdict is read
    from, and a line on it twice is a line the buyer did not say twice.
    """
    token = _seed(env, after_the_code=[RECEIPT])
    _keep_time(monkeypatch, late={RECEIPT: 12})

    await _run(token)

    with env["sf"]() as session:
        offer, _account = _rows(session)
        said = _said_by_the_buyer(session, offer)
    assert said.count(TGLION["asks"]) == 1, said
    assert said.count(RECEIPT) == 1, said


async def test_the_live_stage_does_not_go_back_once_the_code_has_gone(env, monkeypatch):
    """*Code sent* is not followed by *the buyer asked for the code* about the same bubble."""
    token = _seed(env, after_the_code=[RECEIPT])
    _keep_time(monkeypatch, late={RECEIPT: 12})
    stages = _watch_the_stage(monkeypatch)

    await _run(token)

    assert OfferStage.CODE_SENT in stages, stages
    after_the_code = stages[stages.index(OfferStage.CODE_SENT) + 1 :]
    assert OfferStage.OTP_REQUESTED not in after_the_code, stages
    assert OfferStage.ACCOUNT_RECEIVED in after_the_code, stages


async def test_the_wait_lasts_its_own_timeout_when_no_receipt_comes(env, monkeypatch):
    """Thirty seconds were given for the receipt, and thirty seconds are listened.

    Nothing comes. The number stays where **D98** puts a hand-over nobody confirmed: held, for
    a person, with nothing signed out.
    """
    token = _seed(env, after_the_code=[], receipt_wait=30)
    asked = _keep_time(monkeypatch)

    outcome = await _run(token)

    # One listen for the code request, the receipt's thirty seconds in slices, the last look.
    assert asked == [5, *[5] * 6, 2], asked
    assert outcome.offers[0].handover_ack is False
    assert env["gw"].logged_out == []
    with env["sf"]() as session:
        offer, account = _rows(session)
        assert account.availability is Availability.HELD
        assert offer.error_code == "handover.unconfirmed"
        assert session.scalar(select(func.count(Sale.id))) == 0
        transcript = session.scalar(select(Transcript).where(Transcript.offer_id == offer.id))
        lines = [line["text"] for line in transcript.messages]
    assert "no reply within 30s" in lines, lines


# ------------------------------------------------------- an answer that is a no


async def test_the_buyers_refusal_ends_the_wait(env, monkeypatch):
    """A refusal is an answer too. The wait ends on it, not on the clock."""
    refusal = f"❄️ Freeze +{PHONE} No Add"
    token = _seed(env, after_the_code=[refusal])
    asked = _keep_time(monkeypatch, late={refusal: 12})

    outcome = await _run(token)

    assert outcome.offers[0].verdict is Verdict.REJECTED, outcome.offers[0].detail
    # Four slices until the refusal is in hand, and no more of the sixty seconds after it.
    assert asked == [5, *[5] * 4, 2], asked
    assert env["gw"].logged_out == []


async def test_a_refusal_only_the_buyers_markers_read_ends_the_wait_too(env, monkeypatch):
    """TG GET's most common answer to a login code has no shape but its own marker.

    *Error, the entered code is incorrect* — 134 times on the operator's record. It names no
    number and no parser reads it as an event; the buyer's marker does, and that is the
    authority on what this buyer's words mean (**D17**).
    """
    refusal = "⚠️ Error, the entered code is incorrect"
    token = _seed(env, after_the_code=[refusal], buyer=TG_GET)
    asked = _keep_time(monkeypatch, late={refusal: 12})

    outcome = await _run(token, TG_GET)

    assert outcome.offers[0].verdict is Verdict.FAILED, outcome.offers[0].detail
    assert asked == [5, *[5] * 4, 2], asked
    assert env["gw"].logged_out == []


# ------------------------------------------------------- what must stay as it was


async def test_a_receipt_that_comes_at_once_is_taken_at_once(env, monkeypatch):
    """The ordinary sale: one listen for the code request, one for the receipt, one last look."""
    token = _seed(env, after_the_code=[RECEIPT])
    asked = _keep_time(monkeypatch)

    outcome = await _run(token)

    assert asked == [5, 5, 2], asked
    assert outcome.offers[0].handover_ack is True
    assert PHONE in env["gw"].logged_out


async def test_a_code_that_never_came_is_still_one_look(env, monkeypatch):
    """No code went to the buyer, so no receipt can answer it: the wait is one look (§241)."""
    token = _seed(env, after_the_code=[], login_code=None)
    asked = _keep_time(monkeypatch)

    await _run(token)

    assert (TGLION["peer_id"], CODE) not in env["gw"].sent
    assert asked == [5, 5, 2], asked
    with env["sf"]() as session:
        _offer, account = _rows(session)
        assert account.availability is Availability.SELLABLE


# ------------------------------------------------- a refusal after the receipt, before the door


def _tg_get_script(receipt_wait: int = RECEIPT_WAIT) -> list[dict]:
    """TG GET's own shape after the code: the receipt, then a final wait — the window its
    verdict comes in — before the door (`buyers` seed, `tg_get2`)."""
    return [
        {"step": "submit_account"},
        {"step": "await", "kind": "code_requested", "timeout_s": 5},
        {"step": "read_otp", "delay_s": 0},
        {"step": "await", "kind": "received", "timeout_s": receipt_wait},
        {"step": "sign_out_required"},
        {"step": "await_final", "timeout_s": 60},
        {"step": "classify"},
    ]


@pytest.mark.asyncio
async def test_a_refusal_ten_seconds_after_the_receipt_still_keeps_the_account(env, monkeypatch):
    """The owner's rule (2026-11-18): an account the buyer refuses is never signed out.

    On the operator's PC the final wait — sixty seconds, *the window the buyer's verdict comes
    in* — ended at the first thing the transport handed back, a repeat with nothing new in it,
    about four and a half seconds after the receipt, and wrote *"no reply within 60s"*. A
    refusal later than that was never heard before the door, and the account was signed out.
    Here TG GET edits its receipt into a refusal ten seconds after it.
    """
    refusal = f"🚧 | The number +{PHONE} 🇲🇽 is rejected due to contact address restrictions!"
    receipt = (
        "- Account received \n"
        f"- Number • +{PHONE} [ 🇲🇽 ] \n"
        "- Price ( 0.80 )\n"
        "! Account will be automatically verified after 1800 seconds •"
    )
    monkeypatch.setattr(sys.modules[__name__], "_dialogue", _tg_get_script)
    token = _seed(env, after_the_code=[receipt, refusal], buyer=TG_GET)
    _keep_time(monkeypatch, late={refusal: 10})

    outcome = await _run(token, TG_GET)

    assert env["gw"].logged_out == [], "the account was signed out on a refusal"
    assert outcome.offers[0].verdict is Verdict.REJECTED
