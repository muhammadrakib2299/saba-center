# ruff: noqa: F811 — see the import of `delivery` below
"""*Verify* does not dial a number a buyer has (**D140**).

D140 takes such a number in at import, sets it aside and does **not** dial it: the number is the
buyer's, and a dial can end the buyer's own session. The import's scan kept that. The door every
*Verify now*, *Fresh exit* and *Change proxy* goes through (``inventory.refuse_dial``) looked at
the row alone, where such a number is *set aside* like any other, and never asked the books.

Found on 2026-12-22 in the log of a real import: 117 numbers were held back at 15:10 UTC, and
all 117 were dialled between 17:19 and 17:25.

Held here:

* *Verify now*, for one account and over a selection, refuses it and names the buyer, for a sale
  and for an open receipt, and the rest of the selection is verified as before;
* so do the doors that give a new exit, which verify through it afterwards;
* *Fresh exit · N* neither counts it nor queues it;
* a number set aside for any other reason, one whose sale was refused, and one a person released
  by hand are verified as they were.

Nothing here dials: a door only queues, and what is asserted is the queue.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select
from test_a_number_already_sold_is_held_back import SOLD_ON, _a_sale, _an_open_receipt
from test_the_same_dead_session_is_not_imported_twice import (
    ALIVE,
    DEAD,
    _account,
    _import,
    delivery,  # noqa: F401
)

from app.server.api.routes import accounts as accounts_routes
from app.server.api.schemas import BulkAction, ExitRequest
from app.server.domain.errors import ConflictError
from app.server.domain.states import AccountDisposition, Availability, OfferState, Verdict
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, Proxy, Sale, Task
from app.server.services import inventory

#: The number a buyer has, and one of the same delivery that nobody has.
THEIRS, OURS = ALIVE, DEAD
DIALS = ("verify_account", "reproxy_and_verify", "provider_exit_and_verify")


def _held_back(delivery: Path, *, by: str = "sale") -> None:
    """Both numbers taken in, ``THEIRS`` held back by a real import, each with an exit: without
    one the door refuses for that reason, and the test would pass on the old code."""
    with session_scope() as session:
        _a_sale(session, THEIRS) if by == "sale" else _an_open_receipt(session, THEIRS)
    _import(delivery)
    with session_scope() as session:
        exit_ = Proxy(kind="socks5", host="127.0.0.1", port=1080, health="ok")
        session.add(exit_)
        session.flush()
        for account in session.scalars(select(Account)):
            account.proxy_id = exit_.id
    assert _account(THEIRS).availability is Availability.QUARANTINED, "the premise: held back"
    assert _account(OURS).availability is Availability.UNVERIFIED


def _dials_queued() -> list[str]:
    with session_scope() as session:
        return sorted(
            str(task.payload.get("phone"))
            for task in session.scalars(select(Task).where(Task.kind.in_(DIALS)))
        )


def _bulk(action: str, **more) -> dict:
    """The bulk door as the browser reaches it: the route's own function."""
    with session_scope() as session:
        return accounts_routes.bulk(
            BulkAction(action=action, phones=[THEIRS, OURS], **more),
            session=session,
            actor="test",
            principal=None,
        )


# ------------------------------------------------------------------------- Verify now


@pytest.mark.parametrize("by", ["sale", "receipt"])
def test_verify_over_a_selection_leaves_out_a_number_a_buyer_has(delivery: Path, by: str):
    _held_back(delivery, by=by)

    answer = _bulk("verify")

    assert _dials_queued() == [OURS], "a number a buyer has was queued to be dialled"
    assert answer["changed"] == 1
    ((phone, reason),) = [(skip["phone"], skip["reason"]) for skip in answer["skipped"]]
    assert phone == THEIRS
    assert "TG-LioN" in reason and f"{SOLD_ON:%d %b %Y}" in reason, "who has it, and since when"


def test_verify_now_on_one_account_says_who_has_it(delivery: Path):
    _held_back(delivery)

    with pytest.raises(ConflictError) as refused, session_scope() as session:
        accounts_routes.verify(THEIRS, session=session, _="test")

    assert refused.value.code == "account.sold_before"
    assert "TG-LioN" in refused.value.message
    assert _dials_queued() == []


def test_it_is_still_the_buyers_once_a_fate_is_filed_on_it(delivery: Path):
    """What the 113 dead ones of 2026-12-22 are now: set aside, *dead*, the sale standing."""
    _held_back(delivery)
    with session_scope() as session:
        inventory.set_availability(
            session,
            inventory.get_account(session, THEIRS),
            Availability.QUARANTINED,
            reason="filed by hand",
            disposition=AccountDisposition.DEAD,
        )

    _bulk("verify")

    assert _dials_queued() == [OURS]


# ------------------------------------------------- the doors that give an exit, then verify


def test_a_new_exit_is_not_a_way_round_it(delivery: Path):
    _held_back(delivery)
    exit_before = _account(THEIRS).proxy_id

    for action, more in (("refresh_exit", {}), ("set_exit", {"line": "127.0.0.9:1080"})):
        _bulk(action, **more)
        assert THEIRS not in _dials_queued(), action
    with pytest.raises(ConflictError) as refused, session_scope() as session:
        accounts_routes.set_exit(
            THEIRS, ExitRequest(line="127.0.0.9:1080"), session=session, actor="test"
        )

    assert refused.value.code == "account.sold_before"
    assert THEIRS not in _dials_queued()
    assert _account(THEIRS).proxy_id == exit_before, "its exit was changed under the buyer"


