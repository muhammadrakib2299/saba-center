"""H-13: the one central log -- every event kept once, in one hash chain that shows any change,
appended to and never altered, each client's entries their own (D191, D192, D188).

Through the hub's door as its own role (`tests/hub_database.py`); the tampering is done as the
database's owner, with triggers set aside inside a transaction that is rolled back. Skipped
without `SABA_HUB_TEST_DATABASE_URL`.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.hub.auth.keys import WebsiteKeys
from app.hub.config import HubSettings
from app.hub.db import HubDatabase, as_staff, as_team, as_tenant
from app.hub.events import read_chain
from app.hub.main import create_app
from tests.hub_database import APP_ROLE, as_the_hubs_role, fresh_database, needs_database
from tests.hub_fakes import HUB, Installation, Website

pytestmark = needs_database

EVENTS = "/hub/v1/events"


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
    """The hub as its own role, over a log that starts empty for each test (the database's owner
    sets the log aside to empty it: nothing else may)."""
    database = HubDatabase(as_the_hubs_role())
    settings = HubSettings(jwks_url="https://website.example.test/jwks", public_url=HUB)
    app = create_app(settings, keys=WebsiteKeys(website.jwks), database=database)
    try:
        with TestClient(app) as client:
            yield client
    finally:
        database.dispose()
        with engine.begin() as connection:
            connection.execute(text("set local session_replication_role = replica"))
            for table in ("events", "event_receipts", "device_cursors", "installations", "tenants"):
                connection.execute(text(f"delete from {table}"))
            connection.execute(
                text(
                    "update event_chain_head set last_chain_seq = 0, last_hash = :genesis "
                    "where id = 1"
                ),
                {"genesis": "0" * 64},
            )


def event(seq: int, kind: str = "account.status_changed", **data: Any) -> dict[str, Any]:
    return {
        "seq": seq,
        "type": kind,
        "ts": datetime(2026, 11, 20, 10, 0, seq % 60, tzinfo=UTC).isoformat(),
        "subject": f"account-{seq}",
        "data": data or {"to": "sold"},
    }


class Program:
    """One installation of a program, posting from its outbox."""

    def __init__(self, hub: TestClient, website: Website, **claims: Any) -> None:
        self.hub, self.website, self.installation = hub, website, Installation()
        self.claims = {"did": f"DV-{uuid.uuid4().hex[:12]}"} | claims

    def post(self, *events: dict[str, Any], body: Any = None) -> Any:
        token = self.website.token(self.installation, **self.claims)
        return self.hub.post(
            EVENTS,
            json={"events": list(events)} if body is None else body,
            headers={
                "Authorization": f"DPoP {token}",
                "DPoP": self.installation.proof("POST", HUB + EVENTS, token),
            },
        )

    @property
    def did(self) -> str:
        return str(self.claims["did"])


def kept(engine: Engine, did: str) -> list[int]:
    with engine.connect() as connection:
        return list(
            connection.execute(
                text("select sequence from events where installation_id = :id order by sequence"),
                {"id": did},
            ).scalars()
        )


def chain(engine: Engine) -> int | None:
    with engine.connect() as connection:
        return read_chain(Session(bind=connection))


# ------------------------------------------------------------------ kept once


def test_a_batch_is_kept_and_acknowledged(
    hub: TestClient, website: Website, engine: Engine
) -> None:
    team = Program(hub, website)

    response = team.post(event(1), event(2), event(3))

    assert response.status_code == 200, response.text
    assert response.json() == {"acked": 3}
    assert kept(engine, team.did) == [1, 2, 3]


def test_a_resent_event_is_kept_once(hub: TestClient, website: Website, engine: Engine) -> None:
    """A dropped line, a reconnect: the outbox sends again what it never heard back about."""
    team = Program(hub, website)
    team.post(event(1), event(2), event(3))

    response = team.post(event(2), event(3), event(4))

    assert response.json() == {"acked": 4}
    assert kept(engine, team.did) == [1, 2, 3, 4]


def test_an_early_event_is_kept_and_counted_once_the_gap_is_filled(
    hub: TestClient, website: Website, engine: Engine
) -> None:
    team = Program(hub, website)

    assert team.post(event(1), event(3)).json() == {"acked": 1}
    assert team.post(event(2)).json() == {"acked": 3}
    assert kept(engine, team.did) == [1, 2, 3]


# ------------------------------------------------------------------ one chain, and what breaks it


def test_one_chain_holds_across_installations_and_tenants(
    hub: TestClient, website: Website, engine: Engine
) -> None:
    Program(hub, website).post(event(1), event(2))
    client = Program(hub, website, knd="client", ten=str(uuid.uuid4()), scope="hub:events")
    client.post(event(1, "batch.received", files=12))
    Program(hub, website).post(event(1))

    assert chain(engine) is None
    with engine.connect() as connection:
        head = connection.execute(text("select last_chain_seq from event_chain_head")).scalar()
    assert head == 4


def _tampered(engine: Engine, statement: str, **params: Any) -> int | None:
    """The chain's verdict after ``statement``, run by the database's owner with the log's
    triggers set aside -- and then rolled back, so nothing was ever changed."""
    with engine.connect() as connection, connection.begin() as transaction:
        connection.execute(text("set local session_replication_role = replica"))
        connection.execute(text(statement), params)
        verdict = read_chain(Session(bind=connection))
        transaction.rollback()
    return verdict


def test_a_changed_entry_breaks_the_chain_at_that_entry(
    hub: TestClient, website: Website, engine: Engine
) -> None:
    Program(hub, website).post(event(1), event(2), event(3))

    assert (
        _tampered(engine, """update events set data = '{"to": "free"}' where chain_seq = 2""") == 2
    )
    assert _tampered(engine, "update events set type = 'account.sold' where chain_seq = 3") == 3
    assert chain(engine) is None  # and nothing was changed for real


def test_a_removed_entry_breaks_the_chain(
    hub: TestClient, website: Website, engine: Engine
) -> None:
    Program(hub, website).post(event(1), event(2), event(3))

    assert _tampered(engine, "delete from events where chain_seq = 2") == 3


def test_a_rewritten_tail_does_not_match_the_head(
    hub: TestClient, website: Website, engine: Engine
) -> None:
    """Dropping the last entry leaves a chain that holds -- but not up to the head it reached,
    which is what the daily copy off the server (H-41) exists to catch."""
    Program(hub, website).post(event(1), event(2), event(3))

    assert _tampered(engine, "delete from events where chain_seq = 3") == 0


# ------------------------------------------------------------------ append-only


@pytest.mark.parametrize(
    "statement",
    [
        "update events set subject = 'changed'",
        "delete from events",
        "truncate events",
    ],
)
def test_the_log_refuses_every_change_even_to_its_owner(
    hub: TestClient, website: Website, engine: Engine, statement: str
) -> None:
    Program(hub, website).post(event(1))

    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            with pytest.raises(DBAPIError, match="append-only"):
                connection.execute(text(statement))
        finally:
            transaction.rollback()


def test_the_hubs_role_may_not_change_the_log_at_all(
    hub: TestClient, website: Website, engine: Engine
) -> None:
    Program(hub, website).post(event(1))

    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            connection.execute(text(f"set local role {APP_ROLE}"))
            connection.execute(text("select set_config('saba.staff', 'on', true)"))
            with pytest.raises(DBAPIError, match="permission denied"):
                connection.execute(text("update events set subject = 'changed'"))
        finally:
            transaction.rollback()


def test_an_entry_lands_in_its_months_partition(
    hub: TestClient, website: Website, engine: Engine
) -> None:
    Program(hub, website).post(event(1))
    month = datetime.now(UTC).strftime("events_%Y_%m")

    with engine.connect() as connection:
        partition = connection.execute(text("select tableoid::regclass::text from events")).scalar()

    assert partition == month


def test_a_further_month_is_made_by_the_function(engine: Engine) -> None:
    with engine.connect() as connection, connection.begin() as transaction:
        connection.execute(text("select saba_event_partition(date '2029-03-15')"))
        made = connection.execute(text("select to_regclass('events_2029_03')::text")).scalar()
        transaction.rollback()

    assert made == "events_2029_03"


# ------------------------------------------------------------------ whose entries


def test_each_context_reads_its_own_entries_and_staff_read_all(
    hub: TestClient, website: Website, engine: Engine
) -> None:
    team = Program(hub, website)
    tenant_a, tenant_b = uuid.uuid4(), uuid.uuid4()
    client_a = Program(hub, website, knd="client", ten=str(tenant_a), scope="hub:events")
    client_b = Program(hub, website, knd="client", ten=str(tenant_b), scope="hub:events")
    for program in (team, client_a, client_b):
        assert program.post(event(1)).status_code == 200

    def seen(say: Any) -> set[str]:
        with engine.connect() as connection, connection.begin():
            session = Session(bind=connection)
            session.execute(text(f"set local role {APP_ROLE}"))
            say(session)
            return set(session.execute(text("select installation_id from events")).scalars())

    assert seen(lambda db: as_tenant(db, tenant_a)) == {client_a.did}
    assert seen(as_team) == {team.did}
    assert seen(as_staff) == {team.did, client_a.did, client_b.did}
    assert seen(lambda db: None) == set()


# ------------------------------------------------------------------ refused


def test_a_program_whose_token_lacks_the_events_scope_is_refused(
    hub: TestClient, website: Website
) -> None:
    """A client's token carries the intake scopes only (D187)."""
    client = Program(hub, website, knd="client", ten=str(uuid.uuid4()), scope="hub:intake")

    response = client.post(event(1))

    assert response.status_code == 403
    assert 'error="insufficient_scope"' in response.headers["www-authenticate"]


@pytest.mark.parametrize(
    "body",
    [
        {"events": []},
        {"events": [event(n) for n in range(1, 502)]},
        {"events": [event(1) | {"type": "Not A Key"}]},
        {"events": [event(1) | {"seq": 0}]},
        {"events": [event(1) | {"ts": "2026-11-20T10:00:00"}]},  # no zone: not a time
        {"events": [event(1) | {"data": {"blob": "x" * 9000}}]},
        {"events": [event(1) | {"extra": True}]},
    ],
)
def test_a_batch_that_is_not_one_is_refused_whole(
    hub: TestClient, website: Website, engine: Engine, body: Any
) -> None:
    team = Program(hub, website)

    assert team.post(body=body).status_code == 422
    assert kept(engine, team.did) == []


def test_without_a_database_the_log_is_unavailable(website: Website) -> None:
    settings = HubSettings(jwks_url="https://website.example.test/jwks", public_url=HUB)
    with TestClient(create_app(settings, keys=WebsiteKeys(website.jwks))) as hub:
        assert Program(hub, website).post(event(1)).status_code == 503
