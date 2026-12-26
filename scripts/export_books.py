"""The books as one Excel workbook, to give to an accountant. It reads, and changes nothing.

Why this exists. ``GET /sales/export.csv`` is a row for each sale, in cents, for a program. This is
for a person who has to check the money: totals by buyer and by month, every sale, every
correction (**B19**) and the buyers' own balances. It counts as the Sales page does -- a refused
sale is no money, and a price nobody stated is blank and never zero.

    .venv/Scripts/python.exe scripts/export_books.py
    .venv/Scripts/python.exe scripts/export_books.py --to "D:/books.xlsx"

With no ``--to`` the file goes to your own user folder, outside this repository, so that it is
never committed. A file that is already there is not written over. No phone number goes into it:
a sale is named by its number in the books. Safe to run while the app is running, and it needs
no password: nothing it reads is encrypted.
"""

from __future__ import annotations

import argparse
import re
import sqlite3
import sys
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from math import ceil
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter

from app.server.config import get_settings

SALES = """
SELECT s.id, s.sold_at, s.buyer_id, b.display_name AS buyer, s.currency, s.source,
       s.price_source, s.price_cents, s.verified_at, s.rejected_at, s.blocked_at,
       COALESCE((SELECT SUM(a.delta_cents) FROM sale_adjustments a WHERE a.sale_id = s.id), 0)
           AS corrections
FROM sales s JOIN buyers b ON b.id = s.buyer_id
ORDER BY s.sold_at, s.id
"""

CORRECTIONS = """
SELECT a.sale_id, a.created_at, a.delta_cents, s.currency, a.reason
FROM sale_adjustments a JOIN sales s ON s.id = a.sale_id
ORDER BY a.created_at, a.id
"""

#: The newest reading of each account a buyer keeps for us. Older ones are history.
BALANCES = """
SELECT buyer, account_id, fetched_at, balance_cents, pending_cents, income_cents FROM (
    SELECT b.display_name AS buyer, r.*, ROW_NUMBER() OVER (
        PARTITION BY r.buyer_id, COALESCE(r.account_id, -r.seller_account_id)
        ORDER BY r.fetched_at DESC, r.id DESC
    ) AS newest
    FROM buyer_balances r JOIN buyers b ON b.id = r.buyer_id
) WHERE newest = 1
ORDER BY buyer, account_id
"""

NOTES = (
    "How to read this",
    "Credited: the buyer said it added the money to the balance it keeps for you, corrections "
    "included. The app does not record withdrawals, so this is not money that reached a bank or "
    "a wallet: check it against your own payout records.",
    "Still owed: agreed, and not credited yet. It includes the sales a buyer has blocked.",
    "Refused sales are listed on the Sales sheet and are no money anywhere here.",
    "No price stated: the buyer took the account and named no amount. Those sales are blank, "
    "not zero, and are in no total.",
    "A sale is in the month it was made, in UTC. The day it was credited is on the Sales sheet.",
    "Buyer balances are each buyer's own figure when the app last read it, not this ledger's.",
)

#: A phone number inside a buyer's words, however it is spaced.
_PHONE = re.compile(r"\+?\d(?:[\s().-]?\d){6,}")

_MONEY = "#,##0.00"
_MOMENT = "yyyy-mm-dd hh:mm"

#: What a month or a buyer is counted by, in the order its columns stand in.
_COUNTED = ("Sales", "Credited", "Still owed", "Refused sales", "No price stated")


def _money(cents: int | None) -> float | None:
    return None if cents is None else cents / 100


def _moment(text: str | None) -> datetime | None:
    """A stored moment as Excel takes one: UTC, with no time zone on it."""
    if text is None:
        return None
    return datetime.fromisoformat(text).astimezone(UTC).replace(tzinfo=None)


def _status(sale: sqlite3.Row) -> str:
    """The Sales page's four states. Refused first: it is what makes a sale no money."""
    if sale["rejected_at"]:
        return "refused"
    if sale["verified_at"]:
        return "credited"
    return "blocked" if sale["blocked_at"] else "waiting"


def _booked_cents(sale: sqlite3.Row) -> int | None:
    return None if sale["price_source"] == "unstated" else sale["price_cents"]


def _net_cents(sale: sqlite3.Row) -> int | None:
    """What the sale is worth now, or ``None`` where nobody ever named a figure."""
    if sale["rejected_at"]:
        return 0
    if _booked_cents(sale) is None and not sale["corrections"]:
        return None
    return sale["price_cents"] + sale["corrections"]


def _count(sales: Iterable[sqlite3.Row]) -> list:
    """The figures of ``_COUNTED`` for these sales. Added up in cents, and divided once."""
    number = credited = owed = refused = unpriced = 0
    for sale in sales:
        number += 1
        net = _net_cents(sale)
        if sale["rejected_at"]:
            refused += 1
        elif net is None:
            unpriced += 1
        elif sale["verified_at"]:
            credited += net
        else:
            owed += net
    return [number, _money(credited), _money(owed), refused, unpriced]


def _grouped(sales: Sequence[sqlite3.Row], key) -> list[tuple]:
    groups: dict[tuple, list[sqlite3.Row]] = {}
    for sale in sales:
        groups.setdefault(key(sale), []).append(sale)
    return sorted(groups.items(), key=lambda group: group[0])


