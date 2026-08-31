"""The hand-sale panel tells the operator what the row already knew, before step 1.

The ritual is: copy the number → paste it to the buyer → get the login code → record. Only
the third step touches Telegram, so an account with a dead exit let the operator hand a
number over and *then* fail — which is what happened on the desktop on 2026-08-31, where
step 2 answered "Could not connect as …: Connection to Telegram failed 5 time(s)" with the
number already sent.

It is a warning and never a blocker: recording a sale does not dial, and a sale agreed out
of band is still a sale worth booking.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from app.server.domain.states import Availability
from app.server.infra.db import session_scope
from app.server.infra.models import Account, Proxy
from app.server.services import buyers as buyers_service
from app.server.services import manual_sales
from app.server.services.importing import Importer
from tests.conftest import make_pair

PHONE = "2385912118"
BUYER = "tglion"


@pytest.fixture()
def imported(data_dir: Path, tmp_path: Path):
    source = tmp_path / "delivery"
    make_pair(source, PHONE)
    Importer().run(source, verify_after=False, check_proxies=False)
    with session_scope() as session:
        buyers_service.seed_buyers(session)
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account is not None
        account.availability = Availability.SELLABLE


def _exit_health(health: str, detail: str = "") -> None:
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        proxy = session.get(Proxy, account.proxy_id)
        assert proxy is not None
        proxy.health = health
        proxy.last_detail = detail


def _preview() -> dict:
    with session_scope() as session:
        return manual_sales.preview(session, PHONE, BUYER, sign_out=False)


def test_a_dead_exit_is_on_screen_before_the_number_is_copied(imported) -> None:
    _exit_health("dead", "the exit rejected the credentials: SOCKS5 authentication failed")

    shown = _preview()

    assert shown["ready"] is False
    assert shown["readiness_blocker"] == "exit"
    failed = {check["key"]: check for check in shown["readiness_checks"] if not check["ok"]}
    assert "exit" in failed
    assert "rejected the credentials" in failed["exit"]["detail"]


def test_it_is_a_warning_and_not_a_blocker(imported) -> None:
    """Recording never dials. Refusing to record a sale the operator actually made would
    put the books further from the truth, not closer."""
    _exit_health("dead", "gone")

    shown = _preview()

    assert shown["ready"] is False
    assert shown["blockers"] == [], "nothing stops the sale being recorded"


def test_a_working_exit_says_nothing(imported) -> None:
    _exit_health("ok")

    shown = _preview()

    exits = [check for check in shown["readiness_checks"] if check["key"] == "exit"]
    assert exits and exits[0]["ok"] is True
    # Not necessarily ready — there is no live price in these fixtures — but the exit is
    # no longer the thing standing in the way.
    assert shown["readiness_blocker"] != "exit"


def test_the_checks_carry_no_credential(imported) -> None:
    """I7: the exit's host and port may be shown, its credentials never."""
    _exit_health("dead", "the exit rejected the credentials: SOCKS5 authentication failed")

    shown = _preview()

    blob = " ".join(check["detail"] for check in shown["readiness_checks"])
    assert "password" not in blob.lower()
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        proxy = session.get(Proxy, account.proxy_id)
        assert proxy.username is None or proxy.username not in blob


def test_a_sold_account_is_still_refused_outright(imported) -> None:
    """The readiness warning is new; the hard blockers it sits beside are unchanged."""
    with session_scope() as session:
        session.scalar(
            select(Account).where(Account.phone == PHONE)
        ).availability = Availability.SOLD

    shown = _preview()

    assert shown["blockers"] == ["This account is already sold."]
