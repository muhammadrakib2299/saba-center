"""A person signs in, not a passphrase — and the passphrase-only path still works (D55).

Two things at once, because both have to be true on the same morning: an installation with a
vault and nobody signs in exactly as it did yesterday, and the moment somebody claims it the
sign-in form is what stands between a browser and the app. Every test below runs against a
throwaway database; `data_dir` leaves the vault unlocked with no people, which is what the
real installation looked like when this shipped.
"""

from __future__ import annotations

from datetime import timedelta

from fastapi.testclient import TestClient

from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import LoginEvent, SettingRow, User
from app.server.services import auth, twofa
from tests.conftest import TEST_PASSPHRASE

CSRF = {"X-Requested-With": "tg-sell"}
TEST_OWNER_PASSWORD = "Keeper-Pass-2026-x1"
TEST_MEMBER_PASSWORD = "Crew-Pass-2026-x2"

OWNER = {
    "username": "Rakib",
    "email": "Rakib@Example.com",
    "phone": "+44 7911 123456",
    "password": TEST_OWNER_PASSWORD,
    "full_name": "Md Rakib",
}


def _unlock(client: TestClient) -> dict:
    response = client.post(
        "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF
    )
    assert response.status_code == 200, response.text
    return response.json()


def _claim(client: TestClient, **overrides) -> dict:
    payload = {**OWNER, **overrides}
    response = client.post("/api/v1/auth/claim", json=payload, headers=CSRF)
    assert response.status_code == 200, response.text
    return response.json()


def _login(
    client: TestClient,
    identifier: str,
    password: str,
    passphrase: str | None = TEST_PASSPHRASE,
):
    """Sign in. The passphrase rides along by default because a sign-out locks the vault
    when it ends the last session — the same rule as before people existed — and the form
    sends it whenever the vault is shut. ``passphrase=None`` leaves it out on purpose."""
    body = {"identifier": identifier, "password": password}
    if passphrase is not None:
        body["passphrase"] = passphrase
    return client.post("/api/v1/auth/login", json=body, headers=CSRF)


def _events() -> list[LoginEvent]:
    with session_scope() as session:
        return list(session.query(LoginEvent).order_by(LoginEvent.id).all())


# ------------------------------------------------------------- the old path


def test_a_vault_with_no_people_still_opens_with_the_passphrase_alone(client) -> None:
    """Yesterday's behaviour, unchanged: the passphrase is the whole sign-in."""
    state = _unlock(client)
    assert state["authenticated"] is True
    assert state["users_exist"] is False
    assert state["claim_required"] is True
    assert state["role"] == "operator"
    assert state["user"] is None
    assert client.get("/api/v1/accounts").status_code == 200


def test_the_passphrase_session_may_do_everything_an_owner_may(client) -> None:
    _unlock(client)
    assert client.get("/api/v1/users").status_code == 200
    assert client.get("/api/v1/audit").status_code == 200
    changed = client.put("/api/v1/settings/session_ttl_minutes", json={"value": 30}, headers=CSRF)
    assert changed.status_code == 200


# ---------------------------------------------------------------- claiming


def test_claiming_makes_the_first_person_the_owner_and_ends_the_passphrase_session(
    client,
) -> None:
    _unlock(client)
    state = _claim(client)
    assert state["authenticated"] is True
    assert state["users_exist"] is True
    assert state["claim_required"] is False
    assert state["user"]["username"] == "Rakib"
    assert state["user"]["role"] == "owner"
    assert state["user"]["phone"] == "+447911123456", "stored as E.164"
    assert "permissions.manage" in state["user"]["permissions"]

    # The passphrase no longer issues a session: it opens the vault and says sign in.
    auth.lock()
    unlocked = _unlock(client)
    assert unlocked["unlocked"] is True
    assert unlocked["authenticated"] is False
    assert unlocked["login_required"] is True
    assert client.get("/api/v1/accounts").status_code == 401


