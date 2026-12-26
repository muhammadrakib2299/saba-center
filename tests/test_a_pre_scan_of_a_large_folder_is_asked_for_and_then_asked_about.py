"""A pre-scan of a large folder is asked for, and then asked about (D264).

The pre-scan was one request that answered when the whole folder had been read: every
sidecar opened twice, one pair after another, every exit in it dialled, and a row sent back
for every pair. For the owner's 40,000 pairs that is a page with a spinner for twenty
minutes, an hour of dialling, and an answer too large to draw. Held here:

* pairs are read several at once, and the answer is the one a single reader gives;
* the delivery is read through for borrowed credentials only when a pair borrows;
* past forty-eight distinct exits a sample is dialled, and the answer says so (every exit is
  checked by the health scan after the import, which is where that belongs);
* the answer carries at most a thousand rows, the ones that need attention first, and its
  counts are still of everything;
* the page asks for a pre-scan, is told how far it is, and collects the answer.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from dataclasses import asdict
from pathlib import Path

import pytest
from a_pair import key_of
from fastapi.testclient import TestClient

from app.server.api.schemas import ImportBatchRequest
from app.server.infra.db import session_scope
from app.server.infra.secrets import secret_box
from app.server.main import create_app
from app.server.services import importing, prescans
from app.server.services import proxies as proxy_service
from app.server.services.importing import Importer, preview

LOCAL = {"host": "127.0.0.1:8765"}
SIDECAR = {
    "app_id": 2040,
    "app_hash": "b18441a1ff607e10a989891a5462e627",
    "sdk": "Windows 11",
    "app_version": "5.0.1",
    "device": "PC 64bit",
    "twoFA": "",
}
SOON = 10


@pytest.fixture
def client():
    from app.server.schema import ensure_schema

    ensure_schema()
    secret_box.unlock(b"12345678901234567890123456789012")
    yield TestClient(create_app(), base_url="http://127.0.0.1:8765")
    prescans.forget_all()
    secret_box.lock()


@pytest.fixture
def headers(client) -> dict:
    from app.server.services import api_keys

    with session_scope() as session:
        token = api_keys.mint(session, name="importer", scopes=["imports.run"]).token
    return {**LOCAL, "x-api-key": token}


def forge_pair(folder: Path, phone: str, **sidecar) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(folder / f"{phone}.session")
    con.execute(
        "CREATE TABLE sessions (dc_id INTEGER, server_address TEXT, port INTEGER, "
        "auth_key BLOB, takeout_id INTEGER)"
    )
    con.execute("CREATE TABLE version (version INTEGER)")
    con.execute("INSERT INTO version VALUES (7)")
    # A key of its own for each number, as real sessions have: two files with one key are one
    # session, and the second of them is not taken in.
    con.execute("INSERT INTO sessions VALUES (2, '149.154.167.51', 443, ?, NULL)", (key_of(phone),))
    con.commit()
    con.close()
    (folder / f"{phone}.json").write_text(json.dumps({"phone": phone, **SIDECAR, **sidecar}))


def a_folder_of_every_sort(tmp_path: Path) -> Path:
    """New pairs, pairs already held, half pairs, files that cannot be read, a marker."""
    held = tmp_path / "held"
    for index in range(4):
        forge_pair(held, f"1999666{index:04d}")
    Importer().run(held, verify_after=False, check_proxies=False)

    folder = tmp_path / "delivery"
    for index in range(10):
        forge_pair(folder / "us", f"1999555{index:04d}")
    for index in range(4):  # already in inventory
        forge_pair(folder / "again", f"1999666{index:04d}")
    forge_pair(folder / "odd", "19995559001")
    (folder / "odd" / "19995559001.json").unlink()  # a lone session: borrows
    forge_pair(folder / "odd", "19995559002")
    (folder / "odd" / "19995559002.session").unlink()  # a lone sidecar: an orphan
    forge_pair(folder / "odd", "19995559003")
    (folder / "odd" / "19995559003.json").write_text("{ not json")
    forge_pair(folder / "odd", "19995559004")
    (folder / "odd" / "19995559004.session").write_bytes(b"not a session")
    forge_pair(folder / "odd", "19995559005", app_id=None, app_hash=None)  # thin: borrows
    (folder / "odd" / "19995559006.dead_session").write_bytes(b"")  # a legacy marker
    return folder


def as_said(report) -> dict:
    return asdict(report)


def test_several_readers_say_what_one_reader_says(client, tmp_path, monkeypatch):
    folder = a_folder_of_every_sort(tmp_path)

    together = as_said(preview(folder, check_proxies=False))
    monkeypatch.setattr(importing, "PREVIEW_READERS", 1)
    alone = as_said(preview(folder, check_proxies=False))

    assert together == alone
    assert together["found"] == 19 and together["duplicates"] == 4 and together["legacy"] == 1
    assert together["new"] == 12  # ten whole pairs, the lone session and the thin sidecar
    assert (together["orphans"], together["unreadable"]) == (1, 2)


def test_two_pairs_are_read_at_once(client, tmp_path, monkeypatch):
    """Each session's read waits for another to be reading too. One at a time, none comes."""
    folder = tmp_path / "delivery"
    for index in range(8):
        forge_pair(folder, f"1999444{index:04d}")
    together = threading.Barrier(2, timeout=SOON)
    real = importing.read_credential

    def read_credential(path):
        together.wait()
        return real(path)

    monkeypatch.setattr(importing, "read_credential", read_credential)

    report = preview(folder, check_proxies=False)

    assert (report.found, report.new, report.unreadable) == (8, 8, 0)


