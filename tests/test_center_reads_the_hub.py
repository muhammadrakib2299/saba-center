"""H-16, D220: center.sabamobela.com reads the hub for the person signed in there.

The hub here is a stand-in that checks what the real one checks -- with the hub's own
`verify_assertion` and center's public key -- and answers as the staff process would. So the
two halves are proven against each other: what center signs is what the hub takes.

And the rules around it: on a PC the hub's pages are not the desktop app's; on a server without
its key the hub is *not connected*; a person without `hub.read` is refused; filters travel and
blank ones do not; the hub refusing center's signature is said in one sentence; the settings are
a server's alone.
"""

from __future__ import annotations

import base64
import json
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.hub.auth.dpop import MemoryReplayStore
from app.hub.staff import StaffRefused, load_dashboard_key, verify_assertion
from app.server.config import Settings, get_settings
from app.server.infra import hub_staff
from app.server.infra import secrets as secrets_mod
from app.server.infra.secrets import secret_box
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import auth
from app.server.services import center as center_service

PUBLIC = "https://center.example"
PROXY = "172.28.0.10"
STRANGER = "93.184.216.34"
HEADERS = {"X-Requested-With": "tg-sell"}
OWNER = "owner@example.test"
MEMBER = "member@example.test"
PASSWORD = "the-owner-passw0rd"
THEIRS = "the-member-passw0rd"
PEPPER = "a-secret-made-on-the-server-and-kept-there-0123456789"
STAFF_URL = "http://hub-staff.test:8771"


class Hub:
    """The hub's staff process as center meets it: it checks the assertion as the real one does,
    keeps what was asked, and answers what it is told to."""

    def __init__(self) -> None:
        self.private = Ed25519PrivateKey.generate()
        self.replay = MemoryReplayStore()
        self.asked: list[tuple[str, dict[str, str], str]] = []
        self.may: list[frozenset[str]] = []
        self.status = 200
        self.body: dict[str, Any] = {
            "installations": {
                "total": 3,
                "clients": 2,
                "team": 1,
                "online": 2,
                "revoked": 0,
                "new_7d": 1,
            },
            "tenants": 2,
            "events": {
                "today": 4,
                "last_7_days": 9,
                "all": 30,
                "last_at": "2026-11-24T10:00:00+00:00",
                "types_today": [{"type": "sale.completed", "count": 3}],
                "by_day": [{"day": "2026-11-24", "count": 4}],
            },
            "online_within_seconds": 150,
            "accounts": {
                "today": 2,
                "last_7_days": 5,
                "last_30_days": 9,
                "available": 8,
                "quarantined": 1,
                "total": 9,
                "by_country": [{"country": "BD", "count": 8}],
            },
            "deliveries": {"waiting": 1, "open": 0, "failed_7d": 0},
        }

    def private_b64(self) -> str:
        pem = self.private.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption())
        return base64.b64encode(pem).decode("ascii")

    def public_b64(self) -> str:
        pem = self.private.public_key().public_bytes(
            Encoding.PEM, PublicFormat.SubjectPublicKeyInfo
        )
        return base64.b64encode(pem).decode("ascii")

    def transport(self) -> httpx.MockTransport:
        key = load_dashboard_key(self.public_b64())

        def handle(request: httpx.Request) -> httpx.Response:
            scheme, _, token = request.headers.get("authorization", "").partition(" ")
            try:
                assert scheme == "Bearer"
                caller = verify_assertion(token, key=key, replay=self.replay)
            except (AssertionError, StaffRefused):
                return httpx.Response(401, json={"error": {"code": "UNAUTHORIZED"}})
            person = caller.person
            self.may.append(caller.may)
            self.asked.append((request.url.path, dict(request.url.params), person))
            return httpx.Response(self.status, content=json.dumps(self.body).encode())

        return httpx.MockTransport(handle)


@pytest.fixture(autouse=True)
def _a_fresh_process():
    secret_box.lock()
    auth.reset_for_tests()
    center_service.reset_for_tests()
    secrets_mod._machine_pepper.cache_clear()
    yield
    hub_staff.use_transport_for_tests(None)
    secret_box.lock()
    auth.reset_for_tests()
    center_service.reset_for_tests()
    secrets_mod._machine_pepper.cache_clear()


@pytest.fixture
def hub() -> Hub:
    made = Hub()
    hub_staff.use_transport_for_tests(made.transport())
    return made


@pytest.fixture
def people(center_gateway):
    center_gateway.member(OWNER, PASSWORD, display_name="Pat Owner")
    center_gateway.member(MEMBER, THEIRS, display_name="Sam Member")
    return center_gateway


