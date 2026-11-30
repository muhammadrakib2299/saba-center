"""H-30: assignments and leases -- one holder per account, a fencing number, review on expiry
(D190; the spec's 6.4).

Through the hub's door as the team's program would call it, and through `hub-staff` as center
would, both as the hub's own role on PostgreSQL (`tests/hub_database.py`); skipped without
`SABA_HUB_TEST_DATABASE_URL`. Accounts are put in the database as the worker leaves them.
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

from app.hub.auth.keys import WebsiteKeys
from app.hub.config import HubSettings
from app.hub.db import HubDatabase
from app.hub.leases import REVIEW_LATE, REVIEW_REVOKED, REVIEW_SILENT
from app.hub.main import create_app, create_staff_app
from app.hub.staff import DASHBOARD_ISSUER, STAFF_AUDIENCE
from app.hub.worker import sweep
from tests.hub_database import as_the_hubs_role, fresh_database, needs_database
from tests.hub_fakes import HUB, Installation, Website

pytestmark = needs_database

ASSIGNMENTS = "/hub/v1/assignments"
LEASES = "/hub/v1/leases"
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
    """center's server, as `hub-staff` sees it: assertions signed with its key."""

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
        return {"Authorization": f"Bearer {jwt.encode(claims, self.private, algorithm='EdDSA')}"}


@pytest.fixture
def center() -> Center:
    return Center()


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
                "revocations",
                "device_cursors",
                "installations",
                "tenants",
                "proof_ids",
            ):
                connection.execute(text(f"delete from {table}"))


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


class Team:
    """One of the team's installations, calling as the desktop does."""

    def __init__(self, hub: TestClient, website: Website, **claims: Any) -> None:
        self.hub, self.website, self.installation = hub, website, Installation()
        self.claims = {
            "did": f"DV-{uuid.uuid4().hex[:12]}",
            "knd": "team",
            "scope": "hub:events hub:assignments",
            "sid": str(uuid.uuid4()),
        } | claims

    @property
    def did(self) -> str:
        return str(self.claims["did"])

    def token(self) -> str:
        return self.website.token(self.installation, **self.claims)

    def call(self, method: str, path: str, **kwargs: Any) -> Any:
        token = self.token()
        headers = {
            "Authorization": f"DPoP {token}",
            "DPoP": self.installation.proof(method, HUB + path, token),
        }
        return self.hub.request(method, path, headers=headers, **kwargs)

    def assignments(self) -> list[dict[str, Any]]:
        answer = self.call("GET", ASSIGNMENTS)
        assert answer.status_code == 200, answer.text
        return list(answer.json()["items"])

    def lease(self, account: str) -> Any:
        return self.call("POST", LEASES, json={"account_id": account})


def accounts(engine: Engine, count: int, *, state: str = "available") -> list[str]:
    """Accounts as the worker leaves them, in a client's finished batch."""
    tenant, batch, client = uuid.uuid4(), uuid.uuid4(), f"DV-C{uuid.uuid4().hex[:10]}"
    made = [str(uuid.uuid4()) for _ in range(count)]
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
                "(:b, :t, :i, :a, 'done', :n, 100, :h, now(), now())"
            ),
            {"b": batch, "t": tenant, "i": client, "a": uuid.uuid4(), "n": count, "h": "0" * 64},
        )
        for position, account in enumerate(made):
            connection.execute(
                text(
                    "insert into accounts (account_id, tenant_id, batch_id, position, country, "
                    "phone_tail, phone_sealed, blind_index, state, storage_key, wrapped_key, "
                    "master_key_id) values (:a, :t, :b, :p, 'TR', :tail, 'sealed', :bi, :s, "
                    "'files/x', 'wrapped', 'm1')"
                ),
                {
                    "a": account,
                    "t": tenant,
                    "b": batch,
                    "p": position,
                    "tail": f"{position:04d}",
                    "bi": uuid.uuid4().hex * 2,
                    "s": state,
                },
            )
    return made


def assign(staff: TestClient, center: Center, account_ids: list[str], did: str) -> Any:
    return staff.post(
        "/hub/v1/staff/assignments",
        json={"account_ids": account_ids, "installation_id": did},
        headers=center.headers(may=["hub.assign"]),
    )


def account_row(engine: Engine, account: str) -> Any:
    with engine.connect() as connection:
        return connection.execute(
            text(
                "select state, review_reason, assigned_installation from accounts where account_id = :a"
            ),
            {"a": account},
        ).one()


def lease_row(engine: Engine, lease: str) -> Any:
    with engine.connect() as connection:
        return connection.execute(
            text("select state, end_reason, outcome from leases where lease_id = :l"), {"l": lease}
        ).one()