def test_a_reader_reads_as_whoever_asked(client, tmp_path, monkeypatch):
    """Who is acting, and what the log lines are bound to, are kept in the context of the
    thread that asked. A reader was given a copy of *its own* context, which is empty (found
    in review, 2026-12-23)."""
    from contextvars import ContextVar

    asked_by: ContextVar[str] = ContextVar("asked_by", default="nobody")
    folder = tmp_path / "delivery"
    for index in range(6):
        forge_pair(folder, f"1999444{index:04d}")
    seen: list[str] = []
    real = importing.read_credential

    def read_credential(path):
        seen.append(asked_by.get())
        return real(path)

    monkeypatch.setattr(importing, "read_credential", read_credential)
    asked_by.set("the operator")

    preview(folder, check_proxies=False)

    assert seen == ["the operator"] * 6


def test_the_delivery_is_read_through_only_when_a_pair_borrows(client, tmp_path, monkeypatch):
    read_through: list[int] = []
    real = importing.delivery_credentials
    monkeypatch.setattr(
        importing,
        "delivery_credentials",
        lambda candidates: read_through.append(len(candidates)) or real(candidates),
    )
    plain = tmp_path / "plain"
    for index in range(5):
        forge_pair(plain, f"1999333{index:04d}")

    assert preview(plain, check_proxies=False).new == 5
    assert read_through == []

    forge_pair(plain, "19993339999")
    (plain / "19993339999.json").unlink()
    report = preview(plain, check_proxies=False)

    assert report.new == 6 and len(read_through) == 1
    (lone,) = [item for item in report.items if item.stem == "19993339999"]
    assert "will be rebuilt" in lone.detail


def exits_of_their_own(folder: Path, count: int) -> None:
    for index in range(count):
        forge_pair(
            folder,
            f"1999222{index:04d}",
            proxy=[2, "127.0.0.1", 20000 + index, True, f"user{index}", "pass"],
        )


def test_a_sample_of_the_exits_is_tried_when_there_are_many(client, tmp_path, monkeypatch):
    folder = tmp_path / "delivery"
    exits_of_their_own(folder, 60)
    monkeypatch.setattr(importing, "PREVIEW_EXITS_TRIED", 12)
    asked: list[int] = []

    def probe_many(values, **_more):
        distinct = {value.identity: value for value in values if value is not None}
        asked.append(len(distinct))
        return {key: proxy_service.ProxyProbe(True, "reachable", "answers") for key in distinct}

    monkeypatch.setattr(proxy_service, "probe_many", probe_many)

    report = preview(folder, check_proxies=True)

    assert asked == [12]
    assert (report.exits, report.exits_tried, report.proxy_failing) == (60, 12, 0)
    tried = [item for item in report.items if item.proxy_code == "reachable"]
    assert len(tried) == 12
    assert {item.proxy_label for item in report.items} >= {"127.0.0.1:20000", "127.0.0.1:20059"}
    (said,) = [line for line in report.warnings if "12 of 60" in line]
    assert "after the import" in said


