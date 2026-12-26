"""A buyer's price list that outgrows one Telegram message is read whole, and never half-read.

Review P1 (`docs/REVIEW-2026-11-11.md`), High. A price *command* returns the buyer's whole
list, so a country absent from it is taken as "they stopped buying" and delisted. Two things
made that dangerous once a list approaches Telegram's 4,096-unit message cap:

* ``await_reply`` returned on the **first** message and stopped listening, so a list split
  across two messages was read as only its first.
* ``_ask`` then filed that half as the buyer's whole answer (``full_list=True``), delisting
  every country on the unread tail with a false "no longer in the list".

BOT - STAR out-pays the others in sixteen countries and its ``/cap`` reply was measured at 94%
of the cap on 2026-11-09, rising about eleven characters a day — so this was days away, not
hypothetical.

The fix, both halves:

* the price path asks ``await_reply`` to keep collecting until the bot is quiet for ~2s
  (``quiet_s``), so the continuation is gathered (the real gateway; the fake already drains
  every queued message at once);
* and ``_ask`` skips the delisting sweep when the answer ends at the cap — a near-cap last
  message is almost certainly cut there, and a missing tail is not evidence of anything.

The gateway's quiet-period collection is live-network behaviour; what is tested here is the
cap arithmetic (in characters) and that ``_ask`` ingests a near-cap
answer with ``full_list=False`` and a short one with ``full_list=True``.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from app.server.infra.telegram import Message
from app.server.services import price_sync

# -------------------------------------------------------------- the cap arithmetic (pure)


def test_a_list_longer_than_the_cap_in_utf16_units_is_whole() -> None:
    """The cap was counted in UTF-16 units, where a flag is four and not two characters.

    TG-LioN's list came in **one** message of 4,172 to 4,228 units, eleven times in the owner's
    log of 2026-12-24 to 26. No message is longer than the cap, so the cap is not in those units.
    Counted so, every one of its lists was taken for cut, and a country it had stopped buying was
    never taken off the Prices page.
    """
    line = "[🇩🇪]+49–DE: 1.85$"
    text = "\n".join([line] * 211)
    assert len(text.encode("utf-16-le")) // 2 > price_sync.TELEGRAM_MESSAGE_CAP
    whole = Message(id=2, peer_id=1, text=text, at="")
    assert price_sync._looks_truncated([whole]) is False


def test_a_reply_that_ends_at_the_cap_looks_truncated() -> None:
    at_cap = Message(id=2, peer_id=1, text="x" * price_sync.TELEGRAM_MESSAGE_CAP, at="")
    just_under = Message(
        id=2,
        peer_id=1,
        text="x" * (price_sync.TELEGRAM_MESSAGE_CAP - price_sync.NEAR_CAP_MARGIN - 1),
        at="",
    )
    assert price_sync._looks_truncated([at_cap]) is True
    assert price_sync._looks_truncated([just_under]) is False


def test_truncation_is_judged_on_the_last_message_not_the_first() -> None:
    big = Message(id=1, peer_id=1, text="x" * price_sync.TELEGRAM_MESSAGE_CAP, at="")
    small = Message(id=2, peer_id=1, text="🇩🇪+49 → $1.85", at="")
    # A big message followed by a short remainder is a complete list: the tail is the short one.
    assert price_sync._looks_truncated([big, small]) is False
    # Trailing empty messages are ignored; the last message with text is what is judged.
    blank = Message(id=3, peer_id=1, text="", at="")
    assert price_sync._looks_truncated([big, blank]) is True


def test_no_reply_is_not_truncated() -> None:
    assert price_sync._looks_truncated([]) is False


# ------------------------------------------------------------------ _ask wiring (stubbed)


@dataclass
class _StubClient:
    """Just enough of the gateway for ``_ask``: a command is sent, and a scripted list of
    messages comes back. Records the keyword arguments ``_ask`` passes to ``await_reply``."""

    messages: list[Message]
    sent: list[str] = field(default_factory=list)
    await_kwargs: dict = field(default_factory=dict)

    async def send(self, peer, command: str) -> Message:
        self.sent.append(command)
        return Message(id=1, peer_id=peer.peer_id, text="", at="", outgoing=True)

    async def await_reply(self, peer, after_id, timeout_s, *, quiet_s=None) -> list[Message]:
        self.await_kwargs = {"timeout_s": timeout_s, "quiet_s": quiet_s}
        return self.messages


def _run_ask(
    monkeypatch, messages: list[Message]
) -> tuple[dict, price_sync.SyncReport, _StubClient]:
    """Drive ``_ask`` with a stub client, capturing the one ``_ingest`` call it makes."""
    captured: dict = {}

    def _fake_ingest(buyer_key, text, source, report, *, actor, quiet=False, full_list=False):
        captured.update(
            buyer_key=buyer_key,
            text=text,
            source=source,
            full_list=full_list,
            parsed_before=report.parsed,
        )
        report.parsed += (
            1  # stand in for "a price was read", so _ask does not report "nothing parsed"
        )

    monkeypatch.setattr(price_sync, "_ingest", _fake_ingest)
    monkeypatch.setattr(price_sync, "_retire_no_reply", lambda key: None)

    client = _StubClient(messages=messages)
    target = {"key": "botstar", "command": "/cap", "peer_id": 4242}
    report = price_sync.SyncReport()
    asyncio.run(price_sync._ask(client, target, report, actor="operator"))
    return captured, report, client


def _country_line(iso: str, dial: str, price: str) -> str:
    return f"🇩🇪{dial} {iso} → ${price}"


def test_a_two_message_list_is_joined_and_both_halves_are_read(monkeypatch) -> None:
    head = Message(
        id=2, peer_id=4242, text="\n".join(_country_line("AA", "+1", "1") for _ in range(10)), at=""
    )
    tail = Message(id=3, peer_id=4242, text=_country_line("ZZ", "+99", "9"), at="")

    captured, _report, client = _run_ask(monkeypatch, [head, tail])

    assert captured["text"] == head.text + "\n" + tail.text, "both messages reach the parser"
    assert client.await_kwargs["quiet_s"] == price_sync.REPLY_QUIET_S, (
        "the price path asks await_reply to keep collecting until the bot is quiet"
    )


def test_a_near_cap_answer_is_ingested_without_delisting(monkeypatch) -> None:
    near_cap = Message(id=2, peer_id=4242, text="x" * (price_sync.TELEGRAM_MESSAGE_CAP - 10), at="")

    captured, _report, _client = _run_ask(monkeypatch, [near_cap])

    assert captured["full_list"] is False, (
        "a reply that ends at the cap may be missing a tail; the delisting sweep must be skipped"
    )
    assert captured["text"] == near_cap.text, "what was read is still ingested — no price is lost"


def test_a_short_answer_is_still_the_whole_list(monkeypatch) -> None:
    short = Message(
        id=2,
        peer_id=4242,
        text="\n".join(_country_line("AA", "+1", "1") for _ in range(20)),
        at="",
    )

    captured, _report, _client = _run_ask(monkeypatch, [short])

    assert captured["full_list"] is True, (
        "a list comfortably under the cap is the buyer's whole answer; absence still delists"
    )
