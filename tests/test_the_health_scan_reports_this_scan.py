"""The post-import health scan reports the scan it is running, not the last one that ran.

Both findings are from the operator's screen on 2026-08-31, where an import report showed a
full progress bar, "7 of 7 checked · 1 waiting", and "6 alive · sellable" — while nothing had
been re-dialled and every exit was rejecting our credentials.
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import select

from app.server.domain.states import TaskState
from app.server.infra.db import session_scope
from app.server.infra.models import Account, Task
from app.server.services.importing import Importer, scan_status, schedule_scan
from tests.conftest import make_pair

A = "2385912118"  # +238 Cape Verde
B = "34643850914"  # +34 Spain


def _import_two(tmp_path: Path) -> int:
    source = tmp_path / "delivery"
    make_pair(source, A)
    make_pair(source, B)
    return Importer().run(source, verify_after=False, check_proxies=False).import_id


def _say_they_all_proved(verdict: str = "alive") -> None:
    """Stand in for a scan that already ran and wrote its verdicts."""
    with session_scope() as session:
        for account in session.scalars(select(Account)):
            account.verify_result = verdict


# ------------------------------------------------------------------ progress


def test_a_queued_rescan_starts_at_zero(data_dir: Path, tmp_path: Path) -> None:
    """ "Scan again" means nothing is known yet — not that everything already passed."""
    import_id = _import_two(tmp_path)
    _say_they_all_proved("alive")

    with session_scope() as session:
        settled = scan_status(session, import_id)
    assert (settled["checked"], settled["pending"], settled["done"]) == (2, 0, True)
    assert settled["outcomes"] == {"alive": 2}

    with session_scope() as session:
        schedule_scan(session, import_id, verify=True, proxies=False, rerun=True)

    with session_scope() as session:
        running = scan_status(session, import_id)

    assert running["checked"] == 0, "a superseded verdict is not a result — it is waiting"
    assert running["pending"] == 2
    assert running["total"] == 2
    assert running["done"] is False
    assert running["outcomes"] == {"pending": 2}, "yesterday's verdicts are not today's"


def test_progress_advances_as_each_account_finishes(data_dir: Path, tmp_path: Path) -> None:
    import_id = _import_two(tmp_path)
    with session_scope() as session:
        schedule_scan(session, import_id, verify=True, proxies=False, rerun=True)

    # One account's proof completes and writes its verdict.
    with session_scope() as session:
        first = session.scalars(select(Account).order_by(Account.id)).first()
        assert first is not None
        first.verify_result = "alive"
        task = session.scalar(
            select(Task).where(Task.kind == "verify_account", Task.account_id == first.id)
        )
        assert task is not None
        task.state = TaskState.DONE

    with session_scope() as session:
        half = scan_status(session, import_id)

    assert (half["checked"], half["pending"], half["done"]) == (1, 1, False)
    assert half["outcomes"] == {"alive": 1, "pending": 1}


def test_a_task_that_died_without_a_verdict_does_not_hang_the_scan(
    data_dir: Path, tmp_path: Path
) -> None:
    """A DEAD task is finished. The account has no verdict, so it reads as waiting — but the
    scan is done and the operator can act, rather than watching a spinner for ever."""
    import_id = _import_two(tmp_path)
    with session_scope() as session:
        schedule_scan(session, import_id, verify=True, proxies=False, rerun=True)
    with session_scope() as session:
        for task in session.scalars(select(Task).where(Task.kind == "verify_account")):
            task.state = TaskState.DEAD

    with session_scope() as session:
        status = scan_status(session, import_id)

    assert status["pending"] == 0
    assert status["done"] is True
    assert status["checked"] == 0
    assert status["outcomes"] == {"pending": 2}


def test_a_verdict_with_no_task_behind_it_still_counts(data_dir: Path, tmp_path: Path) -> None:
    """An account verified by hand, or by an import whose tasks have since been pruned,
    is checked — the absence of a task is not the presence of a queued one."""
    import_id = _import_two(tmp_path)
    _say_they_all_proved("dead")

    with session_scope() as session:
        status = scan_status(session, import_id)

    assert (status["checked"], status["pending"]) == (2, 0)
    assert status["outcomes"] == {"dead": 2}


# ------------------------------------------------------------------ exit scope


def test_an_import_that_created_nothing_checks_no_exits(data_dir: Path, tmp_path: Path) -> None:
    """Re-running an import over a folder already held creates no accounts (B1).

    It used to queue `check_proxies` with an empty id list, which the worker reads as the
    hourly job's "every configured exit" — so the most ordinary operation in the app
    quietly dialled the entire estate.
    """
    source = tmp_path / "delivery"
    make_pair(source, A)
    Importer().run(source, verify_after=False, check_proxies=False)
    again = Importer().run(source, verify_after=False, check_proxies=False)
    assert (again.imported, again.duplicates_skipped) == (0, 1)

    with session_scope() as session:
        out = schedule_scan(session, again.import_id, verify=True, proxies=True)
        queued = session.scalars(select(Task).where(Task.kind == "check_proxies")).all()

    assert out["proxy_check"] == 0
    assert queued == [], "nothing to check is not the same as check everything"


def test_an_import_with_exits_still_checks_exactly_its_own(data_dir: Path, tmp_path: Path) -> None:
    import_id = _import_two(tmp_path)

    with session_scope() as session:
        mine = sorted(
            {
                account.proxy_id
                for account in session.scalars(
                    select(Account).where(Account.import_id == import_id)
                )
                if account.proxy_id
            }
        )
        out = schedule_scan(session, import_id, verify=False, proxies=True)
        task = session.scalar(select(Task).where(Task.kind == "check_proxies"))

    assert mine, "the fixture's sidecars carry a proxy"
    assert out["proxy_check"] == 1
    assert task is not None
    assert task.payload["proxy_ids"] == mine


def test_an_explicit_empty_list_checks_nothing(data_dir: Path, tmp_path: Path) -> None:
    """The worker's own contract: presence of the key decides scope, not truthiness."""
    from app.server.services import proxies as proxy_service
    from app.server.worker import _check_proxies

    _import_two(tmp_path)
    with session_scope() as session:
        assert session.scalars(select(proxy_service.Proxy)).all(), "exits exist to be checked"

    assert _check_proxies({"proxy_ids": []})["checked"] == 0
