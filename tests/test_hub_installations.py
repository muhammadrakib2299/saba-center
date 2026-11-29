"""H-12: the hub meets each desktop installation -- records it the first time, keeps it up to date,
and refuses one that was revoked or is not what the token says (D186, D188).

End to end through the hub's door, with the hub connected **as its own role** -- neither a
superuser nor `BYPASSRLS` (`tests/hub_database.py`) -- so row-level security is in force exactly
as on the server. Skipped without `SABA_HUB_TEST_DATABASE_URL`.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app.hub.auth.keys import WebsiteKeys
from app.hub.config import HubSettings
from app.hub.db import HubDatabase, as_staff, as_team, as_tenant
from app.hub.main import CLIENT_VERSION, create_app
from tests.hub_database import APP_ROLE, as_the_hubs_role, fresh_database, needs_database
from tests.hub_fakes import HUB, WHOAMI, Installation, Website

pytestmark = needs_database


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    made = fresh_database()
    yield made
    made.dispose()


@pytest.fixture
def website() -> Website:
    return Website()


@pytest.fixture
def hub(engine: Engine, website: Website) -> Iterator[TestClient]:
    database = HubDatabase(as_the_hubs_role())
    settings = HubSettings(jwks_url="https://website.example.test/jwks", public_url=HUB)
    app = create_app(settings, keys=WebsiteKeys(website.jwks), database=database)
    try:
        with TestClient(app) as client:
            yield client
    finally:
        database.dispose()
        with engine.begin() as connection:
            connection.execute(text("delete from installations"))
            connection.execute(text("delete from tenants"))
            connection.execute(text("delete from proof_ids"))


def call(
    hub: TestClient,
    website: Website,
    installation: Installation,
    *,
    version: str | None = None,
    **claims: Any,
) -> int:
    token = website.token(installation, **claims)
    headers = {
        "Authorization": f"DPoP {token}",
        "DPoP": installation.proof("GET", HUB + WHOAMI, token),
    }
    if version is not None:
        headers[CLIENT_VERSION] = version
    return hub.get(WHOAMI, headers=headers).status_code


def recorded(engine: Engine, did: str) -> dict[str, Any] | None:
    with engine.connect() as connection:
        row = (
            connection.execute(
                text("select * from installations where installation_id = :id"), {"id": did}
            )
            .mappings()
            .first()
        )
    return None if row is None else dict(row)


def _did() -> str:
    return f"DV-{uuid.uuid4().hex[:12]}"


# ------------------------------------------------------------------ the first contact


def test_a_team_programs_first_contact_records_its_installation(
    hub: TestClient, website: Website, engine: Engine
) -> None:
    installation, did = Installation(), _did()

    assert call(hub, website, installation, did=did, version="0.2.0") == 200

    row = recorded(engine, did)
    assert row is not None
    assert (row["kind"], row["tenant_id"], row["key_thumbprint"]) == (
        "team",
        None,
        installation.jkt,
    )
    assert (row["client_version"], row["last_address"], row["state"]) == (
        "0.2.0",
        "testclient",
        "active",
    )


def test_a_clients_first_contact_records_its_tenant_too(
    hub: TestClient, website: Website, engine: Engine
) -> None:
    installation, did, tenant = Installation(), _did(), uuid.uuid4()

    assert call(hub, website, installation, did=did, knd="client", ten=str(tenant)) == 200

    row = recorded(engine, did)
    assert row is not None
    assert (row["kind"], row["tenant_id"]) == ("client", tenant)
    with engine.connect() as connection:
        tenants = set(connection.execute(text("select tenant_id from tenants")).scalars())
    assert tenant in tenants


def test_a_version_that_is_not_shaped_like_one_is_not_recorded(
    hub: TestClient, website: Website, engine: Engine
) -> None:
    did = _did()

    assert call(hub, website, Installation(), did=did, version="1.0'; drop table x") == 200

    row = recorded(engine, did)
    assert row is not None
    assert row["client_version"] is None


# ------------------------------------------------------------------ the contacts after


def test_a_later_contact_notes_the_version_it_says_it_is(
    hub: TestClient, website: Website, engine: Engine
) -> None:
    installation, did = Installation(), _did()
    call(hub, website, installation, did=did, version="0.2.0")

    assert call(hub, website, installation, did=did, version="0.3.1") == 200

    row = recorded(engine, did)
    assert row is not None
    assert row["client_version"] == "0.3.1"


def test_last_seen_is_written_at_most_once_a_minute(
    hub: TestClient, website: Website, engine: Engine
) -> None:
    installation, did = Installation(), _did()
    call(hub, website, installation, did=did)
    first = recorded(engine, did)
    assert first is not None

    call(hub, website, installation, did=did)
    unchanged = recorded(engine, did)
    with engine.begin() as connection:
        connection.execute(
            text(
                "update installations set last_seen_at = now() - interval '2 minutes' "
                "where installation_id = :id"
            ),
            {"id": did},
        )
    call(hub, website, installation, did=did)
    again = recorded(engine, did)

    assert unchanged is not None
    assert again is not None
    assert unchanged["last_seen_at"] == first["last_seen_at"]
    assert isinstance(again["last_seen_at"], datetime)
    assert again["last_seen_at"] > first["last_seen_at"]


# ------------------------------------------------------------------ the refusals


def test_a_revoked_installation_is_refused(
    hub: TestClient, website: Website, engine: Engine
) -> None:
    installation, did = Installation(), _did()
    call(hub, website, installation, did=did)
    with engine.begin() as connection:
        connection.execute(
            text(
                "update installations set state = 'revoked', revoked_at = now(), "
                "revoke_reason = 'lost' where installation_id = :id"
            ),
            {"id": did},
        )

    assert call(hub, website, installation, did=did) == 401


def test_a_token_that_binds_the_installation_to_another_key_is_refused(
    hub: TestClient, website: Website
) -> None:
    did = _did()
    call(hub, website, Installation(), did=did)

    # A genuine signature and a genuine proof, by a key the hub never recorded for this id.
    assert call(hub, website, Installation(), did=did) == 401


def test_a_clients_installation_presented_as_the_teams_is_refused(
    hub: TestClient, website: Website
) -> None:
    """Row-level security at work: as the team, the client's row is not there to read, and an
    id that exists but cannot be seen is somebody else's."""
    installation, did = Installation(), _did()
    call(hub, website, installation, did=did, knd="client", ten=str(uuid.uuid4()))

    assert call(hub, website, installation, did=did) == 401


