"""The second factor, end to end through the API: enrol, gate, verify, recover, lock out.

The unit tests in `test_twofa.py` prove the algorithm against the RFC. These prove the
*flow*: that enrolling actually gates the next unlock, that a good code lets you in and a bad
one does not, that a recovery code is single-use, and that guessing is capped.
"""

from __future__ import annotations

from app.server.infra.db import session_scope
from app.server.infra.models import Account, SettingRow
from app.server.services import auth, twofa

CSRF = {"X-Requested-With": "tg-sell"}
PASSPHRASE = "test-passphrase-123"


def _enrol(client) -> list[str]:
    """Set up 2FA for an already-unlocked, authenticated session. Returns the recovery codes."""
    setup = client.post("/api/v1/auth/2fa/setup", headers=CSRF).json()
    code = twofa.totp(setup["secret"])
    confirmed = client.post(
        "/api/v1/auth/2fa/confirm",
        json={"pending_id": setup["pending_id"], "code": code},
        headers=CSRF,
    )
    assert confirmed.status_code == 200
    assert confirmed.json()["enrolled"] is True
    return setup["recovery_codes"]


def test_setup_returns_a_scannable_secret_and_ten_recovery_codes(client) -> None:
    client.post("/api/v1/auth/unlock", json={"passphrase": PASSPHRASE}, headers=CSRF)
    setup = client.post("/api/v1/auth/2fa/setup", headers=CSRF).json()
    assert setup["uri"].startswith("otpauth://totp/")
    assert setup["qr_svg"].lstrip().startswith("<svg")
    assert len(setup["recovery_codes"]) == twofa.RECOVERY_CODES
    # Nothing is sealed until confirm — a bare setup leaves 2FA off.
    assert client.get("/api/v1/auth/2fa").json()["enrolled"] is False


def test_confirm_requires_a_real_code(client) -> None:
    client.post("/api/v1/auth/unlock", json={"passphrase": PASSPHRASE}, headers=CSRF)
    setup = client.post("/api/v1/auth/2fa/setup", headers=CSRF).json()
    bad = client.post(
        "/api/v1/auth/2fa/confirm",
        json={"pending_id": setup["pending_id"], "code": "000000"},
        headers=CSRF,
    )
    assert bad.status_code >= 400
    assert client.get("/api/v1/auth/2fa").json()["enrolled"] is False


def test_once_enrolled_unlock_needs_the_code(client) -> None:
    client.post("/api/v1/auth/unlock", json={"passphrase": PASSPHRASE}, headers=CSRF)
    _enrol(client)
    auth.lock()  # a fresh start: vault locked, no session

    # Passphrase alone opens the vault but grants no session — the code step remains.
    unlocked = client.post(
        "/api/v1/auth/unlock", json={"passphrase": PASSPHRASE}, headers=CSRF
    ).json()
    assert unlocked["unlocked"] is True
    assert unlocked["authenticated"] is False
    assert unlocked["twofa_required"] is True
    # And an authenticated call is refused until the code passes.
    assert client.get("/api/v1/accounts").status_code == 401

    with session_scope() as session:
        code = twofa.totp(auth._load_twofa(session)["secret"])
    passed = client.post("/api/v1/auth/2fa/verify", json={"code": code}, headers=CSRF).json()
    assert passed["authenticated"] is True
    assert passed["twofa_required"] is False
    assert client.get("/api/v1/accounts").status_code == 200


def test_a_wrong_code_does_not_let_you_in(client) -> None:
    client.post("/api/v1/auth/unlock", json={"passphrase": PASSPHRASE}, headers=CSRF)
    _enrol(client)
    auth.lock()
    client.post("/api/v1/auth/unlock", json={"passphrase": PASSPHRASE}, headers=CSRF)

    bad = client.post("/api/v1/auth/2fa/verify", json={"code": "123456"}, headers=CSRF)
    assert bad.status_code >= 400
    assert client.get("/api/v1/accounts").status_code == 401


def test_a_recovery_code_works_once(client) -> None:
    client.post("/api/v1/auth/unlock", json={"passphrase": PASSPHRASE}, headers=CSRF)
    codes = _enrol(client)
    auth.lock()
    client.post("/api/v1/auth/unlock", json={"passphrase": PASSPHRASE}, headers=CSRF)

    first = client.post("/api/v1/auth/2fa/verify", json={"code": codes[0]}, headers=CSRF)
    assert first.status_code == 200 and first.json()["authenticated"] is True
    assert client.get("/api/v1/auth/2fa").json()["recovery_codes_left"] == twofa.RECOVERY_CODES - 1

    # The same code cannot be reused.
    auth.lock()
    client.post("/api/v1/auth/unlock", json={"passphrase": PASSPHRASE}, headers=CSRF)
    reuse = client.post("/api/v1/auth/2fa/verify", json={"code": codes[0]}, headers=CSRF)
    assert reuse.status_code >= 400
    assert client.get("/api/v1/accounts").status_code == 401


def test_too_many_wrong_codes_relocks_the_vault(client) -> None:
    client.post("/api/v1/auth/unlock", json={"passphrase": PASSPHRASE}, headers=CSRF)
    _enrol(client)
    auth.lock()
    session_state = client.post(
        "/api/v1/auth/unlock", json={"passphrase": PASSPHRASE}, headers=CSRF
    ).json()
    assert session_state["unlocked"] is True

    for _ in range(auth.MAX_FAILED_2FA):
        client.post("/api/v1/auth/2fa/verify", json={"code": "123456"}, headers=CSRF)

    # The window is closed: the vault is locked again by the fifth wrong code, so the browser
    # is back at the passphrase step.
    after = client.get("/api/v1/auth/session").json()
    assert after["unlocked"] is False
    assert after["twofa_required"] is False


def test_disable_returns_to_passphrase_only(client) -> None:
    client.post("/api/v1/auth/unlock", json={"passphrase": PASSPHRASE}, headers=CSRF)
    _enrol(client)
    assert client.get("/api/v1/auth/2fa").json()["enrolled"] is True

    client.post("/api/v1/auth/2fa/disable", headers=CSRF)
    assert client.get("/api/v1/auth/2fa").json()["enrolled"] is False
    with session_scope() as session:
        assert session.get(SettingRow, auth.TWOFA_KEY) is None

    # Next unlock is a straight in — no code step.
    auth.lock()
    unlocked = client.post(
        "/api/v1/auth/unlock", json={"passphrase": PASSPHRASE}, headers=CSRF
    ).json()
    assert unlocked["authenticated"] is True
    assert unlocked["twofa_required"] is False


def test_the_sealed_secret_is_not_stored_in_the_clear(client) -> None:
    client.post("/api/v1/auth/unlock", json={"passphrase": PASSPHRASE}, headers=CSRF)
    setup = client.post("/api/v1/auth/2fa/setup", headers=CSRF).json()
    secret = setup["secret"]
    code = twofa.totp(secret)
    client.post(
        "/api/v1/auth/2fa/confirm",
        json={"pending_id": setup["pending_id"], "code": code},
        headers=CSRF,
    )
    # The TOTP secret and the plaintext recovery codes appear in no table.
    with session_scope() as session:
        from app.server.infra.models import Base

        for table in Base.metadata.sorted_tables:
            for row in session.execute(table.select()).all():
                assert secret not in repr(row), f"TOTP secret found in {table.name}"
                for rc in setup["recovery_codes"]:
                    assert rc not in repr(row), f"recovery code found in {table.name}"


# `Account` import kept meaningful: a 200 on /accounts is the proof of a live session above.
_ = Account
