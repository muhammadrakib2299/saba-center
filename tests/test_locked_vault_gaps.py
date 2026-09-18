"""The gaps a locked vault opened, and the checks that now close them.

All four of these went wrong together on 2026-08-28 and read as one bug — "the app says the
stock is sellable and nothing can dial" — but they are four, and each needs its own control:

* a proxy check that could not authenticate left the *previous* verdict standing, so a stale
  ``ok`` outlived a total outage;
* readiness read that ``ok`` and called an unreachable account's exit "reachable";
* readiness read ``liveness`` alone, so an account whose last dial never arrived still
  reported "Signs in: verified";
* every job that needs the vault is scheduled at startup, the one moment the vault is
  certainly locked, and its clock moved on anyway — which is why ``data/backups/`` was empty
  while the backup task logged ``task.done``.

Each test below fails against the code as it was.
"""

from __future__ import annotations

import itertools
from datetime import timedelta

from app.server import jobs
from app.server.domain.states import Availability, Liveness
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, Proxy, SettingRow
from app.server.services import proxies as proxy_service
from app.server.services import readiness

_next_fingerprint = itertools.count(1)


def _proxy(session, **kw) -> Proxy:
    """A distinct credential each time: identity is unique per (endpoint, user, fingerprint)."""
    row = Proxy(
        kind="socks5",
        host="gate.example.net",
        port=1000,
        username="u",
        password_enc=b"sealed",
        credential_fingerprint=f"fp{next(_next_fingerprint)}",
        **kw,
    )
    session.add(row)
    session.flush()
    return row


def _vault(monkeypatch, *, unlocked: bool) -> None:
    """`SecretBox.unlocked` is a read-only property, so patch it on the class."""
    monkeypatch.setattr(
        type(proxy_service.secret_box), "unlocked", property(lambda _self: unlocked)
    )


def _account(session, proxy_id: int | None, **kw) -> Account:
    row = Account(
        phone="34600000001",
        vault_path="data/vault/accounts/34600000001",
        liveness=Liveness.ALIVE,
        availability=Availability.SELLABLE,
        country_iso="es",
        api_id=1,
        api_hash_enc=b"sealed",
        proxy_id=proxy_id,
        **kw,
    )
    session.add(row)
    session.flush()
    return row


# --- the exit ------------------------------------------------------------------------


def test_a_check_that_could_not_authenticate_does_not_leave_ok_standing(data_dir, monkeypatch):
    """A locked vault proves nothing, so it must not leave a claim of health behind."""
    _vault(monkeypatch, unlocked=False)
    with session_scope() as session:
        row = _proxy(session, health="ok", last_code="reachable", success_count=1)
        monkeypatch.setattr(
            proxy_service,
            "_tcp_only",
            lambda _p: proxy_service.ProxyProbe(False, "tcp_only", "listening only"),
        )
        proxy_service.check_one(session, row)
        assert row.last_code == "tcp_only"
        # The point of the whole exercise: not "ok".
        assert row.health == "unknown"


def test_an_authenticated_failure_still_kills_the_exit_immediately(data_dir, monkeypatch):
    """The `unknown` path must not soften a real rejection into a maybe."""
    _vault(monkeypatch, unlocked=True)
    # `_as_value` decrypts before `probe` is ever called, and the fixture's password is not
    # real ciphertext; the exit's verdict is what this test is about, not the secret box.
    monkeypatch.setattr(proxy_service, "decrypt_password", lambda _p: "pw")
    monkeypatch.setattr(
        proxy_service,
        "probe",
        lambda *_a, **_k: proxy_service.ProxyProbe(False, "auth_failed", "credentials rejected"),
    )
    with session_scope() as session:
        row = _proxy(session, health="ok")
        proxy_service.check_one(session, row)
        assert row.health == "dead"


def test_the_breaker_notices_that_no_exit_was_ever_proved(data_dir):
    """`unknown` is not `dead`, and counting only `dead` is what disarmed the breaker."""
    with session_scope() as session:
        _proxy(session, health="unknown")
        _proxy(session, health="unknown")
        tripped, why = proxy_service.breaker_open(session)
        assert tripped is False, "unproven is a warning, not a block"
        assert "unproven" in why and "unlock" in why


