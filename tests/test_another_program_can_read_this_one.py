"""A program on this machine can call the API, and it is bounded by the same matrix a person is.

The operator's ask, on 2026-09-10: *"I want to connect this project with API with a different
project — realtime pricing APIs, accounts information APIs."*

It could not be done, and not because the endpoints were missing. There are about a hundred and
seventy of them and they answer every one of those questions already. What was missing was a way
for anything but a browser to authenticate: the app takes a session **cookie** plus an
``X-Requested-With`` header, and another program has neither.

**D75** adds a credential a program sends deliberately. The tests below are mostly about the
lines that are *not* relaxed along with it — the loopback guard, the permission matrix, and the
one escalation that would undo the whole thing.

Why the CSRF header is dropped for a key and for nothing else: that header exists because a
cookie is *ambient*. The browser attaches it to any request to this origin, including one made
by a page the operator merely visited, so a second factor is needed to show the request came
from our own code. A key is never ambient — the only way it is on a request is that the caller
put it there — so a header alongside it would prove nothing the key does not already prove.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import ApiKey
from tests.conftest import TEST_PASSPHRASE

CSRF = {"X-Requested-With": "tg-sell"}
BASE = "http://127.0.0.1:8765"

TEST_OWNER_PASSWORD = "Keeper-Pass-2026-x1"


@pytest.fixture()
def owner(client: TestClient) -> TestClient:
    """An installation with an owner, signed in, able to mint keys."""
    client.post("/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF)
    claimed = client.post(
        "/api/v1/auth/claim",
        json={
            "username": "owner",
            "email": "owner@example.com",
            "phone": "+44 7911 123456",
            "password": TEST_OWNER_PASSWORD,
        },
        headers=CSRF,
    )
    assert claimed.status_code == 200, claimed.text
    return client


def mint(owner: TestClient, name: str, scopes: list[str] | None = None, **extra) -> str:
    response = owner.post(
        "/api/v1/api-keys",
        json={"name": name, "scopes": scopes or [], "expires_in_days": None, **extra},
        headers=CSRF,
    )
    assert response.status_code == 201, response.text
    return response.json()["token"]


def machine(app, token: str) -> TestClient:
    """A client that is a *program*: a key, no cookie jar, and no CSRF header anywhere."""
    return TestClient(app, base_url=BASE, headers={"X-API-Key": token})


# ============================================================ the door itself


def test_a_program_reads_the_prices_with_a_key_and_no_cookie(owner: TestClient) -> None:
    """The whole point, in one call."""
    token = mint(owner, "pricing site")
    other = machine(owner.app, token)

    response = other.get("/api/v1/prices/best")
    assert response.status_code == 200, response.text
    assert isinstance(response.json(), list)

    # And it really is keyless-cookie access, not the fixture's session leaking through.
    assert not other.cookies


def test_the_bearer_spelling_works_too(owner: TestClient) -> None:
    """``Authorization: Bearer`` is what an HTTP library does by default; ``X-API-Key`` is
    what a person writing one line of curl reaches for. Both, or the first integration
    attempt fails for a reason that has nothing to do with the design."""
    token = mint(owner, "dashboard")
    other = TestClient(owner.app, base_url=BASE, headers={"Authorization": f"Bearer {token}"})
    assert other.get("/api/v1/accounts/stats").status_code == 200


def test_a_key_needs_no_csrf_header_and_a_cookie_still_does(owner: TestClient) -> None:
    """The exemption, and its exact boundary.

    A keyed POST goes through without ``X-Requested-With``; the same POST from a signed-in
    browser without it is still refused. Both halves, because dropping the header for keys
    would be a real weakening if it dropped it for cookies too.
    """
    token = mint(owner, "ops", ["settings.manage"])
    other = machine(owner.app, token)

    keyed = other.put("/api/v1/settings/verify_concurrency", json={"value": 6})
    assert keyed.status_code == 200, keyed.text

    from_browser = owner.put("/api/v1/settings/verify_concurrency", json={"value": 5})
    assert from_browser.status_code == 403
    assert from_browser.json()["code"] == "request.csrf"


def test_the_loopback_guard_still_applies_to_a_key(owner: TestClient) -> None:
    """A key is not a way in from anywhere else. It is a way in *for another program here*.

    This is the line that makes the whole feature safe to ship on an app that holds the vault:
    the credential changes who may call, never from where.
    """
    token = mint(owner, "pricing site")
    elsewhere = TestClient(
        owner.app,
        base_url="http://tg-sell.attacker.example",
        headers={"X-API-Key": token},
    )
    response = elsewhere.get("/api/v1/prices/best")
    assert response.status_code == 403
    assert response.json()["code"] == "request.csrf"


# ============================================================ what a key may do


def test_a_key_with_no_scopes_reads_everything_and_changes_nothing(owner: TestClient) -> None:
    """The default, and the shape a pricing feed wants.

    Read-only is not a flag on the key — it is what holding no permissions *means*. Every
    route that changes something names a permission, so a key with an empty list is refused
    by the same dependency that refuses a member, with the same message.
    """
    token = mint(owner, "pricing site")
    other = machine(owner.app, token)

    for path in ("/api/v1/prices", "/api/v1/prices/best", "/api/v1/accounts/stats"):
        assert other.get(path).status_code == 200, path

    refused = other.post(
        "/api/v1/sell/runs", json={"buyer": "tg_get2", "phones": ["5926270412"], "dry_run": True}
    )
    assert refused.status_code == 403, refused.text
    assert refused.json()["code"] == "auth.forbidden"


def test_a_scope_is_a_permission_a_person_could_hold(owner: TestClient) -> None:
    """Not a parallel vocabulary. The same keys, checked by the same dependency."""
    listed = owner.get("/api/v1/api-keys/scopes")
    assert listed.status_code == 200
    keys = {row["key"] for row in listed.json()}

    from app.server.services import permissions

    assert keys == {item.key for item in permissions.PERMISSIONS if not item.owner_only}

    invented = owner.post(
        "/api/v1/api-keys",
        json={"name": "bad", "scopes": ["everything"], "expires_in_days": None},
        headers=CSRF,
    )
    assert invented.status_code == 422, invented.text
    assert "everything" in invented.json()["detail"]


def test_an_owner_only_permission_cannot_be_put_in_a_config_file(owner: TestClient) -> None:
    """An owner-only permission is owner-only because a person holds it and can be asked
    about it. A key is a string in somebody else's configuration."""
    from app.server.services import permissions

    reserved = next((p.key for p in permissions.PERMISSIONS if p.owner_only), None)
    if reserved is None:  # pragma: no cover - the matrix currently has one
        pytest.skip("no owner-only permission to test with")

    refused = owner.post(
        "/api/v1/api-keys",
        json={"name": "too much", "scopes": [reserved], "expires_in_days": None},
        headers=CSRF,
    )
    assert refused.status_code == 422, refused.text