def _server(monkeypatch, *, hub: Hub | None) -> None:
    monkeypatch.setenv("TGSELL_PUBLIC_URL", PUBLIC)
    monkeypatch.setenv("TGSELL_TRUSTED_PROXY", PROXY)
    monkeypatch.setenv("TGSELL_PEPPER", PEPPER)
    if hub is None:
        monkeypatch.delenv("TGSELL_HUB_STAFF_URL", raising=False)
        monkeypatch.delenv("TGSELL_HUB_DASHBOARD_KEY", raising=False)
    else:
        monkeypatch.setenv("TGSELL_HUB_STAFF_URL", STAFF_URL)
        monkeypatch.setenv("TGSELL_HUB_DASHBOARD_KEY", hub.private_b64())
    get_settings.cache_clear()
    secrets_mod._machine_pepper.cache_clear()
    ensure_schema()


def _signed_in(people, email: str = OWNER, password: str = PASSWORD) -> TestClient:
    client = TestClient(create_app(), base_url=PUBLIC, client=(PROXY, 40000))
    client.headers["x-forwarded-for"] = STRANGER
    answer = client.post(
        "/api/v1/auth/login",
        json={"identifier": email, "password": password, "code": people.code(email)},
        headers=HEADERS,
    )
    assert answer.status_code == 200, answer.text
    assert answer.json()["authenticated"] is True, answer.text
    return client


def test_the_overview_is_the_hubs_answer_for_the_person_asking(
    monkeypatch, people, hub: Hub
) -> None:
    _server(monkeypatch, hub=hub)
    owner = _signed_in(people)

    assert owner.get("/api/v1/hub/status").json() == {"connected": True}
    answer = owner.get("/api/v1/hub/overview")

    assert answer.status_code == 200, answer.text
    assert answer.json() == hub.body
    path, params, person = hub.asked[-1]
    assert path == "/hub/v1/staff/overview" and params == {}
    assert person.startswith("user:") and "@" not in person


def test_filters_travel_to_the_hub_and_blank_ones_do_not(monkeypatch, people, hub: Hub) -> None:
    _server(monkeypatch, hub=hub)
    owner = _signed_in(people)

    hub.body = {"total": 0, "items": []}
    owner.get("/api/v1/hub/installations", params={"kind": "team", "q": "", "state": "online"})
    hub.body = {"items": [], "before": None}
    owner.get("/api/v1/hub/events", params={"type": "sale.", "before": 40, "limit": 20})

    assert hub.asked[0][:2] == (
        "/hub/v1/staff/installations",
        {"kind": "team", "state": "online", "limit": "50", "offset": "0"},
    )
    assert hub.asked[1][:2] == (
        "/hub/v1/staff/events",
        {"type": "sale.", "before": "40", "limit": "20"},
    )
    assert owner.get("/api/v1/hub/installations", params={"kind": "both"}).status_code == 422


def test_every_read_carries_an_assertion_of_its_own(monkeypatch, people, hub: Hub) -> None:
    """The stand-in keeps every id, as the hub's replay store does: two reads, two assertions."""
    _server(monkeypatch, hub=hub)
    owner = _signed_in(people)

    assert owner.get("/api/v1/hub/overview").status_code == 200
    assert owner.get("/api/v1/hub/overview").status_code == 200
    assert len(hub.asked) == 2


def test_a_person_without_hub_read_is_refused(monkeypatch, people, hub: Hub) -> None:
    _server(monkeypatch, hub=hub)
    _signed_in(people)  # the first to sign in is the owner
    member = _signed_in(people, MEMBER, THEIRS)

    answer = member.get("/api/v1/hub/overview")

    assert answer.status_code == 403
    assert hub.asked == []


def test_the_hub_refusing_this_sites_signature_is_said_in_one_sentence(
    monkeypatch, people, hub: Hub
) -> None:
    _server(monkeypatch, hub=hub)
    owner = _signed_in(people)
    # Center signs with a key the hub does not hold: a deploy made one half and not the other.
    hub_staff.use_transport_for_tests(Hub().transport())

    answer = owner.get("/api/v1/hub/overview")

    assert answer.status_code == 502
    assert answer.json()["code"] == "hub.unavailable"
    assert "signature" in answer.json()["detail"]


def test_an_answer_the_hub_shaped_wrongly_is_not_passed_on(monkeypatch, people, hub: Hub) -> None:
    _server(monkeypatch, hub=hub)
    owner = _signed_in(people)
    hub.body = {"installations": "everything"}

    answer = owner.get("/api/v1/hub/overview")

    assert answer.status_code == 502
    assert answer.json()["code"] == "hub.unavailable"


def test_a_server_without_its_key_says_the_hub_is_not_connected(monkeypatch, people) -> None:
    _server(monkeypatch, hub=None)
    owner = _signed_in(people)

    assert owner.get("/api/v1/hub/status").json() == {"connected": False}
    answer = owner.get("/api/v1/hub/overview")

    assert answer.status_code == 503
    assert answer.json()["code"] == "hub.not_connected"


def test_on_a_pc_the_hubs_pages_are_not_the_desktop_apps(center_gateway) -> None:
    center_gateway.member(OWNER, PASSWORD)
    ensure_schema()
    client = TestClient(create_app(), base_url="http://127.0.0.1:8765")
    signed = client.post(
        "/api/v1/auth/login",
        json={"identifier": OWNER, "password": PASSWORD, "code": center_gateway.code(OWNER)},
        headers=HEADERS,
    )
    assert signed.status_code == 200, signed.text

    answer = client.get("/api/v1/hub/overview")

    assert answer.status_code == 503
    assert "desktop app" in answer.json()["detail"]


