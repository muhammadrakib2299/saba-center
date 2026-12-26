"""Reading what a buyer said.

Pure. No I/O. Every pattern here was captured verbatim from the operator's own Telegram on
2026-08-24 and lives as a fixture in ``tests/fixtures/transcripts/``.

This module answers *what happened*, not *what to do about it*. Turning an event into a
verdict — and therefore into a decision about destroying a credential — is the classifier's
job, and it uses operator-editable markers on top of these facts.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from .money import bare_to_cents, to_cents
from .phones import normalise_phone


class EventKind(StrEnum):
    SOLD = "sold"
    """Money credited. TG-Lion: ``Congrats … Add 1$``; TG GET: ``… has been verified and 0.65$``."""
    RECEIVED = "received"
    """Acknowledged, price quoted, not yet paid. TG GET's first reply."""
    REJECTED = "rejected"
    """Refused outright with no payment. TG-Lion: ``Freeze … No Add``."""
    BLOCKED = "blocked"
    """Cannot verify while our own session is live. The reason sign-out is protocol (B7b)."""
    FULL = "full"
    """The country is not being bought right now. TG-Lion answers a number for a full
    country with ``This country is full`` before asking for anything, so the account was
    never handed over and nothing has been spent. Different from *rejected*, which happens
    after the buyer has the account."""
    SECRET_REQUIRED = "secret_required"
    """The account has a cloud password and the buyer wants it: TG-Lion replies
    ``-Send Password [two-step]``. The run stops here rather than improvising (**R2**) —
    observed 2026-08-25 on +491717460714, where a login code was sent in reply to this and
    the sale simply never completed."""
    FROZEN = "frozen"
    """The buyer will not take this account: TG GET answers ``❄️ - The account +… is frozen
    by the company.``

    A refusal, but not the same one as :attr:`REJECTED`. It arrives *instead of* the receipt,
    before any price is quoted and before the account has been handed over — so nothing has
    been spent and, critically, **the account must not be signed out**. Observed on three of
    five numbers in the operator's run of 2026-08-28; until then it parsed as nothing at all,
    and a run would have waited out its timeout with no idea it had already been refused."""

    DUPLICATE = "duplicate"
    """The buyer has seen this number before and will not take it again: TG-Lion answers
    ``👎 Number already exists``, TG GET ``Error, the sent number is already registered``,
    BOT - STAR ``Error, the number is already registered``.

    It arrives *instead of* the code request, so nothing was handed over and no login code is
    ever going to be asked for. It has been a `duplicate` **marker** since 2026-09-01, which
    was enough to name the verdict — but a marker is read at the *end* of a dialogue, and the
    dialogue does not end until every wait in it has run out. So the run stood in
    ``await code_requested`` for its full 90 seconds waiting to be asked for a code the buyer
    had already refused to ask for, once per number. As an *event* it is read the moment it
    lands, and the run moves on to the next number.

    Carries no phone: none of the three buyers names one in this message."""

    CODE_REQUESTED = "code_requested"
    """The buyer is signing in and wants the login code: TG GET answers
    ``🇨🇺 The code sent to number +… /cancel``.

    The TG GET rulebook has waited on this since it was written
    (``{"step": "await", "kind": "code_requested"}``) — and nothing has ever produced it,
    because the kind did not exist and no pattern matched the message. That step could only
    ever time out. It is the moment the OTP becomes worth reading, so it is also what a
    "waiting for the buyer" screen has to key off."""

    UNAVAILABLE = "unavailable"
    """The bot is not taking anything from anybody right now: TG GET answers ``/start`` with
    ``-The bot is under maintenance, please be patient..``

    The only kind here that is about the **buyer** rather than about an account, and that is
    exactly why it matters. Observed 2026-09-10: the run sent ``/start``, read that line, and
    submitted the number anyway — because nothing parsed it — then stood in *waiting for the
    buyer to ask* until its timeout, and would have done the same for every number behind it.
    Nothing was owed and nothing was coming: a bot under maintenance is not going to ask for a
    login code.

    It names no phone, so it is read before every per-account pattern in this file: no other
    reading of this sentence is a better one.

    Since 2026-12-26 also a bot that wants its channel joined before it takes a number. It is
    said to the selling account, and every number that account sends is answered the same way."""

    DELETED = "deleted"
    """The Telegram account itself is gone, and the buyer is the one who found out:
    TG-Lion answers ``🔴 Deleted +584248712668 No Add``.

    It arrives in the same burst as that buyer's ``🎉 Congrats`` lines — TG-Lion signs into
    everything it was handed and reports one verdict per number — so the buyer **had** the
    account and there is nothing to hand over again. A refusal, and unlike a freeze it is
    permanent: the number is not coming back. 46 of them on the operator's record read as
    nothing at all until this existed, and every one went back into the sellable pool to be
    offered again."""

    TWO_STEP_REFUSED = "two_step_refused"
    """The account has a cloud password and this buyer will not take it at all:
    ``❕- Sorry, you must cancel two-step verification before adding the account due to
    tight restrictions.`` — BOT - STAR and TG GET, 38 times on the operator's record.

    **Not** :attr:`SECRET_REQUIRED`, and the difference decides what happens next. TG-Lion
    *asks for the password* and will proceed if it is given one; these two refuse the number
    outright and want the 2FA removed before it is sent again. Both end with the account in
    the 2FA bucket, but only one of them can be answered.

    It arrives instead of the receipt, names no phone — it is the answer to the number just
    sent — and nothing was handed over, so nothing may be signed out."""

    BALANCE = "balance"
    """A status/mirror message rather than an event about one account."""