def ready(
    hub: TestClient, website: Website, staff: TestClient, center: Center, engine: Engine, n: int = 1
) -> tuple[Team, list[str]]:
    team = Team(hub, website)
    assert team.assignments() == []  # met by the hub: now it can be assigned to
    made = accounts(engine, n)
    assigned = assign(staff, center, made, team.did)
    assert assigned.status_code == 200, assigned.text
    assert assigned.json() == {"assigned": n, "skipped": 0}
    return team, made


# ------------------------------------------------------------------ one holder per account


def test_an_assigned_account_is_leased_once_and_nobody_else_can_hold_it(
    hub: TestClient, website: Website, staff: TestClient, center: Center, engine: Engine
) -> None:
    team, (account,) = ready(hub, website, staff, center, engine)

    (listed,) = team.assignments()
    assert (listed["account_id"], listed["state"], listed["lease"]) == (account, "available", None)
    granted = team.lease(account)
    assert granted.status_code == 201, granted.text
    lease = granted.json()
    assert lease["state"] == "active" and lease["fencing"] >= 1
    again = team.lease(account)
    assert again.status_code == 200 and again.json()["lease_id"] == lease["lease_id"]
    assert account_row(engine, account).state == "leased"
    assert team.assignments()[0]["lease"]["lease_id"] == lease["lease_id"]

    other = Team(hub, website)
    other.assignments()
    assert other.lease(account).status_code == 404  # not assigned to it
    # Staff cannot move a leased account to another computer either.
    assert assign(staff, center, [account], other.did).json() == {"assigned": 0, "skipped": 1}


def test_the_fencing_number_grows_with_every_lease(
    hub: TestClient, website: Website, staff: TestClient, center: Center, engine: Engine
) -> None:
    team, (one, two) = ready(hub, website, staff, center, engine, n=2)
    first = team.lease(one).json()
    released = team.call(
        "POST", f"{LEASES}/{first['lease_id']}/release", json={"fencing": first["fencing"]}
    )
    assert released.status_code == 200, released.text
    assert account_row(engine, one).state == "available"
    second = team.lease(one).json()
    third = team.lease(two).json()
    assert first["fencing"] < second["fencing"] < third["fencing"]


def test_a_delivery_the_computer_could_not_take_goes_to_review_with_its_reason(
    hub: TestClient, website: Website, staff: TestClient, center: Center, engine: Engine
) -> None:
    """Released free, it would only be leased to the same computer again (the audit of
    2026-11-30, H-INTAKE-3): with a reason, it goes to staff instead."""
    team, (account,) = ready(hub, website, staff, center, engine)
    lease = team.lease(account).json()
    why = "The computer it was leased to could not import it: the import did not finish."

    released = team.call(
        "POST",
        f"{LEASES}/{lease['lease_id']}/release",
        json={"fencing": lease["fencing"], "review": why},
    )

    assert released.status_code == 200, released.text
    assert (account_row(engine, account).state, account_row(engine, account).review_reason) == (
        "review",
        why,
    )
    assert lease_row(engine, lease["lease_id"]).state == "released"
    too_long = team.call(
        "POST",
        f"{LEASES}/{lease['lease_id']}/release",
        json={"fencing": lease["fencing"], "review": "x" * 201},
    )
    assert too_long.status_code == 422


def test_a_result_with_the_right_fencing_is_applied(
    hub: TestClient, website: Website, staff: TestClient, center: Center, engine: Engine
) -> None:
    team, (account,) = ready(hub, website, staff, center, engine)
    lease = team.lease(account).json()

    wrong = team.call(
        "POST",
        f"{LEASES}/{lease['lease_id']}/complete",
        json={"fencing": lease["fencing"] + 99, "outcome": "done"},
    )
    assert wrong.status_code == 409 and wrong.json()["error"]["code"] == "LEASE_ENDED"
    assert account_row(engine, account).state == "review"
    assert account_row(engine, account).review_reason == REVIEW_LATE


def test_completed_work_settles_the_account(
    hub: TestClient, website: Website, staff: TestClient, center: Center, engine: Engine
) -> None:
    team, (done, gone) = ready(hub, website, staff, center, engine, n=2)
    for account, outcome in ((done, "done"), (gone, "gone")):
        lease = team.lease(account).json()
        answer = team.call(
            "POST",
            f"{LEASES}/{lease['lease_id']}/complete",
            json={"fencing": lease["fencing"], "outcome": outcome},
        )
        assert answer.status_code == 200, answer.text
        assert answer.json()["outcome"] == outcome
        assert account_row(engine, account).state == outcome
        assert lease_row(engine, lease["lease_id"]).state == "completed"


# ------------------------------------------------------------------ renewal and expiry


