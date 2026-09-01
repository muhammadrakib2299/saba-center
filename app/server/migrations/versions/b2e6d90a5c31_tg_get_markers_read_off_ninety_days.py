"""five TG GET outcomes that classified as nothing

Read off 90 days of the operator's own TG GET chat on 2026-09-01 — 2,991 messages, exported
through the drawer. Each pattern below is a real reply that the classifier had no marker for,
so the offer landed in the review queue and a person had to read it. Counts are occurrences
in that file:

    134x  "⚠️ Error, the entered code is incorrect"                        -> failed
     24x  "⚠️ Number verification expired.. / Nothing was added…"          -> rejected
     14x  "❕- Sorry, you must cancel two-step verification…"              -> needs_2fa
      5x  "📵 | You are banned due to too many incorrect code requests!"   -> blocked
      -   "🖐| Your account has been temporarily banned due to excessive…" -> blocked

The last two are the expensive ones, and they are not about an account at all: the *seller*
is shut out and every number sent while it lasts gets the same answer. Four more numbers went
over after the first notice on 2026-08-25, and under **B6** each spent that account's one
offer to this buyer for a reply that could not have been anything else.

All five are non-destructive by ``KIND_VERDICT``. ``danger_report`` over the whole transcript
agrees: 172 replies change verdict and **none** becomes destructive.

Applied only when the buyer's live marker set is still exactly the five that were seeded, so
an operator who has edited their markers keeps them untouched. ``rules_version`` is recomputed
from the real hash, because every offer stamps it and a stale one makes the evidence lie.

Revision ID: b2e6d90a5c31
Revises: a7f3c81e40d2
Create Date: 2026-09-01 17:05:00.000000
"""

from __future__ import annotations

from alembic import op

revision: str = "b2e6d90a5c31"
down_revision: str | None = "a7f3c81e40d2"
branch_labels = None
depends_on = None

#: What `seed_markers` installed for this buyer before today. The guard, not a wish.
SEEDED = {
    ("blocked", "active session you haven't logged out"),
    ("blocked", "cannot verify the account"),
    ("failed", "capacity for this country is full"),
    ("rejected", "cannot verify the number"),
    ("sold", r"has been verified and .* has been added"),
}

NEW = [
    ("failed", "the entered code is incorrect", 0),
    ("needs_2fa", "cancel two-step verification", 0),
    ("rejected", "Number verification expired", 0),
    ("blocked", "banned due to too many incorrect code", 0),
    ("blocked", "temporarily banned due to excessive code", 0),
    # 67x. Ships with signout_on_duplicate -> 0 below; on its own it would newly let 67 past
    # replies reach the one-way door, which is the whole thing `danger_report` exists to catch.
    ("duplicate", "sent number is already registered", 0),
]

#: TG-Lion's five, character for character as seed_markers wrote them. Any
#: difference and the guard below decides the set has been edited and leaves it
#: alone, so these must be exact, word boundaries included.
TGLION_SEEDED = {
    ("rejected", r"\bfreeze\b.*\bno\s*add\b"),
    ("sold", r"\bcongrats\b.*\badd\b"),
    ("country_full", "→ full"),
    ("country_full", "this country is full"),
    ("needs_2fa", r"send\s+password\s*\[?\s*two[\s-]*step"),
}
TGLION_NEW = [("duplicate", "Number already exists", 0)]


def _live(bind, buyer_id: int) -> set[tuple[str, str]]:
    rows = bind.exec_driver_sql(
        "SELECT kind, pattern FROM buyer_markers "
        "WHERE buyer_id = ? AND retired_at IS NULL AND enabled = 1",
        (buyer_id,),
    ).fetchall()
    return {(r[0], r[1]) for r in rows}


def _buyer_id(bind, key: str = "tg_get2") -> int | None:
    row = bind.exec_driver_sql("SELECT id FROM buyers WHERE key = ?", (key,)).fetchone()
    return row[0] if row else None


def _add(bind, buyer_id: int, rows) -> None:
    for kind, pattern, is_regex in rows:
        bind.exec_driver_sql(
            "INSERT INTO buyer_markers (buyer_id, kind, pattern, is_regex, priority, enabled, "
            "source, created_by, created_at) "
            "VALUES (?, ?, ?, ?, 0, 1, 'captured', 'system', "
            "strftime('%Y-%m-%dT%H:%M:%fZ','now'))",
            (buyer_id, kind, pattern, is_regex),
        )


def _restamp(bind, buyer_id: int) -> None:
    """Recompute the rules hash from the markers that are now live."""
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
        return  # not seeded here; the seed itself now carries all of this
    if _live(bind, buyer_id) != SEEDED:
        return  # edited, or already migrated — the operator's set wins

    _add(bind, buyer_id, NEW)
    # The duplicate marker and this flag are one change, never two: the marker alone would
    # newly let 67 replies open the door.
    bind.exec_driver_sql("UPDATE buyers SET signout_on_duplicate = 0 WHERE id = ?", (buyer_id,))
    _restamp(bind, buyer_id)

    tglion = _buyer_id(bind, "tglion")
    if tglion is not None and _live(bind, tglion) == TGLION_SEEDED:
        _add(bind, tglion, TGLION_NEW)
        bind.exec_driver_sql(
            "UPDATE buyers SET signout_on_duplicate = 0 WHERE id = ?", (tglion,)
        )
        _restamp(bind, tglion)


def downgrade() -> None:
    bind = op.get_bind()
    buyer_id = _buyer_id(bind)
    if buyer_id is None:
        return
    for _kind, pattern, _is_regex in NEW:
        bind.exec_driver_sql(
            "DELETE FROM buyer_markers WHERE buyer_id = ? AND pattern = ? AND source = 'captured'",
            (buyer_id, pattern),
        )
    bind.exec_driver_sql("UPDATE buyers SET signout_on_duplicate = 1 WHERE id = ?", (buyer_id,))
    _restamp(bind, buyer_id)

    tglion = _buyer_id(bind, "tglion")
    if tglion is not None:
        for _kind, pattern, _is_regex in TGLION_NEW:
            bind.exec_driver_sql(
                "DELETE FROM buyer_markers WHERE buyer_id = ? AND pattern = ? "
                "AND source = 'captured'",
                (tglion, pattern),
            )
        bind.exec_driver_sql(
            "UPDATE buyers SET signout_on_duplicate = 1 WHERE id = ?", (tglion,)
        )
        _restamp(bind, tglion)