@dataclass(frozen=True, slots=True)
class BuyerEvent:
    kind: EventKind
    phone: str = ""
    price_cents: int | None = None
    verification_seconds: int | None = None
    detail: str = ""
    raw: str = ""
    code: str = ""
    """The six characters TG GET hands back with a spam refusal (``🔓 : TGX0gQ``), verbatim.
    Kept because it is the one thing the buyer gives us about an account it has just taken and
    refused; what it unlocks is not documented anywhere the buyer has written (**Q17**)."""


@dataclass(frozen=True, slots=True)
class BuyerBalance:
    account_id: int | None = None
    balance_cents: int | None = None
    sold_count: int | None = None
    unverified_count: int | None = None
    rank: str | None = None
    raw: str = ""


#: -The bot is under maintenance, please be patient..
#:
#: TG GET's answer to `/start` on 2026-09-10. Deliberately narrow: *maintenance* is the word
#: these bots use when they have stopped serving, and matching anything looser — "try again
#: later", "busy" — would let ordinary chatter end a run. A second wording is a second line
#: here, added when a buyer is observed using it.
_UNDER_MAINTENANCE = re.compile(r"under\s+maintenance|maintenance\s+mode", re.I)

#: ⚠️ You must joined this channels below to using this bot , Thank you! (:
#: - You must subscribe to the official bot channel to use the bot 📢
#:
#: SuperReceiver's and ELITE's answer to `/start` on 2026-12-26, from an account that has not
#: joined their channel: nothing is taken until it has. *Must* and *channel* in one sentence,
#: so an invitation to join a channel, which every one of these bots sends, is not read as one.
_CHANNEL_FIRST = re.compile(r"\bmust\s+(?:join|subscribe)[^\n.]*\bchannels?\b", re.I)


# --- per-account events -----------------------------------------------------

#: 🎉 Congrats +34600333214 Add 1$
_TGLION_SOLD = re.compile(
    r"congrats\s*\+?(?P<phone>\d{6,15})\s*add\s*(?P<amount>[\d.,]+\s*\$?)", re.I
)

#: 📥 Account Received completed-[ 🇫🇯 ] … Number: +6797919011
#:      • Sell price: 0.50 USD  • Country wait time: 18 hrs
#:   (TG-Lion's per-country receipt — Fiji has a wait time, others are instant.)
_TGLION_RECEIVED = re.compile(
    r"account\s+received\s+completed.*?\+?(?P<phone>\d{6,15}).*?sell\s+price\s*[:•]\s*(?P<amount>[\d.,]+)",
    re.I | re.S,
)
_TGLION_WAIT_HOURS = re.compile(r"wait\s+time\s*[:•]?\s*(?P<hours>\d+)\s*(?:hrs?|hour)", re.I)

