"""Does the database still agree with itself? (§225)

Every fault this project has chased has the same shape: **two rows that disagree, and nothing
looking.** A sale the buyer had answered and the books never heard (§207). A hand sale booked
against the wrong buyer while the right buyer's offer sat beside it (§210). A *Waiting* row with
no date, invisible to the only job that releases one (§220). Nineteen dead tasks carrying a
verdict nobody had filed (§224).

Each was found by a person reading a rehearsal, days later. This is that reading, nightly.

The two rules under test here matter more than any single check: **it reports rather than
repairs**, and the one thing it acts on is *asking Telegram*, whose answer the books already
treat as authoritative (**D41**, **D69**).
"""

from __future__ import annotations

from sqlalchemy import select

from app.server.domain.states import AccountDisposition, Availability, Liveness
from app.server.infra.db import session_scope
from app.server.infra.models import Task
from app.server.services import consistency, inventory
from tests.conftest import SELL_PHONE


def _finding(report: dict, key: str) -> dict | None:
    return next((f for f in report["findings"] if f["key"] == key), None)


def _sweep() -> dict:
    with session_scope() as session:
        return consistency.sweep(session)


def _set_aside(disposition: AccountDisposition, liveness: Liveness = Liveness.ALIVE) -> None:
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        account.liveness = liveness
        inventory.set_availability(
            session, account, Availability.QUARANTINED, disposition=disposition
        )


def _verify_tasks() -> list[str]:
    with session_scope() as session:
        return [
            t.payload.get("phone")
            for t in session.scalars(select(Task).where(Task.kind == "verify_account"))
        ]


# ------------------------------------------------- the one the operator is living with


def test_a_fate_that_contradicts_the_session_is_found(selling_world) -> None:
    """11 accounts on the operator's machine read *dead* while the app's own last verification
    says the session is alive — and there is no sellable stock at all."""
    _set_aside(AccountDisposition.DEAD)

    report = _sweep()

    found = _finding(report, "fate_contradicts_liveness")
    assert found is not None
    assert found["count"] == 1 and found["phones"] == [SELL_PHONE]
    assert "Telegram" in found["fix"], "every finding names the thing that settles it"


def test_it_asks_telegram_rather_than_deciding(selling_world) -> None:
    _set_aside(AccountDisposition.DEAD)

    report = _sweep()

    assert report["queued"] == [SELL_PHONE]
    assert _verify_tasks() == [SELL_PHONE]


def test_it_reports_but_does_not_repair(selling_world) -> None:
    """The account is **not** moved here. A check that quietly rewrites rows is a check whose
    mistakes are invisible; Telegram's answer is what changes the fate, through the same path
    a verification always takes."""
    _set_aside(AccountDisposition.DEAD)

    _sweep()

    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        assert account.availability is Availability.QUARANTINED
        assert account.disposition is AccountDisposition.DEAD


def test_it_asks_once_a_day_however_often_it_runs(selling_world) -> None:
    _set_aside(AccountDisposition.DEAD)
    _sweep()

    _sweep()

    assert _verify_tasks() == [SELL_PHONE], "one question per account per day"


def test_a_fate_telegram_does_not_get_to_overrule_is_left_alone(selling_world) -> None:
    """Only `dead` and `banned` are statements about the **session**.

    A *frozen* account is one a buyer or Telegram shut, and a live session is not the buyer
    changing its mind — `inventory.SESSION_FATES` says exactly this, and the sweep reads it
    rather than keeping a second list.
    """
    _set_aside(AccountDisposition.FROZEN)

    report = _sweep()

    assert _finding(report, "fate_contradicts_liveness") is None
    assert report["queued"] == []


# ------------------------------------------------------------------ the other checks


def test_a_waiting_row_with_no_date_is_found(selling_world) -> None:
    """§220 made this unreachable through the app. The check exists because a database can be
    carried between machines, and because "unreachable" is a claim worth testing."""
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        inventory.set_availability(
            session,
            account,
            Availability.QUARANTINED,
            disposition=AccountDisposition.WAITING,
        )
        account.waiting_until = None  # what the old bulk route used to write

    report = _sweep()

    found = _finding(report, "waiting_without_a_date")
    assert found is not None and found["count"] == 1


def test_a_database_that_agrees_with_itself_reports_nothing(selling_world) -> None:
    with session_scope() as session:
        inventory.get_account(session, SELL_PHONE).last_verified_at = None

    report = _sweep()

    # The account is `sellable` and unproven, which is a real finding and the only one.
    assert [f["key"] for f in report["findings"]] == ["sellable_but_unproven"]
    assert report["queued"] == []


def test_the_money_checks_lead(selling_world) -> None:
    """A sold account naming no offer is a ledger fault, and the report says so."""
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        account.availability = Availability.SOLD
        account.sold_offer_id = None

    report = _sweep()

    found = _finding(report, "sold_without_offer")
    assert found is not None and found["money"] is True