def test_the_hubs_address_and_key_are_a_servers_alone(monkeypatch) -> None:
    monkeypatch.delenv("TGSELL_PUBLIC_URL", raising=False)
    monkeypatch.setenv("TGSELL_HUB_STAFF_URL", STAFF_URL)
    with pytest.raises(ValidationError, match="server"):
        Settings()
    monkeypatch.delenv("TGSELL_HUB_STAFF_URL")
    monkeypatch.setenv("TGSELL_HUB_DASHBOARD_KEY", Hub().private_b64())
    with pytest.raises(ValidationError, match="server"):
        Settings()


def test_deliveries_travel_to_the_hub_and_come_back_shaped(monkeypatch, people, hub: Hub) -> None:
    _server(monkeypatch, hub=hub)
    owner = _signed_in(people)
    row = {
        "batch_id": "0192f8d4-0000-7000-8000-000000000001",
        "tenant_id": "5f0c1d2e-0000-4000-8000-000000000001",
        "installation_id": "CL-abc",
        "state": "done",
        "note": None,
        "file_count": 3,
        "total_bytes": 300,
        "created_at": "2026-11-24T10:00:00+00:00",
        "committed_at": "2026-11-24T10:01:00+00:00",
        "finished_at": "2026-11-24T10:02:00+00:00",
        "accepted": 2,
        "duplicate": 1,
        "rejected": 0,
        "quarantined": 0,
        "error": None,
    }
    hub.body = {"total": 1, "items": [row]}

    listed = owner.get("/api/v1/hub/deliveries", params={"state": "done"})

    assert listed.status_code == 200, listed.text
    assert listed.json()["items"][0]["accepted"] == 2
    assert hub.asked[-1][:2] == (
        "/hub/v1/staff/deliveries",
        {"state": "done", "limit": "50", "offset": "0"},
    )
    hub.body = {
        **row,
        "files": {
            "pending": 0,
            "received": 0,
            "accepted": 2,
            "duplicate": 1,
            "rejected": 0,
            "quarantined": 0,
        },
        "problems": [
            {"position": 2, "name": "f0002.sealed", "state": "duplicate", "reason": "Already."}
        ],
    }
    one = owner.get(f"/api/v1/hub/deliveries/{row['batch_id']}")
    assert one.status_code == 200 and one.json()["problems"][0]["state"] == "duplicate"
    assert owner.get("/api/v1/hub/deliveries/not-an-id-at-all-not-an-id-at-all").status_code == 502


def test_a_delivery_center_handed_over_is_shown_like_any_other(
    monkeypatch, people, hub: Hub
) -> None:
    """A batch center hands over names no computer (D234): the key it came by instead. The
    page's shape said every delivery has a computer, so the first such batch -- always the
    newest, so always on the first page -- turned the whole list into an error."""
    _server(monkeypatch, hub=hub)
    owner = _signed_in(people)
    row = {
        "batch_id": "0192f8d4-0000-7000-8000-000000000002",
        "tenant_id": "5f0c1d2e-0000-4000-8000-000000000001",
        "installation_id": None,
        "source": "center",
        "sender": "key:ab12cd34",
        "state": "received",
        "note": "Batch 12 · center d1",
        "file_count": 3,
        "total_bytes": 300,
        "created_at": "2026-11-25T10:00:00+00:00",
        "committed_at": "2026-11-25T10:01:00+00:00",
        "finished_at": None,
        "accepted": 0,
        "duplicate": 0,
        "rejected": 0,
        "quarantined": 0,
        "error": None,
    }
    hub.body = {"total": 1, "items": [row]}

    listed = owner.get("/api/v1/hub/deliveries")

    assert listed.status_code == 200, listed.text
    (shown,) = listed.json()["items"]
    assert (shown["installation_id"], shown["source"], shown["sender"]) == (
        None,
        "center",
        "key:ab12cd34",
    )
    hub.body = {
        **row,
        "files": {
            "pending": 0,
            "received": 3,
            "accepted": 0,
            "duplicate": 0,
            "rejected": 0,
            "quarantined": 0,
        },
        "problems": [],
    }
    one = owner.get(f"/api/v1/hub/deliveries/{row['batch_id']}")
    assert one.status_code == 200 and one.json()["sender"] == "key:ab12cd34"


