"""D259: what a member connected on center.sabamobela.com comes to their own PC.

The owner, 2026-12-09: "when user install exe then after login ... also need syncs the users
connceted the telegram and proxy data also so that user don't need connecte their accounts" --
"Each member they connected their own telegram and accounts and proxy, some times proxy accounts
can be same". And, asked how: center *approves* a sign-in of the PC's own, never copies a session.

Held, with real keys and signatures (the website's Ed25519, this installation's own key, the
delivery key's X25519) and the Telegram fake:

- **whose**: a member's Telegram accounts and proxy accounts are the ones they connected, until
  disconnected or deleted; a proxy account two members connected is both members';
- **center's door** takes a member's bound token with a fresh proof of its key, and refuses one
  with no proof, a proof used twice, a token for someone center has never seen, and a PC;
- **a proxy account's credentials** arrive sealed to this PC's delivery key;
- **a Telegram account** is signed in on the PC by center's approval of the PC's own QR sign-in --
  only the member's own account, and one with a cloud password waits for it.
"""

from __future__ import annotations

import asyncio
import base64
import json
import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.hub.auth.keys import WebsiteKeys
from app.hub.sealing import unseal
from app.server.api import desktop_member
from app.server.config import get_settings
from app.server.infra import delivery_key, installation_key
from app.server.infra.db import session_scope
from app.server.infra.models import SellerAccount
from app.server.infra.telegram import get_gateway, set_gateway
from app.server.infra.telegram.fake import FakeGateway, FakeSeller
from app.server.schema import ensure_schema
from app.server.services import audit, sellers, shared_connections, users
from tests.hub_fakes import Website

CENTER = "https://center.test"
#: The reverse proxy in front of center, and a desktop out on the internet behind it.
PROXY, A_PC = "172.28.0.10", "203.0.113.7"
ALICE, BOB = str(uuid.uuid4()), str(uuid.uuid4())


def _member(session, username: str, website_account_id: str) -> None:
    user = users.create_user(
        session,
        username=username,
        email=f"{username}@example.com",
        password="A long enough password 1!",
    )
    user.website_account_id = website_account_id


def _did(session, actor: str, action: str, entity_type: str, entity_id: str) -> None:
    audit.record(session, action=action, actor=actor, entity_type=entity_type, entity_id=entity_id)


@pytest.fixture
def center(monkeypatch):
    """center's server copy: two members, what each connected, and the website's keys."""
    monkeypatch.setenv("TGSELL_PUBLIC_URL", CENTER)
    monkeypatch.setenv("TGSELL_TRUSTED_PROXY", PROXY)
    monkeypatch.setenv("TGSELL_PEPPER", "a-pepper-for-the-tests-only-0123456789")
    # No worker: with an account connected its price pass asks a buyer's own website, and which
    # of these tests it reached was a matter of timing (`bugs.md`, 2026-12-23).
    monkeypatch.setenv("TGSELL_WORKER_ENABLED", "false")
    get_settings.cache_clear()
    ensure_schema()
    website = Website()
    desktop_member.use_keys_for_tests(WebsiteKeys(website.jwks))
    set_gateway(FakeGateway())
    sellers._pending.clear()
    with session_scope() as session:
        _member(session, "alice", ALICE)
        _member(session, "bob", BOB)
        for phone, who in (("8801700000001", "alice"), ("8801700000002", "bob")):
            session.add(SellerAccount(phone=phone, label=who, authorized=True, active=True))
            _did(session, who, "seller.connected", "seller", phone)
        # Alice's second account: connected, then disconnected.
        session.add(SellerAccount(phone="8801700000003", authorized=False, active=False))
        _did(session, "alice", "seller.connected", "seller", "8801700000003")
        _did(session, "alice", "seller.disconnected", "seller", "8801700000003")
        # The same proxy account, connected by both.
        _did(session, "alice", "proxy_provider.connected", "proxy", "kookeey")
        _did(session, "bob", "proxy_provider.connected", "proxy", "kookeey")
    yield website
    desktop_member.use_keys_for_tests(None)
    set_gateway(None)
    sellers._pending.clear()


def _token(website: Website, sub: str, **changes) -> str:
    bound = SimpleNamespace(jkt=installation_key.thumbprint())
    claims = {"sub": sub, "aud": ["saba-center/tg_sell", "saba-hub"], "did": "DV-ALICEPC"}
    return website.token(bound, **(claims | changes))


def _headers(token: str, method: str, path: str) -> dict[str, str]:
    return {
        "Authorization": f"DPoP {token}",
        "DPoP": installation_key.dpop_proof(htm=method, htu=f"{CENTER}{path}", access_token=token),
    }


PATH = "/api/v1/desktop/connections"


def _ask(client: TestClient, token: str, headers: dict | None = None):
    from app.server.main import create_app  # noqa: F401  (the app is the client's)

    return client.post(
        PATH,
        json={"public_key": delivery_key.public_key(), "kid": delivery_key.key_id()},
        headers=headers if headers is not None else _headers(token, "POST", PATH),
    )