#: [🇸🇷]-Send Code +5978908652
#:
#: TG-Lion asking for the login code, which is the moment it has actually started the
#: sign-in — and therefore the moment Telegram sends a code to the account. Its phrasing is
#: an *imperative* ("Send Code"), where TG GET reports a fact ("The code sent to number"),
#: so `_TGGET_CODE_SENT` never matched it and the event was never produced. A live run then
#: read for a code before the buyer had asked for one, gave up after three attempts, and
#: the request arrived seconds later (**§77**).
_TGLION_CODE_REQUEST = re.compile(r"send\s*code\s*\+?(?P<phone>\d{6,15})", re.I)

#: ❄️ Freeze +34643850914 No Add
_TGLION_FREEZE = re.compile(r"freeze\s*\+?(?P<phone>\d{6,15})\s*no\s*add", re.I)

#: 🔴 Deleted +584248712668 No Add
#: 🔴 Spam   +584245222484 No Add
#:
#: TG-Lion's other two per-number verdicts, and its own shape: one word, the number, and
#: ``No Add`` — the same sentence as ``Freeze``, which has been read since the beginning while
#: these two were read as nothing. They arrive in the same burst as the ``🎉 Congrats … Add
#: 0.90$`` lines (23:35:20, 23:35:22, 23:35:28 on 2026-09-08), so the buyer has signed into
#: every one of them and is reporting what it found. 46 *Deleted* and 38 *Spam* on the
#: operator's record, every one of which put the number back in the pool to be offered again.
#:
#: They are separate patterns rather than one alternation because they are separate fates:
#: a deleted account is gone for good, a spam-limited one is the same news TG GET's ``rejected
#: due to spam`` carries and belongs in the same bucket as that.
_TGLION_DELETED = re.compile(r"deleted\s*\+?(?P<phone>\d{6,15})\s*no\s*add", re.I)
_TGLION_SPAM = re.compile(r"\bspam\s*\+?(?P<phone>\d{6,15})\s*no\s*add", re.I)

#: 🔴 Reset +963… No Add — the account was reset when the buyer signed in. Read from the chats
#: on 2026-11-18, where it had no kind; filed beside *Deleted*, because the account is gone.
_TGLION_RESET = re.compile(r"\breset\s*\+?(?P<phone>\d{6,15})\s*no\s*add", re.I)

#: ❕- Sorry, you must cancel two-step verification before adding the account due to tight
#: restrictions.                                        (BOT - STAR and TG GET, 38× on record)
#:
#: A refusal, not a request. TG-Lion's ``-Send Password [two-step]`` asks for the password and
#: goes on if it gets one; this says *take it off and come back*, arrives instead of the
#: receipt, and names no number — it is the answer to the one just sent. Deliberately keyed on
#: "cancel two-step verification", which is the clause both buyers share and which no other
#: message on the record contains.
_TWO_STEP_REFUSED = re.compile(r"cancel\s+(?:the\s+)?two[\s-]*step\s+verification", re.I)

#: This country is full  — the answer to a number for a country TG-Lion has stopped buying.
#: It carries no phone, because it arrives before the bot has acknowledged one.
_TGLION_COUNTRY_FULL = re.compile(r"\bthis\s+country\s+is\s+full\b", re.I)

#: [⚠️]-Send Password [two-step]  — the account has a cloud password and the buyer wants it.
_TGLION_TWO_STEP = re.compile(r"send\s+password\s*\[?\s*two[\s-]*step", re.I)

#: 👎 Number already exists                                  (TG-Lion, 40× in 90 days)
#: ⚠️ ⚠️ Error, the sent number is already registered !⚠️      (TG GET, 67×)
#: ⚠️ ⚠️ Error, the number is already registered.             (BOT - STAR, 30×)
#: Number already sent / Number exists / Already sold / Already added / Duplicate number
#:
#: Three buyers, multiple wordings. Keyed on explicit, robust patterns indicating the
#: buyer has already received, registered, sold or processed the account.
_ALREADY_SENT = re.compile(
    r"\b(?:"
    r"(?:(?:the\s+)?(?:sent\s+)?number\s+(?:is\s+)?already\s+(?:sent|registered|added|submitted|processed|sold))"
    r"|(?:(?:the\s+)?(?:sent\s+)?number\s+(?:already\s+)?exists)"
    r"|already\s+(?:sold|added|sent|registered|submitted|processed)"
    r"|duplicate(?:\s+(?:number|account))?"
    r"|(?:account|number)\s+already\s+in\s+(?:the\s+)?system"
    r")\b",
    re.I,
)

