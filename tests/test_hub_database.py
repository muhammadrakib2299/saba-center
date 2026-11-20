"""H-10: the hub's PostgreSQL -- one client never reads another's row, even through a bug (D188);
and the proof ids every hub process shares (H-11's follow-up, D193).

These need a disposable PostgreSQL: `SABA_HUB_TEST_DATABASE_URL`
(e.g. `postgresql+pg8000://saba@127.0.0.1:55432/saba_hub_test`). Without it they are skipped,
and say so.

**Row-level security is checked as the role the hub will connect as**: one that is neither a
superuser nor `BYPASSRLS`. The local cluster's own role is a superuser, and a superuser skips
every policy -- a test run as it would pass whatever the policies said.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.hub.auth.keys import WebsiteKeys
from app.hub.config import HubSettings
from app.hub.db import HubDatabase, PostgresReplayStore, as_staff, as_tenant
from app.hub.main import create_app
from tests.hub_fakes import HUB, WHOAMI, Installation, Website

URL = os.environ.get("SABA_HUB_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(URL is None, reason="SABA_HUB_TEST_DATABASE_URL is not set")

ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"
APP_ROLE = "saba_hub_app_test"
A, B = uuid.uuid4(), uuid.uuid4()


def _alembic(connection: Connection) -> Config:
    config = Config(str(ALEMBIC_INI), ini_section="hub")
    config.attributes["connection"] = connection
    config.attributes["configure_logger"] = False
    return config


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    """The test database at head, from nothing, and a role like the hub's own."""
    assert URL is not None
    made = create_engine(URL)
    with made.begin() as connection:
        command.downgrade(_alembic(connection), "base")
        command.upgrade(_alembic(connection), "head")
        exists = connection.execute(
            text("select 1 from pg_roles where rolname = :name"), {"name": APP_ROLE}
        ).first()
        if exists is None:
            connection.execute(text(f"create role {APP_ROLE} nologin nosuperuser nobypassrls"))
        connection.execute(text(f"grant usage on schema public to {APP_ROLE}"))
        connection.execute(
            text(f"grant select, insert, update, delete on tenants, proof_ids to {APP_ROLE}")
        )
    yield made
    made.dispose()


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    """One transaction as the hub's role, rolled back at the end: two tenants exist in it."""
    with engine.connect() as connection:
        transaction = connection.begin()
        session = Session(bind=connection)
        try:
            session.execute(
                text("insert into tenants (tenant_id) values (:a), (:b)"), {"a": A, "b": B}
            )
            session.execute(text(f"set local role {APP_ROLE}"))
            yield session
        finally:
            session.close()
            transaction.rollback()


def _visible(db: Session) -> set[uuid.UUID]:
    return set(db.execute(text("select tenant_id from tenants")).scalars())


# ------------------------------------------------------------------ one client, one client's rows


def test_a_tenant_sees_its_own_row_and_no_other(db: Session) -> None:
    as_tenant(db, A)

    assert _visible(db) == {A}


def test_a_transaction_that_says_nothing_sees_no_tenant(db: Session) -> None:
    assert _visible(db) == set()


def test_staff_see_every_tenant(db: Session) -> None:
    as_staff(db)

    assert _visible(db) >= {A, B}


def test_a_tenant_cannot_write_a_row_for_another(db: Session) -> None:
    as_tenant(db, A)

    with pytest.raises(DBAPIError, match="row-level security"):
        db.execute(text("insert into tenants (tenant_id) values (:c)"), {"c": uuid.uuid4()})


def test_a_tenant_cannot_turn_its_row_into_another_tenants(db: Session) -> None:
    as_tenant(db, A)

    with pytest.raises(DBAPIError, match="row-level security"):
        db.execute(text("update tenants set tenant_id = :b where tenant_id = :a"), {"a": A, "b": B})


def test_a_tenant_cannot_change_or_remove_another_tenants_row(db: Session) -> None:
    """Not refused with an error but with nothing: the other row is not there to touch."""
    as_tenant(db, A)

    changed = db.execute(
        text("update tenants set status = 'suspended' where tenant_id = :b"), {"b": B}
    )
    removed = db.execute(text("delete from tenants where tenant_id = :b"), {"b": B})

    assert (changed.rowcount, removed.rowcount) == (0, 0)  # type: ignore[attr-defined]


