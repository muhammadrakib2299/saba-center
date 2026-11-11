"""After a hand-over the buyer's own sign-in is one of the "other devices" — and it is left alone.

Found by the 2026-11-11 review (`docs/REVIEW-2026-11-11.md`, **S3**). `possession` signs the
other devices out of an account so that it is ours alone *before* it goes to a buyer (**D57**),
and its first rule is **before, never after**: once the number has gone out, the buyer's login
is one of the "others" (**D46**). Three doors did not ask whether it had:

* **The hourly sweep** queued the reset for every *sellable* **and held** account another
  device was signed in to. *Held* is also where a number waits once it is with a buyer: for its
  sign-out, for a person to read an answer nobody could (**D98**), or after a power cut.
* **The task** the sweep queues refused a sold account and nothing else — so one queued while
  the number was still in stock ran after it had been handed over.
* **Clear all data** ends the other devices as its last step, and refused only *sold* and
  *offered*.

The states here are made by real runs against the in-memory Telegram: a run hands the number
over with the login-code round trip, the buyer's device is then added to the account the way
Telegram would list it, and each door is asked to leave it there.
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
from app.server.domain.errors import ConflictError
from app.server.domain.states import (
    Availability,
    Liveness,
    OfferStage,
    OfferState,
    SellerRole,
    TaskState,
    Transport,
)
from app.server.infra.db import utcnow
from app.server.infra.models import (
    Account,
    Base,
    Buyer,
    Offer,
    Proxy,
    SellerAccount,
    Task,
)
from app.server.infra.secrets import secret_box
from app.server.infra.telegram import set_gateway
from app.server.infra.telegram.fake import (
    FakeAccount,
    FakeAccountSession,
    FakeGateway,
    FakeSellerSession,
)
from app.server.infra.vault import Vault
from app.server.services import inventory, manual_sales, possession, scrubbing, settlement
from app.server.services.selling import run_offers, seed_markers
from app.server.services.settlement import issue_confirm_token

SELLER = "8801600000000"
PHONE = "526862462272"
CODE = "12345"
BUYER = {
    "key": "tglion",
    "display_name": "TG-LioN | API",
    "bot_handle": "@TGLionAPI_bot",
    "peer_id": 7407502440,
}

#: What Telegram lists on the account before the sale: the device that registered it.
THE_REGISTRATOR = "the registrator / Telegram Android / 10.0.0.1"
#: What it lists once the buyer has signed in with the login code.
THE_BUYER = "the buyer's server / Telegram Desktop / 203.0.113.9"

ASKS_FOR_THE_CODE = f"[\U0001f1f2\U0001f1fd]-Send Code +{PHONE}"
A_RECEIPT = (
    "Account Received completed-[ \U0001f1f2\U0001f1fd ]\n"
    f"• Number: +{PHONE}\n"
    "• Sell price: 0.45 USD ✓"
)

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
    temp_dir = tempfile.mkdtemp(prefix="tgsell_buyers_sign_in_")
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
    monkeypatch.setattr("app.server.services.app_settings.safe_mode", lambda: True)

    gateway = FakeGateway()
    set_gateway(gateway)
    secret_box.unlock(b"12345678901234567890123456789012")

    yield {"settings": settings, "vault": Vault(settings), "sf": session_factory, "gw": gateway}

    set_gateway(None)
    secret_box.lock()
    shutil.rmtree(temp_dir, ignore_errors=True)


def _seed(env, *, after_the_code: list[str]) -> str:
    """One account in stock with the registrator still signed in, a seller, and TG-LioN."""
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
            verification_seconds=64800,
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
    gw.accounts[PHONE] = FakeAccount(login_code=CODE, other_authorizations=[THE_REGISTRATOR])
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
    offer = session.scalar(
        select(Offer).where(Offer.account_phone == PHONE).order_by(Offer.id.desc())
    )
    account = session.scalar(select(Account).where(Account.phone == PHONE))
    assert offer is not None and account is not None
    return offer, account


def _devices(env) -> list[str]:
    return list(env["gw"].accounts[PHONE].other_authorizations)


# ------------------------------------------- three ways a number comes to be with a buyer


async def _an_answer_nobody_could_read(env, monkeypatch) -> None:
    """The code went over and the buyer's answer settled nothing (**D98**)."""
    token = _seed(env, after_the_code=["something no marker in this app has been taught to read"])
    await _run(token)


