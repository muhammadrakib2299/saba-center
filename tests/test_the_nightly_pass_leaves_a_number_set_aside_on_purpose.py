# ruff: noqa: F811 — see the import of `delivery` below
"""The nightly pass does not name a number **D140** set aside on purpose (the review of the merge
of the sell-workflow fixes, 2026-11-18, finding 5).

**D140** takes in a number a buyer already has, sets it aside with no fate and leaves it
undialled; the nightly consistency pass names an account that is not sold while a sale stands
for its number (`unsold_with_a_standing_sale`) — and counted those very numbers. Its own advice
was *"otherwise it is the buyer's — leave it set aside"*, so a person who did what it said was
named again every night, for as long as the sale stood.

Now a number set aside with no fate is the state that finding asks for, and is left out. One a
release put back in stock, or never set aside, is still named.
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import select
from test_a_number_already_sold_is_held_back import _a_sale
from test_the_same_dead_session_is_not_imported_twice import (
    ALIVE,
    DEAD,
    _account,
    _import,
    delivery,  # noqa: F401
)

from app.server.domain.states import AccountDisposition, Availability
from app.server.infra.db import session_scope
from app.server.infra.models import Account
from app.server.services import consistency, inventory


def _named() -> list[str]:
    with session_scope() as session:
        findings = {finding.key: finding for finding in consistency.check(session)}
    finding = findings.get("unsold_with_a_standing_sale")
    return finding.phones if finding is not None else []


def test_a_number_set_aside_because_a_buyer_has_it_is_not_named(delivery: Path):
    with session_scope() as session:
        _a_sale(session, ALIVE)
    _import(delivery, verify=True)
    assert _account(ALIVE).availability is Availability.QUARANTINED, "the premise: D140 held it"

    assert ALIVE not in _named(), "the nightly pass named a number set aside on purpose"


def test_one_released_while_the_sale_stands_is_still_named(delivery: Path):
    with session_scope() as session:
        _a_sale(session, ALIVE)
    _import(delivery, verify=True)
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == ALIVE))
        inventory.set_availability(session, account, Availability.SELLABLE, actor="operator")

    assert _named() == [ALIVE]


def test_one_filed_under_a_fate_while_a_sale_stands_is_still_named(delivery: Path):
    """A fate says what became of the number — dead, frozen — which a standing sale contradicts.
    Only the set-aside with no fate is the state the finding asks for."""
    _import(delivery)
    with session_scope() as session:
        _a_sale(session, DEAD)
        account = session.scalar(select(Account).where(Account.phone == DEAD))
        inventory.set_availability(
            session,
            account,
            Availability.QUARANTINED,
            disposition=AccountDisposition.DEAD,
            actor="operator",
        )

    assert DEAD in _named()