def test_renewing_keeps_the_leases_held_and_names_the_ones_lost(
    hub: TestClient, website: Website, staff: TestClient, center: Center, engine: Engine
) -> None:
    team, (account,) = ready(hub, website, staff, center, engine)
    lease = team.lease(account).json()
    foreign = str(uuid.uuid4())

    answer = team.call("POST", f"{LEASES}/renew", json={"lease_ids": [lease["lease_id"], foreign]})

    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert [each["lease_id"] for each in body["renewed"]] == [lease["lease_id"]]
    assert body["renewed"][0]["expires_at"] >= lease["expires_at"]
    assert body["lost"] == [foreign]


def test_a_silent_computers_lease_runs_out_and_its_account_goes_to_review(
    hub: TestClient,
    website: Website,
    staff: TestClient,
    center: Center,
    engine: Engine,
    database: HubDatabase,
) -> None:
    team, (account,) = ready(hub, website, staff, center, engine)
    lease = team.lease(account).json()
    with engine.begin() as connection:
        connection.execute(
            text(
                "update leases set granted_at = now() - interval '2 hours', expires_at = now() - interval '1 second' where lease_id = :l"
            ),
            {"l": lease["lease_id"]},
        )

    assert sweep(database) == 1

    assert lease_row(engine, lease["lease_id"]).state == "expired"
    row = account_row(engine, account)
    assert (row.state, row.review_reason) == ("review", REVIEW_SILENT)
    renewed = team.call("POST", f"{LEASES}/renew", json={"lease_ids": [lease["lease_id"]]}).json()
    assert renewed["lost"] == [lease["lease_id"]]
    late = team.call(
        "POST",
        f"{LEASES}/{lease['lease_id']}/complete",
        json={"fencing": lease["fencing"], "outcome": "done"},
    )
    assert late.status_code == 409
    assert account_row(engine, account).state == "review", "a late result is never applied"
    assert team.lease(account).status_code == 409

    # Staff settle it, and it can be worked again.
    settled = staff.post(
        f"/hub/v1/staff/review/{account}",
        json={"to": "available"},
        headers=center.headers(may=["hub.assign"]),
    )
    assert settled.status_code == 200, settled.text
    assert team.lease(account).status_code == 201


def test_a_lease_that_ran_out_unswept_is_ended_when_the_account_is_asked_for(
    hub: TestClient, website: Website, staff: TestClient, center: Center, engine: Engine
) -> None:
    team, (account,) = ready(hub, website, staff, center, engine)
    lease = team.lease(account).json()
    with engine.begin() as connection:
        connection.execute(
            text(
                "update leases set granted_at = now() - interval '2 hours', expires_at = now() - interval '1 second' where lease_id = :l"
            ),
            {"l": lease["lease_id"]},
        )

    answer = team.lease(account)

    assert answer.status_code == 409 and answer.json()["error"]["code"] == "IN_REVIEW"
    assert lease_row(engine, lease["lease_id"]).state == "expired"
    assert account_row(engine, account).state == "review"


def test_the_heartbeat_renews_the_leases_it_names(
    hub: TestClient, website: Website, staff: TestClient, center: Center, engine: Engine
) -> None:
    team, (account,) = ready(hub, website, staff, center, engine)
    lease = team.lease(account).json()
    token = team.token()
    headers = {
        "Authorization": f"DPoP {token}",
        "DPoP": team.installation.proof("GET", HUB + CONNECT, token),
        "Saba-Client-Version": "2026.11.0",
    }

    def envelope(kind: str, data: dict[str, Any], seq: int) -> dict[str, Any]:
        return {
            "v": 1,
            "id": f"m-{seq}",
            "type": kind,
            "seq": seq,
            "ts": datetime.now(UTC).isoformat(),
            "data": data,
        }

    with hub.websocket_connect(CONNECT, headers=headers) as socket:
        socket.send_json(envelope("hello", {"version": "2026.11.0"}, 1))
        assert socket.receive_json()["type"] == "hello.ok"
        socket.send_json(envelope("heartbeat", {"leases": [lease["lease_id"], "not-a-lease"]}, 2))
        answer = socket.receive_json()

    assert answer["type"] == "heartbeat.ok"
    assert answer["data"]["leases"] == {"renewed": [], "lost": [], "error": "BAD_ID"}
    with hub.websocket_connect(
        CONNECT, headers={**headers, "DPoP": team.installation.proof("GET", HUB + CONNECT, token)}
    ) as socket:
        socket.send_json(envelope("hello", {"version": "2026.11.0"}, 1))
        socket.receive_json()
        socket.send_json(envelope("heartbeat", {"leases": [lease["lease_id"]]}, 2))
        answer = socket.receive_json()
    assert [each["lease_id"] for each in answer["data"]["leases"]["renewed"]] == [lease["lease_id"]]


