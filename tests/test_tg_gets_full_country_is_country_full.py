# ruff: noqa: F811 — see the import of `env` below
"""TG GET's *capacity for this country is full* is `country_full` (the money audit, finding 2).

The markers shipped for TG GET filed it ``failed``. BOT - STAR's same sentence and TG-LioN's
*this country is full* were already ``country_full``, and the difference is not a label: a
``country_full`` verdict writes the buyer's *Full* on ``country_capacity``, and every other
number of that country in the batch stops at pre-flight for free. Filed ``failed``, nothing was
written, so the run offered the next number of the same country into the same answer — and each
one spent that number's offer to TG GET for nothing (**B6**).

Fixed where the markers are seeded (`domain.classifier.DEFAULT_MARKERS`) and, for an
installation that already has them, by a migration that changes the row only while it is still
exactly the one the seed wrote — the guard `b2e6d90a5c31` used.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from test_run_offers_end_to_end import _run, _seed, env, tg_get_receipt  # noqa: F401

from app.server import schema
from app.server.domain.classifier import DEFAULT_MARKERS, Marker, classify, rules_version
from app.server.domain.states import Transport, Verdict
from app.server.infra.db import session_scope
from app.server.infra.models import Buyer, BuyerMarker, CountryCapacity

#: TG GET's own line, as runs 30 and 36 recorded it (SESSION.md, the selling console pass).
FULL = "❕| Error, phone number capacity for this country is full!"

A, B = "5354852174", "5354852175"

#: The revision before the one this finding adds, and that revision itself. The tests migrate to
#: it rather than to the head: a later revision may add markers of its own beside these (the
#: refusal for any reason, `f3a9c2d7e1b4`), and this file is about this migration only.
BEFORE = "c1d5e8a2f0b7"
AFTER = "d4e7a1c90b35"


def _shipped(key: str) -> list[Marker]:
    return [
        Marker(id=i, kind=m["kind"], pattern=m["pattern"], is_regex=bool(m.get("is_regex")))
        for i, m in enumerate(DEFAULT_MARKERS[key], start=1)
    ]


def test_the_shipped_markers_read_a_full_country_as_full_at_every_buyer_that_says_it():
    assert classify(FULL, _shipped("tg_get2")).verdict is Verdict.COUNTRY_FULL
    # The other two buyers' words for the same thing, read the same way.
    assert classify(FULL, _shipped("botstar")).verdict is Verdict.COUNTRY_FULL
    assert classify("This country is full", _shipped("tglion")).verdict is Verdict.COUNTRY_FULL


@pytest.mark.asyncio
async def test_the_rest_of_a_full_country_stops_at_pre_flight_and_is_never_sent(env):
    """The loss itself: the second number of the country went to TG GET after it said full."""
    token = _seed(env, buyer_key="tg_get2", scripts={A: [FULL], B: [tg_get_receipt(B)]})

    outcome = await _run(env, token, [A, B], "tg_get2")

    sent = [text for _, text in env["gw"].sent]
    assert not any(B in text for text in sent), "the second number went into a full country"
    assert [o.verdict for o in outcome.offers] == [Verdict.COUNTRY_FULL, Verdict.COUNTRY_FULL]
    assert env["gw"].logged_out == []
    with env["sf"]() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == "tg_get2"))
        assert session.get(CountryCapacity, (buyer.id, "MX")) is not None


# ----------------------------------------------------------------- the migration


def _tg_get(session, *rows: tuple[str, str, str]) -> int:
    """TG GET with these marker rows, as an installation already holds them."""
    buyer = Buyer(
        key="tg_get2",
        display_name="TG GET",
        bot_handle="@tg_get2_bot",
        active=True,
        transport=Transport.BOT_CHAT,
        rules_version="stale",
    )
    session.add(buyer)
    session.flush()
    for kind, pattern, by in rows:
        session.add(
            BuyerMarker(
                buyer_id=buyer.id,
                kind=kind,
                pattern=pattern,
                is_regex=False,
                source="captured" if by == "system" else "operator",
                created_by=by,
            )
        )
    return buyer.id


def _live(session, buyer_id: int) -> set[tuple[str, str]]:
    return {
        (row.kind, row.pattern)
        for row in session.scalars(
            select(BuyerMarker).where(
                BuyerMarker.buyer_id == buyer_id, BuyerMarker.retired_at.is_(None)
            )
        )
    }


def test_the_migration_replaces_the_seeded_row_and_restamps_the_rules():
    schema.run_upgrade(schema.alembic_config(), BEFORE)
    with session_scope() as session:
        buyer_id = _tg_get(
            session,
            ("failed", "capacity for this country is full", "system"),
            ("blocked", "cannot verify the account", "system"),
        )

    schema.run_upgrade(schema.alembic_config(), AFTER)

    with session_scope() as session:
        live = _live(session, buyer_id)
        assert ("country_full", "capacity for this country is full") in live
        assert ("failed", "capacity for this country is full") not in live
        retired = session.scalar(
            select(BuyerMarker).where(
                BuyerMarker.buyer_id == buyer_id, BuyerMarker.kind == "failed"
            )
        )
        assert retired.retired_at is not None, "retired, never edited or deleted (D11)"
        buyer = session.get(Buyer, buyer_id)
        markers = [
            Marker(id=row.id, kind=row.kind, pattern=row.pattern, is_regex=row.is_regex)
            for row in session.scalars(
                select(BuyerMarker).where(
                    BuyerMarker.buyer_id == buyer_id, BuyerMarker.retired_at.is_(None)
                )
            )
        ]
        assert buyer.rules_version == rules_version(markers, buyer.dialogue)


def test_the_migration_leaves_a_row_the_operator_wrote_alone():
    schema.run_upgrade(schema.alembic_config(), BEFORE)
    with session_scope() as session:
        buyer_id = _tg_get(session, ("failed", "capacity for this country is full", "operator"))

    schema.run_upgrade(schema.alembic_config(), AFTER)

    with session_scope() as session:
        assert _live(session, buyer_id) == {("failed", "capacity for this country is full")}
        assert session.get(Buyer, buyer_id).rules_version == "stale"