def test_a_key_cannot_mint_another_key(owner: TestClient) -> None:
    """The one escalation that would undo everything else here.

    A key carrying ``settings.manage`` can change settings — that is what it was given. If it
    could also mint keys, it could mint one carrying anything, and a scoped credential that
    can rewrite its own scope is not a scoped credential.
    """
    token = mint(owner, "ops", ["settings.manage"])
    other = machine(owner.app, token)

    refused = other.post(
        "/api/v1/api-keys", json={"name": "mine now", "scopes": [], "expires_in_days": None}
    )
    assert refused.status_code == 403, refused.text
    assert "person" in refused.json()["detail"].lower()

    # Nor revoke the one it is using, which is the same escalation wearing a different hat.
    assert other.delete("/api/v1/api-keys/1").status_code == 403


# ============================================================ turning one off


def test_a_revoked_key_is_refused_from_the_next_request(owner: TestClient) -> None:
    token = mint(owner, "pricing site")
    other = machine(owner.app, token)
    assert other.get("/api/v1/prices/best").status_code == 200

    listed = owner.get("/api/v1/api-keys").json()
    assert len(listed) == 1
    revoked = owner.delete(f"/api/v1/api-keys/{listed[0]['id']}", headers=CSRF)
    assert revoked.status_code == 200
    assert revoked.json()["state"] == "revoked"

    after = other.get("/api/v1/prices/best")
    assert after.status_code == 401, after.text
    assert after.json()["code"] == "auth.api_key"

    # Revoked, not deleted: the audit log names what it did, so the row has to survive it.
    still_listed = owner.get("/api/v1/api-keys", params={"include_revoked": True}).json()
    assert len(still_listed) == 1


def test_an_expired_key_stops_working_without_anybody_acting(owner: TestClient) -> None:
    token = mint(owner, "temporary", expires_in_days=1)
    other = machine(owner.app, token)
    assert other.get("/api/v1/prices/best").status_code == 200

    with session_scope() as session:
        row = session.scalars(__import__("sqlalchemy").select(ApiKey)).one()
        row.expires_at = utcnow() - timedelta(seconds=1)

    assert other.get("/api/v1/prices/best").status_code == 401


def test_a_header_that_is_not_one_of_our_keys_leaves_the_cookie_alone(owner: TestClient) -> None:
    """A stray `Authorization` header must not lock the operator out of their own screen.

    Some tool or proxy putting one on a browser request is not a failed sign-in — it is not a
    sign-in at all. So a value that is not *shaped like* one of our tokens falls through and the
    cookie decides, exactly as it did before keys existed.

    The other half of the same rule is asserted below: a token that **is** shaped like ours and
    does not resolve is a 401 even with a valid cookie present, because an integration that
    "works" only because a session cookie was lying around is one that breaks the day it is
    deployed anywhere else.
    """
    stray = owner.get("/api/v1/health", headers={"Authorization": "Basic Zm9vOmJhcg=="})
    assert stray.status_code == 200, stray.text

    signed_in = owner.get(
        "/api/v1/accounts/stats", headers={"Authorization": "Bearer github_pat_x"}
    )
    assert signed_in.status_code == 200, "not our token, so the cookie still decides"

    ours_but_wrong = owner.get(
        "/api/v1/accounts/stats", headers={"X-API-Key": "tgs_deadbeefcafe_wrong"}
    )
    assert ours_but_wrong.status_code == 401, "a key that fails is reported, never fallen back on"
    assert ours_but_wrong.json()["code"] == "auth.api_key"


