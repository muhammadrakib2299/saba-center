"""The live stream's two-second look reads what changed, not the whole of three tables.

Found by the 2026-11-11 review (`docs/REVIEW-2026-11-11.md`, **W5**). Every open tab holds a
live stream, and every two seconds each stream asked the database what was new. Three of its
questions were answered by reading a whole table:

* how many buyer messages are still unapplied — a count over every incoming message there
  has ever been, because a message with nothing in it to apply is never marked applied;
* how many channel posts there are — a count of all of them;
* which accounts changed since the last look — `accounts.updated_at` had no index.

Nothing prunes the first two, so the cost of looking grew with every day the app was used.

Asked of the database itself: each statement a poll runs is explained (`EXPLAIN QUERY
PLAN`), and none may walk one of those tables from end to end.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import event, text

from app.server.domain.states import Transport
from app.server.infra.db import get_engine, session_scope, utcnow
from app.server.infra.models import (
    Account,
    Buyer,
    BuyerChannel,
    BuyerChannelPost,
    BuyerMessage,
    SellerAccount,
)
from app.server.schema import ensure_schema
from app.server.services import live

#: The three tables the review names. A plan line that walks one of them whole says
#: `SCAN <table>`; reading a slice says `SEARCH <table> …`.
WATCHED = ("buyer_messages", "buyer_channel_posts", "accounts")

#: The one index that may be walked whole: it holds only the messages still waiting to be
#: applied, which is a handful however long the app has run.
SMALL_ON_PURPOSE = "ix_buyer_messages_to_apply"


@pytest.fixture
def stock():
    ensure_schema()
    with session_scope() as session:
        buyer = Buyer(
            key="tglion",
            display_name="TG-Lion",
            bot_handle="tglion_bot",
            peer_id=777,
            active=True,
            transport=Transport.BOT_CHAT,
        )
        seller = SellerAccount(phone="8801600000000", label="mine", authorized=True, active=True)
        session.add_all([buyer, seller])
        session.flush()
        channel = BuyerChannel(buyer_id=buyer.id, channel_peer_id=-100, title="prices")
        session.add(channel)
        session.flush()
        return {"buyer": buyer.id, "seller": seller.id, "channel": channel.id}


def _a_message(stock, message_id: int, *, kind: str | None, applied: bool = False) -> None:
    with session_scope() as session:
        session.add(
            BuyerMessage(
                buyer_id=stock["buyer"],
                seller_account_id=stock["seller"],
                peer_id=777,
                message_id=message_id,
                sent_at=utcnow(),
                outgoing=False,
                text="…",
                event_kind=kind,
                event_phone="526862462272" if kind else None,
                reconciled_at=utcnow() if applied else None,
            )
        )


def _a_post(stock, message_id: int) -> None:
    with session_scope() as session:
        session.add(
            BuyerChannelPost(
                channel_id=stock["channel"],
                buyer_id=stock["buyer"],
                message_id=message_id,
                posted_at=utcnow(),
                text="+52 | 🇲🇽 | Mexico | 0.45$",
            )
        )


def _plans_of_one_poll(cursor: live.Cursor) -> list[tuple[str, str]]:
    """Every statement a poll runs, with the database's own plan for it."""
    engine = get_engine()
    seen: list[tuple[str, tuple]] = []

    def note(conn, cur, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            seen.append((statement, parameters))

    event.listen(engine, "before_cursor_execute", note)
    try:
        with session_scope() as session:
            live.poll(session, cursor)
    finally:
        event.remove(engine, "before_cursor_execute", note)

    plans: list[tuple[str, str]] = []
    with engine.connect() as conn:
        for statement, parameters in seen:
            for row in conn.exec_driver_sql("EXPLAIN QUERY PLAN " + statement, parameters):
                plans.append((statement, str(row[3])))
    return plans


def _walked_whole(plans: list[tuple[str, str]]) -> list[str]:
    return [
        f"{detail}   ←   {' '.join(statement.split())[:110]}"
        for statement, detail in plans
        if any(detail.startswith(f"SCAN {table}") for table in WATCHED)
        and SMALL_ON_PURPOSE not in detail
    ]


def test_a_poll_walks_none_of_the_three_tables(stock) -> None:
    for number in range(1, 6):
        _a_message(stock, number, kind=None)
        _a_post(stock, number)
    with session_scope() as session:
        cursor = live.open_cursor(session)

    assert _walked_whole(_plans_of_one_poll(cursor)) == []


def test_the_question_it_asks_of_each_is_still_asked(stock) -> None:
    """Or the test above would pass by the poll not looking at all."""
    with session_scope() as session:
        cursor = live.open_cursor(session)

    asked = " ".join(statement for statement, _detail in _plans_of_one_poll(cursor))

    for table in WATCHED:
        assert table in asked, f"a poll no longer looks at {table}"


# -------------------------------------------------- what the stream says is unchanged


def _events(cursor: live.Cursor) -> list[dict]:
    with session_scope() as session:
        return live.poll(session, cursor)


def test_a_new_message_and_a_new_post_are_still_news(stock) -> None:
    with session_scope() as session:
        cursor = live.open_cursor(session)
    _a_message(stock, 1, kind=None)
    _a_post(stock, 1)

    (said,) = [e for e in _events(cursor) if e["type"] == "record.updated"]

    assert (said["messages"], said["posts"], said["reread"]) == (1, 1, False)
    assert [e for e in _events(cursor) if e["type"] == "record.updated"] == []


def test_a_message_put_back_to_be_read_again_is_still_news(stock) -> None:
    """`reread`: nothing new arrived, and something already applied is waiting again."""
    _a_message(stock, 1, kind="sold", applied=True)
    with session_scope() as session:
        cursor = live.open_cursor(session)
    with session_scope() as session:
        session.execute(text("UPDATE buyer_messages SET reconciled_at = NULL"))

    (said,) = [e for e in _events(cursor) if e["type"] == "record.updated"]

    assert said["reread"] is True and said["messages"] == 0


def test_a_message_with_nothing_in_it_to_apply_is_not_waiting(stock) -> None:
    """The count the stream keeps is of work to do, and ordinary chat was never that — it is
    what made the old count grow for ever."""
    with session_scope() as session:
        before = live.open_cursor(session).record_mark
    _a_message(stock, 1, kind=None)
    _a_message(stock, 2, kind="sold")
    with session_scope() as session:
        after = live.open_cursor(session).record_mark

    assert after[1] - before[1] == 1


def test_an_account_that_changed_is_still_news(stock) -> None:
    with session_scope() as session:
        cursor = live.open_cursor(session)
        cursor.accounts_after = utcnow() - timedelta(seconds=1)
    with session_scope() as session:
        session.add(Account(phone="526862462272", country_iso="MX", vault_path="unused"))

    assert [e["count"] for e in _events(cursor) if e["type"] == "account.updated"] == [1]
