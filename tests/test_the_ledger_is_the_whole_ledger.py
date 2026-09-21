"""The Sales page as the record: everything on it, and money split by what happened to it.

Three things were true of `/sales` at once. The window defaulted to thirty days under a
docstring promising the range is always explicit — the **C8** bug the module was written to
avoid, reintroduced three lines below the sentence describing it. The money was one total,
so a sale still inside its verification window — refusable, not ours — was added to money the
buyer had confirmed. And a sale whose buyer never named a figure was formatted `$0.00` by the
API while the table drew a dash over it, so the two disagreed about the same 144 rows.

`BOT - STAR` is the buyer that makes the third one concrete: its offer arrives on an inline
button, which is not message text, so 144 real confirmed sales carry no amount at all.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.server.api.routes.sales import list_sales, summary
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Buyer, Sale
from app.server.services import buyers as buyers_service

PRICED = "34600333214"
UNSTATED_PHONE = "34600333215"


def _buyer(session, key: str) -> Buyer:
    """The real seeded rows — `tglion` and `botstar` are both shipped buyers, and `BOT - STAR`
    keeping its own display name is one of the things under test."""
    return session.scalar(select(Buyer).where(Buyer.key == key))


def _sale(session, *, buyer: Buyer, phone: str, cents: int, ago: timedelta, **kw) -> Sale:
    sale = Sale(
        buyer_id=buyer.id,
        account_phone=phone,
        account_country_iso="es",
        price_cents=cents,
        quoted_price_cents=kw.pop("quoted", cents or None),
        currency="USD",
        price_source=kw.pop("price_source", "bot_field"),
        sold_at=utcnow() - ago,
        source=kw.pop("source", "app"),
        **kw,
    )
    session.add(sale)
    session.flush()
    return sale


@pytest.fixture()
def ledger(data_dir):
    """A book shaped like the operator's: money confirmed, money still owed, and a buyer that
    confirms sales without ever naming a figure — one of them old enough that a thirty-day
    default would have hidden it.

    The recent pair has to land **inside today**, whatever hour the suite runs at.

    It was written two hours back, which was right while *today* meant the last 24 hours and
    stopped being right the moment it became a calendar day: between 00:00Z and 02:00Z, two
    hours ago is *yesterday*, and this test failed for the first two hours of every UTC day
    (caught at 01:39Z on 2026-09-10). Half of however much of today has already passed is
    inside it at every hour and is still comfortably "hours old" for most of one — and it keeps
    the original point, that the pair must not sit on a boundary the query reads a moment after
    the fixture wrote it.
    """
    now = utcnow()
    recent = min(
        timedelta(hours=2), (now - now.replace(hour=0, minute=0, second=0, microsecond=0)) / 2
    )
    with session_scope() as session:
        buyers_service.seed_buyers(session)
        lion = _buyer(session, "tglion")
        star = _buyer(session, "botstar")
        assert star.display_name == "BOT - STAR"

        _sale(
            session,
            buyer=lion,
            phone=PRICED,
            cents=40,
            ago=recent,
            verified_at=utcnow(),
        )
        _sale(session, buyer=lion, phone="34600333216", cents=90, ago=recent)  # pending
        # Confirmed, no figure — the BOT - STAR shape.
        _sale(
            session,
            buyer=star,
            phone=UNSTATED_PHONE,
            cents=0,
            ago=timedelta(days=2),
            quoted=None,
            price_source="unstated",
            source="buyer_history",
            verified_at=utcnow(),
        )
        # Pending *and* unpriced: counts as a sale, contributes to no money total at all.
        _sale(
            session,
            buyer=star,
            phone="34600333217",
            cents=0,
            ago=timedelta(days=2),
            quoted=None,
            price_source="unstated",
            source="buyer_history",
        )
        # Older than the window that used to be the default.
        _sale(
            session,
            buyer=lion,
            phone="34600333218",
            cents=70,
            ago=timedelta(days=45),
            verified_at=utcnow(),
        )
    yield


def _summary(**kw):
    with session_scope() as session:
        return summary(session=session, _="operator", **kw)


def _rows(**kw):
    with session_scope() as session:
        return list_sales(session=session, _="operator", **kw)


# ------------------------------------------------------------------- the whole ledger


def test_asking_for_no_window_returns_the_whole_book(ledger) -> None:
    """The default was thirty days, so a sale from six weeks ago simply was not there — and
    the total shrank a little more every day as the window slid forward over real history."""
    assert _summary().count == 5, "the 45-day-old sale is on the books like any other"


def test_a_named_window_still_narrows(ledger) -> None:
    """Removing a silent default must not remove the control."""
    recent = (utcnow() - timedelta(days=30)).isoformat()

    assert _summary(from_=recent).count == 4
    assert _rows(from_=recent, page_size=200).total == 4


def test_the_table_and_the_tiles_answer_over_the_same_population(ledger) -> None:
    """A tile describing a different set from the rows beneath it is worse than either alone."""
    assert _rows(page_size=200).total == _summary().count


# ------------------------------------------------- money split by what happened to it


def test_confirmed_money_and_owed_money_are_never_one_figure(ledger) -> None:
    """$0.40 has been received; $0.90 has been agreed and can still be refused. Added together
    they read as $1.30 received, which is the one thing this page must not say."""
    out = _summary()

    assert (out.verified_cents, out.verified_count) == (40 + 70, 3)
    # Two sales are pending and only one of them carries money: the unpriced BOT - STAR row
    # is genuinely still inside its window, so it is a pending *sale* and not pending *money*.
    assert (out.pending_cents, out.pending_count) == (90, 2)
    assert out.gross_cents == 200, "the old single total is still there, still meaning `agreed`"


def test_every_sale_lands_in_exactly_one_state(ledger) -> None:
    """The four states have to partition the window, or money goes missing between them."""
    out = _summary()

    assert out.verified_count + out.pending_count + out.blocked_count + out.rejected_count == (
        out.count
    )
    assert (
        out.verified_cents + out.pending_cents + out.blocked_cents + out.rejected_cents
    ) == out.gross_cents


def test_a_blocked_sale_marked_verified_by_hand_is_counted_once(ledger) -> None:
    """§271. *Mark verified* writes only `verified_at`, so a blocked sale confirmed by hand keeps
    its `blocked_at` — and the blocked bucket kept it too. The Sales tile adds verified, waiting
    and blocked into *agreed*, so that one $0.90 sale read as $1.80 agreed."""
    with session_scope() as session:
        _sale(
            session,
            buyer=_buyer(session, "tglion"),
            phone="34600333219",
            cents=90,
            ago=timedelta(days=1),
            blocked_at=utcnow(),
            verified_at=utcnow(),
        )

    out = _summary()

    assert (out.blocked_count, out.blocked_cents) == (0, 0), "confirmed is not also blocked"
    assert (out.verified_count, out.verified_cents) == (4, 40 + 70 + 90)
    assert out.verified_count + out.pending_count + out.blocked_count + out.rejected_count == (
        out.count
    )
    assert _rows(status="blocked", page_size=200).total == 0


# ---------------------------------------------------------------- "not stated" is not zero


def test_an_unpriced_sale_counts_as_a_sale_and_as_no_money(ledger) -> None:
    """Both halves matter. It is a sold account — the count must include it. It is not a sale
    for nothing — no money total may move because of it."""
    out = _summary()

    assert out.unpriced_count == 2
    assert out.count == 5, "an unpriced sale is still a sale"
    # Two unpriced sales, one confirmed and one not: neither adds a penny anywhere.
    assert out.verified_cents == 110, "the confirmed unpriced sale added no money"
    assert out.pending_cents == 90, "and neither did the pending one"


def test_an_unpriced_sale_that_has_settled_is_counted_as_settled(ledger) -> None:
    """ "Confirmed" and "carries money" are different questions. BOT - STAR answers yes to the
    first and says nothing about the second."""
    out = _summary()

    assert out.unpriced_verified_count == 1
    assert out.verified_count == 3, "it settled, so it is in the settled count"


def test_the_api_says_not_stated_rather_than_formatting_a_zero(ledger) -> None:
    """The table drew a dash and the API underneath it said `$0.00` for the same row. A
    currency-formatted zero is a claim that the buyer paid nothing."""
    rows = {row.phone: row for row in _rows(page_size=200).items}

    assert rows[UNSTATED_PHONE].price_display == "not stated"
    assert rows[UNSTATED_PHONE].price_cents == 0, "the stored column is untouched"
    assert rows[PRICED].price_display == "$0.40"


# ------------------------------------------------------- the history stays findable


def test_the_buyer_that_never_states_a_price_is_a_buyer_like_any_other(ledger) -> None:
    """`BOT - STAR` keeps its name and its rows. Nothing normalises it to Unknown or drops it
    for having no amount to sort by."""
    out = _summary()
    star = next(row for row in out.per_buyer if row["buyer"] == "botstar")

    assert star["sales"] == 2
    assert star["unpriced"] == 2
    assert star["gross_cents"] == 0

    page = _rows(buyer="botstar", page_size=200)
    assert page.total == 2
    assert {row.buyer for row in page.items} == {"botstar"}


@pytest.mark.parametrize(
    ("status", "expected"),
    [("verified", 3), ("pending", 2), ("blocked", 0), ("rejected", 0)],
)
def test_status_narrows_the_whole_history_not_a_page(ledger, status: str, expected: int) -> None:
    assert _rows(status=status, page_size=200).total == expected


@pytest.mark.parametrize(("priced", "expected"), [("priced", 3), ("unstated", 2)])
def test_priced_and_unstated_are_reachable_as_a_filter(ledger, priced: str, expected: int) -> None:
    """The *Not stated* tile names a population; this is how it is opened."""
    assert _rows(priced=priced, page_size=200).total == expected


def test_an_unknown_filter_value_does_not_empty_the_ledger(ledger) -> None:
    """A typo in a URL must not read as "there are no sales"."""
    assert _rows(status="nonsense", page_size=200).total == 5


def test_paging_changes_the_rows_and_not_the_totals(ledger) -> None:
    """Pagination controls the page. It has never controlled the summary, and this is the
    test that keeps it that way."""
    first = _rows(page=1, page_size=2)
    second = _rows(page=2, page_size=2)

    assert len(first.items) == 2 and len(second.items) == 2
    assert first.total == second.total == 5
    assert _summary().count == 5
    assert {row.id for row in first.items}.isdisjoint({row.id for row in second.items})


# ------------------------------------------------------------------- and the dashboard


def test_the_dashboard_reports_received_separately_from_agreed(ledger) -> None:
    """The same conflation, one screen earlier.

    `earned_today_cents` sums every sale of the last 24 hours whatever has happened to it
    since. Under a tile that said *Earned today* that is a claim about money in hand: on the
    operator's own database it read **$17.00** where **$1.80** had actually been confirmed,
    because at that end of a day most sales are still inside a verification window. Both
    figures are returned now — the old one keeps its name and its meaning.
    """
    from app.server.services.reporting import dashboard

    with session_scope() as session:
        out = dashboard(session)

    # Sold in the last day: the $0.40 verified, the $0.90 pending, and one unpriced pending.
    assert out["earned_today_cents"] == 130, "agreed in the window"
    assert out["verified_today_cents"] == 40, "…of which confirmed"
    assert out["earned_today_cents"] - out["verified_today_cents"] == 90, "the rest is owed"


def test_the_dashboards_owed_figure_agrees_with_the_sales_page(ledger) -> None:
    """Two screens, one definition. `unverified_money_cents` and the Sales summary's pending
    money are the same question asked in two places, and nothing made them agree before."""
    from app.server.services.reporting import dashboard

    with session_scope() as session:
        out = dashboard(session)
    money = _summary()

    assert out["unverified_money_cents"] == money.pending_cents + money.blocked_cents
