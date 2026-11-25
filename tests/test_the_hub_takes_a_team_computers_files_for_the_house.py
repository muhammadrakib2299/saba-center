"""H-35, D235: the hub takes what a team member's desktop imported (the owner, 25 Nov 2026).

He asked that when a team member imports account files with the desktop program, "the imports
record and imports account files must be upload in the database". Until now only a client's
program sent files (D222), and every tenant at the hub was a client.

Through the hub's own door, as the desktop calls it -- a team token, a fresh DPoP proof per
request -- with the hub as its own role, and the hub's real worker opening what was sent.

Held:

- **a team computer's batch is the house's**: one tenant that is nobody's website account, made
  by the hub the first time it is needed, and there is one however many computers send;
- **what it sent is that computer's**: each account the worker keeps is assigned to the sending
  computer from the start -- it imported the account and holds its session -- and its
  assignments say which batch and place each came from;
- **a desktop sees only its own batches**, though every desktop sends for the one house;
- **the token must say it may**: a team token without the intake scope is refused;
- **staff can stop it**: a suspended house takes nothing, and says so;
- **a client's batch is still its own**, exactly as before.
"""

from __future__ import annotations

import base64
import hashlib
import json
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PublicKey
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.hub import house, leases, make_keys, worker
from app.hub.auth.keys import WebsiteKeys
from app.hub.config import HubSettings
from app.hub.db import HubDatabase
from app.hub.intake import IntakeStore
from app.hub.main import create_app
from app.hub.sealing import bundle, seal
from tests.hub_database import as_the_hubs_role, fresh_database, needs_database
from tests.hub_fakes import HUB, Installation, Website

pytestmark = needs_database

BATCHES = "/hub/v1/intake/batches"
SESSION = b"SQLite format 3\x00" + b"\x01" * 48
MAY_SEND = "hub:events hub:assignments hub:intake hub:intake.read"


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    made = fresh_database()
    yield made
    made.dispose()


@pytest.fixture(scope="module")
def keys() -> dict[str, str]:
    return dict(line.split("=", 1) for line in make_keys.made(set()))


@pytest.fixture
def setup(engine: Engine, keys: dict[str, str], tmp_path: Path) -> Iterator[dict[str, Any]]:
    website = Website()
    database = HubDatabase(as_the_hubs_role())
    settings = HubSettings(
        jwks_url="https://website.example.test/jwks",
        public_url=HUB,
        database_url=None,
        intake_dir=tmp_path / "intake",
        files_dir=tmp_path / "files",
        intake_public_key=keys["HUB_INTAKE_PUBLIC_KEY"],
        intake_private_key=keys["HUB_INTAKE_PRIVATE_KEY"],
        signing_key=keys["HUB_SIGNING_KEY"],
        master_key=keys["HUB_MASTER_KEY"],
        blind_key=keys["HUB_BLIND_KEY"],
    )
    app = create_app(settings, keys=WebsiteKeys(website.jwks), database=database)
    try:
        with TestClient(app) as client:
            yield {
                "hub": client,
                "website": website,
                "database": database,
                "settings": settings,
                "engine": engine,
            }
    finally:
        database.dispose()
        with engine.begin() as connection:
            connection.execute(text("set local session_replication_role = replica"))
            for table in (
                "alerts",
                "leases",
                "accounts",
                "intake_files",
                "intake_batches",
                "installations",
                "tenants",
                "proof_ids",
            ):
                connection.execute(text(f"delete from {table}"))


