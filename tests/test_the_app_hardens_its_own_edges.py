"""The edges the browser and a program touch (§226).

Four hardening changes, each answering a gap the whole-project assessment named with a number
off this installation rather than off a checklist:

* **Security headers.** The loopback guard stops another *origin* reaching the API. It cannot
  stop a script already inside the page — a compromised dependency in the bundle — from doing
  what the page can do, and this page can see decrypted account data.
* **Log rotation.** `app.jsonl` had reached 6.5 MB and `run.logs` 6.4 MB in eight days, neither
  rotated at all.
* **Backups hourly.** A daily backup of a money ledger means a disk failure can cost a day of
  sales, and the WAL is on the same disk.
* **A rate limit on keys.** A program's credential can run Inventory's leading-wildcard scan in
  a loop against a single-writer database and starve the worker mid-sale.
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.server.api import deps
from app.server.infra import logging as app_logging
from app.server.jobs import JOBS

# ------------------------------------------------------------------ headers


def test_every_response_carries_the_policy(client: TestClient) -> None:
    response = client.get("/api/v1/health")

    csp = response.headers["content-security-policy"]
    assert "default-src 'self'" in csp
    assert "connect-src 'self'" in csp, "the half that stops exfiltration"
    assert "frame-ancestors 'none'" in csp
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "no-referrer"


def test_a_refusal_carries_them_too(client: TestClient) -> None:
    """A 403 from the loopback guard is still a response a browser renders."""
    response = client.get("/api/v1/health", headers={"Host": "evil.example"})

    assert response.status_code == 403
    assert "content-security-policy" in response.headers


def test_no_hsts_on_a_loopback_app() -> None:
    """Deliberate: this app is http on 127.0.0.1, and HSTS on a name the operator also uses
    elsewhere would be a footgun with no upside."""
    from app.server.main import SecurityHeaders

    assert not any(h.startswith("strict-transport") for h in SecurityHeaders.HEADERS)


# ------------------------------------------------------------------ the logs


def test_the_log_is_rolled_rather_than_grown(data_dir: Path) -> None:
    import logging

    app_logging.configure_logging()
    rolling = [
        h
        for h in logging.getLogger().handlers
        if isinstance(h, logging.handlers.RotatingFileHandler)
    ]
    assert rolling, "app.jsonl was unbounded until §226"
    assert all(h.maxBytes == app_logging.LOG_MAX_BYTES for h in rolling)
    assert all(h.backupCount == app_logging.LOG_BACKUPS for h in rolling)


# ------------------------------------------------------------------ the backup


def test_the_recovery_point_is_an_hour_not_a_day() -> None:
    backup = next(job for job in JOBS if job.kind == "backup")

    assert backup.every.total_seconds() == 3600
    assert backup.interval_setting == "backup_interval_seconds", "and the operator can change it"


def test_the_retention_still_reaches_back(data_dir: Path) -> None:
    """Hourly backups with the old `keep` would have been fourteen *hours* of history — a
    worse position to restore from than the daily cadence it replaced."""
    from app.server.config import get_settings

    settings = get_settings()
    hours = settings.backup_keep * (settings.backup_interval_seconds / 3600)
    assert hours >= 48, "at least two days reachable"


# ------------------------------------------------------------------ the rate limit


def test_a_key_may_burst_and_then_is_slowed() -> None:
    deps.reset_rate_limits()

    spent = sum(1 for _ in range(deps.KEY_BURST) if deps._spend_token("abcd1234"))
    refused = deps._spend_token("abcd1234")

    assert spent == deps.KEY_BURST
    assert refused is False


def test_the_bucket_refills_with_time() -> None:
    """A token bucket rather than a fixed window: a fixed window lets a client spend its whole
    minute in the first second and sit refused for fifty-nine, which looks broken."""
    deps.reset_rate_limits()
    for _ in range(deps.KEY_BURST):
        deps._spend_token("efgh5678", now=0.0)

    assert deps._spend_token("efgh5678", now=0.0) is False
    assert deps._spend_token("efgh5678", now=30.0) is True, "half a minute buys tokens back"


def test_one_key_cannot_spend_anothers_budget() -> None:
    deps.reset_rate_limits()
    for _ in range(deps.KEY_BURST):
        deps._spend_token("noisy", now=0.0)

    assert deps._spend_token("noisy", now=0.0) is False
    assert deps._spend_token("quiet", now=0.0) is True
