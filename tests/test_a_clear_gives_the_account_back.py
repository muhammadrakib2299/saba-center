"""A clearing pass gives the lease back, whatever happened.

One client per account, process-wide (**B23**, **I6**) — and the guard has to stay a guard. The
first version of `scrub_account` released the lease on its two *known* paths, the pass that
finished and the credential that turned out to be revoked, and re-raised anything else. So an
unexpected failure left the account leased until the lease expired, and the worker's own retry a
minute later met *"already in use by worker-1"*: a failure wearing the mask of a collision, which
is the one thing a lease must never look like.

`possession.end_other_sessions_task` and `verification.read_login_code` both release in a
`finally` for exactly this reason. This holds that shape here.
"""

from __future__ import annotations

import pytest

from app.server.infra.db import session_scope
from app.server.services import inventory, scrubbing
from tests.conftest import SELL_PHONE


def _lease(phone: str) -> tuple[str | None, object]:
    with session_scope() as session:
        account = inventory.get_account(session, phone)
        return account.lease_owner, account.lease_until


@pytest.mark.asyncio
async def test_a_finished_pass_gives_the_lease_back(selling_world):
    await scrubbing.scrub_account(SELL_PHONE, owner="worker-1", actor="operator")
    assert _lease(SELL_PHONE) == (None, None)


@pytest.mark.asyncio
async def test_an_unexpected_failure_gives_the_lease_back(selling_world, monkeypatch):
    """The re-raised path. The account has to be free for the retry that follows."""

    async def explode(self):
        raise RuntimeError("the datacentre hung up")

    from app.server.infra.telegram.fake import FakeAccountSession

    monkeypatch.setattr(FakeAccountSession, "scrub", explode)

    with pytest.raises(RuntimeError):
        await scrubbing.scrub_account(SELL_PHONE, owner="worker-1", actor="operator")

    assert _lease(SELL_PHONE) == (None, None)
    with session_scope() as session:
        # And nothing was claimed about the account: no pass, no cleared columns.
        assert inventory.get_account(session, SELL_PHONE).scrubbed_at is None


@pytest.mark.asyncio
async def test_a_revoked_session_gives_the_lease_back_and_queues_a_verification(selling_world):
    """Telegram's *the key is not registered* is not this module's verdict to record (**D41**)."""
    from sqlalchemy import select

    from app.server.domain.states import TaskState
    from app.server.infra.models import Task

    async def revoked(self):
        raise RuntimeError("The key is not registered in the system")

    from app.server.infra.telegram.fake import FakeAccountSession

    original = FakeAccountSession.scrub
    FakeAccountSession.scrub = revoked  # type: ignore[assignment]
    try:
        result = await scrubbing.scrub_account(SELL_PHONE, owner="worker-1", actor="operator")
    finally:
        FakeAccountSession.scrub = original  # type: ignore[assignment]

    assert result["ok"] is False
    assert "revoked" in result["detail"]
    assert _lease(SELL_PHONE) == (None, None)
    with session_scope() as session:
        queued = session.scalars(
            select(Task).where(
                Task.kind == "verify_account", Task.state.in_([TaskState.PENDING, TaskState.LEASED])
            )
        ).all()
        assert queued, "a revoked credential is verification's business, and it was not asked"
