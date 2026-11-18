"""A buyer's "rejected due to …" is a refusal, whatever the reason

A live run on the operator's PC (2026-11-18) met TG GET's *"🚧 | The number +963… is rejected
due to contact address restrictions!"* twice, three to four seconds after the receipt and before
the sign-out. The markers knew one reason only, spam, so the line read as nothing: the account
was signed out on a refusal, and the sale stood *pending* for money that will never come.

``domain.classifier.DEFAULT_MARKERS`` seeds a ``rejected`` marker for any reason now, for TG GET
and BOT - STAR (whose sentence it is). An installation seeded before that holds no such row, and
``seed_markers`` writes only into an empty set, so this adds it beside the markers already there:
**added, never edited** (**D11**), and only where no live row carries the same pattern. A buyer
this does not know is left alone. ``rules_version`` is recomputed from the real hash, because
every offer stamps it.

Revision ID: f3a9c2d7e1b4
Revises: e8b2c6f41d07
Create Date: 2026-11-18 11:00:00.000000
"""

from __future__ import annotations

from alembic import op

revision: str = "f3a9c2d7e1b4"
down_revision: str | None = "e8b2c6f41d07"
branch_labels = None
depends_on = None

#: The pattern `domain.classifier.REJECTED_DUE_TO` holds today, written out so this revision
#: says the same thing whatever that constant becomes.
PATTERN = r"\brejected\s+due\s+to\b"
BUYERS = ("tg_get2", "botstar")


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
    for key in BUYERS:
        row = bind.exec_driver_sql("SELECT id FROM buyers WHERE key = ?", (key,)).fetchone()
        if row is None:
            continue  # not seeded here; the seed itself now carries the marker
        buyer_id = row[0]
        has = bind.exec_driver_sql(
            "SELECT 1 FROM buyer_markers WHERE buyer_id = ? AND pattern = ? AND retired_at IS NULL",
            (buyer_id, PATTERN),
        ).fetchone()
        if has is not None:
            continue
        bind.exec_driver_sql(
            "INSERT INTO buyer_markers (buyer_id, kind, pattern, is_regex, priority, enabled, "
            "source, created_by, created_at) "
            "VALUES (?, 'rejected', ?, 1, 100, 1, 'captured', 'system', "
            "strftime('%Y-%m-%dT%H:%M:%fZ','now'))",
            (buyer_id, PATTERN),
        )
        _restamp(bind, buyer_id)


def downgrade() -> None:
    bind = op.get_bind()
    for key in BUYERS:
        row = bind.exec_driver_sql("SELECT id FROM buyers WHERE key = ?", (key,)).fetchone()
        if row is None:
            continue
        buyer_id = row[0]
        added = bind.exec_driver_sql(
            "SELECT id FROM buyer_markers WHERE buyer_id = ? AND pattern = ? "
            "AND retired_at IS NULL AND source = 'captured' AND created_by = 'system'",
            (buyer_id, PATTERN),
        ).fetchall()
        for (marker_id,) in added:
            bind.exec_driver_sql(
                "UPDATE buyer_markers SET retired_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                "WHERE id = ?",
                (marker_id,),
            )
        if added:
            _restamp(bind, buyer_id)