#: 📥 - Account received - Number • +351960320803 [ 🇵🇹 ] - Price ( 0.65 ) !
#:      Account will be automatically verified after 3600 seconds •
_TGGET_RECEIVED = re.compile(
    r"account\s+received.*?\+?(?P<phone>\d{6,15}).*?price\s*\(\s*(?P<amount>[\d.,]+)\s*\)",
    re.I | re.S,
)
_TGGET_WINDOW = re.compile(r"verified\s+after\s+(?P<seconds>\d+)\s*seconds", re.I)

#: Congratulations, the number +351960320803 has been verified and 0.65$ has been added…
_TGGET_VERIFIED = re.compile(
    r"number\s*\+?(?P<phone>\d{6,15})\s+has\s+been\s+verified\s+and\s+(?P<amount>[\d.,]+\s*\$?)",
    re.I,
)

#: ❗ Cannot verify the account with number +447507346261, you have an active session…
#: ❗ Cannot verify the number +5581985014584              ← the short form, no reason given
#:
#: Two shapes, two meanings. With the active-session reason it is *our* fault and the
#: account survives; without it the buyer simply could not verify the number, which is a
#: refusal — the absence of the `Congratulations` line is how it is normally noticed, and
#: waiting for a message that will never come is not a way to find out.
_TGGET_CANNOT_VERIFY = re.compile(
    r"cannot\s+verify\s+the\s+(?:account\s+with\s+)?number\s*\+?(?P<phone>\d{6,15})(?P<rest>.*)",
    re.I | re.S,
)

_ACTIVE_SESSION = re.compile(r"active\s+session", re.I)

#: "…Please wait 24 hours to verify the number" — TG GET restarts the verification clock when
#: it finds our session still live. A bare "wait N hours", distinct from TG-Lion's "wait time:
#: N hrs" receipt, and the reason a blocked sale must NOT count down to the buyer's ordinary
#: 1-hour window: it is twenty-four hours from the block, not one hour from the sale.
_TGGET_WAIT_HOURS = re.compile(r"wait\s+(?P<hours>\d+)\s*hours?", re.I)

#: ❄️ - The account +5978219717 is frozen by the company.
#:
#: TG GET refusing the number outright. It comes *before* any receipt, so no price was
#: quoted and the account was never handed over — which is exactly why it must not lead to a
#: sign-out. Three of five numbers came back this way on 2026-08-28.
_TGGET_FROZEN = re.compile(
    r"account\s*\+?(?P<phone>\d{6,15})\s+is\s+frozen\s+by\s+the\s+company", re.I
)

#: ⚠️ Number verification expired..
#:  - Number: +380964802015
#:  - Nothing was added to your balance..
#:  - Reason: Number deleted or withdrawn..
#:
#: The end of a sale, and it needs an *event* rather than only a marker. A marker serves
#: `classify`, which reads a run's own dialogue; this message arrives unprompted hours later
#: and is read by `reconciliation`, which works on `parse_event` alone. The marker added
#: alongside it on 2026-09-01 was therefore never going to reach the sale — the fix that
#: writes `rejected_at` could not fire without this pattern.
#:
#: The number is on its own line, so `re.S` and a bounded gap; "Nothing was added" is what
#: distinguishes it from every other "expired" the bot says.
_TGGET_EXPIRED = re.compile(
    r"number\s+verification\s+expired.{0,80}?\+?(?P<phone>\d{6,15})", re.I | re.S
)

#: 🇨🇺 The code sent to number +5356621217 /cancel
#:
#: The buyer has started the sign-in and wants the login code. The country flag in front and
#: the ``/cancel`` behind are noise; the sentence is the event.
#:
#: BOT - STAR's own wording — ``- Enter the code sent to the number 963982272117 🇸🇾 .`` —
#: falls inside this pattern already, which is why that buyer needs no code-request pattern
#: of its own. Two bots, one sentence; the "Enter" and the trailing flag are noise too.
_TGGET_CODE_SENT = re.compile(
    r"code\s+sent\s+to\s+(?:the\s+)?number\s*\+?(?P<phone>\d{6,15})", re.I
)