async def _a_sign_out_that_failed(env, monkeypatch) -> None:
    """The buyer sent its receipt, and the sign-out it is owed did not go through."""
    token = _seed(env, after_the_code=[A_RECEIPT])

    async def log_out(self):
        raise RuntimeError("the exit dropped during the sign-out")

    monkeypatch.setattr(FakeAccountSession, "log_out", log_out)
    await _run(token)


async def _a_power_cut_after_the_code(env, monkeypatch) -> None:
    """The process died while it waited for the receipt, and the next start recovered it."""
    token = _seed(env, after_the_code=["never read: the power went first"])
    real = FakeSellerSession.await_reply

    async def await_reply(self, peer, after_id, timeout_s):
        if (BUYER["peer_id"], CODE) in env["gw"].sent:
            raise _PowerCut
        return await real(self, peer, after_id, timeout_s)

    monkeypatch.setattr(FakeSellerSession, "await_reply", await_reply)
    with pytest.raises(_PowerCut):
        await _run(token)
    monkeypatch.setattr(FakeSellerSession, "await_reply", real)
    settlement.recover()


WITH_THE_BUYER = pytest.mark.parametrize(
    "handed_over",
    [_an_answer_nobody_could_read, _a_sign_out_that_failed, _a_power_cut_after_the_code],
    ids=["an_answer_nobody_could_read", "a_sign_out_that_failed", "a_power_cut_after_the_code"],
)


async def _with_the_buyer(env, monkeypatch, handed_over) -> None:
    """Hand the number over for real, then let the buyer sign in with the code it was given."""
    await handed_over(env, monkeypatch)
    assert (BUYER["peer_id"], CODE) in env["gw"].sent, "the login code went to the buyer"
    with env["sf"]() as session:
        offer, account = _rows(session)
        # What every one of the three leaves behind: held, with an offer waiting for a person.
        assert account.availability is Availability.HELD
        assert offer.state is OfferState.NEEDS_ATTENTION
        # The run looked before it handed the number over, and wrote down who was there.
        assert account.other_sessions == 1
    env["gw"].accounts[PHONE].other_authorizations.append(THE_BUYER)


def _sweep(env) -> dict:
    with env["sf"]() as session:
        found = possession.sweep(session)
        session.commit()
    return found


async def _run_what_the_sweep_queued(env) -> list[dict]:
    """The worker's half: every `end_other_sessions` task the sweep left pending, run now."""
    with env["sf"]() as session:
        payloads = [
            dict(task.payload)
            for task in session.scalars(
                select(Task).where(
                    Task.kind == "end_other_sessions", Task.state == TaskState.PENDING
                )
            )
        ]
    return [
        await possession.end_other_sessions_task(
            str(payload["phone"]), owner="worker-test", reason=str(payload.get("reason") or "")
        )
        for payload in payloads
    ]


# ------------------------------------------------------------------ the hourly sweep


@WITH_THE_BUYER
async def test_the_hourly_sweep_leaves_the_buyers_sign_in_alone(env, monkeypatch, handed_over):
    """What the operator loses otherwise: the buyer is signed out, and the sale is never paid."""
    await _with_the_buyer(env, monkeypatch, handed_over)

    found = _sweep(env)
    await _run_what_the_sweep_queued(env)

    assert THE_BUYER in _devices(env), "the buyer's own sign-in was ended"
    assert found["queued"] == []
    assert found["left_alone"] == [PHONE]


async def test_a_shared_number_in_stock_is_still_made_ours_alone(env):
    """The sweep's own job is unchanged: stock another device is on is cleared for its sale."""
    _seed(env, after_the_code=[])
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        account.other_sessions = 1
        session.commit()

    found = _sweep(env)
    results = await _run_what_the_sweep_queued(env)

    assert found["queued"] == [PHONE]
    assert results[0]["alone"] is True
    assert _devices(env) == []


