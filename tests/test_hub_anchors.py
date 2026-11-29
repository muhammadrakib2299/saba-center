"""H-41: the event log's daily anchors (D192).

The worker writes each finished day's head -- the last entry's place and hash -- once; the hub's
role may add an anchor and never change one; a history rewritten after an anchor no longer ends
at it, and the check says which day. On PostgreSQL as the hub's own role
(`tests/hub_database.py`); skipped without `SABA_HUB_TEST_DATABASE_URL`.
"""

from __future__ import annotations

import base64
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app.hub.auth.keys import WebsiteKeys
from app.hub.config import HubSettings
from app.hub.db import HubDatabase
from app.hub.events import anchor_days, check_anchors
from app.hub.main import create_app, create_staff_app
from app.hub.staff import DASHBOARD_ISSUER, STAFF_AUDIENCE
from tests.hub_database import as_the_hubs_role, fresh_database, needs_database
from tests.hub_fakes import HUB, Installation, Website

pytestmark = needs_database

EVENTS = "/hub/v1/events"


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    made = fresh_database()
    yield made
    made.dispose()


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
                "chain_anchors",
                "events",
                "event_receipts",
                "device_cursors",
                "installations",
                "tenants",
                "proof_ids",
            ):
                connection.execute(text(f"delete from {table}"))
            connection.execute(
                text(
                    "update event_chain_head set last_chain_seq = 0, last_hash = :genesis "
                    "where id = 1"
                ),
                {"genesis": "0" * 64},
            )


@pytest.fixture
def hub(database: HubDatabase) -> Iterator[tuple[TestClient, Website]]:
    website = Website()
    settings = HubSettings(jwks_url="https://website.example.test/jwks", public_url=HUB)
    with TestClient(
        create_app(settings, keys=WebsiteKeys(website.jwks), database=database)
    ) as client:
        yield client, website


def send(hub: tuple[TestClient, Website], count: int) -> None:
    client, website = hub
    installation = Installation()
    claims = {"did": f"DV-{uuid.uuid4().hex[:12]}", "knd": "team", "scope": "hub:events"}
    token = website.token(installation, **claims)
    events = [
        {
            "seq": n,
            "type": "sale.completed",
            "ts": datetime.now(UTC).isoformat(),
            "subject": f"account-{n}",
            "data": {"n": n},
        }
        for n in range(1, count + 1)
    ]
    answer = client.post(
        EVENTS,
        json={"events": events},
        headers={
            "Authorization": f"DPoP {token}",
            "DPoP": installation.proof("POST", HUB + EVENTS, token),
        },
    )
    assert answer.status_code == 200, answer.text


def anchor(database: HubDatabase, today: Any) -> int:
    with database.session() as db:
        added = anchor_days(db, today=today)
        db.commit()
    return added


def rows(engine: Engine) -> list[Any]:
    with engine.connect() as connection:
        return list(
            connection.execute(
                text("select day, chain_seq, chain_hash from chain_anchors order by day")
            )
        )


def test_a_finished_day_is_anchored_once_at_its_last_entry(
    hub: tuple[TestClient, Website], database: HubDatabase, engine: Engine
) -> None:
    send(hub, 3)
    today = datetime.now(UTC).date()
    with engine.connect() as connection:
        last = connection.execute(
            text("select chain_seq, hash from events order by chain_seq desc limit 1")
        ).one()

    assert anchor(database, today) == 0, "today is not finished yet"
    assert anchor(database, today + timedelta(days=1)) == 1
    assert anchor(database, today + timedelta(days=1)) == 0, "a day is anchored once"
    ((day, seq, digest),) = rows(engine)
    assert (day, seq, digest) == (today, last.chain_seq, last.hash)


def test_the_hubs_role_adds_anchors_and_changes_none(
    hub: tuple[TestClient, Website], database: HubDatabase, engine: Engine
) -> None:
    send(hub, 1)
    anchor(database, datetime.now(UTC).date() + timedelta(days=1))

    for statement in (
        "update chain_anchors set chain_hash = repeat('a', 64)",
        "delete from chain_anchors",
    ):
        with pytest.raises(DBAPIError, match="permission denied"), database.session() as db:
            db.execute(text(statement))
            db.commit()
    assert len(rows(engine)) == 1


def test_a_history_rewritten_after_an_anchor_shows(
    hub: tuple[TestClient, Website], database: HubDatabase, engine: Engine
) -> None:
    send(hub, 2)
    today = datetime.now(UTC).date()
    anchor(database, today + timedelta(days=1))
    with database.session() as db:
        assert check_anchors(db) is None

    # Somebody with the database's own powers rewrites the last entry and the head with it.
    with engine.begin() as connection:
        connection.execute(text("set local session_replication_role = replica"))
        connection.execute(text("update events set hash = repeat('b', 64) where chain_seq = 2"))
        connection.execute(
            text("update event_chain_head set last_hash = repeat('b', 64) where id = 1")
        )

    with database.session() as db:
        assert check_anchors(db) == today.isoformat()


class Center:
    def __init__(self) -> None:
        self.private = Ed25519PrivateKey.generate()

    def public_b64(self) -> str:
        pem = self.private.public_key().public_bytes(
            Encoding.PEM, PublicFormat.SubjectPublicKeyInfo
        )
        return base64.b64encode(pem).decode("ascii")

    def headers(self) -> dict[str, str]:
        now = int(time.time())
        claims = {
            "iss": DASHBOARD_ISSUER,
            "aud": STAFF_AUDIENCE,
            "sub": "person-7",
            "iat": now,
            "exp": now + 60,
            "jti": uuid.uuid4().hex,
        }
        return {"Authorization": f"Bearer {jwt.encode(claims, self.private, algorithm='EdDSA')}"}


def test_staff_read_the_anchors_and_the_check_includes_them(
    hub: tuple[TestClient, Website], database: HubDatabase
) -> None:
    send(hub, 2)
    anchor(database, datetime.now(UTC).date() + timedelta(days=1))
    center = Center()
    with TestClient(
        create_staff_app(HubSettings(dashboard_public_key=center.public_b64()), database=database)
    ) as staff:
        listed = staff.get("/hub/v1/staff/anchors", headers=center.headers()).json()
        checked = staff.get("/hub/v1/staff/events/verify", headers=center.headers()).json()

    assert [item["chain_seq"] for item in listed["items"]] == [2]
    assert checked == {
        "ok": True,
        "broken_at": None,
        "entries": 2,
        "anchors": 1,
        "anchor_broken": None,
    }