def test_every_exit_is_tried_when_there_are_few(client, tmp_path, monkeypatch):
    folder = tmp_path / "delivery"
    exits_of_their_own(folder, 7)
    asked: list[int] = []

    def probe_many(values, **_more):
        distinct = {value.identity: value for value in values if value is not None}
        asked.append(len(distinct))
        return {key: proxy_service.ProxyProbe(False, "refused", "refused") for key in distinct}

    monkeypatch.setattr(proxy_service, "probe_many", probe_many)

    report = preview(folder, check_proxies=True)

    assert asked == [7]
    assert (report.exits, report.exits_tried, report.proxy_failing) == (7, 7, 7)
    assert not [line for line in report.warnings if "after the import" in line]


def test_the_exits_that_do_not_answer_are_named_up_to_twenty(client, tmp_path, monkeypatch):
    """One line an exit was every line of the answer, for a folder whose provider is down."""
    folder = tmp_path / "delivery"
    exits_of_their_own(folder, 30)
    monkeypatch.setattr(
        proxy_service,
        "probe_many",
        lambda values, **_more: {
            value.identity: proxy_service.ProxyProbe(False, "refused", "refused the login")
            for value in values
            if value is not None
        },
    )

    report = preview(folder, check_proxies=True)

    assert report.proxy_failing == 30
    named = [line for line in report.warnings if line.startswith("exit ")]
    assert len(named) == 20
    (rest,) = [line for line in report.warnings if "10 more" in line]
    assert "do not answer" in rest


def test_the_exits_not_named_are_not_looked_for_among_rows_left_out(client, tmp_path, monkeypatch):
    """*Each row says which*, the line ended, of a folder most of whose rows the answer does
    not carry (found in review, 2026-12-23). It says where they will be found instead."""
    folder = tmp_path / "delivery"
    exits_of_their_own(folder, 30)
    monkeypatch.setattr(importing, "PREVIEW_ROWS", 5)
    monkeypatch.setattr(
        proxy_service,
        "probe_many",
        lambda values, **_more: {
            value.identity: proxy_service.ProxyProbe(False, "refused", "refused the login")
            for value in values
            if value is not None
        },
    )

    report = importing.bounded(preview(folder, check_proxies=True))

    assert (len(report.items), report.items_left_out) == (5, 25)
    (rest,) = [line for line in report.warnings if "10 more" in line]
    assert "row says which" not in rest
    assert "after the import" in rest


def test_the_answer_carries_the_rows_that_need_attention_first(
    client, headers, tmp_path, monkeypatch
):
    folder = a_folder_of_every_sort(tmp_path)
    monkeypatch.setattr(importing, "PREVIEW_ROWS", 6)

    res = client.post(
        "/api/v1/imports/preview",
        json={"source_path": str(folder), "check_proxies": False},
        headers=headers,
    )

    assert res.status_code == 200, res.text
    body = res.json()
    assert (body["found"], body["new"], body["duplicates"]) == (19, 12, 4)  # of everything
    assert len(body["items"]) == 6 and body["items_left_out"] == 14
    statuses = [item["status"] for item in body["items"]]
    assert sorted(statuses[:4]) == ["legacy", "orphan", "unreadable", "unreadable"]
    assert set(statuses[4:]) <= {"new", "duplicate"}


def test_a_small_folder_is_answered_whole_and_in_its_order(client, headers, tmp_path):
    folder = a_folder_of_every_sort(tmp_path)

    res = client.post(
        "/api/v1/imports/preview",
        json={"source_path": str(folder), "check_proxies": False},
        headers=headers,
    )

    body = res.json()
    assert body["items_left_out"] == 0 and len(body["items"]) == 20
    in_the_folders_order = [item.stem for item in preview(folder, check_proxies=False).items]
    assert [item["stem"] for item in body["items"]] == in_the_folders_order


# ----------------------------------------------------------------- asked for, then asked about


