"""Site Settings: the values an operator changes without editing `.env`.

Safe mode was read once, at startup, from a file that does not travel with the code. So the
only way to put the guard back was to edit `.env` on that machine and restart the app — and
`docs/env.md` names the consequence plainly: *the machine that sold something last week is
still unguarded today*.

These tests hold the whole trace, because a switch is only worth having if every link in it
is real: the request the page makes, the row it writes, the value the guard reads, and the
value that is still there after a restart. The last one matters most — a setting that does
not survive the process is a preference, not a configuration.

They also hold the line that matters more than any of it: **a secret is not a setting.** The
allow-list in `app_settings.DEFINITIONS` is the whole security model here, so it is asserted
directly rather than trusted.
"""

from __future__ import annotations

import pytest

from tests.conftest import TEST_PASSPHRASE

HEADERS = {"X-Requested-With": "tg-sell"}

#: Fields on `Settings` that must never be reachable through the settings API. Not a denylist
#: the code consults — the code has an allow-list — but the assertion that the two disagree
#: about nothing.
NEVER_EXPOSED = (
    "kookeey_master_password",
    "kookeey_security_name",
    "passphrase",
    "seller_api_hash",
    "seller_api_id",
)


def unlock(client) -> None:
    response = client.post(
        "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=HEADERS
    )
    assert response.status_code == 200, response.text


def setting(client, key: str) -> dict:
    rows = client.get("/api/v1/settings").json()
    return next(row for row in rows if row["key"] == key)


def restart() -> None:
    """Everything a new process would do, against the data directory this test already has.

    The database file is what carries the answer across; each of these caches is exactly the
    thing that would be empty in a process that had only just started.
    """
    from app.server import config
    from app.server.infra import db
    from app.server.services import app_settings

    config.reset_settings_cache()
    db.reset_engine()
    app_settings.reset_cache()


# ------------------------------------------------------------------ safety guard


def test_the_guard_starts_from_the_environment(client, data_dir):
    """With no override, `.env` still decides — installing this changed nothing by itself."""
    from app.server.services import safety

    unlock(client)
    row = setting(client, "safe_mode")
    assert row["value"] is True
    assert row["source"] == "environment"
    assert safety.active() is True


def test_turning_the_guard_off_actually_disarms_it(client, data_dir):
    """The point of the whole feature: the switch moves the guard, not just the picture."""
    from app.server.services import safety

    unlock(client)
    assert safety.active() is True

    response = client.put("/api/v1/settings/safe_mode", json={"value": False}, headers=HEADERS)
    assert response.status_code == 200, response.text
    assert response.json()["value"] is False
    assert response.json()["source"] == "database"

    assert safety.active() is False, "the UI said off and the guard still enforced"
    assert client.get("/api/v1/health").json()["safe_mode"] is False


def test_turning_it_back_on_rearms_it(client, data_dir):
    from app.server.services import safety

    unlock(client)
    client.put("/api/v1/settings/safe_mode", json={"value": False}, headers=HEADERS)
    assert safety.active() is False

    client.put("/api/v1/settings/safe_mode", json={"value": True}, headers=HEADERS)
    assert safety.active() is True
    assert client.get("/api/v1/health").json()["safe_mode"] is True


@pytest.mark.parametrize("state", [False, True])
def test_the_answer_survives_a_restart(client, data_dir, state):
    """A preference lives in a process. A setting lives in the database."""
    from app.server.services import safety

    unlock(client)
    client.put("/api/v1/settings/safe_mode", json={"value": state}, headers=HEADERS)

    restart()

    assert safety.active() is state
    assert setting(client, "safe_mode")["value"] is state


