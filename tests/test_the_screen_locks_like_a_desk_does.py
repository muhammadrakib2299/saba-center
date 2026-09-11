"""The screen lock: a curtain over one session, and a PIN to draw it back (D80, §217).

The operator asked for the rail's lock button to stop being a dialog and start being a screen
lock — instant, on a click or a keystroke, with a PIN to come back. It is deliberately *not*
the vault lock, and most of what is worth testing is that difference: the process keeps its
key, the worker keeps running, other sessions never notice, and the one session that is
covered can do nothing at all until its PIN.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.server.infra.db import session_scope
from app.server.infra.models import User
from app.server.services import auth
from tests.conftest import TEST_PASSPHRASE

CSRF = {"X-Requested-With": "tg-sell"}
TEST_OWNER_PASSWORD = "Keeper-Pass-2026-x1"
PIN = "48170"

OWNER = {
    "username": "Rakib",
    "email": "Rakib@Example.com",
    "phone": "+44 7911 123456",
    "password": TEST_OWNER_PASSWORD,
    "full_name": "Md Rakib",
}


def _owner(client: TestClient) -> None:
    """An installation with a vault, an owner, and that owner signed in."""
    assert (
        client.post(
            "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF
        ).status_code
        == 200
    )
    assert client.post("/api/v1/auth/claim", json=OWNER, headers=CSRF).status_code == 200


def _set_pin(client: TestClient, pin: str = PIN, password: str = TEST_OWNER_PASSWORD):
    return client.put(
        "/api/v1/auth/screen/pin", json={"password": password, "pin": pin}, headers=CSRF
    )


def _lock(client: TestClient):
    return client.post("/api/v1/auth/screen/lock", headers=CSRF)


def _unlock(client: TestClient, pin: str = PIN):
    return client.post("/api/v1/auth/screen/unlock", json={"pin": pin}, headers=CSRF)


def _unlock_with_password(client: TestClient, password: str = TEST_OWNER_PASSWORD):
    return client.post("/api/v1/auth/screen/unlock", json={"password": password}, headers=CSRF)


def _sign_in(client: TestClient, password: str = TEST_OWNER_PASSWORD):
    """The whole sign-in in one call. The vault goes with the last session, so the key rides
    along here rather than making every test walk §216's two steps."""
    return client.post(
        "/api/v1/auth/login",
        json={"identifier": "rakib", "password": password, "passphrase": TEST_PASSPHRASE},
        headers=CSRF,
    )


# ----------------------------------------------------------------- the PIN comes first


def test_there_is_nothing_to_lock_until_a_pin_is_chosen(client) -> None:
    """The rail's button offers to set one rather than pretending to lock."""
    _owner(client)
    assert client.get("/api/v1/auth/session").json()["screen_pin_set"] is False

    refused = _lock(client)
    assert refused.status_code == 409
    assert refused.json()["code"] == "auth.no_screen_pin"
    assert client.get("/api/v1/accounts").status_code == 200, "and nothing was covered"


def test_setting_the_pin_needs_the_account_password(client) -> None:
    """The same rule the second factor has: a session found unattended must not be able to
    mint the secret that guards it."""
    _owner(client)
    assert _set_pin(client, password="not-the-password").status_code == 401
    assert client.get("/api/v1/auth/session").json()["screen_pin_set"] is False

    assert _set_pin(client).status_code == 200
    state = client.get("/api/v1/auth/session").json()
    assert state["screen_pin_set"] is True
    assert state["screen_locked"] is False


def test_a_pin_is_five_digits_and_not_the_obvious_ones(client) -> None:
    """One length, the operator's choice — and the two shapes everybody tries first."""
    _owner(client)
    too_short, too_long, not_digits = "4817", "481700", "4817a"
    repeated, run, backwards = "55555", "12345", "54321"
    for bad in (too_short, too_long, not_digits, repeated, run, backwards):
        answer = _set_pin(client, bad)
        assert answer.status_code == 422, f"{bad!r} was accepted"
    assert client.get("/api/v1/auth/session").json()["screen_pin_set"] is False
    # Everything else is the person's own business.
    assert _set_pin(client, "90426").status_code == 200


