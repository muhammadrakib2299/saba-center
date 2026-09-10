"""a refused number is a row again — the Dead tab and the Refused tab were one question

**D69.** Telegram refusing a session used to delete the account row (**D41**) and keep the pair in
``data/quarantine/dead_session/``. The counting problem that decision fixed was real — 31 of 50
accounts on the operator's laptop were revoked sessions every screen counted as stock — but a
deleted row left the number visible only as a *filename*, so the app grew a second screen,
*Refused*, answering the same question as the **Dead** tab beside it from a different table in
different words. The operator's reading, and the instruction: *"Telegram answered dead: Telegram
holds no authorisation — that means session dead. This two pages meaning same things, so combine
them and remove the refused."*

From now on a refusal keeps the row and sets it aside — ``quarantined`` with
``disposition = dead`` / ``banned`` and Telegram's own sentence in ``notes``. This migration gives
the numbers refused *before* that their rows back, so combining the two screens loses nothing.

**What it can and cannot recover.** The quarantine rows carry the phone, the verdict in Telegram's
own words, the delivery they came from and the moment of the refusal; the import's own line carries
the country it derived. The sidecar's contents — api_id, the device fingerprint, the 2FA flag — went
with the row, and this does not go digging in the files for them: an account that cannot be signed
into is not going to be dialled again, and a row that quietly *invented* a fingerprint would be
worse than one that admits it has none. ``vault_path`` points at the quarantine directory, because
that is where the pair actually is.

Reversible, with one deliberate exception. :func:`downgrade` removes the rows this created — a
phone in the same quarantine set, no ``api_id``, an empty fingerprint, set aside as dead or banned
— **except** any number the books already name in an offer or a sale. Rehearsed on a copy of the
real database: 193 rows created, 160 removed again, 33 kept because reconciliation had already
matched them to a buyer's own record of a sale, and deleting one of those would take the only row
tying that ledger entry to a number. A refusal never destroyed anything and neither does this.

Revision ID: b7c2e91d4a68
Revises: a1d4f7b28c65
Create Date: 2026-09-10 05:05:00.000000
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import PurePath

import sqlalchemy as sa
from alembic import op

revision: str = "b7c2e91d4a68"
down_revision: str | None = "a1d4f7b28c65"
branch_labels = None
depends_on = None

#: The two quarantine reasons that are about a **number** rather than a file, and the fate each
#: one becomes. The rest — an orphan, an unreadable sidecar — never became an account.
REFUSALS = {
    "dead_session": ("dead", "dead"),
    "banned_account": ("banned", "banned"),
}


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def upgrade() -> None:
    bind = op.get_bind()
    rows = (
        bind.execute(
            sa.text(
                """
            SELECT q.phone            AS phone,
                   q.reason           AS reason,
                   MIN(q.created_at)  AS refused_at,
                   MIN(q.note)        AS note,
                   MAX(q.import_id)   AS import_id,
                   MIN(q.stored_path) AS stored_path
            FROM quarantine_items q
            WHERE q.resolved_at IS NULL
              AND q.phone IS NOT NULL
              AND q.reason IN ('dead_session', 'banned_account')
              AND NOT EXISTS (SELECT 1 FROM accounts a WHERE a.phone = q.phone)
            GROUP BY q.phone, q.reason
            """
            )
        )
        .mappings()
        .all()
    )
    if not rows:
        return

    # The country the import itself derived for that number, which is the app's own answer by
    # the app's own rule (**B4**) rather than a second derivation invented here.
    countries = {
        str(phone): str(iso)
        for phone, iso in bind.execute(
            sa.text(
                "SELECT phone, MAX(country_iso) FROM import_items "
                "WHERE country_iso IS NOT NULL GROUP BY phone"
            )
        ).all()
        if phone and iso
    }
    imported_at = {
        str(phone): str(at)
        for phone, at in bind.execute(
            sa.text("SELECT phone, MIN(created_at) FROM import_items GROUP BY phone")
        ).all()
        if phone and at
    }

    now = _now()
    made = 0
    for row in rows:
        phone = str(row["phone"])
        liveness, disposition = REFUSALS[str(row["reason"])]
        refused_at = str(row["refused_at"] or now)
        iso = countries.get(phone)
        # Where the pair actually is. Nothing reads this column to open a file — the vault
        # resolves its own paths from the settings — so it is a record, and the honest record is
        # the quarantine directory the rejection put the two files in.
        stored = str(row["stored_path"] or "")
        held_in = str(PurePath(stored).parent) if stored else ""
        bind.execute(
            sa.text(
                """
                INSERT INTO accounts (
                    phone, first_name, last_name, username,
                    liveness, availability, disposition,
                    country_iso, country_source, dial_code,
                    import_id, vault_path, device_fingerprint, twofa_present,
                    imported_at, last_verified_at, verify_result, notes,
                    dialogs, has_photo, created_at, updated_at
                ) VALUES (
                    :phone, '', '', '',
                    :liveness, 'quarantined', :disposition,
                    :iso, :source, NULL,
                    :import_id, :vault_path, :fingerprint, 0,
                    :imported_at, :refused_at, :verify_result, :note,
                    :dialogs, 0, :now, :now
                )
                """
            ),
            {
                "phone": phone,
                "liveness": liveness,
                "disposition": disposition,
                "iso": iso,
                "source": "e164" if iso else "ambiguous",
                "import_id": row["import_id"],
                "vault_path": held_in,
                "fingerprint": json.dumps({}),
                "imported_at": imported_at.get(phone, refused_at),
                "refused_at": refused_at,
                "verify_result": liveness,
                "note": row["note"],
                "dialogs": json.dumps({}),
                "now": now,
            },
        )
        made += 1

    # One audit row for the whole pass, keyed like the rejections it restores, so the trail says
    # where these rows came from rather than leaving them to look like a mystery import.
    bind.execute(
        sa.text(
            """
            INSERT INTO audit_events (at, actor, action, entity_type, entity_id, after, note)
            VALUES (:at, 'migration', 'accounts.refusals_restored', 'migration', :rev, :after, :note)
            """
        ),
        {
            "at": now,
            "rev": revision,
            "after": json.dumps({"rows": made}),
            "note": (
                f"D69: {made} number(s) Telegram had refused were given their rows back, set "
                "aside as dead or banned with Telegram's own words on them. Their pairs stay "
                "in data/quarantine/."
            ),
        },
    )


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            """
            DELETE FROM accounts
            WHERE api_id IS NULL
              AND device_fingerprint = '{}'
              AND disposition IN ('dead', 'banned')
              AND availability = 'quarantined'
              AND phone IN (
                  SELECT phone FROM quarantine_items
                  WHERE resolved_at IS NULL AND phone IS NOT NULL
                    AND reason IN ('dead_session', 'banned_account')
              )
              AND NOT EXISTS (SELECT 1 FROM offers o WHERE o.account_phone = accounts.phone)
              AND NOT EXISTS (SELECT 1 FROM sales s WHERE s.account_phone = accounts.phone)
            """
        )
    )
