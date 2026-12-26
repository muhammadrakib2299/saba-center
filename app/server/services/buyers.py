"""Buyer profiles — configuration, not code (**D17**).

The seed below is not a guess. Every peer id, command, transport and policy flag was read
from the operator's own Telegram on 2026-08-24 and is documented in
[`docs/BUYERS.md`](../../../docs/BUYERS.md). Two of them contradict what the inherited
documentation assumed: neither chat buyer uses ``/sell``.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..domain.errors import ConflictError, NotFoundError, ValidationError
from ..domain.states import Transport
from ..infra.db import utcnow
from ..infra.logging import get_logger
from ..infra.models import (
    AccountConversation,
    AuditEvent,
    Buyer,
    BuyerBalanceRow,
    BuyerChannel,
    BuyerCountryPrice,
    BuyerMarker,
    BuyerMessage,
    CountryCapacity,
    Offer,
    Sale,
    SellerAccount,
    SellRun,
)
from . import audit

log = get_logger("buyers")


@dataclass(frozen=True, slots=True)
class BuyerSeed:
    key: str
    display_name: str
    short_name: str
    """The name for a column too narrow for `display_name`. Not derived — *BOT - STAR* to
    *Bot star* is a rule, but *TG GET* to *Tg_gete* is a preference, and the operator edits it
    on the Buyers page."""
    bot_handle: str
    peer_id: int
    transport: Transport
    commands: dict
    active: bool
    requires_sign_out: bool = False
    signout_on_duplicate: bool = False
    """Whether a `duplicate` verdict may reach the one-way door (**B8**). True for the
    buyers whose duplicate wording has been observed to mean *we already hold this*;
    False where it only means *you have sent this before*, which is not a sale."""
    supports_automated_settlement: bool = True
    verification_seconds: int | None = None
    notes: str = ""
    channel: str = ""
    entry: str = ""
    price_source: str = ""
    dialogue: list = field(default_factory=list)
    channel_peer_id: int | None = None
    """The buyer's price channel, pinned by Telethon's **bare** channel id — `2335370166`, not
    the `-1002335370166` a `t.me` link shows. Known here so a connected account that already
    follows the channel gets it attached automatically when its chats are scanned, by exact id
    and never by title (**D38**). None when the channel's id has not been observed yet."""
    channel_title: str = ""
    channel_handle: str = ""
    """The channel's public `@name`, when it has one — a **resolution hint**, never an identity.

    A public channel can be read without joining it, but only if Telegram can be asked for it by
    name; a bare id needs an `access_hash` the account only has after seeing the channel
    somewhere. That is why the tglion price pull failed on an account that follows *TG-Liои
    Abouт новости* and not *TG-Liои We buy frом you*: nothing had ever cached the entity.

    Identity is still the id (**D9**, **B13**, **N1**). The handle is used to *find* the
    channel and the resolved id must match the pinned one, or the read is refused — a handle
    that resolves elsewhere is a hijack, not a routine update."""