def test_a_made_up_key_is_refused_and_is_not_a_hint(owner: TestClient) -> None:
    other = machine(owner.app, "tgs_deadbeefcafe_notarealsecretatall")
    response = other.get("/api/v1/prices/best")
    assert response.status_code == 401
    # And not with the vault's words on it: telling a program whose key was revoked
    # that 'the vault is locked' sends whoever is debugging it to the wrong machine.
    assert response.json()["code"] == "auth.api_key"
    assert "vault" not in response.json()["title"].lower()
    # The reply says the key is not valid. It does not say whether the *prefix* existed,
    # which would turn this into an oracle for which keys are real.
    assert "prefix" not in response.text.lower()


# ============================================================ what is written down


def test_the_secret_is_shown_once_and_stored_nowhere(owner: TestClient) -> None:
    """The property that makes "has this leaked?" answerable."""
    token = mint(owner, "pricing site")

    listed = owner.get("/api/v1/api-keys").json()
    assert len(listed) == 1
    body = str(listed[0])
    assert token not in body
    secret = token.split("_")[-1]
    assert secret not in body

    with session_scope() as session:
        row = session.scalars(__import__("sqlalchemy").select(ApiKey)).one()
        assert secret not in row.secret_hash
        assert len(row.secret_hash) == 64, "sha-256, hex"


def test_the_audit_log_names_the_key_that_acted(owner: TestClient) -> None:
    """A keyed change and a person's change must be tellable apart afterwards. They are
    the same routes, so the only place the difference can live is the actor."""
    token = mint(owner, "ops", ["settings.manage"])
    other = machine(owner.app, token)
    assert other.put("/api/v1/settings/verify_concurrency", json={"value": 6}).status_code == 200

    trail = owner.get("/api/v1/audit", params={"action": "settings.update"}).json()
    actors = {row["actor"] for row in trail["items"]}
    assert "key:ops" in actors, actors


def test_the_calls_column_is_what_makes_revoking_possible(owner: TestClient) -> None:
    """Nobody turns off a key they cannot tell is unused."""
    token = mint(owner, "pricing site")
    other = machine(owner.app, token)
    for _ in range(3):
        other.get("/api/v1/prices/best")

    row = owner.get("/api/v1/api-keys").json()[0]
    assert row["calls"] == 3
    assert row["last_used_at"] is not None


# ============================================================ the pricing answer


def test_the_best_price_per_country_is_one_call(owner: TestClient, selling_world) -> None:
    """The routing answer, without owning any stock.

    ``POST /sell/overview`` already computes it and is scoped to inventory — a country with no
    accounts in it is simply absent from the reply. That is right for the sell dialog and
    useless to anything asking what the market is doing.
    """
    from app.server.services import buyers as buyers_service
    from app.server.services import pricing

    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, "tglion")
        # The shape TG-Lion actually publishes, and one the parsers read. Written with escapes
        # rather than the glyphs themselves so this file stays legible in a terminal that is
        # not on a UTF-8 code page — which is the one this project is developed on.
        pricing.ingest_price_list(
            session,
            buyer,
            "\U0001f1e9\U0001f1ea+49–DE: 1.40$\n\U0001f1eb\U0001f1f7+33–FR: 0.90$",
        )

    token = mint(owner, "pricing site")
    rows = machine(owner.app, token).get("/api/v1/prices/best").json()

    by_country = {row["country_iso"]: row for row in rows}
    assert "de" in by_country, rows
    assert by_country["de"]["price_cents"] == 140
    assert by_country["de"]["buyer"] == "tglion"
    assert by_country["de"]["country_name"]
    # Highest payer first, so a caller reading the top of the list is reading the answer.
    assert rows[0]["country_iso"] == "de"
    # And every other buyer is on the row with its own reason, so one number can be checked.
    assert isinstance(by_country["de"]["alternatives"], list)


def test_a_country_nobody_prices_is_answered_rather_than_omitted(
    owner: TestClient, selling_world
) -> None:
    """*"No buyer wants Cape Verde"* and *"you spelled it wrong"* must be different replies."""
    token = mint(owner, "pricing site")
    other = machine(owner.app, token)

    rows = other.get("/api/v1/prices/best", params={"country": "cv"}).json()
    assert len(rows) == 1
    assert rows[0]["country_iso"] == "cv"
    assert rows[0]["buyer"] is None
    assert rows[0]["reason"], "it has to say why, not just return null"

    bad = other.get("/api/v1/prices/best", params={"country": "germany"})
    assert bad.status_code == 409, bad.text