# ---------------------------------------------------------------- BOT - STAR
#
# Read off 1,673 real messages (2026-06-03 → 09-01) plus the live chat. This buyer's shape
# is unlike the other two in one way that matters: **the receipt is not the end of the
# hand-over, it is the middle of it**. The account is acknowledged, the price is offered on
# an inline button, and nothing is paid until our own session is gone:
#
#     🇹🇭 Account +66623499250 received!
#     ❗️ To confirm the account, please log out
#     then return to the bot and use the button below
#     [ You will get 0.32$ ]
#
#: The receipt. ``Account`` and ``received`` sit either side of the number here, where TG
#: GET writes them adjacent (``Account received - Number • +351…``) — so the two patterns
#: cannot match each other's message, and neither needed loosening to fit the other.
#: The price is **not** in the text: it is the label of the inline button, which is why this
#: event carries no ``price_cents`` and the dialogue captures the quote separately.
_BOTSTAR_RECEIVED = re.compile(r"account\s*\+(?P<phone>\d{6,15})\s+received", re.I)

#: 🎉 Congratulations, number +66820937389 confirmed
#:
#: The credit, and it arrives **unprompted and hours later** — seven of them landed in a
#: six-minute burst on 2026-09-01 for numbers handed over at 02:31. So it is reconciliation's
#: to read, not a run's to wait for.
_BOTSTAR_CONFIRMED = re.compile(
    r"congratulations,?\s*(?:the\s+)?number\s*\+?(?P<phone>\d{6,15})\s+confirmed", re.I
)

#: 📵 | The number +584146015673 🇻🇪 is rejected due to spam!          (BOT - STAR)
#: 📵 | Number +447932325217 🇬🇧 rejected due to spam!  🔓 : TGX0gQ      (TG GET)
#:
#: Two buyers, one refusal, and the second one was invisible. TG GET drops the "is", and the
#: pattern demanded it — so seventeen of these on the operator's record carried no event kind
#: at all, every sale behind them stayed *pending*, and every account stayed *sold*. TG GET
#: sends it by **editing its own receipt**: the bubble that said "Account received … Price
#: ( 0.40 )" becomes this one a few seconds to a minute later, after the buyer has signed in
#: with our code and Telegram has told it the account is spam-limited. The run has usually
#: signed out and moved on by then, which is why a run now reads back for it (**D62**).
#:
#: 🚧 | The number +963…615 🇸🇾 is rejected due to contact address restrictions!   (TG GET)
#:
#: **And spam is only one reason** (2026-11-18). A live run of ten Syrian numbers met this one
#: twice, three to four seconds after the receipt and before the sign-out; it matched nothing,
#: so the account was signed out on a refusal and the sale read *pending $0.80* for good. Any
#: reason after *rejected due to* is the buyer's refusal of that number; spam keeps its own
#: words, because they are what file the number as spam (`outcomes`).
_REFUSED_DUE_TO = re.compile(
    r"number\s*\+?(?P<phone>\d{6,15})[^\n]{0,24}?(?:is\s+)?rejected\s+due\s+to\s+"
    r"(?P<reason>[^!\n]{1,80})",
    re.I,
)

#: The code TG GET hands back with a spam refusal. Kept verbatim on the event.
_UNLOCK_CODE = re.compile(r"🔓\s*[:：]\s*(?P<code>[A-Za-z0-9]{4,16})")

#: ❕ The account cannot be confirmed because the bot session with the number has been
#: removed +584248888865!
#:
#: The failure this buyer's protocol invites: "log out" means *our* session, and terminating
#: every other session takes the buyer's newly created one with it. The account is already
#: gone by the time this arrives, so it is a refusal and not something to retry.
_BOTSTAR_SESSION_GONE = re.compile(
    r"cannot\s+be\s+confirmed\s+because\s+the\s+bot\s+session.*?\+?(?P<phone>\d{6,15})",
    re.I | re.S,
)


#: BOT - STAR's offer, and the only place that buyer ever names one: the label of the inline
#: button under its receipt - ``[ You will get 0.32$ ]``. Deliberately narrow. The same markup
#: carries *Cancel*, *Help* and a balance button, and reading money off any label that happens
#: to contain a currency mark would book a buyer's running total as the price of one number.
_BUTTON_OFFER = re.compile(r"you\s+will\s+(?:get|receive)\b(?P<amount>[^\n]{0,24})", re.I)


