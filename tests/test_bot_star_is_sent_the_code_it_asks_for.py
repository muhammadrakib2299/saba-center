"""BOT - STAR asks for the login code, and a run now sends it (2026-12-09).

No run ever sold to BOT - STAR. Its dialogue sent the number and waited for the receipt; the bot
answers a number with *"Enter the code sent to the number +… . /cancel"* and waits for the code,
and only once the code is in does it turn that bubble into the receipt. The record hid it: a
stored message keeps its last words, so the receipt seemed to answer the number directly. Read
again from 3,273 messages, 143 times *number, receipt, code*, never once *number, code request,
code*.

And an unanswered prompt outlives ``/start``: the next number is read as a wrong code. So an
offer that leaves one open closes it with the buyer's ``close_code_prompt`` (``/cancel``).

Everything runs against the in-memory Telegram and a scratch data directory.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.server import schema
from app.server.config import Settings
from app.server.domain.states import Availability, Liveness, SellerRole, Transport
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, Base, Buyer, Offer, Proxy, SellerAccount, Transcript
from app.server.infra.secrets import secret_box
from app.server.infra.telegram import set_gateway
from app.server.infra.telegram.fake import FakeAccount, FakeGateway
from app.server.infra.vault import Vault
from app.server.services.buyers import SEEDS
from app.server.services.selling import run_offers, seed_markers
from app.server.services.settlement import issue_confirm_token

SELLER = "8801600000000"
PHONE = "32479014386"
NEXT = "32479014387"
PEER = 7791593059
CODE = "12345"

BOTSTAR = next(seed for seed in SEEDS if seed.key == "botstar")

WELCOME = (
    "- Welcome to the account reception bot .\n\n"
    "-  To start, send the desired virtual account number or send /help for assistance."
)
CANCELED = (
    "❎ The process has been canceled! To continue,\n\n"
    "send the desired virtual account number or send /help for assistance."
)


def asks_for_the_code(phone: str) -> str:
    """The bot's answer to a number, verbatim but for the number (2026-12-03)."""
    return f"- Enter the code sent to the number +{phone} . /cancel"


def receipt(phone: str) -> str:
    return (
        f"\U0001f1e7\U0001f1ea Account +{phone} received!\n\n"
        "❗️ To confirm the account, please log out\n"
        " then return to the bot and use the button below"
    )


@pytest.fixture
def env(monkeypatch):
    temp_dir = tempfile.mkdtemp(prefix="tgsell_botstar_code_")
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


def _seed(env, phones: list[str]) -> str:
    """Sellable accounts, one connected seller, and BOT - STAR exactly as it is seeded."""
    vault, sf = env["vault"], env["sf"]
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
                    country_iso="BE",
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
        buyer = Buyer(
            key="botstar",
            display_name=BOTSTAR.display_name,
            bot_handle=BOTSTAR.bot_handle,
            peer_id=PEER,
            active=True,
            live_runs_enabled=True,
            requires_sign_out=True,
            supports_automated_settlement=True,
            transport=Transport.BOT_CHAT,
            commands=dict(BOTSTAR.commands),
            verification_seconds=BOTSTAR.verification_seconds,
            dialogue=list(BOTSTAR.dialogue),
        )
        session.add(buyer)
        session.flush()
        assert seed_markers(session, buyer) > 0
        token, _ = issue_confirm_token(session, buyer_key="botstar", phones=phones)
        session.commit()

    chat = env["gw"].add_chat(PEER, handle=BOTSTAR.bot_handle)
    chat.replies = {"/start": [WELCOME], "/cancel": [CANCELED]}
    env["gw"].set_seller(SELLER, authorized=True)
    return token


async def _run(env, token: str, phones: list[str]):
    return await run_offers(
        buyer_key="botstar",
        phones=phones,
        dry_run=False,
        seller_phone=SELLER,
        actor="test",
        confirm_token=token,
    )


def _sent(env) -> list[str]:
    return [text for peer, text in env["gw"].sent if peer == PEER]


def test_the_seeded_dialogue_reads_and_sends_the_code():
    steps = [step["step"] for step in BOTSTAR.dialogue]
    assert steps.index("submit_account") < steps.index("read_otp"), steps
    assert BOTSTAR.dialogue[0] == {"step": "send", "text": "/start"}
    assert BOTSTAR.commands["close_code_prompt"] == "/cancel"


