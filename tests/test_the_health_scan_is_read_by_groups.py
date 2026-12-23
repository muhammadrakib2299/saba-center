"""The health scan's progress is read by groups, whatever the size of the import (D264).

``GET /imports/{id}/scan`` is asked every second and a half while a scan runs. It built every
account of the import, named every one of them in two questions about the queue, fetched every
exit by itself and then walked the accounts once per exit. For one import of 40,000 pairs
with an exit each that is 40,000 questions, 1.6 billion comparisons and an answer of 40,000
rows — per poll — and past 32,766 accounts the questions that name them are refused.

Three things are held here: the numbers are the ones the per-account reading gave (that
reading is kept below as the reference, on a drawn import that takes every branch of it);
the work does not grow with the import; and the exits come back by endpoint, as the page
draws them, not one row per credential.
"""

from __future__ import annotations

import random
from collections import Counter
from datetime import timedelta

import pytest
from sqlalchemy import select

# The rig, reused — imported as the top-level module pytest loads it as, never via `tests.…`.
from test_a_large_inventory_is_counted_by_groups import (
    Questions,
    _schema,  # noqa: F401 — the fixture
    a_database_that_takes_few_names,
    buyers_and_prices,
)

from app.server.domain.states import (
    AccountDisposition,
    Availability,
    ImportItemOutcome,
    Liveness,
    TaskState,
)
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, ImportItem, ImportRun, Proxy, Sale, Task
from app.server.services import importing, inventory, ledger, readiness


def an_import(session, count: int, *, seed: int = 11, lion: int | None = None) -> int:
    """One finished import of ``count`` accounts in every state a scan can find them in."""
    dice = random.Random(seed)
    now = utcnow()
    run = ImportRun(source_path=f"C:/deliveries/{seed}", finished_at=now, verify_after=True)
    session.add(run)
    session.flush()
    for index in range(count):
        phone = f"1666{seed:02d}{index:06d}"
        health = dice.choice(["ok", "ok", "ok", "dead", "unknown"])
        proxy = Proxy(
            kind="socks5",
            host=dice.choice(["gate.one.example", "gate.two.example"]),
            port=1000,
            username=f"user-{seed}-{index}",
            credential_fingerprint=f"{seed}-{index}",
            health=health,
            last_code="auth_failed" if health == "dead" else None,
            last_detail="the provider refused the password" if health == "dead" else None,
        )
        session.add(proxy)
        session.flush()
        place = dice.choice(
            ["alive"] * 5
            + ["dead", "banned", "queued", "running", "retrying", "unreachable"]
            + ["locked", "reset", "stopped", "died", "never", "held", "again"]
        )
        fields: dict = {"availability": Availability.UNVERIFIED, "liveness": Liveness.UNKNOWN}
        tasks: list[tuple[str, TaskState, str | None]] = []
        if place == "alive":
            fields = {
                "availability": Availability.SELLABLE,
                "liveness": Liveness.ALIVE,
                "verify_result": "alive",
            }
            tasks = [("verify_account", TaskState.DONE, None)]
        elif place in ("dead", "banned"):
            fields = {
                "availability": Availability.QUARANTINED,
                "liveness": Liveness.DEAD if place == "dead" else Liveness.BANNED,
                "verify_result": place,
                "disposition": AccountDisposition(place),
            }
            tasks = [("verify_account", TaskState.DONE, None)]
        elif place == "queued":
            tasks = [("verify_account", TaskState.PENDING, None)]
        elif place == "running":
            tasks = [("verify_account", TaskState.LEASED, None)]
        elif place == "retrying":
            fields["verify_result"] = "unreachable"
            tasks = [
                ("verify_account", TaskState.DONE, None),
                ("reproxy_and_verify", dice.choice([TaskState.PENDING, TaskState.LEASED]), None),
            ]
        elif place == "unreachable":
            fields["verify_result"] = "unreachable"
            tasks = [
                ("verify_account", TaskState.DONE, None),
                ("reproxy_and_verify", TaskState.DONE, None),
            ]
        elif place == "locked":  # in 2FA Waiting since the import, never dialled
            fields["availability"] = Availability.LOCKED_2FA
            fields["twofa_present"] = True
        elif place == "reset":  # verified alive, then set aside for its seven-day reset
            fields = {
                "availability": Availability.QUARANTINED,
                "liveness": Liveness.ALIVE,
                "verify_result": "alive",
                "waiting_kind": "twofa_reset",
                "disposition": AccountDisposition.WAITING,
            }
            tasks = [("verify_account", TaskState.DONE, None)]
        elif place == "stopped":
            tasks = [("verify_account", TaskState.DEAD, importing.STOPPED_BY_OPERATOR)]
        elif place == "died":
            tasks = [("verify_account", TaskState.DEAD, "three attempts failed")]
        elif place == "held":  # a buyer has the number: set aside and never dialled (D140)
            fields["availability"] = Availability.QUARANTINED
        elif place == "again":  # *Scan again*: yesterday's verdict, and a new dial queued
            fields = {
                "availability": Availability.SELLABLE,
                "liveness": Liveness.ALIVE,
                "verify_result": "alive",
            }
            tasks = [
                ("verify_account", TaskState.DONE, None),
                ("verify_account", TaskState.PENDING, None),
            ]
        account = Account(
            phone=phone,
            vault_path=f"vault/{phone}",
            import_id=run.id,
            proxy_id=proxy.id,
            api_id=6,
            api_hash_enc=b"hash",
            country_iso=dice.choice(["us", "de", "mx"]),
            twofa_wall=dice.random() < 0.1,
            deleted_at=now if dice.random() < 0.03 else None,
            **fields,
        )
        session.add(account)
        session.flush()
        for kind, state, error in tasks:
            session.add(Task(kind=kind, account_id=account.id, state=state, last_error=error))
        if place == "held" and lion is not None and dice.random() < 0.7:
            session.add(
                Sale(
                    buyer_id=lion,
                    account_phone=phone,
                    price_cents=90,
                    sold_at=now - timedelta(days=2),
                )
            )
        session.add(
            ImportItem(
                import_id=run.id,
                phone=phone,
                outcome=dice.choice(
                    [ImportItemOutcome.IMPORTED] * 6
                    + [ImportItemOutcome.DUPLICATE, ImportItemOutcome.QUARANTINED]
                ),
            )
        )
    session.flush()
    return run.id


