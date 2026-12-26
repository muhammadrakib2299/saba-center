# ruff: noqa: F811 — see the import of `env` below
"""A live read that finds a connected account's session gone says so on the row.

Only the fifteen-minute health sweep used to de-authorise a connected account. Until it ran,
every chat read, dialog read and export answered *no longer authorised — connect it again*
while the row still said ``authorized``, so the reconnect that error pointed at was refused
with *already connected*: a dead end, with the card reading "connected" throughout. A network
failure is a different answer and changes nothing.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from test_run_offers_end_to_end import env  # noqa: F401 — the in-memory Telegram and a database

from app.server.domain.errors import ConflictError
from app.server.domain.states import SellerRole
from app.server.infra.models import SellerAccount
from app.server.infra.telegram import VerifyOutcome
from app.server.services import sellers

PHONE = "8801700000001"


@pytest.fixture(autouse=True)
def _no_pending_logins():
    """The pending-login registry is process-wide; this file leaves it as it found it."""
    sellers._pending.clear()
    yield
    sellers._pending.clear()


def _connect(env) -> None:
    with env["sf"]() as session:
        session.add(
            SellerAccount(
                phone=PHONE, label="ours", authorized=True, active=True, role=SellerRole.BOTH
            )
        )
        session.commit()
    (env["settings"].vault_dir / "sellers" / f"{PHONE}.session").write_bytes(b"seller")
    env["gw"].set_seller(PHONE, authorized=True)


def _row(env) -> SellerAccount:
    with env["sf"]() as session:
        return session.scalar(select(SellerAccount).where(SellerAccount.phone == PHONE))


async def test_a_dead_session_is_written_down_and_the_reconnect_is_not_refused(env) -> None:
    _connect(env)
    env["gw"].sellers[PHONE].outcome = VerifyOutcome.DEAD

    with pytest.raises(ConflictError):
        await sellers.list_dialogs(PHONE)

    row = _row(env)
    assert row.authorized is False
    assert "reconnect" in (row.last_error or "").lower()

    # What the error told the operator to do now works: a fresh sign-in is asked for a code
    # rather than refused as "already connected".
    env["gw"].sellers[PHONE].outcome = VerifyOutcome.ALIVE
    env["gw"].sellers[PHONE].authorized = False
    answer = await sellers.start_login(PHONE)
    assert answer["status"] == "code_sent"


async def test_a_network_failure_changes_nothing(env) -> None:
    _connect(env)
    env["gw"].sellers[PHONE].outcome = VerifyOutcome.UNREACHABLE
    env["gw"].sellers[PHONE].detail = "proxy refused"

    with pytest.raises(sellers.TelegramUnreachable) as refused:
        await sellers.list_dialogs(PHONE)

    assert refused.value.http_status == 503
    assert "proxy refused" in str(refused.value)
    assert _row(env).authorized is True


async def test_a_banned_account_is_told_so_and_not_to_reconnect(env) -> None:
    """Every end but a password was written *Signed out: reconnect this account*, and a banned
    account cannot be reconnected."""
    _connect(env)
    env["gw"].sellers[PHONE].outcome = VerifyOutcome.BANNED

    with pytest.raises(ConflictError):
        await sellers.list_dialogs(PHONE)

    row = _row(env)
    assert row.authorized is False
    assert "banned" in (row.last_error or "").lower()
    assert "reconnect" not in (row.last_error or "").lower()
