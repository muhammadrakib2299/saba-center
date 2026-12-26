"""A batch has one ID, five digits, never another batch's, and the same one everywhere (D270).

The owner, 2026-12-26: *"in first column rename keep Batch ID and the batch id always unique and
5 digit of numeric value, so every batch id should be 5 digit"*. Imports were ``#1`` and ``#2``.
"""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.server.domain.batches import FIRST_BATCH, batch_id
from app.server.domain.states import Availability, Liveness
from app.server.infra.db import session_scope
from app.server.infra.models import Account, ImportRun, utcnow
from app.server.main import create_app
from app.server.schema import ensure_schema

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def client():
    ensure_schema()
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


@pytest.fixture
def headers(client) -> dict:
    from app.server.services import api_keys

    with session_scope() as session:
        token = api_keys.mint(session, name="reader", scopes=["imports.run"]).token
    return {"host": "127.0.0.1:8765", "x-api-key": token}


@pytest.fixture
def two_batches(client) -> list[int]:
    made = []
    with session_scope() as session:
        for number in (1, 2):
            run = ImportRun(
                source_path=f"D:\\deliveries\\{number}",
                started_at=utcnow(),
                finished_at=utcnow(),
                found_pairs=1,
                imported=1,
            )
            session.add(run)
            session.flush()
            session.add(
                Account(
                    phone=f"57300123000{number}",
                    vault_path=f"57300123000{number}",
                    liveness=Liveness.ALIVE,
                    availability=Availability.SELLABLE,
                    import_id=run.id,
                )
            )
            made.append(run.id)
    return made


def test_an_id_is_five_digits_and_no_two_batches_share_one() -> None:
    ids = [batch_id(run) for run in range(1, 5_000)]
    assert all(re.fullmatch(r"[1-9]\d{4}", str(one)) for one in ids)
    assert len(set(ids)) == len(ids)
    assert ids == sorted(ids), "a later batch has a higher ID"


def test_the_first_ninety_thousand_have_five_digits() -> None:
    assert batch_id(1) == 10_001
    assert batch_id(89_999) == 99_999


def test_the_history_and_the_report_say_it(client, headers, two_batches) -> None:
    rows = client.get("/api/v1/imports", headers=headers).json()
    assert {row["id"]: row["batch_id"] for row in rows} == {n: batch_id(n) for n in two_batches}
    report = client.get(f"/api/v1/imports/{two_batches[0]}/report", headers=headers).json()
    assert report["batch_id"] == batch_id(two_batches[0])


def test_the_files_say_it(client, headers, two_batches) -> None:
    sent = client.get(f"/api/v1/imports/{two_batches[1]}/report.csv", headers=headers)
    name = f"batch-{batch_id(two_batches[1])}-report.csv"
    assert name in sent.headers["content-disposition"]
    stock = client.get("/api/v1/accounts/export.csv", headers=headers).text.lstrip("\ufeff")
    rows = list(csv.DictReader(io.StringIO(stock)))
    assert {row["batch_id"] for row in rows} == {str(batch_id(n)) for n in two_batches}


def test_inventorys_filter_says_it(client, headers, two_batches) -> None:
    found = client.get("/api/v1/accounts/facets", headers=headers).json()["imports"]
    assert {o["value"]: o["label"] for o in found} == {
        str(n): f"Batch {batch_id(n)}" for n in two_batches
    }


def test_the_page_counts_from_the_same_number() -> None:
    rule = (ROOT / "app/web/src/components/batchId.ts").read_text(encoding="utf-8")
    assert f"FIRST_BATCH = {FIRST_BATCH:_}" in rule


def test_no_screen_names_a_batch_by_its_row() -> None:
    """`#2` was the row's own number, in eight places. One left behind names a batch that the
    history does not."""
    said = re.compile(r"#\$?\{[^}]*(?:import_id|importId|imported_as)\b|[Ii]mport #|[Bb]atch #")
    found = [
        f"{path.relative_to(ROOT).as_posix()}:{number}"
        for path in sorted((ROOT / "app/web/src").rglob("*.ts*"))
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if said.search(line) and not line.lstrip().startswith(("*", "//", "/*"))
    ]
    assert found == []