def test_tying_a_key_to_a_client_makes_the_client_known_at_the_hub(
    monkeypatch, people, hub: Hub
) -> None:
    """H-26, D234: a key for /upload is made for one client. Before it is made the hub is told
    of the client, by the person making it and with ``hub.manage`` -- a client who never ran
    the program has no row there, and no key is made for one the hub would not take."""
    _server(monkeypatch, hub=hub)
    owner = _signed_in(people)
    tenant = "5f0c1d2e-0000-4000-8000-00000000000a"
    # A client of the website's, as it confirms them (D254) before the hub is told of them.
    people.client("asha@example.test", "Asha Rahman", account_id=tenant)
    hub.body = {"tenant_id": tenant, "status": "active", "created": True}

    made = owner.post(
        "/api/v1/api-keys",
        json={
            "name": "Asha's uploader",
            "scopes": ["imports.run"],
            "client": tenant.upper(),
            "client_label": "Asha Rahman",
        },
        headers=HEADERS,
    )

    assert made.status_code == 201, made.text
    assert (made.json()["key"]["client"], made.json()["key"]["client_label"]) == (
        tenant,
        "Asha Rahman",
    )
    path, _, person = hub.asked[-1]
    assert path == f"/hub/v1/staff/tenants/{tenant}"
    assert person.startswith("user:")
    assert hub.may[-1] == frozenset({"hub.manage"})
    # A key that sends no files names no client, and the hub is not asked anything.
    asked = len(hub.asked)
    plain = owner.post("/api/v1/api-keys", json={"name": "Prices"}, headers=HEADERS)
    assert plain.status_code == 201 and plain.json()["key"]["client"] is None
    assert len(hub.asked) == asked


def test_no_key_is_made_for_a_client_the_hub_did_not_take(monkeypatch, people, hub: Hub) -> None:
    _server(monkeypatch, hub=hub)
    owner = _signed_in(people)
    people.client("uploader@example.test", account_id="5f0c1d2e-0000-4000-8000-00000000000a")
    hub.status = 404

    refused = owner.post(
        "/api/v1/api-keys",
        json={
            "name": "Uploader",
            "scopes": ["imports.run"],
            "client": "5f0c1d2e-0000-4000-8000-00000000000a",
        },
        headers=HEADERS,
    )

    assert refused.status_code == 404, refused.text
    assert owner.get("/api/v1/api-keys", headers=HEADERS).json() == []


def test_limits_are_changed_at_the_hub_only_by_a_person_who_may(
    monkeypatch, people, hub: Hub
) -> None:
    _server(monkeypatch, hub=hub)
    owner = _signed_in(people)
    _signed_in(people, MEMBER, THEIRS)
    tenant = "5f0c1d2e-0000-4000-8000-000000000001"
    limits = {
        "files_per_batch": 500,
        "bytes_per_batch": 2147483648,
        "batches_per_day": 3,
        "batches_per_day_per_computer": 20,
        "open_batches_per_computer": 5,
    }
    hub.body = {
        "tenant_id": tenant,
        "own_limits": {"files_per_batch": 500, "batches_per_day": 3},
        "limits": limits,
    }

    done = owner.put(
        f"/api/v1/hub/clients/{tenant}/limits",
        json={"files_per_batch": 500, "batches_per_day": 3},
        headers=HEADERS,
    )

    assert done.status_code == 200, done.text
    assert done.json()["own_limits"] == {"files_per_batch": 500, "batches_per_day": 3}
    assert hub.may[-1] == frozenset({"hub.manage"})
    from sqlalchemy import select

    from app.server.infra.db import session_scope
    from app.server.infra.models import AuditEvent

    with session_scope() as session:
        line = session.scalars(
            select(AuditEvent).where(AuditEvent.action == "hub.limits_changed")
        ).one()
        assert line.entity_id == tenant and line.after == {
            "files_per_batch": 500,
            "batches_per_day": 3,
        }
    member = _signed_in(people, MEMBER, THEIRS)
    assert (
        member.put(
            f"/api/v1/hub/clients/{tenant}/limits", json={"batches_per_day": 3}, headers=HEADERS
        ).status_code
        == 403
    )
    too_big = owner.put(
        f"/api/v1/hub/clients/{tenant}/limits", json={"files_per_batch": 10**9}, headers=HEADERS
    )
    assert too_big.status_code == 422


def test_accounts_and_leases_travel_to_the_hub_and_come_back_shaped(
    monkeypatch, people, hub: Hub
) -> None:
    _server(monkeypatch, hub=hub)
    owner = _signed_in(people)
    account = "0d1c2b3a-0000-4000-8000-000000000001"
    hub.body = {
        "total": 1,
        "by_state": {"available": 0, "leased": 1},
        "items": [
            {
                "account_id": account,
                "tenant_id": "5f0c1d2e-0000-4000-8000-000000000001",
                "country": "TR",
                "phone_tail": "0445",
                "state": "leased",
                "review_reason": None,
                "assigned_installation": "DV-TEAM1",
                "assigned_at": "2026-11-24T10:00:00+00:00",
                "assigned_by": "user:1",
                "created_at": "2026-11-24T09:00:00+00:00",
                "batch_id": "7a7a7a7a-0000-4000-8000-000000000001",
                "lease": {
                    "lease_id": "1e1e1e1e-0000-4000-8000-000000000001",
                    "fencing": 7,
                    "installation_id": "DV-TEAM1",
                    "expires_at": "2026-11-24T10:10:00+00:00",
                },
            }
        ],
    }

    answer = owner.get("/api/v1/hub/accounts", params={"state": "leased", "country": "TR"})

    assert answer.status_code == 200, answer.text
    assert answer.json()["items"][0]["lease"]["fencing"] == 7
    path, params, _ = hub.asked[-1]
    assert path == "/hub/v1/staff/accounts"
    assert params["state"] == "leased" and params["country"] == "TR"
    assert "tenant" not in params, "a blank filter does not travel"
    hub.body = {"live": 0, "in_review": 2, "items": []}
    assert owner.get("/api/v1/hub/leases", params={"state": "expired"}).json()["in_review"] == 2
    assert hub.asked[-1][1]["state"] == "expired"