def collected(client, headers, prescan_id: str) -> dict:
    """The pre-scan's answer, waited for as the page waits: by asking."""
    until = time.monotonic() + SOON
    while time.monotonic() < until:
        res = client.get(f"/api/v1/imports/prescans/{prescan_id}", headers=headers)
        assert res.status_code == 200, res.text
        if res.json()["stage"] in ("done", "failed"):
            return res.json()
        time.sleep(0.05)
    raise AssertionError("the pre-scan did not finish")


def test_a_pre_scan_is_started_followed_and_collected(client, headers, tmp_path, monkeypatch):
    folder = a_folder_of_every_sort(tmp_path)
    reading = threading.Event()
    go_on = threading.Event()
    real = importing.read_credential

    def read_credential(path):
        reading.set()
        go_on.wait(SOON)
        return real(path)

    monkeypatch.setattr(importing, "read_credential", read_credential)

    started = client.post(
        "/api/v1/imports/prescans",
        json={"source_path": str(folder), "check_proxies": False},
        headers=headers,
    )
    assert started.status_code == 202, started.text
    first = started.json()
    assert first["stage"] in ("waiting", "reading") and first["preview"] is None

    assert reading.wait(SOON)
    midway = client.get(f"/api/v1/imports/prescans/{first['id']}", headers=headers).json()
    assert midway["stage"] == "reading" and midway["total"] == 19 and midway["done"] < 19

    # Asked for again while it is being read: the same pre-scan, not a second reading.
    again = client.post(
        "/api/v1/imports/prescans",
        json={"source_path": str(folder), "check_proxies": False},
        headers=headers,
    )
    assert again.json()["id"] == first["id"]

    go_on.set()
    done = collected(client, headers, first["id"])
    assert done["stage"] == "done" and (done["done"], done["total"]) == (19, 19)

    whole = client.post(
        "/api/v1/imports/preview",
        json={"source_path": str(folder), "check_proxies": False},
        headers=headers,
    )
    assert done["preview"] == whole.json()


def test_a_finished_pre_scan_keeps_the_rows_it_answers_with_and_no_more(
    client, headers, tmp_path, monkeypatch
):
    """Kept for half an hour for the page to collect: 40,000 rows of it would be kept too."""
    folder = a_folder_of_every_sort(tmp_path)
    monkeypatch.setattr(importing, "PREVIEW_ROWS", 6)

    started = client.post(
        "/api/v1/imports/prescans",
        json={"source_path": str(folder), "check_proxies": False},
        headers=headers,
    ).json()
    done = collected(client, headers, started["id"])

    assert len(done["preview"]["items"]) == 6 and done["preview"]["items_left_out"] == 14
    assert (done["preview"]["found"], done["preview"]["new"]) == (19, 12)
    assert len(prescans.get(started["id"]).report.items) == 6
    whole = client.post(
        "/api/v1/imports/preview",
        json={"source_path": str(folder), "check_proxies": False},
        headers=headers,
    )
    assert done["preview"] == whole.json()


def test_a_pre_scan_nobody_knows_is_said_to_be_unknown(client, headers):
    res = client.get("/api/v1/imports/prescans/never-started", headers=headers)
    assert res.status_code == 404


def test_a_pre_scan_that_is_given_up_stops_reading(client, headers, tmp_path, monkeypatch):
    folder = tmp_path / "delivery"
    for index in range(40):
        forge_pair(folder, f"1999111{index:04d}")
    read: list[str] = []
    reading = threading.Event()
    go_on = threading.Event()
    real = importing.read_credential

    def read_credential(path):
        read.append(path.name)
        reading.set()
        go_on.wait(SOON)
        return real(path)

    monkeypatch.setattr(importing, "read_credential", read_credential)
    started = client.post(
        "/api/v1/imports/prescans",
        json={"source_path": str(folder), "check_proxies": False},
        headers=headers,
    ).json()
    assert reading.wait(SOON)

    gone = client.delete(f"/api/v1/imports/prescans/{started['id']}", headers=headers)
    assert gone.status_code == 200 and gone.json()["stage"] == "failed"
    go_on.set()

    assert prescans.wait_until_idle(SOON)
    assert len(read) < 40, "the rest of the folder was read after the pre-scan was given up"
    after = client.get(f"/api/v1/imports/prescans/{started['id']}", headers=headers).json()
    assert after["stage"] == "failed" and "given up" in after["error"]