_FIRST_FOUR: tuple[BuyerSeed, ...] = (
    BuyerSeed(
        key="tglion",
        display_name="TG-LioN | API",
        short_name="TG_Lion",
        bot_handle="@TGLionAPI_bot",
        peer_id=7407502440,
        transport=Transport.BOT_CHAT,
        # Read off the bot's own command menu on 2026-08-25. `/start` is the *main menu* and
        # nothing else — the earlier note claiming it returns the payout list was wrong, and
        # it is why this buyer showed no prices at all. The list is `/list` → press *Sell*.
        commands={
            "start": "/start",
            "sell": "/sell",
            "settings": "/settings",
            "prices": "/list",
            "withdraw": "/withdraw",
            "payment": "/payment",
        },
        active=True,
        # The buyer will not credit an account it cannot take over, and it takes it over the
        # moment it acknowledges the number. Observed on every completed sale: the operator
        # signed out by hand, and the money followed.
        requires_sign_out=True,
        # "Country wait time: 18 hrs" on the receipt, and the Congrats line lands about that
        # much later — +380969539213 was received 16:58 and credited 11:02 the next day.
        verification_seconds=18 * 3600,
        # Its duplicate wording ("Number already exists" / "the sent number is already
        # registered") was captured on 2026-09-01 and given a marker, so the verdict is now
        # honest. What it *means* is not established: it says the number is spent for this
        # buyer, not that the buyer holds the account — and DUPLICATE reaches the one-way
        # door. Off until a real run shows otherwise; one edit on the Buyers page to change.
        signout_on_duplicate=False,
        entry="/sell → 'Send phone number', then the number, then the login code",
        price_source="/list → Sell, and the @TGLion_API channel",
        channel="@TGLion_API",
        # Read off the operator's own account on 2026-08-28; the channel shows in a chat list
        # as "TG-Liои We buy frом you" — Cyrillic look-alikes in the title, which is exactly
        # why it is matched by id.
        channel_peer_id=2335370166,
        channel_title="TG-Lion — We buy from you",
        channel_handle="TGLion_API",
        notes=(
            "Confirms unprompted, one line per account: 'Congrats +<phone> Add 1$'. "
            "Rejects with 'Freeze +<phone> No Add' — a verdict the inherited audit never "
            "mentions. Refuses a full country at the door with 'This country is full', and "
            "asks for the cloud password with '-Send Password [two-step]' when the account "
            "has one. Publishes capacity inline in the price list as '→ Full'. Balance and "
            "rank via /settings. Half its keyboard is deep links, not callbacks: every "
            "press shows in the chat as a bare /start with the payload hidden."
        ),
        # Observed end to end on 2026-08-25: `/sell`, the prompt, the bare number, the login
        # code, the receipt. The *verdict* is not part of the run and must not be waited for
        # — it arrives up to 18 hours later, unprompted, and reconciliation reads it. What
        # the run waits for is the receipt, which comes in seconds.
        dialogue=[
            {"step": "send", "text": "/sell"},
            {"step": "await", "kind": "prompt", "timeout_s": 60},
            {"step": "submit_account"},
            # Wait to be *asked* before reading the code.
            #
            # TG-Lion answers the number with "[🇸🇷]-Send Code +<number>", and only then
            # starts the sign-in that makes Telegram send a code to the account. Reading
            # immediately after submitting therefore hunts for a code nobody has caused yet:
            # the first live run burned all three attempts in 120s and gave up seconds
            # before the request arrived (**§77**). TG GET's dialogue has had this step
            # since §24; TG-Lion's never did.
            {"step": "await", "kind": "code_requested", "timeout_s": 90},
            {"step": "read_otp"},
            {"step": "await", "kind": "received", "timeout_s": 180},
            {"step": "capture", "field": "quoted_price"},
            {"step": "capture", "field": "verification_deadline"},
            # Short on purpose. The receipt is the end of the run's part; the verdict is 18
            # hours away and reconciliation reads it. Waiting it out here would hold a
            # handed-over account signed in — the one state the buyer will not pay under —
            # and stall every account behind it in the batch.
            {"step": "await_final", "timeout_s": 45},
            {"step": "classify"},
        ],
    ),
    BuyerSeed(
        key="tg_get2",
        display_name="TG GET",
        short_name="Tg_gete",
        bot_handle="@tg_get2_bot",
        peer_id=7727979280,
        transport=Transport.BOT_CHAT,
        commands={"start": "/start", "account": "/account", "prices": "/cap", "cancel": "/cancel"},
        active=True,
        requires_sign_out=True,
        verification_seconds=3600,
        # Its duplicate wording ("Number already exists" / "the sent number is already
        # registered") was captured on 2026-09-01 and given a marker, so the verdict is now
        # honest. What it *means* is not established: it says the number is spent for this
        # buyer, not that the buyer holds the account — and DUPLICATE reaches the one-way
        # door. Off until a real run shows otherwise; one edit on the Buyers page to change.
        signout_on_duplicate=False,
        entry="send the account — /start answers 'To start, send the default account'",
        price_source="/cap",
        notes=(
            "Quotes the price at receipt and credits it minutes later, so an offer has two "
            "prices. Refuses to verify while our own session is live: 'you have an active "
            "session you haven't logged out from'. Verification window is per country — "
            "3600s typically, 21600s for +44. /account mirrors verified and unverified counts."
        ),
        # Observed 2026-08-25 (SESSION.md §24): the number is answered with "The code sent
        # to number +…", so the login code goes back before anything is quoted.
        dialogue=[
            # `/start` first, because a bot chat has no fresh start of its own.
            #
            # The conversation is where the last one left it, and the last one may have
            # been a withdrawal: on 2026-09-01 the first live run sent +4915905471498 into
            # a bot still waiting for a payout wallet, and got *"Sorry, this is not a valid
            # address USDT"* — the number read as an address. `entry` has said "/start
            # answers 'To start, send the default account'" since the buyer was first
            # recorded, and every worked sale in the 90-day transcript opens with it:
            # `/start` → `/sell` → `+number` → code. It is the reset, and it costs one
            # message.
            #
            # This is TG GET's opener, not the system's. Each bot has its own workflow,
            # wording and menu (**D17**) — TG-Lion opens with `/sell`, and a bot that wants
            # something else says so in its own dialogue, not in the interpreter.
            # `/start` is a *reset*, so the number cannot land in whatever flow the bot was
            # left in — and a reset is worth doing once per conversation, not once per number.
            # Repeating it cost a round trip before every account (2 s at best, 11 s on one of
            # the operator's own offers) to re-read a menu the run had already read.
            #
            # Skipping it for the rest is safe in a specific way: if the bot has drifted into
            # another flow, the number is answered with something the markers do not know,
            # `buyer_acknowledged` stays false and **no login code is sent**, so the account is
            # not handed over. That is the guard that held on 2026-09-01 when this bot was
            # sitting in its withdraw flow and called a phone number an invalid USDT address.
            {"step": "send", "text": "/start", "once_per_run": True},
            # Waited for, not fired and forgotten: the number must not overtake the reset.
            # It also gives the rehearsal something real to prove — that the seller account
            # reaches this bot, that the pinned peer is the right one, and what it says.
            {"step": "await", "kind": "prompt", "timeout_s": 20, "once_per_run": True},
            {"step": "submit_account"},
            {"step": "await", "kind": "code_requested", "timeout_s": 60},
            {"step": "read_otp"},
            {"step": "await", "kind": "received", "timeout_s": 120},
            {"step": "capture", "field": "quoted_price"},
            {"step": "capture", "field": "verification_deadline"},
            {"step": "sign_out_required"},
            # Was an hour, waiting for a credit this buyer will not send until we have
            # signed out. The sign-out now happens on the receipt, so there is nothing to
            # wait for here.
            {"step": "await_final", "timeout_s": 60},
            {"step": "classify"},
        ],
    ),
    BuyerSeed(
        key="newone",
        display_name="NewOne Receiver",
        short_name="New one",
        bot_handle="@Virtual_Nuumberr_bot",
        peer_id=6507648134,
        transport=Transport.MINI_APP,
        commands={"start": "/start"},
        active=True,
        supports_automated_settlement=False,
        # A completed `sign-in` is the hand-over: the buyer now holds a Telegram session for
        # the account and verifies it over the next 24 hours, which is exactly the window a
        # second live device spoils. Left at the default `False` while this buyer was
        # read-and-assist (**D20**) and nothing handed anything over automatically; §272 made
        # the hand-over real, so the standing instruction has to say so too — it is what parks
        # the number as *held, awaiting sign-out* instead of returning it to sellable stock.
        requires_sign_out=True,
        # A duplicate here is the buyer's `idempotency_key_reused` — *we already submitted
        # this number*. It does not prove the buyer holds the account, so a duplicate must
        # never reach the one-way door (**B8**). Same reasoning as the two chat buyers.
        signout_on_duplicate=False,
        # 24 hours, flat, counted from the moment of sale — stated by the operator on
        # 2026-08-28: "NewOne always takes 24 hours for number verification, it is fixed from
        # selling time". Unlike TG GET this does not vary by country, and unlike TG-Lion it is
        # not printed on a receipt we can capture, so it is seeded rather than parsed.
        #
        # It was null before, which is not "unknown" to the rest of the app — it means no
        # deadline, so a NewOne sale could never be late and nothing chased it.
        verification_seconds=24 * 3600,
        entry="＋ Sell account, inside the mini app",
        price_source="in-app, plus its own channel",
        channel="https://t.me/+MiVkVkSFEgxiZjlk",
        # *NewOne Receiver News* — the buyer's only price source, read off the operator's
        # own account on 2026-08-28.
        channel_peer_id=3962208686,
        channel_title="NewOne Receiver News",
        notes=(
            "A Telegram mini app with Balance / Pending / Income / Orders and levels. "
            "Read-and-assist in v1 (D20): the app produces a work list, the operator "
            "completes the sale, and the result is recorded against the offer. Automated "
            "settlement stays off until its API is observed rather than guessed."
        ),
    ),
    BuyerSeed(
        key="botstar",
        display_name="BOT - STAR",
        short_name="Bot start",
        bot_handle="@STTAR1_BOT",
        peer_id=7791593059,
        transport=Transport.BOT_CHAT,
        commands={
            "start": "/start",
            "cancel": "/cancel",
            "prices": "/cap",
            "help": "/help",
            "wallet": "/coin",
            # Not a command — the *stable half* of an inline button's label. This buyer
            # writes the offer into the button (`You will get 0.32$`), so the price cannot
            # be known before the receipt arrives and the run matches on the prefix. Kept
            # here because `commands` is already the per-buyer bag of named strings the run
            # looks up by name (`prices`, `settings`, `account`), and one string did not
            # justify a column.
            "confirm_button": "You will get",
            # Sent after an offer that leaves the bot's *"Enter the code"* prompt unanswered,
            # so the next number is not read as a wrong code (2026-12-09).
            "close_code_prompt": "/cancel",
        },
        active=True,
        requires_sign_out=True,
        # Read off the operator's own chat on 2026-09-01: seven numbers handed over at
        # 02:31–02:32 were all confirmed between 10:28 and 10:34 — a burst about eight hours
        # later. Seeded at 12h so a sale is not chased as late before this buyer has had its
        # normal amount of time; it is a deadline for *us*, not a promise from the bot.
        #
        # 25h since 2026-12-09. 174 confirmations on the operator's account came at about
        # 1h, 6–8h or 24h after the number — 25 of them (14%) past 12h, at 24.0–25.1h, and two
        # at 48h. At 12h every one of those rang the bell as overdue a day before it was.
        verification_seconds=25 * 3600,
        entry="send the number — /sell is not a command here, the bot echoes it back",
        price_source="/cap",
        channel="https://t.me/+WvuURnelU2kzM2Rk",
        notes=(
            "Reads the number, acknowledges it, and pays only once our session is gone: "
            "'To confirm the account, please log out then return to the bot and use the "
            "button below'. The button carries the price. So the receipt is the middle of "
            "the hand-over, not the end — sign out, then press. The credit arrives "
            "unprompted hours later and reconciliation reads it. 2FA must be OFF (the "
            "opposite of TG-Lion): it refuses the account until two-step is cancelled. "
            "Always asks for the login code first ('Enter the code sent to the number'), "
            "then edits that message into the receipt or a refusal once the code is in."
        ),
        # Mapped from 1,673 real messages (2026-06-03 → 09-01), and read again from 3,273 on
        # 2026-12-09 — which is where the first reading turned out to be wrong.
        #
        # There is no selling command: `/sell` is echoed back as unknown input, and the number
        # *is* the request. `/start` goes first, as the operator sent it before every number
        # (309 times): it answers *"Welcome to the account reception bot"* and takes the bot
        # out of a withdraw flow, where a number reads as *"not an address USDT"* (7×).
        #
        # **The bot always asks for the login code.** The first reading said it usually
        # answered the number with the receipt and only sometimes with *"Enter the code sent
        # to the number +…"*, so this dialogue had no `read_otp` — and no run could ever sell
        # here: the code it asks for never went, and the receipt never came. What the record
        # shows is an **edit**: the bot asks for the code, and when the code arrives it turns
        # that same bubble into the receipt (or *rejected due to spam*, *frozen*, *cancel
        # two-step*). A stored message keeps only its last words, so every receipt in the
        # record sits before the code that produced it — 143 times *number, receipt, code*,
        # and never once *number, code request, code*. The requests still standing are the
        # ones the operator abandoned with `/cancel`.
        #
        # An abandoned prompt outlives `/start`: the next number is read as a wrong code
        # (*"Error, the sent code is incorrect"*). `commands.close_code_prompt` closes it after
        # any offer that leaves one open (`DialogueInterpreter.close_open_code_prompt`).
        dialogue=[
            {"step": "send", "text": "/start"},
            {"step": "await", "kind": "prompt", "timeout_s": 20},
            {"step": "submit_account"},
            {"step": "await", "kind": "code_requested", "timeout_s": 60},
            {"step": "read_otp"},
            # The receipt arrives as an edit of the code request; `await_reply` hears edits.
            {"step": "await", "kind": "received", "timeout_s": 120},
            {"step": "capture", "field": "quoted_price"},
            # A flag, not an action: the actual sign-out is settlement's, after the sale is
            # written and the archive verified. The button is pressed after that — see
            # `commands.confirm_button` and the confirm step in `run_offers`.
            {"step": "sign_out_required"},
            {"step": "classify"},
        ],
        # "⚠️ ⚠️ Error, the number is already registered." is the single most common reply
        # in the whole transcript (30×), and it is ambiguous: it means this number has been
        # submitted before, not that this buyer bought it. `DUPLICATE` reaches the one-way
        # door, so until a real run shows what it means here, a duplicate must not be able
        # to destroy a credential. Settlement honours this and refuses.
        signout_on_duplicate=False,
    ),
)


