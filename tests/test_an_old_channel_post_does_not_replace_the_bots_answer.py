"""A channel post from before the buyer's own answer does not replace that answer.

Found by the 2026-11-11 review (`docs/REVIEW-2026-11-11.md`, **P3**). Every hour the price
pass replays seven days of a buyer's channel and then asks the buyer's bot. A post carries its
own date and the replay did not pass it on, so every post in the window was an observation
made *now* — and the one rule that puts a bot's answer above a headline is a one-hour window,
the same length as the hour between passes. At the next pass the answer was an hour old, the
window had just closed, and a post from five days ago replaced it: the country flipped to a
price the buyer had since changed, a history row and sometimes a *price cut* notice were
written, and seconds later the bot's answer flipped it back. If the bot did not answer that
pass, the old price stayed.

The post's date is used for exactly one thing: a headline replaces a direct answer only when
it is **newer than the answer**. It is *not* what the price is stamped with — a channel-only
country is fresh because it was read this hour, and routing refuses a price it has not seen
for six hours.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.server.domain.states import Transport
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import (
    Buyer,
    BuyerChannel,
    BuyerCountryPrice,
    BuyerPriceHistory,
    PriceAlert,
)
from app.server.infra.telegram import Message
from app.server.schema import ensure_schema
from app.server.services import price_sync
from app.server.services.pricing import DEFAULT_MAX_AGE

BUYER = "tglion"
CHANNEL_PEER = -1001234567890


def _post(message_id: int, text: str, *, ago: timedelta | None) -> Message:
    at = "" if ago is None else (utcnow() - ago).isoformat()
    return Message(id=message_id, peer_id=CHANNEL_PEER, text=text, at=at)


@dataclass
class _Channel:
    """Just enough of the connected account for ``_listen``: the channel's posts."""

    posts: list[Message]

    async def history(self, peer, *, limit, since=None):
        return list(self.posts)


@pytest.fixture
def buyer():
    ensure_schema()
    with session_scope() as session:
        row = Buyer(
            key=BUYER,
            display_name="TG-Lion",
            bot_handle="tglion_bot",
            active=True,
            transport=Transport.BOT_CHAT,
        )
        session.add(row)
        session.flush()
        channel = BuyerChannel(
            buyer_id=row.id, channel_peer_id=CHANNEL_PEER, title="TG-Lion prices", active=True
        )
        session.add(channel)
        session.flush()
        return {"id": row.id, "channel_id": channel.id}


def _the_bot_said(buyer, iso: str, cents: int, *, ago: timedelta) -> None:
    with session_scope() as session:
        session.add(
            BuyerCountryPrice(
                buyer_id=buyer["id"],
                country_iso=iso,
                price_cents=cents,
                source="command",
                observed_at=utcnow() - ago,
            )
        )


def _listen(buyer, posts: list[Message]) -> price_sync.SyncReport:
    """The hourly pass's read of the channel: the whole window, as `sync` calls it."""
    report = price_sync.SyncReport()
    target = {"key": BUYER, "channels": []}
    channel = {
        "peer_id": CHANNEL_PEER,
        "title": "TG-Lion prices",
        "id": buyer["channel_id"],
        "last_post_at": None,
        "handle": "",
        "retry_after_at": None,
    }
    asyncio.run(price_sync._listen(_Channel(posts), target, channel, report, actor="test"))
    return report


def _price(buyer, iso: str) -> BuyerCountryPrice:
    with session_scope() as session:
        row = session.get(BuyerCountryPrice, (buyer["id"], iso))
        assert row is not None, f"no price on record for {iso}"
        session.expunge(row)
        return row


MX_AT_45 = "+52 | 🇲🇽 | Mexico | 0.45$"
MX_AT_70 = "+52 | 🇲🇽 | Mexico | 0.70$"
UZ_AT_40 = "+998 | 🇺🇿 | Uzbekistan | 0.40$"


def test_the_posts_these_tests_use_are_read(buyer):
    """Or every test below would pass by reading nothing."""
    report = _listen(buyer, [_post(1, MX_AT_45, ago=timedelta(days=5))])

    assert report.parsed == 1
    assert _price(buyer, "mx").price_cents == 45