@pytest.mark.parametrize("by", ["sale", "receipt"])
def test_fresh_exit_for_all_neither_counts_nor_queues_it(delivery: Path, by: str):
    """The header's button acts on a query of its own, with no door behind it."""
    _held_back(delivery, by=by)
    with session_scope() as session:
        for account in session.scalars(select(Account)):
            account.verify_result = "unreachable"

    with session_scope() as session:
        answer = accounts_routes.reproxy_unreachable(session=session, _="test")

    assert _dials_queued() == [OURS], "a number a buyer has was given an exit and dialled"
    assert answer["unreachable"] == 1, "the count is of what the button acts on"


# ----------------------------------------------------------------- what is verified as before


def _refused_by_the_buyer(session) -> None:
    session.scalar(select(Sale).where(Sale.account_phone == THEIRS)).rejected_at = utcnow()


def _released_by_hand(session) -> None:
    account = inventory.get_account(session, THEIRS)
    inventory.set_availability(session, account, Availability.SELLABLE, reason="they gave it back")


@pytest.mark.parametrize("given_back", [_refused_by_the_buyer, _released_by_hand])
def test_a_number_that_came_back_is_verified_again(delivery: Path, given_back):
    """D140: nothing on the row has to be cleared once the sale is refused, and a person's
    release is a person's word."""
    _held_back(delivery)
    with session_scope() as session:
        given_back(session)
        for account in session.scalars(select(Account)):
            account.verify_result = "unreachable"

    with session_scope() as session:
        reached = set(
            session.scalars(select(Account.phone).where(*inventory.fresh_exit_can_reach()))
        )
    answer = _bulk("verify")

    assert reached == {THEIRS, OURS}
    assert _dials_queued() == sorted([THEIRS, OURS])
    assert answer["skipped"] == []


def test_a_number_set_aside_for_another_reason_is_verified_as_before(delivery: Path):
    _held_back(delivery)
    with session_scope() as session:
        account = inventory.get_account(session, OURS)
        inventory.set_availability(
            session, account, Availability.QUARANTINED, reason="put aside by a person"
        )

    _bulk("verify")

    assert OURS in _dials_queued()


# ---------------------------------------------------- one rule, asked in Python and in SQL


def _receipt(session, **said) -> None:
    offer = _an_open_receipt(session, THEIRS)
    for name, value in said.items():
        setattr(offer, name, value)


def _receipt_with_a_refused_sale(session) -> None:
    """The buyer took it, then refused it: the sale answers for its offer, and it said no."""
    offer = _an_open_receipt(session, THEIRS)
    _a_sale(session, THEIRS, refused=True).offer_id = offer.id


@pytest.mark.parametrize(
    ("shape", "has_it"),
    [
        (lambda s: _a_sale(s, THEIRS), True),
        (lambda s: _a_sale(s, THEIRS, paid=True), True),
        (lambda s: _a_sale(s, THEIRS, refused=True), False),
        (_receipt, True),
        (lambda s: _receipt(s, verdict=None), True),
        (lambda s: _receipt(s, verdict=Verdict.REJECTED), False),
        (lambda s: _receipt(s, verdict=Verdict.DUPLICATE), False),
        (lambda s: _receipt(s, state=OfferState.ABORTED), False),
        (lambda s: _receipt(s, dry_run=True), False),
        (lambda s: _receipt(s, handover_ack_at=None), False),
        (_receipt_with_a_refused_sale, False),
        (lambda s: None, False),
    ],
    ids=[
        "a sale waiting",
        "a sale paid",
        "a sale refused",
        "a receipt",
        "a receipt with no verdict yet",
        "a receipt then rejected",
        "a receipt then duplicate",
        "an offer aborted",
        "a rehearsal",
        "never acknowledged",
        "a receipt whose sale was refused",
        "nothing",
    ],
)
def test_the_button_and_the_door_give_one_answer(delivery: Path, shape, has_it: bool):
    """The header's button asks in SQL what the door asks of ``ledger.sold_before``. Every shape a
    hand-over leaves in the books is asked of both."""
    _import(delivery)
    with session_scope() as session:
        shape(session)
        for account in session.scalars(select(Account)):
            account.verify_result = "unreachable"
            account.availability = Availability.QUARANTINED

    with session_scope() as session:
        reached = set(
            session.scalars(select(Account.phone).where(*inventory.fresh_exit_can_reach()))
        )
        try:
            inventory.refuse_a_buyers_number(inventory.get_account(session, THEIRS))
            refused = False
        except ConflictError:
            refused = True

    assert refused is has_it, "the door"
    assert (THEIRS not in reached) is has_it, "the button"
    assert OURS in reached, "the other number is nobody's"


def test_a_row_the_books_cannot_be_asked_about_is_not_let_through(delivery: Path):
    """No session, no books. Silence there would read as *nobody has it*."""
    _held_back(delivery)

    with pytest.raises(RuntimeError):
        inventory.refuse_dial(_account(THEIRS))