def _built_like(like: str, **own: Any) -> BuyerSeed:
    """A buyer whose bot is another's under a new name: the same script and commands, its own facts.

    Selling by itself starts off on both counts, as it does for a buyer added by hand.
    """
    base = next(seed for seed in _FIRST_FOUR if seed.key == like)
    own.setdefault("commands", dict(base.commands))
    return replace(
        base,
        dialogue=[dict(step) for step in base.dialogue],
        supports_automated_settlement=False,
        **{
            "channel": "",
            "channel_peer_id": None,
            "channel_title": "",
            "channel_handle": "",
            # What the other bot answers to /start is not this one's word.
            "entry": "",
            **own,
        },
    )


#: Added on 2026-12-26 at the owner's word, from what each bot's own menu, greeting and channel say
#: (docs/BUYERS.md). **No sale with any of them has been seen**: the script and the wording are the
#: bot's they are built like, and the first sale is made by hand.
_THREE_MORE: tuple[BuyerSeed, ...] = (
    _built_like(
        "tglion",
        key="tg_cheetah",
        display_name="TG-Cheetah | API",
        short_name="Cheetah",
        bot_handle="@TgCheetahAPI_bot",
        peer_id=8381784431,
        price_source="/list → Sell",
        notes=(
            "Its menu is TG-LioN's, command for command, so it is spoken to the same way. It did "
            "not answer /start on 2026-12-26, and its channel @TGCheetahAPI had no posts."
        ),
    ),
    _built_like(
        "tg_get2",
        key="elite_tg",
        display_name="bot elite tg",
        short_name="Elite",
        bot_handle="@ELITETGBOT",
        peer_id=8670601969,
        commands={"start": "/start", "account": "/account", "prices": "/caps", "cancel": "/cancel"},
        # The longest its channel prints beside a price; most countries are 1 to 6 hours. A sale
        # is not called late before the buyer's own time for it is over.
        verification_seconds=24 * 3600,
        entry="send the account — once its channel is joined it says so itself",
        price_source="/caps, and its channel",
        channel="http://t.me/+tjDkDx9nBXUwY2Q0",
        channel_peer_id=3788365452,
        channel_title="bot elite tg",
        notes=(
            "Takes nothing from a Telegram account that has not joined its channel: 'You must "
            "subscribe to the official bot channel', then the button *Verify subscription*."
        ),
    ),
    _built_like(
        "tg_get2",
        key="super_receiver",
        display_name="TGIN BOT (Super Receiver)",
        short_name="Super",
        bot_handle="@SuperReceiverBot",
        peer_id=7962661231,
        verification_seconds=6 * 3600,
        price_source="/cap, and the @TGINHQ channel",
        channel="@TGINHQ",
        channel_peer_id=2642743109,
        channel_title="TGIN BOT CHANNEL",
        channel_handle="TGINHQ",
        notes=(
            "Takes nothing from a Telegram account that has not joined its channel: 'You must "
            "joined this channels below', then the button *Check Join*."
        ),
    ),
)

