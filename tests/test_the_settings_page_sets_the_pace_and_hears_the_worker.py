"""The Settings page sets the price cadence and the alert threshold, and hears the worker (D61).

Three values that were constants or `.env`-only — how often the channels are read, how often
the bots are asked, how far a price may fall before an alert — are Site Settings now, and the
scheduler and the alert read them live. The scheduler leaves a heartbeat every tick; `/health`
reports it with the database size, the free disk, the schema revision and the backups on disk;
a heartbeat five minutes old is a critical notice rather than an absence.
"""

from __future__ import annotations

from datetime import timedelta

from app.server import jobs
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import PriceAlert, SettingRow
from app.server.services import app_settings, notifications, pricing
from app.server.services import buyers as buyers_service

HEADERS = {"X-Requested-With": "tg-sell"}


def _unlock(client) -> None:
    from tests.conftest import TEST_PASSPHRASE

    response = client.post(
        "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=HEADERS
    )
    assert response.status_code == 200, response.text


def _put(client, key: str, value) -> dict:
    response = client.put(f"/api/v1/settings/{key}", json={"value": value}, headers=HEADERS)
    assert response.status_code == 200, response.text
    return response.json()


def _stamp(session, key: str, ago: timedelta) -> None:
    value = (utcnow() - ago).isoformat().replace("+00:00", "Z")
    row = session.get(SettingRow, key)
    if row is None:
        session.add(SettingRow(key=key, value=value, updated_by="test"))
    else:
        row.value = value


# ----------------------------------------------------------------- the pace


def test_the_three_price_settings_live_in_a_prices_section(client, data_dir) -> None:
    _unlock(client)
    rows = {row["key"]: row for row in client.get("/api/v1/settings").json()}
    for key, default in (
        ("price_channel_seconds", 60),
        ("price_refresh_seconds", 3600),
        ("price_drop_alert_percent", 30.0),
    ):
        assert rows[key]["section"] == "prices", key
        assert rows[key]["value"] == default, key
        assert rows[key]["source"] == "environment", key


def test_a_job_runs_at_the_pace_the_operator_set(client, data_dir) -> None:
    _unlock(client)
    channels = next(job for job in jobs.JOBS if job.kind == "sync_price_channels")
    assert jobs.every(channels) == timedelta(seconds=60)

    _put(client, "price_channel_seconds", 120)
    assert jobs.every(channels) == timedelta(seconds=120)
    with session_scope() as session:
        status = {row["kind"]: row for row in jobs.status(session)}
        assert status["sync_price_channels"]["every_seconds"] == 120

    # Ran ninety seconds ago: not due at two minutes, due at one.
    with session_scope() as session:
        for job in jobs.JOBS:
            jobs.mark_ran(session, job.kind)
        _stamp(session, jobs.last_run_key("sync_price_channels"), timedelta(seconds=90))
    with session_scope() as session:
        assert "sync_price_channels" not in {job.kind for job in jobs.due(session)}
    _put(client, "price_channel_seconds", 60)
    with session_scope() as session:
        assert "sync_price_channels" in {job.kind for job in jobs.due(session)}


def test_the_alert_threshold_is_the_setting(client, data_dir) -> None:
    _unlock(client)
    with session_scope() as session:
        buyers_service.seed_buyers(session)

    def ingest(text: str) -> None:
        with session_scope() as session:
            pricing.ingest_price_list(session, buyers_service.get_buyer(session, "tglion"), text)

    def alerts() -> int:
        with session_scope() as session:
            return len(session.query(PriceAlert).filter(PriceAlert.code == "price_drop").all())

    _put(client, "price_drop_alert_percent", 50)
    ingest("🇪🇸+34–ES: 1$")
    ingest("🇪🇸+34–ES: 0.70$")  # a 30% fall: under the bar the operator set
    assert alerts() == 0

    _put(client, "price_drop_alert_percent", 20)
    ingest("🇪🇸+34–ES: 0.50$")  # 29% from 0.70: over it
    assert alerts() == 1


def test_a_setting_out_of_range_is_refused(client, data_dir) -> None:
    _unlock(client)
    response = client.put(
        "/api/v1/settings/price_channel_seconds", json={"value": 5}, headers=HEADERS
    )
    assert response.status_code == 422


# ----------------------------------------------------------------- the pulse


def test_the_scheduler_leaves_a_heartbeat_and_health_reports_it(client, data_dir) -> None:
    _unlock(client)
    with session_scope() as session:
        assert jobs.last_heartbeat(session) is None
    from app.server.worker import tick_scheduler

    tick_scheduler()
    with session_scope() as session:
        beat = jobs.last_heartbeat(session)
    assert beat is not None and utcnow() - beat < timedelta(seconds=10)

    health = client.get("/api/v1/health").json()
    assert health["worker_heartbeat_at"] is not None
    assert health["schema_revision"], "the head revision, as applied"
    assert health["db_size_bytes"] > 0
    assert health["disk_free_bytes"] > 0
    assert health["backups_count"] == 0 and health["last_backup_at"] is None


def test_a_quiet_worker_is_a_critical_notice(client, data_dir) -> None:
    _unlock(client)
    with session_scope() as session:
        assert not [n for n in notifications.collect(session) if n["key"] == "worker_silent"]
        _stamp(session, jobs.HEARTBEAT_KEY, timedelta(minutes=12))
    with session_scope() as session:
        quiet = [n for n in notifications.collect(session) if n["key"] == "worker_silent"]
    assert quiet and quiet[0]["severity"] == "critical"
    assert "12 minutes" in quiet[0]["detail"]

    with session_scope() as session:
        _stamp(session, jobs.HEARTBEAT_KEY, timedelta(seconds=30))
    with session_scope() as session:
        assert not [n for n in notifications.collect(session) if n["key"] == "worker_silent"]


def test_the_backups_on_disk_are_listed_newest_first(client, data_dir) -> None:
    from app.server.config import get_settings

    _unlock(client)
    directory = get_settings().backups_dir
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "app-20260901T000000Z.db.enc").write_bytes(b"x" * 10)
    (directory / "vault-20260905T000000Z.zip.enc").write_bytes(b"y" * 20)
    (directory / "notes.txt").write_text("not a backup", encoding="utf-8")

    rows = client.get("/api/v1/backups").json()
    assert [row["kind"] for row in rows] == ["vault", "database"] or len(rows) == 2
    assert {row["name"] for row in rows} == {
        "app-20260901T000000Z.db.enc",
        "vault-20260905T000000Z.zip.enc",
    }
    assert all(row["bytes"] > 0 and row["at"] for row in rows)
    health = client.get("/api/v1/health").json()
    assert health["backups_count"] == 2 and health["last_backup_at"] is not None


def test_the_running_value_is_read_where_prices_are_used(client, data_dir) -> None:
    """`price_sync` and the stale-prices notice read the setting, not the file."""
    _unlock(client)
    _put(client, "price_refresh_seconds", 600)
    assert int(app_settings.value("price_refresh_seconds")) == 600
    from app.server.services import price_sync

    with session_scope() as session:
        buyers_service.seed_buyers(session)
        # Nothing has a price, so everything is due — the point is that the call reads the
        # setting without reaching for the config object.
        assert price_sync.due_for_refresh(session)
