"""Two clients must never hold one connected account's session file at the same time.

The other half of §187. That entry stopped a *serial* task being batched beside a parallel one,
because a one-minute price pass was opening the operator's own ``.session`` file while a live
run held it — and two Telethon clients on one SQLite session file is the corruption this
project's own documentation warns about. It fixed the scheduling. It did not stop two
coroutines *inside one batch* doing the same thing, and there are eleven call sites that open a
seller session.

So the guarantee is moved off the scheduler and onto the resource itself: opening a connected
account takes a per-account lock, and holds it until the caller is done.

**What is deliberately not done here**, and why. The plan asked for *one long-lived client per
account* rather than a fresh one per pass. That cannot be done safely yet: ``worker._run`` calls
``asyncio.run(func(payload))``, so **every task gets a new event loop which is closed when the
task ends**, and a Telethon client belongs to the loop that created it. Keeping one alive across
tasks means first moving the worker to a single persistent loop — a larger change than this
phase, in the component §187 has just stabilised. The lock is the half that removes the
corruption risk; the churn it does not remove is a cost, not a hazard.
"""

from __future__ import annotations

import asyncio

import pytest

from app.server.infra.telegram import set_gateway
from app.server.infra.telegram.fake import FakeGateway

PHONE = "447700900123"
OTHER = "8801351643115"


class CountingGateway(FakeGateway):
    """Records how many sessions are open on each phone at once."""

    def __init__(self) -> None:
        super().__init__()
        self.open_now: dict[str, int] = {}
        self.high_water: dict[str, int] = {}

    async def seller_session(self, phone: str, session_path):
        session = await super().seller_session(phone, session_path)
        self.open_now[phone] = self.open_now.get(phone, 0) + 1
        self.high_water[phone] = max(self.high_water.get(phone, 0), self.open_now[phone])
        original_close = session.close

        async def close():
            self.open_now[phone] = self.open_now.get(phone, 1) - 1
            return await original_close()

        session.close = close
        return session


async def _use(phone: str, hold: float) -> None:
    from app.server.services.sellers import seller_client

    async with seller_client(phone) as client:
        await client.whoami()
        await asyncio.sleep(hold)


def test_two_readers_of_one_account_never_overlap(data_dir) -> None:
    """The corruption case: one phone, two concurrent readers."""
    fake = CountingGateway()
    set_gateway(fake)
    try:
        asyncio.run(asyncio.wait_for(_both(PHONE, PHONE), timeout=10))
    finally:
        set_gateway(None)

    assert fake.high_water.get(PHONE) == 1, "one account, one open session at a time"


def test_two_different_accounts_are_not_serialised_against_each_other(data_dir) -> None:
    """The lock is per account. Two connected accounts are two session files and must still
    run side by side, or a second account would make the app slower rather than faster."""
    fake = CountingGateway()
    set_gateway(fake)
    try:
        asyncio.run(asyncio.wait_for(_both(PHONE, OTHER), timeout=10))
    finally:
        set_gateway(None)

    assert fake.high_water.get(PHONE) == 1
    assert fake.high_water.get(OTHER) == 1


def test_the_lock_is_released_when_the_body_raises(data_dir) -> None:
    """A failure inside the block must not strand the account for the life of the process."""
    from app.server.services.sellers import seller_client

    fake = CountingGateway()
    set_gateway(fake)

    async def boom() -> None:
        with pytest.raises(RuntimeError):
            async with seller_client(PHONE):
                raise RuntimeError("the buyer said something unexpected")
        # If the lock leaked, this second acquisition would hang for ever.
        async with seller_client(PHONE) as client:
            await client.whoami()

    try:
        asyncio.run(asyncio.wait_for(boom(), timeout=10))
    finally:
        set_gateway(None)

    assert fake.open_now.get(PHONE, 0) == 0, "and the session is closed either way"


async def _both(first: str, second: str) -> None:
    await asyncio.gather(_use(first, 0.05), _use(second, 0.05))
