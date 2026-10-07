"""The proxy account is connected in the app, like a Telegram account (todo.md §7).

kookeey's security identity — the security name and the security pass — decides every exit's
credential. On 2026-10-07 it sat in a file saved as `env`, which the app never reads, and a
dozen freshly imported accounts went unreachable on `auth_failed` while it did. Asked the same
evening: connect the proxy account on *Connects → Proxy* the way a Telegram account is
connected.

* Connecting tests it by dialling Telegram through the gateway, refuses it when that fails, and
  seals both halves under the vault key. Neither half is returned, logged or audited.
* The very next dial resolves with it — through `build_credential`, the real dial path — and it
  outranks `.env`'s. Disconnecting falls back to `.env`.
* After connecting, the accounts a kookeey exit left unreachable can be verified at once.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.server import config
from app.server.domain.sidecar import Proxy as ProxyValue
from app.server.infra.db import session_scope
from app.server.infra.models import Account, AuditEvent, SettingRow, Task
from app.server.services import inventory, proxy_provider
from app.server.services import proxies as proxy_service
from tests.conftest import SELL_PHONE, TEST_PASSPHRASE

HEADERS = {"X-Requested-With": "tg-sell"}
BASE = "http://127.0.0.1:8765"
GATEWAY = "gate.kookeey.info"

#: What the operator types into *Connect the proxy account*. Throwaway values of the right shape.
TYPED = {"security_name": "NEWNAME1", "security_pass": "NEWPASS123"}


def _unlock(client: TestClient) -> TestClient:
    response = client.post(
        "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=HEADERS
    )
    assert response.status_code == 200, response.text
    return client


@pytest.fixture()
def dialled(monkeypatch) -> list[ProxyValue]:
    """The gateway accepts every identity, and every dial is written down."""
    seen: list[ProxyValue] = []

    def reachable(value, *, timeout_s=0.0):
        seen.append(value)
        return proxy_service.ProxyProbe(True, "reachable", "reached Telegram in 40 ms", 40)

    monkeypatch.setattr(proxy_service, "probe", reachable)
    return seen


def _refused(monkeypatch) -> None:
    monkeypatch.setattr(
        proxy_service,
        "probe",
        lambda value, *, timeout_s=0.0: proxy_service.ProxyProbe(
            False, "auth_failed", "the exit rejected the credentials: authentication failed"
        ),
    )


def _env_identity(monkeypatch, name: str = "ENVNAME1", password: str = "ENVPASS123") -> None:
    monkeypatch.setenv("TGSELL_KOOKEEY_SECURITY_NAME", name)
    monkeypatch.setenv("TGSELL_KOOKEEY_MASTER_PASSWORD", password)
    config.reset_settings_cache()


def _kookeey_exit(session, *, iso: str = "CV", session_token: str = "40343079"):
    """An exit as an import leaves it: the sidecar's stale name, the password template."""
    return proxy_service.get_or_create(
        session,
        ProxyValue(
            kind="socks5",
            host=GATEWAY,
            port=1000,
            username="8851089-OLDNAME9",
            password=f"KOOKEEY_AUTHPWD-{iso}-{session_token}",
        ),
    )


def _state(client: TestClient) -> dict:
    response = client.get("/api/v1/proxy-provider")
    assert response.status_code == 200, response.text
    return response.json()


# --- what the card says -------------------------------------------------------------------


def test_nothing_connected_reads_as_nothing(client):
    _unlock(client)
    body = _state(client)
    assert (body["provider"], body["connected"], body["source"]) == ("kookeey", False, None)
    assert body["exits"]["total"] == 0


def test_an_identity_from_env_is_shown_masked(client, monkeypatch):
    _env_identity(monkeypatch)
    _unlock(client)
    response = client.get("/api/v1/proxy-provider")
    body = response.json()

    assert (body["connected"], body["source"]) == (True, "env")
    assert body["security_name_hint"] == "EN…E1", "prefix and suffix, never the middle"
    assert "ENVNAME1" not in response.text and "ENVPASS123" not in response.text


# --- the test, before anything is kept ------------------------------------------------------


def test_a_test_dials_through_an_imported_exit_with_the_typed_identity(client, dialled):
    _unlock(client)
    with session_scope() as session:
        _kookeey_exit(session)

    response = client.post("/api/v1/proxy-provider/test", json=TYPED, headers=HEADERS)

    assert response.status_code == 200, response.text
    assert response.json()["ok"] is True
    [value] = dialled
    assert (value.host, value.port) == (GATEWAY, 1000)
    assert value.username == "8851089-NEWNAME1", "the exit's developer id, the typed name"
    head, iso, token = value.password.split("-")
    assert (head, iso) == ("NEWPASS123", "CV"), "the typed pass, the exit's own country"
    assert token != "40343079", "a fresh session: no account's sticky IP is borrowed"
    with session_scope() as session:
        assert session.get(SettingRow, proxy_provider.KEY) is None, "a test keeps nothing"


