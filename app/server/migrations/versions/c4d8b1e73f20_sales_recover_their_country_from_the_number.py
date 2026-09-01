"""a sale's country was in its number all along

`reconciliation` set `sales.account_country_iso` from the *account* — and a sale
reconstructed from a buyer's own credit message names a number this machine may never have
held, so `account` is None and the column was simply NULL. On a freshly connected account
that is every sale there is: 456 of them on the office desktop on 2026-09-01, every one
reading *Unknown · no country* on the Sales page and collapsing into a single "??" bar on
the by-country chart, while the numbers themselves said Greece, Ukraine and Swaziland in
plain sight.

Inventory's Country column has always been documented as *"resolved from the number itself;
the sidecar is only a fallback"*. This applies the same rule where there is no sidecar to
fall back to, to the rows already written. `reconciliation` does it for new ones.

**E.164 only.** `resolve_country` returns None rather than guessing when the number cannot
be placed, and this only ever fills a NULL — a country somebody recorded by hand stands.

Revision ID: c4d8b1e73f20
Revises: b2e6d90a5c31
Create Date: 2026-09-01 18:10:00.000000
"""

from __future__ import annotations

from alembic import op

revision: str = "c4d8b1e73f20"
down_revision: str | None = "b2e6d90a5c31"
branch_labels = None
depends_on = None


def upgrade() -> None:
    from app.server.domain.phones import resolve_country

    bind = op.get_bind()
    rows = bind.exec_driver_sql(
        "SELECT id, account_phone FROM sales "
        "WHERE account_country_iso IS NULL AND account_phone IS NOT NULL"
    ).fetchall()

    for sale_id, phone in rows:
        iso = resolve_country(str(phone)).iso
        if iso:
            bind.exec_driver_sql(
                "UPDATE sales SET account_country_iso = ? WHERE id = ?", (iso, sale_id)
            )


def downgrade() -> None:
    """Deliberately does nothing.

    The country is derived, not entered, so there is no earlier value to restore — and a
    blanket `SET NULL` would take out the ones the app set from a real account too. Leaving
    a correct country in place is not a migration that failed to reverse; it is the only
    reversal that does not lose information.
    """
