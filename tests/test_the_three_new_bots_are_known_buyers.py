"""@TgCheetahAPI_bot, @ELITETGBOT and @SuperReceiverBot are buyers the app knows.

The owner, 2026-12-26: *"in buyer page all add these three new buyer"*. *Add buyer* had a preset for
each since October, written before anybody had opened the bots. Each bot's own menu, read that day,
said otherwise:

* Cheetah's menu is TG-LioN's, word for word. Its preset had no price command, so it would have had
  no prices, and said its accounts are not signed out, which is what TG-LioN pays for.
* Elite and SuperReceiver were set up as BOT - STAR: asked for ``/coin``, which neither has, and
  Elite for ``/cap`` where its menu says ``/caps``. Their menus and greeting are TG GET's.

So the three are seeds like the first four, and a template is made from its seed and cannot drift.
None of them has been sold to yet: live runs are off until the owner turns them on.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.server.api.routes.sellers import attach
from app.server.api.schemas import AddBuyerFromDialogRequest, BuyerCreate
from app.server.domain.buyer_messages import EventKind, parse_event
from app.server.domain.classifier import DEFAULT_MARKERS
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import (
    Buyer,
    BuyerChannel,
    BuyerCountryPrice,
    BuyerMarker,
    SellerAccount,
)
from app.server.infra.telegram import Message
from app.server.infra.telegram.gateway import FloodWait
from app.server.schema import ensure_schema
from app.server.services import buyers, manual_sales, notifications, price_sync, pricing

#: What each bot's own menu and channel say, read on 2026-12-26.
READ = {
    "tg_cheetah": ("@TgCheetahAPI_bot", 8381784431, "/list", None),
    "elite_tg": ("@ELITETGBOT", 8670601969, "/caps", 3788365452),
    "super_receiver": ("@SuperReceiverBot", 7962661231, "/cap", 2642743109),
}


@pytest.fixture
def session():
    ensure_schema()
    with session_scope() as opened:
        buyers.seed_buyers(opened)
        yield opened


@pytest.mark.parametrize("key", READ)
def test_it_is_on_the_buyers_page_pinned_and_with_live_selling_off(session, key):
    handle, peer, prices, channel = READ[key]
    buyer = buyers.get_buyer(session, key)
    assert (buyer.bot_handle, buyer.peer_id) == (handle, peer)
    assert buyer.active and not buyer.live_runs_enabled and not buyer.supports_automated_settlement
    assert buyer.commands["prices"] == prices
    assert "wallet" not in buyer.commands and "confirm_button" not in buyer.commands
    assert buyer.expects_otp and buyer.requires_sign_out
    assert session.scalar(select(BuyerMarker).where(BuyerMarker.buyer_id == buyer.id)) is not None
    if channel:
        assert buyers.known_price_channels(session)[channel] == key


def test_the_first_four_stay_first():
    assert [seed.key for seed in buyers.SEEDS] == ["tglion", "tg_get2", "newone", "botstar", *READ]


def test_cheetah_is_spoken_to_as_tg_lion_is(session):
    lion, cheetah = (buyers.get_buyer(session, key) for key in ("tglion", "tg_cheetah"))
    assert cheetah.commands == lion.commands and cheetah.dialogue == lion.dialogue
    assert cheetah.verification_seconds == lion.verification_seconds
    assert DEFAULT_MARKERS["tg_cheetah"] == DEFAULT_MARKERS["tglion"]
    assert "/sell" in manual_sales.entry_hint(cheetah)


def test_a_template_is_its_buyer_and_not_a_copy_of_it():
    for key in ("tglion", "tg_get2", "botstar"):
        seed = next(seed for seed in buyers.SEEDS if seed.key == key)
        template = buyers.BUYER_TEMPLATES[key]
        assert template["commands"] == seed.commands
        assert template["dialogue"] == seed.dialogue
        assert template["requires_sign_out"] is seed.requires_sign_out
        assert template["verification_seconds"] == seed.verification_seconds


def test_a_buyer_added_by_hand_before_is_not_added_twice():
    ensure_schema()
    with session_scope() as session:
        buyers.create_buyer(session, {"key": "elite", "bot_handle": "ELITETGBOT"})
        buyers.seed_buyers(session)
        same = [b.key for b in buyers.list_buyers(session) if b.peer_id == READ["elite_tg"][1]]
        assert same == ["elite"]


def test_a_buyer_that_was_deleted_stays_deleted_and_comes_back_whole_when_it_is_added(session):
    buyers.delete_buyer(session, "super_receiver")
    buyers.seed_buyers(session)
    assert session.scalar(select(Buyer).where(Buyer.key == "super_receiver")) is None

    # By its handle alone: the app knows this bot, whatever template was chosen.
    again = buyers.create_buyer(
        session, {"key": "tgin", "bot_handle": "@superreceiverbot", "template_key": "botstar"}
    )
    assert (again.peer_id, again.commands["prices"]) == (READ["super_receiver"][1], "/cap")
    assert "confirm_button" not in again.commands
    channel = session.scalar(select(BuyerChannel).where(BuyerChannel.buyer_id == again.id))
    assert channel.channel_peer_id == READ["super_receiver"][3]
    assert not again.live_runs_enabled and not again.supports_automated_settlement


def test_a_known_bot_met_in_a_chat_list_is_added_whole(session):
    session.add(SellerAccount(phone="8801600000000", authorized=True, active=True))
    session.flush()
    buyers.delete_buyer(session, "elite_tg")
    peer = READ["elite_tg"][1]
    bot = AddBuyerFromDialogRequest(kind="bot", peer_id=peer, title="bot")
    attach("8801600000000", bot, session, "operator")
    again = buyers.get_buyer(session, "elite_tg")
    assert (again.peer_id, again.commands["prices"], again.active) == (peer, "/caps", False)
    assert again.dialogue


@pytest.mark.parametrize(
    "greeting",
    [
        "🖐︙Welcome Somebody\n\n- You must subscribe to the official bot channel to use the bot 📢\n"
        "🙋‍♂️ ⁞ Click the button below to verify",
        "🖐 Hello Dear\n\n⚠️ You must joined this channels below to using this bot , Thank you! (:",
        "⚠️ you must join the following channel",
    ],
)
def test_a_bot_that_wants_its_channel_joined_first_is_taking_nothing(greeting):
    event = parse_event(greeting)
    assert event is not None and event.kind is EventKind.UNAVAILABLE
    assert "join" in event.detail and "maintenance" not in event.detail


def test_the_greeting_after_that_is_only_a_greeting():
    ready = "- 🤖 Welcome to the Accounts Bot! .\n- 📥 Send your default account to start ."
    assert parse_event(ready) is None
    # An advert for a channel is not a door that is shut.
    assert parse_event("Join our channel for prices: you can subscribe any time") is None


# ------------------------------------------------------------------------ added from the page


def test_what_the_page_does_not_say_is_taken_from_the_bot(session):
    """The route filled in *no commands* and *no sign-out* for whatever was not said, and those won
    over the template: every buyer added from the page was without its price command."""
    from app.server.api.routes.buyers import create_buyer

    buyers.delete_buyer(session, "elite_tg")
    # What a form still had ticked from another template is not this bot's either.
    said = BuyerCreate(
        key="elite_tg",
        display_name="Elite",
        bot_handle="@ELITETGBOT",
        requires_sign_out=False,
        requires_2fa_password=True,
        verification_seconds=3600,
    )
    known = create_buyer(said, session, "operator")
    assert known.requires_sign_out is True and known.commands["prices"] == "/caps"
    assert known.requires_2fa_password is False and known.verification_seconds == 24 * 3600

    said = BuyerCreate(
        key="like_star", display_name="Like Star", bot_handle="@like_star", template_key="botstar"
    )
    new = create_buyer(said, session, "operator")
    assert new.commands == next(s for s in buyers.SEEDS if s.key == "botstar").commands
    assert new.requires_sign_out is True


def test_the_channel_of_a_buyer_under_another_key_is_its_own():
    ensure_schema()
    with session_scope() as session:
        elite = buyers.create_buyer(session, {"key": "elite", "bot_handle": "ELITETGBOT"})
        session.query(BuyerChannel).filter(BuyerChannel.buyer_id == elite.id).delete()
        buyers.seed_buyers(session)
        assert buyers.known_price_channels(session)[READ["elite_tg"][3]] == "elite"


def test_the_notes_quote_no_other_bot(session):
    for key in ("elite_tg", "super_receiver", "tg_cheetah"):
        assert "send the default account" not in buyers.get_buyer(session, key).notes


# --------------------------------------------------------- new, and with no price to give yet


class _Says:
    """A connected account whose bot answers with this, or with nothing."""

    def __init__(self, text: str = "") -> None:
        self.text = text

    async def send(self, peer, text):
        return SimpleNamespace(id=1)

    async def await_reply(self, peer, after_id, timeout_s, quiet_s=0):
        return [Message(id=2, peer_id=1, text=self.text, at="")] if self.text else []


JOIN = "You must subscribe to the official bot channel to use the bot"


@pytest.mark.parametrize("said", ["", JOIN])
def test_a_new_buyer_that_gives_no_price_does_not_turn_the_pass_red(session, said):
    """One error marks the whole pass FAILED, and these three answer nothing until their channel is
    joined: every hour would have been red beside four buyers whose prices had just come in."""
    targets = {t["key"]: {**t, "channels": []} for t in price_sync._price_targets(session)}
    session.commit()
    report = price_sync.SyncReport()
    asyncio.run(price_sync._ask(_Says(said), targets["elite_tg"], report, actor="test"))
    assert report.errors == []
    assert [s.split(":")[0] for s in report.skipped] == ["elite_tg"], "said, with its reason"


@pytest.mark.parametrize(
    ("raised", "is_error"),
    [
        (ValueError("Could not find the input entity for PeerUser(user_id=1)"), False),
        (TimeoutError("no answer in time"), True),
    ],
)
def test_only_a_bot_never_opened_is_excused_and_not_a_fault(session, raised, is_error):

    class _Raises(_Says):
        async def send(self, peer, text):
            raise raised

    targets = {t["key"]: t for t in price_sync._price_targets(session)}
    session.commit()
    report = price_sync.SyncReport()
    asyncio.run(price_sync._ask(_Raises(), targets["elite_tg"], report, actor="test"))
    assert (len(report.errors), len(report.skipped)) == ((1, 0) if is_error else (0, 1))


def test_a_wait_telegram_asks_for_is_the_accounts_and_no_buyers_error(session):
    """A new buyer is no reason to be quiet about it: the wait leaves `_ask` whole, and the pass
    ends through it with the figure on the account (`sync_all`)."""

    class _Waits(_Says):
        async def send(self, peer, text):
            raise FloodWait("Telegram is asking us to wait 30s.", retry_after_s=30)

    targets = {t["key"]: t for t in price_sync._price_targets(session)}
    session.commit()
    report = price_sync.SyncReport()
    with pytest.raises(FloodWait):
        asyncio.run(price_sync._ask(_Waits(""), targets["elite_tg"], report, actor="test"))
    assert (report.errors, report.skipped) == ([], [])


def test_a_buyer_that_gave_prices_before_or_sells_live_is_still_an_error(session):
    elite = buyers.get_buyer(session, "elite_tg")
    pricing.ingest_price_list(session, elite, "- $0.60 |  +971 ( AE )", source="channel")
    buyers.set_live_runs(session, "super_receiver", True)
    session.commit()
    targets = {t["key"]: {**t, "channels": []} for t in price_sync._price_targets(session)}
    for key in ("elite_tg", "super_receiver"):
        report = price_sync.SyncReport()
        asyncio.run(price_sync._ask(_Says(JOIN), targets[key], report, actor="test"))
        assert len(report.errors) == 1 and "join its channel" in report.errors[0]


def test_the_bell_names_a_buyer_whose_prices_are_old_and_not_the_new_ones(session):
    def stale() -> list[str]:
        return [n["detail"] for n in notifications.collect(session) if n["key"] == "stale_prices"]

    session.query(BuyerCountryPrice).delete()
    assert stale() == [], "nothing has gone stale where nothing was ever read"

    lion = buyers.get_buyer(session, "tglion")
    pricing.ingest_price_list(session, lion, "- $0.60 |  +971 ( AE )", source="channel")
    session.flush()
    session.query(BuyerCountryPrice).update({"observed_at": utcnow() - timedelta(days=9)})
    assert len(stale()) == 1 and "TG-LioN" in stale()[0] and "Cheetah" not in stale()[0]