async def test_a_number_the_operator_is_keeping_is_still_made_ours_alone(env):
    """*Held* by a person's decision, with no sale behind it, is stock that is being kept."""
    _seed(env, after_the_code=[])
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        account.other_sessions = 1
        inventory.set_availability(
            session, account, Availability.HELD, reason="keeping this one", actor="operator"
        )
        session.commit()

    found = _sweep(env)
    await _run_what_the_sweep_queued(env)

    assert found["queued"] == [PHONE]
    assert _devices(env) == []


async def test_a_number_a_person_released_is_made_ours_alone_again(env, monkeypatch):
    """A release is the person saying the buyer does not have it. The sweep takes their word."""
    await _with_the_buyer(env, monkeypatch, _an_answer_nobody_could_read)
    with env["sf"]() as session:
        _, account = _rows(session)
        inventory.set_availability(
            session, account, Availability.SELLABLE, reason="the buyer never took it"
        )
        session.commit()

    found = _sweep(env)

    assert found["queued"] == [PHONE]


async def test_a_number_kept_after_a_sale_that_came_to_nothing_is_still_made_ours_alone(env):
    """An offer that closed with the number still ours says nothing about who has it now."""
    token = _seed(env, after_the_code=[])
    env["gw"].accounts[PHONE].login_code = None  # the code never arrives, so nothing is handed over
    await _run(token)
    with env["sf"]() as session:
        offer, account = _rows(session)
        assert offer.state is OfferState.SETTLED
        assert account.availability is Availability.SELLABLE
        inventory.set_availability(
            session, account, Availability.HELD, reason="keeping this one", actor="operator"
        )
        session.commit()

    found = _sweep(env)

    assert found["queued"] == [PHONE]


async def test_an_offer_that_never_left_does_not_hide_the_one_that_did(env, monkeypatch):
    """A hand-sale opened on the number and closed again leaves a newer, aborted offer behind.

    It is the newest row for the number and it reached nobody. The offer that put the number
    in a buyer's hands is the one before it, and it is still waiting for a person.
    """
    await _with_the_buyer(env, monkeypatch, _an_answer_nobody_could_read)
    with env["sf"]() as session:
        manual_sales.start(session, PHONE, BUYER["key"], actor="operator")
        manual_sales.cancel(session, PHONE, actor="operator")
        session.commit()
    with env["sf"]() as session:
        offer, account = _rows(session)
        assert offer.state is OfferState.ABORTED and offer.source == "manual"
        assert account.availability is Availability.HELD

    found = _sweep(env)
    await _run_what_the_sweep_queued(env)

    assert THE_BUYER in _devices(env), "the buyer's own sign-in was ended"
    assert found["left_alone"] == [PHONE]


async def test_finishing_a_held_sale_by_hand_does_not_sign_its_buyer_out(env, monkeypatch):
    """*Sell by hand* is how a held number's sale is finished (**D98**), and it opens a drawer.

    The drawer's reservation queues the reset with itself, for a number about to be handed
    over. This one already has been: the buyer is on it.
    """
    await _with_the_buyer(env, monkeypatch, _a_sign_out_that_failed)

    with env["sf"]() as session:
        manual_sales.start(session, PHONE, BUYER["key"], actor="operator")
        session.commit()
    await _run_what_the_sweep_queued(env)
    with env["sf"]() as session, pytest.raises(ConflictError):
        manual_sales.end_other_sessions_now(session, PHONE, actor="operator")

    assert THE_BUYER in _devices(env), "the buyer's own sign-in was ended"


def _rows_without_an_offer(session) -> tuple[None, Account]:
    account = session.scalar(select(Account).where(Account.phone == PHONE))
    assert account is not None
    return None, account


# ------------------------------------------------------------- the task, and the button


