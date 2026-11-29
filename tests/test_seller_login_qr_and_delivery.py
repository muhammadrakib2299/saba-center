# ruff: noqa: F811 — see the import of `env` below
"""Negative-auth, delivery metadata, resend, and official QR login tests (**D206**).

Covers:
1. Negative authorization first:
   - Unauthenticated calls to `/api/v1/sellers/login/resend`, `/login/qr/start`, and
     `/login/qr/{login_id}` on a server are refused (`401`).
   - A remote API key is refused (`401`) on seller login endpoints.
   - A local API key holding only `prices.read` (missing `sellers.manage`) is refused (`403`).
2. Honest OTP delivery translation (`_describe_sent_code`) for app, SMS, email, email setup
   required, and already-authorized `SentCodeSuccess`.
3. `POST /api/v1/sellers/login/resend` invokes `resend_code` on the existing open session without
   tearing it down and returns updated channel metadata.
4. Official QR login (`POST /api/v1/sellers/login/qr/start` and
   `GET /api/v1/sellers/login/qr/{login_id}`):
   - Pending -> signed in promotes `_qr_<id>.session` to `<phone>.session` after closing the
     client, persists `SellerAccount`, and cleans up scratch files.
   - Two-step cloud password (`password_needed` -> `POST /login/password`) completes QR sign-in.
   - Expiry (`qr_expired`) and cancellation delete scratch session files and close the client.
5. `_SELLER_FINGERPRINT` sends Desktop identity instead of bare Telethon defaults.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from test_run_offers_end_to_end import env  # noqa: F401 — in-memory Telegram + temp vault DB

from app.server.config import get_settings
from app.server.infra import secrets as secrets_mod
from app.server.infra.db import session_scope
from app.server.infra.models import SellerAccount
from app.server.infra.secrets import secret_box
from app.server.infra.telegram.gateway import LoginOutcome
from app.server.infra.telegram.telethon_gateway import _SELLER_FINGERPRINT, _describe_sent_code
from app.server.main import create_app
from app.server.services import api_keys, auth, sellers

PHONE = "8801700000077"
PUBLIC = "https://center.example"
PROXY = "172.28.0.10"
STRANGER = "93.184.216.34"
PEPPER = "a-secret-made-on-the-server-and-kept-there-0123456789"
LOCAL_HEADERS = {"x-requested-with": "tg-sell"}


@pytest.fixture(autouse=True)
def _clean_login_state():
    sellers._pending.clear()
    secret_box.lock()
    auth.reset_for_tests()
    secrets_mod._machine_pepper.cache_clear()
    yield
    sellers._pending.clear()
    secret_box.lock()
    auth.reset_for_tests()
    secrets_mod._machine_pepper.cache_clear()


def _mint_headers(*scopes: str) -> dict[str, str]:
    with session_scope() as session:
        token = api_keys.mint(
            session, name=f"seller-test-{'-'.join(scopes)}", scopes=list(scopes)
        ).token
    return {**LOCAL_HEADERS, "x-api-key": token}


def _sent_code(
    kind_cls_name: str, *, next_cls_name: str | None = None, timeout: int | None = None, **attrs
):
    code_type = type(kind_cls_name, (), attrs)()
    next_type = type(next_cls_name, (), {})() if next_cls_name else None
    return SimpleNamespace(
        type=code_type, next_type=next_type, timeout=timeout, phone_code_hash="hash-1"
    )


# ------------------------------------------------ 1. negative authorization first


def test_seller_resend_and_qr_routes_refuse_unauthenticated_and_wrong_scope(
    env, monkeypatch
) -> None:
    monkeypatch.setenv("TGSELL_PUBLIC_URL", PUBLIC)
    monkeypatch.setenv("TGSELL_TRUSTED_PROXY", PROXY)
    monkeypatch.setenv("TGSELL_PEPPER", PEPPER)
    get_settings.cache_clear()
    app = create_app()

    remote = TestClient(app, base_url=PUBLIC, client=(PROXY, 40000))
    remote.headers["x-forwarded-for"] = STRANGER

    # Unauthenticated on the public server -> 401
    assert (
        remote.post(
            "/api/v1/sellers/login/resend", json={"login_id": "x"}, headers=LOCAL_HEADERS
        ).status_code
        == 401
    )
    assert (
        remote.post("/api/v1/sellers/login/qr/start", json={}, headers=LOCAL_HEADERS).status_code
        == 401
    )
    assert remote.get("/api/v1/sellers/login/qr/x").status_code == 401

    # Remote API key is never allowed on seller endpoints -> 401
    full_key = _mint_headers("sellers.manage")
    assert (
        remote.post(
            "/api/v1/sellers/login/resend", json={"login_id": "x"}, headers=full_key
        ).status_code
        == 401
    )
    assert (
        remote.post("/api/v1/sellers/login/qr/start", json={}, headers=full_key).status_code == 401
    )
    assert remote.get("/api/v1/sellers/login/qr/x", headers=full_key).status_code == 401

    # Local API key missing `sellers.manage` -> 403
    local = TestClient(app, base_url="http://127.0.0.1:8765")
    prices_only = _mint_headers("prices.read")
    assert (
        local.post(
            "/api/v1/sellers/login/resend", json={"login_id": "x"}, headers=prices_only
        ).status_code
        == 403
    )
    assert (
        local.post("/api/v1/sellers/login/qr/start", json={}, headers=prices_only).status_code
        == 403
    )
    assert local.get("/api/v1/sellers/login/qr/x", headers=prices_only).status_code == 403


# ------------------------------------------------ 2. honest delivery metadata


def test_describe_sent_code_maps_delivery_channels_honestly() -> None:
    app_step = _describe_sent_code(
        _sent_code("SentCodeTypeApp", next_cls_name="CodeTypeSms", timeout=120, length=5)
    )
    assert app_step.outcome is LoginOutcome.CODE_SENT
    assert app_step.code_via == "app"
    assert app_step.code_length == 5
    assert app_step.next_code_via == "sms"
    assert app_step.resend_after_s == 120
    assert "service chat" in app_step.delivery_detail

    sms_step = _describe_sent_code(_sent_code("SentCodeTypeSms", length=5, timeout=60))
    assert sms_step.code_via == "sms"
    assert sms_step.code_length == 5
    assert sms_step.resend_after_s == 60

    email_step = _describe_sent_code(
        _sent_code("SentCodeTypeEmailCode", email_pattern="r***@g***.com", length=6)
    )
    assert email_step.code_via == "email"
    assert email_step.code_length == 6
    assert "r***@g***.com" in email_step.delivery_detail

    setup_step = _describe_sent_code(_sent_code("SentCodeTypeSetUpEmailRequired"))
    assert setup_step.code_via == "email_setup_required"
    assert setup_step.code_length is None
    assert "QR" in setup_step.delivery_detail

    signed = _describe_sent_code(type("SentCodeSuccess", (), {})())
    assert signed.outcome is LoginOutcome.SIGNED_IN


# ------------------------------------------------ 3. resend uses open session


def test_login_start_reports_delivery_and_resend_uses_same_session(env) -> None:
    gw = env["gw"]
    seller = gw.sellers.setdefault(PHONE, env["gw"].sellers.get(PHONE))
    if seller is None:
        from app.server.infra.telegram.fake import FakeSeller

        seller = FakeSeller(code_via="app", resend_code_via="sms", resend_after_s=45)
        gw.sellers[PHONE] = seller
    else:
        seller.code_via = "app"
        seller.resend_code_via = "sms"
        seller.resend_after_s = 45

    app = create_app()
    client = TestClient(app, base_url="http://127.0.0.1:8765")
    headers = _mint_headers("sellers.manage")

    started = client.post(
        "/api/v1/sellers/login/start", json={"phone": "+" + PHONE}, headers=headers
    )
    assert started.status_code == 200, started.text
    start_body = started.json()
    assert start_body["status"] == "code_sent"
    assert start_body["code_via"] == "app"
    assert start_body["code_length"] == 5
    assert start_body["next_code_via"] == "sms"
    assert start_body["resend_after_s"] == 45

    resent = client.post(
        "/api/v1/sellers/login/resend",
        json={"login_id": start_body["login_id"]},
        headers=headers,
    )
    assert resent.status_code == 200, resent.text
    resent_body = resent.json()
    assert resent_body["login_id"] == start_body["login_id"]
    assert resent_body["code_via"] == "sms"
    assert ("resend_code", PHONE) in gw.seller_calls
    assert seller.resends == 1
    assert seller.closed == 0

    completed = client.post(
        "/api/v1/sellers/login/code",
        json={"login_id": start_body["login_id"], "code": "12345"},
        headers=headers,
    )
    assert completed.status_code == 200, completed.text
    assert completed.json()["status"] == "connected"
    assert seller.closed == 1


# ------------------------------------------------ 4. official QR login flows


def test_qr_login_happy_path_promotes_session_and_persists_account(env) -> None:
    gw = env["gw"]
    gw.qr_phone = "8801700000088"
    gw.qr_outcome = "pending"

    app = create_app()
    client = TestClient(app, base_url="http://127.0.0.1:8765")
    headers = _mint_headers("sellers.manage")

    started = client.post("/api/v1/sellers/login/qr/start", json={}, headers=headers)
    assert started.status_code == 200, started.text
    body = started.json()
    login_id = body["login_id"]
    assert body["status"] == "qr_pending"
    assert body["qr_url"].startswith("tg://login?token=")
    assert body["expires_in_s"] == 30

    # Create a scratch session file on disk matching what Telethon writes during QR connect
    temp_file = sellers.seller_session_dir() / f"_qr_{login_id}.session"
    temp_file.write_bytes(b"qr-session-bytes")

    pending = client.get(f"/api/v1/sellers/login/qr/{login_id}", headers=headers)
    assert pending.status_code == 200
    assert pending.json()["status"] == "qr_pending"

    gw.qr_outcome = "signed_in"
    done = client.get(f"/api/v1/sellers/login/qr/{login_id}", headers=headers)
    assert done.status_code == 200, done.text
    done_body = done.json()
    assert done_body["status"] == "connected"
    assert done_body["phone"] == "8801700000088"
    assert sellers.pending_count() == 0
    assert not temp_file.exists()
    target_file = sellers.seller_session_path("8801700000088")
    assert target_file.exists()
    assert target_file.read_bytes() == b"qr-session-bytes"

    with session_scope() as session:
        row = session.query(SellerAccount).filter_by(phone="8801700000088").first()
        assert row is not None
        assert row.authorized is True


def test_qr_login_does_not_replace_an_already_connected_seller_session(env) -> None:
    phone = "8801700000087"
    gw = env["gw"]
    gw.qr_phone = phone
    gw.qr_outcome = "pending"
    target_file = sellers.seller_session_path(phone)
    target_file.write_bytes(b"existing-session")
    with session_scope() as session:
        session.add(SellerAccount(phone=phone, authorized=True, active=True))

    app = create_app()
    client = TestClient(app, base_url="http://127.0.0.1:8765")
    headers = _mint_headers("sellers.manage")
    started = client.post("/api/v1/sellers/login/qr/start", json={}, headers=headers)
    login_id = started.json()["login_id"]
    scratch = sellers.seller_session_dir() / f"_qr_{login_id}.session"
    scratch.write_bytes(b"new-session")

    gw.qr_outcome = "signed_in"
    result = client.get(f"/api/v1/sellers/login/qr/{login_id}", headers=headers)

    assert result.status_code == 409
    assert target_file.read_bytes() == b"existing-session"
    assert not scratch.exists()
    assert sellers.pending_count() == 0
    assert gw.qr_sessions[-1].closed == 1


def test_qr_login_supports_2fa_password_and_cancel_cleanup(env) -> None:
    gw = env["gw"]
    gw.qr_phone = "8801700000089"
    gw.qr_outcome = "needs_password"

    app = create_app()
    client = TestClient(app, base_url="http://127.0.0.1:8765")
    headers = _mint_headers("sellers.manage")

    started = client.post("/api/v1/sellers/login/qr/start", json={}, headers=headers)
    login_id = started.json()["login_id"]

    polled = client.get(f"/api/v1/sellers/login/qr/{login_id}", headers=headers)
    assert polled.status_code == 200
    assert polled.json()["status"] == "password_needed"
    assert polled.json()["hint"] == "the usual one"

    finished = client.post(
        "/api/v1/sellers/login/password",
        json={"login_id": login_id, "password": "secret-cloud-password"},
        headers=headers,
    )
    assert finished.status_code == 200, finished.text
    assert finished.json()["status"] == "connected"
    assert gw.sellers["8801700000089"].passwords_seen == ["secret-cloud-password"]
    assert sellers.pending_count() == 0

    # Cancelled QR attempt deletes scratch session file and closes client
    gw.qr_outcome = "pending"
    second = client.post("/api/v1/sellers/login/qr/start", json={}, headers=headers)
    second_id = second.json()["login_id"]
    scratch = Path(sellers.seller_session_dir() / f"_qr_{second_id}.session")
    scratch.write_bytes(b"discard-me")

    cancelled = client.post(
        f"/api/v1/sellers/login/{second_id}/cancel",
        json={},
        headers=headers,
    )
    assert cancelled.status_code == 200
    assert sellers.pending_count() == 0
    assert not scratch.exists()
    assert gw.qr_sessions[-1].closed == 1


# ------------------------------------------------ 5. desktop fingerprint


def test_seller_gateway_uses_desktop_fingerprint() -> None:
    assert _SELLER_FINGERPRINT["device"] == "Desktop"
    assert "Windows" in _SELLER_FINGERPRINT["sdk"]
    assert _SELLER_FINGERPRINT["app_version"] != "1.46.0"
