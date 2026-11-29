"""A click over ticked rows does not take a number away from a buyer.

Found by the 2026-11-18 read of what the operator sees and does (`bugs.md`, 2026-11-18). The
bulk door — *Hold back*, *Put back to sellable*, *Set aside* and the six fates, from a row's
menu or over a selection — changed whatever it was handed, and refused one state only: *sold*.
Two numbers it should have asked about:

* **One a run is selling.** `offered` by a run is a number in a conversation with a buyer. A
  fate filed on it, or a release, changed the row under the run: set aside while the buyer was
  being sent its login code, or back in stock for the next run to hand to somebody else. The
  screen made it easy — a tick outlives its row when a poll takes the row off the tab.
* **One a buyer has.** *Held* is a number the operator is keeping and also a number a buyer
  signed in to (a sign-out that is owed, an answer nobody could read — **D98**). *Release* was
  one click for both, and for the second it puts a number a buyer holds back on sale.

The states are made by real runs against the in-memory Telegram, as
`test_the_buyers_own_sign_in_is_never_ended.py` makes them, and the door is the route's own
function: what the browser reaches.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.server.api.routes import accounts as accounts_routes
from app.server.api.schemas import BulkAction
from app.server.config import Settings
from app.server.domain.states import (
    AccountDisposition,
    Availability,
    Liveness,
    OfferState,
    SellerRole,
    Transport,
)
from app.server.infra.db import utcnow
from app.server.infra.models import (
    Account,
    AuditEvent,
    Base,
    Buyer,
    Offer,
    Proxy,
    SellerAccount,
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
from app.server.services import manual_sales, possession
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

ASKS_FOR_THE_CODE = f"[\U0001f1f2\U0001f1fd]-Send Code +{PHONE}"
A_RECEIPT = f"Account Received completed-[ \U0001f1f2\U0001f1fd ]\n• Number: +{PHONE}\n• Sell price: 0.45 USD ✓"

DIALOGUE = [
    {"step": "submit_account"},
    {"step": "await", "kind": "code_requested", "timeout_s": 5},
    {"step": "read_otp", "delay_s": 0},
    {"step": "await", "kind": "received", "timeout_s": 5},
    {"step": "sign_out_required"},
    {"step": "await_final", "timeout_s": 2},
    {"step": "classify"},
]


# --------------------------------------------------------------------- the rig


@pytest.fixture
def env(monkeypatch):
    temp_dir = tempfile.mkdtemp(prefix="tgsell_bulk_click_")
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
    """One account in stock, a connected account to sell through, and TG-LioN."""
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
    gw.accounts[PHONE] = FakeAccount(login_code=CODE)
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


def _click(env, action: str, **more) -> dict:
    """The bulk door, as the browser reaches it: the route's own function, then its commit."""
    with env["sf"]() as session:
        answer = accounts_routes.bulk(
            BulkAction(action=action, phones=[PHONE], **more),
            session=session,
            actor="test",
            principal=None,
        )
        session.commit()
    return answer


def _account(env) -> Account:
    with env["sf"]() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account is not None
        return account


async def _a_sign_out_that_failed(env, monkeypatch) -> None:
    """The buyer sent its receipt, and the sign-out it is owed did not go through."""
    token = _seed(env, after_the_code=[A_RECEIPT])

    async def log_out(self):
        raise RuntimeError("the exit dropped during the sign-out")

    monkeypatch.setattr(FakeAccountSession, "log_out", log_out)
    await _run(token)


async def _an_answer_nobody_could_read(env, monkeypatch) -> None:
    """The code went over and the buyer's answer settled nothing (**D98**)."""
    token = _seed(env, after_the_code=["something no marker in this app has been taught to read"])
    await _run(token)


WITH_THE_BUYER = pytest.mark.parametrize(
    "handed_over",
    [_a_sign_out_that_failed, _an_answer_nobody_could_read],
    ids=["a_sign_out_that_failed", "an_answer_nobody_could_read"],
)


# ------------------------------------------------------------- a number a run is selling


@pytest.mark.parametrize("action", ["dead", "hold", "release", "quarantine"])
async def test_a_click_on_a_number_a_run_is_selling_is_a_skip(env, monkeypatch, action):
    """The click lands while the buyer is being asked for its answer: the row is the run's."""
    token = _seed(env, after_the_code=[A_RECEIPT])
    real = FakeSellerSession.await_reply
    seen: dict = {}

    async def await_reply(self, peer, after_id, timeout_s):
        if not seen and any(PHONE in text for _peer, text in env["gw"].sent):
            seen["answer"] = _click(env, action)
            seen["availability"] = _account(env).availability
        return await real(self, peer, after_id, timeout_s)

    monkeypatch.setattr(FakeSellerSession, "await_reply", await_reply)
    await _run(token)

    assert seen, "the click was never made: the number did not go to the buyer"
    # What the operator loses: a number moved under the run that is selling it.
    assert seen["availability"] is Availability.OFFERED
    assert seen["answer"]["changed"] == 0
    (skip,) = seen["answer"]["skipped"]
    assert skip["phone"] == PHONE
    assert skip["code"] == possession.IN_A_SALE
    assert BUYER["display_name"] in skip["reason"]
    # …and the run finished the sale it was in the middle of.
    assert _account(env).availability is Availability.SOLD


