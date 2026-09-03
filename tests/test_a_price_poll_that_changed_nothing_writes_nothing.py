"""The channel poll runs every sixty seconds, and it used to leave a mark every time.

Two rows were written on every pass regardless of whether anything had moved:

* an `audit_events` row saying `parsed: 0 · updated: 0`, which is what the Activity log is
  for reading *changes* in — on 2026-09-03 the sixteen most recent entries were sixteen
  consecutive copies of it, burying the sign-outs from a quarter of an hour earlier; and
* a `price_alerts` row per unreadable line per pass — 972 rows from 35 distinct lines in
  thirty-four minutes, unbounded, against an ack endpoint that clears one id at a time.

Both are the same mistake: recording an *attempt* where the record is supposed to hold a
*fact*. A feed that says the same thing a minute later has not told you anything.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.server.infra.db import session_scope
from app.server.infra.models import AuditEvent, PriceAlert
from app.server.services import buyers as buyers_service
from app.server.services import pricing

#: Two lines in a shape no parser knows, so every pass reports them unreadable.
UNREADABLE = "Wingdings: ~~ 4 quatloos ~~ $0.50\nMore wingdings: ~~ 9 quatloos ~~ $0.90"

#: One real TG-Lion line, so a pass can also be made to change something.
READABLE = "🇪🇸+34–ES: 1$"


@pytest.fixture()
def seeded(data_dir: Path):
    with session_scope() as session:
        buyers_service.seed_buyers(session)


def _ingest(text: str, key: str = "tglion"):
    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, key)
        return pricing.ingest_price_list(session, buyer, text)


def _counts() -> tuple[int, int]:
    with session_scope() as session:
        audits = session.scalar(
            select(func.count(AuditEvent.id)).where(AuditEvent.action == "prices.ingested")
        )
        alerts = session.scalar(
            select(func.count(PriceAlert.id)).where(PriceAlert.code == "parse_failed")
        )
        return int(audits or 0), int(alerts or 0)


def test_the_same_unreadable_lines_are_recorded_once_not_once_per_pass(seeded) -> None:
    _ingest(UNREADABLE)
    after_first = _counts()
    assert after_first == (1, 2), "the first sighting of a new shape is worth recording"

    for _ in range(5):
        _ingest(UNREADABLE)

    assert _counts() == after_first, "five more identical polls must add nothing"


def test_a_poll_that_changes_a_price_is_still_audited(seeded) -> None:
    _ingest(READABLE)
    audits, _ = _counts()
    assert audits == 1

    _ingest("🇪🇸+34–ES: 1.20$")  # the price moved
    audits_after, _ = _counts()
    assert audits_after == 2, "a price that moved is exactly what the trail is for"


def test_a_poll_that_repeats_a_price_it_already_holds_writes_no_audit_row(seeded) -> None:
    _ingest(READABLE)
    audits, _ = _counts()

    for _ in range(4):
        _ingest(READABLE)

    assert _counts()[0] == audits, "re-reading an unchanged list changed nothing"


def test_a_newly_unreadable_shape_is_still_recorded_after_a_quiet_run(seeded) -> None:
    """Suppression must be per line, not a latch that closes on the whole feed."""
    _ingest(UNREADABLE)
    audits, alerts = _counts()

    _ingest(UNREADABLE + "\nA third shape: ~~ 1 quatloo ~~ $0.10")

    assert _counts() == (audits + 1, alerts + 1)


def test_the_report_still_names_every_unreadable_line_it_saw(seeded) -> None:
    """The caller's report is about *this* pass, so it lists both lines every time.

    Only the durable row is de-duplicated; suppressing the report as well would make the
    price screen say a feed had gone clean when it had not.
    """
    _ingest(UNREADABLE)
    report = _ingest(UNREADABLE)

    assert len(report.unparsed) == 2
    assert len(report.alerts) == 2
