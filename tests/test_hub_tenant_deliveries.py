"""HB-18: a client's own deliveries, read by the website on the client's behalf (D226).

The website signs each read with its published key, naming the one tenant it asks about; the
hub answers that tenant's batches and totals, read as that tenant, and refuses anything else --
another key, another type, another audience, a read that lives long, one used before. The
assertion checks run without a database; the reads through the door run on PostgreSQL as the
hub's own role (`tests/hub_database.py`), skipped without `SABA_HUB_TEST_DATABASE_URL`.
"""

from __future__ import annotations

import hashlib
import time
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.hub.auth.dpop import MemoryReplayStore
from app.hub.auth.errors import Refused
from app.hub.auth.keys import WebsiteKeys
from app.hub.config import HubSettings
from app.hub.db import HubDatabase
from app.hub.main import create_app
from app.hub.on_behalf import verify_read
from tests.hub_database import as_the_hubs_role, fresh_database, needs_database
from tests.hub_fakes import AUDIENCE, HUB, ISSUER, Installation, Website

READ = "/hub/v1/tenant/deliveries"


@pytest.fixture
def website() -> Website:
    return Website()


def check(website: Website, assertion: str, replay: MemoryReplayStore | None = None) -> Any:
    return verify_read(
        assertion,
        keys=WebsiteKeys(website.jwks),
        issuer=ISSUER,
        audience=AUDIENCE,
        replay=replay if replay is not None else MemoryReplayStore(),
    )


# ------------------------------------------------------------------ the assertion


def test_a_genuine_read_names_its_tenant_and_is_taken_once(website: Website) -> None:
    tenant = str(uuid.uuid4())
    assertion = website.tenant_read(tenant)
    replay = MemoryReplayStore()

    assert str(check(website, assertion, replay).tenant) == tenant
    with pytest.raises(Refused):
        check(website, assertion, replay)


@pytest.mark.parametrize(
    ("changes", "headers"),
    [
        ({"aud": "saba-center/saba_mobela"}, None),  # a token's audience, not the hub's
        ({"iss": "somebody-else"}, None),
        ({"scope": "deliveries.write"}, None),
        ({"scope": None}, None),
        ({"ten": "not-a-uuid"}, None),
        ({"ten": None}, None),
        ({"jti": "short"}, None),
        ({"jti": None}, None),
        # Times are seconds from when the test runs, not from when it was collected.
        ({"exp": -30}, None),
        ({"exp": 600}, None),  # longer than a read needs
        ({"iat": 60, "exp": 90}, None),  # the future
        ({}, {"typ": "at+jwt"}),  # a program's token is no read
        ({}, {"typ": "revocations+jwt"}),
    ],
)
def test_a_read_that_is_not_one_for_the_hub_is_refused(
    website: Website, changes: dict[str, Any], headers: dict[str, Any] | None
) -> None:
    now = int(time.time())
    timed = {
        name: now + value if name in ("iat", "exp") else value for name, value in changes.items()
    }
    with pytest.raises(Refused):
        check(website, website.tenant_read(str(uuid.uuid4()), headers=headers, **timed))


def test_a_read_signed_by_anyone_but_the_website_is_refused(website: Website) -> None:
    forged = website.tenant_read(str(uuid.uuid4()), key=Ed25519PrivateKey.generate())
    with pytest.raises(Refused):
        check(website, forged)


def test_without_a_database_a_genuine_read_is_answered_unavailable(website: Website) -> None:
    settings = HubSettings(jwks_url="https://website.example.test/jwks", public_url=HUB)
    with TestClient(create_app(settings, keys=WebsiteKeys(website.jwks))) as hub:
        answer = hub.get(
            READ, headers={"Authorization": f"Bearer {website.tenant_read(str(uuid.uuid4()))}"}
        )
    assert answer.status_code == 503


# ------------------------------------------------------------------ through the door


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    made = fresh_database()
    yield made
    made.dispose()


