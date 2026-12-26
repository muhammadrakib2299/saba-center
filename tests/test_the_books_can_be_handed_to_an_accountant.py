"""The books come out as one workbook that adds up, and says nothing an accountant must not have.

`scripts/export_books.py` writes the money as the Sales page counts it -- a refused sale is no
money, a correction (**B19**) is a row of its own, a price nobody stated is blank and never zero --
with the buyers' own balances beside it. It holds no phone number, and it only reads: the data folder is
the same before and after.
"""

from __future__ import annotations

import importlib.util
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.server.config import get_settings
from app.server.domain.states import Transport
from app.server.infra.db import reset_engine, session_scope
from app.server.infra.models import Buyer, BuyerBalanceRow, Sale, SaleAdjustment
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import api_keys

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "export_books.py"

CORRECTED = "526862462272"
REFUSED = "526862462273"
WAITING = "526862462274"
UNSTATED = "526862462275"
BLOCKED = "526862462276"

OCTOBER = datetime(2026, 10, 5, 9, 30, tzinfo=UTC)
NOVEMBER = datetime(2026, 11, 2, 9, 30, tzinfo=UTC)


@pytest.fixture
def books() -> None:
    """One sale of every kind, at two buyers, and two readings of one buyer's balance."""
    ensure_schema()
    with session_scope() as session:
        first = Buyer(
            key="tg_get", display_name="TG GET", bot_handle="a_bot", transport=Transport.BOT_CHAT
        )
        # A name a spreadsheet would run as a formula, if it were written as one.
        second = Buyer(
            key="star", display_name="=STAR()", bot_handle="b_bot", transport=Transport.BOT_CHAT
        )
        session.add_all([first, second])
        session.flush()

        def sale(buyer: Buyer, phone: str, cents: int, at: datetime, **more) -> Sale:
            row = Sale(
                buyer_id=buyer.id, account_phone=phone, price_cents=cents, sold_at=at, **more
            )
            session.add(row)
            session.flush()
            return row

        corrected = sale(first, CORRECTED, 40, OCTOBER, verified_at=NOVEMBER)
        refused = sale(first, REFUSED, 100, OCTOBER, rejected_at=NOVEMBER)
        sale(first, WAITING, 70, NOVEMBER)
        sale(first, BLOCKED, 90, NOVEMBER, blocked_at=NOVEMBER)
        sale(second, UNSTATED, 0, NOVEMBER, verified_at=NOVEMBER, price_source="unstated")
        session.add_all(
            [
                SaleAdjustment(
                    sale_id=corrected.id,
                    delta_cents=25,
                    reason=f"credited by chat: Congrats +{CORRECTED} Add 0.65$",
                ),
                SaleAdjustment(sale_id=corrected.id, delta_cents=-5, reason="a fee\x0b"),
                SaleAdjustment(sale_id=refused.id, delta_cents=10, reason="before the refusal"),
                BuyerBalanceRow(
                    buyer_id=first.id, account_id=7, balance_cents=1000, fetched_at=OCTOBER
                ),
                BuyerBalanceRow(
                    buyer_id=first.id, account_id=7, balance_cents=1250, fetched_at=NOVEMBER
                ),
            ]
        )


