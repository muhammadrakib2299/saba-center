"""TG GET's "capacity for this country is full" is country_full

The money audit of 2026-11-18, finding 2. The markers shipped for TG GET filed the sentence
``failed``; BOT - STAR's same sentence and TG-LioN's *this country is full* were already
``country_full``. The verdict is what writes the buyer's *Full* on ``country_capacity``, so
filed ``failed`` nothing was written and the rest of that country in the batch was offered into
the same answer — each number spending its one offer to TG GET (**B6**).

``domain.classifier.DEFAULT_MARKERS`` seeds ``country_full`` now. An installation already
holding the old row is moved here, and **only while that row is still exactly the one the seed
wrote** — live, enabled, ``failed``, the plain pattern, ``captured`` by ``system`` — the guard
``b2e6d90a5c31`` used. A row the operator wrote, edited or switched off is theirs and is left
alone. Markers are retired, never edited (**D11**): the old row is retired and a new one
written beside it, and ``rules_version`` is recomputed from the real hash, because every offer
stamps it and a stale one makes the evidence lie.

Revision ID: d4e7a1c90b35
Revises: c1d5e8a2f0b7
Create Date: 2026-11-18 08:00:00.000000
"""

from __future__ import annotations

from alembic import op

revision: str = "d4e7a1c90b35"
down_revision: str | None = "c1d5e8a2f0b7"
branch_labels = None
depends_on = None

PATTERN = "capacity for this country is full"


def _buyer_id(bind) -> int | None:
    row = bind.exec_driver_sql("SELECT id FROM buyers WHERE key = 'tg_get2'").fetchone()
    return row[0] if row else None


def _restamp(bind, buyer_id: int) -> None:
    """Recompute the rules hash from the markers that are now live, as `seed_markers` does."""
    from app.server.domain.classifier import Marker, rules_version

    rows = bind.exec_driver_sql(
        "SELECT id, kind, pattern, is_regex, enabled FROM buyer_markers "
        "WHERE buyer_id = ? AND retired_at IS NULL AND enabled = 1",
        (buyer_id,),
    ).fetchall()
    markers = [
        Marker(id=r[0], kind=r[1], pattern=r[2], is_regex=bool(r[3]), enabled=bool(r[4]))
        for r in rows
    ]
    dialogue = bind.exec_driver_sql(
        "SELECT dialogue FROM buyers WHERE id = ?", (buyer_id,)
    ).fetchone()[0]
    bind.exec_driver_sql(
        "UPDATE buyers SET rules_version = ? WHERE id = ?",
        (rules_version(markers, dialogue), buyer_id),
    )


def upgrade() -> None:
    bind = op.get_bind()
    buyer_id = _buyer_id(bind)
    if buyer_id is None:
        return  # not seeded here; the seed itself now carries the right kind
    seeded = bind.exec_driver_sql(
        "SELECT id FROM buyer_markers WHERE buyer_id = ? AND kind = 'failed' AND pattern = ? "
        "AND is_regex = 0 AND enabled = 1 AND retired_at IS NULL "
        "AND source = 'captured' AND created_by = 'system'",
        (buyer_id, PATTERN),
    ).fetchall()
    if len(seeded) != 1:
        return  # edited, switched off, written by hand, or already moved: the operator's set wins
    bind.exec_driver_sql(
        "UPDATE buyer_markers SET retired_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id = ?",
        (seeded[0][0],),
    )
    bind.exec_driver_sql(
        "INSERT INTO buyer_markers (buyer_id, kind, pattern, is_regex, priority, enabled, "
        "source, created_by, created_at) "
        "VALUES (?, 'country_full', ?, 0, 100, 1, 'captured', 'system', "
        "strftime('%Y-%m-%dT%H:%M:%fZ','now'))",
        (buyer_id, PATTERN),
    )
    _restamp(bind, buyer_id)


def downgrade() -> None:
    bind = op.get_bind()
    buyer_id = _buyer_id(bind)
    if buyer_id is None:
        return
    moved = bind.exec_driver_sql(
        "SELECT id FROM buyer_markers WHERE buyer_id = ? AND kind = 'country_full' "
        "AND pattern = ? AND retired_at IS NULL AND source = 'captured' AND created_by = 'system'",
        (buyer_id, PATTERN),
    ).fetchall()
    if len(moved) != 1:
        return
    bind.exec_driver_sql("DELETE FROM buyer_markers WHERE id = ?", (moved[0][0],))
    bind.exec_driver_sql(
        "UPDATE buyer_markers SET retired_at = NULL WHERE id = ("
        "SELECT id FROM buyer_markers WHERE buyer_id = ? AND kind = 'failed' AND pattern = ? "
        "AND retired_at IS NOT NULL AND source = 'captured' AND created_by = 'system' "
        "ORDER BY retired_at DESC LIMIT 1)",
        (buyer_id, PATTERN),
    )
    _restamp(bind, buyer_id)
