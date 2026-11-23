"""The gateway client proves this installation's key on every call (**D210**): a proof on
sign-in, device-token and refresh; ``DPoP`` or ``Bearer`` per token on ``me`` and ``sign-out``."""

from __future__ import annotations

import base64
import hashlib
from urllib.parse import parse_qs, urlsplit

import jwt
import pytest
from fake_center import challenge_of

from app.server.config import get_settings
from app.server.infra import center, installation_key

E = "member@example.test"
P = "Passw0rd-Test1"
D = center.Device(reference="test-pc", name="TEST-PC", platform="windows", architecture="x64")
V = "v" * 64
R = "http://127.0.0.1:8765/api/v1/auth/device/callback"


@pytest.fixture
def fake(center_gateway):
    center_gateway.member(E, P)
    return center_gateway


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _claims(proof):
    return jwt.decode(proof, options={"verify_signature": False})


def _bound_tokens(fake):
    code = fake.device_code(E, challenge_of(V), redirect_uri=R, jkt=installation_key.thumbprint())
    return center.device_token(code=code, verifier=V, redirect_uri=R, device=D).tokens


def test_a_form_sign_in_carries_a_proof_without_ath(fake):
    center.sign_in(email=E, password=P, code=fake.code(E), device=D)
    claims = _claims(fake.last_request("/desktop/sign-in").headers["dpop"])
    assert claims["htm"] == "POST" and claims["htu"] == center.base_url() + "/desktop/sign-in"
    assert "ath" not in claims


def test_a_device_code_is_spent_with_the_key_it_was_issued_to(fake):
    code = fake.device_code(E, challenge_of(V), redirect_uri=R, jkt=installation_key.thumbprint())
    answer = center.device_token(code=code, verifier=V, redirect_uri=R, device=D)
    assert answer.member.email == E and center.is_bound(answer.tokens.access_token)


def test_a_device_code_issued_to_another_key_is_refused(fake):
    code = fake.device_code(E, challenge_of(V), redirect_uri=R, jkt="another-installation")
    with pytest.raises(center.CenterRefusal):
        center.device_token(code=code, verifier=V, redirect_uri=R, device=D)


def test_refresh_carries_a_proof_and_no_authorization(fake):
    tokens = _bound_tokens(fake)
    center.refresh(tokens.refresh_token)
    sent = fake.last_request("/token/refresh")
    assert "authorization" not in sent.headers and "ath" not in _claims(sent.headers["dpop"])


def test_me_and_sign_out_go_as_dpop_with_ath_for_a_bound_token(fake):
    token = _bound_tokens(fake).access_token
    center.me(token)
    center.sign_out(token)
    for path in ("/me", "/sign-out"):
        sent = fake.last_request(path)
        assert sent.headers["authorization"] == f"DPoP {token}"
        assert _claims(sent.headers["dpop"])["ath"] == b64url(
            hashlib.sha256(token.encode()).digest()
        )


def test_an_unbound_token_still_goes_as_bearer(fake):
    old = fake.unbound_session(E)
    assert center.me(old.access_token).email == E
    assert fake.last_request("/me").headers["authorization"] == f"Bearer {old.access_token}"
    assert center.refresh(old.refresh_token).access_token  # a proof sent binds nothing


def test_the_authorize_url_names_this_key_and_the_loopback():
    url = center.device_authorize_url(state="s" * 43, challenge="c" * 43, redirect_uri=R, device=D)
    parts, query = urlsplit(url), parse_qs(urlsplit(url).query)
    assert parts.path.endswith("/api/v1/center/device/authorize")
    assert query["project"] == ["tg_sell"] and query["dpop_jkt"] == [installation_key.thumbprint()]
    assert query["redirect_uri"] == [R]


@pytest.fixture
def server(monkeypatch):
    """This process is the one on the server (as ``test_the_app_on_a_server.py`` has it)."""
    monkeypatch.setenv("TGSELL_PUBLIC_URL", "https://center.example")
    monkeypatch.setenv("TGSELL_TRUSTED_PROXY", "172.28.0.10")
    monkeypatch.setenv("TGSELL_PEPPER", "a-secret-made-on-the-server-and-kept-there-0123456789")
    get_settings.cache_clear()


def test_on_a_server_no_proof_is_sent_and_no_key_is_made(fake, server):
    assert get_settings().server_mode
    signed_in = center.sign_in(email=E, password=P, code=fake.code(E), device=D)
    center.me(signed_in.tokens.access_token)
    center.refresh(signed_in.tokens.refresh_token)
    for path in ("/desktop/sign-in", "/me", "/token/refresh"):
        assert "dpop" not in fake.last_request(path).headers
    me = fake.last_request("/me")
    assert me.headers["authorization"] == f"Bearer {signed_in.tokens.access_token}"
    assert not (get_settings().data_dir / "installation.key").exists()


# ---------------------------------------------------------------- the website's clock (D218)


@pytest.fixture
def fresh_clock():
    installation_key.reset_for_tests()
    yield
    installation_key.reset_for_tests()


@pytest.mark.parametrize("ahead", [-30.0, 70.0])
def test_a_pc_whose_clock_is_off_still_signs_in(fake, fresh_clock, ahead):
    """A PC whose clock runs 30 s fast (the website 30 s behind it) or 70 s slow: the first
    proof is refused for its time, the answer's Date header corrects the clock, and the one
    retry with a proof of the website's time is taken -- the password asked once by the user."""
    fake.clock_ahead = ahead

    answer = center.sign_in(email=E, password=P, code=fake.code(E), device=D)

    assert answer.member.email == E
    attempts = [r for r in fake.sent if r.url.path.endswith("/desktop/sign-in")]
    assert len(attempts) == 2
    assert abs(installation_key.clock_offset() - ahead) < 2


def test_once_learned_the_clock_is_right_the_first_time(fake, fresh_clock):
    fake.clock_ahead = -30.0
    center.sign_in(email=E, password=P, code=fake.code(E), device=D)
    tokens = _bound_tokens(fake)

    center.me(tokens.access_token)
    center.refresh(tokens.refresh_token)

    for path in ("/me", "/token/refresh"):
        assert len([r for r in fake.sent if r.url.path.endswith(path)]) == 1


def test_a_refusal_that_is_not_about_the_clock_is_not_retried(fake, fresh_clock):
    with pytest.raises(center.CenterRefusal):
        center.sign_in(email=E, password="wrong-password-1", code=fake.code(E), device=D)

    assert len([r for r in fake.sent if r.url.path.endswith("/desktop/sign-in")]) == 1


def test_a_date_that_is_not_a_clock_is_not_followed(fresh_clock):
    installation_key.note_server_time(10**12)

    assert installation_key.clock_offset() == 0.0
