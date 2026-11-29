"""HB-15: what the website revokes, the hub refuses -- from the moment the website's signed batch
arrives, not when the token runs out (D186, the spec's section 6.7).

Through the hub's door as its own role (`tests/hub_database.py`). The batches are signed with the
fake website's real Ed25519 key, or, where a forger is the point, with another one. Skipped
without `SABA_HUB_TEST_DATABASE_URL`.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.hub.auth.keys import WebsiteKeys
from app.hub.config import HubSettings
from app.hub.db import HubDatabase
from app.hub.main import create_app
from app.hub.revocations import MAX_ITEMS
from tests.hub_database import as_the_hubs_role, fresh_database, needs_database
from tests.hub_fakes import HUB, WHOAMI, Installation, Website

pytestmark = needs_database

REVOCATIONS = "/hub/v1/revocations"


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
            for table in ("revocations", "installations", "tenants", "proof_ids"):
                connection.execute(text(f"delete from {table}"))


class Program:
    """One installation, and the session its token belongs to."""

    def __init__(self, hub: TestClient, website: Website) -> None:
        self.hub, self.website, self.installation = hub, website, Installation()
        self.did, self.sid = f"DV-{uuid.uuid4().hex[:12]}", str(uuid.uuid4())

    def whoami(self, sid: str | None = None) -> int:
        token = self.website.token(self.installation, did=self.did, sid=sid or self.sid)
        return self.hub.get(
            WHOAMI,
            headers={
                "Authorization": f"DPoP {token}",
                "DPoP": self.installation.proof("GET", HUB + WHOAMI, token),
            },
        ).status_code


def item(kind: str, subject: str, seq: int = 1) -> dict[str, Any]:
    return {"seq": seq, "kind": kind, "id": subject, "at": datetime.now(UTC).isoformat()}


def send(hub: TestClient, batch: str) -> Any:
    return hub.post(REVOCATIONS, json={"batch": batch})


def kept(engine: Engine) -> set[tuple[str, str]]:
    with engine.connect() as connection:
        return {
            (row.kind, row.subject_id)
            for row in connection.execute(text("select kind, subject_id from revocations"))
        }


# ------------------------------------------------------------------ what a batch does


def test_a_revoked_installation_is_refused_from_the_moment_the_batch_arrives(
    hub: TestClient, website: Website, engine: Engine
) -> None:
    program = Program(hub, website)
    assert program.whoami() == 200

    response = send(hub, website.revocations([item("installation", program.did)]))

    assert response.status_code == 200, response.text
    assert response.json() == {"received": 1, "new": 1}
    assert program.whoami() == 401
    with engine.connect() as connection:
        state = connection.execute(
            text("select state, revoke_reason from installations where installation_id = :id"),
            {"id": program.did},
        ).one()
    assert tuple(state) == ("revoked", "revoked_on_the_website")


def test_a_revoked_session_is_refused_and_another_session_is_not(
    hub: TestClient, website: Website
) -> None:
    program = Program(hub, website)

    send(hub, website.revocations([item("session", program.sid)]))

    assert program.whoami() == 401
    assert program.whoami(sid=str(uuid.uuid4())) == 200


def test_an_installation_the_hub_never_met_is_refused_when_it_comes(
    hub: TestClient, website: Website, engine: Engine
) -> None:
    """Its access token may still be live for minutes: it is refused, and not even recorded."""
    program = Program(hub, website)

    send(hub, website.revocations([item("installation", program.did)]))

    assert program.whoami() == 401
    with engine.connect() as connection:
        met = connection.execute(
            text("select count(*) from installations where installation_id = :id"),
            {"id": program.did},
        ).scalar_one()
    assert met == 0


def test_a_batch_sent_twice_changes_nothing(hub: TestClient, website: Website) -> None:
    items = [item("installation", "DV-twice"), item("session", str(uuid.uuid4()), 2)]
    send(hub, website.revocations(items))

    again = send(hub, website.revocations(items))

    assert again.json() == {"received": 2, "new": 0}


def test_the_websites_largest_batch_is_taken(hub: TestClient, website: Website) -> None:
    """The website sends at most 500 a batch (its `BATCH_LIMIT`), each id a UUID and each time
    to the microsecond: the hub must take the largest whole, or it would be refused every time
    it was sent."""
    items = [item("session", str(uuid.uuid4()), seq) for seq in range(1, MAX_ITEMS + 1)]

    response = send(hub, website.revocations(items))

    assert response.status_code == 200, response.text
    assert response.json() == {"received": MAX_ITEMS, "new": MAX_ITEMS}


def test_a_sessions_revocation_goes_after_a_day_and_an_installations_stays(
    hub: TestClient, website: Website, engine: Engine
) -> None:
    send(
        hub,
        website.revocations([item("session", "old-session"), item("installation", "DV-old", 2)]),
    )
    with engine.begin() as connection:
        connection.execute(text("update revocations set received_at = now() - interval '2 days'"))

    send(hub, website.revocations([item("session", "new-session", 3)]))

    assert kept(engine) == {("installation", "DV-old"), ("session", "new-session")}


# ------------------------------------------------------------------ refused, whole


def test_a_batch_signed_by_anyone_but_the_website_is_refused(
    hub: TestClient, website: Website, engine: Engine
) -> None:
    forged = website.revocations(
        [item("installation", "DV-victim")], key=Ed25519PrivateKey.generate()
    )

    assert send(hub, forged).status_code == 401
    assert kept(engine) == set()


@pytest.mark.parametrize(
    ("changes", "headers"),
    [
        ({"aud": "saba-center/tg_sell"}, None),  # a token's audience, not the hub's
        ({"iss": "somebody-else"}, None),
        ({"exp": int(datetime.now(UTC).timestamp()) - 10}, None),
        ({"items": None}, None),
        ({"items": {"kind": "installation", "id": "DV-x"}}, None),  # not a list
        ({"items": [item("session", f"s-{n}", n) for n in range(MAX_ITEMS + 1)]}, None),
        ({}, {"typ": "at+jwt"}),  # an access token's type is no batch
    ],
)
def test_a_batch_that_is_not_one_for_the_hub_is_refused(
    hub: TestClient,
    website: Website,
    engine: Engine,
    changes: dict[str, Any],
    headers: dict[str, Any] | None,
) -> None:
    batch = website.revocations([item("installation", "DV-x")], headers=headers, **changes)

    assert send(hub, batch).status_code == 401
    assert kept(engine) == set()


@pytest.mark.parametrize(
    "bad",
    [
        {"seq": 1, "kind": "account", "id": "x", "at": "2026-11-20T10:00:00+00:00"},
        {"seq": 1, "kind": "session", "id": "not an id!", "at": "2026-11-20T10:00:00+00:00"},
        {"seq": 1, "kind": "session", "id": "fine", "at": "2026-11-20T10:00:00"},  # no zone
        {"seq": 1, "kind": "session", "id": "fine", "at": "yesterday"},
        "not an object",
    ],
)
def test_a_batch_with_one_wrong_item_is_refused_whole(
    hub: TestClient, website: Website, engine: Engine, bad: Any
) -> None:
    batch = website.revocations([item("installation", "DV-good"), bad])

    assert send(hub, batch).status_code == 401
    assert kept(engine) == set()


def test_without_a_database_a_genuine_batch_cannot_be_kept(website: Website) -> None:
    settings = HubSettings(jwks_url="https://website.example.test/jwks", public_url=HUB)
    with TestClient(create_app(settings, keys=WebsiteKeys(website.jwks))) as hub:
        assert send(hub, website.revocations([item("session", "s-1")])).status_code == 503
