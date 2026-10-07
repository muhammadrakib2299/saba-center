"""A dial that fails is closed, and a dial that cannot help is not made (todo.md §2b, §2c).

Telegram revokes a session's key when it sees the key used from two places at once
(`AUTH_KEY_DUPLICATED`) — dead for real, and here it could be the app's own doing:

* `account_session` closed its client only after a timeout or a network error. A flood wait, a
  Telegram server error or `AUTH_KEY_DUPLICATED` raised out of `connect()` **with the connection
  still open**, and the verify loop's next attempt — or the *fresh exit* the import queues from a
  different IP seconds later — dialled the same key while it was.
* A flood wait was re-dialled at once, and then handed to a fresh exit, though Telegram had said
  how long to wait and no other exit changes that.
* A snapshot slower than the timeout threw away the *alive* the same dial had just proved, and
  the session was dialled again to prove it twice.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import select
from telethon import errors

from app.server import config
from app.server.infra.db import session_scope
from app.server.infra.models import Account, Task
from app.server.infra.telegram import VerifyOutcome, set_gateway
from app.server.infra.telegram import telethon_gateway as tg
from app.server.infra.telegram.fake import FakeAccountSession, FakeGateway
from app.server.infra.telegram.gateway import FloodWait, SessionEnded, TelegramError
from app.server.services import verification
from app.server.services.importing import Importer
from tests.conftest import make_pair

PHONE = "447911000001"


# ------------------------------------------------------------------ the gateway closes


class _Client:
    """Stands in for `telethon.TelegramClient`: `connect()` fails as scripted."""

    failure: BaseException = OSError("unset")
    closed: list[str] = []

    def __init__(self, *_args, **_kwargs) -> None:
        pass

    async def connect(self) -> None:
        raise type(self).failure

    async def disconnect(self) -> None:
        type(self).closed.append("closed")


def _credential() -> SimpleNamespace:
    return SimpleNamespace(
        phone=PHONE,
        session_path=Path("unused.session"),
        api_id=6,
        api_hash="0" * 32,
        proxy=None,
        device_fingerprint={},
    )


@pytest.fixture()
def scripted(monkeypatch: pytest.MonkeyPatch):
    import telethon

    _Client.closed = []
    monkeypatch.setattr(telethon, "TelegramClient", _Client)
    return _Client


@pytest.mark.parametrize(
    ("failure", "raised"),
    [
        (errors.FloodWaitError(None, capture=30), FloodWait),
        (errors.AuthKeyDuplicatedError(None), SessionEnded),
        (errors.ServerError(None, "INTERNAL"), errors.ServerError),
        (errors.ApiIdPublishedFloodError(None), errors.ApiIdPublishedFloodError),
        (OSError("connection reset"), TelegramError),
        (asyncio.CancelledError(), asyncio.CancelledError),
    ],
    ids=["flood-wait", "duplicated", "server-error", "api-id", "network", "cancelled"],
)
async def test_a_connect_that_fails_is_closed_however_it_fails(scripted, failure, raised) -> None:
    scripted.failure = failure

    with pytest.raises(raised):
        await tg.TelethonGateway().account_session(_credential())

    assert scripted.closed == ["closed"], "the failed connection was left open"


async def test_a_flood_wait_at_connect_carries_telegrams_figure(scripted) -> None:
    scripted.failure = errors.FloodWaitError(None, capture=30)

    with pytest.raises(FloodWait) as waited:
        await tg.TelethonGateway().account_session(_credential())

    assert waited.value.retry_after_s == 30


@pytest.mark.parametrize(
    "failure",
    [
        errors.FloodWaitError(None, capture=30),
        OSError("connection reset"),
        errors.ServerError(None, "x"),
    ],
    ids=["flood-wait", "network", "server-error"],
)
async def test_a_connected_accounts_failed_connect_is_closed(scripted, failure) -> None:
    scripted.failure = failure

    with pytest.raises(Exception):  # noqa: B017 - which one is the gateway's business
        await tg.TelethonGateway()._connect_seller("10000000000", Path("unused.session"))

    assert scripted.closed == ["closed"]


# ------------------------------------------------------------------ verification re-dials


@pytest.fixture()
def fake(data_dir, tmp_path: Path):
    gateway = FakeGateway()
    set_gateway(gateway)
    make_pair(tmp_path / "delivery", PHONE)
    Importer().run(tmp_path / "delivery")
    yield gateway
    set_gateway(None)


def _dials(gateway: FakeGateway) -> int:
    return sum(1 for call, phone in gateway.calls if call == "whoami" and phone == PHONE)


def _connects_failing_with(gateway: FakeGateway, error: Exception, attempts: list[int]) -> None:
    async def account_session(credential):
        attempts.append(1)
        raise error

    gateway.account_session = account_session


async def test_a_flood_wait_is_not_dialled_again_at_once(fake) -> None:
    attempts: list[int] = []
    _connects_failing_with(
        fake, FloodWait("Telegram asked us to wait 120s", retry_after_s=120), attempts
    )

    report = await verification.verify_account(PHONE)

    assert report.outcome == "unreachable"
    assert report.retry_after_s == 120
    assert attempts == [1], "re-dialled straight into Telegram's own wait"


async def test_a_flood_wait_is_not_handed_to_a_fresh_exit(fake) -> None:
    """The import's follow-up for *unreachable* is a fresh exit — a different IP, seconds later.
    A flood wait is not the exit's fault, and the new IP would only be a second place."""
    from app.server.worker import _verify_account

    _connects_failing_with(fake, FloodWait("wait", retry_after_s=120), [])

    await _verify_account({"phone": PHONE, "import_id": 1, "retry_unreachable": True})

    with session_scope() as session:
        queued = session.scalars(select(Task.kind).where(Task.kind == "reproxy_and_verify")).all()
    assert queued == []


async def test_a_key_telegram_revoked_at_connect_is_dead_once(fake) -> None:
    attempts: list[int] = []
    _connects_failing_with(
        fake, SessionEnded("AUTH_KEY_DUPLICATED: used from two places"), attempts
    )

    report = await verification.verify_account(PHONE)

    assert report.outcome == "dead"
    assert "AUTH_KEY_DUPLICATED" in report.detail
    assert attempts == [1]


async def test_a_slow_snapshot_does_not_undo_a_proven_alive(
    fake, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`whoami` answered; only the picture after it was slow. The verdict stands, and the session
    is not dialled a second time to prove what it just proved."""
    monkeypatch.setenv("TGSELL_VERIFY_TIMEOUT_S", "1")
    config.reset_settings_cache()

    async def slow(self):
        await asyncio.sleep(5)

    monkeypatch.setattr(FakeAccountSession, "snapshot", slow)
    fake.set_account(PHONE, outcome=VerifyOutcome.ALIVE)

    report = await verification.verify_account(PHONE)

    assert report.outcome == "alive"
    assert _dials(fake) == 1
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account.availability.value == "sellable"
