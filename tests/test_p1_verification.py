"""P1: proving an account signs in.

Every case runs against the in-memory gateway, including the ones that must *not* touch an
account. That is the point of the port — the rules that move inventory can be exercised
exhaustively without dialling Telegram.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from app.server.domain.errors import ConflictError
from app.server.domain.states import Availability, Liveness
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, AuditEvent
from app.server.infra.telegram import VerifyOutcome, set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.services import inventory
from app.server.services.importing import Importer
from app.server.services.verification import stale_candidates, verify_account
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


async def test_verification_also_records_the_face_and_the_chat_counts(imported) -> None:
    """The only moment the account is legitimately open is worth more than one answer.

    An operator deciding what to sell should not have to sign in by hand to find out whose
    face is on a number or whether it has ever been used.
    """
    from app.server.infra.vault import Vault

    imported.set_account(
        PHONE,
        outcome=VerifyOutcome.ALIVE,
        photo=bytes([0xFF, 0xD8, 0xFF]) + b"-not-really-a-jpeg",
        dialogs={
            "private": 4,
            "bots": 2,
            "groups": 1,
            "channels": 3,
            "archived": 0,
            "unread": 5,
            "total": 10,
        },
    )

    await verify_account(PHONE)

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account.has_photo is True
        assert account.photo_at is not None
        assert account.dialogs["total"] == 10
        assert account.dialogs["bots"] == 2
        assert account.dialogs_at is not None
    assert Vault().photo_path(PHONE).read_bytes().startswith(bytes([0xFF, 0xD8, 0xFF]))


async def test_an_account_with_no_photo_is_recorded_as_having_none(imported) -> None:
    """ "No picture" and "nobody has looked" are different facts, and the drawer draws them
    differently. A null `photo_at` is the second one."""
    imported.set_account(PHONE, outcome=VerifyOutcome.ALIVE, photo=None, dialogs={"total": 0})

    await verify_account(PHONE)

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account.has_photo is False
        assert account.photo_at is not None, "we looked; there was nothing to find"


async def test_a_dead_account_is_never_photographed(imported) -> None:
    """The snapshot is taken only from an account that answered. Asking a dead session for
    its dialog list is a second failure to handle for no information."""
    imported.set_account(PHONE, outcome=VerifyOutcome.DEAD)

    await verify_account(PHONE)

    assert ("snapshot", PHONE) not in imported.calls
    with session_scope() as session:
        # **D69**: the row is kept and set aside under Telegram's own verdict. **D41** deleted
        # it, and this asserted that until 2026-09-10 — the counting problem D41 fixed was
        # real, but a deleted row left the number visible only as a filename.
        #
        # Either way, nothing photographed it: the snapshot is taken only from an account that
        # answered, which is what this test is actually about.
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account is not None
        assert account.availability is Availability.QUARANTINED
        assert account.has_photo is False and account.photo_at is None


async def test_a_hung_dial_times_out_as_unreachable_and_never_blocks(imported, monkeypatch) -> None:
    """One account whose exit accepts TCP but never answers must not stall the worker.

    This is the failure that hung a 55-account import: `whoami` had no timeout, so a
    dead-handshake proxy blocked the queue forever — the lease expired with the worker still
    inside the network call, and the remaining accounts never ran. The dial is now bounded by
    `verify_timeout_s`; a hang becomes UNREACHABLE, which never demotes and lets the next
    account run.
    """
    import asyncio

    from app.server.config import get_settings
    from app.server.infra.telegram.fake import FakeAccountSession

    monkeypatch.setenv("TGSELL_VERIFY_TIMEOUT_S", "1")
    from app.server import config as config_module

    config_module.reset_settings_cache()
    assert get_settings().verify_timeout_s == 1

    imported.set_account(PHONE, outcome=VerifyOutcome.ALIVE)

    async def hang(self):
        await asyncio.sleep(10)  # longer than the 1s timeout

    monkeypatch.setattr(FakeAccountSession, "whoami", hang)

    report = await asyncio.wait_for(
        verify_account(PHONE), timeout=5
    )  # the test itself must not hang

    assert report.outcome == VerifyOutcome.UNREACHABLE.value
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        # UNREACHABLE never demotes: the account is left as it was, not marked dead.
        assert account.liveness != Liveness.DEAD


async def test_a_snapshot_that_fails_never_changes_the_verdict(imported, monkeypatch) -> None:
    """A profile photo that will not download must not be able to turn a sellable account
    into an unreachable one."""
    from app.server.services import verification

    imported.set_account(PHONE, outcome=VerifyOutcome.ALIVE, photo=b"jpeg", dialogs={"total": 1})

    def explode(*_args, **_kwargs):
        raise OSError("the disk said no")

    monkeypatch.setattr(verification, "atomic_write_bytes", explode)

    report = await verify_account(PHONE)

    assert report.outcome == "alive"
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account.availability is Availability.SELLABLE
        assert account.has_photo is False
        assert account.dialogs["total"] == 1, "the counts still landed; only the file failed"


async def test_a_proved_sign_in_makes_an_account_sellable(imported) -> None:
    imported.set_account(PHONE, outcome=VerifyOutcome.ALIVE, user_id=555, username="seller")

    report = await verify_account(PHONE)

    assert report.outcome == "alive"
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account.availability is Availability.SELLABLE
        assert account.liveness is Liveness.ALIVE
        assert account.telegram_user_id == 555
        assert account.username == "seller"
        assert account.last_verified_at is not None


async def test_an_unregistered_key_is_dead_and_set_aside(imported) -> None:
    from app.server.domain.states import AccountDisposition, QuarantineReason
    from app.server.infra.models import QuarantineItem

    imported.set_account(PHONE, outcome=VerifyOutcome.DEAD, detail="auth key is not registered")

    report = await verify_account(PHONE)

    assert report.outcome == VerifyOutcome.DEAD.value
    assert report.rejected is True
    with session_scope() as session:
        # **D69**, which reversed half of **D41**. Quarantined still means quarantined — out of
        # every sellable count and every run's pre-flight, so nothing D41 fixed comes back —
        # but it is now a *state on the row* rather than the absence of one, with Telegram's
        # own sentence on it. `Refused` and `Dead` were two screens answering one question.
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account is not None, "a refused number is a number, not two filenames"
        assert account.availability is Availability.QUARANTINED
        assert account.liveness is Liveness.DEAD
        assert account.disposition is AccountDisposition.DEAD
        assert "auth key is not registered" in (account.notes or "")

        # And the pair stays in the vault where the row points at it — nothing is copied into
        # `data/quarantine/` and nothing is moved, so the drawer can still read the session
        # database and tell "the key was revoked" from "this was never a session".
        assert not session.scalars(
            select(QuarantineItem).where(
                QuarantineItem.phone == PHONE,
                QuarantineItem.reason == QuarantineReason.DEAD_SESSION,
            )
        ).all()
        assert Path(account.vault_path).is_dir(), "the files are the evidence and they stay"

        # The reason reaches the trail, not just the verdict — so an operator can tell a dead
        # session (auth key not registered) from a dead phone number.
        event = session.scalar(
            select(AuditEvent).where(AuditEvent.action == "account.verified.dead")
        )
        assert event is not None
        assert event.after["detail"] == "auth key is not registered"
        # And the trail says the row went, keyed by the phone, which outlives the row.
        removal = session.scalar(select(AuditEvent).where(AuditEvent.action == "account.rejected"))
        assert removal is not None
        assert removal.entity_id == PHONE
        assert removal.after["reason"] == QuarantineReason.DEAD_SESSION.value


async def test_a_cloud_password_locks_rather_than_kills(imported) -> None:
    imported.set_account(PHONE, outcome=VerifyOutcome.NEEDS_2FA)

    await verify_account(PHONE)

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account.availability is Availability.LOCKED_2FA
        assert account.liveness is Liveness.ALIVE  # it answers; it is just locked


async def test_unreachable_never_demotes(imported) -> None:
    """R5: a proxy outage would otherwise turn the whole stock dead in one sweep."""
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        inventory.record_verification(
            session,
            account,
            liveness=Liveness.ALIVE,
            availability=Availability.SELLABLE,
            result="alive",
        )

    imported.set_account(PHONE, outcome=VerifyOutcome.UNREACHABLE, detail="proxy refused")
    report = await verify_account(PHONE)

    assert report.outcome == "unreachable"
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account.availability is Availability.SELLABLE  # unchanged
        assert account.liveness is Liveness.ALIVE
        assert account.verify_result == "unreachable"


async def test_a_held_account_stays_held_even_when_alive(imported) -> None:
    """Holding is a decision. The network does not get to overrule it."""
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        inventory.set_availability(session, account, Availability.HELD, reason="keeping")

    imported.set_account(PHONE, outcome=VerifyOutcome.ALIVE)
    await verify_account(PHONE)

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account.availability is Availability.HELD
        assert account.liveness is Liveness.ALIVE


async def test_verification_never_signs_anything_out(imported) -> None:
    """I3: only settlement may reach the one-way door — and P1 has no settlement."""
    imported.set_account(PHONE, outcome=VerifyOutcome.ALIVE)
    await verify_account(PHONE)
    assert imported.logged_out == []


async def test_the_lease_stops_two_clients_on_one_session(imported) -> None:
    """B23: session files are SQLite; two clients corrupt them."""
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        account.lease_owner = "someone-else"
        account.lease_until = utcnow() + timedelta(minutes=5)

    with pytest.raises(ConflictError):
        await verify_account(PHONE, owner="worker")


async def test_the_lease_is_released_afterwards(imported) -> None:
    imported.set_account(PHONE, outcome=VerifyOutcome.ALIVE)
    await verify_account(PHONE)
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account.lease_owner is None
        assert account.lease_until is None


async def test_verification_is_audited(imported) -> None:
    imported.set_account(PHONE, outcome=VerifyOutcome.ALIVE)
    await verify_account(PHONE)
    with session_scope() as session:
        actions = {e.action for e in session.scalars(select(AuditEvent)).all()}
        assert "account.verified.alive" in actions


async def test_stale_candidates_prefers_the_never_checked(imported) -> None:
    with session_scope() as session:
        assert stale_candidates(session) == [PHONE]

    imported.set_account(PHONE, outcome=VerifyOutcome.ALIVE)
    await verify_account(PHONE)

    with session_scope() as session:
        assert stale_candidates(session) == []  # freshly proved, not due again


async def test_a_gateway_explosion_is_unreachable_not_death(imported) -> None:
    class Exploding(FakeGateway):
        async def account_session(self, credential):
            raise RuntimeError("socket blew up")

    exploding = Exploding()
    set_gateway(exploding)
    try:
        report = await verify_account(PHONE)
    finally:
        set_gateway(imported)

    assert report.outcome == "unreachable"
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account.availability is Availability.UNVERIFIED  # untouched
