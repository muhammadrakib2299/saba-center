"""a refusal after the hand-over is read (D62)

Three things the code now knows, applied to what is already on record.

1. **TG GET's spam refusal gets its marker** — ``rejected due to spam`` → ``rejected`` — so a
   refusal that lands inside a dialogue is a verdict rather than "no marker matched". Added
   only where no live marker carries that pattern; the operator's set is otherwise left alone,
   and the buyer's rules hash is recomputed the way `seed_markers` computes it.

2. **Every stored buyer message with no event kind is re-read with today's parser.** The
   precedent is ``d6a2f04b8e15``: a stored kind is a cache of the parser at the moment of
   storing, and `reconcile_from_record` selects on it, so a message stamped NULL is invisible
   for ever however many patterns are added afterwards. On the operator's laptop this stamps
   seventeen "📵 | Number +… rejected due to spam!" messages as `rejected` and leaves them
   unreconciled — so the next record pass (six-hourly, the button, or a run's own read-back)
   voids their sales and sets their accounts aside through `refusals.apply`. Only ever fills a
   blank: a kind a message already had is never changed here.

3. **A sign-out that failed and was then re-offered is superseded.** The offer sat in *needs
   attention* — "can be settled again" — after a later offer had already signed the account
   out, so a person was still being asked to settle it and the hand-over alarm counted it for
   ever. Two on the operator's laptop. Aborted, with the later offer named on the row. The sale
   each of those first attempts booked is left where it is: a duplicate pending sale is a
   bookkeeping question for a person (TODO), not a row a migration should delete.

Revision ID: e9c4d7f21a58
Revises: c3f9a7e25d18
Create Date: 2026-09-06 03:10:00.000000
"""

from __future__ import annotations

from alembic import op

revision: str = "e9c4d7f21a58"
down_revision: str | None = "c3f9a7e25d18"
branch_labels = None
depends_on = None

PATTERN = "rejected due to spam"
NOW = "strftime('%Y-%m-%dT%H:%M:%fZ','now')"


def _buyer_id(bind, key: str = "tg_get2") -> int | None:
    row = bind.exec_driver_sql("SELECT id FROM buyers WHERE key = ?", (key,)).fetchone()
    return row[0] if row else None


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
    from app.server.services.buyer_history import _annotate

    bind = op.get_bind()

    # 1. the marker
    buyer_id = _buyer_id(bind)
    if buyer_id is not None:
        present = bind.exec_driver_sql(
            "SELECT 1 FROM buyer_markers WHERE buyer_id = ? AND pattern = ? AND retired_at IS NULL",
            (buyer_id, PATTERN),
        ).fetchone()
        if present is None:
            bind.exec_driver_sql(
                "INSERT INTO buyer_markers (buyer_id, kind, pattern, is_regex, priority, "
                "enabled, source, created_by, created_at) "
                f"VALUES (?, 'rejected', ?, 0, 0, 1, 'captured', 'system', {NOW})",
                (buyer_id, PATTERN),
            )
            _restamp(bind, buyer_id)

    # 2. the record
    rows = bind.exec_driver_sql(
        "SELECT id, text FROM buyer_messages "
        "WHERE outgoing = 0 AND event_kind IS NULL AND text IS NOT NULL AND text != ''"
    ).fetchall()
    for message_id, text in rows:
        kind, phone, cents = _annotate(str(text))
        if kind is None:
            continue
        bind.exec_driver_sql(
            "UPDATE buyer_messages SET event_kind = ?, event_phone = ?, price_cents = ? "
            "WHERE id = ?",
            (kind, phone, cents, message_id),
        )

    # 3. superseded attempts
    # `EXISTS` over a non-aggregate: an aggregate subquery always yields one row (a NULL), so
    # `EXISTS (SELECT MIN(...))` would have superseded every waiting offer — the rehearsal on a
    # copy of the operator's database caught it on +447581858715, whose refusal must close it.
    same_number = (
        "FROM offers o2 WHERE o2.account_phone = offers.account_phone "
        "AND o2.buyer_id = offers.buyer_id AND o2.id > offers.id AND o2.signed_out = 1"
    )
    bind.exec_driver_sql(
        "UPDATE offers SET state = 'aborted', stage = 'done', error_code = 'offer.superseded', "
        f"error_detail = 'superseded by offer #' || (SELECT MIN(o2.id) {same_number}) "
        "|| ', which signed the account out', "
        f"settled_at = {NOW}, stage_at = {NOW} "
        "WHERE state = 'needs_attention' AND error_code = 'settlement.logout_failed' "
        f"AND signed_out = 0 AND EXISTS (SELECT 1 {same_number})"
    )


def downgrade() -> None:
    """Takes the marker back. The re-read kinds and the superseded rows are corrections of
    fact — there is no prior value worth restoring, and restoring it would hide real refusals
    from reconciliation again."""
    bind = op.get_bind()
    buyer_id = _buyer_id(bind)
    if buyer_id is None:
        return
    bind.exec_driver_sql(
        "DELETE FROM buyer_markers WHERE buyer_id = ? AND pattern = ? AND source = 'captured'",
        (buyer_id, PATTERN),
    )
    _restamp(bind, buyer_id)
