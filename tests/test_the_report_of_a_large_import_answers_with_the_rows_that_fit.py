"""The report of a large import answers with the rows that fit, and counts all of them (D264).

``GET /imports/{id}/report`` is asked for by the page the moment an import ends, and again by
every page that opens while its health scan runs. It built one object for every file the
import had met and answered with a line for each: for a folder of 40,000 pairs, forty thousand
rows read in whole to add up the countries, three and a half megabytes of answer, and a dialog
that drew a table row for each of them.

The counts are of the whole import, worked out by the database. The rows are for reading: at
most ``REPORT_ROWS`` of them, those that need a person first, and the answer says how many it
left out. Every row is still in the spreadsheet (``report.csv``), which is what a list of
forty thousand lines is for.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from app.server.domain.states import ImportItemOutcome
from app.server.infra.db import session_scope
from app.server.infra.models import ImportItem, ImportRun, utcnow
from app.server.main import create_app

LOCAL = {"host": "127.0.0.1:8765"}


@pytest.fixture
def client():
    from app.server.schema import ensure_schema

    ensure_schema()
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


@pytest.fixture
def headers(client) -> dict:
    from app.server.services import api_keys

    with session_scope() as session:
        token = api_keys.mint(session, name="importer", scopes=["imports.run"]).token
    return {**LOCAL, "x-api-key": token}


def an_import(*, taken_in: int, already_held: int, broken: int, completed: int = 0) -> int:
    """An import that met this many files of each sort, the broken ones scattered through it
    as a folder scatters them, and the countries of what it took in split between two."""
    outcomes = (
        [ImportItemOutcome.IMPORTED] * taken_in
        + [ImportItemOutcome.DUPLICATE] * already_held
        + [ImportItemOutcome.RESOLVED] * completed
    )
    # A broken file after every third of the others, until they are used up.
    met: list[ImportItemOutcome] = []
    left = broken
    for index, outcome in enumerate(outcomes):
        met.append(outcome)
        if left and index % 3 == 2:
            met.append(ImportItemOutcome.QUARANTINED)
            left -= 1
    met += [ImportItemOutcome.QUARANTINED] * left

    with session_scope() as session:
        run = ImportRun(
            source_path="D:\\deliveries\\large",
            started_at=utcnow(),
            finished_at=utcnow(),
            found_pairs=len(met),
            imported=taken_in,
            duplicates_skipped=already_held,
            quarantined=broken,
            orphans_resolved=completed,
        )
        session.add(run)
        session.flush()
        for index, outcome in enumerate(met):
            arrived = outcome in (ImportItemOutcome.IMPORTED, ImportItemOutcome.RESOLVED)
            session.add(
                ImportItem(
                    import_id=run.id,
                    phone=f"1999555{index:04d}",
                    outcome=outcome,
                    detail="no sidecar" if outcome is ImportItemOutcome.QUARANTINED else None,
                    country_iso=("US" if index % 4 else "GB") if arrived else None,
                )
            )
        return run.id


def test_a_small_import_is_reported_whole_and_in_the_order_it_was_met(client, headers):
    import_id = an_import(taken_in=6, already_held=2, broken=2)

    body = client.get(f"/api/v1/imports/{import_id}/report", headers=headers).json()

    assert len(body["items"]) == 10
    assert body["items_left_out"] == 0
    # As the folder was read: a broken file after every third of the others.
    assert [item["outcome"] for item in body["items"]] == [
        "imported",
        "imported",
        "imported",
        "quarantined",
        "imported",
        "imported",
        "imported",
        "quarantined",
        "duplicate",
        "duplicate",
    ]


def test_a_large_import_answers_with_the_rows_that_fit_those_that_need_a_person_first(
    client, headers, monkeypatch
):
    from app.server.api.routes import imports as route

    monkeypatch.setattr(route, "REPORT_ROWS", 6)
    import_id = an_import(taken_in=20, already_held=6, broken=4)

    body = client.get(f"/api/v1/imports/{import_id}/report", headers=headers).json()

    assert len(body["items"]) == 6
    assert body["items_left_out"] == 24
    # Every file that needs a person is there, and first; the rest follow in the folder's order.
    assert [item["outcome"] for item in body["items"]] == [
        "quarantined",
        "quarantined",
        "quarantined",
        "quarantined",
        "imported",
        "imported",
    ]
    assert all(item["detail"] == "no sidecar" for item in body["items"][:4])


def test_the_counts_are_of_the_whole_import_whatever_was_left_out(client, headers, monkeypatch):
    from app.server.api.routes import imports as route

    import_id = an_import(taken_in=20, already_held=6, broken=4, completed=2)
    whole = client.get(f"/api/v1/imports/{import_id}/report", headers=headers).json()

    monkeypatch.setattr(route, "REPORT_ROWS", 3)
    part = client.get(f"/api/v1/imports/{import_id}/report", headers=headers).json()

    assert len(part["items"]) == 3
    assert part["items_left_out"] == 29
    for said in ("found", "imported", "duplicates_skipped", "quarantined", "orphans_resolved"):
        assert part[said] == whole[said]
    # What arrived, by country, the largest first: counted by the database, of every row.
    assert sum(whole["by_country"].values()) == 22
    assert list(whole["by_country"]) == ["US", "GB"]
    assert part["by_country"] == whole["by_country"]


def test_the_report_builds_no_row_to_count_it(client, headers):
    """Forty thousand objects to add up two countries was most of what this cost: the answer
    is columns, read as columns."""
    import_id = an_import(taken_in=30, already_held=4, broken=2)
    built: list[int] = []

    def note(target, _context) -> None:
        built.append(target.id)

    event.listen(ImportItem, "load", note)
    try:
        body = client.get(f"/api/v1/imports/{import_id}/report", headers=headers).json()
    finally:
        event.remove(ImportItem, "load", note)

    assert len(body["items"]) == 36
    assert built == [], f"{len(built)} rows were read in whole to be reported"


def test_the_spreadsheet_still_has_every_row(client, headers, monkeypatch):
    from app.server.api.routes import imports as route

    monkeypatch.setattr(route, "REPORT_ROWS", 3)
    import_id = an_import(taken_in=20, already_held=6, broken=4)

    sheet = client.get(f"/api/v1/imports/{import_id}/report.csv", headers=headers)

    assert sheet.status_code == 200
    assert len(sheet.text.strip().splitlines()) == 1 + 30
