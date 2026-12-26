"""The health scan of a large import is queued at once, and stopped at once (D264).

When the copy of an import ends, a proof of sign-in is queued for each account it brought.
That was two questions for each account — is one waiting already, then the new task — inside
one transaction: 4 to 6 seconds for 3,334 accounts on the measurement, so about a minute for
one folder of 40,000, with the database's one write lock held throughout and every other
write failing after fifteen seconds of waiting. *Stop importing* took each waiting proof out
of the queue one row at a time, the same way.

Held here: what is queued is what each account calls for, by the same rules as one at a time;
the questions do not grow with the import; the exits are checked in parts; and a stop is one
change, however many proofs are waiting.
"""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from sqlalchemy import func, select

# The rig, reused — imported as the top-level module pytest loads it as, never via `tests.…`.
from test_a_large_inventory_is_counted_by_groups import (
    Questions,
    _schema,  # noqa: F401 — the fixture
    a_database_that_takes_few_names,
    buyers_and_prices,
)
from test_the_inventory_page_reads_its_own_page import Built

from app.server import worker
from app.server.domain.states import Availability, Liveness, TaskState
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, AuditEvent, ImportRun, Proxy, Sale, Task
from app.server.services import importing, proxies


def a_fresh_import(count: int, *, lion: int | None = None, start: int = 0) -> int:
    """An import whose copy has just ended: ``count`` accounts, none of them asked yet."""
    now = utcnow()
    with session_scope() as session:
        run = ImportRun(source_path=f"C:/deliveries/{start}", finished_at=now, verify_after=True)
        session.add(run)
        session.flush()
        for index in range(start, start + count):
            phone = f"1444{index:07d}"
            proxy = Proxy(
                kind="socks5",
                host="gate.one.example",
                port=1000,
                username=f"user-{index}",
                credential_fingerprint=f"print-{index}",
            )
            session.add(proxy)
            session.flush()
            facts: dict = {"availability": Availability.UNVERIFIED, "api_id": 6}
            if index % 11 == 3:
                facts["api_id"] = None  # nothing can dial it
            elif index % 11 == 4:
                facts["api_id"] = 0
            elif index % 11 == 5:
                facts["api_hash_enc"] = None
            elif index % 11 == 6:  # in 2FA Waiting, and nobody here holds its password
                facts["availability"] = Availability.LOCKED_2FA
            elif index % 11 == 7:  # in 2FA Waiting with its password: it is dialled
                facts["availability"] = Availability.LOCKED_2FA
                facts["twofa_password_enc"] = b"sealed"
            elif index % 11 == 8:  # a buyer has it: set aside and never dialled (D140)
                facts["availability"] = Availability.QUARANTINED
                if lion is not None:
                    session.add(
                        Sale(
                            buyer_id=lion,
                            account_phone=phone,
                            price_cents=90,
                            sold_at=now - timedelta(days=2),
                        )
                    )
            elif index % 11 == 9:  # sold from here: not this scan's to ask
                facts["availability"] = Availability.SOLD
            elif index % 11 == 10:
                facts["deleted_at"] = now
            session.add(
                Account(
                    phone=phone,
                    vault_path=f"vault/{phone}",
                    import_id=run.id,
                    proxy_id=proxy.id if index % 5 else None,
                    liveness=Liveness.UNKNOWN,
                    **{"api_hash_enc": b"hash", **facts},
                )
            )
        return run.id


def _called_for(session, import_id: int) -> dict[str, int]:
    """Each account by the rules, one at a time: the phones that get a proof, and their ids."""
    from app.server.services import ledger

    out: dict[str, int] = {}
    for account in session.scalars(
        select(Account).where(
            Account.import_id == import_id,
            Account.deleted_at.is_(None),
            Account.availability != Availability.SOLD,
        )
    ):
        if not account.dialable:
            continue
        if account.availability is Availability.QUARANTINED and ledger.sold_before(
            session, [account.phone]
        ):
            continue
        if account.availability is Availability.LOCKED_2FA and account.twofa_password_enc is None:
            continue
        out[account.phone] = account.id
    return out


def _proofs(session, import_id: int) -> list[Task]:
    return [
        task
        for task in session.scalars(select(Task).where(Task.kind == "verify_account"))
        if (task.payload or {}).get("import_id") == import_id
    ]