async def test_the_code_goes_and_the_receipt_closes_the_sale(env):
    token = _seed(env, [PHONE])
    chat = env["gw"].chat(PEER)
    chat.replies.update({PHONE: [asks_for_the_code(PHONE)], CODE: [receipt(PHONE)]})
    chat.message_buttons[receipt(PHONE)] = ("You will get 1.10$", "Cancel")
    env["gw"].accounts[PHONE] = FakeAccount(login_code=CODE)

    outcome = await _run(env, token, [PHONE])

    result = outcome.offers[0]
    assert _sent(env) == ["/start", f"+{PHONE}", CODE], "the order the operator sells in by hand"
    assert result.handover_ack is True, result.detail
    assert result.quoted_price_cents == 110
    assert env["gw"].logged_out == [PHONE], "BOT - STAR pays only once our session is gone"
    assert [label for _p, _id, label in env["gw"].clicked] == ["You will get 1.10$"]
    with env["sf"]() as session:
        offer = session.scalar(select(Offer).where(Offer.account_phone == PHONE))
        transcript = session.scalar(select(Transcript).where(Transcript.offer_id == offer.id))
        assert CODE not in json.dumps(transcript.messages), "the digits never reach the record"


async def test_a_code_that_never_comes_closes_the_prompt_before_the_next_number(env):
    token = _seed(env, [PHONE, NEXT])
    chat = env["gw"].chat(PEER)
    chat.replies.update(
        {
            PHONE: [asks_for_the_code(PHONE)],
            NEXT: [asks_for_the_code(NEXT)],
            CODE: [receipt(NEXT)],
        }
    )
    chat.message_buttons[receipt(NEXT)] = ("You will get 1.10$", "Cancel")
    env["gw"].accounts[PHONE] = FakeAccount(login_code=None)
    env["gw"].accounts[NEXT] = FakeAccount(login_code=CODE)

    outcome = await _run(env, token, [PHONE, NEXT])

    sent = _sent(env)
    assert sent[: sent.index(f"+{NEXT}")] == ["/start", f"+{PHONE}", "/cancel", "/start"], sent
    by_phone = {o.phone: o for o in outcome.offers}
    assert by_phone[PHONE].handover_ack is False
    assert by_phone[NEXT].handover_ack is True, by_phone[NEXT].detail
    assert env["gw"].logged_out == [NEXT]


async def test_a_refusal_before_the_code_sends_no_cancel(env):
    token = _seed(env, [PHONE])
    env["gw"].chat(PEER).replies[PHONE] = [
        "- ⚠️ Error, the number capacity for this country is full!"
    ]
    env["gw"].accounts[PHONE] = FakeAccount(login_code=CODE)

    await _run(env, token, [PHONE])

    assert _sent(env) == ["/start", f"+{PHONE}"], "nothing was asked, so there is nothing to close"
    assert env["gw"].logged_out == []


# ----------------------------------------------------------------- an installation already seeded

BEFORE = "b6d1e8f3a9c2"
OLD_DIALOGUE = [
    {"step": "submit_account"},
    {"step": "await", "kind": "received", "timeout_s": 120},
    {"step": "capture", "field": "quoted_price"},
    {"step": "sign_out_required"},
    {"step": "classify"},
]


def _botstar_row(session, dialogue) -> int:
    buyer = Buyer(
        key="botstar",
        display_name="BOT - STAR",
        bot_handle="@STTAR1_BOT",
        peer_id=PEER,
        active=True,
        transport=Transport.BOT_CHAT,
        commands={"start": "/start", "cancel": "/cancel", "confirm_button": "You will get"},
        dialogue=dialogue,
        verification_seconds=12 * 3600,
        notes="Sometimes asks for the login code instead of a sign-out, when it holds no "
        "session for the number yet.",
    )
    session.add(buyer)
    session.flush()
    return buyer.id


@pytest.mark.every_migration
def test_the_migration_teaches_an_installation_already_seeded():
    schema.run_upgrade(schema.alembic_config(), BEFORE)
    with session_scope() as session:
        buyer_id = _botstar_row(session, OLD_DIALOGUE)

    schema.run_upgrade(schema.alembic_config())

    with session_scope() as session:
        buyer = session.get(Buyer, buyer_id)
        assert buyer.dialogue == BOTSTAR.dialogue
        assert buyer.expects_otp is True
        assert buyer.commands["close_code_prompt"] == "/cancel"
        assert buyer.commands["confirm_button"] == "You will get"
        assert "Always asks for the login code first" in buyer.notes
        assert buyer.verification_seconds == 25 * 3600


@pytest.mark.every_migration
def test_the_migration_leaves_a_changed_dialogue_alone():
    mine = [{"step": "submit_account"}, {"step": "classify"}]
    schema.run_upgrade(schema.alembic_config(), BEFORE)
    with session_scope() as session:
        buyer_id = _botstar_row(session, mine)

    schema.run_upgrade(schema.alembic_config())

    with session_scope() as session:
        buyer = session.get(Buyer, buyer_id)
        assert buyer.dialogue == mine
        assert "close_code_prompt" not in buyer.commands