def test_the_override_outranks_the_environment(client, data_dir, monkeypatch):
    """`.env` is the initial value, not the running one — that is the whole ordering."""
    from app.server import config
    from app.server.services import app_settings, safety

    unlock(client)
    client.put("/api/v1/settings/safe_mode", json={"value": False}, headers=HEADERS)

    # The environment still says the guard is on. The database says otherwise, and wins.
    monkeypatch.setenv("TGSELL_SAFE_MODE", "true")
    config.reset_settings_cache()
    app_settings.reset_cache()

    assert config.get_settings().safe_mode is True
    assert safety.active() is False


def test_dropping_the_override_hands_it_back_to_the_environment(client, data_dir):
    unlock(client)
    client.put("/api/v1/settings/verification_stale_days", json={"value": 21}, headers=HEADERS)
    assert setting(client, "verification_stale_days")["value"] == 21

    response = client.delete("/api/v1/settings/verification_stale_days", headers=HEADERS)
    assert response.status_code == 200
    assert response.json()["source"] == "environment"
    assert response.json()["value"] == 7


# ---------------------------------------------------------------------- validation


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("backup_keep", 0),  # below the minimum
        ("backup_keep", 4000),  # above the maximum
        ("session_ttl_minutes", 1),  # a minute-long session is a locked-out operator
        ("otp_submit_delay_seconds", -1),  # a negative hold is not a hold
        ("verification_stale_days", 0),
    ],
)
def test_a_value_out_of_range_is_refused_and_writes_nothing(client, data_dir, key, bad):
    unlock(client)
    before = setting(client, key)

    response = client.put(f"/api/v1/settings/{key}", json={"value": bad}, headers=HEADERS)
    assert response.status_code == 422, response.text

    after = setting(client, key)
    assert after["value"] == before["value"]
    assert after["source"] == "environment", "a refused value still left a row behind"


def test_a_switch_will_not_take_a_number(client, data_dir):
    unlock(client)
    response = client.put("/api/v1/settings/safe_mode", json={"value": 7}, headers=HEADERS)
    assert response.status_code == 422


def test_a_number_will_not_take_a_switch(client, data_dir):
    """`bool` is an `int` in Python, so `True` would otherwise quietly mean one day."""
    unlock(client)
    response = client.put("/api/v1/settings/backup_keep", json={"value": True}, headers=HEADERS)
    assert response.status_code == 422


# ------------------------------------------------------------------------ secrets


def test_no_secret_is_a_setting(client, data_dir):
    """The allow-list and the secrets must not overlap. Asserted, not assumed."""
    from app.server.services import app_settings

    unlock(client)
    defined = set(app_settings.BY_KEY)
    for name in NEVER_EXPOSED:
        assert name not in defined, f"{name} is defined as an operator-changeable setting"

    listed = {row["key"] for row in client.get("/api/v1/settings").json()}
    assert listed.isdisjoint(NEVER_EXPOSED)


def test_a_secret_cannot_be_written_through_the_settings_api(client, data_dir):
    unlock(client)
    for name in NEVER_EXPOSED:
        # Well-typed on purpose, so this reaches the handler rather than dying in the
        # request model: the point is that the *key* has no definition.
        response = client.put(f"/api/v1/settings/{name}", json={"value": True}, headers=HEADERS)
        assert response.status_code == 404, f"{name} was writable"


def test_the_response_carries_names_not_values(client, data_dir, monkeypatch):
    """The page shows which `.env` variable is behind a setting. Never what is in it."""
    from app.server import config
    from app.server.services import app_settings

    monkeypatch.setenv("TGSELL_KOOKEEY_MASTER_PASSWORD", "supersecretpass")
    monkeypatch.setenv("TGSELL_KOOKEEY_SECURITY_NAME", "secretname")
    config.reset_settings_cache()
    app_settings.reset_cache()

    unlock(client)
    body = client.get("/api/v1/settings").text
    assert "supersecretpass" not in body
    assert "secretname" not in body
    assert "TGSELL_SAFE_MODE" in body, "the variable name is the useful half and should show"


# ------------------------------------------------------------------------- backup