def test_what_is_queued_is_what_each_account_calls_for():
    with session_scope() as session:
        lion, _get = buyers_and_prices(session)
    import_id = a_fresh_import(220, lion=lion)
    before = utcnow()

    with session_scope() as session:
        expected = _called_for(session, import_id)
        said = importing.schedule_scan(session, import_id)

    with session_scope() as session:
        proofs = _proofs(session, import_id)
        assert {task.payload["phone"]: task.account_id for task in proofs} == expected
        assert len(proofs) == len(expected) == said["verify_queued"]
        for task in proofs:
            phone = task.payload["phone"]
            assert task.payload == {
                "phone": phone,
                "import_id": import_id,
                "scan_conversations": False,
                "retry_unreachable": True,
            }
            assert task.idempotency_key == f"verify:import:{import_id}:{phone}"
            assert task.state is TaskState.PENDING
            assert (task.attempts, task.max_attempts) == (0, 3)
            assert before - timedelta(seconds=5) <= task.next_run_at <= utcnow()
            assert task.created_at is not None and task.updated_at is not None
        assert said["undialable"] == 3 * 20  # three in every eleven, of what is not sold or gone
        assert said["twofa_waiting"] == 20
        assert said["held_back"] == 20


def test_a_large_import_is_queued_with_a_few_questions():
    small = a_fresh_import(150)
    large = a_fresh_import(900, start=1000)

    asked = []
    for import_id in (small, large):
        with session_scope() as session, Questions() as questions:
            importing.schedule_scan(session, import_id)
        asked.append(questions.count)

    # Two questions for each account it was: 300 and 1,800.
    assert asked[1] <= asked[0] + 12, asked
    assert asked[1] < 60, asked


def test_a_scan_queued_twice_waits_once():
    import_id = a_fresh_import(120)
    with session_scope() as session:
        first = importing.schedule_scan(session, import_id)
    with session_scope() as session:
        again = importing.schedule_scan(session, import_id)
        proofs = _proofs(session, import_id)

    assert again["verify_queued"] == first["verify_queued"] == len(proofs)
    assert len({task.idempotency_key for task in proofs}) == len(proofs)


def test_a_proof_that_is_over_steps_aside_for_the_next_one():
    import_id = a_fresh_import(120)
    with session_scope() as session:
        importing.schedule_scan(session, import_id)
        proofs = sorted(_proofs(session, import_id), key=lambda task: task.id)
        first = len(proofs)
        over = proofs[::2]
        for task in over:
            task.state = TaskState.DONE
        keys = {task.id: task.idempotency_key for task in over}

    with session_scope() as session:
        importing.schedule_scan(session, import_id)  # the import task, run again

    with session_scope() as session:
        proofs = _proofs(session, import_id)
        waiting = [task for task in proofs if task.state is TaskState.PENDING]
        # Every account has one proof waiting again, under the key of the first scan…
        assert len(proofs) == first + len(keys)
        assert len(waiting) == first
        assert len({task.payload["phone"] for task in waiting}) == first
        assert all(task.idempotency_key.startswith("verify:import:") for task in waiting)
        assert all("#" not in task.idempotency_key for task in waiting)
        # …and each finished one is still found by what it was (`worker._retired_key`).
        for task in proofs:
            if task.id in keys:
                assert task.idempotency_key == f"{keys[task.id]}#{task.id}"


def test_scan_again_queues_a_new_proof_once_the_first_has_run():
    """While the first still waits it is the same question, and is not asked twice (**D269**)."""
    import_id = a_fresh_import(60)
    with session_scope() as session:
        first = importing.schedule_scan(session, import_id)
    with session_scope() as session:
        waiting = importing.schedule_scan(session, import_id, rerun=True)
        assert (waiting["verify_queued"], waiting["already_queued"]) == (0, first["verify_queued"])
        for task in _proofs(session, import_id):
            task.state = TaskState.DONE
    with session_scope() as session:
        again = importing.schedule_scan(session, import_id, rerun=True)
        proofs = _proofs(session, import_id)

    assert again["verify_queued"] == first["verify_queued"]
    assert len(proofs) == 2 * first["verify_queued"]
    assert sum(1 for task in proofs if task.idempotency_key is None) == first["verify_queued"]


def test_more_accounts_than_one_question_can_name_are_queued_and_stopped():
    import_id = a_fresh_import(2400)
    with a_database_that_takes_few_names(999), session_scope() as session:
        said = importing.schedule_scan(session, import_id)
        again = importing.schedule_scan(session, import_id)
        stopped = importing.stop_scan(session, import_id, actor="test")

    assert said["verify_queued"] == again["verify_queued"] > 999
    assert stopped["stopped"] == said["verify_queued"]


def test_the_exits_are_checked_in_parts_and_the_record_stays_short():
    import_id = a_fresh_import(1400)
    with session_scope() as session:
        its_exits = set(
            session.scalars(
                select(Account.proxy_id).where(
                    Account.import_id == import_id,
                    Account.deleted_at.is_(None),
                    Account.availability != Availability.SOLD,
                    Account.proxy_id.is_not(None),
                )
            )
        )
        said = importing.schedule_scan(session, import_id)

    with session_scope() as session:
        checks = list(session.scalars(select(Task).where(Task.kind == "check_proxies")))
        named = [exit_id for task in checks for exit_id in task.payload["proxy_ids"]]
        assert set(named) == its_exits and len(named) == len(its_exits) > 800
        assert all(len(task.payload["proxy_ids"]) <= importing.EXITS_A_CHECK for task in checks)
        assert all(task.payload["import_id"] == import_id for task in checks)
        assert said["proxy_check"] == len(checks) > 1
        record = session.scalars(
            select(AuditEvent).where(AuditEvent.action == "import.scan_scheduled")
        ).one()
        assert record.after["exits"] == len(its_exits)
        assert len(json.dumps(record.after)) < 600, record.after

        stopped = importing.stop_scan(session, import_id, actor="test")
        assert stopped["exit_checks"] == len(checks)