def test_the_tenant_a_transaction_said_ends_with_it(engine: Engine) -> None:
    """Transaction-local: a pooled connection never carries one request's tenant into the next."""
    with engine.connect() as connection:
        with connection.begin():
            connection.execute(text(f"set local role {APP_ROLE}"))
            as_tenant(Session(bind=connection), A)
        with connection.begin():
            connection.execute(text(f"set local role {APP_ROLE}"))
            seen = connection.execute(text("select current_setting('saba.tenant_id', true)"))
            assert seen.scalar() in (None, "")


def test_the_tables_owner_is_held_to_the_policies_too(engine: Engine) -> None:
    """Forced: whoever owns `tenants` is no exception (only a superuser or BYPASSRLS would be,
    which is why the hub's role may be neither)."""
    with engine.connect() as connection:
        enabled, forced = connection.execute(
            text(
                "select relrowsecurity, relforcerowsecurity from pg_class where relname = 'tenants'"
            )
        ).one()

    assert (enabled, forced) == (True, True)


@pytest.mark.parametrize("tenant", ["", "not-a-uuid", "1; drop table tenants"])
def test_a_tenant_is_a_uuid_before_it_reaches_the_database(db: Session, tenant: str) -> None:
    with pytest.raises(ValueError):
        as_tenant(db, tenant)


# ------------------------------------------------------------------ the proof ids every process shares


@pytest.fixture
def database(engine: Engine) -> Iterator[HubDatabase]:
    assert URL is not None
    shared = HubDatabase(URL)
    yield shared
    with engine.begin() as connection:
        connection.execute(text("delete from proof_ids"))
    shared.dispose()


def _jti() -> str:
    return uuid.uuid4().hex


def test_a_proof_id_is_taken_once(database: HubDatabase) -> None:
    store = PostgresReplayStore(database)
    jti = _jti()

    assert store.first_use(jti, keep_for=65)
    assert not store.first_use(jti, keep_for=65)


def test_two_hub_processes_share_the_ids_they_have_seen(database: HubDatabase) -> None:
    """The reason for the store: a proof used at one process is refused at the other."""
    assert URL is not None
    other = HubDatabase(URL)
    try:
        jti = _jti()
        assert PostgresReplayStore(database).first_use(jti, keep_for=65)
        assert not PostgresReplayStore(other).first_use(jti, keep_for=65)
    finally:
        other.dispose()


def test_an_id_whose_time_is_up_is_free_again(database: HubDatabase, engine: Engine) -> None:
    store = PostgresReplayStore(database)
    jti = _jti()
    assert store.first_use(jti, keep_for=65)
    with engine.begin() as connection:
        connection.execute(
            text("update proof_ids set expires_at = now() - interval '1 second' where jti = :j"),
            {"j": jti},
        )

    assert store.first_use(jti, keep_for=65)
    assert not store.first_use(jti, keep_for=65)


def test_ids_whose_time_is_up_are_swept_out(database: HubDatabase, engine: Engine) -> None:
    store = PostgresReplayStore(database, sweep_seconds=0)
    stale = _jti()
    assert store.first_use(stale, keep_for=65)
    with engine.begin() as connection:
        connection.execute(
            text("update proof_ids set expires_at = now() - interval '1 second' where jti = :j"),
            {"j": stale},
        )

    store.first_use(_jti(), keep_for=65)

    with engine.connect() as connection:
        left = connection.execute(
            text("select count(*) from proof_ids where jti = :j"), {"j": stale}
        ).scalar_one()
    assert left == 0


def test_the_hub_keeps_proof_ids_in_its_database_when_it_has_one(database: HubDatabase) -> None:
    """End to end: a proof replayed at the hub is refused through the shared store."""
    website, installation = Website(), Installation()
    settings = HubSettings(jwks_url="https://website.example.test/jwks", public_url=HUB)
    app = create_app(settings, keys=WebsiteKeys(website.jwks), database=database)
    token = website.token(installation)
    headers = {
        "Authorization": f"DPoP {token}",
        "DPoP": installation.proof("GET", HUB + WHOAMI, token),
    }

    with TestClient(app) as client:
        first = client.get(WHOAMI, headers=headers)
        replayed = client.get(WHOAMI, headers=headers)

    assert isinstance(app.state.hub.replay, PostgresReplayStore)
    assert first.status_code == 200, first.text
    assert replayed.status_code == 401