@pytest.fixture
def client(center):
    from app.server.main import create_app

    with TestClient(create_app(), base_url=CENTER, client=(PROXY, 40000)) as made:
        made.headers["x-forwarded-for"] = A_PC
        yield made


# ------------------------------------------------------------------ whose


def test_a_members_accounts_are_the_ones_they_connected(center) -> None:
    with session_scope() as session:
        assert [s.phone for s in shared_connections.sellers_of(session, ALICE)] == ["8801700000001"]
        assert [s.phone for s in shared_connections.sellers_of(session, BOB)] == ["8801700000002"]
        assert shared_connections.sellers_of(session, str(uuid.uuid4())) == []


def test_a_proxy_account_two_members_connected_is_both_members(center, monkeypatch) -> None:
    monkeypatch.setattr(shared_connections.proxy_provider, "is_connected", lambda p: p == "kookeey")
    with session_scope() as session:
        assert shared_connections.providers_of(session, ALICE) == ["kookeey"]
        assert shared_connections.providers_of(session, BOB) == ["kookeey"]
        _did(session, "bob", "proxy_provider.disconnected", "proxy", "kookeey")
    with session_scope() as session:
        assert shared_connections.providers_of(session, ALICE) == []


# ------------------------------------------------------------------ center's door


def test_center_answers_a_members_own_desktop_with_their_connections_sealed_to_it(
    center, client, monkeypatch
) -> None:
    monkeypatch.setattr(shared_connections.proxy_provider, "is_connected", lambda p: p == "kookeey")
    monkeypatch.setattr(
        shared_connections,
        "credentials",
        lambda p: {"security_name": "alice-id", "security_pass": "s3cret"},
    )

    answer = _ask(client, _token(center, ALICE))

    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert [s["phone"] for s in body["sellers"]] == ["8801700000001"]
    (proxy,) = body["proxies"]
    assert proxy["provider"] == "kookeey"
    assert "s3cret" not in answer.text, "sealed, never plain"
    opened = unseal(
        base64.b64decode(proxy["sealed"]), {delivery_key.key_id(): delivery_key.private_key()}
    )
    assert json.loads(opened) == {"security_name": "alice-id", "security_pass": "s3cret"}


def test_center_refuses_a_token_with_no_proof_or_a_proof_used_twice(center, client) -> None:
    token = _token(center, ALICE)
    assert _ask(client, token, headers={"Authorization": f"DPoP {token}"}).status_code == 401
    headers = _headers(token, "POST", PATH)
    assert _ask(client, token, headers=headers).status_code == 200
    assert _ask(client, token, headers=headers).status_code == 401, "a proof is used once"


def test_center_refuses_a_token_for_another_audience_or_kind(center, client) -> None:
    assert _ask(client, _token(center, ALICE, aud="saba-hub")).status_code == 401
    assert _ask(client, _token(center, ALICE, knd="client", ten=ALICE)).status_code == 401


def test_center_says_when_it_has_never_seen_the_member(center, client) -> None:
    answer = _ask(client, _token(center, str(uuid.uuid4())))
    assert answer.status_code == 403
    assert "Sign in on center.sabamobela.com once" in answer.json()["detail"]


def test_a_pc_has_no_such_door(monkeypatch) -> None:
    from app.server.main import create_app

    ensure_schema()
    assert get_settings().server_mode is False
    with TestClient(create_app(), base_url="http://127.0.0.1:8765") as pc:
        assert pc.post(PATH, json={"public_key": "x", "kid": "y"}).status_code == 404


# ------------------------------------------------------------------ a Telegram account, approved


def _pc_starts_and_center_approves(client, website, phone: str, sub: str = ALICE):
    started = asyncio.run(sellers.start_qr_login())
    raw = started["qr_url"].split("token=", 1)[1]
    path = f"/api/v1/desktop/sellers/{phone}/approve-login"
    token = _token(website, sub)
    answer = client.post(path, json={"token": raw}, headers=_headers(token, "POST", path))
    return started["login_id"], answer


def _the_pc_has_none_of_it() -> None:
    """center and the PC share one database here: what follows is the PC's, which has no row
    for the account yet."""
    with session_scope() as session:
        for row in session.scalars(select(SellerAccount)):
            session.delete(row)


def test_center_approves_the_pcs_own_sign_in_to_the_members_account(center, client) -> None:
    gateway = get_gateway()
    gateway.sellers["8801700000001"] = FakeSeller(authorized=True)

    login_id, answer = _pc_starts_and_center_approves(client, center, "8801700000001")

    assert answer.status_code == 204, answer.text
    assert ("approve_login", "8801700000001") in gateway.seller_calls
    _the_pc_has_none_of_it()
    step = asyncio.run(sellers.poll_qr_login(login_id))
    assert step["status"] == "connected"
    assert step["phone"] == "8801700000001"


def test_center_never_approves_a_sign_in_to_someone_elses_account(center, client) -> None:
    gateway = get_gateway()
    gateway.sellers["8801700000002"] = FakeSeller(authorized=True)

    _, answer = _pc_starts_and_center_approves(client, center, "8801700000002", sub=ALICE)

    assert answer.status_code == 404
    assert ("approve_login", "8801700000002") not in gateway.seller_calls


