"""H-16, D220: the hub's staff API -- what center's server reads for the people signed in there.

Two halves. The assertion center signs is checked here with real keys and no database: the
person it names comes back, and every other assertion is refused -- another key, another
audience or issuer, too old, too long-lived, made in the future, missing a claim, used twice,
not EdDSA. The routes are checked against PostgreSQL (skipped without
`SABA_HUB_TEST_DATABASE_URL`), the hub connected as its own role, with events sent the way a
desktop sends them. And the two processes stay apart: the programs' hub has no staff route, the
staff process has no program route.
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
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.hub.auth.dpop import MemoryReplayStore
from app.hub.auth.keys import WebsiteKeys
from app.hub.config import HubSettings
from app.hub.db import HubDatabase
from app.hub.main import create_app, create_staff_app
from app.hub.staff import (
    DASHBOARD_ISSUER,
    MAX_LIFE_SECONDS,
    STAFF_AUDIENCE,
    StaffRefused,
    load_dashboard_key,
    verify_assertion,
)
from tests.hub_database import as_the_hubs_role, fresh_database, needs_database
from tests.hub_fakes import HUB, Installation, Website

OVERVIEW = "/hub/v1/staff/overview"
INSTALLATIONS = "/hub/v1/staff/installations"
STAFF_EVENTS = "/hub/v1/staff/events"
VERIFY = "/hub/v1/staff/events/verify"
EVENTS = "/hub/v1/events"


class Center:
    """center.sabamobela.com's server as the hub sees it: a key, and assertions signed with it."""

    def __init__(self) -> None:
        self.private = Ed25519PrivateKey.generate()

    def public_pem(self) -> str:
        return (
            self.private.public_key()
            .public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)
            .decode("ascii")
        )

    def public_b64(self) -> str:
        """As `deploy/deploy.sh` writes it into `deploy/.env`."""
        return base64.b64encode(self.public_pem().encode("ascii")).decode("ascii")

    def assertion(self, **changes: Any) -> str:
        """An assertion for person 7; ``changes`` replace claims, None leaves one out."""
        now = int(time.time())
        claims: dict[str, Any] = {
            "iss": DASHBOARD_ISSUER,
            "aud": STAFF_AUDIENCE,
            "sub": "person-7",
            "iat": now,
            "exp": now + 60,
            "jti": uuid.uuid4().hex,
        }
        for name, value in changes.items():
            if value is None:
                claims.pop(name, None)
            else:
                claims[name] = value
        return jwt.encode(claims, self.private, algorithm="EdDSA")

    def headers(self, **changes: Any) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.assertion(**changes)}"}


@pytest.fixture
def center() -> Center:
    return Center()


def check(center: Center, token: str, replay: MemoryReplayStore | None = None) -> str:
    key = load_dashboard_key(center.public_b64())
    # `is None`, not `or`: an empty store has no length, and would be replaced by a new one.
    store = replay if replay is not None else MemoryReplayStore()
    return verify_assertion(token, key=key, replay=store).person


# ------------------------------------------------------------------ the assertion


def test_centers_assertion_names_the_person_asking(center: Center) -> None:
    assert check(center, center.assertion()) == "person-7"


def test_an_assertion_is_taken_once(center: Center) -> None:
    replay = MemoryReplayStore()
    token = center.assertion()
    assert check(center, token, replay) == "person-7"
    with pytest.raises(StaffRefused, match="used before"):
        check(center, token, replay)


def test_an_assertion_signed_with_another_key_is_refused(center: Center) -> None:
    with pytest.raises(StaffRefused):
        check(center, Center().assertion())


@pytest.mark.parametrize(
    "changes",
    [
        {"aud": "saba-hub"},
        {"iss": "saba-center"},
        {"jti": None},
        {"sub": None},
        {"exp": None},
        {"iat": None},
    ],
    ids=[
        "the programs' audience",
        "the website's issuer",
        "no id",
        "nobody",
        "no expiry",
        "no iat",
    ],
)
def test_an_assertion_that_is_not_centers_for_the_staff_api_is_refused(
    center: Center, changes: dict[str, Any]
) -> None:
    with pytest.raises(StaffRefused):
        check(center, center.assertion(**changes))