class Program:
    """A program at the hub's door: the team's desktop unless it is said to be a client's."""

    def __init__(self, setup: dict[str, Any], **claims: Any) -> None:
        self.setup, self.installation = setup, Installation()
        self.claims = {
            "did": f"DV-{uuid.uuid4().hex[:12]}",
            "knd": "team",
            "scope": MAY_SEND,
            "sid": str(uuid.uuid4()),
        } | claims

    @property
    def did(self) -> str:
        return str(self.claims["did"])

    def call(self, method: str, path: str, **kwargs: Any) -> Any:
        token = self.setup["website"].token(self.installation, **self.claims)
        headers = {
            "Authorization": f"DPoP {token}",
            "DPoP": self.installation.proof(method, HUB + path, token),
            **kwargs.pop("headers", {}),
        }
        return self.setup["hub"].request(method, path, headers=headers, **kwargs)

    def sealed(self, phones: list[str]) -> list[bytes]:
        """Each number's files, bundled and sealed to the hub's intake key as the desktop does."""
        answer = self.call("GET", "/hub/v1/intake/key")
        assert answer.status_code == 200, answer.text
        raw = answer.json()["public_key"]
        key = X25519PublicKey.from_public_bytes(
            base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
        )
        return [
            seal(
                bundle(
                    [
                        (f"{phone}.session", SESSION),
                        (f"{phone}.json", json.dumps({"phone": phone}).encode()),
                    ]
                ),
                key,
                answer.json()["kid"],
            )
            for phone in phones
        ]

    def open(self, batch: uuid.UUID, blobs: list[bytes]) -> Any:
        return self.call(
            "POST",
            BATCHES,
            json={
                "batch_id": str(batch),
                "files": [
                    {
                        "name": f"{place:06d}",
                        "size": len(blob),
                        "sha256": hashlib.sha256(blob).hexdigest(),
                    }
                    for place, blob in enumerate(blobs)
                ],
            },
        )

    def deliver(self, blobs: list[bytes]) -> uuid.UUID:
        batch = uuid.uuid4()
        opened = self.open(batch, blobs)
        assert opened.status_code == 201, opened.text
        for place, blob in enumerate(blobs):
            sent = self.call(
                "PUT",
                f"{BATCHES}/{batch}/files/{place}",
                content=blob,
                headers={"Content-Range": f"bytes 0-{len(blob) - 1}/{len(blob)}"},
            )
            assert sent.status_code == 200, sent.text
        assert self.call("POST", f"{BATCHES}/{batch}/commit").json()["state"] == "received"
        return batch


def _work(setup: dict[str, Any]) -> dict[str, int]:
    claimed = worker.claim(setup["database"])
    assert claimed is not None, "no batch waits for the worker"
    batch, tenant = claimed
    settings = setup["settings"]
    return worker.process(
        setup["database"],
        batch,
        tenant,
        IntakeStore(settings.intake_dir),
        worker.FileStore(settings.files_dir),
        worker.WorkerKeys.from_settings(settings),
    )


def _rows(setup: dict[str, Any], sql: str, **params: Any) -> list[Any]:
    with setup["engine"].connect() as connection:
        return list(connection.execute(text(sql), params).all())


def _houses(setup: dict[str, Any]) -> list[Any]:
    return _rows(
        setup,
        "select cast(tenant_id as text) as id, status, limits from tenants where kind = 'house'",
    )


# ------------------------------------------------------------------ the house's, and the computer's


def test_a_team_computers_batch_is_the_houses_and_its_accounts_are_that_computers(
    setup: dict[str, Any],
) -> None:
    desk = Program(setup)
    assert _houses(setup) == [], "there is no house until a team computer sends"

    batch = desk.deliver(desk.sealed(["8801711000001", "8801711000002"]))

    (made,) = _houses(setup)
    assert (made.status, made.limits) == ("active", house.LIMITS)
    (row,) = _rows(
        setup,
        "select cast(tenant_id as text) as tenant, source, sender, installation_id "
        "from intake_batches where batch_id = :batch",
        batch=batch,
    )
    assert (row.tenant, row.source, row.sender, row.installation_id) == (
        made.id,
        "team",
        None,
        desk.did,
    )

    assert _work(setup) == {"accepted": 2, "duplicate": 0, "rejected": 0, "quarantined": 0}

    kept = _rows(
        setup,
        "select cast(tenant_id as text) as tenant, state, assigned_installation, assigned_by, "
        "position from accounts order by position",
    )
    assert [(a.tenant, a.state, a.assigned_installation, a.assigned_by) for a in kept] == [
        (made.id, "available", desk.did, "import"),
        (made.id, "available", desk.did, "import"),
    ]
    # The desktop is told which of its own imports each one is: the batch and the place in it.
    listed = desk.call("GET", "/hub/v1/assignments").json()["items"]
    assert sorted((item["batch_id"], item["position"], item["assigned_by"]) for item in listed) == [
        (str(batch), 0, "import"),
        (str(batch), 1, "import"),
    ]