def button_price_cents(buttons: Sequence[str] | None) -> int | None:
    """The offer a buyer states on an inline button, or ``None``.

    ``to_cents`` requires a currency mark, so a label carrying a bare number - *Send 5* - is
    not money and does not become a price. "No price" and "free" stay different facts.
    """
    for label in buttons or ():
        match = _BUTTON_OFFER.search(str(label))
        if match is not None and (cents := to_cents(match.group("amount"))) is not None:
            return cents
    return None


def parse_event(text: str, buttons: Sequence[str] | None = ()) -> BuyerEvent | None:
    """Read one buyer message. Returns ``None`` when it says nothing about an account.

    Order matters here for the same reason it matters in the classifier: a *blocked*
    message also contains the word "verify", and a *received* message contains a price
    that is not yet money.
    """
    if not text:
        return None
    raw = text.strip()

    # First, because it is the one message here that is not about an account at all: the bot
    # itself is down. Read before the per-account patterns so a maintenance notice can never be
    # mistaken for chatter, and so the run can stop before it spends a number on a bot that is
    # not answering (**D70**).
    if _UNDER_MAINTENANCE.search(raw) is not None:
        return BuyerEvent(
            EventKind.UNAVAILABLE,
            detail="the buyer says it is under maintenance",
            raw=raw,
        )
    if _CHANNEL_FIRST.search(raw) is not None:
        return BuyerEvent(
            EventKind.UNAVAILABLE,
            detail="the buyer wants this Telegram account to join its channel first",
            raw=raw,
        )

    if (m := _TGGET_CANNOT_VERIFY.search(raw)) is not None:
        phone = normalise_phone(m.group("phone"))
        if _ACTIVE_SESSION.search(m.group("rest")):
            # Ours to fix: the account is still alive and still sellable once signed out. The
            # buyer names how long it will wait before we can retry — 24 hours — and that is
            # the window this sale is really against, not the ordinary 1-hour one.
            wait = _TGGET_WAIT_HOURS.search(m.group("rest"))
            return BuyerEvent(
                EventKind.BLOCKED,
                phone,
                verification_seconds=int(wait.group("hours")) * 3600 if wait else None,
                detail="active session not signed out",
                raw=raw,
            )
        # No reason given: the buyer took the number and could not verify it. Nothing is
        # owed and nothing is coming — the same shape as TG-Lion's `Freeze … No Add`.
        return BuyerEvent(
            EventKind.REJECTED,
            phone,
            price_cents=0,
            detail="the buyer could not verify the number",
            raw=raw,
        )

    if (m := _TGLION_FREEZE.search(raw)) is not None:
        return BuyerEvent(
            EventKind.REJECTED,
            normalise_phone(m.group("phone")),
            price_cents=0,
            detail="frozen, no payment",
            raw=raw,
        )

    # Beside the freeze, because they are the same sentence from the same buyer in the same
    # burst — and each is a different fate, which is why they are three branches and not one.
    if (m := _TGLION_DELETED.search(raw)) is not None:
        return BuyerEvent(
            EventKind.DELETED,
            normalise_phone(m.group("phone")),
            price_cents=0,
            detail="the buyer signed in and found the account deleted",
            raw=raw,
        )

    # `detail` opens with the words `refusals.is_spam` reads, so a spam-limited number found
    # by this buyer is filed exactly where TG GET's `rejected due to spam` files one. One
    # fact, one bucket, whichever buyer said it.
    if (m := _TGLION_RESET.search(raw)) is not None:
        return BuyerEvent(
            EventKind.DELETED,
            normalise_phone(m.group("phone")),
            price_cents=0,
            detail="the buyer signed in and found the account reset",
            raw=raw,
        )

    if (m := _TGLION_SPAM.search(raw)) is not None:
        return BuyerEvent(
            EventKind.REJECTED,
            normalise_phone(m.group("phone")),
            price_cents=0,
            detail="refused as spam; the buyer signed in and Telegram had limited it",
            raw=raw,
        )

    # Both of these arrive before the buyer holds anything, so neither names a phone and
    # neither is a rejection: nothing was handed over. They are read here rather than in the
    # classifier because they are facts about what the bot said, not verdicts about an
    # account — the classifier decides what to do with an offer that ends this way.
    if _TGLION_TWO_STEP.search(raw) is not None:
        return BuyerEvent(
            EventKind.SECRET_REQUIRED,
            detail="the buyer is asking for the account's cloud password",
            raw=raw,
        )

    # Read *after* the one above and before everything else, because the two sentences are
    # about the same cloud password and only one of them can be answered. This one cannot:
    # the buyer wants it removed, not sent.
    if _TWO_STEP_REFUSED.search(raw) is not None:
        return BuyerEvent(
            EventKind.TWO_STEP_REFUSED,
            detail="the buyer will not take an account with a cloud password on it",
            raw=raw,
        )

    # Read beside the two above and for the same reason: it answers the number without
    # taking it, names nobody, and ends the exchange. Above the receipt patterns because
    # "already registered" is a refusal, not an acknowledgement — there is no price in it and
    # no account behind it.
    if _ALREADY_SENT.search(raw) is not None:
        phone_match = re.search(r"\+?(?P<phone>\d{6,15})", raw)
        phone = normalise_phone(phone_match.group("phone")) if phone_match else ""
        return BuyerEvent(
            EventKind.DUPLICATE,
            phone=phone,
            detail="the buyer has this number already and will not take it again",
            raw=raw,
        )

    if _TGLION_COUNTRY_FULL.search(raw) is not None:
        return BuyerEvent(
            EventKind.FULL,
            detail="the buyer has stopped taking this country for now",
            raw=raw,
        )

    if (m := _TGLION_RECEIVED.search(raw)) is not None:
        window = _TGLION_WAIT_HOURS.search(raw)
        return BuyerEvent(
            EventKind.RECEIVED,
            normalise_phone(m.group("phone")),
            price_cents=bare_to_cents(m.group("amount")),
            verification_seconds=int(window.group("hours")) * 3600 if window else None,
            detail="quoted at receipt, not yet credited",
            raw=raw,
        )

    # Both of these are answers to a number we just sent, so they are tried before the
    # receipt: a frozen account never gets one, and the code request arrives alongside it.
    if (m := _TGGET_FROZEN.search(raw)) is not None:
        return BuyerEvent(
            EventKind.FROZEN,
            normalise_phone(m.group("phone")),
            detail="the buyer froze the account; it was never handed over",
            raw=raw,
        )

    if (m := _TGLION_CODE_REQUEST.search(raw)) is not None:
        return BuyerEvent(
            EventKind.CODE_REQUESTED,
            normalise_phone(m.group("phone")),
            detail="the buyer is signing in and is asking for the login code",
            raw=raw,
        )

    if (m := _TGGET_CODE_SENT.search(raw)) is not None:
        return BuyerEvent(
            EventKind.CODE_REQUESTED,
            normalise_phone(m.group("phone")),
            detail="the buyer is signing in and wants the login code",
            raw=raw,
        )

    if (m := _TGGET_EXPIRED.search(raw)) is not None:
        return BuyerEvent(
            EventKind.REJECTED,
            normalise_phone(m.group("phone")),
            detail="the verification window expired and nothing was credited",
            raw=raw,
        )

    if (m := _TGGET_RECEIVED.search(raw)) is not None:
        window = _TGGET_WINDOW.search(raw)
        return BuyerEvent(
            EventKind.RECEIVED,
            normalise_phone(m.group("phone")),
            price_cents=bare_to_cents(m.group("amount")),
            verification_seconds=int(window.group("seconds")) if window else None,
            detail="quoted at receipt, not yet credited",
            raw=raw,
        )

    if (m := _TGGET_VERIFIED.search(raw)) is not None:
        return BuyerEvent(
            EventKind.SOLD,
            normalise_phone(m.group("phone")),
            price_cents=to_cents(m.group("amount")) or bare_to_cents(m.group("amount")),
            detail="credited",
            raw=raw,
        )

    if (m := _TGLION_SOLD.search(raw)) is not None:
        return BuyerEvent(
            EventKind.SOLD,
            normalise_phone(m.group("phone")),
            price_cents=to_cents(m.group("amount")) or bare_to_cents(m.group("amount")),
            detail="credited",
            raw=raw,
        )

    # BOT - STAR, last: every pattern above is a different sentence, and putting these here
    # means nothing that worked before can be shadowed by them.
    if (m := _BOTSTAR_SESSION_GONE.search(raw)) is not None:
        return BuyerEvent(
            EventKind.REJECTED,
            normalise_phone(m.group("phone")),
            detail="the buyer's own session was signed out with ours; it cannot confirm",
            raw=raw,
        )

    if (m := _REFUSED_DUE_TO.search(raw)) is not None:
        unlock = _UNLOCK_CODE.search(raw)
        code = unlock.group("code") if unlock is not None else ""
        reason = m.group("reason").strip().rstrip(".!").strip()
        said = "refused as spam" if reason.lower() == "spam" else f"refused: {reason}"
        return BuyerEvent(
            EventKind.REJECTED,
            normalise_phone(m.group("phone")),
            price_cents=0,
            detail=said + (f"; 🔓 {code}" if code else ""),
            raw=raw,
            code=code,
        )

    if (m := _BOTSTAR_CONFIRMED.search(raw)) is not None:
        return BuyerEvent(
            EventKind.SOLD,
            normalise_phone(m.group("phone")),
            detail="confirmed",
            raw=raw,
        )

    if (m := _BOTSTAR_RECEIVED.search(raw)) is not None:
        # The amount is never in the text. It is the label of the button underneath, and this
        # is the only moment this buyer ever states what one number is worth - its credit,
        # hours later, names no figure at all. A quote, not a credit: the RECEIVED branch puts
        # it on ``offer.quoted_price_cents``.
        return BuyerEvent(
            EventKind.RECEIVED,
            normalise_phone(m.group("phone")),
            price_cents=button_price_cents(buttons),
            detail="acknowledged; pays once our session is gone and the button is pressed",
            raw=raw,
        )

    return None


