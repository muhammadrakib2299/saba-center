"""H-31: a leased account's file goes to its holder alone (the spec's 6.4, step 4).

The file at the hub is ciphertext under its own data key, wrapped by the master key (D223). The
holder registers a delivery key; the worker step seals the data key to it; the door serves the
ciphertext and the sealed key -- which only the holder's private half opens. On PostgreSQL as the
hub's own role (`tests/hub_database.py`); skipped without `SABA_HUB_TEST_DATABASE_URL`.
"""

from __future__ import annotations

import base64
import os
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app.hub.auth.keys import WebsiteKeys
from app.hub.config import HubSettings
from app.hub.db import HubDatabase
from app.hub.delivery import delivery_key_id, wrap_pending
from app.hub.main import create_app
from app.hub.sealing import (
    MasterKey,
    SealError,
    b64,
    bundle,
    decrypt_file,
    encrypt_file,
    sealed_kid,
    unbundle,
    unseal,
    x25519_public_raw,
)
from tests.hub_database import as_the_hubs_role, fresh_database, needs_database
from tests.hub_fakes import HUB, Installation, Website

pytestmark = needs_database

MASTER = MasterKey("m1", os.urandom(32))
FILES = [
    ("905370000445.session", b"SQLite format 3\x00" + os.urandom(2000)),
    ("905370000445.json", b'{"a": 1}'),
]


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    made = fresh_database()
    yield made
    made.dispose()


@pytest.fixture
def website() -> Website:
    return Website()


@pytest.fixture
def database(engine: Engine) -> Iterator[HubDatabase]:
    made = HubDatabase(as_the_hubs_role())
    try:
        yield made
    finally:
        made.dispose()
        with engine.begin() as connection:
            connection.execute(text("set local session_replication_role = replica"))
            for table in (
                "leases",
                "accounts",
                "intake_files",
                "intake_batches",
                "device_cursors",
                "installations",
                "tenants",
                "proof_ids",
            ):
                connection.execute(text(f"delete from {table}"))


@pytest.fixture
def files(tmp_path: Path) -> Path:
    made = tmp_path / "files"
    made.mkdir()
    return made


@pytest.fixture
def hub(database: HubDatabase, website: Website, files: Path) -> Iterator[TestClient]:
    settings = HubSettings(
        jwks_url="https://website.example.test/jwks", public_url=HUB, files_dir=files
    )
    with TestClient(
        create_app(settings, keys=WebsiteKeys(website.jwks), database=database)
    ) as client:
        yield client


class Team:
    def __init__(self, hub: TestClient, website: Website, **claims: Any) -> None:
        self.hub, self.website, self.installation = hub, website, Installation()
        self.box = X25519PrivateKey.generate()
        self.claims = {
            "did": f"DV-{uuid.uuid4().hex[:12]}",
            "knd": "team",
            "scope": "hub:events hub:assignments",
            "sid": str(uuid.uuid4()),
        } | claims

    @property
    def did(self) -> str:
        return str(self.claims["did"])

    def public(self) -> str:
        return b64(x25519_public_raw(self.box))

    def call(self, method: str, path: str, **kwargs: Any) -> Any:
        token = self.website.token(self.installation, **self.claims)
        headers = {
            "Authorization": f"DPoP {token}",
            "DPoP": self.installation.proof(method, HUB + path, token),
        }
        return self.hub.request(method, path, headers=headers, **kwargs)

    def register(self, key: str | None = None) -> Any:
        return self.call(
            "PUT",
            "/hub/v1/installations/me/delivery-key",
            json={"public_key": key or self.public()},
        )


def an_account(engine: Engine, files: Path) -> str:
    """An account as the worker keeps it: its bundle encrypted, the data key wrapped."""
    tenant, batch, account = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    client = f"DV-C{uuid.uuid4().hex[:10]}"
    stored, data_key = encrypt_file(bundle(FILES), account=str(account))
    (files / str(tenant)).mkdir()
    (files / str(tenant) / f"{account}.enc").write_bytes(stored)
    with engine.begin() as connection:
        connection.execute(text("insert into tenants (tenant_id) values (:t)"), {"t": tenant})
        connection.execute(
            text(
                "insert into installations (installation_id, tenant_id, kind, key_thumbprint) "
                "values (:i, :t, 'client', :k)"
            ),
            {"i": client, "t": tenant, "k": "k" * 43},
        )
        connection.execute(
            text(
                "insert into intake_batches (batch_id, tenant_id, installation_id, account_id, "
                "state, file_count, total_bytes, manifest_hash, committed_at, finished_at) values "
                "(:b, :t, :i, :a, 'done', 1, 100, :h, now(), now())"
            ),
            {"b": batch, "t": tenant, "i": client, "a": uuid.uuid4(), "h": "0" * 64},
        )
        connection.execute(
            text(
                "insert into accounts (account_id, tenant_id, batch_id, position, country, "
                "phone_tail, phone_sealed, blind_index, storage_key, wrapped_key, master_key_id) "
                "values (:a, :t, :b, 0, 'TR', '0445', 'sealed', :bi, :sk, :wk, 'm1')"
            ),
            {
                "a": account,
                "t": tenant,
                "b": batch,
                "bi": uuid.uuid4().hex * 2,
                "sk": f"{tenant}/{account}.enc",
                "wk": MASTER.wrap(data_key, account=str(account)),
            },
        )
    return str(account)