def test_a_post_from_before_the_answer_does_not_replace_it(buyer):
    """The review's case: the answer is just over an hour old, the post is five days old."""
    _the_bot_said(buyer, "mx", 90, ago=timedelta(minutes=61))

    _listen(buyer, [_post(1, MX_AT_45, ago=timedelta(days=5))])

    row = _price(buyer, "mx")
    assert (row.price_cents, row.source) == (90, "command")


def test_nothing_is_written_about_a_move_that_did_not_happen(buyer):
    """No history row and no *price cut* notice for a post the buyer has since changed."""
    _the_bot_said(buyer, "mx", 90, ago=timedelta(minutes=61))

    _listen(buyer, [_post(1, MX_AT_45, ago=timedelta(days=5))])

    with session_scope() as session:
        history = session.scalars(
            select(BuyerPriceHistory).where(
                BuyerPriceHistory.buyer_id == buyer["id"],
                BuyerPriceHistory.source == "channel",
            )
        ).all()
        alerts = session.scalars(
            select(PriceAlert).where(
                PriceAlert.buyer_id == buyer["id"], PriceAlert.code == "price_drop"
            )
        ).all()
    assert history == []
    assert alerts == []


def test_a_post_newer_than_a_stale_answer_does_replace_it(buyer):
    """BOT - STAR: the bot went quiet and its channel is the better fact (the rule as it was)."""
    _the_bot_said(buyer, "mx", 90, ago=timedelta(hours=3))

    _listen(buyer, [_post(1, MX_AT_70, ago=timedelta(hours=1))])

    row = _price(buyer, "mx")
    assert (row.price_cents, row.source) == (70, "channel")


def test_inside_its_hour_the_answer_stands_even_against_a_newer_post(buyer):
    """The window, unchanged."""
    _the_bot_said(buyer, "mx", 90, ago=timedelta(minutes=10))

    _listen(buyer, [_post(1, MX_AT_70, ago=timedelta(minutes=5))])

    assert _price(buyer, "mx").price_cents == 90


def test_the_newest_post_about_a_country_is_the_one_that_is_dated(buyer):
    """An old post and a new one for the same country, the answer between them: the new one
    is newer than the answer, and it is the one whose price the window keeps."""
    _the_bot_said(buyer, "mx", 90, ago=timedelta(hours=3))

    _listen(
        buyer,
        [
            _post(1, MX_AT_45, ago=timedelta(days=5)),
            _post(2, MX_AT_70, ago=timedelta(hours=1)),
        ],
    )

    assert _price(buyer, "mx").price_cents == 70


def test_one_country_held_back_does_not_hold_the_others_back(buyer):
    _the_bot_said(buyer, "mx", 90, ago=timedelta(hours=2))

    _listen(
        buyer,
        [
            _post(1, MX_AT_45, ago=timedelta(days=5)),
            _post(2, UZ_AT_40, ago=timedelta(days=4)),
        ],
    )

    assert _price(buyer, "mx").price_cents == 90
    assert (_price(buyer, "uz").price_cents, _price(buyer, "uz").source) == (40, "channel")


def test_a_channel_only_country_is_still_fresh_after_the_pass(buyer):
    """The post's date decides *who wins*, never *how fresh*: routing refuses a price not
    seen for six hours, and a country only the channel prices is seen every pass."""
    _listen(buyer, [_post(1, UZ_AT_40, ago=timedelta(days=4))])

    age = utcnow() - _price(buyer, "uz").observed_at
    assert age < timedelta(minutes=1)
    assert age < DEFAULT_MAX_AGE


def test_a_post_with_no_date_is_read_as_it_always_was(buyer):
    """Nothing to compare, so nothing is concluded from it."""
    _the_bot_said(buyer, "mx", 90, ago=timedelta(hours=3))

    _listen(buyer, [_post(1, MX_AT_70, ago=None)])

    assert _price(buyer, "mx").price_cents == 70