def test_accounts_are_assigned_at_the_hub_only_by_a_person_who_may(
    monkeypatch, people, hub: Hub
) -> None:
    _server(monkeypatch, hub=hub)
    owner = _signed_in(people)
    account = "0d1c2b3a-0000-4000-8000-000000000001"
    hub.body = {"assigned": 1, "skipped": 0}

    done = owner.post(
        "/api/v1/hub/assignments",
        json={"account_ids": [account.upper()], "installation_id": "DV-TEAM1"},
        headers=HEADERS,
    )

    assert done.status_code == 200, done.text
    assert done.json() == {"assigned": 1, "skipped": 0}
    assert hub.may[-1] == frozenset({"hub.assign"})
    from sqlalchemy import select

    from app.server.infra.db import session_scope
    from app.server.infra.models import AuditEvent

    with session_scope() as session:
        line = session.scalars(select(AuditEvent).where(AuditEvent.action == "hub.assigned")).one()
        assert line.entity_id == "DV-TEAM1"
        assert line.after["accounts"] == [account]
    member = _signed_in(people, MEMBER, THEIRS)
    body = {"account_ids": [account], "installation_id": "DV-TEAM1"}
    assert member.post("/api/v1/hub/assignments", json=body, headers=HEADERS).status_code == 403
    odd = {"account_ids": ["not-an-id"], "installation_id": "DV-TEAM1"}
    assert owner.post("/api/v1/hub/assignments", json=odd, headers=HEADERS).status_code == 422

    hub.status = 409
    hub.body = {"error": {"code": "NOT_IN_REVIEW", "message": "This account is not in review."}}
    refused = owner.post(f"/api/v1/hub/review/{account}", json={"to": "available"}, headers=HEADERS)
    assert refused.status_code == 409
    assert "This account is not in review." in refused.text


def test_the_kill_switch_is_thrown_at_the_hub_only_by_a_person_who_may(
    monkeypatch, people, hub: Hub
) -> None:
    _server(monkeypatch, hub=hub)
    owner = _signed_in(people)
    hub.body = {"stopped": 1}

    done = owner.post(
        "/api/v1/hub/stop/installations",
        json={"installation_ids": ["DV-TEAM1"], "reason": "a stolen laptop"},
        headers=HEADERS,
    )

    assert done.status_code == 200, done.text
    assert hub.may[-1] == frozenset({"hub.stop"})
    path, _, _ = hub.asked[-1]
    assert path == "/hub/v1/staff/stop/installations"
    hub.body = {"stopped": True, "reason": "an incident", "set_by": "user:1", "set_at": None}
    fleet = owner.put(
        "/api/v1/hub/stop/fleet", json={"on": True, "reason": "an incident"}, headers=HEADERS
    )
    assert fleet.status_code == 200 and fleet.json()["stopped"] is True
    from sqlalchemy import select

    from app.server.infra.db import session_scope
    from app.server.infra.models import AuditEvent

    with session_scope() as session:
        actions = set(session.scalars(select(AuditEvent.action)))
    assert {"hub.stopped", "hub.fleet_stopped"} <= actions
    member = _signed_in(people, MEMBER, THEIRS)
    refused = member.put(
        "/api/v1/hub/stop/fleet", json={"on": True, "reason": "why not"}, headers=HEADERS
    )
    assert refused.status_code == 403
    short = owner.put("/api/v1/hub/stop/fleet", json={"on": True, "reason": ""}, headers=HEADERS)
    assert short.status_code == 422


# ------------------------------------------------------------------ D252: a delivery key's client


ASHA = "5f0c1d2e-0000-4000-8000-00000000000a"
BINA = "5f0c1d2e-0000-4000-8000-00000000000b"
HOUSE = "5f0c1d2e-0000-4000-8000-0000000000ff"


def _tenant(tenant_id: str, *, kind: str = "client", status: str = "active", accounts: int = 0):
    limits = {
        "files_per_batch": 500,
        "bytes_per_batch": 1,
        "batches_per_day": 1,
        "batches_per_day_per_computer": 1,
        "open_batches_per_computer": 1,
    }
    return {
        "tenant_id": tenant_id,
        "status": status,
        "kind": kind,
        "created_at": None,
        "computers": 0,
        "batches_30d": 2,
        "accounts": accounts,
        "last_batch_at": None,
        "own_limits": {},
        "limits": limits,
    }


