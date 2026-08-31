"""The inventory table's counts, filters and states agree with each other.

Every case here is something the screen got wrong on 2026-08-31: a tab whose badge counted
one set and whose click showed another, a state with no tab at all, and a count read off the
wrong axis entirely. The table is the operator's picture of what they own, so a number on it
that does not survive being clicked is worse than no number.
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import select

from app.server.domain.states import Availability, Liveness
from app.server.infra.db import session_scope
from app.server.infra.models import Account
from app.server.services import inventory, readiness
from app.server.services.importing import Importer
from tests.conftest import make_pair

PHONES = ["2385912118", "34643850914", "963992400915", "5978219717", "38761965316"]


def _import(tmp_path: Path, phones: list[str]) -> None:
    source = tmp_path / "delivery"
    for phone in phones:
        make_pair(source, phone)
    Importer().run(source, verify_after=False, check_proxies=False)


def _set(phone: str, availability: Availability, liveness: Liveness = Liveness.ALIVE) -> None:
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == phone))
        assert account is not None
        account.availability = availability
        account.liveness = liveness


# ------------------------------------------------------------------ the counts


def test_every_account_is_counted_under_exactly_one_state(data_dir: Path, tmp_path: Path) -> None:
    """The tab badges are `by_availability`. If they do not sum to the total, some account
    is in a state with no tab — which is what happened to `offered`."""
    _import(tmp_path, PHONES)
    _set(PHONES[0], Availability.SELLABLE)
    _set(PHONES[1], Availability.LOCKED_2FA)
    _set(PHONES[2], Availability.OFFERED)
    _set(PHONES[3], Availability.HELD)
    _set(PHONES[4], Availability.SOLD, Liveness.DEAD)

    with session_scope() as session:
        counts = inventory.stats(session)

    assert sum(counts["by_availability"].values()) == counts["total"] == len(PHONES)
    assert set(counts["by_availability"]) == {"sellable", "locked_2fa", "offered", "held", "sold"}


def test_liveness_is_reported_on_its_own_axis(data_dir: Path, tmp_path: Path) -> None:
    """`banned` and `dead` are liveness values. The quick filters read `banned` out of
    `by_availability`, where it can never appear, so that term was silently always zero."""
    _import(tmp_path, PHONES[:3])
    _set(PHONES[0], Availability.SELLABLE, Liveness.ALIVE)
    _set(PHONES[1], Availability.QUARANTINED, Liveness.BANNED)
    _set(PHONES[2], Availability.QUARANTINED, Liveness.DEAD)

    with session_scope() as session:
        counts = inventory.stats(session)

    assert counts["by_liveness"] == {"alive": 1, "banned": 1, "dead": 1}
    assert "banned" not in counts["by_availability"], "the two axes are not interchangeable"
    assert counts["by_availability"]["quarantined"] == 2


def test_ready_is_counted_and_is_not_the_same_as_sellable(data_dir: Path, tmp_path: Path) -> None:
    """The distinction the header exists to make. Nothing is ready in these fixtures — no
    price is live and no exit has been dialled — while two accounts are `sellable`."""
    _import(tmp_path, PHONES[:2])
    _set(PHONES[0], Availability.SELLABLE)
    _set(PHONES[1], Availability.SELLABLE)

    with session_scope() as session:
        counts = inventory.stats(session)

    assert counts["by_availability"]["sellable"] == 2
    assert counts["ready"] == 0, "sellable is stored state; ready is today's answer"


# ------------------------------------------------------------------ the filter


def test_the_ready_filter_returns_only_what_can_be_sold_now(data_dir: Path, tmp_path: Path) -> None:
    _import(tmp_path, PHONES[:3])
    for phone in PHONES[:3]:
        _set(phone, Availability.SELLABLE)

    with session_scope() as session:
        ready, ready_total = inventory.list_accounts(
            session, inventory.AccountFilter(ready=True), page=1, page_size=50
        )
        blocked, blocked_total = inventory.list_accounts(
            session, inventory.AccountFilter(ready=False), page=1, page_size=50
        )
        everything, all_total = inventory.list_accounts(
            session, inventory.AccountFilter(), page=1, page_size=50
        )

    assert (ready, ready_total) == ([], 0), "no price, no dialled exit — nothing is ready"
    assert blocked_total == all_total == 3
    assert {row.phone for row in blocked} == set(PHONES[:3])
    assert len(everything) == 3


def test_the_ready_filter_pages(data_dir: Path, tmp_path: Path) -> None:
    """Readiness cannot be a WHERE clause, so paging happens after the evaluation. That is
    exactly the kind of split that silently returns the same row on every page."""
    _import(tmp_path, PHONES)
    for phone in PHONES:
        _set(phone, Availability.SELLABLE)

    with session_scope() as session:
        first, total = inventory.list_accounts(
            session, inventory.AccountFilter(ready=False), page=1, page_size=2
        )
        second, _ = inventory.list_accounts(
            session, inventory.AccountFilter(ready=False), page=2, page_size=2
        )
        third, _ = inventory.list_accounts(
            session, inventory.AccountFilter(ready=False), page=3, page_size=2
        )

    assert total == 5
    assert [len(first), len(second), len(third)] == [2, 2, 1]
    seen = [row.phone for row in first + second + third]
    assert len(set(seen)) == 5, "no row appears on two pages"


def test_the_ready_filter_composes_with_the_others(data_dir: Path, tmp_path: Path) -> None:
    """It rides beside the availability filter rather than replacing it, so the two must
    intersect rather than one quietly winning."""
    _import(tmp_path, PHONES[:3])
    _set(PHONES[0], Availability.SELLABLE)
    _set(PHONES[1], Availability.SOLD, Liveness.DEAD)
    _set(PHONES[2], Availability.HELD)

    with session_scope() as session:
        rows, total = inventory.list_accounts(
            session,
            inventory.AccountFilter(ready=False, availability=["sellable"]),
            page=1,
            page_size=50,
        )

    assert total == 1
    assert rows[0].phone == PHONES[0]


def test_a_sold_account_is_never_ready(data_dir: Path, tmp_path: Path) -> None:
    """Only a `sellable` account can be ready; everything else reports "not applicable"
    rather than a misleading blocked reason."""
    _import(tmp_path, PHONES[:2])
    _set(PHONES[0], Availability.SOLD, Liveness.DEAD)
    _set(PHONES[1], Availability.OFFERED)

    with session_scope() as session:
        rows = list(session.scalars(select(Account)))
        verdicts = readiness.evaluate(session, rows)

    assert all(ready is False and blocker is None for ready, blocker in verdicts.values())
