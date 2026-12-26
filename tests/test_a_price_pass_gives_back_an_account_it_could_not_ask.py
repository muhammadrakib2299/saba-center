# ruff: noqa: F811 — see the import of `env` below
"""A price pass that could not ask an account who it is gives the account back (**D74**).

``sync_all`` opens each connected account in turn and asks who it is. An answer that was not
*alive* closed the account; a question that failed (the line broke) went on to the next one and
left it open. Its lock stayed taken, so every later pass, run and check read *in use* until the
app was started again (``bugs.md``, 2026-12-23).
"""

from __future__ import annotations

import pytest
from test_a_dead_read_is_written_on_the_row import PHONE, _connect
from test_run_offers_end_to_end import env  # noqa: F401 — the in-memory Telegram and a database

from app.server.infra.telegram.gateway import TelegramError
from app.server.services import price_sync, sellers


@pytest.fixture
def closed(env, monkeypatch) -> list[str]:
    """Every account given back, in order; *who are you* fails on each."""
    _connect(env)
    given_back: list[str] = []
    close = sellers._LockedSellerSession.close

    async def noting(self) -> None:
        given_back.append(self._phone)
        await close(self)

    async def broken(self):
        raise TelegramError("the line broke")

    monkeypatch.setattr(sellers._LockedSellerSession, "close", noting)
    monkeypatch.setattr(sellers._LockedSellerSession, "whoami", broken)
    return given_back


async def test_the_account_can_be_opened_again(env, closed) -> None:
    report = await price_sync.sync_all()

    assert any("the line broke" in error for error in report.errors)
    assert closed == [PHONE]
    again = await sellers.open_seller(PHONE)  # raised SellerBusyError: in use, by nobody
    await again.close()


async def test_the_account_that_answers_is_given_back_once_when_the_pass_is_over(
    env, monkeypatch
) -> None:
    _connect(env)
    given_back: list[str] = []
    close = sellers._LockedSellerSession.close

    async def noting(self) -> None:
        given_back.append(self._phone)
        await close(self)

    monkeypatch.setattr(sellers._LockedSellerSession, "close", noting)

    report = await price_sync.sync_all()

    assert report.errors == [], "the premise: the account answered, and the pass used it"
    assert given_back == [PHONE]


async def test_a_close_that_fails_too_is_not_the_passs_answer(env, closed, monkeypatch) -> None:
    close = sellers._LockedSellerSession.close

    async def broken_twice(self) -> None:
        # The real one gives the account back and then fails (its `finally`). Without that, the
        # account stayed in use for every test after this one in the same process.
        await close(self)
        raise OSError("already gone")

    monkeypatch.setattr(sellers._LockedSellerSession, "close", broken_twice)

    report = await price_sync.sync_all()

    assert any("the line broke" in error for error in report.errors)
    assert not any("already gone" in error for error in report.errors)
    assert not sellers._seller_lock(PHONE).locked()
