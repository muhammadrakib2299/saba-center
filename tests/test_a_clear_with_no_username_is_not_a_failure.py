"""*Clear all data* on an account with no username is a step with nothing to do, not a failure.

The first real clearing pass (2026-09-10) filed itself as *incomplete* over its username step:
``UpdateUsernameRequest(username="")`` on an account that has no username raises
``UsernameNotModifiedError`` — Telegram's way of saying nothing changed. Most registrator stock
has no username, so most clears would have reported a failure that did not happen, on the one
step of the pass the operator cannot check by eye.

The adapter now looks before it clears, the same shape as its ``photos()`` step, and treats the
error itself as the account already being where the step leaves it. The fake never modelled the
error, which is why 1,795 green tests did not have this — so these drive the real adapter's
``scrub`` with a stub client that answers the way Telegram does.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from telethon import errors
from telethon.tl import functions

from app.server.infra.telegram.telethon_gateway import TelethonAccountSession


class _Client:
    """The dozen calls ``scrub`` makes, answered as an already-clean account answers them.

    ``username`` is what the account reports for itself; ``refuse_username`` makes the clear
    call raise the way Telegram does when the username is not different from the current one.
    """

    def __init__(self, *, username: str | None, refuse_username: bool = False) -> None:
        self.username = username
        self.refuse_username = refuse_username
        self.requests: list[str] = []

    async def get_me(self):
        return SimpleNamespace(username=self.username)

    async def __call__(self, request):
        name = type(request).__name__
        self.requests.append(name)
        if isinstance(request, functions.account.UpdateUsernameRequest):
            if self.refuse_username:
                raise errors.UsernameNotModifiedError(request=request)
            self.username = request.username or None
            return None
        if isinstance(request, functions.photos.GetUserPhotosRequest):
            return SimpleNamespace(photos=[])
        if isinstance(
            request, functions.contacts.GetContactsRequest | functions.contacts.GetBlockedRequest
        ):
            return SimpleNamespace(users=[])
        return None

    async def iter_dialogs(self, limit=None):
        return
        yield  # an async generator with nothing in it

    async def is_user_authorized(self) -> bool:
        return True


async def _scrub(client: _Client):
    session = TelethonAccountSession(client, SimpleNamespace(phone="6792425814", proxy=None))

    async def nobody_else() -> int:
        return 0

    # The authorisation reset is its own story (**D57**) and dials nothing this test is about.
    session.end_other_sessions = nobody_else  # type: ignore[method-assign]
    return await session.scrub()


def _step(report, name: str):
    return next(step for step in report.steps if step.name == name)


@pytest.mark.asyncio
async def test_no_username_means_nothing_to_clear_and_nothing_sent():
    client = _Client(username=None)
    report = await _scrub(client)

    assert _step(report, "username").ok
    assert "UpdateUsernameRequest" not in client.requests
    assert report.ok and report.failed == []


@pytest.mark.asyncio
async def test_a_username_is_still_cleared():
    client = _Client(username="registrator_left_this")
    report = await _scrub(client)

    assert _step(report, "username").ok
    assert client.requests.count("UpdateUsernameRequest") == 1
    assert client.username is None


@pytest.mark.asyncio
async def test_telegram_saying_nothing_changed_is_not_a_failure():
    """The look and the call can disagree; Telegram's own answer settles it the same way."""
    client = _Client(username="about_to_go", refuse_username=True)
    report = await _scrub(client)

    assert _step(report, "username").ok
    assert report.ok and report.failed == []