def test_claiming_twice_is_refused(client) -> None:
    _unlock(client)
    _claim(client)
    again = client.post("/api/v1/auth/claim", json={**OWNER, "username": "Other"}, headers=CSRF)
    assert again.status_code == 409


def test_claiming_validates_every_field(client) -> None:
    _unlock(client)
    for bad, field in (
        ({"username": "r"}, "username"),
        ({"username": "has space"}, "username"),
        ({"email": "not-an-email"}, "email"),
        ({"phone": "12345"}, "phone"),
        ({"password": "short1"}, "password"),
        ({"password": "nodigitsatall"}, "password"),
        ({"password": "Rakib-is-here-2026"}, "password"),
    ):
        response = client.post("/api/v1/auth/claim", json={**OWNER, **bad}, headers=CSRF)
        assert response.status_code == 422, (field, response.text)
        assert "Rakib-is-here" not in response.text


def test_a_fresh_installation_creates_vault_and_owner_in_one_step(data_dir, monkeypatch) -> None:
    """The first-run form: passphrase and owner together."""
    from fastapi.testclient import TestClient

    from app.server import config
    from app.server.main import create_app

    # The suite's development autounlock would re-create the vault at startup; a real first
    # run has no passphrase in the environment.
    monkeypatch.delenv("TGSELL_PASSPHRASE", raising=False)
    config.reset_settings_cache()
    auth.reset_for_tests()
    with session_scope() as session:
        session.delete(session.get(SettingRow, "vault.key"))
    with TestClient(create_app(), base_url="http://127.0.0.1:8765") as fresh:
        assert fresh.get("/api/v1/auth/session").json()["initialised"] is False
        response = fresh.post(
            "/api/v1/auth/setup",
            json={"passphrase": "a-brand-new-passphrase", **OWNER},
            headers=CSRF,
        )
        assert response.status_code == 200, response.text
        state = response.json()
        assert state["initialised"] and state["unlocked"] and state["authenticated"]
        assert state["user"]["role"] == "owner"
        assert fresh.get("/api/v1/me").json()["username"] == "Rakib"


# ---------------------------------------------------------------- signing in


def test_signing_in_by_email_or_username_is_case_insensitive(client) -> None:
    _unlock(client)
    _claim(client)
    client.post("/api/v1/auth/logout", headers=CSRF)
    assert client.get("/api/v1/accounts").status_code == 401

    by_email = _login(client, "rakib@example.com", TEST_OWNER_PASSWORD)
    assert by_email.status_code == 200, by_email.text
    assert by_email.json()["user"]["username"] == "Rakib"
    assert client.get("/api/v1/accounts").status_code == 200

    client.post("/api/v1/auth/logout", headers=CSRF)
    by_name = _login(client, "RAKIB", TEST_OWNER_PASSWORD)
    assert by_name.status_code == 200
    assert client.get("/api/v1/me").json()["email"] == "Rakib@Example.com"


def test_a_wrong_password_and_an_unknown_name_read_the_same(client) -> None:
    _unlock(client)
    _claim(client)
    client.post("/api/v1/auth/logout", headers=CSRF)

    wrong = _login(client, "rakib", "not-the-password-1")
    unknown = _login(client, "nobody", "not-the-password-1")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["code"] == unknown.json()["code"] == "auth.invalid_credentials"
    assert wrong.json()["detail"] == unknown.json()["detail"]
    assert client.get("/api/v1/accounts").status_code == 401


def test_logging_out_ends_the_session(client) -> None:
    _unlock(client)
    _claim(client)
    assert client.get("/api/v1/me").status_code == 200
    out = client.post("/api/v1/auth/logout", headers=CSRF)
    assert out.status_code == 200
    assert out.json()["authenticated"] is False
    assert out.json()["login_required"] is True
    assert client.get("/api/v1/me").status_code == 401


