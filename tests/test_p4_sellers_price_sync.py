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


def test_channels_only_reads_the_channel_but_never_asks_the_bot(data_dir) -> None:
    """The near-realtime path (SESSION §60): channels are re-read every couple of minutes, but
    the bot is asked only on the hourly pass. So `channels_only=True` must read the channel and
    parse its prices while sending the bot nothing."""
    from app.server.infra.telegram import Message
    from app.server.services.price_sync import sync_all

    _key, channel_peer = _seed_buyer_and_seller(with_channel=True)
    assert channel_peer is not None

    fake = FakeGateway()
    fake.add_chat(555, handle="@tglion", replies={"/list": ["this bot must not be asked"]})
    fake.chat(channel_peer).history = [
        Message(id=1, peer_id=channel_peer, text="🇺🇿+998–UZ: 0.40$ x25", at="")
    ]
    set_gateway(fake)
    try:
        report = asyncio.run(sync_all(actor="test", channels_only=True))
    finally:
        set_gateway(None)

    # The bot was never asked.
    assert report.asked == []
    assert (555, "/list") not in fake.sent
    # But the channel was read and parsed.
    with session_scope() as session:
        rows = {row.country_iso: row for row in session.scalars(select(BuyerCountryPrice)).all()}
    assert "uz" in rows and rows["uz"].price_cents == 40


def test_the_near_realtime_pass_reads_only_what_is_new(data_dir) -> None:
    """The minute-cadence channel pass reads *incrementally* (SESSION §61): a channel that has
    been read before is re-read only from just before its last post, so the poll costs one small
    page and never replays months of history. An 8-day-old post already on the board is not read
    again; a post from ten seconds ago is."""
    from datetime import UTC, datetime, timedelta

    from app.server.infra.telegram import Message
    from app.server.services.price_sync import sync_all

    _key, channel_peer = _seed_buyer_and_seller(with_channel=True)
    assert channel_peer is not None
    now = datetime.now(UTC)
    with session_scope() as session:
        session.scalar(select(BuyerChannel)).last_post_at = now  # it has been read before

    def stamp(when: datetime) -> str:
        return when.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"

    fake = FakeGateway()
    fake.add_chat(555, handle="@tglion", replies={"/list": ["unused on a channels-only pass"]})
    fake.chat(channel_peer).history = [
        Message(
            id=1,
            peer_id=channel_peer,
            text="+7 | 🇷🇺 | Russia | 1.4$",
            at=stamp(now - timedelta(days=8)),
        ),
        Message(
            id=2,
            peer_id=channel_peer,
            text="+39 | 🇮🇹 | Italy | 0.70$",
            at=stamp(now - timedelta(seconds=10)),
        ),
    ]
    set_gateway(fake)
    try:
        asyncio.run(sync_all(actor="test", channels_only=True))
    finally:
        set_gateway(None)

    with session_scope() as session:
        seen = {row.country_iso for row in session.scalars(select(BuyerCountryPrice)).all()}
    assert "it" in seen  # the fresh post was read
    assert "ru" not in seen  # the 8-day-old post was not replayed


def test_buyer_books_are_mirrored_per_connected_account(data_dir) -> None:
    """A buyer keeps a separate account per operator Telegram, so its books are read *per
    connected account* (SESSION §63): ``sync_buyer_books`` asks TG-Lion's ``/settings`` / TG GET's
    ``/account`` through each account and tags the mirror with the one it came through — which is
    what lets the Buyers card show the account the operator picked. And it asks only an account
    with an observed route to the buyer (its scan saw the bot), never a cold-open."""
    from app.server.domain.states import ConversationScanStatus, ConversationType
    from app.server.infra.models import AccountConversation, BuyerBalanceRow, ConversationScan
    from app.server.services.price_sync import sync_buyer_books

    with session_scope() as session:
        buyer = Buyer(
            key="tglion",
            display_name="TG-LioN | API",
            bot_handle="@tglion",
            peer_id=555,
            commands={"start": "/start", "prices": "/list", "settings": "/settings"},
            active=True,
            live_runs_enabled=False,
        )
        seller = SellerAccount(
            phone="447700900123",
            authorized=True,
            active=True,
            session_path=str(Path("ignored-by-the-fake.session")),
            label="operator",
        )
        session.add_all([buyer, seller])
        session.flush()
        seller_id = seller.id
        # The observed route: this account's scan saw the buyer's bot. Without it, the account
        # is not asked at all.
        scan = ConversationScan(
            seller_account_id=seller_id, status=ConversationScanStatus.COMPLETED
        )
        session.add(scan)
        session.flush()
        session.add(
            AccountConversation(
                seller_account_id=seller_id,
                scan_id=scan.id,
                external_conversation_id=555,
                conversation_type=ConversationType.BOT,
                title="TG-Lion",
            )
        )

    settings_reply = "\n".join(
        [
            "Hello, here are your account details:",
            "Account ID: 8852742852",
            "Rank: VIP1",
            "Total sell: [17 account]",
            "Balance sell | 2.30 USD",
        ]
    )
    fake = FakeGateway()
    fake.add_chat(555, handle="@tglion", replies={"/settings": [settings_reply]})
    set_gateway(fake)
    try:
        report = asyncio.run(sync_buyer_books(actor="test"))
    finally:
        set_gateway(None)

    assert "tglion" in report.balances
    assert (555, "/settings") in fake.sent
    with session_scope() as session:
        row = session.scalar(select(BuyerBalanceRow).order_by(BuyerBalanceRow.id.desc()))
    assert row is not None
    assert row.seller_account_id == seller_id  # tagged with the account it was read through
    assert row.account_id == 8852742852
    assert row.balance_cents == 230  # "Balance sell | 2.30 USD"
    assert row.sold_count == 17  # "Total sell: [17 account]"
    assert row.rank == "VIP1"


