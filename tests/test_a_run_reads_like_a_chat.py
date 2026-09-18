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

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CHAT_TS = ROOT / "app/web/src/features/inventory/chat.ts"

#: (direction, what was written, the kind it must read as, the words it must say)
LINES = [
    # what we send
    ("out", "/sell", "command", "/sell"),
    ("out", "/start", "command", "/start"),
    ("out", "+66951234567", "number", "+66951…567"),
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
    # BOT - STAR
    ("in", "⚠️ ⚠️ Error, the number is already registered.", "duplicate", "Already has this number"),
    ("in", "🎉 Congratulations, number +66951234567 confirmed", "paid", "Paid"),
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


def _node() -> list[str]:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is not installed here; the web build's own machine runs this")
    version = subprocess.run([node, "--version"], capture_output=True, text=True).stdout.strip()
    major, minor = (int(part) for part in version.lstrip("v").split(".")[:2])
    if (major, minor) < (22, 6):
        pytest.skip(f"Node {version} cannot run TypeScript; 22.6 or newer can")
    return [node] if (major, minor) >= (23, 6) else [node, "--experimental-strip-types"]


def _read(entries: list[dict], tmp_path: Path) -> list[dict]:
    script = tmp_path / "read.mjs"
    script.write_text(
        "import { readFileSync } from 'node:fs';\n"
        "const mod = await import(process.argv[2]);\n"
        "const entries = JSON.parse(readFileSync(0, 'utf-8'));\n"
        "process.stdout.write(JSON.stringify(entries.map((e) => mod.readMessage(e))));\n",
        encoding="utf-8",
    )
    done = subprocess.run(
        [*_node(), str(script), CHAT_TS.as_uri()],
        input=json.dumps(entries),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_each_line_reads_as_what_it_is(tmp_path: Path) -> None:
    read = _read([{"direction": d, "text": t} for d, t, _, _ in LINES], tmp_path)
    for (direction, text, kind, words), got in zip(LINES, read, strict=True):
        assert got["kind"] == kind, (text, got)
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
    """The list beside the chat masks every number; the chat and its hovers must not undo it."""
    read = _read([{"direction": d, "text": t} for d, t, _, _ in LINES], tmp_path)
    for got in read:
        for shown in (got["text"], got["original"]):
            assert "951234567" not in shown and "4141234567" not in shown
            assert "7123456789" not in shown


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