def test_an_account_with_a_cloud_password_waits_for_it_on_the_pc(center, client) -> None:
    gateway = get_gateway()
    gateway.sellers["8801700000001"] = FakeSeller(authorized=True, login="needs_password")

    login_id, answer = _pc_starts_and_center_approves(client, center, "8801700000001")
    assert answer.status_code == 204
    _the_pc_has_none_of_it()
    assert asyncio.run(sellers.poll_qr_login(login_id))["status"] == "password_needed"

    done = asyncio.run(sellers.submit_password(login_id, "the usual one"))
    assert done["status"] == "connected"
    with session_scope() as session:
        row = session.scalar(select(SellerAccount).where(SellerAccount.phone == "8801700000001"))
        assert row is not None and row.authorized


# ------------------------------------------------------------------ the PC's own pass


@pytest.fixture
def a_pc(monkeypatch):
    """The member's PC: its own database, the Telegram fake, and center answering through the
    gateway client -- stood in for here, center's half being held above."""
    ensure_schema()
    assert get_settings().server_mode is False
    gateway = FakeGateway()
    set_gateway(gateway)
    sellers._pending.clear()
    shared_connections.awaiting_password.clear()
    shared_connections._next_try.clear()
    from app.server.infra import center as center_client

    said: dict = {"sellers": [], "proxies": []}
    approved: list[str] = []

    def my_connections(token, public_key, kid):
        assert (public_key, kid) == (delivery_key.public_key(), delivery_key.key_id())
        return said

    def approve_seller_login(token, phone, login_token):
        approved.append(phone)
        gateway.sellers.setdefault(phone, FakeSeller(authorized=True))
        for qr in gateway.qr_sessions:
            if qr.token == login_token:
                qr.approved_by = phone

    monkeypatch.setattr(center_client, "my_connections", my_connections)
    monkeypatch.setattr(center_client, "approve_seller_login", approve_seller_login)
    connected: list[tuple[str, dict]] = []
    monkeypatch.setattr(
        shared_connections, "_connect_proxy", lambda p, opened, actor: connected.append((p, opened))
    )
    yield SimpleNamespace(gateway=gateway, said=said, approved=approved, connected=connected)
    set_gateway(None)
    sellers._pending.clear()
    shared_connections.awaiting_password.clear()


def test_a_pc_brings_the_members_proxy_and_telegram_accounts(a_pc) -> None:
    a_pc.said["sellers"] = [{"phone": "8801700000001"}]
    a_pc.said["proxies"] = [
        {
            "provider": "kookeey",
            "sealed": shared_connections.sealed_for(
                {"security_name": "alice-id", "security_pass": "s3cret"},
                delivery_key.public_key(),
                delivery_key.key_id(),
            ),
        }
    ]

    done = asyncio.run(shared_connections.bring("a-token", actor="center"))

    assert done == {"proxies": {"kookeey": "connected"}, "sellers": {"8801700000001": "connected"}}
    assert a_pc.connected == [("kookeey", {"security_name": "alice-id", "security_pass": "s3cret"})]
    with session_scope() as session:
        row = session.scalar(select(SellerAccount).where(SellerAccount.phone == "8801700000001"))
        assert row is not None and row.authorized
    # Everything is here now: the next pass signs nothing in again.
    again = asyncio.run(shared_connections.bring("a-token", actor="center"))
    assert again["sellers"] == {} and a_pc.approved == ["8801700000001"]


def test_a_cloud_password_waits_for_the_connects_screen(a_pc) -> None:
    a_pc.gateway.sellers["8801700000001"] = FakeSeller(authorized=True, login="needs_password")
    a_pc.said["sellers"] = [{"phone": "8801700000001"}]

    done = asyncio.run(shared_connections.bring("a-token", actor="center"))

    assert done["sellers"] == {"8801700000001": "password_needed"}
    waiting = shared_connections.awaiting_password["8801700000001"]
    # The next pass does not start a second sign-in while this one waits.
    assert asyncio.run(shared_connections.bring("a-token", actor="center"))["sellers"] == {
        "8801700000001": "password_needed"
    }
    assert a_pc.approved == ["8801700000001"]
    finished = asyncio.run(sellers.submit_password(waiting.login_id, "the usual one"))
    assert finished["status"] == "connected"


def test_an_account_that_could_not_be_brought_waits_an_hour(a_pc, monkeypatch) -> None:
    from app.server.infra import center as center_client

    def refused(token, phone, login_token):
        raise center_client.CenterRefusal(404, "resource.not_found", "not yours")

    monkeypatch.setattr(center_client, "approve_seller_login", refused)
    a_pc.said["sellers"] = [{"phone": "8801700000001"}]

    first = asyncio.run(shared_connections.bring("a-token", actor="center"))
    assert first["sellers"]["8801700000001"].startswith("failed")
    assert sellers._pending == {}, "the PC's own sign-in is put down"
    assert asyncio.run(shared_connections.bring("a-token", actor="center"))["sellers"] == {
        "8801700000001": "later"
    }
