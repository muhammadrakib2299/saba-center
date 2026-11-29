"""A price command that goes quiet behind a live channel reaches the bell (review P2).

A price *command* (``/cap``, ``/list``) returning the buyer's whole list is what routing runs
on. The stale-price notice reads the newest price of *any* source, and a price *channel* is
stamped on every pass — so when BOT - STAR's ``/cap`` returned nothing readable from 5 to 9 Nov
2026 while its channel kept posting, the newest price stayed fresh and nothing on the bell said
the command had died. Routing quietly worked from four-day-old numbers.

The fix records per-buyer, per-source feed health on every pass — how many prices the command
returned, and when it last returned any — and the bell reads *that*: a feed still being asked,
returning nothing, against a list it has read before. ``pricing.record_feed_health`` writes it;
``notifications._dead_feeds`` reads it.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Base, Buyer, PriceFeedHealth
from app.server.schema import ensure_schema
from app.server.services import notifications, pricing


@pytest.fixture
def session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as db:
        yield db
    engine.dispose()


def _buyer(session: Session, key: str = "botstar", *, active: bool = True) -> Buyer:
    buyer = Buyer(key=key, display_name=key.upper(), bot_handle=f"{key}_bot", active=active)
    session.add(buyer)
    session.flush()
    return buyer


WINDOW = timedelta(hours=3)


# ---------------------------------------------------------------- recording the health


def test_a_pass_that_read_prices_sets_the_count_and_the_time(session: Session) -> None:
    buyer = _buyer(session)
    now = utcnow()

    row = pricing.record_feed_health(session, buyer, "command", 212, now=now)

    assert (row.last_parsed, row.best_count) == (212, 212)
    assert row.last_ok_at == now and row.last_checked_at == now


def test_a_pass_that_read_nothing_keeps_the_best_and_the_last_good_time(session: Session) -> None:
    buyer = _buyer(session)
    first = utcnow() - timedelta(days=4)
    pricing.record_feed_health(session, buyer, "command", 212, now=first)

    later = utcnow()
    row = pricing.record_feed_health(session, buyer, "command", 0, now=later)

    assert row.last_parsed == 0, "this pass read nothing"
    assert row.best_count == 212, "the most it ever read is what a zero is measured against"
    # Stored to millisecond precision, so compare with a tolerance rather than to the microsecond.
    assert row.last_ok_at is not None and abs(row.last_ok_at - first) < timedelta(seconds=1), (
        "the last good time does not move on an empty pass"
    )
    assert later - row.last_ok_at > timedelta(days=3), "it is still four days back, not now"
    assert abs(row.last_checked_at - later) < timedelta(seconds=1), "but it was still asked"


def test_best_count_only_ever_climbs(session: Session) -> None:
    buyer = _buyer(session)
    pricing.record_feed_health(session, buyer, "command", 100, now=utcnow())
    pricing.record_feed_health(session, buyer, "command", 212, now=utcnow())
    row = pricing.record_feed_health(session, buyer, "command", 180, now=utcnow())

    assert row.best_count == 212, "a smaller later list does not lower the baseline"
    assert row.last_parsed == 180


# ------------------------------------------------------------------ reading it for the bell


def _health(session, buyer, *, parsed, best, checked_ago, ok_ago) -> None:
    now = utcnow()
    session.add(
        PriceFeedHealth(
            buyer_id=buyer.id,
            source="command",
            last_parsed=parsed,
            best_count=best,
            last_checked_at=now - checked_ago,
            last_ok_at=(now - ok_ago) if ok_ago is not None else None,
        )
    )
    session.flush()


def test_a_dead_feed_is_named_with_its_count_and_since(session: Session) -> None:
    buyer = _buyer(session)
    _health(
        session,
        buyer,
        parsed=0,
        best=212,
        checked_ago=timedelta(minutes=30),
        ok_ago=timedelta(days=4),
    )

    feeds = notifications._dead_feeds(session, utcnow(), WINDOW)

    assert len(feeds) == 1
    name, best, since = feeds[0]
    assert name == "BOTSTAR" and best == 212 and since is not None


def test_a_healthy_feed_is_not_named(session: Session) -> None:
    buyer = _buyer(session)
    _health(
        session,
        buyer,
        parsed=212,
        best=212,
        checked_ago=timedelta(minutes=30),
        ok_ago=timedelta(minutes=30),
    )

    assert notifications._dead_feeds(session, utcnow(), WINDOW) == []


def test_a_feed_that_never_read_a_list_is_not_an_alarm(session: Session) -> None:
    """Zero of zero is a command that has never worked, not one that stopped — nothing to miss."""
    buyer = _buyer(session)
    _health(session, buyer, parsed=0, best=0, checked_ago=timedelta(minutes=30), ok_ago=None)

    assert notifications._dead_feeds(session, utcnow(), WINDOW) == []


def test_a_feed_no_longer_being_asked_is_not_an_alarm(session: Session) -> None:
    """Command removed, or the buyer gone quiet in the queue: not checked within the window."""
    buyer = _buyer(session)
    _health(
        session, buyer, parsed=0, best=212, checked_ago=timedelta(days=2), ok_ago=timedelta(days=4)
    )

    assert notifications._dead_feeds(session, utcnow(), WINDOW) == []


def test_a_paused_buyers_feed_is_not_an_alarm(session: Session) -> None:
    buyer = _buyer(session, "paused", active=False)
    _health(
        session,
        buyer,
        parsed=0,
        best=212,
        checked_ago=timedelta(minutes=30),
        ok_ago=timedelta(days=4),
    )

    assert notifications._dead_feeds(session, utcnow(), WINDOW) == []


def test_several_dead_feeds_are_worst_first(session: Session) -> None:
    quiet_longer = _buyer(session, "older")
    quiet_recent = _buyer(session, "newer")
    _health(
        session,
        quiet_recent,
        parsed=0,
        best=50,
        checked_ago=timedelta(minutes=10),
        ok_ago=timedelta(days=1),
    )
    _health(
        session,
        quiet_longer,
        parsed=0,
        best=200,
        checked_ago=timedelta(minutes=10),
        ok_ago=timedelta(days=5),
    )

    feeds = notifications._dead_feeds(session, utcnow(), WINDOW)

    assert [name for name, _, _ in feeds] == ["OLDER", "NEWER"], "the longest-silent feed leads"


# ------------------------------------------------------------------ the whole bell, end to end


def _bell() -> dict[str, dict]:
    with session_scope() as session:
        return {notice["key"]: notice for notice in notifications.collect(session)}


def test_the_notice_appears_in_the_bell_with_the_count_and_since() -> None:
    ensure_schema()
    with session_scope() as session:
        buyer = _buyer(session)
        _health(
            session,
            buyer,
            parsed=0,
            best=212,
            checked_ago=timedelta(minutes=30),
            ok_ago=timedelta(days=4),
        )

    notice = _bell().get("price_feed_dead")

    assert notice is not None, "a dead command feed is not reaching the bell"
    assert notice["severity"] == "warning"
    assert notice["to"] == "/prices"
    assert notice["count"] == 1
    assert "0 of 212" in notice["detail"]
    assert "BOTSTAR" in notice["detail"]


def test_a_live_feed_raises_nothing_in_the_bell() -> None:
    ensure_schema()
    with session_scope() as session:
        buyer = _buyer(session)
        _health(
            session,
            buyer,
            parsed=212,
            best=212,
            checked_ago=timedelta(minutes=30),
            ok_ago=timedelta(minutes=30),
        )

    assert "price_feed_dead" not in _bell()
