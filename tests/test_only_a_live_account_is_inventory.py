"""D41 — inventory holds accounts that can be sold, and nothing else.

The operator's rule, given on 2026-08-31: *we import only those accounts whose session is
alive*. Custody and admission are separate steps. Every readable pair is copied into the
vault unconditionally — files are perishable and a dead exit must never cost one — and then
Telegram is asked. Only its own refusal removes an account; the network's silence never does.

The failure this exists to prevent: 31 of 50 accounts on the operator's laptop were revoked
sessions that every screen still counted as stock.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from app.server.domain.errors import ConflictError
from app.server.domain.states import Availability, Liveness, QuarantineReason
from app.server.infra.db import session_scope
from app.server.infra.models import Account, AuditEvent, QuarantineItem
from app.server.infra.telegram import VerifyOutcome, set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.infra.vault import Vault
from app.server.services import inventory
from app.server.services.importing import Importer
from app.server.services.verification import verify_account
from tests.conftest import make_pair

PHONE = "2385912118"

pytestmark = pytest.mark.asyncio


@pytest.fixture()
def gateway(data_dir: Path):
    fake = FakeGateway()
    set_gateway(fake)
    yield fake
    set_gateway(None)


@pytest.fixture()
def imported(gateway, tmp_path: Path):
    source = tmp_path / "delivery"
    make_pair(source, PHONE)
    Importer().run(source)
    return gateway


def _account(session):
    return session.scalar(select(Account).where(Account.phone == PHONE))


# ------------------------------------------------------------------ admitted


async def test_an_account_that_signs_in_is_admitted(imported) -> None:
    imported.set_account(PHONE, outcome=VerifyOutcome.ALIVE)

    report = await verify_account(PHONE)

    assert report.rejected is False
    with session_scope() as session:
        account = _account(session)
        assert account is not None
        assert account.availability is Availability.SELLABLE
        assert account.liveness is Liveness.ALIVE


async def test_a_cloud_password_is_alive_and_stays(imported) -> None:
    """NEEDS_2FA is a *locked* account, not a dead one. The session works; we simply may
    not hold the password yet. Removing it would throw away a sellable number."""
    imported.set_account(PHONE, outcome=VerifyOutcome.NEEDS_2FA)

    report = await verify_account(PHONE)

    assert report.rejected is False
    with session_scope() as session:
        account = _account(session)
        assert account is not None
        assert account.availability is Availability.LOCKED_2FA
        assert account.liveness is Liveness.ALIVE


# ------------------------------------------------------------------ rejected


async def test_a_refused_session_leaves_inventory_and_keeps_its_files(imported) -> None:
    imported.set_account(PHONE, outcome=VerifyOutcome.DEAD, detail="auth key is not registered")
    vault = Vault()
    assert vault.session_path(PHONE).is_file(), "custody happened before the proof"

    report = await verify_account(PHONE)

    assert report.rejected is True
    assert sorted(report.quarantined) == [f"{PHONE}.json", f"{PHONE}.session"]
    with session_scope() as session:
        assert _account(session) is None, "not inventory"
        held = session.scalars(
            select(QuarantineItem).where(QuarantineItem.reason == QuarantineReason.DEAD_SESSION)
        ).all()
        assert len(held) == 2
        for item in held:
            assert Path(item.stored_path).is_file(), "the evidence is real, not a pointer"
            assert "auth key is not registered" in (item.note or "")
    assert not vault.account_dir(PHONE).exists(), "the live vault holds only live accounts"


async def test_a_ban_is_kept_apart_from_a_revoked_session(imported) -> None:
    """Commercially different: a revoked session may sit on a good number, a ban does not."""
    imported.set_account(PHONE, outcome=VerifyOutcome.BANNED, detail="account is banned")

    await verify_account(PHONE)

    with session_scope() as session:
        held = session.scalars(select(QuarantineItem)).all()
        assert {item.reason for item in held} == {QuarantineReason.BANNED_ACCOUNT}


async def test_the_trail_outlives_the_row(imported) -> None:
    """Audit rows are keyed by the phone, so they survive the account they describe — which
    is the whole record of a number once its row is gone."""
    imported.set_account(PHONE, outcome=VerifyOutcome.DEAD, detail="auth key is not registered")

    await verify_account(PHONE)

    with session_scope() as session:
        actions = {
            event.action
            for event in session.scalars(select(AuditEvent).where(AuditEvent.entity_id == PHONE))
        }
        assert "account.verified.dead" in actions
        assert "account.rejected" in actions


# ------------------------------------------------- what must never be rejected


async def test_the_network_going_quiet_removes_nothing(imported) -> None:
    """The asymmetry that makes this safe. Every exit on the operator's desktop was
    rejecting our credentials on the day this was written; under a rule that removed
    anything not proved alive, one bad password would have emptied the inventory."""
    imported.set_account(PHONE, outcome=VerifyOutcome.UNREACHABLE, detail="exit refused")

    report = await verify_account(PHONE)

    assert report.rejected is False
    with session_scope() as session:
        account = _account(session)
        assert account is not None
        assert account.availability is Availability.UNVERIFIED, "never demoted"
        assert account.verify_result == VerifyOutcome.UNREACHABLE.value
        assert session.scalars(select(QuarantineItem)).all() == []


async def test_an_account_with_a_sale_against_it_is_never_removed(imported) -> None:
    """The ledger's record of what we did with a number outranks Telegram's opinion of the
    session afterwards — and a sold account is signed out on purpose, so it *will* read dead."""
    with session_scope() as session:
        _account(session).availability = Availability.OFFERED

    imported.set_account(PHONE, outcome=VerifyOutcome.DEAD)
    report = await verify_account(PHONE)

    assert report.rejected is False
    with session_scope() as session:
        assert _account(session) is not None


async def test_rejecting_an_in_flight_account_is_refused_outright(imported) -> None:
    """Belt and braces: the door itself refuses, not only the caller that guards it."""
    with session_scope() as session:
        account = _account(session)
        account.availability = Availability.SOLD
        with pytest.raises(ConflictError):
            inventory.reject_account(
                session,
                account,
                reason=QuarantineReason.DEAD_SESSION,
                result="dead",
            )


# ------------------------------------------------------------------ the way back


async def test_re_delivering_the_folder_asks_telegram_again(imported, tmp_path: Path) -> None:
    """Nothing is destroyed, so a number that was re-registered gets another hearing.

    This is why the row is removed rather than tombstoned: a tombstone would answer
    "previously deleted" for ever, and the importer's own duplicate check deliberately
    ignores `deleted_at`.
    """
    imported.set_account(PHONE, outcome=VerifyOutcome.DEAD)
    await verify_account(PHONE)
    with session_scope() as session:
        assert _account(session) is None

    # The registrator hands the number back, and this time it signs in.
    again = tmp_path / "redelivery"
    make_pair(again, PHONE)
    report = Importer().run(again, verify_after=False, check_proxies=False)

    assert (report.imported, report.duplicates_skipped) == (1, 0), "not a duplicate — it left"
    imported.set_account(PHONE, outcome=VerifyOutcome.ALIVE)
    await verify_account(PHONE)
    with session_scope() as session:
        account = _account(session)
        assert account is not None
        assert account.availability is Availability.SELLABLE
