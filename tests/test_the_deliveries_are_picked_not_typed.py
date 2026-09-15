"""A delivery is picked from a list, not typed (§237).

Every import on the operator's laptop came from `…\\TG-ACC-Files\\<batch>`, typed into the folder
box each time — the one typing mistake the Imports page still had. The list is the deliveries'
own neighbours: the immediate subfolders of every parent a recorded import came from, newest
first, with the ones already taken in marked rather than hidden (**B1** — re-importing a folder
after files were added is the documented way to work). Nothing in it comes from the browser.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import ImportRun
from app.server.services.importing import Importer, recent_deliveries
from tests.conftest import TEST_PASSPHRASE, make_pair

CSRF = {"X-Requested-With": "tg-sell"}
A = "2385912118"  # +238 Cape Verde
B = "34643850914"  # +34 Spain


def _two_deliveries(tmp_path: Path) -> tuple[Path, Path]:
    root = tmp_path / "TG-ACC-Files"
    older = root / "Batch01"
    make_pair(older, A)
    newer = root / "Batch02"
    make_pair(newer, A)
    make_pair(newer, B)
    (root / ".DS_Store").write_bytes(b"")  # noise beside them, never a delivery
    # Make the order unambiguous whatever the filesystem's timestamp resolution is.
    stale = time.time() - 3600
    os.utime(older, (stale, stale))
    return older, newer


def test_the_neighbours_of_an_imported_folder_are_offered_newest_first(
    data_dir: Path, tmp_path: Path
) -> None:
    older, newer = _two_deliveries(tmp_path)
    import_id = Importer().run(older, verify_after=False, check_proxies=False).import_id

    with session_scope() as session:
        folders = recent_deliveries(session)

    assert [f.name for f in folders] == ["Batch02", "Batch01"]
    by_name = {f.name: f for f in folders}
    assert (
        by_name["Batch01"].imported_as == import_id and by_name["Batch01"].imported_at is not None
    )
    assert by_name["Batch02"].imported_as is None, "marked, not hidden — and this one is new"
    assert (by_name["Batch01"].pairs, by_name["Batch02"].pairs) == (1, 2)
    assert by_name["Batch02"].parent == str(newer.parent)


def test_a_root_that_was_unplugged_is_skipped(data_dir: Path, tmp_path: Path) -> None:
    older, _newer = _two_deliveries(tmp_path)
    Importer().run(older, verify_after=False, check_proxies=False)
    with session_scope() as session:
        session.add(
            ImportRun(
                source_path=str(tmp_path / "E:" / "gone" / "Batch09"),
                source_kind="folder",
                started_at=utcnow(),
                finished_at=utcnow(),
            )
        )

    with session_scope() as session:
        names = [f.name for f in recent_deliveries(session)]

    assert names == ["Batch02", "Batch01"]


def test_the_route_serves_the_list(client, tmp_path: Path) -> None:
    older, _newer = _two_deliveries(tmp_path)
    Importer().run(older, verify_after=False, check_proxies=False)
    assert (
        client.post(
            "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF
        ).status_code
        == 200
    )

    response = client.get("/api/v1/imports/folders", headers=CSRF)

    assert response.status_code == 200, response.text
    body = response.json()
    assert [entry["name"] for entry in body] == ["Batch02", "Batch01"]
    assert body[1]["imported_as"] == 1 and body[0]["imported_as"] is None
    assert body[0]["pairs"] == 2
