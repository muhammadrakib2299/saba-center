"""`alive` proved the session works. The product needs the *number* to work.

An account is sold by handing a buyer the phone number: the buyer types it in, Telegram sends
a login code, and our session reads it out. So the only property that matters is whether that
code will arrive.

`whoami` proved something weaker and easier — `is_user_authorized()` plus a `get_me()` that
returns — and an operator's inventory fills with numbers that read `sellable` while no buyer
can sign in to a single one of them. Telegram hands back the reason on the same call and it
was being discarded: `deleted`, `restricted`, `scam`, `fake`.

This does not yet prove a code *arrives* — only requesting one does that, and that is a real
Telegram sign-in per account against a shared `api_id` (**V5**). What it does is stop the
inventory claiming a number is sellable when Telegram has already said otherwise.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.server.domain.states import AccountDisposition, Availability, Liveness
from app.server.infra.db import session_scope
from app.server.infra.models import Account
from app.server.infra.telegram import Identity, VerifyOutcome, set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.services.importing import Importer
from app.server.services.verification import verify_account
from tests.conftest import make_pair

PHONE = "2385912118"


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


def _account(session) -> Account:
    return session.scalar(session.query(Account).filter_by(phone=PHONE).statement)


# --- the verdict itself --------------------------------------------------------------


def test_a_clean_identity_has_nothing_against_it():
    assert Identity(user_id=1).unsellable_reason == ""


@pytest.mark.parametrize(
    ("flags", "expected"),
    [
        ({"deleted": True}, "deleted"),
        ({"scam": True}, "scam"),
        ({"fake": True}, "fake"),
        ({"restricted": True}, "restricted"),
    ],
)
def test_each_flag_telegram_sets_is_a_reason_not_to_sell(flags, expected):
    reason = Identity(user_id=1, **flags).unsellable_reason
    assert expected in reason.lower(), reason


def test_the_restriction_reason_is_carried_through_verbatim():
    """The operator needs Telegram's own words, not a shrug."""
    identity = Identity(user_id=1, restricted=True, restriction_reason="spam; porn")
    assert "spam; porn" in identity.unsellable_reason


def test_a_restriction_with_no_stated_reason_does_not_trail_punctuation():
    assert Identity(user_id=1, restricted=True).unsellable_reason.endswith("account")


# --- through a real verification -----------------------------------------------------


@pytest.mark.asyncio
async def test_a_restricted_account_is_not_sellable(imported) -> None:
    """The regression that matters: authorised, answers whoami, and cannot complete a sale."""
    imported.set_account(
        PHONE,
        outcome=VerifyOutcome.ALIVE,
        restricted=True,
        restriction_reason="account is limited",
    )

    report = await verify_account(PHONE)

    assert report.outcome == VerifyOutcome.BANNED.value
    assert "limited" in (report.detail or "")
    # Not sellable, and set aside under Telegram's own verdict. **D41** deleted the row here;
    # **D69** keeps it as `quarantined` + `banned`, with the buyer-facing point unchanged — a
    # banned number is outside every sellable count and every run's pre-flight either way.
    assert report.rejected is True
    with session_scope() as session:
        account = _account(session)
        assert account is not None
        assert account.availability is Availability.QUARANTINED
        assert account.disposition is AccountDisposition.BANNED


@pytest.mark.asyncio
async def test_a_deleted_account_is_not_sellable(imported) -> None:
    imported.set_account(PHONE, outcome=VerifyOutcome.ALIVE, deleted=True)
    report = await verify_account(PHONE)
    assert report.outcome == VerifyOutcome.BANNED.value
    assert report.rejected is True
    with session_scope() as session:
        account = _account(session)
        assert account is not None, "kept and set aside since **D69**, not deleted"
        assert account.availability is Availability.QUARANTINED


@pytest.mark.asyncio
async def test_a_scam_flagged_account_is_not_sellable(imported) -> None:
    imported.set_account(PHONE, outcome=VerifyOutcome.ALIVE, scam=True)
    report = await verify_account(PHONE)
    assert report.outcome == VerifyOutcome.BANNED.value


@pytest.mark.asyncio
async def test_an_unflagged_account_is_still_sellable(imported) -> None:
    """The control. If this fails the change has simply condemned the whole inventory."""
    imported.set_account(PHONE, outcome=VerifyOutcome.ALIVE)

    report = await verify_account(PHONE)

    assert report.outcome == VerifyOutcome.ALIVE.value
    with session_scope() as session:
        account = _account(session)
        assert account.liveness is Liveness.ALIVE
        assert account.availability is Availability.SELLABLE


@pytest.mark.asyncio
async def test_the_reason_reaches_the_audit_trail(imported) -> None:
    """ "Why is this number not sellable" must be answerable months later."""
    from app.server.infra.models import AuditEvent

    imported.set_account(
        PHONE, outcome=VerifyOutcome.ALIVE, restricted=True, restriction_reason="spam"
    )
    await verify_account(PHONE)

    with session_scope() as session:
        events = list(
            session.scalars(
                session.query(AuditEvent).filter(AuditEvent.entity_id == PHONE).statement
            )
        )
        detail = " ".join(str(e.after) for e in events)
        assert "spam" in detail, detail