def parse_events(texts: list[str]) -> list[BuyerEvent]:
    return [event for event in (parse_event(t) for t in texts) if event is not None]


# --- balance mirrors --------------------------------------------------------

_ID = re.compile(r"(?:account\s+)?id[:\s|]*?(\d{5,})", re.I)
_VERIFIED_COUNT = re.compile(r"verified\s+accounts?\s*[:\-]?\s*(\d+)", re.I)
_UNVERIFIED_COUNT = re.compile(r"unverified\s+accounts?\s*[:\-]?\s*(\d+)", re.I)
_TOTAL_BALANCE = re.compile(r"total\s+balance\s*[:\-]?\s*([\d.,]+\s*\$?)", re.I)
#: 💵 Your user account in the robot: / 👤ID: 1425822773 / 💰 Your balance: 0$   (BOT - STAR)
#: Seventy-one of these sat on one account's record unread, and the Buyers card said *not
#: read* about a buyer that answers every /coin with its books.
_YOUR_BALANCE = re.compile(r"your\s+balance\s*[:\-]?\s*([\d.,]+\s*\$?)", re.I)
_BALANCE_SELL = re.compile(r"balance\s+sell\s*\|?\s*([\d.,]+\s*(?:USD|\$)?)", re.I)
_TOTAL_SELL = re.compile(r"total\s+sell\s*:?\s*\[?\s*(\d+)", re.I)
_RANK = re.compile(r"rank\s*[:\|]?\s*([A-Za-z0-9]+)", re.I)


def parse_balance(text: str) -> BuyerBalance | None:
    """TG GET's ``/account`` and TG-Lion's ``/settings`` — the buyer's own books.

    Neither figure appears in any inherited ledger, which is exactly why reconciliation
    reads them (**D24**).
    """
    if not text:
        return None
    raw = text.strip()

    balance = _TOTAL_BALANCE.search(raw) or _BALANCE_SELL.search(raw) or _YOUR_BALANCE.search(raw)
    verified = _VERIFIED_COUNT.search(raw)
    total_sell = _TOTAL_SELL.search(raw)
    if balance is None and verified is None and total_sell is None:
        return None

    account_id = _ID.search(raw)
    unverified = _UNVERIFIED_COUNT.search(raw)
    rank = _RANK.search(raw)

    return BuyerBalance(
        account_id=int(account_id.group(1)) if account_id else None,
        balance_cents=to_cents(balance.group(1)) if balance else None,
        sold_count=int(verified.group(1))
        if verified
        else (int(total_sell.group(1)) if total_sell else None),
        unverified_count=int(unverified.group(1)) if unverified else None,
        rank=rank.group(1) if rank else None,
        raw=raw,
    )