def leased(team: Team, engine: Engine, files: Path) -> tuple[str, dict[str, Any]]:
    assert team.call("GET", "/hub/v1/assignments").status_code == 200  # met by the hub
    account = an_account(engine, files)
    with engine.begin() as connection:
        connection.execute(
            text(
                "update accounts set assigned_installation = :i, assigned_at = now(), "
                "assigned_by = 'person-7' where account_id = :a"
            ),
            {"i": team.did, "a": account},
        )
    granted = team.call("POST", "/hub/v1/leases", json={"account_id": account})
    assert granted.status_code == 201, granted.text
    return account, granted.json()


def wrap(database: HubDatabase) -> int:
    with database.session() as db:
        done = wrap_pending(db, MASTER)
        db.commit()
    return done


def opened(team: Team, answer: dict[str, Any]) -> list[tuple[str, bytes]]:
    sealed = base64.urlsafe_b64decode(answer["key"] + "=" * (-len(answer["key"]) % 4))
    data_key = unseal(sealed, {sealed_kid(sealed): team.box})
    stored = base64.urlsafe_b64decode(answer["file"] + "=" * (-len(answer["file"]) % 4))
    return unbundle(decrypt_file(stored, data_key, account=answer["account_id"]))


def holder_key(engine: Engine, lease: str) -> str | None:
    with engine.connect() as connection:
        return connection.execute(
            text("select holder_key from leases where lease_id = :l"), {"l": lease}
        ).scalar_one()


def test_the_holder_alone_opens_the_file_it_leased(
    hub: TestClient, website: Website, engine: Engine, files: Path, database: HubDatabase
) -> None:
    team = Team(hub, website)
    registered = team.register()
    assert registered.status_code == 200, registered.text
    assert registered.json()["key_id"] == delivery_key_id(team.public())
    _, lease = leased(team, engine, files)
    path = f"/hub/v1/leases/{lease['lease_id']}/file"

    waiting = team.call("GET", path)
    assert waiting.status_code == 409 and waiting.json()["error"]["code"] == "PREPARING"
    assert wrap(database) == 1
    answer = team.call("GET", path)

    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert (body["format"], body["key_format"], body["fencing"]) == (
        "saba-file/1",
        "saba-seal/1",
        lease["fencing"],
    )
    assert opened(team, body) == FILES
    # Nobody else opens it: the key is sealed to this computer's key and no other.
    stranger = X25519PrivateKey.generate()
    sealed = base64.urlsafe_b64decode(body["key"] + "=" * (-len(body["key"]) % 4))
    with pytest.raises(SealError):
        unseal(sealed, {sealed_kid(sealed): stranger})


def test_another_computer_is_not_sent_the_file(
    hub: TestClient, website: Website, engine: Engine, files: Path, database: HubDatabase
) -> None:
    team = Team(hub, website)
    team.register()
    _, lease = leased(team, engine, files)
    wrap(database)
    other = Team(hub, website)
    other.register()

    assert other.call("GET", f"/hub/v1/leases/{lease['lease_id']}/file").status_code == 404
    client = Team(
        hub, website, knd="client", ten=str(uuid.uuid4()), scope="hub:intake hub:assignments"
    )
    assert client.call("GET", f"/hub/v1/leases/{lease['lease_id']}/file").status_code == 403
    assert client.register().status_code == 403


def test_the_key_goes_when_the_lease_ends_and_the_database_will_not_keep_one(
    hub: TestClient, website: Website, engine: Engine, files: Path, database: HubDatabase
) -> None:
    team = Team(hub, website)
    team.register()
    _, lease = leased(team, engine, files)
    wrap(database)
    assert holder_key(engine, lease["lease_id"]) is not None

    released = team.call(
        "POST", f"/hub/v1/leases/{lease['lease_id']}/release", json={"fencing": lease["fencing"]}
    )

    assert released.status_code == 200, released.text
    assert holder_key(engine, lease["lease_id"]) is None
    ended = team.call("GET", f"/hub/v1/leases/{lease['lease_id']}/file")
    assert ended.status_code == 409 and ended.json()["error"]["code"] == "LEASE_ENDED"
    with (
        pytest.raises(DBAPIError, match="holder_key_only_while_live"),
        engine.begin() as connection,
    ):
        connection.execute(
            text("update leases set holder_key = 'x' where lease_id = :l"),
            {"l": lease["lease_id"]},
        )


def test_a_new_delivery_key_has_the_live_leases_sealed_again_to_it(
    hub: TestClient, website: Website, engine: Engine, files: Path, database: HubDatabase
) -> None:
    team = Team(hub, website)
    team.register()
    _, lease = leased(team, engine, files)
    wrap(database)
    first = holder_key(engine, lease["lease_id"])

    team.box = X25519PrivateKey.generate()
    assert team.register().status_code == 200
    assert holder_key(engine, lease["lease_id"]) is None
    assert wrap(database) == 1
    answer = team.call("GET", f"/hub/v1/leases/{lease['lease_id']}/file").json()

    assert answer["key"] != first
    assert opened(team, answer) == FILES


def test_a_key_that_is_not_one_is_refused(hub: TestClient, website: Website) -> None:
    team = Team(hub, website)
    assert team.call("GET", "/hub/v1/assignments").status_code == 200
    assert team.register("A" * 43).status_code == 400  # all zeros: no key
    assert team.register("short").status_code == 422
