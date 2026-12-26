"""A good pair closes what quarantine held for its number, and one file is held once.

Found on 2026-12-26 (``todo.md`` §52, 7). A session that could not be read stayed on the
Quarantine page after a good pair for its number had been taken in: that reason was not among the
ones a pair closes. And the same half pair imported three times was three rows and three copies.
"""

from __future__ import annotations

import pytest
from a_pair import held, import_folder, key_of, outcomes, pair, session_file, sidecar_file
from sqlalchemy import select

from app.server.config import get_settings
from app.server.infra.db import session_scope
from app.server.infra.models import QuarantineItem
from app.server.infra.secrets import secret_box
from app.server.schema import ensure_schema
from app.server.services.importing import resolve_quarantine

NUMBER = "19998887770"


@pytest.fixture
def folder(tmp_path):
    ensure_schema()
    secret_box.unlock(b"12345678901234567890123456789012")
    made = tmp_path / "delivery"
    made.mkdir()
    yield made
    secret_box.lock()


def _open() -> list[QuarantineItem]:
    with session_scope() as session:
        rows = list(
            session.scalars(select(QuarantineItem).where(QuarantineItem.resolved_at.is_(None)))
        )
        session.expunge_all()
        return rows


def _copies() -> list[str]:
    return sorted(p.name for p in get_settings().quarantine_dir.rglob("*") if p.is_file())


def test_a_good_pair_closes_a_session_that_could_not_be_read(folder, tmp_path):
    (folder / f"{NUMBER}.session").write_bytes(b"not a session")
    sidecar_file(folder / f"{NUMBER}.json", NUMBER)
    import_folder(folder)
    assert len(_open()) == 2

    good = tmp_path / "again"
    pair(good, NUMBER)
    import_folder(good)
    assert held() == [NUMBER]
    assert _open() == []


def test_the_same_half_pair_is_held_once(folder):
    sidecar_file(folder / f"{NUMBER}.json", NUMBER)
    runs = [import_folder(folder) for _ in range(3)]
    assert len(_open()) == 1
    assert _copies() == [f"{NUMBER}.json"]
    # Each run still says what became of the file it was given.
    assert [outcomes(run)[0][1] for run in runs] == ["quarantined"] * 3


def test_a_different_file_of_the_same_name_is_held_beside_it(folder):
    """Two registrators' files for one number are two files. Neither is thrown away."""
    sidecar_file(folder / f"{NUMBER}.json", NUMBER)
    import_folder(folder)
    sidecar_file(folder / f"{NUMBER}.json", NUMBER, first_name="Another")
    import_folder(folder)
    assert len(_open()) == 2
    assert len(_copies()) == 2


def test_a_file_somebody_dealt_with_is_held_again_when_it_comes_back(folder):
    sidecar_file(folder / f"{NUMBER}.json", NUMBER)
    import_folder(folder)
    with session_scope() as session:
        resolve_quarantine(session, reason="orphan_sidecar")
    assert _open() == []
    import_folder(folder)
    assert len(_open()) == 1


def test_a_half_whose_copy_is_gone_is_copied_again(folder):
    session_file(folder / f"{NUMBER}.session", key_of(NUMBER))
    import_folder(folder)
    for copy in get_settings().quarantine_dir.rglob("*.session"):
        copy.unlink()
    import_folder(folder)
    assert f"{NUMBER}.session" in _copies()