SEEDS: tuple[BuyerSeed, ...] = (*_FIRST_FOUR, *_THREE_MORE)


def seed_for_handle(handle: str | None) -> BuyerSeed | None:
    """The buyer the app knows by this bot's name, whatever it is called in the list."""
    root = handle_root(handle)
    return next((seed for seed in SEEDS if handle_root(seed.bot_handle) == root), None)


def seed_for_peer(peer_id: int) -> BuyerSeed | None:
    """The buyer the app knows by this bot's id, which is the one thing about it that is its own."""
    return next((seed for seed in SEEDS if seed.peer_id == peer_id), None)


def _same_bot(seed: BuyerSeed, handle: str | None, peer_id: int | None) -> bool:
    """Whether a buyer in the list is this seed's bot, whatever key it was given."""
    return peer_id == seed.peer_id or handle_root(handle) == handle_root(seed.bot_handle)


def _is_wanted(session: Session, seed: BuyerSeed) -> bool:
    """Whether a buyer that is not in the list belongs there.

    Not when the same bot is there under a key an operator gave it: two rows would be two prices
    and two balances for one buyer. And not when an operator deleted it: until 2026-12-26 a known
    buyer that was deleted was back at the next start.
    """
    for handle, peer_id in session.execute(select(Buyer.bot_handle, Buyer.peer_id)):
        if _same_bot(seed, handle, peer_id):
            return False
    deleted = session.scalars(select(AuditEvent.before).where(AuditEvent.action == "buyer.deleted"))
    return all((before or {}).get("key") != seed.key for before in deleted)


def seed_buyers(session: Session, *, actor: str = "system") -> dict[str, int]:
    """Insert the observed buyers. Existing rows are left alone — operator edits win."""
    created: dict[str, int] = {}
    for seed in SEEDS:
        existing = session.scalar(select(Buyer).where(Buyer.key == seed.key))
        if existing is not None:
            # Operator edits win, so the row itself is never touched — but a buyer seeded
            # before its wording was captured has *no markers at all*, and a buyer with no
            # markers classifies every reply as `unknown`: safe, and unable to sell anything
            # ever. `seed_markers` returns 0 the moment there is one live marker, so this
            # only ever fills an empty set and can never overwrite an edit. BOT - STAR sat
            # in exactly that state from the first seed until 2026-09-01.
            from .selling import seed_markers

            if seed_markers(session, existing):
                log.info("buyer.markers_backfilled", buyer=seed.key)
            continue
        if not _is_wanted(session, seed):
            continue
        buyer = Buyer(
            key=seed.key,
            display_name=seed.display_name,
            short_name=seed.short_name or None,
            bot_handle=seed.bot_handle,
            peer_id=seed.peer_id,
            peer_pinned_at=utcnow(),
            transport=seed.transport,
            commands=seed.commands,
            dialogue=seed.dialogue or None,
            # Derived, never asserted: the dialogue is what actually reads a login code, so
            # the column that *describes* it is read off the same source. TG-Lion shipped
            # with `expects_otp = False` beside a `read_otp` step for months (§76).
            expects_otp=any(
                str(step.get("step", "")) == "read_otp" for step in (seed.dialogue or [])
            ),
            requires_sign_out=seed.requires_sign_out,
            signout_on_duplicate=seed.signout_on_duplicate,
            supports_automated_settlement=seed.supports_automated_settlement,
            verification_seconds=seed.verification_seconds,
            active=seed.active,
            live_runs_enabled=False,
            notes="\n".join(
                part
                for part in (
                    f"Entry: {seed.entry}" if seed.entry else "",
                    f"Prices: {seed.price_source}" if seed.price_source else "",
                    f"Channel: {seed.channel}" if seed.channel else "",
                    seed.notes,
                )
                if part
            ),
        )
        session.add(buyer)
        session.flush()

        # Markers are what turn a reply into a verdict. A buyer seeded without them
        # classifies everything as `unknown` — safe, but it can never sell anything.
        from .selling import seed_markers

        seed_markers(session, buyer)
        created[seed.key] = buyer.id
        audit.record(
            session,
            action="buyer.seeded",
            actor=actor,
            entity_type="buyer",
            entity_id=seed.key,
            after={"peer_id": seed.peer_id, "transport": seed.transport.value},
        )
    return created