# --- readiness -----------------------------------------------------------------------


def test_an_untested_exit_is_not_reported_as_reachable(data_dir):
    with session_scope() as session:
        row = _proxy(session, health="unknown", last_code="tcp_only")
        account = _account(session, row.id)
        report = readiness.for_account(session, account)
        check = next(c for c in report.checks if c.key == "exit")
        assert check.ok is False
        assert "not tested" in check.detail


def test_an_account_whose_last_dial_failed_is_not_reported_as_verified(data_dir):
    """`liveness` is deliberately not demoted by an outage. That must not read as proof."""
    with session_scope() as session:
        row = _proxy(session, health="ok")
        account = _account(session, row.id, verify_result="unreachable")
        report = readiness.for_account(session, account)
        check = next(c for c in report.checks if c.key == "alive")
        assert check.ok is False
        assert "never reached Telegram" in check.detail
        # The stored verdict is untouched; only the reporting changed.
        assert account.liveness is Liveness.ALIVE


def test_a_genuinely_verified_account_still_passes(data_dir):
    """The control for the control: this must not just fail everything."""
    with session_scope() as session:
        row = _proxy(session, health="ok")
        account = _account(session, row.id, verify_result="alive")
        report = readiness.for_account(session, account)
        assert next(c for c in report.checks if c.key == "alive").ok is True
        assert next(c for c in report.checks if c.key == "exit").ok is True


# --- the schedule --------------------------------------------------------------------


#: Every job that can do nothing while the vault is locked. A new one joins this set on
#: purpose, or the startup tick marks it ran against a locked vault and it waits a cycle.
VAULT_JOBS = {
    "check_proxies",
    "backup",
    "possession_sweep",
    "twofa_sweep",
    # §260: it queues re-verifications, which read the sealed api_hash — a pass against a
    # locked vault would mark itself ran and then defer every retry it queued.
    "unreachable_sweep",
    # §261: every clear it queues dials with the sealed api_hash, like the ladder's retries.
    "clear_sweep",
}


def test_vault_dependent_jobs_are_declared():
    kinds = {job.kind for job in jobs.JOBS if job.needs_vault}
    assert kinds == VAULT_JOBS


def test_unlocking_makes_the_vault_dependent_jobs_due_again(data_dir):
    """The startup tick is the only one these jobs got, and it always found a locked vault."""
    with session_scope() as session:
        for job in jobs.JOBS:
            jobs.mark_ran(session, job.kind)

    with session_scope() as session:
        assert not [j.kind for j in jobs.due(session)], "nothing should be due yet"
        cleared = jobs.rearm_vault_jobs(session)

    assert set(cleared) == VAULT_JOBS
    with session_scope() as session:
        due_now = {job.kind for job in jobs.due(session)}
        assert due_now == VAULT_JOBS, "only the vault-dependent ones re-arm"


def test_rearming_is_idempotent_and_survives_a_missing_clock(data_dir):
    with session_scope() as session:
        assert jobs.rearm_vault_jobs(session) == []
        jobs.mark_ran(session, "backup")
    with session_scope() as session:
        assert jobs.rearm_vault_jobs(session) == ["backup"]
        assert jobs.rearm_vault_jobs(session) == []


def test_a_job_that_did_nothing_does_not_keep_a_last_run_stamp(data_dir):
    """End to end: the daily backup skips on a locked vault, then unlock re-arms it."""
    with session_scope() as session:
        jobs.mark_ran(session, "backup")
        stamped = session.get(SettingRow, jobs.last_run_key("backup"))
        assert stamped is not None

    with session_scope() as session:
        jobs.rearm_vault_jobs(session)
    with session_scope() as session:
        assert session.get(SettingRow, jobs.last_run_key("backup")) is None


def test_a_stale_clock_still_makes_a_job_due_without_help(data_dir):
    """Nothing above should have broken ordinary ageing."""
    with session_scope() as session:
        key = jobs.last_run_key("check_proxies")
        old = (utcnow() - timedelta(days=2)).isoformat().replace("+00:00", "Z")
        session.add(SettingRow(key=key, value=old, updated_by="test"))
    with session_scope() as session:
        assert "check_proxies" in {job.kind for job in jobs.due(session)}