@pytest.fixture
def hub(engine: Engine, website: Website, tmp_path) -> Iterator[TestClient]:
    database = HubDatabase(as_the_hubs_role())
    settings = HubSettings(
        jwks_url="https://website.example.test/jwks", public_url=HUB, intake_dir=tmp_path / "in"
    )
    try:
        with TestClient(
            create_app(settings, keys=WebsiteKeys(website.jwks), database=database)
        ) as client:
            yield client
    finally:
        database.dispose()
        with engine.begin() as connection:
            connection.execute(text("set local session_replication_role = replica"))
            for table in ("intake_files", "intake_batches", "installations", "tenants"):
                connection.execute(text(f"delete from {table}"))
            connection.execute(text("delete from proof_ids"))


class Client:
    """A client's program sending one small batch through the intake, as the app does."""

    def __init__(self, hub: TestClient, website: Website) -> None:
        self.hub, self.website, self.installation = hub, website, Installation()
        self.tenant = str(uuid.uuid4())
        self.claims = {
            "did": f"DV-{uuid.uuid4().hex[:12]}",
            "knd": "client",
            "ten": self.tenant,
            "scope": "hub:intake hub:intake.read",
        }

    def call(self, method: str, path: str, **kwargs: Any) -> Any:
        token = self.website.token(self.installation, **self.claims)
        headers = {
            "Authorization": f"DPoP {token}",
            "DPoP": self.installation.proof(method, HUB + path, token),
            **kwargs.pop("headers", {}),
        }
        return self.hub.request(method, path, headers=headers, **kwargs)

    def send(self, note: str, *, commit: bool = True) -> str:
        batch, data = str(uuid.uuid4()), f"sealed {note}".encode()
        manifest = [
            {"name": "f00000.sealed", "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        ]
        opened = self.call(
            "POST",
            "/hub/v1/intake/batches",
            json={"batch_id": batch, "files": manifest, "note": note},
        )
        assert opened.status_code == 201, opened.text
        put = self.call(
            "PUT",
            f"/hub/v1/intake/batches/{batch}/files/0",
            content=data,
            headers={"Content-Range": f"bytes 0-{len(data) - 1}/{len(data)}"},
        )
        assert put.status_code == 200, put.text
        if commit:
            assert self.call("POST", f"/hub/v1/intake/batches/{batch}/commit").status_code == 200
        return batch


def read(hub: TestClient, website: Website, tenant: str, **params: Any) -> Any:
    return hub.get(
        READ, params=params, headers={"Authorization": f"Bearer {website.tenant_read(tenant)}"}
    )


@needs_database
def test_a_client_sees_its_own_deliveries_and_nobody_elses(
    hub: TestClient, website: Website
) -> None:
    one, two = Client(hub, website), Client(hub, website)
    first = one.send("first")
    second = one.send("second", commit=False)
    two.send("someone else's")

    answer = read(hub, website, one.tenant)

    assert answer.status_code == 200
    assert answer.headers["cache-control"] == "no-store"
    body = answer.json()
    assert [batch["batch_id"] for batch in body["batches"]] == [second, first]
    assert [batch["state"] for batch in body["batches"]] == ["open", "received"]
    assert body["batches"][1]["note"] == "first"
    assert body["totals"] == {
        "batches": 2,
        "files": 2,
        "accepted": 0,
        "duplicate": 0,
        "rejected": 0,
        "quarantined": 0,
        "held": 0,
    }
    assert [batch["note"] for batch in read(hub, website, two.tenant).json()["batches"]] == [
        "someone else's"
    ]


@needs_database
def test_a_client_who_sent_nothing_sees_nothing(hub: TestClient, website: Website) -> None:
    body = read(hub, website, str(uuid.uuid4())).json()
    assert body["batches"] == []
    assert body["totals"]["batches"] == 0


@needs_database
def test_a_read_is_answered_once_and_only_to_the_website(hub: TestClient, website: Website) -> None:
    client = Client(hub, website)
    client.send("x")
    assertion = {"Authorization": f"Bearer {website.tenant_read(client.tenant)}"}

    assert hub.get(READ, headers=assertion).status_code == 200
    assert hub.get(READ, headers=assertion).status_code == 401
    assert hub.get(READ).status_code == 401
    program_token = website.token(client.installation, **client.claims)
    assert hub.get(READ, headers={"Authorization": f"Bearer {program_token}"}).status_code == 401
    assert hub.get(READ, headers={"Authorization": f"DPoP {program_token}"}).status_code == 401
    assert read(hub, website, client.tenant, limit=51).status_code == 422
    assert len(read(hub, website, client.tenant, limit=1).json()["batches"]) == 1