def get_buyer(session: Session, key: str) -> Buyer:
    buyer = session.scalar(select(Buyer).where(Buyer.key == key))
    if buyer is None:
        raise NotFoundError(f"No buyer with the key {key!r}.")
    return buyer


def list_buyers(session: Session, *, active_only: bool = False) -> list[Buyer]:
    """Every buyer, switched-off ones last, **in the order this installation has known them**.

    `Buyer.id` is insertion order, and insertion order is :data:`SEEDS` — TG-LioN, TG GET,
    NewOne, BOT - STAR — which is the order the operator names them in and asked to read them
    in (2026-09-10). It used to order by `Buyer.key`, alphabetically, which is a machine order
    over a string no screen shows: it put *BOT - STAR* first and *TG-LioN* last on every picker
    and on the price matrix's columns, for no reason a person could see. A buyer added later
    lands at the end, where a new thing belongs, rather than in the middle of a list that had
    settled.

    `active` still leads, so a buyer that has been switched off sinks below the ones in use.
    """
    stmt = select(Buyer).order_by(Buyer.active.desc(), Buyer.id)
    if active_only:
        stmt = stmt.where(Buyer.active.is_(True))
    return list(session.scalars(stmt))


def pin_peer(session: Session, key: str, peer_id: int, *, actor: str = "operator") -> Buyer:
    """Re-pin deliberately. A handle resolving elsewhere is a warning, not a routine event.

    A deleted bot's handle can be re-registered by anyone, and this system hands login codes
    to whatever answers (**N1**).
    """
    buyer = get_buyer(session, key)
    if buyer.peer_id and buyer.peer_id != peer_id:
        audit.record(
            session,
            action="buyer.peer_changed",
            actor=actor,
            entity_type="buyer",
            entity_id=key,
            before={"peer_id": buyer.peer_id},
            after={"peer_id": peer_id},
            note="A pinned identity changed. Confirm out of band before trusting it.",
        )
    buyer.peer_id = peer_id
    buyer.peer_pinned_at = utcnow()
    return buyer


def sells_live(buyer: Buyer) -> bool:
    """Whether a run to this buyer is real: the switch *Live runs* on its card is on.

    Two columns and one answer. A run needs both, so a buyer the two old switches left half on
    is off (**D266**).
    """
    return bool(buyer.live_runs_enabled and buyer.supports_automated_settlement)


def set_live_runs(session: Session, key: str, enabled: bool, *, actor: str = "operator") -> Buyer:
    """The one switch *Live runs* (**D266**).

    On, a run may sell to this buyer **and** settle the sale: write it down and sign the account
    out. Off, no new run starts, and that is all. A number already handed over is paid only once
    it is signed out, so the leave to settle stays.
    """
    buyer = get_buyer(session, key)
    if enabled and not buyer.active:
        raise ConflictError("An inactive buyer cannot have live runs enabled.")
    if enabled and not buyer.supports_automated_settlement:
        # First, because it is the one that can refuse: a buyer with no script stays wholly off.
        set_automated_settlement(session, key, True, actor=actor)
    buyer.live_runs_enabled = enabled
    audit.record(
        session,
        action="buyer.live_runs",
        actor=actor,
        entity_type="buyer",
        entity_id=key,
        after={"live_runs_enabled": enabled},
    )
    return buyer


def set_automated_settlement(
    session: Session, key: str, enabled: bool, *, actor: str = "operator"
) -> Buyer:
    """The second of the two columns a live run answers to (**D53**).

    Not a switch of its own since 2026-12-26 (**D266**): :func:`set_live_runs` turns it on, and
    the API still takes the field by itself.

    ``live_runs_enabled`` says *this buyer's runs may be real*; this one says *this app may
    complete the sale here without a person* — write the sale, then sign our device out,
    which is the one-way door that destroys a credential. Both have to be true, and until
    now only the first had a handle: ``BuyerPatch`` did not carry this field, no route wrote
    it, and the Buyers page printed it as a tag. SQLite by hand and a migration were the only
    ways to move it, which is the same fault ``set_live_runs`` was written to fix.

    It cost NewOne Receiver its entire automated path. The buyer is seeded ``False`` —
    correct while it was read-and-assist (**D20**) and nothing handed anything over — and
    §272 built the real hand-over over its own HTTP backend. §274 left the flag off on
    purpose and named flipping it as the next step, *on the Buyers page*, where it was not.

    Two refusals, and both are about not describing a path that cannot run:

    * an **inactive** buyer, the same guard as live runs;
    * a buyer with **no way to sell automatically** — no chat script and not a mini-app. The
      pre-flight already refuses such a buyer for free ("has no selling script, so a run has
      nothing to send"), so marking it automated would be a claim the first offer disproves.

    A mini-app buyer is the exemption rather than an afterthought: ``dialogue`` is ``null``
    for NewOne by design and always will be, because its sell flow is HTTP.

    **C1 does not reach this flag.** A marker or dialogue edit closes the live-runs gate —
    the rules a dry run validated moved — but it says nothing about whether settlement may
    run unattended, and resetting this here would quietly stop three chat buyers settling
    the next time anyone edited one pattern.
    """
    buyer = get_buyer(session, key)
    if enabled and not buyer.active:
        raise ConflictError("An inactive buyer cannot settle automatically.")
    if enabled and not (buyer.dialogue or []) and buyer.transport is not Transport.MINI_APP:
        raise ConflictError(
            f"{buyer.display_name} has no selling script, so a run has nothing to send. "
            "Give it a dialogue first, or sell to it by hand from Inventory."
        )
    buyer.supports_automated_settlement = enabled
    audit.record(
        session,
        action="buyer.automated_settlement",
        actor=actor,
        entity_type="buyer",
        entity_id=key,
        after={"supports_automated_settlement": enabled},
    )
    return buyer


