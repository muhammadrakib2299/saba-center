"""Phase 3 — live import progress.

The existing `Importer.run(progress=...)` mechanism is now completed rather than replaced:
the worker passes a callback that writes a throttled progress payload into
`Task.result["progress"]`, the frontend renders it in the running callout, and the final
task result still overwrites it on completion.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.server import worker
from app.server.infra.db import session_scope
from app.server.infra.models import Task
from app.server.services.importing import Importer, ImportReport
from tests.conftest import make_pair

PHONE_A = "2385912118"  # +238 Cape Verde
PHONE_B = "34643850914"  # +34 Spain
PHONE_C = "963992400915"  # +963 Syria


def _report(import_id: int, **overrides) -> ImportReport:
    report = ImportReport(import_id=import_id, source_path="D:\\delivery")
    for key, value in overrides.items():
        setattr(report, key, value)
    return report


def test_importer_progress_reports_total_upfront_and_then_each_pair(
    data_dir: Path, tmp_path: Path
) -> None:
    source = tmp_path / "delivery"
    make_pair(source, PHONE_A)
    make_pair(source, PHONE_B)
    make_pair(source, PHONE_C)

    snapshots: list[tuple[int, int, int, int]] = []
    Importer().run(
        source,
        progress=lambda r: snapshots.append((r.total, r.found, r.imported, r.failed)),
    )

    assert len(snapshots) == 4, "one upfront snapshot, then one per pair"
    assert snapshots[0] == (3, 0, 0, 0)
    assert snapshots[-1] == (3, 3, 3, 0)


def test_importer_progress_counts_unexpected_item_failures(
    data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "delivery"
    make_pair(source, PHONE_A)
    make_pair(source, PHONE_B)

    original = Importer._process

    def flaky(self, session, import_id, cand):
        if cand.stem == PHONE_B:
            raise RuntimeError("boom")
        return original(self, session, import_id, cand)

    monkeypatch.setattr(Importer, "_process", flaky)

    snapshots = []
    Importer().run(source, progress=snapshots.append)

    final = snapshots[-1]
    assert (final.imported, final.quarantined, final.failed) == (1, 1, 1)


def test_progress_payload_matches_the_contract() -> None:
    report = _report(
        1,
        total=200,
        found=144,
        imported=120,
        duplicates_skipped=10,
        quarantined=8,
        failed=6,
    )
    payload = worker.progress_payload(report)
    assert payload == {
        "status": "running",
        "total": 200,
        "processed": 144,
        "imported": 120,
        "duplicate": 10,
        "quarantined": 8,
        "failed": 6,
        "percentage": 72,
        "current": "",
        "current_outcome": "",
    }


def test_progress_percentage_rounds_and_guards_zero_total() -> None:
    assert worker.progress_payload(_report(1, total=3, found=2))["percentage"] == 67
    assert worker.progress_payload(_report(1, total=0, found=0))["percentage"] == 100


def test_write_progress_stores_under_the_task_result(data_dir: Path) -> None:
    with session_scope() as session:
        task = Task(kind="import_path", payload={})
        session.add(task)
        session.flush()
        task_id = task.id

    worker._write_progress(task_id, _report(task_id, total=10, found=4, imported=4))

    with session_scope() as session:
        stored = session.get(Task, task_id)
        assert stored is not None
        progress = (stored.result or {})["progress"]
        assert progress["total"] == 10
        assert progress["processed"] == 4
        assert progress["percentage"] == 40


def test_import_path_wires_the_existing_progress_callback(
    data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "delivery"
    make_pair(source, PHONE_A)
    make_pair(source, PHONE_B)

    writes = []

    def fake_write(task_id, report):
        writes.append((task_id, report.found, report.total))

    monkeypatch.setattr(worker, "_write_progress", fake_write)
    token = worker._current_task_id.set(999)
    try:
        result = worker._import_path(
            {"source_path": str(source), "verify_after": False, "check_proxies": False}
        )
    finally:
        worker._current_task_id.reset(token)

    assert result["imported"] == 2
    assert writes[0] == (999, 0, 2), "the upfront snapshot writes total before any pair"
    assert writes[-1] == (999, 2, 2), "the final snapshot reports every pair processed"


def test_progress_names_the_pair_it_has_just_finished() -> None:
    """A bar that only moves says a folder is being read. A number says which one — which is
    what is wanted when a delivery of five hundred slows down and nobody can tell whether it
    is working or stuck."""
    from app.server.domain.states import ImportItemOutcome
    from app.server.services.importing import ImportItemResult

    report = _report(1, total=3, found=2, imported=2)
    report.items = [
        ImportItemResult(phone=PHONE_A, outcome=ImportItemOutcome.IMPORTED),
        ImportItemResult(phone=PHONE_C, outcome=ImportItemOutcome.QUARANTINED),
    ]
    payload = worker.progress_payload(report)

    assert payload["current_outcome"] == "quarantined", "the newest item, not the first"
    assert payload["current"], "a number is shown"
    assert payload["current"] != PHONE_C, "and it is masked, like every other number on the page"
    assert PHONE_C[:5] in payload["current"], "recognisably the same one, though"


def test_progress_names_nothing_before_the_first_pair_is_done() -> None:
    """The upfront snapshot fires before anything has been read. Naming a number there would
    mean inventing one."""
    payload = worker.progress_payload(_report(1, total=3, found=0))
    assert payload["current"] == ""
    assert payload["current_outcome"] == ""
