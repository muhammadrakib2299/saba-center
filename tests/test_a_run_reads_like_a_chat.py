"""A run's transcript reads as a chat: short, clean, numbers masked, the code never shown (§270).

**Asked**, 2026-09-18, of the run console: *"don't need to show in UI full text like make it
short and clean, and this modal make it like a mobile device, and our system nicely sent numbers
and otp code like nice way chatting or conversation"*.

`features/inventory/chat.ts` reads each transcript line into a bubble: which side, what kind, a
few words. These run it under Node against the sentences the three buyers and the run itself
really write — taken from this installation's own transcripts, with the numbers swapped for
made-up ones — and hold it to three things: each reads as what it is, every number is masked,
and **the login code is never drawn as digits** (**D44**), even from a line that looks like one.
"""

from __future__ import annotations

from pathlib import Path

from tests.conftest import run_typescript

ROOT = Path(__file__).resolve().parents[1]
CHAT_TS = ROOT / "app/web/src/features/inventory/chat.ts"

#: (direction, what was written, the kind it must read as, the words it must say)
LINES = [
    # what we send — masked the way the list beside it masks (the server's `phones.mask`)
    ("out", "/sell", "command", "/sell"),
    ("out", "/start", "command", "/start"),
    ("out", "+66951234567", "number", "66951…567"),
    ("out", "«login code»", "code", "Login code"),
    # TG-LioN
    ("in", "Send phone number ⌕ Prices", "ask-number", "Send a number"),
    ("in", "🔵 Please wait...", "wait", "Please wait…"),
    ("in", "[🇹🇭]-Send Code +66951234567", "ask-code", "Send the code"),
    ("in", "👎 Number already exists", "duplicate", "Already has this number"),
    ("in", "🔴 Deleted +584141234567 No Add", "refusal", "Deleted — no pay"),
    ("in", "❄️ Freeze +584141234567 No Add", "refusal", "Frozen — no pay"),
    ("in", "🎉 Congrats +584141234567 Add 0.60$", "paid", "Paid $0.60"),
    # TG GET
    (
        "in",
        "Welcome to the account receiving bot!\n\n- To start, send the default account",
        "ask-number",
        "Send a number",
    ),
    ("in", "🔄 Processing, please wait...", "wait", "Please wait…"),
    ("in", "🇬🇧 The code sent to number +447123456789\n\n/cancel", "ask-code", "Send the code"),
    ("in", "- Checking code..", "wait", "Please wait…"),
    (
        "in",
        "❕| Error, phone number capacity for this country is full! Please check the required countries channel•\n\n🌍 | Thailand 🇹🇭",
        "full",
        "Thailand is full",
    ),
    ("in", "Account received ✅\nrejected due to spam! 🔓 : ixTSBr", "refusal", "Refused — spam"),
    (
        "in",
        "Number verification expired.. Nothing was added to your balance..",
        "refusal",
        "Expired — nothing added",
    ),
    (
        "in",
        "❕- Sorry, you must cancel two-step verification before adding the account due to tight restrictions.",
        "text",
        "Wants two-step removed",
    ),
    # §271 — four real sentences the first cut read as something they are not
    ("in", "[⚠️]-Send Password [two-step]", "text", "Asks for the 2FA password"),
    (
        "in",
        "⚠️ Number verification expired.. \n- Number: +380964802015\n"
        "- Nothing was added to your balance..\n- Reason: Number deleted or withdrawn..",
        "refusal",
        "Expired — nothing added",
    ),
    ("in", "❗ Cannot verify the number +5581985014584", "refusal", "Refused — could not verify"),
    (
        "in",
        "❗ Cannot verify the account with number +447507346261, you have an active session "
        "you haven't logged out from. Please wait 24 hours to verify the number ⏰•",
        "text",
        "Another device is on it — 24h",
    ),
    (
        "in",
        "📵 | You are banned due to too many incorrect code requests!\n"
        "Your ban will end in : 2026-08-26 02:08:29 AM",
        "text",
        "Banned until 2026-08-26 02:08:29 AM",
    ),
    # BOT - STAR
    ("in", "⚠️ ⚠️ Error, the number is already registered.", "duplicate", "Already has this number"),
    ("in", "🎉 Congratulations, number +66951234567 confirmed", "paid", "Paid"),
    (
        "in",
        "❕ The account cannot be confirmed because the bot session with the number has been "
        "removed +584248888865!",
        "refusal",
        "Refused — bot session gone",
    ),
    # the run's own notes
    (
        "system",
        "1 other device(s) signed in — left alone, and the number handed over as it is (D83)",
        "text",
        "1 other device on it — left alone",
    ),
    (
        "system",
        "the login code was already in the account's chat",
        "text",
        "Code found in the account's chat",
    ),
    ("system", "login code received; holding it 1s", "text", "Code in hand — holding 1s"),
    (
        "system",
        "this buyer will not credit until the account is signed out",
        "text",
        "Signing out for the buyer",
    ),
    (
        "system",
        "the buyer has this number already and will not take it again; nothing was handed over — moving on",
        "text",
        "Nothing handed over — next number",
    ),
    (
        "system",
        "Telegram's service chat for this account is empty or unreadable — no login code has ever been delivered here.",
        "text",
        "No code in the account's chat",
    ),
    (
        "system",
        "could not connect through its exit: +584141234567: the exit is fine (gate.example:1000 answered in 272 ms) — Telegram did not finish the sign-in within 45s",
        "text",
        "Couldn't sign in to the account",
    ),
    # §271: a read that failed is not an empty chat (§241), in either of the server's sentences
    (
        "system",
        "the account's own Telegram could not be read (ConnectionError: 0 bytes read) — not "
        "deciding anything from that",
        "text",
        "Couldn't read the account's chat",
    ),
    (
        "system",
        "Telegram's service chat for this account could not be read (ConnectionError), so nothing "
        "is known about what arrived. Check the account's exit and try again.",
        "text",
        "Couldn't read the account's chat",
    ),
    # §271: both carry the whole number, and both were drawn with it
    ("system", "dry run — would submit +66951234567, and did not", "text", None),
    ("system", "Note: 🇬🇧 Account +447123456789 received!", "text", None),
]

