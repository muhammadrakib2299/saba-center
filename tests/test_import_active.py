"""Phase 4 — active import recovery.

After a browser refresh the frontend loses its transient `taskId`, but the worker keeps
running. The new `GET /imports/active` endpoint is the recovery hook: unfinished run rows
plus their live `import_path` task. These tests pin that contract.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from sqlalchemy import select

from app.server.domain.states import TaskState
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import ImportRun, Task
from app.server.services import inventory
from tests.conftest import TEST_PASSPHRASE, make_pair

CSRF = {"X-Requested-With": "tg-sell"}
PHONE_A = "2385912118"  # +238 Cape Verde


def _unlock(client) -> None:
    assert (
        client.post(
            "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF
        ).status_code
        == 200
    )


def _unfinished_run(source_path: str) -> int:
    with session_scope() as session:
        run = ImportRun(source_path=source_path, source_kind="folder")
        session.add(run)
        session.flush()
        return run.id


def _live_task(source_path: str) -> int:
    with session_scope() as session:
        task = Task(kind="import_path", payload={"source_path": source_path})
        task.state = TaskState.LEASED
        task.lease_until = utcnow() + timedelta(seconds=60)
        session.add(task)
        session.flush()
        return task.id


def test_active_imports_returns_unfinished_runs_with_their_live_task(
    data_dir: Path, client
) -> None:
    _unlock(client)
    run_id = _unfinished_run("D:\\delivery")
    task_id = _live_task("D:\\delivery")

    body = client.get("/api/v1/imports/active").json()

    assert len(body) == 1
    row = body[0]
    assert row["import_id"] == run_id
    assert row["status"] == "running"
    assert row["task_id"] == task_id
    assert row["task_state"] == "leased"


def test_active_imports_lists_orphaned_runs_without_a_task(data_dir: Path, client) -> None:
    _unlock(client)
    run_id = _unfinished_run("D:\\delivery-orphan")

    body = client.get("/api/v1/imports/active").json()

    assert len(body) == 1
    assert body[0]["import_id"] == run_id
    assert body[0]["task_id"] is None
    assert body[0]["task_state"] is None


def test_finished_runs_are_not_active(data_dir: Path, client) -> None:
    _unlock(client)
    _unfinished_run("D:\\delivery")
    with session_scope() as session:
        run = session.scalar(select(ImportRun).where(ImportRun.source_path == "D:\\delivery"))
        assert run is not None
        run.finished_at = utcnow()

    assert client.get("/api/v1/imports/active").json() == []


def test_active_imports_matches_the_task_by_its_payload_source_path(data_dir: Path, client) -> None:
    """The run row and the task are only linked by source_path until the task finishes and
    writes result.import_id — so the lookup must match on the payload, not on result."""
    _unlock(client)
    _unfinished_run("D:\\delivery-a")
    _live_task("D:\\delivery-b")  # a different folder's task must not match

    body = client.get("/api/v1/imports/active").json()

    assert len(body) == 1
    assert body[0]["source_path"] == "D:\\delivery-a"
    assert body[0]["task_id"] is None


def test_active_imports_appears_after_starting_an_import_through_the_api(
    data_dir: Path, client, tmp_path: Path
) -> None:
    source = tmp_path / "delivery"
    make_pair(source, PHONE_A)
    _unlock(client)

    # The run row does not exist yet (the worker creates it), so active is empty.
    assert client.get("/api/v1/imports/active").json() == []

    accepted = client.post(
        "/api/v1/imports",
        json={"source_path": str(source), "verify_after": False, "check_proxies": False},
        headers=CSRF,
    )
    assert accepted.status_code == 202
    assert client.get("/api/v1/imports/active").json() == []

    from app.server.worker import run_once

    assert run_once() is True  # the import completes, so nothing stays active
    assert client.get("/api/v1/imports/active").json() == []


# ------------------------------------------------- one import of a folder at a time


def test_a_second_start_while_one_is_in_flight_returns_the_running_task(
    data_dir: Path, client, tmp_path: Path
) -> None:
    """The page's own guard is React state and a courtesy, not a guarantee.

    A second tab, a click before `/imports/active` has resolved, or a plain POST all used to
    reach the enqueue and get a *second* worker task over the same folder. Nothing was
    corrupted — `accounts.phone` is unique and each pair commits on its own — but the loser
    of the race produced a second run in the history and a column of items quarantined as
    "unexpected failure: UNIQUE constraint failed" for accounts that had imported perfectly
    well a second earlier.
    """
    source = tmp_path / "delivery"
    make_pair(source, PHONE_A)
    _unlock(client)
    body = {"source_path": str(source), "verify_after": False, "check_proxies": False}

    first = client.post("/api/v1/imports", json=body, headers=CSRF)
    second = client.post("/api/v1/imports", json=body, headers=CSRF)

    assert first.status_code == 202 and second.status_code == 202
    assert second.json()["id"] == first.json()["id"], "the caller gets the running task back"
    with session_scope() as session:
        tasks = session.scalars(select(Task).where(Task.kind == "import_path")).all()
        assert len(tasks) == 1, f"one folder, one task in flight — found {len(tasks)}"


def test_a_different_folder_is_never_blocked_by_one_already_running(
    data_dir: Path, client, tmp_path: Path
) -> None:
    """The guard is about *this* folder. Two deliveries at once is not the problem."""
    a, b = tmp_path / "a", tmp_path / "b"
    make_pair(a, PHONE_A)
    make_pair(b, "351960111222")
    _unlock(client)

    first = client.post(
        "/api/v1/imports",
        json={"source_path": str(a), "verify_after": False, "check_proxies": False},
        headers=CSRF,
    )
    second = client.post(
        "/api/v1/imports",
        json={"source_path": str(b), "verify_after": False, "check_proxies": False},
        headers=CSRF,
    )
    assert second.json()["id"] != first.json()["id"]
    with session_scope() as session:
        assert len(session.scalars(select(Task).where(Task.kind == "import_path")).all()) == 2


def test_the_same_folder_can_be_imported_again_once_the_first_has_finished(
    data_dir: Path, client, tmp_path: Path
) -> None:
    """**B1**: re-running over the same folder is the intended way to work, and a guard that
    outlived the run would have made that impossible. This is why a static idempotency key
    was wrong for it — `enqueue` would return the first task for ever."""
    from app.server.worker import run_once

    source = tmp_path / "delivery"
    make_pair(source, PHONE_A)
    _unlock(client)
    body = {"source_path": str(source), "verify_after": False, "check_proxies": False}

    first = client.post("/api/v1/imports", json=body, headers=CSRF)
    assert run_once() is True  # it finishes

    second = client.post("/api/v1/imports", json=body, headers=CSRF)
    assert second.json()["id"] != first.json()["id"], "a finished run must not block the next"


# ------------------------------------- what the import did vs what Telegram allowed


def test_the_history_row_reports_admission_not_just_custody(
    data_dir: Path, client, tmp_path: Path
) -> None:
    """`imported` is what the import did. `admitted` is what it was allowed to keep.

    Batch08 on 2026-09-01 imported 11 and was admitted 0 — every session had been revoked,
    and the health scan quarantined all eleven within two minutes. The history row still read
    "Imported 11" in green, directly above a row reading "Imported 2" that really had gained
    two, while the report modal one click away said "Taken in 11 · Admitted 0 · Refused by
    Telegram 11". Custody and admission are separate (**D41**) and the row now says which.
    """
    from app.server.domain.states import QuarantineReason
    from app.server.infra.models import Account
    from app.server.worker import run_once

    source = tmp_path / "delivery"
    make_pair(source, PHONE_A)
    make_pair(source, "351960111222")
    _unlock(client)
    client.post(
        "/api/v1/imports",
        json={"source_path": str(source), "verify_after": False, "check_proxies": False},
        headers=CSRF,
    )
    assert run_once() is True

    rows = client.get("/api/v1/imports").json()
    assert rows[0]["imported"] == 2 and rows[0]["admitted"] == 2, "both admitted at first"
    assert rows[0]["refused"] == 0

    # Telegram refuses one of them after the fact. Since **D69** that *keeps the row* and sets
    # it aside under its fate — it does not delete it and does not go to quarantine — so this
    # goes through `refuse_account`, the same door verification uses, rather than staging the
    # world by hand. Staged by hand it drifts, which is how this test came to assert D41's
    # arrangement three commits after D69 replaced it.
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE_A))
        inventory.refuse_account(
            session,
            account,
            reason=QuarantineReason.DEAD_SESSION,
            result="dead",
            detail="Telegram answered dead",
        )

    rows = client.get("/api/v1/imports").json()
    assert rows[0]["imported"] == 2, "what the import did does not change afterwards"
    assert rows[0]["admitted"] == 1, "and what it kept does"
    assert rows[0]["refused"] == 1
    assert rows[0]["admitted"] + rows[0]["refused"] == rows[0]["imported"], (
        "the two are printed side by side under the total and have to add up — `admitted` "
        "counted every undeleted row, so after D69 a wholly refused delivery read "
        "'Imported 11 · Admitted 11 · Refused 11'"
    )


def test_quarantined_counts_numbers_not_files(data_dir: Path, client, tmp_path: Path) -> None:
    """The operator counts numbers, so eleven refused accounts must not read as twenty-two.

    The way that *could* go wrong changed under **D69** and the property did not. A refusal
    used to put two rows in quarantine — the session and its sidecar — and counting those rows
    doubled every number. It now sets one account aside, so the count is off the accounts and
    the doubling is structurally impossible; the assertion stays because "one number, not two
    files" is the rule, and the next thing that stores a refusal per *file* would break it
    again. The quarantine rows below are the ones a refusal before D69 left behind, and they
    must still not be counted a second time.
    """
    from app.server.domain.states import QuarantineReason
    from app.server.infra.models import Account, QuarantineItem
    from app.server.worker import run_once

    source = tmp_path / "delivery"
    make_pair(source, PHONE_A)
    _unlock(client)
    client.post(
        "/api/v1/imports",
        json={"source_path": str(source), "verify_after": False, "check_proxies": False},
        headers=CSRF,
    )
    assert run_once() is True
    import_id = client.get("/api/v1/imports").json()[0]["id"]

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE_A))
        inventory.refuse_account(
            session,
            account,
            reason=QuarantineReason.DEAD_SESSION,
            result="dead",
            detail="Telegram answered dead",
        )
        # Two file rows from the old arrangement, sitting beside the one number.
        for name in (f"{PHONE_A}.session", f"{PHONE_A}.json"):
            session.add(
                QuarantineItem(
                    import_id=import_id,
                    reason=QuarantineReason.DEAD_SESSION,
                    phone=PHONE_A,
                    filename=name,
                    stored_path="x",
                    source_path="y",
                )
            )

    assert client.get("/api/v1/imports").json()[0]["refused"] == 1, "one number, not two files"


def test_quarantine_is_counted_in_numbers_everywhere_it_is_shown(
    data_dir: Path, client, tmp_path: Path
) -> None:
    """One fact, three places, and they used to disagree.

    A refused pair puts two rows in quarantine — the session and its sidecar. The eleven
    accounts Telegram rejected out of Batch08 on 2026-09-01 were badged **22** in the sidebar
    and on the Imports tab, while the History column beside them said **11**. The number an
    operator reads as "how much of my stock is no good" is a count of numbers.
    """
    from app.server.domain.states import QuarantineReason
    from app.server.infra.models import QuarantineItem
    from app.server.services.importing import open_quarantine_count

    _unlock(client)
    with session_scope() as session:
        for phone in (PHONE_A, "351960111222"):
            for name in (f"{phone}.session", f"{phone}.json"):
                session.add(
                    QuarantineItem(
                        reason=QuarantineReason.DEAD_SESSION,
                        phone=phone,
                        filename=name,
                        stored_path="x",
                        source_path="y",
                    )
                )
        # A file with no number of its own still has to be counted, or it disappears.
        session.add(
            QuarantineItem(
                reason=QuarantineReason.LEGACY_MARKER,
                phone=None,
                filename="49151.dead_session",
                stored_path="x",
                source_path="y",
            )
        )

    with session_scope() as session:
        assert open_quarantine_count(session) == 3, "two numbers and one nameless file"

    # …and the badge the sidebar reads says the same thing, not "five files".
    assert client.get("/api/v1/health").json()["open_quarantine"] == 3
    assert len(client.get("/api/v1/quarantine").json()) == 5, "the list is still per file"