def test_a_folder_that_cannot_be_read_is_refused_before_anything_starts(client, headers, tmp_path):
    res = client.post(
        "/api/v1/imports/prescans",
        json={"source_path": str(tmp_path / "not-there"), "check_proxies": False},
        headers=headers,
    )
    assert res.status_code >= 400 and res.status_code != 404
    assert prescans.wait_until_idle(1)


def test_the_answer_is_there_before_a_pre_scan_says_it_is_done():
    """The page stops asking the moment a pre-scan says *done*. Said a moment before its
    answer was put down, *done* could be read with no answer beside it, by a request that
    came between the two, and that page then waited for ever (found in review, 2026-12-23)."""
    written: list[str] = []

    class Watched(prescans.Prescan):
        def __setattr__(self, name, value):
            written.append(name)
            super().__setattr__(name, value)

    prescan = Watched(id="watched", source_path="anywhere", check_proxies=False)
    written.clear()

    with prescans._guard:
        prescans._finish(prescan, prescans.DONE, report=object())

    assert written.index("report") < written.index("stage")
    assert written[-1] == "stage", "nothing is put down after it says it is done"


def test_no_more_folders_are_read_at_once_than_one_request_queues(
    client, headers, tmp_path, monkeypatch
):
    """Each pre-scan waits on a thread of its own, and nothing counted them: a list of five
    thousand lines was five thousand threads (found in review, 2026-12-23)."""
    most = next(
        rule.max_length
        for rule in ImportBatchRequest.model_fields["source_paths"].metadata
        if hasattr(rule, "max_length")
    )
    assert most == prescans.AT_MOST
    assert most <= prescans.KEPT, "a table of that many folders is kept for the page"
    # …and the page says so before it asks: the same number, in its own words.
    page = Path(__file__).parents[1] / "app/web/src/features/imports/manyFolders.ts"
    assert f"export const FOLDERS_AT_MOST = {most};" in page.read_text(encoding="utf-8")

    monkeypatch.setattr(prescans, "AT_MOST", 2)
    go_on = threading.Event()
    real = importing.read_credential

    def read_credential(path):
        go_on.wait(SOON)
        return real(path)

    monkeypatch.setattr(importing, "read_credential", read_credential)
    made = []
    for number in range(3):
        folder = tmp_path / f"delivery-{number}"
        forge_pair(folder, f"1999222000{number}")
        made.append(folder)

    def ask(folder):
        return client.post(
            "/api/v1/imports/prescans",
            json={"source_path": str(folder), "check_proxies": False},
            headers=headers,
        )

    first, second = ask(made[0]), ask(made[1])
    assert (first.status_code, second.status_code) == (202, 202)

    third = ask(made[2])
    assert third.status_code == 409, third.text
    assert third.json()["code"] == "import.too_many_prescans"
    # One that is already being read is still named, not counted again.
    assert ask(made[0]).json()["id"] == first.json()["id"]

    # One fewer, and there is room for it.
    client.delete(f"/api/v1/imports/prescans/{second.json()['id']}", headers=headers)
    assert ask(made[2]).status_code == 202
    go_on.set()
    assert prescans.wait_until_idle(SOON)


def test_the_answer_is_withheld_with_file_read_and_stopping_never_is(
    client, headers, tmp_path, monkeypatch
):
    """What a pre-scan answers is what the files say, so *File Read* withheld after it began
    withholds the answer as it withholds a new pre-scan. Stopping one is never refused: it is
    the request to read no further."""
    from app.server.services import device_permissions

    folder = tmp_path / "delivery"
    forge_pair(folder, "19993330001")
    started = client.post(
        "/api/v1/imports/prescans",
        json={"source_path": str(folder), "check_proxies": False},
        headers=headers,
    ).json()
    assert collected(client, headers, started["id"])["stage"] == "done"

    monkeypatch.setattr(
        device_permissions, "is_capability_granted", lambda name: name != "File Read"
    )

    asked = client.get(f"/api/v1/imports/prescans/{started['id']}", headers=headers)
    assert asked.status_code == 403, asked.text
    stopped = client.delete(f"/api/v1/imports/prescans/{started['id']}", headers=headers)
    assert stopped.status_code == 200, stopped.text