def close_country(
    session: Session, key: str, iso: str, *, note: str | None = None, actor: str = "operator"
) -> CountryCapacity:
    """Stop offering one country to one buyer until the operator says otherwise (§242).

    The row is the one every reader already honours — the run's pre-flight, the eligibility
    check, readiness and the price matrix all treat a ``country_capacity`` row with no
    ``reopen_after_at`` as closed until further notice. What was missing was *whose* notice:
    the hourly price sync deleted the row the moment the buyer's list said *open*, which is
    right for a *Full* it published and wrong for a close the operator meant. ``closed_by``
    names the hand, and :func:`pricing._upsert` leaves that hand's rows alone.

    **The buyer's own columns are not touched.** §242 wrote this close into ``last_full_at``,
    ``reopen_after_at`` and ``note`` — the three the price sync owns — so closing a country
    the buyer had published as a self-healing 24-hour Full made that Full permanent, and
    :func:`pricing._upsert` would then refuse to delete the row for good. The operator's
    close is ``closed_by``/``closed_at``/``closed_note`` and nothing else; whatever the buyer
    last said stands beside it, untouched, and reappears on its own when the close is lifted.

    Idempotent: closing a closed country refreshes the note and the date and audits again.
    """
    buyer = get_buyer(session, key)
    iso = (iso or "").strip().lower()
    if len(iso) != 2 or not iso.isalpha():
        raise ValidationError(f"{iso!r} is not a two-letter country code.")
    words = (note or "").strip() or "closed by hand on the Prices page"
    row = session.get(CountryCapacity, (buyer.id, iso))
    if row is None:
        # No buyer fact here at all: `last_full_at` stays null, which is what tells every
        # reader this row is the operator's close and not a Full nobody published.
        row = CountryCapacity(
            buyer_id=buyer.id,
            country_iso=iso,
            last_full_at=None,
            reopen_after_at=None,
            note=None,
        )
        session.add(row)
    row.closed_by = CountryCapacity.OPERATOR
    row.closed_at = utcnow()
    row.closed_note = words
    session.flush()
    audit.record(
        session,
        action="buyer.country_closed",
        actor=actor,
        entity_type="buyer",
        entity_id=key,
        after={"country_iso": iso, "note": words},
    )
    log.info("buyer.country_closed", buyer=key, country=iso, actor=actor)
    return row


def open_country(session: Session, key: str, iso: str, *, actor: str = "operator") -> None:
    """Lift **the operator's own close**, and leave whatever the buyer said standing (§242).

    It used to delete the row outright, on the reasoning that deleting is what the sync does
    when a list says *open*. That is true of a row the sync owns and false of this one: the
    buyer's published *Full* lives in the same row, so *Offer again* erased a Full the buyer's
    list still carried — and `preflight`, `eligible`, `readiness` and `pricing.quotes_for` all
    then read the country as open and walked numbers into it until a later sync happened to
    write the row back, which `_supersedes` can hold off for longer than the hour it sounds.

    So only the operator's three columns are cleared. The row goes when nothing is left in it
    — no close, and no Full from the buyer — which leaves exactly the nothing the sync's own
    reopen leaves. Opening a country that is not closed is not an error: the operator asked
    for a state, and that is the state.

    The country code is validated here as it is in :func:`close_country`. It was not, so a
    typo'd iso — one this row is keyed on — answered ``200`` and did nothing at all.
    """
    buyer = get_buyer(session, key)
    iso = (iso or "").strip().lower()
    if len(iso) != 2 or not iso.isalpha():
        raise ValidationError(f"{iso!r} is not a two-letter country code.")
    row = session.get(CountryCapacity, (buyer.id, iso))
    was_closed = row is not None and row.operator_closed
    if row is not None:
        row.closed_by = None
        row.closed_at = None
        row.closed_note = None
        if row.last_full_at is None:
            # Nothing the buyer ever said is in this row; it existed only for the close.
            session.delete(row)
        session.flush()
    audit.record(
        session,
        action="buyer.country_opened",
        actor=actor,
        entity_type="buyer",
        entity_id=key,
        after={"country_iso": iso, "was_closed": was_closed},
    )
    log.info("buyer.country_opened", buyer=key, country=iso, actor=actor)


# --------------------------------------------------------------- what is known


#: Price channels pinned by id, straight from the seeds. A channel belongs to exactly one
#: buyer (**D22**), so this is a plain map.
KNOWN_PRICE_CHANNELS: dict[int, str] = {
    seed.channel_peer_id: seed.key for seed in SEEDS if seed.channel_peer_id
}

#: ``channel peer id → public @name``, for the channels a seed knows one for.
KNOWN_CHANNEL_HANDLES: dict[int, str] = {
    seed.channel_peer_id: seed.channel_handle
    for seed in SEEDS
    if seed.channel_peer_id and seed.channel_handle
}


def backfill_channel_handles(session: Session) -> int:
    """Give a pinned channel back the public name the seed has always known.

    A row auto-attached from a chat scan takes its handle from the dialog
    (``meta.username or ""``), and a channel dialog often carries none — so the tglion price
    channel sat with an empty ``invite_or_handle`` while `BuyerSeed.channel_handle` knew it was
    `@TGLion_API`. Without a name there is only the bare id, and a bare id cannot be resolved by
    an account that has never seen the channel: the hourly price pull failed for days.

    Only ever *fills a blank*. A handle an operator typed is theirs, and the id remains the
    identity either way (**D9**).
    """
    filled = 0
    for row in session.scalars(
        select(BuyerChannel).where(BuyerChannel.channel_peer_id.is_not(None))
    ):
        if (row.invite_or_handle or "").strip():
            continue
        handle = KNOWN_CHANNEL_HANDLES.get(int(row.channel_peer_id))
        if not handle:
            continue
        row.invite_or_handle = handle
        filled += 1
    return filled


def known_price_channels(session: Session) -> dict[int, str]:
    """Every price channel the app can vouch for: ``channel peer id → buyer key``.

    The seeds are the floor; every channel already attached to a buyer — by the operator, on
    any connected account — extends it, so a second account that follows the same channel is
    linked to the same buyer without anyone repeating the work.

    A known bot may be in the list under a key an operator gave it, and its channel is that
    buyer's then: the seed's own key names nobody.
    """
    known = dict(KNOWN_PRICE_CHANNELS)
    rows = session.execute(select(Buyer.key, Buyer.bot_handle, Buyer.peer_id)).all()
    keys = {row[0] for row in rows}
    for seed in SEEDS:
        if seed.channel_peer_id and seed.key not in keys:
            for key, handle, peer_id in rows:
                if _same_bot(seed, handle, peer_id):
                    known[seed.channel_peer_id] = key
    for channel, key in session.execute(
        select(BuyerChannel, Buyer.key).join(Buyer, Buyer.id == BuyerChannel.buyer_id)
    ).all():
        if channel.channel_peer_id:
            known.setdefault(int(channel.channel_peer_id), key)
    return known


