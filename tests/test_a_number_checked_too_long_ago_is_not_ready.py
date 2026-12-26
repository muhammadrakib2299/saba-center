"""A number whose last check is too old is not *ready*: every run skips it (``todo.md`` §53, 3).

*Last verified* over seven days ago (the setting *Re-check accounts older than*), a number was green
on Inventory and counted in *Ready to sell now*, and a run answered *last verified over 7 days ago*
for it and went on to the next (``selling.stop_for``). Nothing verifies by itself (**D175**), so it
stayed like that until somebody guessed. Two answers to one question is what the readiness checks
were written to end.

And the side panel of a number that is held, sold or in a run called it *ready*, with a best price
(§53, 4): it never asked whether the number is for sale.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.server.api.routes.accounts import account_readiness
from app.server.domain.states import Availability, Capacity, Liveness
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, Buyer, BuyerCountryPrice, Proxy
from app.server.services import app_settings, inventory, readiness, selling

PHONE = "15550000001"


@pytest.fixture
def session():
    from app.server.schema import ensure_schema

    ensure_schema()
    app_settings.reset_cache()
    with session_scope() as opened:
        # With a script: a run passes over every number for a buyer that has none.
        buyer = Buyer(
            key="lion",
            display_name="Lion",
            bot_handle="@lion_bot",
            active=True,
            dialogue=[{"step": "submit_account"}],
        )
        exit_ = Proxy(kind="socks5", host="127.0.0.1", port=20000, health="ok")
        opened.add_all([buyer, exit_])
        opened.flush()
        opened.add(
            BuyerCountryPrice(
                buyer_id=buyer.id,
                country_iso="us",
                price_cents=90,
                observed_at=utcnow(),
                capacity=Capacity.OPEN,
            )
        )
        opened.add(
            Account(
                phone=PHONE,
                vault_path=f"vault/{PHONE}",
                availability=Availability.SELLABLE,
                liveness=Liveness.ALIVE,
                verify_result="alive",
                last_verified_at=utcnow(),
                api_id=6,
                api_hash_enc=b"hash",
                proxy_id=exit_.id,
                country_iso="us",
                other_sessions=0,
            )
        )
        opened.flush()
        yield opened
    app_settings.reset_cache()


def _account(session) -> Account:
    return session.scalar(select(Account).where(Account.phone == PHONE))


def _what_a_run_says(session, account: Account) -> str | None:
    buyer = session.scalar(select(Buyer))
    known = selling.known_for(session, buyer, [account], dry_run=False, retry_tried=False)
    stop = selling.stop_for(account, buyer, known, dry_run=False, retry_tried=False)
    return stop.kind if stop else None


@pytest.mark.parametrize("age", [timedelta(days=6, hours=23), timedelta(days=7, hours=1), None])
def test_the_page_and_the_run_give_one_answer(session, age):
    account = _account(session)
    account.last_verified_at = None if age is None else utcnow() - age
    session.flush()

    ready, blocker = readiness.evaluate(session, [account])[account.id]
    stopped = _what_a_run_says(session, account)
    assert ready is (stopped is None), (blocker, stopped)
    assert blocker == (None if ready else "stale")


def test_it_says_what_to_do_and_follows_the_setting(session):
    account = _account(session)
    account.last_verified_at = utcnow() - timedelta(days=9)
    session.flush()
    blocker = readiness.for_account(session, account).blocker
    assert blocker.detail == "last verified over 7 days ago — verify it again"

    app_settings.set_value(session, "verification_stale_days", 14)
    session.commit()
    app_settings.reset_cache()
    assert readiness.for_account(session, account).ready


def test_a_number_that_does_not_sign_in_is_told_that_and_not_its_age(session):
    account = _account(session)
    account.liveness, account.last_verified_at = Liveness.DEAD, utcnow() - timedelta(days=30)
    session.flush()
    report = readiness.for_account(session, account)
    assert report.blocker.key == "alive"
    assert "stale" not in {check.key for check in report.checks}


def test_the_filters_and_their_counts_agree_with_the_row(session):
    account = _account(session)
    account.last_verified_at = utcnow() - timedelta(days=9)
    session.flush()
    listed = {
        "ready": inventory.AccountFilter(ready=True),
        "stale": inventory.AccountFilter(blocker=("stale",)),
    }
    found = {
        name: [a.phone for a in inventory.list_accounts(session, flt)[0]]
        for name, flt in listed.items()
    }
    assert found == {"ready": [], "stale": [PHONE]}
    menu = inventory.facets(session, inventory.AccountFilter())["blockers"]
    assert [(item["value"], item["count"]) for item in menu] == [("stale", 1)]
    assert menu[0]["label"] == "Checked too long ago"


@pytest.mark.parametrize(
    "state",
    [
        Availability.HELD,
        Availability.SOLD,
        Availability.OFFERED,
        Availability.QUARANTINED,
        Availability.LOCKED_2FA,
    ],
)
def test_the_panel_of_a_number_that_is_not_for_sale_does_not_say_ready(session, state):
    account = _account(session)
    account.availability = state
    session.flush()
    answer = account_readiness(PHONE, session=session, _="operator")
    assert answer.ready is False and answer.blocker == "for_sale"
    assert answer.checks[0].key == "for_sale" and answer.checks[0].detail
    assert answer.best_buyer is None and answer.best_price_cents is None


def test_the_panel_of_a_number_for_sale_is_as_it_was(session):
    answer = account_readiness(PHONE, session=session, _="operator")
    assert answer.ready is True and answer.best_price_cents == 90
    assert "for_sale" not in {check.key for check in answer.checks}
