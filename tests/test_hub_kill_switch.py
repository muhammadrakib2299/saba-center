"""H-33: the kill switch -- one computer, one client, or everything (the spec's 6.7).

Thrown through `hub-staff` as center throws it, with ``hub.stop`` and a reason; felt at the door
by the programs. On PostgreSQL as the hub's own role (`tests/hub_database.py`); skipped without
`SABA_HUB_TEST_DATABASE_URL`.
"""

from __future__ import annotations

import base64
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.hub import kill
from app.hub.auth.keys import WebsiteKeys
from app.hub.config import HubSettings
from app.hub.db import HubDatabase
from app.hub.main import create_app, create_staff_app
from app.hub.staff import DASHBOARD_ISSUER, STAFF_AUDIENCE
from tests.hub_database import as_the_hubs_role, fresh_database, needs_database
from tests.hub_fakes import HUB, Installation, Website

pytestmark = needs_database

WHOAMI = "/hub/v1/whoami"
CONNECT = "/hub/v1/connect"


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    made = fresh_database()
    yield made
    made.dispose()


@pytest.fixture
def website() -> Website:
    return Website()


class Center:
    def __init__(self) -> None:
        self.private = Ed25519PrivateKey.generate()

    def public_b64(self) -> str:
        pem = self.private.public_key().public_bytes(
            Encoding.PEM, PublicFormat.SubjectPublicKeyInfo
        )
        return base64.b64encode(pem).decode("ascii")

    def headers(self, may: list[str] | None = None) -> dict[str, str]:
        now = int(time.time())
        claims: dict[str, Any] = {
            "iss": DASHBOARD_ISSUER,
            "aud": STAFF_AUDIENCE,
            "sub": "person-7",
            "iat": now,
            "exp": now + 60,
            "jti": uuid.uuid4().hex,
        }
        if may is not None:
            claims["may"] = may
        token = jwt.encode(claims, self.private, algorithm="EdDSA")
        return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def center() -> Center:
    return Center()