def _write(sheet, headings: Sequence[str], rows: Iterable[Sequence]) -> None:
    widths = [len(heading) for heading in headings]
    for line, row in enumerate([headings, *rows], start=1):
        for column, value in enumerate(row, start=1):
            if isinstance(value, str):
                value = ILLEGAL_CHARACTERS_RE.sub("", value)
            cell = sheet.cell(row=line, column=column, value=value)
            if isinstance(value, str):
                # A buyer writes some of these words, and one that starts with `=` is no formula.
                cell.data_type = "s"
                widths[column - 1] = max(widths[column - 1], len(value))
            elif isinstance(value, datetime):
                cell.number_format = _MOMENT
                widths[column - 1] = max(widths[column - 1], 16)
            elif isinstance(value, float):
                cell.number_format = _MONEY
            if line == 1:
                cell.font = Font(bold=True)
    for column, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(column)].width = min(width + 2, 60)
    sheet.freeze_panes = "A2"


def _read(db_path: Path) -> tuple[list[sqlite3.Row], list[sqlite3.Row], list[sqlite3.Row]]:
    """Every row this needs, as they stood at one moment, through a read-only connection.

    While the app runs, its newest rows are in ``app.db-wal`` and `mode=ro` reads them there.
    With the app closed there is no such file, and `mode=ro` alone would make one, and
    ``app.db-shm``, and leave both behind in the operator's data folder. `immutable` makes
    nothing; it is right only while nobody writes, which is what the missing file says.
    """
    app_is_open = db_path.with_name(f"{db_path.name}-wal").exists()
    connection = sqlite3.connect(
        f"{db_path.resolve().as_uri()}?mode=ro{'' if app_is_open else '&immutable=1'}",
        uri=True,
        isolation_level=None,
    )
    connection.row_factory = sqlite3.Row
    try:
        # One transaction, so that a sale booked while this runs is on every sheet or on none.
        connection.execute("BEGIN")
        return tuple(connection.execute(sql).fetchall() for sql in (SALES, CORRECTIONS, BALANCES))
    finally:
        connection.close()


def build(sales, corrections, balances) -> Workbook:
    book = Workbook()

    summary = book.active
    summary.title = "Summary"
    by_buyer = _grouped(sales, lambda sale: (sale["buyer"], sale["currency"], sale["buyer_id"]))
    by_currency = _grouped(sales, lambda sale: (sale["currency"],))
    _write(
        summary,
        ("Buyer", "Currency", *_COUNTED),
        [
            *([name, currency, *_count(rows)] for (name, currency, _id), rows in by_buyer),
            *(["Total", currency, *_count(rows)] for (currency,), rows in by_currency),
        ],
    )
    # Under the table and across its width, each as tall as it needs: Excel sizes no merged cell.
    first_note = summary.max_row + 2
    across = len(_COUNTED) + 2
    wide = sum(summary.column_dimensions[get_column_letter(c + 1)].width for c in range(across))
    for line, note in enumerate(NOTES, start=first_note):
        cell = summary.cell(row=line, column=1, value=note)
        cell.font = Font(bold=line == first_note)
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        summary.merge_cells(start_row=line, end_row=line, start_column=1, end_column=across)
        summary.row_dimensions[line].height = 15 * ceil(len(note) / (wide * 0.9))

    _write(
        book.create_sheet("By month"),
        ("Month", "Buyer", "Currency", *_COUNTED),
        (
            [month, name, currency, *_count(rows)]
            for (month, name, currency, _id), rows in _grouped(
                sales,
                lambda sale: (
                    sale["sold_at"][:7],
                    sale["buyer"],
                    sale["currency"],
                    sale["buyer_id"],
                ),
            )
        ),
    )
    _write(
        book.create_sheet("Sales"),
        (
            "Sale",
            "Sold (UTC)",
            "Buyer",
            "Status",
            "Booked",
            "Corrections",
            "Net",
            "Currency",
            "Credited (UTC)",
            "Recorded from",
        ),
        (
            [
                sale["id"],
                _moment(sale["sold_at"]),
                sale["buyer"],
                _status(sale),
                _money(_booked_cents(sale)),
                _money(sale["corrections"]),
                _money(_net_cents(sale)),
                sale["currency"],
                _moment(sale["verified_at"]),
                sale["source"],
            ]
            for sale in sales
        ),
    )
    _write(
        book.create_sheet("Corrections"),
        ("Sale", "Written (UTC)", "Amount", "Currency", "Reason"),
        (
            [
                row["sale_id"],
                _moment(row["created_at"]),
                _money(row["delta_cents"]),
                row["currency"],
                _PHONE.sub("[number]", row["reason"]),
            ]
            for row in corrections
        ),
    )
    _write(
        book.create_sheet("Buyer balances"),
        ("Buyer", "Account at the buyer", "Read (UTC)", "Balance", "Pending", "Income"),
        (
            [
                row["buyer"],
                row["account_id"],
                _moment(row["fetched_at"]),
                _money(row["balance_cents"]),
                _money(row["pending_cents"]),
                _money(row["income_cents"]),
            ]
            for row in balances
        ),
    )
    return book


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--to", type=Path, help="the file to write (default: in your user folder)")
    args = parser.parse_args(argv)

    out = args.to or Path.home() / f"saba-books-{datetime.now():%Y-%m-%d}.xlsx"
    db_path = Path(get_settings().db_path)
    refusal = None
    if not db_path.exists():
        refusal = f"No database at {db_path}."
    elif out.exists():
        refusal = f"{out} is already there. Name another file with --to."
    elif not out.absolute().parent.is_dir():
        refusal = f"There is no folder {out.absolute().parent}."
    if refusal is not None:
        print(refusal, file=sys.stderr)
        return 2

    sales, corrections, balances = _read(db_path)
    build(sales, corrections, balances).save(out)
    print(f"Wrote {out.absolute()}")
    print(
        f"{len(sales)} sales, {len(corrections)} corrections, {len(balances)} buyer balances. "
        "Nothing in the app was changed."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