def test_with_no_exit_here_the_developer_id_is_asked_for(client, dialled):
    _unlock(client)
    refused = client.post("/api/v1/proxy-provider/test", json=TYPED, headers=HEADERS)
    assert refused.status_code == 422, refused.text
    assert "developer id" in refused.json()["detail"]
    assert dialled == []

    response = client.post(
        "/api/v1/proxy-provider/test", json={**TYPED, "developer_id": "8851089"}, headers=HEADERS
    )
    assert response.status_code == 200, response.text
    [value] = dialled
    assert (value.host, value.port, value.username) == (GATEWAY, 1000, "8851089-NEWNAME1")
    assert value.password.startswith("NEWPASS123-global-")


@pytest.mark.parametrize(
    "overrides",
    [
        {"security_name": "short"},
        {"security_name": "has-a-dash"},
        {"security_pass": "short1"},
        {"security_pass": "pass with space"},
        {"developer_id": "88a51089"},
    ],
    ids=["name-too-short", "name-with-a-dash", "pass-too-short", "pass-with-a-space", "id"],
)
def test_a_shape_kookeey_never_issues_is_refused_before_anything_dials(client, dialled, overrides):
    """Both halves are joined into credentials with `-`: one carrying a dash would split
    wrongly at every dial."""
    _unlock(client)
    for path in ("/api/v1/proxy-provider/test", "/api/v1/proxy-provider"):
        body = {**TYPED, "developer_id": "8851089", **overrides}
        response = client.post(path, json=body, headers=HEADERS)
        assert response.status_code == 422, (path, response.text)
    assert dialled == []


# --- connected ----------------------------------------------------------------------------------


def test_an_identity_the_gateway_refuses_is_not_connected(client, monkeypatch):
    """One wrong identity fails every exit at once: keeping it would make a typo an outage."""
    _refused(monkeypatch)
    _unlock(client)
    response = client.post(
        "/api/v1/proxy-provider", json={**TYPED, "developer_id": "8851089"}, headers=HEADERS
    )

    assert response.status_code == 422, response.text
    assert "rejected the credentials" in response.json()["detail"]
    assert _state(client)["connected"] is False
    with session_scope() as session:
        assert session.get(SettingRow, proxy_provider.KEY) is None


def test_connecting_seals_it_and_the_next_dial_uses_it(client, selling_world, dialled):
    from app.server.services.verification import build_credential

    _unlock(client)
    with session_scope() as session:
        exit_row = _kookeey_exit(session)
        inventory.get_account(session, SELL_PHONE).proxy_id = exit_row.id

    response = client.post("/api/v1/proxy-provider", json=TYPED, headers=HEADERS)

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["connected"], body["source"], body["security_name_hint"]) == (
        True,
        "app",
        "NE…E1",
    )
    assert "NEWPASS123" not in response.text and "NEWNAME1" not in response.text

    with session_scope() as session:
        row = session.get(SettingRow, proxy_provider.KEY)
        stored = json.dumps(row.value)
        assert "NEWPASS123" not in stored and "NEWNAME1" not in stored, "sealed, not stored"

        # The real dial path: the stale name replaced, the template resolved with the pass
        # just connected, the account's own country and session kept.
        spec = build_credential(session, inventory.get_account(session, SELL_PHONE)).proxy
        assert spec.username == "8851089-NEWNAME1"
        assert spec.password == "NEWPASS123-CV-40343079"

        event = session.scalars(
            select(AuditEvent).where(AuditEvent.action == "proxy_provider.connected")
        ).one()
        assert "NEWPASS123" not in json.dumps(event.after)
        assert "NEWNAME1" not in json.dumps(event.after)


def test_the_app_identity_outranks_env_and_disconnecting_falls_back(client, monkeypatch, dialled):
    _env_identity(monkeypatch)
    _unlock(client)
    with session_scope() as session:
        _kookeey_exit(session)
    assert proxy_service.resolve_password("KOOKEEY_AUTHPWD-CV-1") == "ENVPASS123-CV-1"

    client.post("/api/v1/proxy-provider", json=TYPED, headers=HEADERS)
    assert proxy_service.resolve_password("KOOKEEY_AUTHPWD-CV-1") == "NEWPASS123-CV-1"
    assert proxy_service.resolve_username("8851089-x", host=GATEWAY) == "8851089-NEWNAME1"

    response = client.delete("/api/v1/proxy-provider", headers=HEADERS)
    assert response.status_code == 200, response.text
    assert response.json()["source"] == "env"
    assert proxy_service.resolve_password("KOOKEEY_AUTHPWD-CV-1") == "ENVPASS123-CV-1"
    assert proxy_service.resolve_username("8851089-x", host=GATEWAY) == "8851089-ENVNAME1"
    with session_scope() as session:
        assert session.get(SettingRow, proxy_provider.KEY) is None
        assert session.scalars(
            select(AuditEvent).where(AuditEvent.action == "proxy_provider.disconnected")
        ).one()