# ------------------------------------------------------------------ revoked, refused


def test_a_revoked_installations_leases_end_and_their_accounts_go_to_review(
    hub: TestClient, website: Website, staff: TestClient, center: Center, engine: Engine
) -> None:
    team, (account,) = ready(hub, website, staff, center, engine)
    lease = team.lease(account).json()
    batch = website.revocations(
        [{"seq": 1, "kind": "installation", "id": team.did, "at": datetime.now(UTC).isoformat()}]
    )

    assert hub.post("/hub/v1/revocations", json={"batch": batch}).status_code == 200

    assert lease_row(engine, lease["lease_id"]).state == "revoked"
    row = account_row(engine, account)
    assert (row.state, row.review_reason) == ("review", REVIEW_REVOKED)
    assert team.call("GET", ASSIGNMENTS).status_code == 401


def test_a_revoked_sessions_leases_end_too(
    hub: TestClient, website: Website, staff: TestClient, center: Center, engine: Engine
) -> None:
    team, (account,) = ready(hub, website, staff, center, engine)
    lease = team.lease(account).json()
    batch = website.revocations(
        [
            {
                "seq": 1,
                "kind": "session",
                "id": team.claims["sid"],
                "at": datetime.now(UTC).isoformat(),
            }
        ]
    )

    assert hub.post("/hub/v1/revocations", json={"batch": batch}).status_code == 200

    assert lease_row(engine, lease["lease_id"]).state == "revoked"
    assert account_row(engine, account).state == "review"


def test_a_clients_program_holds_no_lease_and_a_token_without_the_scope_none_either(
    hub: TestClient, website: Website, staff: TestClient, center: Center, engine: Engine
) -> None:
    _, (account,) = ready(hub, website, staff, center, engine)
    client = Team(
        hub, website, knd="client", ten=str(uuid.uuid4()), scope="hub:intake hub:assignments"
    )
    assert client.call("GET", ASSIGNMENTS).status_code == 403
    assert client.lease(account).status_code == 403
    narrow = Team(hub, website, scope="hub:events")
    assert narrow.call("GET", ASSIGNMENTS).status_code == 403


# ------------------------------------------------------------------ staff


def test_staff_see_the_inventory_and_who_holds_what(
    hub: TestClient, website: Website, staff: TestClient, center: Center, engine: Engine
) -> None:
    team, (held, free) = ready(hub, website, staff, center, engine, n=2)
    lease = team.lease(held).json()

    listed = staff.get("/hub/v1/staff/accounts", headers=center.headers()).json()
    assert listed["total"] == 2
    assert listed["by_state"]["leased"] == 1 and listed["by_state"]["available"] == 1
    by_id = {item["account_id"]: item for item in listed["items"]}
    assert by_id[held]["lease"]["lease_id"] == lease["lease_id"]
    assert by_id[free]["assigned_installation"] == team.did and by_id[free]["lease"] is None
    assert "phone_sealed" not in by_id[held] and "wrapped_key" not in by_id[held]
    only = staff.get(
        "/hub/v1/staff/accounts", params={"state": "leased"}, headers=center.headers()
    ).json()
    assert [item["account_id"] for item in only["items"]] == [held]

    live = staff.get("/hub/v1/staff/leases", headers=center.headers()).json()
    assert live["live"] == 1 and live["items"][0]["installation_id"] == team.did


def test_assigning_needs_hub_assign_and_a_team_computer_that_stands(
    hub: TestClient, website: Website, staff: TestClient, center: Center, engine: Engine
) -> None:
    team = Team(hub, website)
    team.assignments()
    (account,) = accounts(engine, 1)
    body = {"account_ids": [account], "installation_id": team.did}

    assert (
        staff.post("/hub/v1/staff/assignments", json=body, headers=center.headers()).status_code
        == 403
    )
    assert (
        staff.post(
            "/hub/v1/staff/assignments", json=body, headers=center.headers(may=["hub.manage"])
        ).status_code
        == 403
    )
    nowhere = {"account_ids": [account], "installation_id": "DV-NOBODY"}
    assert (
        staff.post(
            "/hub/v1/staff/assignments", json=nowhere, headers=center.headers(may=["hub.assign"])
        ).status_code
        == 404
    )
    assert assign(staff, center, [account], team.did).json() == {"assigned": 1, "skipped": 0}
    released = staff.post(
        "/hub/v1/staff/assignments/release",
        json={"account_ids": [account]},
        headers=center.headers(may=["hub.assign"]),
    )
    assert released.json() == {"unassigned": 1, "skipped": 0}
    assert account_row(engine, account).assigned_installation is None
