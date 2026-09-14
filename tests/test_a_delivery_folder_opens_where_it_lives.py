"""The Imports history can open the folder a delivery came from — or say why it cannot.

**Asked for**, 2026-09-15: *"in that row, left have a button i need if user click that button
direct open exact the locally path the imported folder and also if don't found any path or user
remoeve the path also notify this"*.

The row has carried `source_path` since P0 and it has only ever been text. A browser cannot
open a file manager, but this app's server **is** on the operator's machine — it is the same
process that read the folder in the first place — so it can.

**The path is never taken from the request.** The caller names an import by id and the server
reads that row's own `source_path`. This is the whole security argument for the endpoint: it
cannot be pointed at anything, because there is nothing to point. The alternative shape — a
path in the body — would be a file-manager-as-a-service on a machine holding a credential
vault, and no amount of validation makes that a good trade for one click.

A delivery folder is routinely gone: it is the operator's own removable drive or a folder they
tidied up after importing. That is **not an error in the app** and it is the commonest answer
this endpoint will give, so it is a named refusal the row can render, not a 500.
"""

from __future__ import annotations

from app.server.infra.db import session_scope
from app.server.infra.models import ImportRun
from tests.conftest import TEST_PASSPHRASE

HEADERS = {"X-Requested-With": "tg-sell"}


def _unlock(client) -> None:
    response = client.post(
        "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=HEADERS
    )
    assert response.status_code == 200, response.text


def _an_import(path: str) -> int:
    with session_scope() as session:
        row = ImportRun(source_path=path, source_kind="folder")
        session.add(row)
        session.flush()
        return row.id


def test_a_folder_that_is_there_is_opened(client, tmp_path, monkeypatch) -> None:
    _unlock(client)
    opened: list[str] = []
    monkeypatch.setattr(
        "app.server.services.importing.reveal_in_file_manager",
        lambda path: opened.append(str(path)),
    )
    folder = tmp_path / "TG-08-New-Fable-10-09-26"
    folder.mkdir()
    import_id = _an_import(str(folder))

    response = client.post(f"/api/v1/imports/{import_id}/open-folder", headers=HEADERS)

    assert response.status_code == 200, response.text
    assert response.json()["path"] == str(folder)
    assert opened == [str(folder)], "the server opened the folder the row names"


def test_a_folder_the_operator_has_since_removed_says_so(client, tmp_path, monkeypatch) -> None:
    """The commonest answer, and the one the operator asked to be told about."""
    _unlock(client)
    opened: list[str] = []
    monkeypatch.setattr(
        "app.server.services.importing.reveal_in_file_manager",
        lambda path: opened.append(str(path)),
    )
    import_id = _an_import(str(tmp_path / "a-drive-that-was-unplugged"))

    response = client.post(f"/api/v1/imports/{import_id}/open-folder", headers=HEADERS)

    assert response.status_code == 409, response.text
    assert response.json()["code"] == "import.folder_missing"
    assert not opened, "nothing was opened for a path that is not there"


def test_a_delivery_with_no_path_recorded_is_refused_by_name(client, monkeypatch) -> None:
    _unlock(client)
    opened: list[str] = []
    monkeypatch.setattr(
        "app.server.services.importing.reveal_in_file_manager",
        lambda path: opened.append(str(path)),
    )
    import_id = _an_import("")

    response = client.post(f"/api/v1/imports/{import_id}/open-folder", headers=HEADERS)

    assert response.status_code == 409, response.text
    assert response.json()["code"] == "import.folder_missing"
    assert not opened


def test_an_import_that_does_not_exist_is_a_404(client) -> None:
    _unlock(client)
    response = client.post("/api/v1/imports/999999/open-folder", headers=HEADERS)
    assert response.status_code == 404, response.text


def test_a_file_is_opened_as_its_folder(client, tmp_path, monkeypatch) -> None:
    """A single-pair import records the file, not the directory holding it.

    Opening a *file* in a file manager is ambiguous — some open it in an application — so the
    server reveals it, which is what the operator means either way: show me where this lives.
    """
    _unlock(client)
    opened: list[str] = []
    monkeypatch.setattr(
        "app.server.services.importing.reveal_in_file_manager",
        lambda path: opened.append(str(path)),
    )
    pair = tmp_path / "584248712668.session"
    pair.write_text("not really a session", encoding="utf-8")
    import_id = _an_import(str(pair))

    response = client.post(f"/api/v1/imports/{import_id}/open-folder", headers=HEADERS)

    assert response.status_code == 200, response.text
    assert opened == [str(pair)]