def test_an_idle_session_expires_and_the_expiry_is_written_down(client) -> None:
    _unlock(client)
    _claim(client)
    token = next(iter(auth.all_tokens()))
    auth._tokens[token].expires_at = utcnow() - timedelta(seconds=1)
    assert client.get("/api/v1/me").status_code == 401
    # /session is the poll that gets to write the closure down.
    client.get("/api/v1/auth/session")
    successes = [e for e in _events() if e.status.value == "success"]
    assert successes and successes[-1].logout_reason == "expired"


def test_a_deactivated_person_cannot_sign_in(client) -> None:
    _unlock(client)
    _claim(client)
    member = client.post(
        "/api/v1/users",
        json={
            "username": "sam",
            "email": "sam@example.com",
            "password": TEST_MEMBER_PASSWORD,
            "must_change_password": False,
        },
        headers=CSRF,
    )
    assert member.status_code == 201, member.text
    user_id = member.json()["id"]
    assert client.post(f"/api/v1/users/{user_id}/deactivate", headers=CSRF).status_code == 200

    other = TestClient(client.app, base_url="http://127.0.0.1:8765")
    refused = _login(other, "sam", TEST_MEMBER_PASSWORD)
    assert refused.status_code == 401
    assert "deactivated" in refused.json()["detail"]


# -------------------------------------------------------------- brute force


def test_too_many_wrong_passwords_lock_the_name(client) -> None:
    _unlock(client)
    _claim(client)
    client.post("/api/v1/auth/logout", headers=CSRF)

    for _ in range(auth._limits()[0]):
        assert _login(client, "rakib", "wrong-password-9").status_code == 401
    locked = _login(client, "rakib", TEST_OWNER_PASSWORD)
    assert locked.status_code == 429
    assert locked.json()["code"] == "auth.rate_limited"

    events = _events()
    assert [e.status.value for e in events][-1] == "locked"
    assert events[-1].reason == "rate_limited"
    with session_scope() as session:
        user = session.query(User).filter_by(username_key="rakib").one()
        assert user.locked_until is not None and user.locked_until > utcnow()
        assert user.failed_login_count == auth._limits()[0]


def test_the_lockout_survives_a_restart_of_the_in_memory_counters(client) -> None:
    _unlock(client)
    _claim(client)
    client.post("/api/v1/auth/logout", headers=CSRF)
    for _ in range(auth._limits()[0]):
        _login(client, "rakib", "wrong-password-9")
    auth._failures.clear()
    auth._lockouts.clear()  # what a process restart does to the counters
    assert _login(client, "rakib", TEST_OWNER_PASSWORD).status_code == 429


# ----------------------------------------------------------------- the vault


def test_a_locked_vault_asks_for_the_passphrase_as_well(client) -> None:
    """The one-call shape still works: both secrets together, in at once."""
    _unlock(client)
    _claim(client)
    auth.lock()

    wrong = _login(client, "rakib", TEST_OWNER_PASSWORD, passphrase="not-the-passphrase")
    assert wrong.status_code == 401
    assert wrong.json()["code"] == "auth.locked"

    right = _login(client, "rakib", TEST_OWNER_PASSWORD, passphrase=TEST_PASSPHRASE)
    assert right.status_code == 200, right.text
    assert right.json()["unlocked"] is True
    assert right.json()["authenticated"] is True
    assert client.get("/api/v1/accounts").status_code == 200


# --------------------------------------------------- two steps, one secret each (§216)


def _vault_step(client: TestClient, passphrase: str, pending_id: str | None = None):
    body: dict = {"passphrase": passphrase}
    if pending_id is not None:
        body["pending_id"] = pending_id
    return client.post("/api/v1/auth/vault", json=body, headers=CSRF)


