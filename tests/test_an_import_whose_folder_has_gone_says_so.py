"""A folder that has gone by its turn is a failed import that says so, not one that found nothing.

Folders wait in a queue since D264, for hours behind a large one. A disk unplugged or a folder
tidied away meanwhile made an import that *completed* with nothing found, quietly (``todo.md`` §50).
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.server.domain.errors import ConflictError
from app.server.infra.db import session_scope
from app.server.infra.models import ImportRun
from app.server.infra.secrets import secret_box
from app.server.schema import ensure_schema
from app.server.services.importing import Importer


@pytest.fixture(autouse=True)
def _vault():
    ensure_schema()
    secret_box.unlock(bytes(range(32)))
    yield
    secret_box.lock()


def test_a_folder_that_is_not_there_fails_the_import_and_is_named(tmp_path) -> None:
    gone = tmp_path / "Batch-07"

    with pytest.raises(ConflictError) as said:
        Importer().run(gone)

    assert said.value.code == "import.folder_missing"
    with session_scope() as session:
        run = session.scalars(select(ImportRun)).one()
        assert "Batch-07" in run.error and "not there any more" in run.error
        assert run.finished_at is not None


def test_a_folder_that_is_there_and_holds_no_account_says_that(tmp_path) -> None:
    empty = tmp_path / "Batch-08"
    empty.mkdir()

    report = Importer().run(empty)

    assert (report.found, report.imported) == (0, 0)
    assert report.warnings == ["There is no account file in this folder."]