def handle_root(handle: str | None) -> str:
    """``@TGLionAPI_bot`` and ``tglionapi_bot`` are the same handle."""
    return (handle or "").strip().lstrip("@").lower()


# --------------------------------------------------------------------------
# Integration templates & Guided buyer management
# --------------------------------------------------------------------------


def _seed_template(key: str, name: str, description: str) -> dict[str, Any]:
    """A template made of a buyer's own seed, not a copy of it.

    All three were copies. BOT - STAR's had drifted by 2026-12-09: no `read_otp` and no
    `confirm_button`, so a buyer made from it sent the number, waited for a receipt only the login
    code brings, and would never have pressed the *You will get …$* button its payment waits for.
    TG-LioN's was found the same on 2026-12-26: no price command, and accounts not signed out, which
    is what that buyer pays for. One source, so it cannot drift again.
    """
    seed = next(seed for seed in SEEDS if seed.key == key)
    return {
        "key": key,
        "name": name,
        "description": description,
        "transport": seed.transport.value,
        "commands": dict(seed.commands),
        "dialogue": [dict(step) for step in seed.dialogue],
        "requires_sign_out": seed.requires_sign_out,
        "verification_seconds": seed.verification_seconds,
        "signout_on_duplicate": seed.signout_on_duplicate,
        "default_markers_key": key,
    }


BUYER_TEMPLATES: dict[str, dict[str, Any]] = {
    "tglion": _seed_template(
        "tglion",
        "TG-LioN",
        "/sell, then the number when it asks, then the login code. Signs the account out.",
    ),
    "tg_get2": _seed_template(
        "tg_get2",
        "TG GET",
        "/start, then the number, then the login code. Signs the account out.",
    ),
    "botstar": _seed_template(
        "botstar",
        "BOT - STAR",
        "/start, then the number, then the login code. Signs the account out, then presses the "
        "button that carries the price.",
    ),
    "mini_app": {
        "key": "mini_app",
        "name": "Telegram Mini App (HTTP / Webview)",
        "description": "Mini-app web interaction with /start launch command and HTTP-based API account handover.",
        "transport": "mini_app",
        "commands": {"start": "/start"},
        "dialogue": None,
        "requires_sign_out": False,
        "verification_seconds": None,
        "signout_on_duplicate": False,
        "default_markers_key": "newone",
    },
    "custom": {
        "key": "custom",
        "name": "Custom Bot Chat",
        "description": "Standard interactive bot dialogue with configurable commands and verification rules.",
        "transport": "bot_chat",
        "commands": {"start": "/start"},
        "dialogue": [
            {"step": "submit_account"},
            {"step": "await", "kind": "received", "timeout_s": 90},
            {"step": "classify"},
        ],
        "requires_sign_out": False,
        "verification_seconds": None,
        "signout_on_duplicate": False,
        "default_markers_key": None,
    },
}


def get_buyer_templates() -> list[dict[str, Any]]:
    """Return all available buyer integration templates."""
    return [
        {
            "key": t["key"],
            "name": t["name"],
            "description": t["description"],
            "transport": t["transport"],
            "commands": t["commands"],
            "requires_sign_out": t["requires_sign_out"],
            "verification_seconds": t["verification_seconds"],
        }
        for t in BUYER_TEMPLATES.values()
    ]


def create_buyer(
    session: Session,
    data: dict[str, Any],
    *,
    actor: str = "operator",
) -> Buyer:
    """Create a new buyer profile from input or template.

    Live selling and automated settlement are always forced to False on creation (**D53**, **C1**).
    """
    from ..domain.classifier import DEFAULT_MARKERS, rules_version

    key = (data.get("key") or "").strip().lower()
    if not key:
        raise ValidationError("Buyer key cannot be empty")

    if session.scalar(select(Buyer).where(Buyer.key == key)) is not None:
        raise ConflictError(f"Buyer with key '{key}' already exists")

    bot_handle = (data.get("bot_handle") or "").strip()
    if bot_handle and not bot_handle.startswith("@"):
        bot_handle = f"@{bot_handle}"
    if not bot_handle:
        raise ValidationError("Bot handle cannot be empty")

    existing_handle = session.scalar(
        select(Buyer).where(func.lower(Buyer.bot_handle) == func.lower(bot_handle))
    )
    if existing_handle is not None:
        raise ConflictError(
            f"Buyer with bot handle '{bot_handle}' already exists (key: '{existing_handle.key}')"
        )

    template_key = data.get("template_key")
    template = BUYER_TEMPLATES.get(template_key) if template_key else None
    # A bot the app knows is set up as it is known, whatever template was chosen for it.
    known = seed_for_handle(bot_handle)
    if known is not None:
        template = _seed_template(known.key, known.display_name, "")

    transport_str = None if known else data.get("transport")
    transport_str = transport_str or (template["transport"] if template else "bot_chat")
    try:
        transport = Transport(transport_str)
    except ValueError:
        transport = Transport.BOT_CHAT

    commands = data.get("commands") if known is None else None
    if commands is None and template:
        commands = dict(template["commands"])
    elif commands is None:
        commands = {}

    dialogue = data.get("dialogue") if known is None else None
    if dialogue is None and template:
        dialogue = list(template["dialogue"]) if template["dialogue"] is not None else None

    # A known bot's own, and not what a form had ticked for another: a buyer that pays only after
    # the sign-out, saved as one that needs none, is never signed out for and never pays.
    requires_sign_out = data.get("requires_sign_out") if known is None else None
    if requires_sign_out is None and template:
        requires_sign_out = template["requires_sign_out"]
    elif requires_sign_out is None:
        requires_sign_out = False

    verification_seconds = data.get("verification_seconds") if known is None else None
    if verification_seconds is None and template:
        verification_seconds = template["verification_seconds"]

    signout_on_duplicate = False
    if template:
        signout_on_duplicate = template.get("signout_on_duplicate", False)

    expects_otp = False
    if dialogue and isinstance(dialogue, list):
        expects_otp = any(
            isinstance(step, dict) and step.get("step") == "read_otp" for step in dialogue
        )

    display_name = (data.get("display_name") or "").strip() or key.capitalize()
    short_name = (data.get("short_name") or "").strip() or None
    notes = data.get("notes") or ""

    buyer = Buyer(
        key=key,
        display_name=display_name,
        short_name=short_name,
        bot_handle=bot_handle,
        # The pin is what a known bot is known by: the name alone can change hands (**N1**).
        peer_id=known.peer_id if known else None,
        peer_pinned_at=utcnow() if known else None,
        transport=transport,
        commands=commands,
        dialogue=dialogue,
        expects_otp=expects_otp,
        requires_sign_out=bool(requires_sign_out),
        requires_2fa_password=known is None and bool(data.get("requires_2fa_password", False)),
        signout_on_duplicate=bool(signout_on_duplicate),
        supports_automated_settlement=False,
        verification_seconds=verification_seconds,
        active=bool(data.get("active", True)),
        live_runs_enabled=False,
        notes=notes,
    )
    session.add(buyer)
    session.flush()

    channel_peer_id = data.get("channel_peer_id")
    channel_handle = (data.get("channel_handle") or data.get("channel") or "").strip()
    channel_title = (data.get("channel_title") or "").strip()
    if known is not None and known.channel_peer_id and not (channel_peer_id or channel_handle):
        channel_peer_id = known.channel_peer_id
        channel_handle, channel_title = known.channel_handle, known.channel_title
    if channel_peer_id or channel_handle:
        bc = BuyerChannel(
            buyer_id=buyer.id,
            channel_peer_id=channel_peer_id,
            title=channel_title or channel_handle,
            invite_or_handle=channel_handle,
        )
        session.add(bc)
        session.flush()

    marker_source_key = template.get("default_markers_key") if template else None
    if not marker_source_key:
        marker_source_key = key
    markers_to_install = DEFAULT_MARKERS.get(marker_source_key, [])
    if markers_to_install:
        for spec in markers_to_install:
            session.add(
                BuyerMarker(
                    buyer_id=buyer.id,
                    kind=spec["kind"],
                    pattern=spec["pattern"],
                    is_regex=bool(spec.get("is_regex")),
                    source="captured",
                    created_by="system",
                )
            )
        session.flush()
        from .selling import live_markers

        buyer.rules_version = rules_version(live_markers(session, buyer), buyer.dialogue)
        session.flush()

    audit.record(
        session,
        action="buyer.created",
        actor=actor,
        entity_type="buyer",
        entity_id=buyer.id,
        after={
            "key": buyer.key,
            "display_name": buyer.display_name,
            "bot_handle": buyer.bot_handle,
        },
    )
    return buyer