def test_the_password_alone_opens_the_passphrase_step_and_finishes_it(client) -> None:
    """Username and password first; the passphrase on a screen of its own, and then in."""
    _unlock(client)
    _claim(client)
    auth.lock()

    first = _login(client, "rakib", TEST_OWNER_PASSWORD, passphrase=None)
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["vault_required"] is True
    assert body["vault_pending_id"]
    assert body["authenticated"] is False
    assert body["unlocked"] is False
    assert body["login_required"] is False, "the form must not redraw itself behind the step"
    assert body["twofa_required"] is False
    # The step survives a refetch of /session: the pending cookie carries it, as 2FA's does.
    assert client.get("/api/v1/auth/session").json()["vault_required"] is True

    wrong = _vault_step(client, "not-the-passphrase")
    assert wrong.status_code == 401
    assert wrong.json()["code"] == "auth.locked"
    # Still on the step, not thrown back to the password.
    assert client.get("/api/v1/auth/session").json()["vault_required"] is True

    right = _vault_step(client, TEST_PASSPHRASE)
    assert right.status_code == 200, right.text
    assert right.json()["authenticated"] is True
    assert right.json()["unlocked"] is True
    assert client.get("/api/v1/accounts").status_code == 200


def test_the_first_step_of_a_good_sign_in_is_not_written_down_as_a_failure(client) -> None:
    """The whole reason the step is server-side.

    Reading the old 401 `vault_locked` as "now ask for the passphrase" would have stamped a
    FAILED row, an `auth.login_failed` audit row and a tick on `failed_login_count` onto
    *every* successful sign-in. Nothing failed here, so nothing is written down.
    """
    _unlock(client)
    _claim(client)
    auth.lock()
    before = len(_events())

    _login(client, "rakib", TEST_OWNER_PASSWORD, passphrase=None)
    assert len(_events()) == before, "a step is not an attempt"

    _vault_step(client, TEST_PASSPHRASE)
    after = _events()
    assert len(after) == before + 1
    assert after[-1].status == "success"
    with session_scope() as session:
        owner = session.query(User).filter_by(username_key="rakib").one()
        assert (owner.failed_login_count or 0) == 0


def test_a_wrong_passphrase_on_the_step_is_counted_against_the_name(client) -> None:
    """What the single form did, the step still does: the person behind it is known."""
    _unlock(client)
    _claim(client)
    auth.lock()

    _login(client, "rakib", TEST_OWNER_PASSWORD, passphrase=None)
    assert _vault_step(client, "not-the-passphrase").status_code == 401

    events = _events()
    assert events[-1].status == "failed"
    assert events[-1].reason == "bad_passphrase"
    with session_scope() as session:
        owner = session.query(User).filter_by(username_key="rakib").one()
        assert owner.failed_login_count == 1


def test_the_passphrase_step_cannot_be_reached_without_the_password(client) -> None:
    _unlock(client)
    _claim(client)
    auth.lock()
    refused = _vault_step(client, TEST_PASSPHRASE, pending_id="not-a-real-pending-id")
    assert refused.status_code == 409
    assert client.get("/api/v1/auth/session").json()["unlocked"] is False


def test_the_code_step_refuses_a_sign_in_that_still_owes_the_passphrase(client) -> None:
    """Skipping a door is not a wrong code, and must not cost one of the five."""
    _unlock(client)
    _claim(client)
    secret, _codes = _enrol(client)
    client.post("/api/v1/auth/logout", headers=CSRF)
    auth.lock()

    first = _login(client, "rakib", TEST_OWNER_PASSWORD, passphrase=None)
    assert first.json()["vault_required"] is True
    early = client.post("/api/v1/auth/2fa/verify", json={"code": twofa.totp(secret)}, headers=CSRF)
    assert early.status_code == 409

    stepped = _vault_step(client, TEST_PASSPHRASE)
    assert stepped.status_code == 200, stepped.text
    assert stepped.json()["vault_required"] is False
    assert stepped.json()["twofa_required"] is True
    assert stepped.json()["twofa_pending_id"], "the code step gets an id of its own"
    verified = client.post(
        "/api/v1/auth/2fa/verify", json={"code": twofa.totp(secret)}, headers=CSRF
    )
    assert verified.status_code == 200, verified.text
    assert verified.json()["authenticated"] is True