def test_the_pin_is_never_stored_in_the_clear(client) -> None:
    _owner(client)
    _set_pin(client)
    with session_scope() as session:
        owner = session.query(User).filter_by(username_key="rakib").one()
        assert owner.screen_pin_hash
        assert PIN not in owner.screen_pin_hash
        assert owner.screen_pin_hash.startswith("$argon2")
        assert owner.screen_pin_set_at is not None


# ------------------------------------------------------------------- the curtain itself


def test_locking_is_instant_and_shuts_the_whole_api(client) -> None:
    _owner(client)
    _set_pin(client)
    assert client.get("/api/v1/accounts").status_code == 200

    locked = _lock(client)
    assert locked.status_code == 200
    assert locked.json()["screen_locked"] is True

    # Everything. Not "everything the overlay happens to cover".
    for path in ("/api/v1/accounts", "/api/v1/me", "/api/v1/sales", "/api/v1/auth/2fa"):
        answer = client.get(path)
        assert answer.status_code == 403, path
        assert answer.json()["code"] == "auth.screen_locked", path
    # A 403, never a 401: the session is perfectly good and the browser must not throw its
    # cookie away and draw the sign-in form.
    assert client.get("/api/v1/auth/session").json()["authenticated"] is True


def test_the_lock_survives_a_reload_because_it_is_not_in_the_browser(client) -> None:
    """A PIN held in localStorage is defeated by F5. This one is on the session."""
    _owner(client)
    _set_pin(client)
    _lock(client)

    fresh = TestClient(client.app, base_url="http://127.0.0.1:8765")
    fresh.cookies.update(client.cookies)
    assert fresh.get("/api/v1/auth/session").json()["screen_locked"] is True
    assert fresh.get("/api/v1/accounts").status_code == 403


def test_the_pin_takes_the_curtain_back(client) -> None:
    _owner(client)
    _set_pin(client)
    _lock(client)

    wrong = _unlock(client, "99999")
    assert wrong.status_code == 401
    assert client.get("/api/v1/accounts").status_code == 403, "still covered"

    right = _unlock(client)
    assert right.status_code == 200
    assert right.json()["screen_locked"] is False
    assert client.get("/api/v1/accounts").status_code == 200


def test_five_wrong_pins_end_the_session_rather_than_the_account(client) -> None:
    """A phone's rule. The account is not punished for whoever sat down at the desk."""
    _owner(client)
    _set_pin(client)
    _lock(client)

    for attempt in range(auth.MAX_FAILED_PIN - 1):
        assert _unlock(client, "99999").status_code == 401, attempt
        assert client.get("/api/v1/auth/session").json()["authenticated"] is True

    last = _unlock(client, "99999")
    assert last.status_code == 401
    assert client.get("/api/v1/auth/session").json()["authenticated"] is False, "signed out"

    with session_scope() as session:
        owner = session.query(User).filter_by(username_key="rakib").one()
        assert owner.locked_until is None, "the account itself is untouched"
        assert owner.active is True

    # And the way back is the door that was always there — with the vault key, because that
    # was the last session and the vault goes with the last session, exactly as it does for
    # a sign-out. Somebody guessing PINs at an unattended desk dropping the data key is the
    # right reaction to somebody guessing PINs at an unattended desk.
    again = client.post(
        "/api/v1/auth/login",
        json={"identifier": "rakib", "password": TEST_OWNER_PASSWORD},
        headers=CSRF,
    )
    assert again.status_code == 200
    assert again.json()["vault_required"] is True
    back_in = client.post("/api/v1/auth/vault", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF)
    assert back_in.status_code == 200, back_in.text
    assert back_in.json()["authenticated"] is True
    # And it lands on the curtain, because this person has a PIN (§217).
    assert back_in.json()["screen_locked"] is True