@WITH_THE_BUYER
async def test_a_task_queued_before_the_hand_over_ends_nothing_after_it(
    env, monkeypatch, handed_over
):
    """Queued while the number was in stock, reached after it had gone: an answer, not a dial."""
    await _with_the_buyer(env, monkeypatch, handed_over)
    dials_before = len(env["gw"].calls)

    result = await possession.end_other_sessions_task(
        PHONE, owner="worker-test", reason="the hourly sweep found another device"
    )

    assert THE_BUYER in _devices(env), "the buyer's own sign-in was ended"
    assert result["left_alone"] is True
    assert result["ended"] == 0 and result["alone"] is False
    assert BUYER["display_name"] in result["detail"]
    assert len(env["gw"].calls) == dials_before, "the account was not dialled at all"


@WITH_THE_BUYER
async def test_the_button_says_why_instead_of_queueing(env, monkeypatch, handed_over):
    """*Sign out other devices*, on the row or in a selection, is refused at the door."""
    await _with_the_buyer(env, monkeypatch, handed_over)

    with env["sf"]() as session, pytest.raises(ConflictError) as refused:
        manual_sales.end_other_sessions_now(session, PHONE, actor="operator")

    assert BUYER["display_name"] in refused.value.message
    with env["sf"]() as session:
        assert session.scalar(select(Task).where(Task.kind == "end_other_sessions")) is None


# ------------------------------------------------------------------------ a hand-sale


async def test_a_hand_sale_takes_possession_only_until_the_buyer_asks_for_the_code(env):
    """The drawer's own step is *before* the hand-over, and stops being offered after it.

    A reservation queues the reset with itself, and the drawer has a button for it. Both are
    for the moment before the number goes. Once the operator has said *the buyer asked — get
    the code*, the buyer is signing in, and its login is about to be one of the "others".
    """
    _seed(env, after_the_code=[])
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        account.other_sessions = 1
        session.commit()

    # Before the code: the reservation's own task, and it does what it was queued for.
    with env["sf"]() as session:
        manual_sales.start(session, PHONE, BUYER["key"], actor="operator")
        session.commit()
    results = await _run_what_the_sweep_queued(env)
    assert results and results[0]["alone"] is True
    assert _devices(env) == []

    # The buyer asked for the code, and signs in with it.
    with env["sf"]() as session:
        _, account = _rows(session)
        manual_sales.note_code_requested(session, account)
        session.commit()
    env["gw"].accounts[PHONE].other_authorizations.append(THE_BUYER)
    with env["sf"]() as session:
        offer, account = _rows(session)
        assert account.availability is Availability.OFFERED
        assert offer.stage is OfferStage.OTP_REQUESTED

    with env["sf"]() as session, pytest.raises(ConflictError):
        manual_sales.end_other_sessions_now(session, PHONE, actor="operator")
    result = await possession.end_other_sessions_task(
        PHONE, owner="worker-test", reason="asked for from the drawer"
    )

    assert result["left_alone"] is True
    assert THE_BUYER in _devices(env), "the buyer's own sign-in was ended"


# ---------------------------------------------------------------------- clear all data


@WITH_THE_BUYER
async def test_a_clear_is_refused_while_the_number_is_with_a_buyer(env, monkeypatch, handed_over):
    """A clear ends the other devices as its last step, and wipes the chats before it."""
    await _with_the_buyer(env, monkeypatch, handed_over)

    with env["sf"]() as session, pytest.raises(ConflictError) as refused:
        scrubbing.queue(session, PHONE, actor="operator")
    # One queued earlier, while the number was in stock, and reached now.
    result = await scrubbing.scrub_account(PHONE, owner="worker-test", actor="operator")

    assert BUYER["display_name"] in refused.value.message
    assert result["skipped"] is True
    assert ("scrub", PHONE) not in env["gw"].calls
    assert THE_BUYER in _devices(env), "the buyer's own sign-in was ended"


async def test_a_number_the_operator_is_keeping_can_still_be_cleared(env):
    _seed(env, after_the_code=[])
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        inventory.set_availability(
            session, account, Availability.HELD, reason="keeping this one", actor="operator"
        )
        session.commit()

    with env["sf"]() as session:
        task = scrubbing.queue(session, PHONE, actor="operator")
        session.commit()

    assert task.kind == "scrub_account"