def delete_buyer(session: Session, key: str, *, actor: str = "operator") -> None:
    """Delete a buyer if they have no financial or operational history.

    Protects ledgers: refuses if sales, offers, or runs exist.
    """
    buyer = get_buyer(session, key)

    sales_count = session.scalar(select(func.count(Sale.id)).where(Sale.buyer_id == buyer.id)) or 0
    offers_count = (
        session.scalar(select(func.count(Offer.id)).where(Offer.buyer_id == buyer.id)) or 0
    )
    runs_count = (
        session.scalar(select(func.count(SellRun.id)).where(SellRun.buyer_id == buyer.id)) or 0
    )

    if sales_count > 0 or offers_count > 0 or runs_count > 0:
        raise ConflictError(
            f"Cannot delete buyer '{buyer.display_name}': has {sales_count} sale(s), "
            f"{offers_count} offer(s), and {runs_count} run(s). Deactivate the buyer instead "
            "to preserve financial and audit history."
        )

    session.query(BuyerMarker).filter(BuyerMarker.buyer_id == buyer.id).delete()
    session.query(BuyerCountryPrice).filter(BuyerCountryPrice.buyer_id == buyer.id).delete()
    session.query(BuyerBalanceRow).filter(BuyerBalanceRow.buyer_id == buyer.id).delete()
    session.query(BuyerChannel).filter(BuyerChannel.buyer_id == buyer.id).delete()
    session.query(BuyerMessage).filter(BuyerMessage.buyer_id == buyer.id).delete()
    session.query(CountryCapacity).filter(CountryCapacity.buyer_id == buyer.id).delete()

    audit.record(
        session,
        action="buyer.deleted",
        actor=actor,
        entity_type="buyer",
        entity_id=buyer.id,
        before={"key": key, "display_name": buyer.display_name},
    )

    session.delete(buyer)
    session.flush()


def check_buyer_health(session: Session, key: str) -> dict[str, Any]:
    """Inspect runtime connectivity, pinned peer state, and message activity for a buyer."""
    buyer = get_buyer(session, key)

    reachable_accounts: list[str] = []
    if buyer.peer_id:
        reachable_accounts = list(
            session.scalars(
                select(SellerAccount.phone)
                .join(
                    AccountConversation, AccountConversation.seller_account_id == SellerAccount.id
                )
                .where(
                    AccountConversation.external_conversation_id == buyer.peer_id,
                    SellerAccount.active.is_(True),
                    SellerAccount.authorized.is_(True),
                )
                .distinct()
            ).all()
        )

    last_message_at = session.scalar(
        select(func.max(BuyerMessage.sent_at)).where(BuyerMessage.buyer_id == buyer.id)
    )
    last_price_update_at = session.scalar(
        select(func.max(BuyerCountryPrice.observed_at)).where(
            BuyerCountryPrice.buyer_id == buyer.id
        )
    )

    peer_pinned = buyer.peer_id is not None
    connected = len(reachable_accounts) > 0

    if not peer_pinned:
        status = "unpinned"
        message = "Buyer peer_id is not pinned. Messages cannot be sent until peer is pinned."
    elif not connected:
        status = "unreachable"
        message = (
            f"No active seller accounts currently have an open chat with {buyer.bot_handle} "
            f"(Peer ID: {buyer.peer_id})."
        )
    else:
        status = "healthy"
        message = f"Connected and reachable via {len(reachable_accounts)} active seller account(s)."

    return {
        "key": buyer.key,
        "display_name": buyer.display_name,
        "bot_handle": buyer.bot_handle,
        "peer_id": buyer.peer_id,
        "peer_pinned": peer_pinned,
        "peer_pinned_at": buyer.peer_pinned_at,
        "connected": connected,
        "reachable_accounts_count": len(reachable_accounts),
        "reachable_accounts": reachable_accounts,
        "last_message_at": last_message_at,
        "last_price_update_at": last_price_update_at,
        "status": status,
        "message": message,
    }