def test_an_expired_assertion_is_refused(center: Center) -> None:
    now = int(time.time())
    with pytest.raises(StaffRefused, match="expired"):
        check(center, center.assertion(iat=now - 100, exp=now - 30))


def test_an_assertion_that_lives_longer_than_a_request_is_refused(center: Center) -> None:
    now = int(time.time())
    with pytest.raises(StaffRefused, match="longer"):
        check(center, center.assertion(iat=now, exp=now + MAX_LIFE_SECONDS + 1))


def test_an_assertion_made_in_the_future_is_refused(center: Center) -> None:
    now = int(time.time())
    with pytest.raises(StaffRefused):
        check(center, center.assertion(iat=now + 60, exp=now + 90))


def test_a_person_the_hub_could_not_record_is_refused(center: Center) -> None:
    with pytest.raises(StaffRefused, match="nobody"):
        check(center, center.assertion(sub="a person; drop table"))


def test_an_assertion_not_signed_with_eddsa_is_refused(center: Center) -> None:
    now = int(time.time())
    forged = jwt.encode(
        {
            "iss": DASHBOARD_ISSUER,
            "aud": STAFF_AUDIENCE,
            "sub": "person-7",
            "iat": now,
            "exp": now + 60,
            "jti": uuid.uuid4().hex,
        },
        "a secret anyone could guess, and long enough",
        algorithm="HS256",
    )
    with pytest.raises(StaffRefused, match="EdDSA"):
        check(center, forged)


def test_the_key_is_read_as_deploy_writes_it_and_as_a_pem(center: Center) -> None:
    assert load_dashboard_key(center.public_b64()) is not None
    assert load_dashboard_key(center.public_pem()) is not None
    p256 = ec.generate_private_key(ec.SECP256R1()).public_key()
    pem = p256.public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo).decode("ascii")
    with pytest.raises(ValueError, match="Ed25519"):
        load_dashboard_key(pem)
    with pytest.raises(ValueError):
        load_dashboard_key("not a key at all")


# ------------------------------------------------------------------ two processes, kept apart


def test_the_programs_hub_has_no_staff_route(center: Center) -> None:
    website = Website()
    settings = HubSettings(jwks_url="https://website.example.test/jwks", public_url=HUB)
    with TestClient(create_app(settings, keys=WebsiteKeys(website.jwks))) as programs:
        assert programs.get(OVERVIEW, headers=center.headers()).status_code == 404


def test_the_staff_process_has_no_program_route_and_answers_its_health(center: Center) -> None:
    settings = HubSettings(dashboard_public_key=center.public_b64())
    with TestClient(create_staff_app(settings)) as staff:
        assert staff.get("/hub/v1/health").json() == {"status": "ok"}
        assert staff.post(EVENTS, json={"events": []}).status_code == 404
        assert staff.get("/hub/v1/whoami").status_code == 404


def test_without_its_database_or_its_key_the_staff_process_answers_nobody(center: Center) -> None:
    with TestClient(create_staff_app(HubSettings())) as no_key:
        assert no_key.get(OVERVIEW, headers=center.headers()).status_code == 503
    with TestClient(
        create_staff_app(HubSettings(dashboard_public_key=center.public_b64()))
    ) as no_database:
        assert no_database.get(OVERVIEW, headers=center.headers()).status_code == 503


# ------------------------------------------------------------------ the routes, on PostgreSQL


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    # Only the tests marked `needs_database` ask for it, and they are skipped before it is made.
    made = fresh_database()
    yield made
    made.dispose()


@pytest.fixture
def website() -> Website:
    return Website()