RECEIPTS = [
    # (what the buyer wrote, the price, how long until it confirms)
    (
        "Account Received completed-[ 🇹🇭 ]\n⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯\n• Number: +66951234567\n• Sell price: 0.20 USD ✓\n• Country wait time: 18 hrs ✓",
        "$0.20",
        "18h",
    ),
    (
        "- Account received \n- Number • +447123456789 [ 🇬🇧 ] \n- Price ( 0.30 )\n! Account will be automatically verified after 21600 seconds •",
        "$0.30",
        "6h",
    ),
    ("🇹🇭 Account +66951234567 received!", None, None),
]


def _read(entries: list[dict], tmp_path: Path) -> list[dict]:
    """`own` on an entry is the account's number as the list masks it, for the reader to tell
    a line about it from a line about another."""
    return run_typescript(CHAT_TS, "input.map((e) => mod.readMessage(e, e.own))", entries, tmp_path)


def test_each_line_reads_as_what_it_is(tmp_path: Path) -> None:
    read = _read([{"direction": d, "text": t} for d, t, _, _ in LINES], tmp_path)
    for (direction, text, kind, words), got in zip(LINES, read, strict=True):
        assert got["kind"] == kind, (text, got)
        if words is not None:
            assert got["text"] == words, (text, got["text"])
        side = {"out": "out", "in": "in", "system": "note"}[direction]
        assert got["side"] == side


def test_a_receipt_says_the_money_and_the_wait(tmp_path: Path) -> None:
    read = _read([{"direction": "in", "text": text} for text, _, _ in RECEIPTS], tmp_path)
    for (text, price, wait), got in zip(RECEIPTS, read, strict=True):
        assert got["kind"] == "receipt", (text, got)
        assert got["price"] == price, (text, got)
        assert got["confirmsIn"] == wait, (text, got)


def test_no_number_is_drawn_whole(tmp_path: Path) -> None:
    """The list beside the chat masks every number; the chat and its hovers must not undo it —
    the receipts and the app's own notes included, which the first cut never fed it (§271)."""
    entries = [{"direction": d, "text": t} for d, t, _, _ in LINES]
    entries += [{"direction": "in", "text": text} for text, _, _ in RECEIPTS]
    for got in _read(entries, tmp_path):
        for shown in (got["text"], got["original"]):
            assert "951234567" not in shown and "4141234567" not in shown, shown
            assert "7123456789" not in shown and "8888865" not in shown, shown


def test_a_date_is_not_a_phone_number(tmp_path: Path) -> None:
    """§271. TG GET's ban says until when on its second line; `2026-08-26 02:08:29` is ten
    digits with dashes between them, and the mask took it for a number — in the hover as well,
    so the one fact worth keeping was unreadable anywhere in the console."""
    ban = (
        "📵 | You are banned due to too many incorrect code requests!\n"
        "Your ban will end in : 2026-08-26 02:08:29 AM"
    )
    (got,) = _read([{"direction": "in", "text": ban}], tmp_path)
    assert "2026-08-26 02:08:29" in got["text"]
    assert "2026-08-26 02:08:29" in got["original"]


def test_a_verdict_about_another_number_says_so(tmp_path: Path) -> None:
    """§271. The run logs every reply it hears into the transcript of the account it is on, and
    only then asks whose number the reply names — so TG-LioN's verdict on the number before
    lands in this one's wait. Drawn as this account's own green *Paid* or red *Frozen*, it
    contradicted the sticker beside it."""
    own = "66951…567"
    about_this, about_that, frozen_that = _read(
        [
            {"direction": "in", "text": "🎉 Congrats +66951234567 Add 0.60$", "own": own},
            {"direction": "in", "text": "🎉 Congrats +584141234567 Add 0.60$", "own": own},
            {"direction": "in", "text": "❄️ Freeze +584141234567 No Add", "own": own},
        ],
        tmp_path,
    )
    assert (about_this["kind"], about_this["text"]) == ("paid", "Paid $0.60")
    for other in (about_that, frozen_that):
        assert other["kind"] == "text" and other["tone"] == "neutral", other
        assert other["about"] == "58414…567"
        assert other["text"].startswith("About 58414…567"), other["text"]


def test_the_login_code_is_never_drawn_as_digits(tmp_path: Path) -> None:
    """The transcript writes `«login code»` (**D44**). A line that is a code anyway — a bare four
    to eight digits going out — is drawn as the masked key bubble, and its hover says so."""
    read = _read(
        [{"direction": "out", "text": "«login code»"}, {"direction": "out", "text": "73911"}],
        tmp_path,
    )
    for got in read:
        assert got["kind"] == "code"
        assert not any(ch.isdigit() for ch in got["text"] + got["original"]), got
