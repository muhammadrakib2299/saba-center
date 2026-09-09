"""A price must not oscillate, and the same fall must not be announced every hour.

From the 2026-09-07 audit. ``_upsert`` overwrote whatever was there regardless of source or
age, and the hourly pass replays a seven-day channel window *before* it asks the bot — so any
country where the two disagree flips twice an hour, writes two ``buyer_price_history`` rows an
hour that look like real moves, and raises a fresh ``price_drop`` alert each time with no
dedup at all.

**D26** describes behaviour the code did not have. Three rules make it true:

* an observation older than the one on record never overwrites it;
* the bot's own list is authoritative inside its refresh window, because a direct answer
  outranks a headline (the same reasoning ``_ask`` already applies when it listens first and
  asks second);
* one open ``price_drop`` per buyer and country, not one per pass.

The third is the one that showed up as damage: §131 found **972 alert rows written in
thirty-four minutes**, on their way to 41,000 a day.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Buyer, BuyerCountryPrice, PriceAlert


def _buyer(session) -> Buyer:
    buyer = session.scalar(select(Buyer).where(Buyer.key == "botstar"))
    if buyer is None:
        buyer = Buyer(
            key="botstar",
            display_name="BOT - STAR",
            bot_handle="@STTAR1_BOT",
            peer_id=7791593059,
            active=True,
        )
        session.add(buyer)
        session.flush()
    return buyer


def _price(session, iso: str = "sy") -> BuyerCountryPrice | None:
    return session.scalar(select(BuyerCountryPrice).where(BuyerCountryPrice.country_iso == iso))


LIST_75 = "-Syria: 🇸🇾 - $0.75 - +963"
LIST_40 = "-Syria: 🇸🇾 - $0.40 - +963"


def test_an_older_observation_does_not_overwrite_a_newer_one(data_dir) -> None:
    """A channel window is months of history read in one go. Replaying it must not walk a
    country backwards to a price the buyer has since changed."""
    from app.server.services.pricing import ingest_price_list

    now = utcnow()
    with session_scope() as session:
        buyer = _buyer(session)
        ingest_price_list(session, buyer, LIST_75, source="command", observed_at=now)
        session.flush()
        assert _price(session).price_cents == 75

        # A post from a week ago, read now.
        ingest_price_list(
            session, buyer, LIST_40, source="channel", observed_at=now - timedelta(days=7)
        )
        session.flush()
        assert _price(session).price_cents == 75, "an August post is not today's price"


def test_the_bots_own_list_outranks_a_channel_inside_its_window(data_dir) -> None:
    """A direct answer outranks a headline — the rule `_ask` already follows by listening
    first and asking second. Here it is enforced on the table rather than on the order."""
    from app.server.services.pricing import ingest_price_list

    now = utcnow()
    with session_scope() as session:
        buyer = _buyer(session)
        ingest_price_list(session, buyer, LIST_75, source="command", observed_at=now)
        session.flush()

        # A channel post from a minute ago: newer, but a headline.
        ingest_price_list(
            session, buyer, LIST_40, source="channel", observed_at=now + timedelta(minutes=1)
        )
        session.flush()
        assert _price(session).price_cents == 75


def test_a_channel_still_fills_in_a_country_the_bot_never_listed(data_dir) -> None:
    """The guard must not make a channel useless — it is BOT - STAR's only working source."""
    from app.server.services.pricing import ingest_price_list

    with session_scope() as session:
        buyer = _buyer(session)
        ingest_price_list(session, buyer, LIST_40, source="channel", observed_at=utcnow())
        session.flush()
        assert _price(session).price_cents == 40


def test_a_stale_bot_price_gives_way_to_a_fresh_channel_post(data_dir) -> None:
    """Authority expires. Once the bot's list is older than its refresh window, a channel post
    is the better fact — which is exactly BOT - STAR, silent since 10 August."""
    from app.server.services.pricing import ingest_price_list

    with session_scope() as session:
        buyer = _buyer(session)
        ingest_price_list(
            session,
            buyer,
            LIST_75,
            source="command",
            observed_at=datetime(2026, 8, 10, 14, 0, tzinfo=UTC),
        )
        session.flush()
        ingest_price_list(session, buyer, LIST_40, source="channel", observed_at=utcnow())
        session.flush()
        assert _price(session).price_cents == 40


def test_the_same_fall_raises_one_alert_not_one_per_pass(data_dir) -> None:
    """§131 found 972 of these written in thirty-four minutes."""
    from app.server.services.pricing import ingest_price_list

    with session_scope() as session:
        buyer = _buyer(session)
        ingest_price_list(session, buyer, LIST_75, source="command", observed_at=utcnow())
        session.flush()
        for n in range(3):
            ingest_price_list(
                session,
                buyer,
                LIST_40,
                source="command",
                observed_at=utcnow() + timedelta(minutes=n + 1),
            )
            session.flush()

        open_drops = list(
            session.scalars(
                select(PriceAlert).where(
                    PriceAlert.code == "price_drop", PriceAlert.acknowledged_at.is_(None)
                )
            )
        )
    assert len(open_drops) == 1