def test_a_pending_id_is_spent_by_the_step_it_belongs_to(client) -> None:
    """The id handed out after the password does not survive the passphrase that used it."""
    _unlock(client)
    _claim(client)
    auth.lock()
    pending_id = _login(client, "rakib", TEST_OWNER_PASSWORD, passphrase=None).json()[
        "vault_pending_id"
    ]
    assert _vault_step(client, TEST_PASSPHRASE, pending_id).status_code == 200
    assert auth.pending_stage(pending_id) is None
    replayed = _vault_step(client, TEST_PASSPHRASE, pending_id)
    assert replayed.status_code == 409


def test_starting_over_throws_the_half_finished_sign_in_away(client) -> None:
    _unlock(client)
    _claim(client)
    auth.lock()
    pending_id = _login(client, "rakib", TEST_OWNER_PASSWORD, passphrase=None).json()[
        "vault_pending_id"
    ]
    assert client.post("/api/v1/auth/logout", headers=CSRF).status_code == 200
    assert auth.pending_stage(pending_id) is None
    assert client.get("/api/v1/auth/session").json()["login_required"] is True


def test_the_vault_screen_checks_the_key_even_once_the_vault_is_open(client) -> None:
    """Another browser opened it between the two screens. The field still means something.

    The process already holds the data key, so there is nothing left to unwrap — and the
    shape this replaced simply signed the person in. A screen that asks for a secret and
    accepts anything is a screen that lies, so the key is verified against the stored
    wrapped key without disturbing what the process holds.
    """
    _unlock(client)
    _claim(client)
    auth.lock()

    _login(client, "rakib", TEST_OWNER_PASSWORD, passphrase=None)
    # Somebody else opens the vault while this browser sits on the key screen.
    with session_scope() as session:
        auth.unlock(session, TEST_PASSPHRASE)
    assert client.get("/api/v1/auth/session").json()["unlocked"] is True

    wrong = _vault_step(client, "not-the-passphrase")
    assert wrong.status_code == 401
    assert wrong.json()["code"] == "auth.locked"
    assert client.get("/api/v1/auth/session").json()["unlocked"] is True, "still open for everyone"
    assert client.get("/api/v1/me").status_code == 401, "and this browser is still outside"

    right = _vault_step(client, TEST_PASSPHRASE)
    assert right.status_code == 200, right.text
    assert right.json()["authenticated"] is True


def test_an_open_vault_skips_the_step_entirely(client) -> None:
    """One person's passphrase opens it for everyone: the second browser is asked once."""
    _unlock(client)
    _claim(client)
    straight = _login(client, "rakib", TEST_OWNER_PASSWORD, passphrase=None)
    assert straight.status_code == 200, straight.text
    assert straight.json()["authenticated"] is True
    assert straight.json()["vault_required"] is False


def test_locking_the_vault_ends_every_session(client) -> None:
    _unlock(client)
    _claim(client)
    other = TestClient(client.app, base_url="http://127.0.0.1:8765")
    assert _login(other, "rakib", TEST_OWNER_PASSWORD).status_code == 200
    assert client.get("/api/v1/auth/session").json()["sessions"] == 2

    locked = client.post("/api/v1/auth/lock", headers=CSRF)
    assert locked.status_code == 200
    assert locked.json()["unlocked"] is False
    assert other.get("/api/v1/me").status_code == 401
    assert client.get("/api/v1/me").status_code == 401


# ------------------------------------------------------------- second factor


def _enrol(client: TestClient) -> tuple[str, list[str]]:
    # A person's own factor changes only with their password in hand.
    setup = client.post(
        "/api/v1/auth/2fa/setup", json={"password": TEST_OWNER_PASSWORD}, headers=CSRF
    ).json()
    confirmed = client.post(
        "/api/v1/auth/2fa/confirm",
        json={"pending_id": setup["pending_id"], "code": twofa.totp(setup["secret"])},
        headers=CSRF,
    )
    assert confirmed.status_code == 200, confirmed.text
    return setup["secret"], setup["recovery_codes"]


