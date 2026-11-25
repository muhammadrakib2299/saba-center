"""A PC shows where its data and its logs are, and opens the log folder (install review,
startup A8).

When support asked for a log, the person had to know `%LOCALAPPDATA%\\TG Sell Automations\\data\\
logs\\app.jsonl` by heart: nothing in the app showed it, and a search for *Saba Center* found
only the program's folder. App settings → Site Settings → Diagnostics now shows the data folder
and the log folder, each to copy, and on a PC opens the log folder with `app.jsonl` chosen.

The route names no path: it opens the app's own log folder, the same argument
`/imports/{id}/open-folder` makes. A PC's alone (`deps.pc_only`), a person's alone (an API key
is refused), and this machine's.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.server.config import get_settings
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import importing

LOCAL = {"X-Requested-With": "tg-sell"}
OPEN = "/api/v1/system/logs/open-folder"


@pytest.fixture
def shown(monkeypatch) -> list[Path]:
    """What would have been shown in Explorer, instead of showing it."""
    asked: list[Path] = []
    monkeypatch.setattr(importing, "reveal_in_file_manager", asked.append)
    ensure_schema()
    return asked


def _signed_in(center_gateway) -> TestClient:
    from fake_center import sign_in_as_the_owner

    client = TestClient(create_app(), base_url="http://127.0.0.1:8765")
    sign_in_as_the_owner(client, center_gateway, LOCAL)
    return client


def test_health_says_where_the_logs_are(center_gateway, shown) -> None:
    client = _signed_in(center_gateway)

    answer = client.get("/api/v1/health", headers=LOCAL)

    assert answer.status_code == 200, answer.text
    assert answer.json()["logs_dir"] == str(get_settings().logs_dir)
    assert answer.json()["data_dir"] == str(get_settings().data_dir)


def test_the_log_folder_opens_with_its_log_chosen(center_gateway, shown) -> None:
    client = _signed_in(center_gateway)
    logs = get_settings().logs_dir
    logs.mkdir(parents=True, exist_ok=True)
    (logs / "app.jsonl").write_text("{}\n", encoding="utf-8")

    answer = client.post(OPEN, headers=LOCAL)

    assert answer.status_code == 200, answer.text
    assert answer.json() == {"path": str(logs)}
    assert shown == [logs / "app.jsonl"]


def test_with_no_log_yet_the_folder_itself_opens(center_gateway, shown) -> None:
    client = _signed_in(center_gateway)
    logs = get_settings().logs_dir
    (logs / "app.jsonl").unlink(missing_ok=True)

    assert client.post(OPEN, headers=LOCAL).status_code == 200
    assert shown == [logs]


def test_a_folder_that_cannot_be_shown_is_a_sentence_with_where_it_is(
    center_gateway, monkeypatch
) -> None:
    """Explorer that cannot be started was an unhandled 500, and the answer's `opened` was true
    whenever there was an answer at all (second pass). Now it is a refusal the toast shows, with
    Windows' reason and the path to open by hand."""
    ensure_schema()

    def cannot(_path: Path) -> None:
        raise FileNotFoundError(2, "The system cannot find the file specified", "explorer")

    monkeypatch.setattr(importing, "reveal_in_file_manager", cannot)
    client = _signed_in(center_gateway)
    logs = get_settings().logs_dir

    answer = client.post(OPEN, headers=LOCAL)

    assert answer.status_code == 409, answer.text
    problem = answer.json()
    assert problem["code"] == "logs.folder_not_shown"
    assert problem["detail"] == (
        "The log folder could not be shown (The system cannot find the file specified). "
        f"It is at {logs}."
    )
    assert problem["errors"] == [{"path": str(logs)}]


def test_the_answer_says_only_what_it_can_be_true_of() -> None:
    """`opened` could only ever be true: a folder not shown is the refusal above."""
    answer = create_app().openapi()["components"]["schemas"]["LogFolderOut"]

    assert set(answer["properties"]) == {"path"}


def test_nobody_signed_out_opens_it(shown) -> None:
    client = TestClient(create_app(), base_url="http://127.0.0.1:8765")

    assert client.post(OPEN, headers=LOCAL).status_code == 401
    assert shown == []


def test_another_site_s_page_cannot_open_it(center_gateway, shown) -> None:
    client = _signed_in(center_gateway)

    answer = client.post(OPEN, headers={"Origin": "https://somewhere.example"})

    assert answer.status_code == 403
    assert shown == []


def test_a_get_opens_nothing(center_gateway, shown) -> None:
    client = _signed_in(center_gateway)

    assert client.get(OPEN, headers=LOCAL).status_code != 200
    assert shown == []


def test_the_route_names_no_path_it_could_be_pointed_at() -> None:
    """Nothing in the request is read: no body, no query, no path parameter. (Every POST may
    carry an `Idempotency-Key` header, which is the app's, not this route's.)"""
    operation = create_app().openapi()["paths"][OPEN]["post"]

    assert "requestBody" not in operation
    assert [p for p in operation.get("parameters", []) if p["in"] in ("path", "query")] == []
    assert operation["x-person-only"] is True, "an API key is refused"