def test_a_stop_is_one_change_however_many_proofs_are_waiting():
    import_id = a_fresh_import(700)
    with session_scope() as session:
        said = importing.schedule_scan(session, import_id)
        running = _proofs(session, import_id)[:3]
        for task in running:
            task.state = TaskState.LEASED
            task.lease_owner = "w1"
            task.lease_until = utcnow() + timedelta(minutes=4)

    with session_scope() as session, Questions() as questions, Built(Task) as built:
        stopped = importing.stop_scan(session, import_id, actor="test")

    assert stopped["finishing"] == 3
    assert stopped["stopped"] == said["verify_queued"] - 3
    assert questions.count < 25, questions.count
    assert built.count < 20, built.count  # each waiting proof was built to be changed by itself
    with session_scope() as session:
        proofs = _proofs(session, import_id)
        gone = [task for task in proofs if task.state is TaskState.DEAD]
        assert len(gone) == stopped["stopped"]
        for task in gone:
            # What `Task.withdraw` writes, on every one of them.
            assert task.last_error == importing.STOPPED_BY_OPERATOR
            assert task.acknowledged_at is not None
            assert task.lease_owner is None and task.lease_until is None
        assert sum(1 for task in proofs if task.state is TaskState.LEASED) == 3


def test_many_tasks_are_queued_by_the_rule_for_one():
    with session_scope() as session:
        waiting = worker.enqueue(session, "verify_account", {"n": 1}, idempotency_key="k:1")
        over = worker.enqueue(session, "verify_account", {"n": 2}, idempotency_key="k:2")
        over.state = TaskState.DEAD
        session.flush()
        made = worker.enqueue_many(
            session,
            "verify_account",
            [
                worker.Queued({"n": 10}, "k:1", None),  # one is waiting under this key
                worker.Queued({"n": 20}, "k:2", 7),  # the one under this key is over
                worker.Queued({"n": 30}, "k:3", None),
                worker.Queued({"n": 31}, "k:3", None),  # the same key twice in one go
                worker.Queued({"n": 40}, None, 9),
                worker.Queued({"n": 41}, None, 9),
            ],
        )
        ids = (waiting.id, over.id)

    assert made == 4
    with session_scope() as session:
        rows = {
            task.payload["n"]: task
            for task in session.scalars(select(Task).where(Task.kind == "verify_account"))
        }
        assert sorted(rows) == [1, 2, 20, 30, 40, 41]
        assert rows[1].id == ids[0] and rows[1].state is TaskState.PENDING
        assert rows[2].idempotency_key == f"k:2#{ids[1]}"
        assert (rows[20].idempotency_key, rows[20].account_id) == ("k:2", 7)
        assert rows[30].idempotency_key == "k:3"
        assert rows[40].idempotency_key is None and rows[41].account_id == 9
        assert all(rows[n].state is TaskState.PENDING for n in (20, 30, 40, 41))


@pytest.mark.parametrize("api_id", [None, 0, 6])
@pytest.mark.parametrize("api_hash", [None, b"hash"])
def test_the_database_says_dialable_as_the_account_does(api_id, api_hash):
    with session_scope() as session:
        account = Account(
            phone="14440000001", vault_path="vault/x", api_id=api_id, api_hash_enc=api_hash
        )
        session.add(account)
        session.flush()
        asked = session.scalar(select(Account.dialable).where(Account.id == account.id))
        counted = session.scalar(select(func.count(Account.id)).where(Account.dialable))
        assert bool(asked) is account.dialable
        assert counted == int(account.dialable)


def test_the_exits_of_a_check_are_read_in_parts(monkeypatch):
    """`check_ids` and the accounts on those exits, with more exits than one question names."""
    a_fresh_import(1300)
    monkeypatch.setattr(proxies, "_probe_rows", lambda rows, phones: [])
    with a_database_that_takes_few_names(999), session_scope() as session:
        every = list(session.scalars(select(Proxy.id)))
        rows = list(session.scalars(select(Proxy)))
        assert proxies.check_ids(session, every) == []
        on = proxies._phones_on(session, rows)

    assert len(every) == 1300
    assert sum(len(phones) for phones in on.values()) == sum(
        1 for index in range(1300) if index % 5 and index % 11 != 10
    )