def test_every_team_computer_sends_for_the_one_house_and_sees_only_its_own(
    setup: dict[str, Any],
) -> None:
    first, second = Program(setup), Program(setup)
    mine = first.deliver(first.sealed(["8801711000003"]))
    theirs = second.deliver(second.sealed(["8801711000004"]))

    assert len(_houses(setup)) == 1
    assert {
        row.tenant
        for row in _rows(setup, "select cast(tenant_id as text) as tenant from intake_batches")
    } == {_houses(setup)[0].id}

    assert first.call("GET", f"{BATCHES}/{mine}").status_code == 200
    assert first.call("GET", f"{BATCHES}/{theirs}").status_code == 404
    assert first.call("POST", f"{BATCHES}/{theirs}/commit").status_code == 404
    assert first.call("POST", f"{BATCHES}/{theirs}/abandon").status_code == 404
    assert [b["batch_id"] for b in first.call("GET", BATCHES).json()["batches"]] == [str(mine)]
    # Another desktop's batch id is taken, and is not handed over by saying it again.
    blobs = second.sealed(["8801711000004"])
    assert first.open(theirs, blobs).status_code == 409

    _work(setup)
    _work(setup)
    assert [
        item["batch_id"] for item in first.call("GET", "/hub/v1/assignments").json()["items"]
    ] == [str(mine)]


def test_an_imported_account_stays_on_the_desk_that_imported_it(
    setup: dict[str, Any], engine: Engine
) -> None:
    """Its session is on that desk and in use there. Staff neither give it to another computer
    nor take it off that one -- until the desk is signed out for good, when what it held is
    theirs to place again."""
    desk, other = Program(setup), Program(setup)
    desk.deliver(desk.sealed(["8801711000008", "8801711000009"]))
    _work(setup)
    assert other.call("GET", "/hub/v1/assignments").json()["items"] == []  # met by the hub
    ids = [row.id for row in _rows(setup, "select cast(account_id as text) as id from accounts")]

    with setup["database"].session() as db:
        moved = leases.assign(db, ids, other.did, "user:1")
        taken = leases.unassign(db, ids)
        db.commit()

    assert (moved, taken) == (
        {"assigned": 0, "skipped": 2},
        {"unassigned": 0, "skipped": 2},
    )
    assert {
        row.holder for row in _rows(setup, "select assigned_installation as holder from accounts")
    } == {desk.did}

    with engine.begin() as connection:
        connection.execute(
            text(
                "update installations set state = 'revoked', revoked_at = now(), "
                "revoke_reason = 'retired' where installation_id = :did"
            ),
            {"did": desk.did},
        )
    with setup["database"].session() as db:
        moved = leases.assign(db, ids, other.did, "user:1")
        db.commit()

    assert moved == {"assigned": 2, "skipped": 0}
    assert {
        (row.holder, row.by)
        for row in _rows(
            setup, "select assigned_installation as holder, assigned_by as by from accounts"
        )
    } == {(other.did, "user:1")}


def test_a_number_with_no_country_is_kept_and_fails_nothing(setup: dict[str, Any]) -> None:
    """+888 is Telegram's own range of numbers, and no country's. The phone library calls its
    region "001", which is no country code and does not fit the column for one: the insert
    failed, and with it the whole batch, every time it was sent."""
    desk = Program(setup)
    desk.deliver(desk.sealed(["88801234567", "8801711000010"]))

    assert _work(setup) == {"accepted": 2, "duplicate": 0, "rejected": 0, "quarantined": 0}
    assert sorted((row.country or "-") for row in _rows(setup, "select country from accounts")) == [
        "-",
        "BD",
    ]