def test_disconnecting_what_was_never_connected_is_a_404(client):
    _unlock(client)
    assert client.delete("/api/v1/proxy-provider", headers=HEADERS).status_code == 404


def test_it_is_read_again_after_a_restart(client, dialled):
    """Memory is where dials read it, so a new process must load it from the row."""
    _unlock(client)
    with session_scope() as session:
        _kookeey_exit(session)
    client.post("/api/v1/proxy-provider", json=TYPED, headers=HEADERS)

    proxy_provider.reset()  # a fresh process knows nothing...
    assert proxy_service.resolve_password("KOOKEEY_AUTHPWD-CV-1") == "KOOKEEY_AUTHPWD-CV-1"

    with TestClient(client.app, base_url=BASE):  # ...until its startup has run
        assert proxy_service.resolve_password("KOOKEEY_AUTHPWD-CV-1") == "NEWPASS123-CV-1"


def test_a_locked_vault_cannot_open_it_and_says_so(client, dialled):
    from app.server.infra.secrets import secret_box

    _unlock(client)
    with session_scope() as session:
        _kookeey_exit(session)
    client.post("/api/v1/proxy-provider", json=TYPED, headers=HEADERS)

    secret_box.lock()
    assert proxy_service.resolve_password("KOOKEEY_AUTHPWD-CV-1") == "KOOKEEY_AUTHPWD-CV-1"
    with session_scope() as session:
        state = proxy_provider.state(session)
    assert (state["source"], state["locked"], state["connected"]) == ("app", True, False)


# --- after connecting -------------------------------------------------------------------------


def test_the_accounts_a_kookeey_exit_left_unreachable_are_verified_on_request(
    client, selling_world, dialled
):
    _unlock(client)
    with session_scope() as session:
        exit_row = _kookeey_exit(session)
        account = inventory.get_account(session, SELL_PHONE)
        account.proxy_id = exit_row.id
        account.verify_result = "unreachable"
        before = len(session.scalars(select(Task).where(Task.kind == "verify_account")).all())

    assert _state(client)["unreachable_accounts"] == 1
    response = client.post("/api/v1/proxy-provider/reverify", headers=HEADERS)

    assert response.status_code == 200, response.text
    assert response.json() == {"queued": 1, "skipped": []}
    with session_scope() as session:
        tasks = session.scalars(select(Task).where(Task.kind == "verify_account")).all()
        assert len(tasks) == before + 1
        assert tasks[-1].payload["phone"] == SELL_PHONE


def test_an_account_on_another_provider_is_not_swept_up(client, selling_world, dialled):
    """The identity is kookeey's: an exit elsewhere was unreachable for some other reason."""
    _unlock(client)
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        account.verify_result = "unreachable"
        assert account.proxy_id is not None, "the sidecar's own exit, not kookeey's"

    assert _state(client)["unreachable_accounts"] == 0
    assert client.post("/api/v1/proxy-provider/reverify", headers=HEADERS).json()["queued"] == 0


# --- who may --------------------------------------------------------------------------------------


def test_only_a_role_that_manages_settings_connects_it(client, dialled):
    _unlock(client)
    claimed = client.post(
        "/api/v1/auth/claim",
        json={
            "username": "owner",
            "email": "owner@example.com",
            "phone": "+44 7911 123456",
            "password": "Keeper-Pass-2026-x1",
        },
        headers=HEADERS,
    )
    assert claimed.status_code == 200, claimed.text
    created = client.post(
        "/api/v1/users",
        json={
            "username": "stock",
            "email": "stock@example.com",
            "password": "Keeper-Warehouse-2026-x9",
            "role": "member",
            "must_change_password": False,
            "extra_permissions": ["inventory.write"],
        },
        headers=HEADERS,
    )
    assert created.status_code == 201, created.text
    member = TestClient(client.app, base_url=BASE)
    signed_in = member.post(
        "/api/v1/auth/login",
        json={"identifier": "stock", "password": "Keeper-Warehouse-2026-x9"},
        headers=HEADERS,
    )
    assert signed_in.status_code == 200, signed_in.text

    for method, path in (
        ("post", "/api/v1/proxy-provider/test"),
        ("post", "/api/v1/proxy-provider"),
        ("delete", "/api/v1/proxy-provider"),
    ):
        kwargs = {"json": {**TYPED, "developer_id": "8851089"}} if method == "post" else {}
        response = getattr(member, method)(path, headers=HEADERS, **kwargs)
        assert response.status_code == 403, (path, response.text)
    assert dialled == []
    # Reading the card is everyone's: it carries nothing secret.
    assert member.get("/api/v1/proxy-provider").status_code == 200


def test_the_account_list_is_unaffected(client):
    """Guard: an account row is not touched by any of this."""
    _unlock(client)
    with session_scope() as session:
        assert session.scalars(select(Account)).all() == []