def test_a_right_pin_resets_the_count(client) -> None:
    _owner(client)
    _set_pin(client)
    _lock(client)
    for _ in range(auth.MAX_FAILED_PIN - 1):
        _unlock(client, "99999")
    assert _unlock(client).status_code == 200

    _lock(client)
    # A fresh five, not one.
    assert _unlock(client, "99999").status_code == 401
    assert client.get("/api/v1/auth/session").json()["authenticated"] is True


# ---------------------------------------------------- what it is *not*: the vault lock


def test_the_vault_stays_open_and_the_other_session_never_notices(client) -> None:
    """The whole difference from `/auth/lock`, in one test.

    The vault lock drops the data key and ends everyone's session. This covers one screen:
    the process can still decrypt, the worker carries on, and the browser in the next window
    is not even told.
    """
    _owner(client)
    _set_pin(client)
    other = TestClient(client.app, base_url="http://127.0.0.1:8765")
    assert (
        other.post(
            "/api/v1/auth/login",
            json={"identifier": "rakib", "password": TEST_OWNER_PASSWORD},
            headers=CSRF,
        ).status_code
        == 200
    )
    # It arrives on its own curtain, like every sign-in of somebody who has a PIN (§217).
    assert _unlock(other).status_code == 200

    _lock(client)

    assert client.get("/api/v1/auth/session").json()["unlocked"] is True, "the key is still held"
    assert other.get("/api/v1/auth/session").json()["screen_locked"] is False
    assert other.get("/api/v1/accounts").status_code == 200, "the other desk is unaffected"


def test_giving_the_pin_up_lets_a_locked_session_back_in(client) -> None:
    """Otherwise removing it from one window bricks the door of another."""
    _owner(client)
    _set_pin(client)
    other = TestClient(client.app, base_url="http://127.0.0.1:8765")
    other.post(
        "/api/v1/auth/login",
        json={"identifier": "rakib", "password": TEST_OWNER_PASSWORD},
        headers=CSRF,
    )
    assert _unlock(other).status_code == 200
    _lock(client)
    assert client.get("/api/v1/accounts").status_code == 403

    gone = other.request(
        "DELETE",
        "/api/v1/auth/screen/pin",
        json={"password": TEST_OWNER_PASSWORD},
        headers=CSRF,
    )
    assert gone.status_code == 200
    assert gone.json()["pin_set"] is False
    assert client.get("/api/v1/accounts").status_code == 200, "not stranded"


def test_a_locked_screen_may_sign_out_and_may_do_nothing_else(client) -> None:
    """The three doors, and the one that matters: giving up is always allowed."""
    _owner(client)
    _set_pin(client)
    _lock(client)

    # Not even its own PIN, and not its own second factor: a stranger at the desk changes
    # nothing about the secret that is keeping them out.
    assert _set_pin(client, "55668").status_code == 403
    assert client.post("/api/v1/auth/2fa/setup", headers=CSRF).status_code == 403

    assert client.post("/api/v1/auth/logout", headers=CSRF).status_code == 200
    assert client.get("/api/v1/auth/session").json()["authenticated"] is False


def test_a_second_lock_is_refused_by_the_first_one(client) -> None:
    """Nothing reaches `/screen/lock` through a drawn curtain — including locking again."""
    _owner(client)
    _set_pin(client)
    assert _lock(client).status_code == 200
    assert _lock(client).status_code == 403
    assert client.get("/api/v1/auth/session").json()["screen_locked"] is True
    assert _unlock(client).status_code == 200


def test_unlocking_an_uncovered_screen_does_nothing_at_all(client) -> None:
    """The overlay and the server can disagree for a moment — a second tab unlocked first.
    Answering that with an error would strand the tab that was merely late."""
    _owner(client)
    _set_pin(client)
    calm = _unlock(client, "00000")
    assert calm.status_code == 200
    assert calm.json()["screen_locked"] is False
    assert client.get("/api/v1/accounts").status_code == 200


# --------------------------------------------- the PIN is the last step of every sign-in