def test_a_desks_finished_accounts_leave_its_list_and_are_found_by_batch(
    setup: dict[str, Any],
) -> None:
    """Every account a desk imports is assigned to it, for good. Its list of work was cut at
    the 5,000 oldest whatever their state, so a desk that had sold 5,000 saw nothing newer.
    The list is now what is still to be worked; a desk finds its own imports by batch."""
    desk = Program(setup)
    batch = desk.deliver(desk.sealed(["8801711000011", "8801711000012"]))
    _work(setup)
    first, _second = desk.call("GET", "/hub/v1/assignments").json()["items"]
    lease = desk.call("POST", "/hub/v1/leases", json={"account_id": first["account_id"]}).json()
    done = desk.call(
        "POST",
        f"/hub/v1/leases/{lease['lease_id']}/complete",
        json={"fencing": lease["fencing"], "outcome": "done"},
    )
    assert done.status_code == 200, done.text

    to_work = desk.call("GET", "/hub/v1/assignments").json()["items"]
    of_the_batch = desk.call("GET", f"/hub/v1/assignments?batch={batch}").json()["items"]

    assert [item["state"] for item in to_work] == ["available"]
    assert sorted(item["state"] for item in of_the_batch) == ["available", "done"]
    assert desk.call("GET", f"/hub/v1/assignments?batch={uuid.uuid4()}").json()["items"] == []
    other = Program(setup)
    assert other.call("GET", f"/hub/v1/assignments?batch={batch}").json()["items"] == []


# ------------------------------------------------------------------ who may, and who may stop it


def test_a_team_token_without_the_scope_sends_nothing(setup: dict[str, Any]) -> None:
    quiet = Program(setup, scope="hub:events hub:assignments")

    assert quiet.call("GET", "/hub/v1/intake/key").status_code == 403
    assert quiet.open(uuid.uuid4(), [b"sealed"]).status_code == 403
    assert _houses(setup) == [], "a refused computer makes no house"


def test_a_suspended_house_takes_nothing_and_says_so(setup: dict[str, Any], engine: Engine) -> None:
    desk = Program(setup)
    blobs = desk.sealed(["8801711000005"])
    desk.deliver(blobs)
    with engine.begin() as connection:
        connection.execute(text("update tenants set status = 'suspended' where kind = 'house'"))

    refused = desk.open(uuid.uuid4(), blobs)

    assert refused.status_code == 403
    assert refused.json()["error"] == {
        "code": "SUSPENDED",
        "message": "The team's own store is suspended at the hub.",
    }


def test_a_clients_batch_is_still_the_clients(setup: dict[str, Any]) -> None:
    tenant = str(uuid.uuid4())
    client = Program(
        setup,
        did=f"CL-{uuid.uuid4().hex[:12]}",
        knd="client",
        ten=tenant,
        scope="hub:intake hub:intake.read",
    )
    desk = Program(setup)
    desk.deliver(desk.sealed(["8801711000006"]))

    batch = client.deliver(client.sealed(["8801711000007"]))

    (row,) = _rows(
        setup,
        "select cast(tenant_id as text) as tenant, source from intake_batches where batch_id = :b",
        b=batch,
    )
    assert (row.tenant, row.source) == (tenant, "client")
    _work(setup)
    _work(setup)
    (kept,) = _rows(
        setup,
        "select assigned_installation from accounts where cast(tenant_id as text) = :t",
        t=tenant,
    )
    assert kept.assigned_installation is None, "a client's account is assigned by staff, as before"
    # And neither sees the other's batches.
    assert [b["batch_id"] for b in client.call("GET", BATCHES).json()["batches"]] == [str(batch)]