def test_the_keep_count_reaches_the_backup(client, data_dir):
    """It was a literal in a function signature that nothing could reach."""
    from app.server.services.app_settings import value

    unlock(client)
    client.put("/api/v1/settings/backup_keep", json={"value": 3}, headers=HEADERS)
    restart()
    assert int(value("backup_keep")) == 3


def test_switching_the_daily_backup_off_unschedules_it(client, data_dir):
    from app.server import jobs
    from app.server.infra.db import session_scope

    unlock(client)
    assert jobs.enabled("backup") is True

    client.put("/api/v1/settings/backup_daily_enabled", json={"value": False}, headers=HEADERS)
    assert jobs.enabled("backup") is False

    with session_scope() as session:
        assert "backup" not in [job.kind for job in jobs.due(session)]
        assert next(row for row in jobs.status(session) if row["kind"] == "backup")["due"] is False

    # Nothing else was switched off with it.
    assert jobs.enabled("sync_prices_all") is True


def test_retention_days_reaches_the_purge(client, data_dir):
    from app.server.services.retention import purge_due

    unlock(client)
    client.put("/api/v1/settings/retention_days", json={"value": 90}, headers=HEADERS)
    assert purge_due()["retention_days"] == 90


# -------------------------------------------------------------------- the record


def test_every_change_is_audited(client, data_dir):
    unlock(client)
    client.put("/api/v1/settings/safe_mode", json={"value": False}, headers=HEADERS)

    page = client.get("/api/v1/audit", params={"action": "settings"}).json()
    assert page["total"] >= 1
    entry = page["items"][0]
    assert entry["action"] == "settings.update"
    assert entry["entity_type"] == "setting"
    assert entry["entity_id"] == "safe_mode"
    assert entry["before"] == {"safe_mode": True}
    assert entry["after"] == {"safe_mode": False}


def test_a_reset_is_audited_too(client, data_dir):
    unlock(client)
    client.put("/api/v1/settings/backup_keep", json={"value": 5}, headers=HEADERS)
    client.delete("/api/v1/settings/backup_keep", headers=HEADERS)

    actions = [row["action"] for row in client.get("/api/v1/audit").json()["items"]]
    assert "settings.reset" in actions


# ---------------------------------------------------------------------- the guard


def test_a_locked_app_will_not_show_or_change_settings(client, data_dir):
    """No unlock. The vault is shut, and configuration is behind it like everything else."""
    assert client.get("/api/v1/settings").status_code == 401
    assert (
        client.put("/api/v1/settings/safe_mode", json={"value": False}, headers=HEADERS).status_code
        == 401
    )


def test_a_write_without_the_csrf_header_is_refused(client, data_dir):
    """Loopback is not a security boundary: any page the browser loads can reach it (T5)."""
    unlock(client)
    response = client.put("/api/v1/settings/safe_mode", json={"value": False})
    assert response.status_code == 403
    assert setting(client, "safe_mode")["value"] is True


# ------------------------------------------------------------------ the definitions


def test_every_definition_names_a_real_field(client, data_dir):
    """`key` is the attribute on `Settings`, so a rename cannot silently orphan a setting."""
    from app.server.config import Settings
    from app.server.services import app_settings

    fields = set(Settings.model_fields)
    for definition in app_settings.DEFINITIONS:
        assert definition.key in fields, f"{definition.key} has no field on Settings"
        assert definition.env_var == f"TGSELL_{definition.key.upper()}"


def test_every_setting_round_trips(client, data_dir):
    """Whatever the API reports as the current value must be one the API will accept back."""
    unlock(client)
    for row in client.get("/api/v1/settings").json():
        response = client.put(
            f"/api/v1/settings/{row['key']}", json={"value": row["value"]}, headers=HEADERS
        )
        assert response.status_code == 200, f"{row['key']}: {response.text}"
        assert response.json()["value"] == row["value"]
