"""In local mode no job is queued that needs the closed server (**D261**).

``hub_sync`` was queued and skipped about once a minute on the owner's PC, and
``bring_connections`` every few: *nobody here is signed in with this computer's key*, a task row
and a warning each time (``bugs.md``, 2026-12-23). In local mode nobody can be: the sign-in is
checked here, and the hub is on the server that is closed.
"""

from __future__ import annotations

import pytest

from app.server import jobs
from app.server.services import hub_mode, hub_upload, local_mode

NEEDS_THE_SERVER = ("hub_sync", "hub_lease_renew", "bring_connections")


@pytest.fixture(autouse=True)
def _a_desk_that_uses_the_hub(monkeypatch):
    monkeypatch.setattr(hub_mode, "enabled", lambda: True)
    monkeypatch.setattr(hub_upload, "enabled", lambda: True)


@pytest.mark.parametrize("kind", NEEDS_THE_SERVER)
def test_it_is_not_queued_in_local_mode(kind: str, monkeypatch):
    monkeypatch.setattr(local_mode, "_active", True)

    assert jobs.enabled(kind) is False


@pytest.mark.parametrize("kind", NEEDS_THE_SERVER)
def test_it_is_queued_again_once_the_server_checks_the_sign_ins(kind: str, monkeypatch):
    monkeypatch.setattr(local_mode, "_active", False)

    assert jobs.enabled(kind) is True


def test_the_work_of_the_pc_itself_goes_on_in_local_mode(monkeypatch):
    before = {job.kind for job in jobs.JOBS if jobs.enabled(job.kind)}
    monkeypatch.setattr(local_mode, "_active", True)
    after = {job.kind for job in jobs.JOBS if jobs.enabled(job.kind)}

    assert before - after == set(NEEDS_THE_SERVER)
