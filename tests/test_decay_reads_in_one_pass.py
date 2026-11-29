# ruff: noqa: F811 — see the import of `env` below
"""How fast stock rots, read in one pass (`docs/TODO.md`, the whole-project read, finding 6).

``reporting.decay()`` loaded every ``VERIFIED`` event in its window as an object and then asked
for each one's account with its own ``session.get`` — with the verify sweep twice a day over four
figures of stock, tens of thousands of rows in memory and a query per event. It is reachable only
from ``/ops/decay`` today, and that is the reason to fix it now: the shelf-life work the backlog
describes would read the same table in anger.

The answer is pinned whole, then the number of statements is counted: it must not grow with the
events it reads.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import event
from test_run_offers_end_to_end import env  # noqa: F401 — the scratch database, reused

from app.server.domain.states import AccountEventKind, Availability, Liveness
from app.server.infra.db import utcnow
from app.server.infra.models import Account, AccountEvent
from app.server.services import reporting


def _account(session, phone: str, iso: str | None) -> Account:
    account = Account(
        phone=phone,
        country_iso=iso,
        availability=Availability.SELLABLE,
        liveness=Liveness.ALIVE,
        vault_path=f"/vault/{phone}",
    )
    session.add(account)
    session.flush()
    return account


def _verified(session, account: Account, *, died: bool, days_ago: float = 1) -> None:
    session.add(
        AccountEvent(
            account_id=account.id,
            kind=AccountEventKind.VERIFIED,
            at=utcnow() - timedelta(days=days_ago),
            from_state=Availability.SELLABLE.value,
            to_state=(Availability.QUARANTINED if died else Availability.SELLABLE).value,
        )
    )


def _seed(env, *, per_account: int = 1) -> None:
    with env["sf"]() as session:
        mx1, mx2 = _account(session, "521000000001", "mx"), _account(session, "521000000002", "mx")
        ve = _account(session, "581000000001", "ve")
        nowhere = _account(session, "999000000001", None)
        for _ in range(per_account):
            _verified(session, mx1, died=True)
            _verified(session, mx2, died=False)
            _verified(session, ve, died=False)
            _verified(session, nowhere, died=True)  # counted in the totals, in no country
        _verified(session, ve, died=True, days_ago=45)  # outside the window
        session.add(  # not a verification at all
            AccountEvent(account_id=mx1.id, kind=AccountEventKind.IMPORTED, to_state="sellable")
        )
        session.commit()


def test_the_answer_is_whole_and_unchanged(env):
    _seed(env)
    with env["sf"]() as session:
        answer = reporting.decay(session, days=30)

    assert answer == {
        "window_days": 30,
        "checks": 4,
        "deaths": 2,
        "death_rate": 0.5,
        "by_country": [
            {"country": "mx", "checks": 2, "deaths": 1, "death_rate": 0.5},
            {"country": "ve", "checks": 1, "deaths": 0, "death_rate": 0.0},
        ],
        "note": "A baseline needs a few sweeps before this means anything.",
    }


def test_the_reads_do_not_grow_with_the_events(env):
    statements: list[str] = []

    def count(_conn, _cursor, statement, *_args):
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement)

    engine = env["sf"].kw["bind"]
    for per_account in (1, 25):
        statements.clear()
        with env["sf"]() as session:
            session.query(AccountEvent).delete()
            session.query(Account).delete()
            session.commit()
        _seed(env, per_account=per_account)
        event.listen(engine, "before_cursor_execute", count)
        try:
            with env["sf"]() as session:
                answer = reporting.decay(session, days=30)
        finally:
            event.remove(engine, "before_cursor_execute", count)
        assert answer["checks"] == 4 * per_account
        assert len(statements) <= 2, f"{len(statements)} reads for {answer['checks']} events"