def test_a_delivery_key_is_not_made_without_its_client(monkeypatch, people, hub: Hub) -> None:
    """D252: where deliveries go on to the hub, a key that delivers and names no client was a
    key every upload refused -- found out by the sender, after choosing their files. It is not
    made; the hub is not asked anything."""
    _server(monkeypatch, hub=hub)
    owner = _signed_in(people)

    refused = owner.post(
        "/api/v1/api-keys",
        json={"name": "Remote partner (importer)", "scopes": ["imports.run"]},
        headers=HEADERS,
    )

    assert refused.status_code == 422, refused.text
    assert refused.json()["code"] == "key.no_client"
    assert hub.asked == []
    assert owner.get("/api/v1/api-keys", headers=HEADERS).json() == []


def test_the_key_dialog_offers_the_hubs_clients_by_the_names_keys_gave_them(
    monkeypatch, people, hub: Hub
) -> None:
    """D252: the hub knows clients by id alone; a key tied to one carries what the team calls
    them. The dialog's list is both -- never the house, which takes no client's files."""
    _server(monkeypatch, hub=hub)
    owner = _signed_in(people)
    people.client("asha@example.test", "Asha Rahman", account_id=ASHA)
    hub.body = {"tenant_id": ASHA, "status": "active", "created": True}
    made = owner.post(
        "/api/v1/api-keys",
        json={
            "name": "Asha's uploader",
            "scopes": ["imports.run"],
            "client": ASHA,
            "client_label": "Asha Rahman",
        },
        headers=HEADERS,
    )
    assert made.status_code == 201, made.text
    assert made.json()["key"]["needs_client"] is False
    hub.body = {
        "total": 3,
        "defaults": _tenant(ASHA)["limits"],
        "items": [
            _tenant(BINA, status="suspended", accounts=40),
            _tenant(HOUSE, kind="house", accounts=900),
            _tenant(ASHA, accounts=1200),
        ],
    }

    listed = owner.get("/api/v1/api-keys/clients", headers=HEADERS)

    assert listed.status_code == 200, listed.text
    body = listed.json()
    assert (body["connected"], body["may_tie"], body["error"]) == (True, True, None)
    assert [(c["tenant_id"], c["label"], c["status"]) for c in body["items"]] == [
        (ASHA, "Asha Rahman", "active"),
        (BINA, "", "suspended"),
    ]
    assert body["items"][0]["accounts"] == 1200 and body["items"][0]["live_keys"] == 1
    path, params, _ = hub.asked[-1]
    assert path == "/hub/v1/staff/tenants" and params == {"limit": "200", "offset": "0"}


def test_the_hub_not_answering_still_offers_the_clients_keys_name(
    monkeypatch, people, hub: Hub
) -> None:
    _server(monkeypatch, hub=hub)
    owner = _signed_in(people)
    people.client("asha@example.test", "Asha Rahman", account_id=ASHA)
    hub.body = {"tenant_id": ASHA, "status": "active", "created": True}
    owner.post(
        "/api/v1/api-keys",
        json={"name": "Asha", "scopes": ["imports.run"], "client": ASHA, "client_label": "Asha"},
        headers=HEADERS,
    )
    hub.status = 503

    listed = owner.get("/api/v1/api-keys/clients", headers=HEADERS).json()

    assert listed["error"]
    assert [(c["tenant_id"], c["label"]) for c in listed["items"]] == [(ASHA, "Asha")]


def test_a_key_made_before_this_without_a_client_says_it_needs_one(
    monkeypatch, people, hub: Hub
) -> None:
    """A delivery key minted before D252, or on a copy with no hub yet, is listed as needing a
    client -- and given one, the same key no longer does."""
    from app.server.infra.db import session_scope
    from app.server.services import api_keys

    _server(monkeypatch, hub=hub)
    owner = _signed_in(people)
    with session_scope() as session:
        key_id = api_keys.mint(session, name="Old uploader", scopes=["imports.run"]).row.id

    (row,) = owner.get("/api/v1/api-keys", headers=HEADERS).json()
    assert row["needs_client"] is True
    people.client("asha@example.test", "Asha Rahman", account_id=ASHA)
    hub.body = {"tenant_id": ASHA, "status": "active", "created": False}
    set_ = owner.patch(
        f"/api/v1/api-keys/{key_id}",
        json={"client": ASHA, "client_label": "Asha"},
        headers=HEADERS,
    )
    assert set_.status_code == 200, set_.text
    assert (set_.json()["client"], set_.json()["needs_client"]) == (ASHA, False)


# ------------------------------------------------- D254: the team's own key, a client found