def _by_accounts(session, import_id: int) -> dict:
    """The scan as it was read before D264: each account by itself. The reference."""
    accounts = list(
        session.scalars(
            select(Account).where(Account.import_id == import_id, Account.deleted_at.is_(None))
        )
    )
    newest: dict[int, Task] = {}
    retrying: set[int] = set()
    for account in accounts:
        for task in session.scalars(
            select(Task).where(Task.account_id == account.id).order_by(Task.id)
        ):
            if task.kind == "verify_account":
                newest[account.id] = task
            elif task.kind == "reproxy_and_verify" and task.state in (
                TaskState.PENDING,
                TaskState.LEASED,
            ):
                retrying.add(account.id)
    aside = [a.phone for a in accounts if a.availability is Availability.QUARANTINED]
    held = set(ledger.sold_before(session, aside)) if aside else set()
    outcomes: Counter[str] = Counter()
    checked = pending = 0
    for account in accounts:
        task = newest.get(account.id)
        if account.phone in held and task is None:
            checked += 1
            outcomes["sold_before"] += 1
        elif account.id in retrying:
            pending += 1
            outcomes["retrying"] += 1
        elif task is not None and task.state in (TaskState.PENDING, TaskState.LEASED):
            pending += 1
            outcomes["pending"] += 1
        elif account.verify_result:
            checked += 1
            outcomes[importing._scan_bucket(account)] += 1
        elif importing._scan_bucket(account) == "needs_2fa":
            checked += 1
            outcomes["needs_2fa"] += 1
        elif (
            task is not None
            and task.state is TaskState.DEAD
            and task.last_error == importing.STOPPED_BY_OPERATOR
        ):
            outcomes["stopped"] += 1
        else:
            outcomes["pending"] += 1
    rejected = sum(1 for a in accounts if a.disposition in inventory.SESSION_FATES)
    summary = readiness.summarise(session, accounts)
    return {
        "total": len(accounts),
        "checked": checked,
        "pending": pending,
        "retrying": len(retrying),
        "admitted": len(accounts) - rejected,
        "rejected": rejected,
        "sellable": sum(1 for a in accounts if a.availability is Availability.SELLABLE),
        "outcomes": dict(outcomes),
        "twofa_wall": sum(1 for a in accounts if a.twofa_wall),
        "stopped": outcomes.get("stopped", 0),
        "availability": dict(Counter(a.availability.value for a in accounts)),
        "readiness": {
            "total": summary.total,
            "ready": summary.ready,
            "in_flight": summary.in_flight,
            "set_aside": summary.set_aside,
            "blockers": summary.blockers,
            "revenue_cents": summary.revenue_cents,
        },
        "done": pending == 0,
    }


