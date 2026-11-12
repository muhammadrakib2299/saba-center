"""``GET /api/v1/state`` answers — with a backup in the folder as well as without.

Found by the 2026-11-11 review (`docs/REVIEW-2026-11-11.md`, **W3**). `/state` is the one
machine-readable snapshot of the installation, the first thing a program would call
(`docs/API.md`), and it read the newest backup's date as ``.taken_at``. The field is ``at``.
So the route answered 200 on an empty installation and 500 from the first backup on — which
is every installation a day old. No screen calls it and no test did, so nothing noticed.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.server.infra.db import session_scope
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import backup

#: A request from this machine, the way the app's own window makes one.
LOCAL = {"x-requested-with": "tg-sell"}


@pytest.fixture
def client() -> TestClient:
    ensure_schema()
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


def _reader() -> dict[str, str]:
    from app.server.services import api_keys

    with session_scope() as session:
        token = api_keys.mint(session, name="reader", scopes=[]).token
    return {**LOCAL, "x-api-key": token}


def _a_backup_set(stamp: str = "20261112T090000Z") -> None:
    """The three files a backup leaves, as the folder's own listing tells them by name."""
    folder = backup.folder()
    folder.mkdir(parents=True, exist_ok=True)
    for name in (f"app-{stamp}.db{backup.SUFFIX}", f"vault-{stamp}.tar{backup.SUFFIX}"):
        (folder / name).write_bytes(b"sealed")
    assert [backup.kind_of(path) for path in sorted(folder.iterdir())] == ["database", "vault"]


def test_the_snapshot_answers_on_an_empty_installation(client) -> None:
    answer = client.get("/api/v1/state", headers=_reader())

    assert answer.status_code == 200, answer.text
    durability = answer.json()["durability"]
    assert durability["backups"] == 0 and durability["newest_backup_at"] is None
    assert durability["backup_files"] == 0


def test_the_snapshot_answers_once_a_backup_exists(client) -> None:
    """Every installation a day old."""
    _a_backup_set()

    answer = client.get("/api/v1/state", headers=_reader())

    assert answer.status_code == 200, answer.text
    durability = answer.json()["durability"]
    # One backup, which is two files here and three with its key file (**D100**): a program
    # asking *how many copies are there* is not asking how many files.
    assert durability["backups"] == 1
    assert durability["backup_files"] == 2
    newest = datetime.fromisoformat(durability["newest_backup_at"])
    assert abs((datetime.now(UTC) - newest).total_seconds()) < 120, "not the file's own date"


def test_the_snapshot_says_the_same_about_backups_as_the_backup_list(client) -> None:
    """Two routes, one folder: the snapshot's newest is the list's first — and in the same
    form. It left as ``2026-11-12T11:29:21.221458+00:00`` here and ``…21.221Z`` there."""
    _a_backup_set()
    headers = _reader()

    listed = client.get("/api/v1/backups", headers=headers).json()
    snapshot = client.get("/api/v1/state", headers=headers).json()["durability"]

    assert snapshot["backup_files"] == len(listed)
    assert snapshot["backups"] == len([row for row in listed if row["kind"] == "database"])
    assert snapshot["newest_backup_at"] == listed[0]["at"]


def test_every_part_of_the_snapshot_is_there(client) -> None:
    """The shape `docs/API.md` describes, so a section dropped by accident is noticed."""
    _a_backup_set()

    body = client.get("/api/v1/state", headers=_reader()).json()

    assert set(body) >= {
        "version",
        "posture",
        "stock",
        "ledger",
        "work",
        "consistency",
        "durability",
    }
