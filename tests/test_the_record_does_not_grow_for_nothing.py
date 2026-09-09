"""Two tables were growing by thousands of rows a day that said nothing.

From the 2026-09-07 audit's *retention and noise* section.

* ``sync_runs.prune`` exists, is documented as *"called by the daily purge job"*, and **has no
  caller**. The channel pass alone adds 1,440 rows a day.
* ``buyer_price_history`` takes a row per country per pass whether or not anything moved. At
  four buyers and a couple of hundred countries on a one-minute channel cadence that is the
  table that grows fastest in the whole database, and every row of it says *the price is what
  it was a minute ago*.

The second one needs care rather than deletion. The history is what the Prices chart draws and
what **B19** says must stay truthful, so "only on a change" alone would leave a flat line with
no points on it and a chart that cannot tell *unchanged* from *unobserved*. A daily heartbeat
row per country keeps the difference visible at a thousandth of the cost.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select

from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Buyer, BuyerPriceHistory, SyncRun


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


LIST_75 = "+963–SY: 0.75$"
LIST_40 = "+963–SY: 0.40$"


def _history_rows(session) -> int:
    return session.scalar(select(func.count(BuyerPriceHistory.id))) or 0


def test_an_unchanged_price_does_not_write_a_history_row(data_dir) -> None:
    from app.server.services.pricing import ingest_price_list

    with session_scope() as session:
        buyer = _buyer(session)
        ingest_price_list(session, buyer, LIST_75, source="command", observed_at=utcnow())
        session.flush()
        first = _history_rows(session)
        assert first == 1, "the first observation is a move from nothing"

        for n in range(5):
            ingest_price_list(
                session,
                buyer,
                LIST_75,
                source="command",
                observed_at=utcnow() + timedelta(seconds=n + 1),
            )
            session.flush()

        assert _history_rows(session) == first, "five identical polls are not five moves"


def test_a_real_move_is_still_recorded(data_dir) -> None:
    from app.server.services.pricing import ingest_price_list

    with session_scope() as session:
        buyer = _buyer(session)
        ingest_price_list(session, buyer, LIST_75, source="command", observed_at=utcnow())
        session.flush()
        ingest_price_list(
            session, buyer, LIST_40, source="command", observed_at=utcnow() + timedelta(minutes=1)
        )
        session.flush()
        assert _history_rows(session) == 2


def test_a_daily_heartbeat_keeps_a_flat_line_readable(data_dir) -> None:
    """Without it the chart cannot tell *unchanged* from *unobserved*, which is the whole
    reason the per-pass row existed."""
    from app.server.services.pricing import ingest_price_list

    with session_scope() as session:
        buyer = _buyer(session)
        ingest_price_list(
            session, buyer, LIST_75, source="command", observed_at=utcnow() - timedelta(days=2)
        )
        session.flush()
        assert _history_rows(session) == 1

        # Same price, a day and a half later: nothing moved, but the record should still say
        # somebody looked.
        ingest_price_list(session, buyer, LIST_75, source="command", observed_at=utcnow())
        session.flush()
        assert _history_rows(session) == 2


def test_the_daily_purge_prunes_sync_runs(data_dir) -> None:
    """The function was written, documented as called, and never called."""
    from app.server.services import app_settings, retention

    keep = int(app_settings.value("retention_days"))
    with session_scope() as session:
        session.add(
            SyncRun(
                kind="price_sync",
                status="completed",
                started_at=utcnow() - timedelta(days=keep + 5),
            )
        )
        session.add(SyncRun(kind="price_sync", status="completed", started_at=utcnow()))

    retention.purge_due()

    with session_scope() as session:
        rows = session.scalars(select(SyncRun)).all()
    assert len(rows) == 1, "the old run is gone and today's is kept"
