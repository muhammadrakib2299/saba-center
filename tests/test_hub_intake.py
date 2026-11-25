"""H-20: a client's program sends a batch of sealed account files to the hub.

End to end through the hub's door, as a client's program calls it -- its website token, a fresh
DPoP proof per request -- with the hub connected as its own role (neither superuser nor
`BYPASSRLS`), so row-level security holds as on the server. Skipped without
`SABA_HUB_TEST_DATABASE_URL`, except the two checks that need no database.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.hub import intake
from app.hub.auth.keys import WebsiteKeys
from app.hub.config import HubSettings
from app.hub.db import HubDatabase
from app.hub.main import create_app
from tests.hub_database import as_the_hubs_role, fresh_database, needs_database
from tests.hub_fakes import HUB, Installation, Website

BATCHES = "/hub/v1/intake/batches"


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    # Only the tests marked `needs_database` ask for it, and they are skipped before it is made.
    made = fresh_database()
    yield made
    made.dispose()


@pytest.fixture
def website() -> Website:
    return Website()


@pytest.fixture
def store(tmp_path: Path) -> Path:
    return tmp_path / "intake"


@pytest.fixture
def hub(engine: Engine, website: Website, store: Path) -> Iterator[TestClient]:
    database = HubDatabase(as_the_hubs_role())
    settings = HubSettings(
        jwks_url="https://website.example.test/jwks", public_url=HUB, intake_dir=store
    )
    try:
        with TestClient(
            create_app(settings, keys=WebsiteKeys(website.jwks), database=database)
        ) as client:
            yield client
    finally:
        database.dispose()
        with engine.begin() as connection:
            for table in (
                "intake_files",
                "intake_batches",
                "installations",
                "tenants",
                "proof_ids",
            ):
                connection.execute(text(f"delete from {table}"))


class Client:
    """A client's program: one installation, its tenant, its token's scopes."""

    def __init__(self, hub: TestClient, website: Website, **claims: Any) -> None:
        self.hub, self.website, self.installation = hub, website, Installation()
        self.tenant = str(uuid.uuid4())
        self.claims = {
            "did": f"CL-{uuid.uuid4().hex[:12]}",
            "knd": "client",
            "ten": self.tenant,
            "scope": "hub:intake hub:intake.read",
        } | claims

    def call(self, method: str, path: str, **kwargs: Any) -> Any:
        token = self.website.token(self.installation, **self.claims)
        headers = {
            "Authorization": f"DPoP {token}",
            "DPoP": self.installation.proof(method, HUB + path, token),
            **kwargs.pop("headers", {}),
        }
        return self.hub.request(method, path, headers=headers, **kwargs)

    def open(self, batch_id: uuid.UUID, files: list[bytes], **extra: Any) -> Any:
        manifest = [
            {
                "name": f"f{n:04d}.sealed",
                "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
            for n, data in enumerate(files)
        ]
        return self.call(
            "POST", BATCHES, json={"batch_id": str(batch_id), "files": manifest, **extra}
        )

    def piece(self, batch_id: uuid.UUID, position: int, data: bytes, start: int, total: int) -> Any:
        end = start + len(data) - 1
        return self.call(
            "PUT",
            f"{BATCHES}/{batch_id}/files/{position}",
            content=data,
            headers={"Content-Range": f"bytes {start}-{end}/{total}"},
        )

    def send(self, batch_id: uuid.UUID, position: int, data: bytes, size: int = 4) -> None:
        for start in range(0, len(data), size):
            answer = self.piece(batch_id, position, data[start : start + size], start, len(data))
            assert answer.status_code == 200, answer.text


FILES = [b"sealed-file-number-one", b"sealed two"]


@needs_database
def test_a_batch_is_opened_filled_committed_and_read(
    hub: TestClient, website: Website, store: Path
) -> None:
    client = Client(hub, website)
    batch = uuid.uuid4()

    opened = client.open(batch, FILES, note="From the office")
    assert opened.status_code == 201, opened.text
    assert opened.json()["state"] == "open" and opened.json()["files"]["pending"] == 2
    for position, data in enumerate(FILES):
        client.send(batch, position, data)
    committed = client.call("POST", f"{BATCHES}/{batch}/commit")

    assert committed.status_code == 200, committed.text
    status = client.call("GET", f"{BATCHES}/{batch}").json()
    assert (status["state"], status["files"]["received"], status["note"]) == (
        "received",
        2,
        "From the office",
    )
    assert status["committed_at"] is not None
    kept = sorted((store / "staging" / client.tenant / str(batch)).iterdir())
    assert [path.read_bytes() for path in kept] == FILES
    listed = client.call("GET", BATCHES).json()["batches"]
    assert [row["batch_id"] for row in listed] == [str(batch)]


@needs_database
def test_the_same_batch_sent_twice_is_the_same_batch(hub: TestClient, website: Website) -> None:
    client = Client(hub, website)
    batch = uuid.uuid4()

    assert client.open(batch, FILES).status_code == 201
    again = client.open(batch, FILES)
    other = client.open(batch, [b"something else"])

    assert again.status_code == 200 and again.json()["batch_id"] == str(batch)
    assert other.status_code == 409


@needs_database
def test_a_piece_sent_again_changes_nothing_and_a_gap_is_refused(
    hub: TestClient, website: Website
) -> None:
    client = Client(hub, website)
    batch = uuid.uuid4()
    data = FILES[0]
    client.open(batch, [data])

    first = client.piece(batch, 0, data[:8], 0, len(data))
    again = client.piece(batch, 0, data[:8], 0, len(data))
    gap = client.piece(batch, 0, data[16:], 16, len(data))
    where = client.call("GET", f"{BATCHES}/{batch}/files/0").json()

    assert first.json()["received"] == again.json()["received"] == 8
    assert gap.status_code == 409 and gap.json()["error"]["received"] == 8
    assert where == {
        "position": 0,
        "size": len(data),
        "received": 8,
        "state": "pending",
        "reason": None,
    }


@needs_database
def test_a_file_that_does_not_match_its_hash_is_thrown_away(
    hub: TestClient, website: Website, store: Path
) -> None:
    client = Client(hub, website)
    batch = uuid.uuid4()
    client.open(batch, [FILES[0]])
    forged = b"x" * len(FILES[0])

    answer = client.piece(batch, 0, forged, 0, len(forged))

    assert answer.status_code == 422 and answer.json()["error"]["code"] == "CHECKSUM"
    where = client.call("GET", f"{BATCHES}/{batch}/files/0").json()
    assert (where["received"], where["state"]) == (0, "pending")
    assert not any((store / "staging" / client.tenant / str(batch)).iterdir())
    client.send(batch, 0, FILES[0])
    assert client.call("POST", f"{BATCHES}/{batch}/commit").json()["state"] == "received"


@needs_database
def test_a_batch_is_committed_only_when_every_file_is_there(
    hub: TestClient, website: Website
) -> None:
    client = Client(hub, website)
    batch = uuid.uuid4()
    client.open(batch, FILES)
    client.send(batch, 0, FILES[0])

    early = client.call("POST", f"{BATCHES}/{batch}/commit")

    assert early.status_code == 409
    assert early.json()["error"]["missing"] == [1]
    client.send(batch, 1, FILES[1])
    assert client.call("POST", f"{BATCHES}/{batch}/commit").json()["state"] == "received"
    late = client.piece(batch, 1, FILES[1][:4], 0, len(FILES[1]))
    assert late.status_code == 409 and late.json()["error"]["code"] == "NOT_OPEN"


@needs_database
def test_one_client_neither_sees_nor_touches_anothers_batch(
    hub: TestClient, website: Website
) -> None:
    mine, theirs = Client(hub, website), Client(hub, website)
    batch = uuid.uuid4()
    mine.open(batch, FILES)

    assert theirs.call("GET", f"{BATCHES}/{batch}").status_code == 404
    assert theirs.piece(batch, 0, FILES[0][:4], 0, len(FILES[0])).status_code == 404
    assert theirs.call("POST", f"{BATCHES}/{batch}/commit").status_code == 404
    # The id itself is taken, whoever took it.
    assert theirs.open(batch, FILES).status_code == 409
    assert theirs.call("GET", BATCHES).json()["batches"] == []


@needs_database
def test_a_teams_program_sends_only_with_the_scope(hub: TestClient, website: Website) -> None:
    """D235 reversed D222's "only a client's program sends": the team's desktop sends what it
    imports, for the house (`test_the_hub_takes_a_team_computers_files_for_the_house.py`). It
    is the scope that lets it, and a token of no known kind of program sends nothing."""
    team = Client(hub, website, knd="team", ten=None, scope="hub:events")
    assert team.open(uuid.uuid4(), FILES).status_code == 403
    allowed = Client(hub, website, knd="team", ten=None, scope="hub:intake")
    assert allowed.open(uuid.uuid4(), FILES).status_code == 201


@needs_database
def test_the_limits_hold(
    hub: TestClient, website: Website, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = Client(hub, website)
    monkeypatch.setattr(intake, "MAX_OPEN_BATCHES", 1)
    assert client.open(uuid.uuid4(), FILES).status_code == 201
    assert client.open(uuid.uuid4(), FILES).status_code == 429

    other = Client(hub, website)
    monkeypatch.setattr(intake, "MAX_BATCH_BYTES", 10)
    assert other.open(uuid.uuid4(), FILES).status_code == 413

    monkeypatch.setattr(intake, "MAX_BATCH_BYTES", 2 * 1024**3)
    third = Client(hub, website)
    batch = uuid.uuid4()
    third.open(batch, [FILES[0]])
    monkeypatch.setattr(intake, "MAX_PIECE_BYTES", 4)
    assert third.piece(batch, 0, FILES[0][:8], 0, len(FILES[0])).status_code == 413


@needs_database
def test_an_open_batch_can_be_let_go(hub: TestClient, website: Website, store: Path) -> None:
    client = Client(hub, website)
    batch = uuid.uuid4()
    client.open(batch, FILES)
    client.send(batch, 0, FILES[0])

    gone = client.call("POST", f"{BATCHES}/{batch}/abandon")

    assert gone.status_code == 200 and gone.json()["state"] == "failed"
    assert not (store / "staging" / client.tenant / str(batch)).exists()
    assert client.call("POST", f"{BATCHES}/{batch}/abandon").status_code == 409


def test_a_name_that_is_not_plain_is_refused() -> None:
    with pytest.raises(ValueError):
        intake.FileIn(name="../escape", size=1, sha256="0" * 64)
    with pytest.raises(ValueError):
        intake.BatchIn(
            batch_id=uuid.uuid4(),
            files=[intake.FileIn(name="a", size=1, sha256="0" * 64)] * 2,
        )


def test_a_piece_says_where_it_goes_or_is_refused() -> None:
    assert intake.parse_range("bytes 0-3/10", 4) == (0, 3, 10)
    for header, length in [
        (None, 4),
        ("bytes 0-3/10", 5),
        ("bytes 4-3/10", 0),
        ("bytes 0-10/10", 11),
    ]:
        with pytest.raises(intake.IntakeRefused):
            intake.parse_range(header, length)


@needs_database
def test_a_clients_own_limit_refuses_and_tells_staff(
    hub: TestClient, website: Website, engine: Engine
) -> None:
    client = Client(hub, website)
    assert client.open(uuid.uuid4(), [FILES[0]]).status_code == 201  # the client is met
    with engine.begin() as connection:
        connection.execute(
            text(
                "update tenants set limits = cast(:limits as jsonb) where cast(tenant_id as text) = :tenant"
            ),
            {"limits": '{"files_per_batch": 1, "batches_per_day": 2}', "tenant": client.tenant},
        )

    too_many = client.open(uuid.uuid4(), FILES)
    assert too_many.status_code == 413 and too_many.json()["error"]["code"] == "TOO_MANY_FILES"
    assert client.open(uuid.uuid4(), [FILES[1]]).status_code == 201  # the second today
    daily = client.open(uuid.uuid4(), [FILES[0]])
    assert daily.status_code == 429 and daily.json()["error"]["code"] == "DAILY_LIMIT"

    with engine.connect() as connection:
        kinds = (
            connection.execute(
                text(
                    "select kind from alerts where cast(tenant_id as text) = :tenant order by alert_id"
                ),
                {"tenant": client.tenant},
            )
            .scalars()
            .all()
        )
    assert kinds == ["limit.too_many_files", "limit.daily_limit"]
    # The client raised them, and reads none back.
    database = HubDatabase(as_the_hubs_role())
    try:
        from app.hub.db import as_tenant

        with database.session() as db:
            as_tenant(db, client.tenant)
            assert db.execute(text("select count(*) from alerts")).scalar_one() == 0
    finally:
        database.dispose()


def test_a_clients_limits_are_whole_numbers_under_their_ceilings() -> None:
    assert intake.clean_limits({"files_per_batch": 10, "bytes_per_batch": True, "stranger": 5}) == {
        "files_per_batch": 10
    }
    assert intake.clean_limits({"files_per_batch": 10**9}) == {}
    assert intake.clean_limits("not a dict") == {}


def test_neither_side_adds_to_commits_or_lets_go_the_others_batch() -> None:
    """A client's program reads what center handed over for that client (D226), and center
    reads what the client's program sent. Neither writes to the other's: center removes its
    own copy of a delivery on the strength of a batch being whole, so nobody else may let one
    of its batches go. Every team computer sends for the one house, and sees only its own."""
    from types import SimpleNamespace

    tenant = uuid.uuid4()
    clients = intake.Sender(tenant=tenant, installation_id="CL-1", account_id=uuid.uuid4())
    centers = intake.Sender(tenant=tenant, source="center", name="key:ab12")
    desk = intake.Sender(tenant=tenant, source="team", installation_id="DV-1", account_id=tenant)
    from_center = SimpleNamespace(source="center", installation_id=None)
    from_client = SimpleNamespace(source="client", installation_id="CL-1")
    from_a_desk = SimpleNamespace(source="team", installation_id="DV-1")
    from_another = SimpleNamespace(source="team", installation_id="DV-2")

    assert intake._its_own(from_center, clients) is True, "it is read"
    assert intake._its_own(from_center, clients, writing=True) is False
    assert intake._its_own(from_client, centers) is True
    assert intake._its_own(from_client, centers, writing=True) is False
    assert intake._its_own(from_client, clients, writing=True) is True
    assert intake._its_own(from_center, centers, writing=True) is True
    assert intake._its_own(from_a_desk, desk, writing=True) is True
    assert intake._its_own(from_another, desk) is False
    assert intake._its_own(from_client, desk) is False