def test_a_sign_in_ends_on_the_lock_screen_when_there_is_a_pin(client) -> None:
    """The operator's shape: the long credentials prove who you are, the short one gets you
    to the desk — including the first moment after signing in."""
    _owner(client)
    _set_pin(client)
    client.post("/api/v1/auth/logout", headers=CSRF)

    back = _sign_in(client)
    assert back.status_code == 200, back.text
    assert back.json()["authenticated"] is True
    assert back.json()["screen_locked"] is True
    assert client.get("/api/v1/accounts").status_code == 403

    assert _unlock(client).status_code == 200
    assert client.get("/api/v1/accounts").status_code == 200


def test_somebody_with_no_pin_signs_straight_in(client) -> None:
    """A locked screen with no key to it is a bricked session, not a secure one."""
    _owner(client)
    client.post("/api/v1/auth/logout", headers=CSRF)
    back = _sign_in(client)
    assert back.json()["screen_locked"] is False
    assert client.get("/api/v1/accounts").status_code == 200


def test_the_first_run_sets_the_pin_and_is_not_made_to_type_it(data_dir, monkeypatch) -> None:
    """Setting up an installation and then meeting its own lock screen is a joke at the
    operator's expense. Every sign-in *after* that one starts locked."""
    from app.server import config
    from app.server.infra.models import SettingRow
    from app.server.main import create_app

    # The suite's development autounlock would re-create the vault at startup; a real first
    # run has no passphrase in the environment.
    monkeypatch.delenv("TGSELL_PASSPHRASE", raising=False)
    config.reset_settings_cache()
    auth.reset_for_tests()
    with session_scope() as session:
        session.delete(session.get(SettingRow, "vault.key"))
    with TestClient(create_app(), base_url="http://127.0.0.1:8765") as fresh:
        made = fresh.post(
            "/api/v1/auth/setup",
            json={"passphrase": TEST_PASSPHRASE, **OWNER, "pin": PIN},
            headers=CSRF,
        )
        assert made.status_code == 200, made.text
        assert made.json()["authenticated"] is True
        assert made.json()["screen_pin_set"] is True
        assert made.json()["screen_locked"] is False, "not on your own first run"
        assert fresh.get("/api/v1/accounts").status_code == 200

        fresh.post("/api/v1/auth/logout", headers=CSRF)
        again = fresh.post(
            "/api/v1/auth/login",
            json={
                "identifier": "rakib",
                "password": TEST_OWNER_PASSWORD,
                "passphrase": TEST_PASSPHRASE,
            },
            headers=CSRF,
        )
        assert again.json()["screen_locked"] is True
        assert (
            fresh.post("/api/v1/auth/screen/unlock", json={"pin": PIN}, headers=CSRF).status_code
            == 200
        )


def test_the_password_is_the_way_back_from_a_forgotten_pin(client) -> None:
    """Otherwise the door has no key: signing out and in again lands on the same curtain.

    It is not a weaker door either — whoever holds the password can open a session of their
    own at the sign-in form, so refusing it here would only strand the person at the desk.
    """
    _owner(client)
    _set_pin(client)
    _lock(client)

    assert _unlock_with_password(client, "not-the-password").status_code == 401
    assert client.get("/api/v1/accounts").status_code == 403

    opened = _unlock_with_password(client)
    assert opened.status_code == 200, opened.text
    assert opened.json()["screen_locked"] is False
    assert client.get("/api/v1/accounts").status_code == 200


def test_a_wrong_password_costs_one_of_the_same_five(client) -> None:
    """One ceiling, whichever door is being knocked on."""
    _owner(client)
    _set_pin(client)
    _lock(client)
    for _ in range(auth.MAX_FAILED_PIN - 1):
        assert _unlock_with_password(client, "nope").status_code == 401
    assert _unlock_with_password(client, "nope").status_code == 401
    assert client.get("/api/v1/auth/session").json()["authenticated"] is False


def test_unlocking_needs_one_of_the_two(client) -> None:
    _owner(client)
    _set_pin(client)
    _lock(client)
    empty = client.post("/api/v1/auth/screen/unlock", json={}, headers=CSRF)
    assert empty.status_code == 422
