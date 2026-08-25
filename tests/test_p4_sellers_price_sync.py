"""The operator's own accounts, and the prices that come through them.

Two features under test, and one rule shared between them: **nothing here can sell
anything**. The login flow signs in and reads a chat list; the sync sends a price command
and reads text. Neither touches inventory, and a test below asserts that by counting what
the fake gateway was asked to do.

The login is exercised against a stand-in for Telethon's client rather than the real one —
the point of the tests is the conversation the service runs (code sent, code accepted, 2FA
branch, expiry, single use), which is ours, not Telegram's.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from sqlalchemy import select

from app.server.domain.price_parsers import parse_line, parse_price_list
from app.server.domain.states import Capacity
from app.server.infra.db import session_scope
from app.server.infra.models import Buyer, BuyerChannel, BuyerCountryPrice, SellerAccount
from app.server.infra.telegram import set_gateway
from app.server.infra.telegram.fake import FakeGateway

# ============================================================== quantity parsing

# A buyer that publishes a quantity is telling you the size of the opportunity, not just
# its price. Several shapes are accepted because NewOne's exact wording is not captured
# yet (Q5); each of these was written down from a real channel post or an obvious variant.


@pytest.mark.parametrize(
    "line,expected",
    [
        ("🇺🇿+998–UZ: 0.40$ x25", 25),
        ("🇺🇿+998–UZ: 0.40$ (40 pcs)", 40),
        ("🇺🇿+998–UZ: 0.40$ need 12", 12),
        ("🇺🇿+998–UZ: 0.40$ qty: 30", 30),
        ("🇺🇿+998–UZ: 0.40$ — 8 accounts", 8),
        ("🇽🇰XK +383 → $1 x5", 5),
        ("+7 | 🇷🇺 | Russia | x25 | 1.4$", 25),
    ],
)
def test_quantity_is_read_from_every_format(line: str, expected: int) -> None:
    quote = parse_line(line)
    assert quote is not None, line
    assert quote.qty_wanted == expected


def test_a_missing_quantity_is_unknown_not_zero() -> None:
    """ "Not published" and "none wanted" are different facts, and only one of them
    should stop us offering."""
    quote = parse_line("🇺🇿+998–UZ: 0.40$")
    assert quote is not None
    assert quote.qty_wanted is None
    assert quote.capacity is not Capacity.FULL


def test_zero_wanted_means_full() -> None:
    quote = parse_line("🇺🇿+998–UZ: 0.40$ x0")
    assert quote is not None
    assert quote.qty_wanted == 0
    assert quote.capacity is Capacity.FULL


def test_the_cents_of_a_price_are_not_read_as_a_quantity() -> None:
    """The regression this guards: searching the whole line finds the 40 in ``0.40$``."""
    quote = parse_line("🇺🇿+998–UZ: 0.40$")
    assert quote is not None
    assert quote.price_cents == 40
    assert quote.qty_wanted is None


def test_quantity_survives_a_whole_list() -> None:
    text = "\n".join(
        [
            "🇺🇿+998–UZ: 0.40$ x25",
            "🇰🇬+996–KG: 0.80$ → Full",
            "🇷🇺+7–RU: 1.40$ qty 3",
        ]
    )
    result = parse_price_list(text)
    quantities = {quote.country_iso: quote.qty_wanted for quote in result.quotes}
    assert quantities["uz"] == 25
    assert quantities["ru"] == 3
    assert quantities["kg"] is None  # full, and no number published


# ================================================================== price sync


def _seed_buyer_and_seller(*, with_channel: bool = False) -> tuple[str, int | None]:
    """One active buyer with a price command, and a connected seller to read through."""
    with session_scope() as session:
        buyer = Buyer(
            key="tglion",
            display_name="TG-Lion",
            bot_handle="@tglion",
            peer_id=555,
            commands={"start": "/start", "prices": "/list"},
            active=True,
            live_runs_enabled=False,
        )
        session.add(buyer)
        session.flush()

        channel_peer = None
        if with_channel:
            channel_peer = 777
            session.add(
                BuyerChannel(
                    buyer_id=buyer.id,
                    channel_peer_id=channel_peer,
                    title="Lion prices",
                    joined=True,
                    active=True,
                )
            )

        session.add(
            SellerAccount(
                phone="447700900123",
                authorized=True,
                active=True,
                session_path=str(Path("ignored-by-the-fake.session")),
                label="operator",
            )
        )
        session.flush()
        return buyer.key, channel_peer


def test_sync_asks_each_buyer_and_stores_what_comes_back(data_dir) -> None:
    from app.server.services.price_sync import sync_all

    _seed_buyer_and_seller()

    fake = FakeGateway()
    fake.add_chat(
        555, handle="@tglion", replies={"/list": ["🇺🇿+998–UZ: 0.40$ x25\n🇷🇺+7–RU: 1.40$"]}
    )
    set_gateway(fake)
    try:
        report = asyncio.run(sync_all(actor="test"))
    finally:
        set_gateway(None)

    assert report.asked == ["tglion"]
    assert report.parsed == 2
    assert report.errors == []
    assert (555, "/list") in fake.sent

    with session_scope() as session:
        rows = {
            row.country_iso: row
            for row in session.query(BuyerCountryPrice).all()  # type: ignore[attr-defined]
        }
    assert rows["uz"].price_cents == 40
    assert rows["uz"].qty_wanted == 25
    assert rows["ru"].price_cents == 140
    assert rows["ru"].qty_wanted is None


def test_sync_clicks_the_sell_button_when_the_price_command_asks_for_a_menu(data_dir) -> None:
    """TG-Lion's `/list` replies *Select price list type: Sell | Buy*; the payout list only
    arrives after the Sell button is pressed."""
    from app.server.services.price_sync import sync_all

    _seed_buyer_and_seller()

    fake = FakeGateway()
    fake.add_chat(555, handle="@tglion", replies={"/list": ["Select price list type: Sell | Buy"]})
    fake.add_button(
        555,
        "Select price list type: Sell | Buy",
        buttons=("Sell", "Buy"),
        responses={"Sell": ["🇺🇿+998–UZ: 0.40$ x25\n🇷🇺+7–RU: 1.40$"]},
    )
    set_gateway(fake)
    try:
        report = asyncio.run(sync_all(actor="test"))
    finally:
        set_gateway(None)

    # The Sell button was actually pressed on the price-type prompt.
    assert any(peer == 555 and label == "Sell" for (peer, _msg, label) in fake.clicked), (
        f"the Sell button was not pressed: {fake.clicked}"
    )
    assert report.asked == ["tglion"]
    assert report.parsed == 2
    assert report.errors == []

    with session_scope() as session:
        rows = {
            row.country_iso: row
            for row in session.query(BuyerCountryPrice).all()  # type: ignore[attr-defined]
        }
    assert rows["uz"].price_cents == 40
    assert rows["uz"].qty_wanted == 25
    assert rows["ru"].price_cents == 140


def test_sync_presses_the_menu_button_the_bot_actually_labels(data_dir) -> None:
    """The press is matched on the literal label, so we must send the bot's own wording.

    A menu offering *We buy from you* has to be pressed with that string; pressing a
    hard-coded "Sell" hits nothing and the payout list never arrives.
    """
    from app.server.services.price_sync import sync_all

    _seed_buyer_and_seller()

    fake = FakeGateway()
    fake.add_chat(555, handle="@tglion", replies={"/list": ["Which list?"]})
    fake.add_button(
        555,
        "Which list?",
        buttons=("We buy from you", "We sell to you"),
        responses={"We buy from you": ["🇺🇿+998–UZ: 0.40$"]},
    )
    set_gateway(fake)
    try:
        report = asyncio.run(sync_all(actor="test"))
    finally:
        set_gateway(None)

    assert [label for (_peer, _msg, label) in fake.clicked] == ["We buy from you"]
    assert report.errors == []
    assert report.parsed == 1


def test_a_deep_link_button_is_pressed_by_sending_the_command_it_encodes() -> None:
    """Half of TG-Lion's keyboard is links, not callbacks.

    *Sell* is `t.me/TGLionAPI_bot?start=<payload>`, which is why every press shows in the
    chat as a bare `/start` with the payload hidden — and why a typed `/start` returns the
    account menu instead. Telethon hands a URL button back rather than following it, so the
    press has to become the message the link stands for.
    """
    from app.server.infra.telegram.telethon_gateway import _deep_link_command

    assert _deep_link_command("https://t.me/TGLionAPI_bot?start=sell_list") == "/start sell_list"
    assert _deep_link_command("t.me/TGLionAPI_bot?start=") == "/start"
    assert _deep_link_command("https://t.me/TGLionAPI_bot?startapp=prices") == "/start prices"

    # Anything that is not this bot answering with a command is left alone.
    assert _deep_link_command("https://binance.com/pay") is None
    assert _deep_link_command("https://t.me/TGLion_API") is None
    assert _deep_link_command("") is None


def test_the_sell_account_button_is_not_treated_as_a_price_menu(data_dir) -> None:
    """*Sell Account* is not *Sell*, and pressing it starts a sale.

    On TG-Lion's main menu that button opens the sell dialogue — the bot answers "Send
    phone number" and waits for an account. A price refresh pressed it on 2026-08-25 and
    read the prompt as the price list: no prices, and no complaint either.
    """
    from app.server.services import price_sync

    assert "sell account" not in price_sync._PRICE_BUTTON_ALIASES

    _seed_buyer_and_seller()

    fake = FakeGateway()
    fake.add_chat(555, handle="@tglion", replies={"/list": ["TG-Lion - Buy and Sell Accounts"]})
    fake.add_button(
        555,
        "TG-Lion - Buy and Sell Accounts",
        buttons=("Sell Account", "Buy Account", "Payout money"),
        responses={"Sell Account": ["Send phone number"]},
    )
    set_gateway(fake)
    try:
        report = asyncio.run(price_sync.sync_all(actor="test"))
    finally:
        set_gateway(None)

    assert fake.clicked == [], f"a price refresh must not open the sell dialogue: {fake.clicked}"
    assert report.parsed == 0


def test_a_reply_with_no_price_in_it_is_an_error_not_a_silence(data_dir) -> None:
    """The failure that hid for a day: TG-Lion's `/start` returns the account menu, which
    has no `$` anywhere. Nothing parsed, so nothing was stored; nothing *looked* like a
    price, so nothing was flagged. The buyer just read "never" beside a full column."""
    from app.server.services.price_sync import sync_all

    _seed_buyer_and_seller()

    fake = FakeGateway()
    fake.add_chat(
        555,
        handle="@tglion",
        replies={"/list": ["- TG-Lion - Buy and Sell Accounts -\n- Your rank | VIP1"]},
    )
    set_gateway(fake)
    try:
        report = asyncio.run(sync_all(actor="test"))
    finally:
        set_gateway(None)

    assert report.parsed == 0
    assert report.asked == [], "a buyer that answered with no prices was not really asked"
    assert len(report.errors) == 1
    assert "no line in the reply was a price" in report.errors[0]


def test_sync_uses_the_first_reply_when_there_is_no_menu(data_dir) -> None:
    """A buyer answering the price command directly (no inline menu) is unchanged: the first
    reply is the price list."""
    from app.server.services.price_sync import sync_all

    _seed_buyer_and_seller()

    fake = FakeGateway()
    fake.add_chat(555, replies={"/list": ["🇺🇿+998–UZ: 0.40$"]})
    set_gateway(fake)
    try:
        report = asyncio.run(sync_all(actor="test"))
    finally:
        set_gateway(None)

    assert fake.clicked == [], "no menu, so nothing should be clicked"
    assert report.parsed == 1
    assert report.errors == []


def test_sync_reads_a_price_channel_and_takes_the_newest_post_that_parses(data_dir) -> None:
    """A gift post or an announcement between price lists must not blank the table."""
    from app.server.services.price_sync import sync_all

    _seed_buyer_and_seller(with_channel=True)

    fake = FakeGateway()
    fake.add_chat(555, handle="@tglion", replies={"/list": ["🇺🇿+998–UZ: 0.40$"]})
    channel = fake.add_chat(777, handle="@lionprices")
    from app.server.infra.telegram import Message

    channel.history.extend(
        [
            Message(id=1, peer_id=777, text="🇷🇺+7–RU: 1.00$ x5", at=""),
            Message(id=2, peer_id=777, text="Happy new year everyone 🎉", at=""),
            Message(id=3, peer_id=777, text="🇷🇺+7–RU: 1.60$ x40", at=""),
        ]
    )
    set_gateway(fake)
    try:
        report = asyncio.run(sync_all(actor="test"))
    finally:
        set_gateway(None)

    assert report.listened, "the channel should have produced prices"

    with session_scope() as session:
        russia = (
            session.query(BuyerCountryPrice)  # type: ignore[attr-defined]
            .filter(BuyerCountryPrice.country_iso == "ru")
            .one()
        )
        assert russia.price_cents == 160, "the newest parsable post wins"
        assert russia.qty_wanted == 40


def test_a_channel_that_posts_one_country_at_a_time_is_read_whole(data_dir) -> None:
    """Both real price channels post a single country per message.

    Stopping at the newest post that parsed therefore recorded exactly one country and
    called the channel read — NewOne had 25 countries on offer and one row in the table.
    """
    from app.server.services.price_sync import sync_all

    _seed_buyer_and_seller(with_channel=True)

    fake = FakeGateway()
    fake.add_chat(555, handle="@tglion", replies={"/list": ["🇺🇿+998–UZ: 0.40$"]})
    channel = fake.add_chat(777, handle="@lionprices")
    from app.server.infra.telegram import Message

    channel.history.extend(
        [
            Message(id=1, peer_id=777, text="+964 | Iraq | 2.85$ | 🇮🇶", at=""),
            Message(id=2, peer_id=777, text="Withdrawal requests accepted.", at=""),
            Message(id=3, peer_id=777, text="+380 | Ukraine | 1.60$ | 🇺🇦", at=""),
            Message(id=4, peer_id=777, text="+964 | Iraq | 2.00$ | 🇮🇶", at=""),
        ]
    )
    set_gateway(fake)
    try:
        asyncio.run(sync_all(actor="test"))
    finally:
        set_gateway(None)

    with session_scope() as session:
        rows = {
            row.country_iso: row.price_cents
            for row in session.query(BuyerCountryPrice)  # type: ignore[attr-defined]
            .filter(BuyerCountryPrice.source == "channel")
            .all()
        }
    assert rows == {"iq": 200, "ua": 160}, "every post in the window, newest price per country"


def test_replaying_a_channel_does_not_invent_price_drops(data_dir) -> None:
    """A channel is months of price *changes*.

    Ingesting each post as its own list walks every country through its own history and
    raises a "fell 38%" alert at each step, for moves that happened weeks ago. The window is
    read as one list, so a country is written once and only a real change since the last
    pass is worth reporting.
    """
    from app.server.infra.models import PriceAlert
    from app.server.services.price_sync import sync_all

    _seed_buyer_and_seller(with_channel=True)

    fake = FakeGateway()
    fake.add_chat(555, handle="@tglion", replies={"/list": ["🇺🇿+998–UZ: 0.40$"]})
    channel = fake.add_chat(777, handle="@lionprices")
    from app.server.infra.telegram import Message

    # Germany, three times over a month: 1.30 -> 0.80 -> 1.00. Only the last is the price.
    channel.history.extend(
        [
            Message(id=1, peer_id=777, text="+49 | 🇩🇪 | Germany | 1.30$", at=""),
            Message(id=2, peer_id=777, text="+49 | 🇩🇪 | Germany | 0.80$", at=""),
            Message(id=3, peer_id=777, text="+49 | 🇩🇪 | Germany | 1$", at=""),
        ]
    )
    set_gateway(fake)
    try:
        report = asyncio.run(sync_all(actor="test"))
    finally:
        set_gateway(None)

    assert report.errors == []
    with session_scope() as session:
        germany = (
            session.query(BuyerCountryPrice)  # type: ignore[attr-defined]
            .filter(BuyerCountryPrice.country_iso == "de")
            .one()
        )
        drops = (
            session.query(PriceAlert)  # type: ignore[attr-defined]
            .filter(PriceAlert.code == "price_drop")
            .count()
        )
    assert germany.price_cents == 100, "the newest post is the price"
    assert drops == 0, "the 1.30 -> 0.80 step is history, not news"


def test_a_stale_channel_post_never_beats_todays_answer(data_dir) -> None:
    """A channel is months of announcements; the command is what the buyer pays today.

    Replaying the whole window is right for a buyer whose channel is its only price source,
    and wrong the moment a complete list exists: TG-Lion posted Kazakhstan at 1$ in August
    and now pays 0.70, so reading the channel last restored a price the buyer had changed.
    """
    from app.server.services.price_sync import sync_all

    _seed_buyer_and_seller(with_channel=True)

    fake = FakeGateway()
    fake.add_chat(
        555,
        handle="@tglion",
        replies={"/list": ["🇰🇿+7–KZ: 0.70$\n🇺🇿+998–UZ: 0.40$"]},
    )
    channel = fake.add_chat(777, handle="@lionprices")
    from app.server.infra.telegram import Message

    channel.history.append(Message(id=1, peer_id=777, text="+7 | 🇰🇿 | Kazakhstan | 1$", at=""))
    set_gateway(fake)
    try:
        report = asyncio.run(sync_all(actor="test"))
    finally:
        set_gateway(None)

    assert report.errors == []
    with session_scope() as session:
        row = (
            session.query(BuyerCountryPrice)  # type: ignore[attr-defined]
            .filter(BuyerCountryPrice.country_iso == "kz")
            .one()
        )
    assert row.price_cents == 70, "the command answered today; the channel post is history"
    assert row.source == "command"


def test_sync_without_a_connected_account_says_so_rather_than_failing(data_dir) -> None:
    from app.server.services.price_sync import sync_all

    with session_scope() as session:
        session.add(
            Buyer(
                key="tglion",
                display_name="TG-Lion",
                bot_handle="@tglion",
                peer_id=555,
                commands={"prices": "/list"},
                active=True,
            )
        )

    fake = FakeGateway()
    set_gateway(fake)
    try:
        report = asyncio.run(sync_all(actor="test"))
    finally:
        set_gateway(None)

    assert report.parsed == 0
    assert any("no Telegram account is connected" in line for line in report.skipped)
    assert fake.sent == [], "nothing should have been sent"


def test_sync_never_signs_anything_out(data_dir) -> None:
    """The rule that matters: reading prices cannot destroy an account."""
    from app.server.services.price_sync import sync_all

    _seed_buyer_and_seller(with_channel=True)

    fake = FakeGateway()
    fake.add_chat(555, replies={"/list": ["🇺🇿+998–UZ: 0.40$"]})
    fake.add_chat(777)
    set_gateway(fake)
    try:
        asyncio.run(sync_all(actor="test"))
    finally:
        set_gateway(None)

    assert fake.logged_out == []


def test_an_unreadable_reply_keeps_the_old_price(data_dir) -> None:
    """**B29**: a failed parse is reported; it never overwrites a good price."""
    from app.server.services.price_sync import sync_all

    _seed_buyer_and_seller()

    fake = FakeGateway()
    chat = fake.add_chat(555, replies={"/list": ["🇺🇿+998–UZ: 0.40$"]})
    set_gateway(fake)
    try:
        asyncio.run(sync_all(actor="test"))
        chat.replies["/list"] = ["🇺🇿+998–XX: 0.90$"]
        report = asyncio.run(sync_all(actor="test"))
    finally:
        set_gateway(None)

    with session_scope() as session:
        uz = (
            session.query(BuyerCountryPrice)  # type: ignore[attr-defined]
            .filter(BuyerCountryPrice.country_iso == "uz")
            .one()
        )
    assert uz.price_cents == 40, "the good price survived an unreadable list"
    assert report.unreadable >= 1


# ================================================================ the login flow


class _FakeMe:
    id = 4242
    username = "operator"
    first_name = "Md."
    last_name = "Rakib"


class _SentCode:
    phone_code_hash = "hash-from-telegram"


class _FakeDialogEntity:
    def __init__(self, peer_id: int, *, bot=False, broadcast=False, username=None, members=None):
        self.id = peer_id
        self.bot = bot
        self.broadcast = broadcast
        self.username = username
        self.participants_count = members
        self.verified = False


class _FakeDialog:
    def __init__(self, entity, name, *, is_group=False, is_user=False):
        self.entity = entity
        self.name = name
        self.is_group = is_group
        self.is_user = is_user


class FakeTelegramClient:
    """Stands in for Telethon's client. Records what it was asked, so the tests can assert
    the code was used exactly once and never stored."""

    instances: list[FakeTelegramClient] = []
    #: what ``sign_in`` should do: "ok", "needs_password", "bad_code", "expired"
    behaviour = "ok"

    def __init__(self, session_path, api_id, api_hash):
        self.session_path = str(session_path)
        self.authorized = False
        self.codes_seen: list[str] = []
        self.passwords_seen: list[str] = []
        self.disconnected = False
        FakeTelegramClient.instances.append(self)

    async def connect(self):
        return None

    async def disconnect(self):
        self.disconnected = True

    async def is_user_authorized(self):
        return self.authorized

    async def get_me(self):
        return _FakeMe()

    async def send_code_request(self, phone):
        self.code_requested_for = phone
        return _SentCode()

    async def sign_in(self, phone=None, code=None, phone_code_hash=None, password=None):
        from telethon import errors as tg_errors

        if password is not None:
            self.passwords_seen.append(password)
            if FakeTelegramClient.behaviour == "bad_password":
                raise tg_errors.PasswordHashInvalidError(request=None)
            self.authorized = True
            return _FakeMe()

        self.codes_seen.append(code or "")
        if FakeTelegramClient.behaviour == "needs_password":
            raise tg_errors.SessionPasswordNeededError(request=None)
        if FakeTelegramClient.behaviour == "bad_code":
            raise tg_errors.PhoneCodeInvalidError(request=None)
        if FakeTelegramClient.behaviour == "expired":
            raise tg_errors.PhoneCodeExpiredError(request=None)
        self.authorized = True
        return _FakeMe()

    async def __call__(self, request):
        class _Password:
            hint = "the usual one"

        return _Password()

    async def iter_dialogs(self, limit=300):
        for dialog in (
            _FakeDialog(_FakeDialogEntity(555, bot=True, username="tglion"), "TG-Lion"),
            _FakeDialog(
                _FakeDialogEntity(777, broadcast=True, username="lionprices", members=1200),
                "Lion prices",
            ),
            _FakeDialog(_FakeDialogEntity(888), "Sellers chat", is_group=True),
            _FakeDialog(_FakeDialogEntity(999), "Mum", is_user=True),
        ):
            yield dialog


@pytest.fixture()
def fake_telethon(monkeypatch: pytest.MonkeyPatch):
    import telethon

    FakeTelegramClient.instances = []
    FakeTelegramClient.behaviour = "ok"
    monkeypatch.setattr(telethon, "TelegramClient", FakeTelegramClient)
    yield FakeTelegramClient
    FakeTelegramClient.instances = []
    FakeTelegramClient.behaviour = "ok"


def test_a_login_runs_phone_then_code_then_connected(data_dir, fake_telethon) -> None:
    from app.server.services import sellers

    started = asyncio.run(sellers.start_login("+44 7700 900123"))
    assert started["status"] == "code_sent"
    assert started["phone"] == "447700900123", "spaces are stripped, + is not stored"
    assert "login_id" in started

    done = asyncio.run(sellers.submit_code(started["login_id"], "1 2 3 4 5"))
    assert done["status"] == "connected"
    assert done["telegram_user_id"] == 4242
    assert done["username"] == "operator"

    client = fake_telethon.instances[0]
    assert client.codes_seen == ["12345"], "the code is normalised and used exactly once"
    assert client.disconnected, "the client is closed when the conversation ends"

    with session_scope() as session:
        row = session.query(SellerAccount).one()  # type: ignore[attr-defined]
        assert row.phone == "447700900123"
        assert row.authorized is True
        assert row.label == "Md. Rakib"


def test_the_login_code_is_never_written_anywhere(data_dir, fake_telethon) -> None:
    """The one rule that would be expensive to get wrong (**I7**)."""
    from app.server.services import sellers

    started = asyncio.run(sellers.start_login("+447700900123"))
    asyncio.run(sellers.submit_code(started["login_id"], "54321"))

    # Nothing in the row, and nothing in the audit trail, contains the code.
    with session_scope() as session:
        from app.server.infra.models import AuditEvent

        blob = repr(session.query(SellerAccount).one().__dict__)  # type: ignore[attr-defined]
        blob += repr([event.__dict__ for event in session.query(AuditEvent).all()])  # type: ignore[attr-defined]
    assert "54321" not in blob

    # And the pending registry is empty, so it is not held in memory either.
    assert sellers._pending == {}


def test_a_two_step_account_is_asked_for_its_password(data_dir, fake_telethon) -> None:
    from app.server.services import sellers

    fake_telethon.behaviour = "needs_password"
    started = asyncio.run(sellers.start_login("+447700900123"))
    stage = asyncio.run(sellers.submit_code(started["login_id"], "12345"))

    assert stage["status"] == "password_needed"
    assert stage["hint"] == "the usual one"

    fake_telethon.behaviour = "ok"
    done = asyncio.run(sellers.submit_password(started["login_id"], "correct horse"))
    assert done["status"] == "connected"

    client = fake_telethon.instances[0]
    assert client.passwords_seen == ["correct horse"]
    assert sellers._pending == {}, "the password is not kept after it is used"


def test_a_wrong_code_can_be_retried_without_starting_over(data_dir, fake_telethon) -> None:
    from app.server.services import sellers

    fake_telethon.behaviour = "bad_code"
    started = asyncio.run(sellers.start_login("+447700900123"))

    with pytest.raises(sellers.LoginError):
        asyncio.run(sellers.submit_code(started["login_id"], "00000"))

    assert started["login_id"] in sellers._pending, "the attempt survives a typo"

    fake_telethon.behaviour = "ok"
    done = asyncio.run(sellers.submit_code(started["login_id"], "12345"))
    assert done["status"] == "connected"


def test_an_expired_code_ends_the_attempt(data_dir, fake_telethon) -> None:
    from app.server.services import sellers

    fake_telethon.behaviour = "expired"
    started = asyncio.run(sellers.start_login("+447700900123"))

    with pytest.raises(sellers.LoginExpired):
        asyncio.run(sellers.submit_code(started["login_id"], "12345"))

    assert started["login_id"] not in sellers._pending


def test_an_unknown_login_id_is_expired_not_a_crash(data_dir, fake_telethon) -> None:
    from app.server.services import sellers

    with pytest.raises(sellers.LoginExpired):
        asyncio.run(sellers.submit_code("never-existed", "12345"))


def test_a_nonsense_number_is_refused_before_telegram_is_called(data_dir, fake_telethon) -> None:
    from app.server.services import sellers

    with pytest.raises(sellers.LoginError):
        asyncio.run(sellers.start_login("not-a-number"))
    assert fake_telethon.instances == [], "Telegram was never contacted"


def test_dialogs_are_classified_and_private_chats_are_skipped(data_dir, fake_telethon) -> None:
    from app.server.services import sellers

    started = asyncio.run(sellers.start_login("+447700900123"))
    done = asyncio.run(sellers.submit_code(started["login_id"], "12345"))

    kinds = {dialog["title"]: dialog["kind"] for dialog in done["dialogs"]}
    assert kinds == {"TG-Lion": "bot", "Lion prices": "channel", "Sellers chat": "group"}
    assert "Mum" not in kinds, "private conversations are not our business"
    assert done["dialogs"][0]["kind"] == "bot", "bots sort first — they are what becomes a buyer"


def test_connecting_the_same_number_twice_is_refused(data_dir, fake_telethon) -> None:
    from app.server.domain.errors import ConflictError
    from app.server.services import sellers

    started = asyncio.run(sellers.start_login("+447700900123"))
    asyncio.run(sellers.submit_code(started["login_id"], "12345"))

    with pytest.raises(ConflictError):
        asyncio.run(sellers.start_login("+447700900123"))


# ==================================================================== the API


def _unlock(client):
    response = client.post(
        "/api/v1/auth/unlock",
        json={"passphrase": "test-passphrase-123"},
        headers={"X-Requested-With": "tg-sell"},
    )
    assert response.status_code == 200


def test_seller_endpoints_need_an_unlocked_session(client) -> None:
    for method, path in (
        ("get", "/api/v1/sellers"),
        ("post", "/api/v1/sellers/login/start"),
        ("get", "/api/v1/sellers/447700900123/dialogs"),
    ):
        response = getattr(client, method)(
            path,
            **({"json": {"phone": "+447700900123"}} if method == "post" else {}),
            headers={"X-Requested-With": "tg-sell"},
        )
        assert response.status_code in (401, 403), f"{path} answered {response.status_code}"


def test_a_bot_from_the_chat_list_becomes_an_inactive_buyer(client, fake_telethon) -> None:
    """Anything added this way starts switched off: no markers, no live runs, sells
    nothing until someone reviews a transcript."""
    from app.server.services import sellers

    _unlock(client)
    started = asyncio.run(sellers.start_login("+447700900123"))
    asyncio.run(sellers.submit_code(started["login_id"], "12345"))

    response = client.post(
        "/api/v1/sellers/447700900123/attach",
        json={"peer_id": 555, "kind": "bot", "title": "TG-Lion", "username": "tglion"},
        headers={"X-Requested-With": "tg-sell"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "buyer_added"

    with session_scope() as session:
        buyer = session.query(Buyer).filter(Buyer.peer_id == 555).one()  # type: ignore[attr-defined]
        assert buyer.active is False
        assert buyer.live_runs_enabled is False
        assert buyer.markers == [] if hasattr(buyer, "markers") else True


def test_attaching_a_channel_needs_a_buyer_to_attach_it_to(client, fake_telethon) -> None:
    from app.server.services import sellers

    _unlock(client)
    started = asyncio.run(sellers.start_login("+447700900123"))
    asyncio.run(sellers.submit_code(started["login_id"], "12345"))

    response = client.post(
        "/api/v1/sellers/447700900123/attach",
        json={"peer_id": 777, "kind": "channel", "title": "Lion prices"},
        headers={"X-Requested-With": "tg-sell"},
    )
    assert response.status_code == 409, response.text
    assert "which buyer" in response.json()["detail"].lower()


def test_disconnecting_forgets_locally_and_does_not_sign_out(client, fake_telethon) -> None:
    from app.server.services import sellers

    _unlock(client)
    started = asyncio.run(sellers.start_login("+447700900123"))
    asyncio.run(sellers.submit_code(started["login_id"], "12345"))

    fake = FakeGateway()
    set_gateway(fake)
    try:
        response = client.delete(
            "/api/v1/sellers/447700900123", headers={"X-Requested-With": "tg-sell"}
        )
    finally:
        set_gateway(None)

    assert response.status_code == 200, response.text
    assert fake.logged_out == [], "your own account is never signed out from here"


def test_the_seller_response_carries_a_masked_number(client, fake_telethon) -> None:
    from app.server.services import sellers

    _unlock(client)
    started = asyncio.run(sellers.start_login("+447700900123"))
    asyncio.run(sellers.submit_code(started["login_id"], "12345"))

    rows = client.get("/api/v1/sellers").json()
    assert len(rows) == 1
    assert rows[0]["phone_masked"] != rows[0]["phone"]
    assert "900123" not in rows[0]["phone_masked"]


# ========================================================== what needs a person


def test_unreviewed_offers_are_the_ones_waiting_on_a_person(client) -> None:
    """A settled sale is not "unreviewed" just because nobody signed it off.

    Filtering on ``reviewed_at`` alone counted every completed sale, so the Sell screen
    claimed two dozen replies were waiting when three were. What a person actually has to
    look at is a reply the classifier could not place, or an offer that ended flagged.
    """
    from app.server.domain.states import OfferState, Verdict
    from app.server.infra.models import Buyer, Offer

    _unlock(client)

    with session_scope() as session:
        # The app seeds its buyers on startup; use one of those rather than a duplicate key.
        buyer = session.query(Buyer).first()  # type: ignore[attr-defined]
        assert buyer is not None

        # Settled and paid for: nobody reviews these, and nobody needs to.
        for index in range(4):
            session.add(
                Offer(
                    account_phone=f"99800000{index:04d}",
                    buyer_id=buyer.id,
                    state=OfferState.SETTLED,
                    verdict=Verdict.SOLD,
                    price_cents=40,
                )
            )
        # A reply nobody could place.
        session.add(
            Offer(
                account_phone="998000009999",
                buyer_id=buyer.id,
                state=OfferState.CLASSIFIED,
                verdict=Verdict.UNKNOWN,
            )
        )
        # An offer that ended flagged.
        session.add(
            Offer(
                account_phone="998000008888",
                buyer_id=buyer.id,
                state=OfferState.NEEDS_ATTENTION,
                verdict=Verdict.SOLD,
            )
        )

    rows = client.get("/api/v1/offers", params={"unreviewed": True}).json()
    phones = {row["phone_masked"] for row in rows}

    assert len(rows) == 2, f"expected the two that need a person, got {len(rows)}"
    assert all(
        "SOLD" not in str(row["state"]).upper() or row["state"] == "needs_attention" for row in rows
    )
    assert len(phones) == 2


# ------------------------------------------------------ exits, checked properly


def test_a_lapsed_subscription_is_reported_as_rejected_not_merely_dead(
    data_dir, monkeypatch
) -> None:
    """A TCP connect cannot tell a working exit from one whose subscription has lapsed —
    the exit still listens, so it passes. The stored verdict must say *which* it was."""
    from app.server.infra.models import Proxy
    from app.server.services import proxies as proxy_service

    monkeypatch.setattr(
        proxy_service,
        "probe",
        lambda _proxy, timeout_s=0: proxy_service.ProxyProbe(
            False, "auth_failed", "the exit rejected the credentials"
        ),
    )

    with session_scope() as session:
        session.add(Proxy(kind="socks5", host="gate.example", port=1000, username="u"))

    with session_scope() as session:
        results = proxy_service.check_all(session)
        assert [r.ok for r in results] == [False]

    with session_scope() as session:
        row = session.scalar(select(Proxy))
        assert row.last_code == "auth_failed"
        assert "rejected" in row.last_detail
        # One clear answer from the exit is enough — waiting for three failures would make
        # a flat refusal look intermittent.
        assert row.health == "dead"
        assert row.fail_count == 1


def test_a_reachable_exit_clears_the_failure_reason(data_dir, monkeypatch) -> None:
    from app.server.infra.models import Proxy
    from app.server.services import proxies as proxy_service

    with session_scope() as session:
        session.add(
            Proxy(
                kind="socks5",
                host="gate.example",
                port=1000,
                health="dead",
                fail_count=4,
                last_code="auth_failed",
                last_detail="the exit rejected the credentials",
            )
        )

    monkeypatch.setattr(
        proxy_service,
        "probe",
        lambda _proxy, timeout_s=0: proxy_service.ProxyProbe(
            True, "reachable", "reached Telegram through the exit in 120 ms", 120
        ),
    )
    with session_scope() as session:
        proxy_service.check_all(session)

    with session_scope() as session:
        row = session.scalar(select(Proxy))
        assert row.health == "ok"
        assert row.fail_count == 0
        assert row.last_code == "reachable"
