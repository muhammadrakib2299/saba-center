# ruff: noqa: F811 — see the import of `db` below
"""The sell lane never admits more runs than there are connected accounts to carry them (the
review of the merge of the sell-workflow fixes, 2026-11-18, finding 8).

**D151** caps ``sell_run`` at the free accounts plus the runs already going, on the reckoning
that each run going holds an account. Two kinds do not: a run let through to be refused by name
while no account could sell, which takes the first free one itself if one connects meanwhile;
and every run while the read of who is mid-run fails, when the balancer guesses one account free.
Either way the cap passed the accounts there are, and a second run was admitted for the one
account the first would take — refused *already selling*, its confirmation spent.

Now the cap is never more than the accounts able to sell plus any still held mid-run.
"""

from __future__ import annotations

from test_two_connected_accounts_sell_two_runs_at_once import (
    FIRST,
    SECOND,
    _buyer,
    _connected,
    _going,
    _queued_run,
    db,  # noqa: F401
)

from app.server.infra.db import utcnow
from app.server.infra.models import SellerAccount
from app.server.lanes import BY_NAME
from app.server.services import balancer

SELL = BY_NAME["sell"]


def test_a_run_holding_no_account_is_counted_against_the_one_there_is(db) -> None:
    """One connected account, free; one run in flight that was given none (it was claimed while
    no account could sell). The run in flight will take that account: there is no room for a
    second."""
    with db() as session:
        _connected(session, FIRST)
        _buyer(session)
        session.commit()

        admission = balancer.admit(
            session, SELL, configured=4, running={"sell_run": 1}, promised=set()
        )

    assert not admission.room_for("sell_run", {"sell_run": 1}), (
        f"a second run was admitted for one account: cap {admission.caps.get('sell_run')}"
    )


def test_when_the_read_of_who_is_selling_fails_one_run_at_a_time(db, monkeypatch) -> None:
    with db() as session:
        sellers = _connected(session, FIRST)
        _going(session, _buyer(session), sellers[FIRST], ["5215512340001"])
        session.commit()

        def the_read_fails(_session):
            raise RuntimeError("database is locked")

        monkeypatch.setattr("app.server.services.selling.sellers_running", the_read_fails)
        admission = balancer.admit(
            session, SELL, configured=4, running={"sell_run": 1}, promised=set()
        )

    assert not admission.room_for("sell_run", {"sell_run": 1}), (
        f"a second run was admitted on a guess: cap {admission.caps.get('sell_run')}"
    )


def test_an_account_gone_into_a_cooldown_mid_run_still_counts_for_its_run(db) -> None:
    """Unchanged: the bound is the accounts that can carry a run, and one holding a run still
    carries it — the other account is free, and takes the next run."""
    with db() as session:
        sellers = _connected(session, FIRST, SECOND)
        _going(session, _buyer(session), sellers[FIRST], ["5215512340001"])
        first = session.get(SellerAccount, sellers[FIRST])
        first.cooldown_until = utcnow().replace(year=utcnow().year + 1)
        _queued_run(session, ["5215512340002"])
        session.commit()

        admission = balancer.admit(
            session, SELL, configured=4, running={"sell_run": 1}, promised=set()
        )

    assert admission.room_for("sell_run", {"sell_run": 1})
    assert not admission.room_for("sell_run", {"sell_run": 2})
