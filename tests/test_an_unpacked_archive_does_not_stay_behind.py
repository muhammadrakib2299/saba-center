"""A ``.zip`` that was looked at and not imported does not stay unpacked on the disk.

Found on 2026-12-26 (``todo.md`` §52, 5). A pre-scan unpacks the archive into
``deliveries/extracted_zips/``, with its sessions as files anybody on the PC can copy. Only an
import's own task cleared that folder, so an archive that was pre-scanned and then left was there
for good.
"""

from __future__ import annotations

import os
import zipfile
from datetime import timedelta
from pathlib import Path

import pytest
from a_pair import held, import_folder, pair
from sqlalchemy import select

from app.server import jobs, worker
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Task
from app.server.infra.secrets import secret_box
from app.server.schema import ensure_schema
from app.server.services import incoming_deliveries
from app.server.services.importing import preview, validate_source

NUMBER = "19998887770"
LATER = incoming_deliveries.UNPACKED_KEPT_FOR + timedelta(minutes=1)


@pytest.fixture
def archive(tmp_path):
    ensure_schema()
    secret_box.unlock(b"12345678901234567890123456789012")
    loose = tmp_path / "loose"
    pair(loose, NUMBER)
    path = tmp_path / "accounts.zip"
    with zipfile.ZipFile(path, "w") as zf:
        for file in loose.iterdir():
            zf.write(file, file.name)
    yield path
    secret_box.lock()


def _unpacked() -> list[str]:
    root = incoming_deliveries.staging_root() / "extracted_zips"
    return sorted(p.name for p in root.iterdir()) if root.is_dir() else []


def _tidy(after: timedelta = LATER) -> int:
    with session_scope() as session:
        return incoming_deliveries.tidy_unpacked(session, now=utcnow() + after)


def test_it_goes_when_nobody_imports_it(archive):
    tree = validate_source(str(archive))
    assert preview(tree, check_proxies=False).new == 1
    assert len(_unpacked()) == 2  # the tree, and the note of where it came from

    assert _tidy(timedelta(0)) == 0  # the review is still open on the page
    assert tree.is_dir()

    assert _tidy() == 1
    assert _unpacked() == []
    assert archive.is_file()  # the operator's own file is not the app's to remove


def test_looking_again_starts_the_time_again(archive):
    tree = validate_source(str(archive))
    marker = tree.with_name(tree.name + ".source.json")
    long_ago = (utcnow() - timedelta(hours=5)).timestamp()
    os.utime(marker, (long_ago, long_ago))
    assert validate_source(str(archive)) == tree
    assert _tidy(timedelta(0)) == 0
    assert tree.is_dir()


def test_one_that_waits_to_be_imported_is_kept(archive):
    tree = validate_source(str(archive))
    with session_scope() as session:
        task_id = worker.enqueue(
            session,
            "import_path",
            {"source_path": str(tree), "verify_after": False, "check_proxies": False},
        ).id
    assert _tidy() == 0
    assert worker.run_once("w1") is True
    with session_scope() as session:
        assert session.get(Task, task_id).result["imported"] == 1
    assert held() == [NUMBER]


def test_importing_after_it_went_unpacks_it_again(archive):
    validate_source(str(archive))
    assert _tidy() == 1
    import_folder(archive)
    assert held() == [NUMBER]
    assert _unpacked() == []


def test_a_tree_nobody_wrote_a_note_for_goes_too(archive):
    """The app was closed while it was unpacking."""
    tree = validate_source(str(archive))
    tree.with_name(tree.name + ".source.json").unlink()
    assert _tidy() == 1
    assert _unpacked() == []


def test_it_is_done_without_being_asked(archive):
    """A job of its own, more often than the time a tree is kept."""
    (job,) = [job for job in jobs.JOBS if job.kind == "tidy_unpacked"]
    assert job.every <= incoming_deliveries.UNPACKED_KEPT_FOR
    tree: Path = validate_source(str(archive))
    long_ago = (utcnow() - LATER).timestamp()
    os.utime(tree.with_name(tree.name + ".source.json"), (long_ago, long_ago))
    with session_scope() as session:
        worker.enqueue(session, "tidy_unpacked", {})
    assert worker.run_once("w1") is True
    with session_scope() as session:
        assert session.scalar(select(Task.last_error).where(Task.kind == "tidy_unpacked")) is None
    assert _unpacked() == []