@pytest.fixture
def programs(engine: Engine, website: Website, tmp_path) -> Iterator[TestClient]:
    database = HubDatabase(as_the_hubs_role())
    settings = HubSettings(
        jwks_url="https://website.example.test/jwks", public_url=HUB, intake_dir=tmp_path / "intake"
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
            for table in (
                "events",
                "event_receipts",
                "device_cursors",
                "alerts",
                "accounts",
                "intake_files",
                "intake_batches",
                "installations",
                "tenants",
            ):
                connection.execute(text(f"delete from {table}"))
            connection.execute(text("delete from proof_ids"))
            connection.execute(
                text(
                    "update event_chain_head set last_chain_seq = 0, last_hash = :genesis "
                    "where id = 1"
                ),
                {"genesis": "0" * 64},
            )


@pytest.fixture
def staff(engine: Engine, center: Center) -> Iterator[TestClient]:
    database = HubDatabase(as_the_hubs_role())
    try:
        with TestClient(
            create_staff_app(
                HubSettings(dashboard_public_key=center.public_b64()), database=database
            )
        ) as client:
            yield client
    finally:
        database.dispose()


class Program:
    """One installation sending from its outbox, as `test_hub_events` sends."""

    def __init__(self, hub: TestClient, website: Website, **claims: Any) -> None:
        self.hub, self.website, self.installation = hub, website, Installation()
        self.claims = {"did": f"DV-{uuid.uuid4().hex[:12]}"} | claims

    def send(self, *kinds: str, start: int = 1) -> None:
        token = self.website.token(self.installation, **self.claims)
        events = [
            {
                "seq": start + index,
                "type": kind,
                "ts": datetime(2026, 11, 24, 10, 0, index, tzinfo=UTC).isoformat(),
                "subject": f"account-{start + index}",
                "data": {"n": start + index},
            }
            for index, kind in enumerate(kinds)
        ]
        answer = self.hub.post(
            EVENTS,
            json={"events": events},
            headers={
                "Authorization": f"DPoP {token}",
                "DPoP": self.installation.proof("POST", HUB + EVENTS, token),
            },
        )
        assert answer.status_code == 200, answer.text

    @property
    def did(self) -> str:
        return str(self.claims["did"])


def _client_claims() -> dict[str, Any]:
    return {"knd": "client", "ten": str(uuid.uuid4()), "scope": "hub:intake hub:events"}


@needs_database
def test_the_overview_counts_the_fleet_and_the_log(
    programs: TestClient, staff: TestClient, website: Website, center: Center
) -> None:
    team = Program(programs, website)
    client = Program(programs, website, **_client_claims())
    team.send("sale.completed", "sale.completed", "account.status_changed")
    client.send("intake.received")

    seen = staff.get(OVERVIEW, headers=center.headers())
    assert seen.status_code == 200, seen.text
    body = seen.json()
    assert body["installations"] == {
        "total": 2,
        "clients": 1,
        "team": 1,
        "online": 2,
        "revoked": 0,
        "new_7d": 2,
    }
    assert body["tenants"] == 1
    assert body["events"]["all"] == 4
    assert body["events"]["last_7_days"] == 4
    assert body["events"]["types_today"][0] == {"type": "sale.completed", "count": 2}
    assert sum(day["count"] for day in body["events"]["by_day"]) == 4
    assert seen.headers["cache-control"] == "no-store"


@needs_database
def test_installations_come_online_first_and_filter(
    programs: TestClient, staff: TestClient, website: Website, center: Center, engine: Engine
) -> None:
    quiet = Program(programs, website)
    talking = Program(programs, website, **_client_claims())
    quiet.send("app.started")
    talking.send("app.started")
    with engine.begin() as connection:
        connection.execute(
            text(
                "update installations set last_seen_at = now() - interval '1 hour' "
                "where installation_id = :id"
            ),
            {"id": quiet.did},
        )

    listed = staff.get(INSTALLATIONS, headers=center.headers()).json()
    assert listed["total"] == 2
    assert [row["installation_id"] for row in listed["items"]] == [talking.did, quiet.did]
    assert [row["online"] for row in listed["items"]] == [True, False]
    assert listed["items"][0]["kind"] == "client" and listed["items"][0]["tenant_id"]

    online = staff.get(INSTALLATIONS, params={"state": "online"}, headers=center.headers())
    assert [row["installation_id"] for row in online.json()["items"]] == [talking.did]
    team = staff.get(INSTALLATIONS, params={"kind": "team"}, headers=center.headers())
    assert [row["installation_id"] for row in team.json()["items"]] == [quiet.did]
    found = staff.get(INSTALLATIONS, params={"q": quiet.did[3:9]}, headers=center.headers())
    assert [row["installation_id"] for row in found.json()["items"]] == [quiet.did]
    nothing = staff.get(INSTALLATIONS, params={"q": "%"}, headers=center.headers())
    assert nothing.json()["items"] == []


@needs_database
def test_the_log_reads_newest_first_a_page_at_a_time_and_filters(
    programs: TestClient, staff: TestClient, website: Website, center: Center
) -> None:
    one = Program(programs, website)
    two = Program(programs, website)
    one.send("sale.completed", "sale.refused", "account.status_changed")
    two.send("sale.completed", "app.started")

    first = staff.get(STAFF_EVENTS, params={"limit": 2}, headers=center.headers()).json()
    assert [item["chain_seq"] for item in first["items"]] == [5, 4]
    assert first["before"] == 4
    second = staff.get(
        STAFF_EVENTS, params={"limit": 2, "before": first["before"]}, headers=center.headers()
    ).json()
    assert [item["chain_seq"] for item in second["items"]] == [3, 2]

    sales = staff.get(STAFF_EVENTS, params={"type": "sale."}, headers=center.headers()).json()
    assert sorted(item["type"] for item in sales["items"]) == [
        "sale.completed",
        "sale.completed",
        "sale.refused",
    ]
    exact = staff.get(STAFF_EVENTS, params={"type": "sale.completed"}, headers=center.headers())
    assert len(exact.json()["items"]) == 2
    mine = staff.get(STAFF_EVENTS, params={"installation": two.did}, headers=center.headers())
    assert {item["installation_id"] for item in mine.json()["items"]} == {two.did}
    assert mine.json()["items"][0]["data"] == {"n": 2}
    odd = staff.get(STAFF_EVENTS, params={"type": "DROP TABLE"}, headers=center.headers())
    assert odd.status_code == 200 and odd.json()["items"] == []


@needs_database
def test_the_chain_is_checked_on_demand(
    programs: TestClient, staff: TestClient, website: Website, center: Center
) -> None:
    Program(programs, website).send("app.started", "sale.completed")
    checked = staff.get(VERIFY, headers=center.headers()).json()
    assert checked == {
        "ok": True,
        "broken_at": None,
        "entries": 2,
        "anchors": 0,
        "anchor_broken": None,
    }


@needs_database
def test_every_staff_read_needs_an_assertion_of_its_own(
    programs: TestClient, staff: TestClient, center: Center
) -> None:
    headers = center.headers()
    assert staff.get(OVERVIEW, headers=headers).status_code == 200
    assert staff.get(OVERVIEW, headers=headers).status_code == 401
    assert staff.get(OVERVIEW).status_code == 401
    assert staff.get(OVERVIEW, headers={"Authorization": "DPoP x"}).status_code == 401
    assert staff.get(OVERVIEW, headers=Center().headers()).status_code == 401


@needs_database
def test_staff_see_every_clients_deliveries_and_one_in_full(
    programs: TestClient, staff: TestClient, website: Website, center: Center
) -> None:
    import hashlib

    client = Program(programs, website, **_client_claims())
    client.claims["scope"] = "hub:intake hub:intake.read"
    batch = str(uuid.uuid4())
    data = b"a sealed file"
    manifest = [
        {"name": "f0000.sealed", "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    ]

    def call(method: str, path: str, **kwargs: Any) -> Any:
        token = website.token(client.installation, **client.claims)
        headers = {
            "Authorization": f"DPoP {token}",
            "DPoP": client.installation.proof(method, HUB + path, token),
            **kwargs.pop("headers", {}),
        }
        return programs.request(method, path, headers=headers, **kwargs)

    assert (
        call(
            "POST", "/hub/v1/intake/batches", json={"batch_id": batch, "files": manifest}
        ).status_code
        == 201
    )
    assert (
        call(
            "PUT",
            f"/hub/v1/intake/batches/{batch}/files/0",
            content=data,
            headers={"Content-Range": f"bytes 0-{len(data) - 1}/{len(data)}"},
        ).status_code
        == 200
    )
    assert call("POST", f"/hub/v1/intake/batches/{batch}/commit").status_code == 200

    listed = staff.get("/hub/v1/staff/deliveries", headers=center.headers()).json()
    assert listed["total"] == 1
    assert (listed["items"][0]["batch_id"], listed["items"][0]["state"]) == (batch, "received")
    assert listed["items"][0]["tenant_id"] == client.claims["ten"]
    one = staff.get(f"/hub/v1/staff/deliveries/{batch}", headers=center.headers()).json()
    assert one["files"]["received"] == 1 and one["problems"] == []
    waiting = staff.get(
        "/hub/v1/staff/deliveries", params={"state": "open"}, headers=center.headers()
    ).json()
    assert waiting["total"] == 0
    assert (
        staff.get(f"/hub/v1/staff/deliveries/{uuid.uuid4()}", headers=center.headers()).status_code
        == 404
    )
    overview = staff.get(OVERVIEW, headers=center.headers()).json()
    assert overview["deliveries"] == {"waiting": 1, "open": 0, "failed_7d": 0}
    assert overview["accounts"]["total"] == 0


@needs_database
def test_staff_see_each_client_and_change_its_limits_only_with_hub_manage(
    programs: TestClient, staff: TestClient, website: Website, center: Center
) -> None:
    client = Program(programs, website, **_client_claims())
    client.send("app.started")  # the client is met

    listed = staff.get("/hub/v1/staff/tenants", headers=center.headers()).json()
    assert listed["total"] == 1
    row = listed["items"][0]
    assert (row["tenant_id"], row["computers"], row["own_limits"]) == (client.claims["ten"], 1, {})
    assert row["limits"] == listed["defaults"]

    path = f"/hub/v1/staff/tenants/{client.claims['ten']}/limits"
    asked = {"limits": {"files_per_batch": 500, "batches_per_day": 3}}
    assert staff.put(path, json=asked, headers=center.headers()).status_code == 403
    done = staff.put(path, json=asked, headers=center.headers(may=["hub.manage"]))
    assert done.status_code == 200, done.text
    assert done.json()["own_limits"] == {"files_per_batch": 500, "batches_per_day": 3}
    for bad in ({"files_per_batch": 10**9}, {"something": 1}, {"files_per_batch": "many"}):
        refused = staff.put(path, json={"limits": bad}, headers=center.headers(may=["hub.manage"]))
        assert refused.status_code == 422, bad
    seen = staff.get("/hub/v1/staff/tenants", headers=center.headers()).json()["items"][0]
    assert seen["own_limits"] == {"files_per_batch": 500, "batches_per_day": 3}
    other = f"/hub/v1/staff/tenants/{uuid.uuid4()}/limits"
    assert (
        staff.put(other, json=asked, headers=center.headers(may=["hub.manage"])).status_code == 404
    )

    history = staff.get("/hub/v1/staff/alerts", params={"unseen": False}, headers=center.headers())
    assert history.json()["items"][0]["kind"] == "limits.changed"
    assert history.json()["unseen"] == 0  # a change staff made is not news to staff


@needs_database
def test_an_alert_is_listed_until_it_is_seen(
    programs: TestClient, staff: TestClient, website: Website, center: Center, engine: Engine
) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                "insert into alerts (kind, message) values ('limit.daily_limit', 'Too many today.')"
            )
        )
    unseen = staff.get("/hub/v1/staff/alerts", headers=center.headers()).json()
    assert unseen["unseen"] == 1
    alert = unseen["items"][0]["alert_id"]

    assert (
        staff.post(f"/hub/v1/staff/alerts/{alert}/seen", headers=center.headers()).status_code
        == 200
    )
    assert (
        staff.post(f"/hub/v1/staff/alerts/{alert}/seen", headers=center.headers()).status_code
        == 200
    )
    after = staff.get("/hub/v1/staff/alerts", headers=center.headers()).json()
    assert after == {"unseen": 0, "items": []}
    assert (
        staff.post("/hub/v1/staff/alerts/999999/seen", headers=center.headers()).status_code == 404
    )
