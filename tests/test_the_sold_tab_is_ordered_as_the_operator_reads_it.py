"""The Sold tab's columns, in the order the operator asked for, and without the Note.

**Asked**, 2026-09-10, from `/inventory?availability=sold`: *"in this page have Note column —
don't need the column remove the column … re sequence the column after verified column keep
sold clumn then keep window then keep Buyer said"*, and *"in verified column showing pending
change name make it waiting"*.

The order is the point rather than decoration. *Verified · Sold · Window · Buyer said* is one
question read left to right — what state is the money in, when did the clock start, how much of
it is left, and what did the buyer say — and with *Sold* at the far right the clock and the
moment it started sat four columns apart, so `17h 39m left` could not be turned into a time of
day without crossing the table.

These read the browser's own source rather than restating it, the same way
`test_the_source_column_says_what_the_buyer_said` reads `SAID_WORD`: a copy of the order in
this file would be a second home for it, and the point of one home is that the two cannot
drift. A column reordered by accident is a red test rather than something the operator finds
again.
"""

from __future__ import annotations

import re
from pathlib import Path

INVENTORY_TSX = Path("app/web/src/features/inventory/InventoryPage.tsx")
SALES_TSX = Path("app/web/src/features/sales/SalesPage.tsx")
SALE_TSX = Path("app/web/src/components/sale.tsx")

#: What the operator asked for, after the columns the Sold tab shares with every other tab
#: (Number, Country, Status and the two dates).
EXPECTED = ["Account", "Buyer", "Quoted", "Paid", "Verified", "Sold", "Window", "Buyer said"]


def _sold_columns() -> list[str]:
    """The `soldColumns` headers, in the order the array declares them."""
    source = INVENTORY_TSX.read_text(encoding="utf-8")
    block = re.search(
        r"const soldColumns: Column<AccountSummary>\[\] = \[(.*?)\n  \];", source, re.S
    )
    assert block is not None, "soldColumns is not in InventoryPage.tsx any more"
    return re.findall(r'^\s{6}header: "([^"]+)"', block.group(1), re.M)


def test_the_sale_columns_read_verified_sold_window_then_what_the_buyer_said() -> None:
    assert _sold_columns() == EXPECTED


def test_the_note_column_is_off_the_sold_tab() -> None:
    """A note is for an account you still hold and still have to decide something about, which
    is why the column exists on a list at all (§144). On a row that has already left it sat
    between the money and the buyer's own word, and every one of them was a dash.

    `notes` is untouched underneath: still on the row, still editable in the drawer, still in
    the CSV. Only this tab stops drawing it."""
    source = INVENTORY_TSX.read_text(encoding="utf-8")
    block = re.search(r"const columns = viewingSold\s*\?\s*\[(.*?)\]\s*:", source, re.S)
    assert block is not None, "the Sold tab's column list is not where it was"
    assert "noteColumn" not in block.group(1)
    # …and it is still on every other tab, which is the half this must not break.
    #
    # Asserted by membership rather than by matching the branch letter for letter. It used to
    # pin `[...baseColumns, noteColumn]` exactly, which made every later column an edit to this
    # test: §213 split *Registered & imported* in two and put `importedColumn` in that list,
    # and a test that fails for a column arriving is testing the line, not the rule.
    other = re.match(r"\s*\[([^\]]*)\]", source[block.end() :])
    assert other is not None, "the other tabs' column list is not where it was"
    assert "noteColumn" in other.group(1), other.group(1)


def test_a_sale_nobody_has_answered_yet_reads_waiting() -> None:
    """*waiting*, not *pending*. The state is the buyer holding the account with its own clock
    running, and *pending* is the database's word for that — it reads like a job that might be
    stuck. The API still calls the filter `status=pending`; that is a contract, and nothing on
    screen says it."""
    source = SALE_TSX.read_text(encoding="utf-8")
    block = re.search(r"export function verifiedWord\(.*?\n\}", source, re.S)
    assert block is not None, "verifiedWord is not in components/sale.tsx any more"
    assert 'return "waiting";' in block.group(0)
    assert '"pending"' not in block.group(0)

    tone = re.search(r"const VERIFIED_TONE.*?\n\};", source, re.S)
    assert tone is not None and "waiting:" in tone.group(0)


def test_the_sales_page_says_waiting_too() -> None:
    """One sale, one vocabulary, whichever screen it is read on (**D66**). The Sales page's own
    slice control said *Pending* beside a column that now says *waiting*."""
    source = SALES_TSX.read_text(encoding="utf-8")
    assert 'label="Waiting"' in source, "the money tile still says Pending"
    assert 'label: "Waiting"' in source, "the slice control still says Pending"
    # The API's own word is untouched — it is the value, never the label.
    assert 'waiting: "pending"' in source
