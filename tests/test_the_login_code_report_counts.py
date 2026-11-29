"""The login-code report counts the codes that arrived. It counted to one.

Found on 2026-11-12 by drawing the report for the first time (5c-3): *Stock health by country*
on the Dashboard read **17%** for a country whose six login codes had all arrived, and **11%**
for one where three of nine had.

``reporting.otp_success`` summed ``Offer.otp_received``, a Boolean. SQLAlchemy types the sum of
a Boolean as a Boolean, so the database's ``6`` came back through the column's own converter as
``True`` — and ``int(True)`` is one. Every country with at least one code arrived was reported
as *one* arrived, and its rate as ``1 / asked``: the more codes a country was asked for, the
worse it looked, which is the opposite of what the figure is for (**R3**: *a country that keeps
failing points at a broken activation route or a dead exit*). Nothing caught it because nothing
ever read the report — `GET /reports/otp` had no screen and no test.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.server.domain.states import Availability, Liveness, OfferState, RunState
from app.server.infra.db import session_scope
from app.server.infra.models import Account, Buyer, Offer, SellRun
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import api_keys, reporting

LOCAL = {"host": "127.0.0.1:8765"}

#: country → (codes asked for, codes that arrived)
ASKED = {"DE": (6, 6), "FR": (12, 12), "US": (9, 3), "BD": (4, 0)}


@pytest.fixture
def seeded() -> None:
    ensure_schema()
    with session_scope() as session:
        buyer = session.scalar(select(Buyer).order_by(Buyer.id))
        if buyer is None:
            buyer = Buyer(key="a_buyer", display_name="A Buyer", bot_handle="a_buyer_bot")
            session.add(buyer)
            session.flush()
        run = SellRun(buyer_id=buyer.id, dry_run=False, state=RunState.COMPLETED, params={})
        session.add(run)
        session.flush()
        number = 0
        for iso, (asked, arrived) in ASKED.items():
            for index in range(asked):
                number += 1
                phone = f"49155502{number:05d}"
                account = Account(
                    phone=phone,
                    vault_path=f"accounts/{phone}",
                    availability=Availability.SELLABLE,
                    liveness=Liveness.ALIVE,
                    country_iso=iso,
                )
                session.add(account)
                session.flush()
                session.add(
                    Offer(
                        run_id=run.id,
                        buyer_id=buyer.id,
                        account_id=account.id,
                        account_phone=phone,
                        dry_run=False,
                        state=OfferState.CLASSIFIED,
                        otp_attempts=1,
                        otp_received=index < arrived,
                    )
                )
        # Never asked for a code: not part of the report at all.
        session.add(
            Offer(
                run_id=run.id,
                buyer_id=buyer.id,
                account_phone="4915550299999",
                dry_run=False,
                state=OfferState.CLASSIFIED,
                otp_attempts=0,
                otp_received=False,
            )
        )


def _by_country(rows: list[dict]) -> dict[str, dict]:
    return {row["country"]: row for row in rows}


def test_every_code_that_arrived_is_counted(seeded) -> None:
    with session_scope() as session:
        report = _by_country(reporting.otp_success(session))

    for iso, (asked, arrived) in ASKED.items():
        assert report[iso]["offers"] == asked
        assert report[iso]["received"] == arrived, (
            f"{iso}: {arrived} codes arrived and the report says {report[iso]['received']}"
        )


def test_the_rate_is_arrived_over_asked(seeded) -> None:
    with session_scope() as session:
        report = _by_country(reporting.otp_success(session))

    assert report["DE"]["rate"] == 1.0, "six of six is every one of them"
    assert report["US"]["rate"] == pytest.approx(3 / 9, abs=1e-4)
    assert report["BD"]["rate"] == 0.0, "none of four is none, and is still a rate"


def test_a_country_asked_more_does_not_look_worse_for_it(seeded) -> None:
    """The old figure was ``1 / asked``: the same success, asked twice as often, read as half."""
    with session_scope() as session:
        report = _by_country(reporting.otp_success(session))

    assert report["DE"]["rate"] == report["FR"]["rate"], (
        "every code arrived in both; twelve asked is not worse than six"
    )
    assert report["DE"]["rate"] > report["US"]["rate"] > report["BD"]["rate"]


def test_the_route_says_what_the_report_says(seeded) -> None:
    with session_scope() as session:
        token = api_keys.mint(session, name="reader", scopes=[]).token
    client = TestClient(create_app(), base_url="http://127.0.0.1:8765")

    answer = client.get("/api/v1/reports/otp", headers={**LOCAL, "x-api-key": token})
    assert answer.status_code == 200, answer.text
    report = _by_country(answer.json())
    assert {iso: report[iso]["received"] for iso in ASKED} == {
        iso: arrived for iso, (_, arrived) in ASKED.items()
    }
    assert isinstance(report["DE"]["received"], int) and report["DE"]["received"] is not True
