"""A buyer's "rejected due to …" is a refusal, whatever the reason — and every answer the record holds

A live run on the operator's PC (2026-11-18) met TG GET's *"🚧 | The number +963… is rejected
due to contact address restrictions!"* twice, three to four seconds after the receipt and before
the sign-out. The markers knew one reason only, spam, so the line read as nothing: the account
was signed out on a refusal, and the sale stood *pending* for money that will never come.

A read of both connected accounts' chats the same day (24,810 lines, from 2026-08-20) then found
ten more answers the shipped markers read as *unknown*, each leaving its number held for a person
instead of filed: numbers or codes refused before any hand-over (*is not a phone number*, *Login
timeout*, *Invalid number*, *Code is incorrect or expired*, *Number is incorrect*, *The number is
incorrect* — back to stock), banned or broken accounts (*the sent number is banned*, *Number is
not working*, *Reset … No Add* — refused), and a refused cloud password (*Password is incorrect*).

``domain.classifier.DEFAULT_MARKERS`` seeds them all now. An installation seeded before that holds
none of them, and ``seed_markers`` writes only into an empty set, so this adds each beside the
markers already there: **added, never edited** (**D11**), and only where no live row carries the
same pattern. A buyer this does not know is left alone. ``rules_version`` is recomputed from the
real hash, because every offer stamps it.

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

#: Written out, so this revision says the same thing whatever the seed becomes. The first pattern
#: is `domain.classifier.REJECTED_DUE_TO`.
ADDED: dict[str, list[tuple[str, str, bool]]] = {
    "tg_get2": [
        ("rejected", r"\brejected\s+due\s+to\b", True),
        ("failed", "is not a phone number", False),
        ("failed", "Login timeout", False),
        ("failed", "Invalid number", False),
        ("rejected", "the sent number is banned", False),
    ],
    "botstar": [
        ("rejected", r"\brejected\s+due\s+to\b", True),
        ("failed", "The number is incorrect", False),
        ("rejected", "the sent number is banned", False),
    ],
    "tglion": [
        ("failed", "Code is incorrect or expired", False),
        ("failed", "Number is incorrect", False),
        ("rejected", "Number is not working", False),
        ("rejected", r"\breset\b.*\bno\s*add\b", True),
        ("needs_2fa", "Password is incorrect", False),
    ],
}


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
    for key, markers in ADDED.items():
        row = bind.exec_driver_sql("SELECT id FROM buyers WHERE key = ?", (key,)).fetchone()
        if row is None:
            continue  # not seeded here; the seed itself now carries these
        buyer_id = row[0]
        added = 0
        for kind, pattern, is_regex in markers:
            has = bind.exec_driver_sql(
                "SELECT 1 FROM buyer_markers WHERE buyer_id = ? AND pattern = ? AND retired_at IS NULL",
                (buyer_id, pattern),
            ).fetchone()
            if has is not None:
                continue
            bind.exec_driver_sql(
                "INSERT INTO buyer_markers (buyer_id, kind, pattern, is_regex, priority, enabled, "
                "source, created_by, created_at) "
                "VALUES (?, ?, ?, ?, 100, 1, 'captured', 'system', "
                "strftime('%Y-%m-%dT%H:%M:%fZ','now'))",
                (buyer_id, kind, pattern, 1 if is_regex else 0),
            )
            added += 1
        if added:
            _restamp(bind, buyer_id)


def downgrade() -> None:
    bind = op.get_bind()
    for key, markers in ADDED.items():
        row = bind.exec_driver_sql("SELECT id FROM buyers WHERE key = ?", (key,)).fetchone()
        if row is None:
            continue
        buyer_id = row[0]
        retired = 0
        for _kind, pattern, _is_regex in markers:
            for (marker_id,) in bind.exec_driver_sql(
                "SELECT id FROM buyer_markers WHERE buyer_id = ? AND pattern = ? "
                "AND retired_at IS NULL AND source = 'captured' AND created_by = 'system'",
                (buyer_id, pattern),
            ).fetchall():
                bind.exec_driver_sql(
                    "UPDATE buyer_markers SET retired_at = strftime('%Y-%m-%dT%H:%M:%fZ','now') "
                    "WHERE id = ?",
                    (marker_id,),
                )
                retired += 1
        if retired:
            _restamp(bind, buyer_id)