@pytest.mark.parametrize("seed", [11, 12, 13])
def test_the_scan_says_what_each_account_by_itself_says(seed):
    with session_scope() as session:
        lion, _get = buyers_and_prices(session)
        other = an_import(session, 40, seed=seed + 50, lion=lion)  # somebody else's accounts
        import_id = an_import(session, 500, seed=seed, lion=lion)
        assert other != import_id

    with session_scope() as session:
        expected = _by_accounts(session, import_id)
        scan = importing.scan_status(session, import_id)
        duplicates = session.scalar(
            select(ImportItem.id)
            .where(
                ImportItem.import_id == import_id,
                ImportItem.outcome == ImportItemOutcome.DUPLICATE,
            )
            .limit(1)
        )

    assert {key: scan[key] for key in expected} == expected
    assert scan["verification_skipped"] is False
    assert scan["duplicates"] > 0 and duplicates and scan["quarantined"] > 0
    # The drawn import reaches every branch of the reading, or it tests less than it says.
    assert set(expected["outcomes"]) >= {
        "alive",
        "dead",
        "banned",
        "pending",
        "retrying",
        "unreachable",
        "needs_2fa",
        "stopped",
        "sold_before",
    }


def test_the_scan_asks_no_more_of_a_larger_import():
    with session_scope() as session:
        small = an_import(session, 60, seed=21)
        large = an_import(session, 600, seed=22)

    with session_scope() as session, Questions() as few:
        importing.scan_status(session, small)
    with session_scope() as session, Questions() as many:
        importing.scan_status(session, large)

    # One question for each exit made this 60 and then 600.
    assert many.count <= few.count + 6, (few.count, many.count)
    assert many.count < 60, many.count


def test_an_import_of_more_accounts_than_one_question_can_name_is_still_read():
    with session_scope() as session:
        import_id = an_import(session, 1100, seed=31)

    with a_database_that_takes_few_names(999), session_scope() as session:
        scan = importing.scan_status(session, import_id)
        stopped = importing.stop_scan(session, import_id, actor="test")

    assert scan["total"] > 999
    assert stopped["stopped"] > 0


def test_the_exits_come_back_by_endpoint_not_by_credential():
    with session_scope() as session:
        import_id = an_import(session, 400, seed=41)

    with session_scope() as session:
        scan = importing.scan_status(session, import_id)
        accounts = list(
            session.scalars(
                select(Account).where(Account.import_id == import_id, Account.deleted_at.is_(None))
            )
        )
        proxies = {p.id: p for p in session.scalars(select(Proxy))}

    rows = scan["proxies"]
    # 400 credentials on two endpoints, in three healths: a handful of rows, as the page
    # draws them — it was one row per credential, 40,000 of them for the owner's import.
    assert len(rows) <= 6, len(rows)
    assert sum(row["accounts"] for row in rows) == len(accounts)
    assert sum(row["credentials"] for row in rows) == len({a.proxy_id for a in accounts})
    for row in rows:
        mine = [
            a
            for a in accounts
            if (proxies[a.proxy_id].host, proxies[a.proxy_id].health)
            == (row["host"], row["health"])
        ]
        assert row["accounts"] == len(mine)
        assert row["countries"] == sorted({a.country_iso for a in mine if a.country_iso})
        assert row["code"] == ("auth_failed" if row["health"] == "dead" else None)


def test_the_scan_asks_each_account_for_its_own_tasks():
    """Not the queue for each account: 68 s a poll with 40,000 proofs waiting (D264).

    *The newest proof of this account* was answered by walking every proof there is, newest
    first, until one of the account's turned up, once for each account of the import. Nothing
    counted here shows that; the plan does.
    """
    from sqlalchemy import event

    from app.server.infra.db import get_engine

    with session_scope() as session:
        import_id = an_import(session, 60)
    asked: list[tuple] = []

    def note(_connection, _cursor, statement, parameters, _context, _many) -> None:
        if "FROM tasks" in statement:
            asked.append((statement, parameters))

    event.listen(get_engine(), "before_cursor_execute", note)
    try:
        with session_scope() as session:
            importing.scan_status(session, import_id)
    finally:
        event.remove(get_engine(), "before_cursor_execute", note)

    assert asked, "the premise: the scan reads the queue"
    with get_engine().connect() as connection:
        for statement, parameters in asked:
            plan = [
                str(row[-1])
                for row in connection.exec_driver_sql(
                    f"EXPLAIN QUERY PLAN {statement}", parameters
                ).all()
            ]
            on_tasks = [line for line in plan if " tasks " in f"{line} "]
            assert on_tasks, plan
            for line in on_tasks:
                assert "SEARCH tasks USING" in line, plan  # never the whole queue
                if "accounts" in statement:
                    # A question about the accounts' own tasks begins at the account.
                    assert "(account_id=?" in line, plan
