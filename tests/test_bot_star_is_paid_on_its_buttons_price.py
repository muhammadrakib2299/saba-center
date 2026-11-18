"""BOT - STAR's price is on a button, and the run keeps the button.

Found by the audit of 2026-11-18 (finding 9, `bugs.md`, 2026-11-18). BOT - STAR answers a
number with its receipt and puts the offer on an inline button under it:

    🇹🇭 Account +66623499250 received!
    ❗️ To confirm the account, please log out
    then return to the bot and use the button below
    [ You will get 0.32$ ]

`parse_event` reads that price off the buttons when it is given them (`button_price_cents`).
The run never gave it them: the transcript kept each line's words and dropped its buttons, so
the receipt read back without a price, the sign-out it owes was skipped (*payment amount is
missing*) — and BOT - STAR pays only once our session is gone. And the confirm press after
the sign-out took the first *You will get* button in the chat, oldest first, which is another
number's whenever an older receipt is still on screen.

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

from app.server.config import Settings
from app.server.domain.states import (
    Availability,
    Liveness,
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
from app.server.infra.telegram import Message, PinnedPeer, set_gateway
from app.server.infra.telegram.fake import FakeAccount, FakeGateway
from app.server.infra.vault import Vault
from app.server.services.selling import (
    OfferOutcome,
    _confirm_after_sign_out,
    run_offers,
    seed_markers,
)
from app.server.services.settlement import issue_confirm_token

SELLER = "8801600000000"
PHONE = "66623499250"
OTHER = "66820937389"
PEER = 7791593059
BUTTON = "You will get"


def receipt(phone: str) -> str:
    """BOT - STAR's receipt, verbatim but for the number (2026-09-01)."""
    return (
        f"\U0001f1f9\U0001f1ed Account +{phone} received!\n"
        "❗️ To confirm the account, please log out\n"
        "then return to the bot and use the button below"
    )


@pytest.fixture
def env(monkeypatch):
    temp_dir = tempfile.mkdtemp(prefix="tgsell_botstar_button_")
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


def _seed(env) -> str:
    """One sellable account, one connected seller, and BOT - STAR as it is seeded."""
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
                country_iso="TH",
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
            key="botstar",
            display_name="BOT - STAR",
            bot_handle="@STTAR1_BOT",
            peer_id=PEER,
            active=True,
            live_runs_enabled=True,
            requires_sign_out=True,
            supports_automated_settlement=True,
            transport=Transport.BOT_CHAT,
            commands={"confirm_button": BUTTON},
            verification_seconds=12 * 3600,
            # The seeded script (`services/buyers.py`), with a short wait.
            dialogue=[
                {"step": "submit_account"},
                {"step": "await", "kind": "received", "timeout_s": 5},
                {"step": "capture", "field": "quoted_price"},
                {"step": "sign_out_required"},
                {"step": "classify"},
            ],
        )
        session.add(buyer)
        session.flush()
        assert seed_markers(session, buyer) > 0
        token, _ = issue_confirm_token(session, buyer_key="botstar", phones=[PHONE])
        session.commit()

    chat = gw.add_chat(PEER, handle="@STTAR1_BOT")
    chat.replies = {PHONE: [receipt(PHONE)]}
    chat.message_buttons[receipt(PHONE)] = ("You will get 0.32$", "Cancel")
    gw.accounts[PHONE] = FakeAccount()
    gw.set_seller(SELLER, authorized=True)
    return token


async def test_the_receipt_is_priced_off_its_button_and_the_sign_out_it_owes_happens(env):
    token = _seed(env)

    outcome = await run_offers(
        buyer_key="botstar",
        phones=[PHONE],
        dry_run=False,
        seller_phone=SELLER,
        actor="test",
        confirm_token=token,
    )

    result = outcome.offers[0]
    assert result.quoted_price_cents == 32, result.detail
    assert result.handover_ack is True, result.detail
    assert env["gw"].logged_out == [PHONE]
    with env["sf"]() as session:
        offer = session.scalar(select(Offer).where(Offer.account_phone == PHONE))
        assert offer.verdict is Verdict.UNKNOWN, "a receipt is an acknowledgement, not a credit"
        sale = session.scalar(select(Sale).where(Sale.offer_id == offer.id))
        assert sale is not None and sale.price_cents == 32
        # The evidence keeps what the buyer showed, not only what it wrote.
        transcript = session.scalar(select(Transcript).where(Transcript.offer_id == offer.id))
        said = [line for line in transcript.messages if line.get("direction") == "in"]
        assert said[0].get("buttons") == ["You will get 0.32$", "Cancel"]
    # And the press after the sign-out is this receipt's own button.
    assert [label for _peer, _id, label in env["gw"].clicked] == ["You will get 0.32$"]


class _Seller:
    """The chat as it stands after the sign-out, and a record of what was pressed."""

    def __init__(self, history: list[Message]) -> None:
        self._history = history
        self.clicked: list[tuple[int, str]] = []

    async def history(self, _peer, limit: int = 100, **_kwargs) -> list[Message]:
        return self._history[-limit:]

    async def click(self, _peer, message_id: int, label: str):
        self.clicked.append((message_id, label))


def _bubble(message_id: int, phone: str, price: str) -> Message:
    return Message(
        id=message_id,
        peer_id=PEER,
        text=receipt(phone),
        at="",
        buttons=(f"You will get {price}$", "Cancel"),
    )


@pytest.mark.parametrize(
    "history,pressed",
    [
        # Another number's receipt is still on screen, above this one's.
        ([_bubble(5, OTHER, "1.50"), _bubble(9, PHONE, "0.32")], (9, "You will get 0.32$")),
        # Another number's receipt landed after this one's.
        ([_bubble(9, PHONE, "0.32"), _bubble(12, OTHER, "1.50")], (9, "You will get 0.32$")),
        # This number was offered before: its newest receipt is the one that counts.
        ([_bubble(3, PHONE, "0.30"), _bubble(9, PHONE, "0.32")], (9, "You will get 0.32$")),
    ],
    ids=["another_numbers_older", "another_numbers_newer", "this_numbers_older"],
)
async def test_the_confirm_press_is_this_numbers_newest_button(history, pressed):
    seller = _Seller(history)
    result = OfferOutcome(phone=PHONE, verdict=Verdict.UNKNOWN)

    await _confirm_after_sign_out(seller, PinnedPeer(peer_id=PEER), BUTTON, result, run_id=1)

    assert seller.clicked == [pressed]


async def test_no_button_of_this_numbers_is_no_press():
    """Only another number's button is on screen: nothing is pressed, and the row says so."""
    seller = _Seller([_bubble(5, OTHER, "1.50")])
    result = OfferOutcome(phone=PHONE, verdict=Verdict.UNKNOWN)

    await _confirm_after_sign_out(seller, PinnedPeer(peer_id=PEER), BUTTON, result, run_id=1)

    assert seller.clicked == []