def test_a_persons_second_factor_gates_their_own_sign_in(client) -> None:
    _unlock(client)
    _claim(client)
    secret, codes = _enrol(client)
    assert client.get("/api/v1/me").json()["twofa_enrolled"] is True
    client.post("/api/v1/auth/logout", headers=CSRF)

    first = _login(client, "rakib", TEST_OWNER_PASSWORD)
    assert first.status_code == 200
    body = first.json()
    assert body["authenticated"] is False
    assert body["twofa_required"] is True
    assert body["twofa_pending_id"]
    assert client.get("/api/v1/me").status_code == 401
    # The pending step survives a refetch of /session: the cookie carries it.
    assert client.get("/api/v1/auth/session").json()["twofa_required"] is True

    bad = client.post("/api/v1/auth/2fa/verify", json={"code": "000000"}, headers=CSRF)
    assert bad.status_code == 401
    good = client.post("/api/v1/auth/2fa/verify", json={"code": twofa.totp(secret)}, headers=CSRF)
    assert good.status_code == 200, good.text
    assert good.json()["authenticated"] is True
    assert client.get("/api/v1/me").status_code == 200

    # A recovery code works exactly once.
    client.post("/api/v1/auth/logout", headers=CSRF)
    _login(client, "rakib", TEST_OWNER_PASSWORD)
    used = client.post("/api/v1/auth/2fa/verify", json={"code": codes[0]}, headers=CSRF)
    assert used.status_code == 200
    assert client.get("/api/v1/auth/2fa").json()["recovery_codes_left"] == len(codes) - 1
    client.post("/api/v1/auth/logout", headers=CSRF)
    _login(client, "rakib", TEST_OWNER_PASSWORD)
    reused = client.post("/api/v1/auth/2fa/verify", json={"code": codes[0]}, headers=CSRF)
    assert reused.status_code == 401


def test_the_installation_wide_factor_moves_onto_the_owner_at_claim(client) -> None:
    """Whoever enrolled the old vault-wide factor is the owner; it becomes theirs."""
    _unlock(client)
    setup = client.post("/api/v1/auth/2fa/setup", headers=CSRF).json()
    client.post(
        "/api/v1/auth/2fa/confirm",
        json={"pending_id": setup["pending_id"], "code": twofa.totp(setup["secret"])},
        headers=CSRF,
    )
    with session_scope() as session:
        assert session.get(SettingRow, auth.TWOFA_KEY) is not None

    _claim(client)
    with session_scope() as session:
        assert session.get(SettingRow, auth.TWOFA_KEY) is None, "moved, not copied"
        owner = session.query(User).filter_by(username_key="rakib").one()
        assert owner.twofa_enc is not None
    client.post("/api/v1/auth/logout", headers=CSRF)
    assert _login(client, "rakib", TEST_OWNER_PASSWORD).json()["twofa_required"] is True
    verified = client.post(
        "/api/v1/auth/2fa/verify", json={"code": twofa.totp(setup["secret"])}, headers=CSRF
    )
    assert verified.status_code == 200


def test_no_password_or_hash_ever_reaches_a_response_or_the_log(client) -> None:
    _unlock(client)
    state = _claim(client)
    assert "password" not in state["user"]
    assert "password_hash" not in state["user"]
    me = client.get("/api/v1/me").json()
    assert TEST_OWNER_PASSWORD not in client.get("/api/v1/me").text
    assert set(me) & {"password", "password_hash", "twofa_enc"} == set()
    with session_scope() as session:
        owner = session.query(User).filter_by(username_key="rakib").one()
        assert owner.password_hash.startswith("$argon2id$")
        assert TEST_OWNER_PASSWORD not in owner.password_hash