def test_one_clients_installation_is_not_another_clients(hub: TestClient, website: Website) -> None:
    installation, did = Installation(), _did()
    call(hub, website, installation, did=did, knd="client", ten=str(uuid.uuid4()))

    assert call(hub, website, installation, did=did, knd="client", ten=str(uuid.uuid4())) == 401


# ------------------------------------------------------------------ who sees which installation


def test_each_context_sees_its_own_installations_and_staff_see_all(
    hub: TestClient, website: Website, engine: Engine
) -> None:
    team, client_a, client_b = _did(), _did(), _did()
    tenant_a, tenant_b = uuid.uuid4(), uuid.uuid4()
    call(hub, website, Installation(), did=team)
    call(hub, website, Installation(), did=client_a, knd="client", ten=str(tenant_a))
    call(hub, website, Installation(), did=client_b, knd="client", ten=str(tenant_b))

    def seen(say: Any) -> set[str]:
        with engine.connect() as connection, connection.begin():
            session = Session(bind=connection)
            session.execute(text(f"set local role {APP_ROLE}"))
            say(session)
            return set(session.execute(text("select installation_id from installations")).scalars())

    assert seen(lambda db: as_tenant(db, tenant_a)) == {client_a}
    assert seen(as_team) == {team}
    assert seen(as_staff) >= {team, client_a, client_b}
    assert seen(lambda db: None) == set()
