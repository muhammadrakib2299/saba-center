"""D41 — inventory holds accounts that can be sold, and nothing else. **D69** — it still holds
the ones that cannot, where they can be seen.

The operator's rule, given on 2026-08-31: *we import only those accounts whose session is
alive*. Custody and admission are separate steps. Every readable pair is copied into the
vault unconditionally — files are perishable and a dead exit must never cost one — and then
Telegram is asked. Only its own refusal takes an account out of stock; the network's silence
never does.

The failure this exists to prevent: 31 of 50 accounts on the operator's laptop were revoked
sessions that every screen still counted as stock.

**What D69 changed, on 2026-09-10.** A refusal used to *delete* the row. It now sets the account
aside — `quarantined` with `disposition = dead` (or `banned`) and Telegram's own sentence in the
note — which is exactly what an operator setting a number aside by hand produces. Nothing D41
fixed comes back: `quarantined` is outside every sellable count and every run's pre-flight. What
goes away is the *second screen* the deleted row forced into existence, listing the same numbers
as filenames because they had no row to be a column of.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from app.server.domain.errors import ConflictError
from app.server.domain.states import (
    AccountDisposition,
    Availability,
    Liveness,
    QuarantineReason,
)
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


async def test_a_refused_session_is_set_aside_with_telegrams_own_words(imported) -> None:
    """**D69.** It stops being stock, and stays a number the operator can open and read."""
    imported.set_account(PHONE, outcome=VerifyOutcome.DEAD, detail="auth key is not registered")
    vault = Vault()
    assert vault.session_path(PHONE).is_file(), "custody happened before the proof"

    report = await verify_account(PHONE)

    assert report.rejected is True
    assert report.disposition == AccountDisposition.DEAD.value
    with session_scope() as session:
        account = _account(session)
        assert account is not None, "the row stays — this is what D69 changed"
        assert account.availability is Availability.QUARANTINED, "and it is not stock"
        assert account.disposition is AccountDisposition.DEAD
        assert account.liveness is Liveness.DEAD
        # The sentence the operator reads on the row, and in the Dead tab.
        assert "Telegram answered dead" in (account.notes or "")
        assert "auth key is not registered" in (account.notes or "")
        # Nothing copied, nothing moved: the pair is where the row says it is.
        assert session.scalars(select(QuarantineItem)).all() == []
    assert vault.session_path(PHONE).is_file(), "the pair stays in the vault"
    assert vault.sidecar_path(PHONE).is_file()


async def test_a_ban_is_kept_apart_from_a_revoked_session(imported) -> None:
    """Commercially different: a revoked session may sit on a good number, a ban does not —
    so they are two fates, and the Inventory page has a tab for each."""
    imported.set_account(PHONE, outcome=VerifyOutcome.BANNED, detail="account is banned")

    report = await verify_account(PHONE)

    assert report.disposition == AccountDisposition.BANNED.value
    with session_scope() as session:
        account = _account(session)
        assert account is not None
        assert account.disposition is AccountDisposition.BANNED
        assert account.liveness is Liveness.BANNED


async def test_the_trail_names_the_refusal(imported) -> None:
    """Both rows: what Telegram said, and what was done about it. Keyed by the phone, as they
    were when the row did not survive — a trail that outlives its subject is worth keeping
    even now that the subject stays."""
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
            inventory.refuse_account(
                session,
                account,
                reason=QuarantineReason.DEAD_SESSION,
                result="dead",
            )


# ------------------------------------------------------------------ the way back


async def test_a_re_registered_number_gets_another_hearing(imported, tmp_path: Path) -> None:
    """Nothing is destroyed, so a refusal is never the last word on a number.

    Two ways back, and the history matters because this assertion has now been both. Before
    **D69** the row was deleted on refusal, so a re-delivery imported from scratch. D69 kept
    the row, which made a re-delivery a **duplicate** (**B1**) and left *Verify now* on the
    Dead tab as the only way back.

    **§273 added the second way back.** A supplier who re-registers a dead number delivers a
    *genuinely new* session pair for it, and skipping that as "already held" threw away the
    only thing that could revive the row — so a delivery for a row whose fate is `dead` is
    now **re-imported**, not skipped. The fresh pair replaces the dead one and the verdict
    is reset. On this installation that is what makes 1,145 dead rows re-importable.

    So the count flipped back: ``imported=1, duplicates_skipped=0``. The assertion below was
    left on D69's numbers by §273 and was the one failing test in the suite — the product was
    right and the test was a fortnight out of date.
    """
    imported.set_account(PHONE, outcome=VerifyOutcome.DEAD)
    await verify_account(PHONE)

    again = tmp_path / "redelivery"
    make_pair(again, PHONE)
    report = Importer().run(again, verify_after=False, check_proxies=False)
    assert (report.imported, report.duplicates_skipped) == (1, 0), (
        "a dead row takes the fresh pair (§273), rather than refusing it as already held"
    )

    # Re-registered, and asked again from its own row.
    imported.set_account(PHONE, outcome=VerifyOutcome.ALIVE)
    await verify_account(PHONE)
    with session_scope() as session:
        account = _account(session)
        assert account is not None
        assert account.availability is Availability.SELLABLE
        assert account.disposition is None, "a fate does not outlive the fact that ended it"