@pytest.fixture
def database(engine: Engine) -> Iterator[HubDatabase]:
    made = HubDatabase(as_the_hubs_role())
    kill.forget()
    try:
        yield made
    finally:
        made.dispose()
        kill.forget()
        with engine.begin() as connection:
            connection.execute(text("set local session_replication_role = replica"))
            for table in (
                "hub_flags",
                "alerts",
                "leases",
                "accounts",
                "revocations",
                "device_cursors",
                "events",
                "event_receipts",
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
def hub(database: HubDatabase, website: Website) -> Iterator[TestClient]:
    settings = HubSettings(jwks_url="https://website.example.test/jwks", public_url=HUB)
    with TestClient(
        create_app(settings, keys=WebsiteKeys(website.jwks), database=database)
    ) as client:
        yield client


@pytest.fixture
def staff(database: HubDatabase, center: Center) -> Iterator[TestClient]:
    with TestClient(
        create_staff_app(HubSettings(dashboard_public_key=center.public_b64()), database=database)
    ) as client:
        yield client


class Program:
    def __init__(self, hub: TestClient, website: Website, **claims: Any) -> None:
        self.hub, self.website, self.installation = hub, website, Installation()
        self.claims = {"did": f"DV-{uuid.uuid4().hex[:12]}", "sid": str(uuid.uuid4())} | claims

    @property
    def did(self) -> str:
        return str(self.claims["did"])

    def token(self) -> str:
        return self.website.token(self.installation, **self.claims)

    def whoami(self) -> Any:
        token = self.token()
        return self.hub.get(
            WHOAMI,
            headers={
                "Authorization": f"DPoP {token}",
                "DPoP": self.installation.proof("GET", HUB + WHOAMI, token),
            },
        )


def client_of(tenant: str, hub: TestClient, website: Website) -> Program:
    return Program(hub, website, knd="client", ten=tenant, scope="hub:intake hub:events")


def alerts(engine: Engine) -> list[str]:
    with engine.connect() as connection:
        return [
            row.message
            for row in connection.execute(
                text("select message from alerts where kind = 'hub.stopped' order by alert_id")
            )
        ]


def test_one_computer_stopped_is_refused_and_told_to_wipe(
    hub: TestClient, website: Website, staff: TestClient, center: Center, engine: Engine
) -> None:
    team = Program(hub, website, knd="team", scope="hub:events hub:assignments")
    other = Program(hub, website, knd="team", scope="hub:events hub:assignments")
    assert team.whoami().status_code == 200 and other.whoami().status_code == 200
    token = team.token()
    headers = {
        "Authorization": f"DPoP {token}",
        "DPoP": team.installation.proof("GET", HUB + CONNECT, token),
        "Saba-Client-Version": "2026.11.0",
    }

    def envelope(kind: str, seq: int) -> dict[str, Any]:
        return {
            "v": 1,
            "id": f"m-{seq}",
            "type": kind,
            "seq": seq,
            "ts": datetime.now(UTC).isoformat(),
            "data": {},
        }

    with hub.websocket_connect(CONNECT, headers=headers) as socket:
        socket.send_json(envelope("hello", 1))
        assert socket.receive_json()["type"] == "hello.ok"
        stopped = staff.post(
            "/hub/v1/staff/stop/installations",
            json={"installation_ids": [team.did], "reason": "a stolen laptop"},
            headers=center.headers(may=["hub.stop"]),
        )
        assert stopped.status_code == 200, stopped.text
        assert stopped.json() == {"stopped": 1}
        socket.send_json(envelope("heartbeat", 2))
        told = socket.receive_json()

    assert told["type"] == "device.revoked"
    assert team.whoami().status_code == 401
    assert other.whoami().status_code == 200, "only the one named"
    assert alerts(engine) == ["Stopped by person-7: a stolen laptop"]


def test_one_clients_computers_stop_together_and_nobody_elses(
    hub: TestClient, website: Website, staff: TestClient, center: Center
) -> None:
    tenant, stranger = str(uuid.uuid4()), str(uuid.uuid4())
    first, second = client_of(tenant, hub, website), client_of(tenant, hub, website)
    elsewhere = client_of(stranger, hub, website)
    for program in (first, second, elsewhere):
        assert program.whoami().status_code == 200

    answer = staff.post(
        f"/hub/v1/staff/stop/tenant/{tenant}",
        json={"reason": "asked by the client"},
        headers=center.headers(may=["hub.stop"]),
    )

    assert answer.status_code == 200 and answer.json() == {"stopped": 2}
    assert first.whoami().status_code == 401 and second.whoami().status_code == 401
    assert elsewhere.whoami().status_code == 200
    unknown = staff.post(
        f"/hub/v1/staff/stop/tenant/{uuid.uuid4()}",
        json={"reason": "nobody"},
        headers=center.headers(may=["hub.stop"]),
    )
    assert unknown.status_code == 404


def test_everything_stops_and_starts_again(
    hub: TestClient, website: Website, staff: TestClient, center: Center, engine: Engine
) -> None:
    team = Program(hub, website, knd="team", scope="hub:events")
    client = client_of(str(uuid.uuid4()), hub, website)
    assert team.whoami().status_code == 200

    on = staff.put(
        "/hub/v1/staff/stop/fleet",
        json={"on": True, "reason": "an incident"},
        headers=center.headers(may=["hub.stop"]),
    )
    assert on.status_code == 200 and on.json()["stopped"] is True
    kill.forget()  # the door reads the flag afresh, as it does within seconds

    for program in (team, client):
        refused = program.whoami()
        assert refused.status_code == 503
        assert refused.json()["error"]["code"] == "STOPPED"
    assert hub.get("/hub/v1/health").status_code == 200, "the hub itself still answers"
    status = staff.get("/hub/v1/staff/stop", headers=center.headers()).json()
    assert (status["stopped"], status["reason"], status["set_by"]) == (
        True,
        "an incident",
        "person-7",
    )

    off = staff.put(
        "/hub/v1/staff/stop/fleet",
        json={"on": False, "reason": "resolved"},
        headers=center.headers(may=["hub.stop"]),
    )
    assert off.json()["stopped"] is False
    kill.forget()
    assert team.whoami().status_code == 200
    assert len(alerts(engine)) == 2


def test_stopping_needs_hub_stop_and_a_reason(
    hub: TestClient, website: Website, staff: TestClient, center: Center
) -> None:
    team = Program(hub, website, knd="team", scope="hub:events")
    team.whoami()
    body = {"installation_ids": [team.did], "reason": "because"}

    assert (
        staff.post(
            "/hub/v1/staff/stop/installations", json=body, headers=center.headers()
        ).status_code
        == 403
    )
    assert (
        staff.post(
            "/hub/v1/staff/stop/installations",
            json=body,
            headers=center.headers(may=["hub.manage", "hub.assign"]),
        ).status_code
        == 403
    )
    no_reason = {"installation_ids": [team.did], "reason": ""}
    assert (
        staff.post(
            "/hub/v1/staff/stop/installations",
            json=no_reason,
            headers=center.headers(may=["hub.stop"]),
        ).status_code
        == 422
    )
    assert team.whoami().status_code == 200