def test_a_key_for_the_teams_own_accounts_names_no_client(monkeypatch, people, hub: Hub) -> None:
    """D254 (the owner, 30 Nov 2026): a key may deliver the team's own accounts. It names no
    client, so the hub is asked nothing when it is made, and it is ready at /upload."""
    _server(monkeypatch, hub=hub)
    owner = _signed_in(people)

    made = owner.post(
        "/api/v1/api-keys",
        json={"name": "Our importer", "scopes": ["imports.run"], "delivers_for": "team"},
        headers=HEADERS,
    )

    assert made.status_code == 201, made.text
    key = made.json()["key"]
    assert (key["delivers_for"], key["client"], key["client_label"], key["needs_client"]) == (
        "team",
        None,
        "",
        False,
    )
    assert hub.asked == []
    checked = TestClient(create_app(), base_url=PUBLIC, client=(PROXY, 40000)).get(
        "/api/v1/imports/key",
        headers={"x-forwarded-for": STRANGER, "x-api-key": made.json()["token"]},
    )
    assert checked.status_code == 200, checked.text
    body = checked.json()
    assert (body["ready"], body["to_the_hub"]) == (True, True)
    assert "team's own stock" in body["detail"]


def test_a_key_is_for_the_team_or_a_client_never_both(monkeypatch, people, hub: Hub) -> None:
    _server(monkeypatch, hub=hub)
    owner = _signed_in(people)

    refused = owner.post(
        "/api/v1/api-keys",
        json={
            "name": "Both",
            "scopes": ["imports.run"],
            "delivers_for": "team",
            "client": ASHA,
        },
        headers=HEADERS,
    )

    assert refused.status_code == 422, refused.text
    assert refused.json()["code"] == "key.whose_both"
    assert hub.asked == []


def test_a_client_is_found_on_the_website_by_name_or_email(monkeypatch, people, hub: Hub) -> None:
    """D254: on 30 Nov the hub had met no client and the dialog offered only a box for an id no
    page showed. Clients are found on sabamobela.com now, as the person making the key, each
    with what the hub holds for them."""
    _server(monkeypatch, hub=hub)
    owner = _signed_in(people)
    people.client("asha@example.test", "Asha Rahman", account_id=ASHA)
    people.client("bina@example.test", "Bina Das", account_id=BINA)
    people.client("old@example.test", "Asha Old", status="closed")
    hub.body = {"total": 1, "items": [_tenant(ASHA, accounts=12)]}

    found = owner.get("/api/v1/api-keys/clients", params={"q": "asha"}, headers=HEADERS)

    assert found.status_code == 200, found.text
    body = found.json()
    assert (body["website"], body["error"]) == ("ok", None)
    assert [(c["tenant_id"], c["name"], c["email"], c["source"]) for c in body["items"]] == [
        (ASHA, "Asha Rahman", "asha@example.test", "website")
    ]
    assert (body["items"][0]["accounts"], body["items"][0]["status"]) == (12, "active")
    by_mail = owner.get("/api/v1/api-keys/clients", params={"q": "bina@"}, headers=HEADERS)
    assert [c["tenant_id"] for c in by_mail.json()["items"]] == [BINA]
    assert by_mail.json()["items"][0]["status"] == "unknown"  # the hub has not met her yet


def test_an_account_id_is_confirmed_with_the_website(monkeypatch, people, hub: Hub) -> None:
    """D254: an id typed instead is asked of the website before a key is tied to it. Unknown,
    closed and blocked are each refused, in words that say what to do."""
    _server(monkeypatch, hub=hub)
    owner = _signed_in(people)
    people.client("asha@example.test", "Asha Rahman", account_id=ASHA)
    closed = people.client("gone@example.test", status="closed")
    blocked = people.client("held@example.test", status="suspended")
    hub.body = {"total": 0, "items": []}

    confirmed = owner.get(f"/api/v1/api-keys/clients/{ASHA.upper()}", headers=HEADERS)
    assert confirmed.status_code == 200, confirmed.text
    assert (confirmed.json()["tenant_id"], confirmed.json()["name"]) == (ASHA, "Asha Rahman")
    for account_id, code in (
        (BINA, "key.client_unknown"),
        (closed.account_id, "key.client_closed"),
        (blocked.account_id, "key.client_suspended"),
    ):
        refused = owner.get(f"/api/v1/api-keys/clients/{account_id}", headers=HEADERS)
        assert refused.status_code == 422, refused.text
        assert refused.json()["code"] == code
    # And the same at Create: no key, and the hub never told of an unknown "client".
    made = owner.post(
        "/api/v1/api-keys",
        json={"name": "Phantom", "scopes": ["imports.run"], "client": BINA},
        headers=HEADERS,
    )
    assert made.status_code == 422 and made.json()["code"] == "key.client_unknown"
    assert all(not path.endswith(f"/tenants/{BINA}") for path, _, _ in hub.asked)


def test_a_key_made_for_a_client_takes_their_name_when_none_is_given(
    monkeypatch, people, hub: Hub
) -> None:
    _server(monkeypatch, hub=hub)
    owner = _signed_in(people)
    people.client("asha@example.test", "Asha Rahman", account_id=ASHA)
    hub.body = {"tenant_id": ASHA, "status": "active", "created": True}

    made = owner.post(
        "/api/v1/api-keys",
        json={
            "name": "Asha's",
            "scopes": ["imports.run"],
            "delivers_for": "client",
            "client": ASHA,
        },
        headers=HEADERS,
    )

    assert made.status_code == 201, made.text
    key = made.json()["key"]
    assert (key["delivers_for"], key["client"], key["client_label"]) == (
        "client",
        ASHA,
        "Asha Rahman",
    )