@pytest.mark.parametrize(
    ("action", "disposition"),
    [("frozen", AccountDisposition.FROZEN), ("quarantine", None)],
    ids=["frozen_or_banned", "set_aside"],
)
def test_a_fate_from_the_hand_sale_keeps_working(env, action, disposition):
    """*Didn't sell?*, recorded from the hand-sale drawer, is the operator's own sale: the
    reservation is theirs, and the fate is how they end it (**D42**). The drawer's *Set aside*
    is one of its five buttons and goes through this same door as ``quarantine``."""
    _seed(env, after_the_code=[A_RECEIPT])
    with env["sf"]() as session:
        manual_sales.start(session, PHONE, BUYER["key"], actor="test")
        session.commit()
    assert _account(env).availability is Availability.OFFERED

    answer = _click(env, action)

    assert answer["changed"] == 1 and answer["skipped"] == []
    account = _account(env)
    assert account.availability is Availability.QUARANTINED
    assert account.disposition is disposition


@pytest.mark.parametrize("action", ["hold", "release"])
def test_a_hand_sale_is_not_moved_from_the_list(env, action):
    """Hold and release are not how a hand sale ends: closing its drawer is, and the drawer
    decides what the number goes back to (**D98**)."""
    _seed(env, after_the_code=[A_RECEIPT])
    with env["sf"]() as session:
        manual_sales.start(session, PHONE, BUYER["key"], actor="test")
        session.commit()

    answer = _click(env, action)

    assert answer["changed"] == 0
    assert [skip["code"] for skip in answer["skipped"]] == [possession.IN_A_SALE]
    assert _account(env).availability is Availability.OFFERED


# ----------------------------------------------------------------- a number a buyer has


@WITH_THE_BUYER
async def test_a_release_of_a_number_a_buyer_has_waits_for_a_persons_word(
    env, monkeypatch, handed_over
):
    await handed_over(env, monkeypatch)
    assert _account(env).availability is Availability.HELD

    answer = _click(env, "release")

    # What the operator loses: a number a buyer is signed in to, back on sale to everybody.
    assert _account(env).availability is Availability.HELD
    assert answer["changed"] == 0
    (skip,) = answer["skipped"]
    assert skip["code"] == possession.WITH_A_BUYER
    assert BUYER["display_name"] in skip["reason"]
    # The screen asks the person, naming the buyer and the offer, without reading a sentence
    # that changes the day a buyer is renamed.
    with env["sf"]() as session:
        offer = session.scalar(select(Offer).where(Offer.account_phone == PHONE))
    assert skip.get("buyer") == BUYER["display_name"]
    assert skip.get("offer_id") == offer.id


@WITH_THE_BUYER
async def test_a_release_is_still_possible_and_says_who_said_so(env, monkeypatch, handed_over):
    """Release has to stay possible: it is how a number comes back once a person has looked."""
    await handed_over(env, monkeypatch)

    answer = _click(env, "release", buyer_does_not_have_it=True)

    assert answer["changed"] == 1 and answer["skipped"] == []
    assert _account(env).availability is Availability.SELLABLE
    with env["sf"]() as session:
        said = session.scalar(
            select(AuditEvent).where(AuditEvent.action == "account.released_from_a_buyer")
        )
        offer = session.scalar(select(Offer).where(Offer.account_phone == PHONE))
        assert said is not None, "nothing in the trail says a person released it from a buyer"
        assert said.entity_id == PHONE
        assert said.after["offer_id"] == offer.id
        # The offer is left as it was: releasing is a word about the number, not the sale.
        assert offer.state is OfferState.NEEDS_ATTENTION


async def test_setting_it_aside_first_does_not_get_round_the_question(env, monkeypatch):
    """A fate on a number a buyer has is the operator's to record — and the release that
    follows is still a release of a number a buyer has."""
    await _a_sign_out_that_failed(env, monkeypatch)

    assert _click(env, "duplicate")["changed"] == 1
    assert _account(env).availability is Availability.QUARANTINED

    answer = _click(env, "release")

    assert _account(env).availability is Availability.QUARANTINED
    assert [skip["code"] for skip in answer["skipped"]] == [possession.WITH_A_BUYER]


def test_a_number_the_operator_is_keeping_is_released_as_before(env):
    _seed(env, after_the_code=[A_RECEIPT])
    assert _click(env, "hold", reason="held from inventory")["changed"] == 1
    assert _account(env).availability is Availability.HELD

    answer = _click(env, "release")

    assert answer["changed"] == 1 and answer["skipped"] == []
    assert _account(env).availability is Availability.SELLABLE


def test_the_word_belongs_to_release_alone():
    with pytest.raises(ValidationError):
        BulkAction(action="hold", phones=[PHONE], buyer_does_not_have_it=True)
    assert BulkAction(action="release", phones=[PHONE]).buyer_does_not_have_it is False