def test_buyer_books_skip_an_account_with_no_route_to_the_buyer(data_dir) -> None:
    """No observed route, no ask: an account whose scan never saw the buyer's bot is not
    cold-messaged, so nothing is stored for it — even though the buyer does expose /settings."""
    from app.server.infra.models import BuyerBalanceRow
    from app.server.services.price_sync import sync_buyer_books

    with session_scope() as session:
        session.add(
            Buyer(
                key="tglion",
                display_name="TG-LioN | API",
                bot_handle="@tglion",
                peer_id=555,
                commands={"start": "/start", "prices": "/list", "settings": "/settings"},
                active=True,
                live_runs_enabled=False,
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
        # No AccountConversation, so no observed route from this account to the buyer.

    fake = FakeGateway()
    fake.add_chat(
        555, handle="@tglion", replies={"/settings": ["Account ID: 1\nBalance sell | 1$"]}
    )
    set_gateway(fake)
    try:
        report = asyncio.run(sync_buyer_books(actor="test"))
    finally:
        set_gateway(None)

    assert report.balances == []
    assert (555, "/settings") not in fake.sent
    with session_scope() as session:
        assert session.scalar(select(BuyerBalanceRow)) is None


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
#
# Driven through the fake gateway, like every other Telegram path in the suite. The seller
# login used to be the one place the tests had to monkeypatch ``telethon.TelegramClient``
# itself; the seller half of the port closed that, so ``set_gateway`` reaches it now too.


@pytest.fixture()
def seller_gateway(data_dir):
    """A fake Telegram installed as the gateway, with the login flow ready to script."""
    fake = FakeGateway()
    set_gateway(fake)
    yield fake
    set_gateway(None)


def _dialog(peer_id: int, **kwargs):
    from app.server.infra.telegram.gateway import DialogMeta

    return DialogMeta(peer_id=peer_id, **kwargs)


def test_a_login_runs_phone_then_code_then_connected(seller_gateway) -> None:
    from app.server.services import sellers

    started = asyncio.run(sellers.start_login("+44 7700 900123"))
    assert started["status"] == "code_sent"
    assert started["phone"] == "447700900123", "spaces are stripped, + is not stored"
    assert "login_id" in started

    done = asyncio.run(sellers.submit_code(started["login_id"], "1 2 3 4 5"))
    assert done["status"] == "connected"
    assert done["telegram_user_id"] == 4242
    assert done["username"] == "operator"

    seller = seller_gateway.sellers["447700900123"]
    assert seller.codes_seen == ["12345"], "the code is normalised and used exactly once"
    assert seller.closed >= 1, "the login session is closed when the conversation ends"

    with session_scope() as session:
        row = session.query(SellerAccount).one()  # type: ignore[attr-defined]
        assert row.phone == "447700900123"
        assert row.authorized is True
        assert row.active is True
        assert row.label == "Md. Rakib"


def test_the_login_code_is_never_written_anywhere(seller_gateway) -> None:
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


def test_a_two_step_account_is_asked_for_its_password(seller_gateway) -> None:
    from app.server.services import sellers

    seller_gateway.set_seller("447700900123", login="needs_password", password_hint="the usual one")
    started = asyncio.run(sellers.start_login("+447700900123"))
    stage = asyncio.run(sellers.submit_code(started["login_id"], "12345"))

    assert stage["status"] == "password_needed"
    assert stage["hint"] == "the usual one"

    done = asyncio.run(sellers.submit_password(started["login_id"], "correct horse"))
    assert done["status"] == "connected"

    seller = seller_gateway.sellers["447700900123"]
    assert seller.passwords_seen == ["correct horse"]
    assert sellers._pending == {}, "the password is not kept after it is used"


def test_a_wrong_code_can_be_retried_without_starting_over(seller_gateway) -> None:
    from app.server.services import sellers

    seller_gateway.set_seller("447700900123", login="bad_code")
    started = asyncio.run(sellers.start_login("+447700900123"))

    with pytest.raises(sellers.LoginError):
        asyncio.run(sellers.submit_code(started["login_id"], "00000"))

    assert started["login_id"] in sellers._pending, "the attempt survives a typo"

    seller_gateway.sellers["447700900123"].login = "ok"
    done = asyncio.run(sellers.submit_code(started["login_id"], "12345"))
    assert done["status"] == "connected"


def test_an_expired_code_ends_the_attempt(seller_gateway) -> None:
    from app.server.services import sellers

    seller_gateway.set_seller("447700900123", login="expired")
    started = asyncio.run(sellers.start_login("+447700900123"))

    with pytest.raises(sellers.LoginExpired):
        asyncio.run(sellers.submit_code(started["login_id"], "12345"))

    assert started["login_id"] not in sellers._pending


def test_an_unknown_login_id_is_expired_not_a_crash(seller_gateway) -> None:
    from app.server.services import sellers

    with pytest.raises(sellers.LoginExpired):
        asyncio.run(sellers.submit_code("never-existed", "12345"))


def test_a_nonsense_number_is_refused_before_telegram_is_called(seller_gateway) -> None:
    from app.server.services import sellers

    with pytest.raises(sellers.LoginError):
        asyncio.run(sellers.start_login("not-a-number"))
    assert seller_gateway.seller_calls == [], "Telegram was never contacted"


def test_dialogs_are_classified_and_private_chats_are_skipped(seller_gateway) -> None:
    from app.server.services import sellers

    seller_gateway.set_seller(
        "447700900123",
        conversations=[
            _dialog(555, is_user=True, is_bot=True, title="TG-Lion", username="tglion"),
            _dialog(
                777, is_channel=True, title="Lion prices", username="lionprices", participants=1200
            ),
            _dialog(888, is_group=True, title="Sellers chat"),
            _dialog(999, is_user=True, title="Mum"),
        ],
    )
    started = asyncio.run(sellers.start_login("+447700900123"))
    done = asyncio.run(sellers.submit_code(started["login_id"], "12345"))

    kinds = {dialog["title"]: dialog["kind"] for dialog in done["dialogs"]}
    assert kinds == {"TG-Lion": "bot", "Lion prices": "channel", "Sellers chat": "group"}
    assert "Mum" not in kinds, "private conversations are not our business"
    assert done["dialogs"][0]["kind"] == "bot", "bots sort first — they are what becomes a buyer"


def test_connecting_the_same_number_twice_is_refused(seller_gateway) -> None:
    from app.server.domain.errors import ConflictError
    from app.server.services import sellers

    started = asyncio.run(sellers.start_login("+447700900123"))
    asyncio.run(sellers.submit_code(started["login_id"], "12345"))

    with pytest.raises(ConflictError):
        asyncio.run(sellers.start_login("+447700900123"))


def test_a_dead_session_lists_no_dialogs_and_says_why(client, seller_gateway) -> None:
    """The defect that rendered an authorisation failure as an empty account.

    A seller signed out from another device answers ``whoami`` with ``dead``; the dialogs
    endpoint must return 409 *no longer authorised* — a real error the picker draws — not an
    empty list a reader mistakes for "this account has no bots".
    """
    from app.server.infra.telegram import VerifyOutcome
    from app.server.services import sellers

    _unlock(client)
    started = asyncio.run(sellers.start_login("+447700900123"))
    asyncio.run(sellers.submit_code(started["login_id"], "12345"))

    # The session is later revoked elsewhere.
    seller_gateway.set_seller("447700900123", outcome=VerifyOutcome.DEAD)
    response = client.get("/api/v1/sellers/447700900123/dialogs")
    assert response.status_code == 409, response.text
    assert "no longer authorised" in response.json()["detail"].lower()


# ==================================================================== the API


def _unlock(client) -> None:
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


def test_a_bot_from_the_chat_list_becomes_an_inactive_buyer(client, seller_gateway) -> None:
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


def test_attaching_a_channel_needs_a_buyer_to_attach_it_to(client, seller_gateway) -> None:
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


def test_disconnecting_forgets_locally_and_does_not_sign_out(client, seller_gateway) -> None:
    from app.server.services import sellers

    _unlock(client)
    started = asyncio.run(sellers.start_login("+447700900123"))
    asyncio.run(sellers.submit_code(started["login_id"], "12345"))

    response = client.delete(
        "/api/v1/sellers/447700900123", headers={"X-Requested-With": "tg-sell"}
    )
    assert response.status_code == 200, response.text
    assert seller_gateway.logged_out == [], "your own account is never signed out from here"


def test_the_seller_response_carries_a_masked_number(client, seller_gateway) -> None:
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