def test_a_website_without_lookups_never_refuses_a_client_the_hub_knows(
    monkeypatch, people, hub: Hub
) -> None:
    """A website from before D254 answers the lookups' addresses with a plain NOT_FOUND, the
    answer it gives any page it lacks. That is never read as *no such client*: a client the hub
    already holds is tied as before (D252); one it does not hold waits for a check that works."""
    _server(monkeypatch, hub=hub)
    owner = _signed_in(people)
    people.without_client_lookups = True
    hub.body = {"total": 1, "items": [_tenant(ASHA, accounts=3)]}

    known = owner.post(
        "/api/v1/api-keys",
        json={"name": "Asha's", "scopes": ["imports.run"], "client": ASHA},
        headers=HEADERS,
    )
    assert known.status_code == 201, known.text

    unknown = owner.post(
        "/api/v1/api-keys",
        json={"name": "Bina's", "scopes": ["imports.run"], "client": BINA},
        headers=HEADERS,
    )
    assert unknown.status_code == 503, unknown.text
    assert unknown.json()["code"] == "key.client_unconfirmed"

    searched = owner.get("/api/v1/api-keys/clients", params={"q": "asha"}, headers=HEADERS)
    assert searched.status_code == 200 and searched.json()["website"] == "unreachable"
    assert searched.json()["error"]


def test_a_member_who_may_not_view_clients_on_the_website_is_told_so(
    monkeypatch, people, hub: Hub
) -> None:
    _server(monkeypatch, hub=hub)
    owner = _signed_in(people)
    people.may_find_clients = False
    hub.body = {"total": 0, "items": []}

    searched = owner.get("/api/v1/api-keys/clients", params={"q": "asha"}, headers=HEADERS)
    assert searched.json()["website"] == "forbidden"
    assert "Clients: View" in searched.json()["error"]

    made = owner.post(
        "/api/v1/api-keys",
        json={"name": "Asha's", "scopes": ["imports.run"], "client": ASHA},
        headers=HEADERS,
    )
    assert made.status_code == 503 and "Clients: View" in made.json()["detail"]


def test_on_a_server_a_key_carries_only_what_works_from_another_machine(
    monkeypatch, people, hub: Hub
) -> None:
    """D254: on a server every caller is another machine (D211). The permissions a remote door
    or the remote MCP's tools ask for are offered; the others did nothing and are refused."""
    _server(monkeypatch, hub=hub)
    owner = _signed_in(people)

    listed = owner.get("/api/v1/api-keys/scopes", headers=HEADERS).json()
    scopes = {scope["key"]: scope["remote"] for scope in listed}
    assert scopes["imports.run"] and scopes["prices.read"]
    assert scopes["audit.read"] and scopes["hub.read"]  # the MCP's activity_log and fleet
    assert scopes["settings.manage"] is False and scopes["sell.run"] is False

    refused = owner.post(
        "/api/v1/api-keys",
        json={"name": "Everything", "scopes": ["prices.read", "settings.manage", "sell.run"]},
        headers=HEADERS,
    )
    assert refused.status_code == 422, refused.text
    assert refused.json()["code"] == "key.scope_not_remote"
    assert "settings.manage" in refused.json()["detail"]


def test_my_account_shows_the_persons_website_account_id(monkeypatch, people, hub: Hub) -> None:
    """D254: the owner asked to see the ID on the profile page. The website sends it with every
    sign-in; My account shows it."""
    _server(monkeypatch, hub=hub)
    owner = _signed_in(people)

    me = owner.get("/api/v1/me", headers=HEADERS)

    assert me.status_code == 200, me.text
    assert me.json()["website_account_id"] == people.members[OWNER].account_id


def test_a_website_that_is_busy_is_not_said_as_a_sign_in_that_ended(
    monkeypatch, people, hub: Hub
) -> None:
    """Review of D254: only a 401 means the person's website session ended. The website's own
    rate limit is the website not answering now -- try again -- never "sign in again"."""
    _server(monkeypatch, hub=hub)
    owner = _signed_in(people)
    people.client_lookups_refused_with = 429
    hub.body = {"total": 0, "items": []}

    searched = owner.get("/api/v1/api-keys/clients", params={"q": "asha"}, headers=HEADERS)

    assert searched.status_code == 200, searched.text
    assert searched.json()["website"] == "unreachable"
    assert "Sign out" not in (searched.json()["error"] or "")


def test_a_search_is_two_characters_once_its_blanks_are_gone(monkeypatch, people, hub: Hub) -> None:
    _server(monkeypatch, hub=hub)
    owner = _signed_in(people)

    short = owner.get("/api/v1/api-keys/clients", params={"q": "a "}, headers=HEADERS)

    assert short.status_code == 422, short.text
    assert short.json()["code"] == "key.search_short"
