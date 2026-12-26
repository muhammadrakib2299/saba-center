"""The plaintext the app stages for an import goes when the import is over.

An accepted delivery was extracted to ``deliveries/upload_<id>/`` and a ``.zip`` the operator
named to ``deliveries/extracted_zips/``, and neither was ever removed: a year of deliveries
was a year of live ``.session`` files sitting beside the data folder. Once the run has ended —
finished or stopped — every pair it took is in the vault, so the copy and the staged archive
go. The manifest stays, so the card's history does; the operator's own folders are not the
app's to tidy and are never touched.
"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pytest
from sqlalchemy import select

from app.server import worker
from app.server.domain.states import TaskState
from app.server.infra.db import session_scope
from app.server.infra.models import ImportRun, Task
from app.server.services import importing, incoming_deliveries
from tests.the_site import REMOTE

LOCAL = {"host": "127.0.0.1:8765"}
#: A partner on the internet, through the site's proxy (it was a device on the PC's WiFi,
#: which no PC answers since D219).
LAN = REMOTE


@pytest.fixture
def client(site):
    """The copy on a server: a partner through its proxy, the server itself (D219)."""
    return site


def _key() -> str:
    from app.server.services import api_keys

    with session_scope() as session:
        return api_keys.mint(session, name="friend", scopes=["imports.run"]).token


def _zip(phone: str = "19998887776") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(f"{phone}.session", b"dummy-telethon-session-bytes")
        zf.writestr(f"{phone}.json", json.dumps({"phone": phone}))
    return buf.getvalue()


def _accepted_delivery(client, token: str) -> tuple[str, int, Path]:
    res = client.post(
        "/api/v1/imports/upload",
        files={"file": ("a.zip", _zip(), "application/zip")},
        headers={**LAN, "x-api-key": token},
    )
    assert res.status_code == 202, res.text
    delivery_id = res.json()["delivery_id"]
    accept = client.post(
        f"/api/v1/imports/incoming/{delivery_id}/accept", headers={**LOCAL, "x-api-key": token}
    )
    assert accept.status_code == 200, accept.text
    return delivery_id, accept.json()["task_id"], Path(accept.json()["source_path"])


def test_an_accepted_delivery_is_tidied_when_its_import_ends(client):
    token = _key()
    delivery_id, task_id, source = _accepted_delivery(client, token)
    archive = incoming_deliveries.get_incoming_dir() / delivery_id / "a.zip"
    assert source.is_dir() and archive.is_file()

    assert worker.run_once("w1") is True

    with session_scope() as session:
        assert session.get(Task, task_id).state is TaskState.DONE
        run = session.scalar(select(ImportRun))
        assert run.finished_at is not None
        import_id = run.id

    assert not source.exists()
    assert not archive.exists()
    manifest = incoming_deliveries.get_incoming_delivery(delivery_id)
    assert manifest["status"] == "accepted"
    assert manifest["tidied_at"]
    # The card still has its history.
    assert [d["id"] for d in incoming_deliveries.list_incoming_deliveries(status="accepted")] == [
        delivery_id
    ]

    # The folder is gone, and the row says so rather than failing.
    #
    # Asked as the route's own function, by the person at the machine it is for. This used to
    # go through the door with the *friend's delivery key* above — which is how it came to
    # light that a key could open a file-manager window on the operator's desktop at all. A
    # key changes something only through a route that asks for a permission, and this one
    # asks for none (`test_a_key_changes_only_what_a_permission_lets_it`).
    from app.server.api.routes.imports import open_import_folder
    from app.server.domain.errors import ConflictError

    with session_scope() as session, pytest.raises(ConflictError) as gone:
        open_import_folder(import_id, session=session, actor="operator")
    assert gone.value.code == "import.folder_missing"

    refused = client.post(
        f"/api/v1/imports/{import_id}/open-folder", headers={**LOCAL, "x-api-key": token}
    )
    # A key may not open a folder; on the site there is no folder to open (409, a PC's part).
    assert refused.status_code in (403, 409)


def test_a_delivery_cancelled_before_it_started_loses_its_tree_and_keeps_its_archive(client):
    """The plaintext tree goes, as it always did. The delivery does not (review I4, 2026-11-12):
    nothing of it was imported, and removing the archive with the cancel removed the stock.
    It is pending again, on its card. This test used to assert `tidied_at` — the archive gone."""
    token = _key()
    delivery_id, task_id, source = _accepted_delivery(client, token)
    assert source.is_dir()

    res = client.post(f"/api/v1/tasks/{task_id}/cancel", headers={**LOCAL, "x-api-key": token})
    assert res.status_code == 200, res.text
    assert not source.exists()
    card = incoming_deliveries.get_incoming_delivery(delivery_id)
    assert card["status"] == "pending" and card["stopped_at"]
    assert "tidied_at" not in card
    assert (incoming_deliveries.get_incoming_dir() / delivery_id / card["filename"]).is_file()

    # Retrying over the emptied path is refused with the reason, not run three times.
    res = client.post(f"/api/v1/tasks/{task_id}/retry", headers={**LOCAL, "x-api-key": token})
    assert res.status_code == 409
    assert res.json()["code"] == "import.folder_missing"


def test_a_failed_import_keeps_its_tree_until_the_worker_gives_up(client, monkeypatch):
    """The worker retries a failed import over the same tree, so the tree has to outlive the
    first failure; only the attempt after which the task is dead takes it with it."""
    token = _key()
    _delivery_id, task_id, source = _accepted_delivery(client, token)

    def explode(self, *args, **kwargs):
        raise RuntimeError("the disk went away")

    monkeypatch.setattr(importing.Importer, "run", explode)

    assert worker.run_once("w1") is True
    with session_scope() as session:
        task = session.get(Task, task_id)
        assert task.state is TaskState.PENDING  # attempt 1 of 3: it will run again
        assert task.attempts == 1
        # Make the next claim the last attempt.
        task.attempts = task.max_attempts - 1
        task.next_run_at = task.created_at
    assert source.is_dir()

    assert worker.run_once("w1") is True
    with session_scope() as session:
        assert session.get(Task, task_id).state is TaskState.DEAD
    assert not source.exists()


def test_a_zip_import_sweeps_its_extraction_cache(client, tmp_path):
    token = _key()
    archive = tmp_path / "batch.zip"
    archive.write_bytes(_zip())
    res = client.post(
        "/api/v1/imports", json={"source_path": str(archive)}, headers={**LOCAL, "x-api-key": token}
    )
    assert res.status_code == 202, res.text
    extracted = importing.validate_source(str(archive))
    marker = extracted.with_name(extracted.name + ".source.json")
    assert extracted.is_dir() and marker.is_file()

    assert worker.run_once("w1") is True

    assert not extracted.exists()
    assert not marker.exists()
    # The operator's archive is theirs, and still there.
    assert archive.is_file()


def test_the_operators_own_folder_is_never_tidied(client, tmp_path):
    token = _key()
    folder = tmp_path / "from-the-registrator"
    folder.mkdir()
    (folder / "19998887776.session").write_bytes(b"dummy")
    (folder / "19998887776.json").write_text(json.dumps({"phone": "19998887776"}))
    res = client.post(
        "/api/v1/imports", json={"source_path": str(folder)}, headers={**LOCAL, "x-api-key": token}
    )
    assert res.status_code == 202, res.text

    assert worker.run_once("w1") is True

    assert folder.is_dir()
    assert sorted(p.name for p in folder.iterdir()) == ["19998887776.json", "19998887776.session"]
    assert incoming_deliveries.tidy_staged_source(folder) is False


def test_a_folder_explorer_will_not_show_is_said_with_where_it_is(tmp_path, monkeypatch):
    """It was an unhandled 500, and the answer's ``opened`` could only ever be true."""
    from app.server.api.routes.imports import open_import_folder
    from app.server.domain.errors import ConflictError
    from app.server.schema import ensure_schema

    ensure_schema()
    with session_scope() as session:
        run = ImportRun(source_path=str(tmp_path))
        session.add(run)
        session.flush()
        shown = []
        monkeypatch.setattr(importing, "reveal_in_file_manager", shown.append)
        assert open_import_folder(run.id, session=session, actor="operator") == {
            "import_id": run.id,
            "path": str(tmp_path),
        }
        assert shown == [tmp_path]

        def refuses(_path):
            raise PermissionError(13, "Access is denied")

        monkeypatch.setattr(importing, "reveal_in_file_manager", refuses)
        with pytest.raises(ConflictError) as said:
            open_import_folder(run.id, session=session, actor="operator")
    assert said.value.code == "import.folder_not_shown"
    assert str(tmp_path) in str(said.value) and "Access is denied" in str(said.value)