def _run(*argv: str) -> int:
    assert SCRIPT.exists(), "there is no script that exports the books"
    spec = importlib.util.spec_from_file_location("export_books", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.main(list(argv))


def _table(book, name: str) -> list[dict]:
    """A sheet's rows by its headings, down to the first empty line."""
    lines = list(book[name].iter_rows(values_only=True))
    rows = []
    for line in lines[1:]:
        if all(value is None for value in line):
            break
        rows.append(dict(zip(lines[0], line, strict=True)))
    return rows


@pytest.fixture
def workbook(books, tmp_path):
    out = tmp_path / "books.xlsx"
    assert _run("--to", str(out)) == 0
    return load_workbook(out)


def test_what_was_credited_and_what_is_owed_are_counted_as_the_sales_page_counts_them(workbook):
    rows = {row["Buyer"]: row for row in _table(workbook, "Summary")}
    assert rows["TG GET"] == {
        "Buyer": "TG GET",
        "Currency": "USD",
        "Sales": 4,
        "Credited": 0.60,
        "Still owed": 1.60,
        "Refused sales": 1,
        "No price stated": 0,
    }
    assert rows["=STAR()"]["No price stated"] == 1
    assert rows["Total"]["Credited"] == 0.60
    assert rows["Total"]["Still owed"] == 1.60
    assert rows["Total"]["Sales"] == 5


def test_its_totals_are_the_ones_the_sales_page_shows(workbook):
    """Asked of the app itself, so the two cannot come to count a sale two ways."""
    with session_scope() as session:
        token = api_keys.mint(session, name="reader", scopes=[]).token
    client = TestClient(create_app(), base_url="http://127.0.0.1:8765")
    answer = client.get(
        "/api/v1/sales/summary", headers={"host": "127.0.0.1:8765", "x-api-key": token}
    )
    assert answer.status_code == 200, answer.text
    page = answer.json()
    total = {row["Buyer"]: row for row in _table(workbook, "Summary")}["Total"]
    assert total["Sales"] == page["count"]
    assert total["Credited"] == page["verified_cents"] / 100
    assert total["Still owed"] == (page["pending_cents"] + page["blocked_cents"]) / 100
    assert total["Refused sales"] == page["rejected_count"]
    assert total["No price stated"] == page["unpriced_count"]


def test_a_refused_sale_is_listed_and_is_no_money(workbook):
    (refused,) = [row for row in _table(workbook, "Sales") if row["Status"] == "refused"]
    assert (refused["Booked"], refused["Corrections"], refused["Net"]) == (1.00, 0.10, 0)


def test_a_price_nobody_stated_is_blank_and_not_zero(workbook):
    (unstated,) = [row for row in _table(workbook, "Sales") if row["Buyer"] == "=STAR()"]
    assert unstated["Status"] == "credited"
    assert unstated["Booked"] is None
    assert unstated["Net"] is None


def test_every_total_is_the_sum_of_the_rows_given_with_it(workbook):
    sales = _table(workbook, "Sales")
    total = {row["Buyer"]: row for row in _table(workbook, "Summary")}["Total"]
    months = _table(workbook, "By month")
    net = round(sum(row["Net"] or 0 for row in sales), 2)
    assert net == round(total["Credited"] + total["Still owed"], 2)
    for column in ("Sales", "Credited", "Still owed", "Refused sales", "No price stated"):
        assert round(sum(row[column] for row in months), 2) == total[column], column
    corrections = _table(workbook, "Corrections")
    assert round(sum(row["Amount"] for row in corrections), 2) == round(
        sum(row["Corrections"] for row in sales), 2
    )


def test_a_sale_is_in_the_month_it_was_made(workbook):
    months = {(row["Month"], row["Buyer"]): row for row in _table(workbook, "By month")}
    assert months["2026-10", "TG GET"]["Credited"] == 0.60
    assert months["2026-11", "TG GET"]["Still owed"] == 1.60


def test_a_buyers_balance_is_its_newest_one(workbook):
    (balance,) = _table(workbook, "Buyer balances")
    assert balance["Buyer"] == "TG GET"
    assert balance["Balance"] == 12.50


def test_it_says_that_a_credit_is_not_a_withdrawal(workbook):
    """The app sees a buyer credit a balance. It never sees the money leave that buyer."""
    notes = " ".join(str(line[0]) for line in workbook["Summary"].iter_rows(values_only=True))
    assert "does not record withdrawals" in notes


def test_no_phone_number_is_in_it(workbook):
    said = "\n".join(
        str(value)
        for sheet in workbook
        for line in sheet.iter_rows(values_only=True)
        for value in line
        if value is not None
    )
    assert "Congrats" in said, "the reason itself is kept"
    for phone in (CORRECTED, REFUSED, WAITING, UNSTATED, BLOCKED):
        assert phone not in said


def test_a_buyers_words_are_never_a_formula(workbook):
    cells = [cell for sheet in workbook for line in sheet.iter_rows() for cell in line]
    assert [cell.coordinate for cell in cells if cell.data_type == "f"] == []


def test_the_data_folder_is_the_same_before_and_after(books, tmp_path):
    reset_engine()  # the app is closed
    data = get_settings().data_dir

    def as_it_is() -> dict[str, bytes]:
        return {str(p.relative_to(data)): p.read_bytes() for p in data.rglob("*") if p.is_file()}

    before = as_it_is()
    assert "app.db" in before
    assert _run("--to", str(tmp_path / "books.xlsx")) == 0
    assert as_it_is() == before


def test_a_file_that_is_there_is_not_written_over(books, tmp_path, capsys):
    out = tmp_path / "books.xlsx"
    out.write_text("last year's", encoding="utf-8")
    assert _run("--to", str(out)) == 2
    assert out.read_text(encoding="utf-8") == "last year's"
    assert "already" in capsys.readouterr().err


def test_a_pc_with_no_books_is_told_so_and_none_are_made(tmp_path, capsys):
    out = tmp_path / "books.xlsx"
    assert _run("--to", str(out)) == 2
    assert "No database" in capsys.readouterr().err
    assert not out.exists()
    assert not get_settings().db_path.exists()
