"""One verify pass under-reports the sellable inventory.

Measured on the operator's own accounts. A pass over 31 left six `unreachable`; three of
those returned a real `dead` on the next pass, and an account that verified `alive` an hour
earlier came back `unreachable` in one run and `alive` on both retries. Telegram sometimes
accepts the connection and never finishes the handshake, while the exit answers in under half
a second — so the hang says nothing about the account, and there was no way for an operator
to tell it apart from a real one by looking.

That costs inventory directly: a good number sits in `unverified` until somebody notices.

Retrying is only safe if the lease outlives the retry, which is the second half of this file.
Two Telethon clients on one `.session` corrupt it (**B23**, **I6**), and the flat 120s lease
was already close to one attempt's worst case before a retry was added to it.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.server.domain.states import Availability, Liveness
from app.server.infra.db import session_scope
from app.server.infra.models import Account
from app.server.infra.telegram import VerifyOutcome, set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.services import verification
from app.server.services.importing import Importer
from app.server.services.verification import verify_account, verify_lease_seconds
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


# --- the retry -----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_transient_hang_does_not_cost_a_sellable_account(imported, monkeypatch) -> None:
    """Unreachable once, alive on the retry — the case measured on the real stock."""
    state = imported.set_account(
        PHONE, outcome=VerifyOutcome.UNREACHABLE, detail="Telegram did not answer"
    )

    calls: list[int] = []
    original = type(state).whoami

    def flaky(self, phone):
        calls.append(1)
        if len(calls) > 1:  # the second attempt finds Telegram awake
            self.outcome = VerifyOutcome.ALIVE
            self.detail = ""
        return original(self, phone)

    monkeypatch.setattr(type(state), "whoami", flaky)

    report = await verify_account(PHONE)

    assert len(calls) == 2, "an unreachable dial must be retried exactly once"
    assert report.outcome == VerifyOutcome.ALIVE.value
    with session_scope() as session:
        account = _account(session)
        assert account.liveness is Liveness.ALIVE
        assert account.availability is Availability.SELLABLE


@pytest.mark.asyncio
async def test_a_genuinely_unreachable_account_is_not_retried_forever(imported) -> None:
    """Bounded. A dead exit must not cost the worker an unbounded number of timeouts."""
    imported.set_account(PHONE, outcome=VerifyOutcome.UNREACHABLE, detail="nothing answered")

    report = await verify_account(PHONE)

    assert report.outcome == VerifyOutcome.UNREACHABLE.value
    attempts = [c for c in imported.calls if c[0] == "whoami" and c[1] == PHONE]
    assert len(attempts) == 1 + verification.UNREACHABLE_RETRIES == 2
    with session_scope() as session:
        # Still never demoted: a network failure is not a fact about the account (R5).
        assert _account(session).availability is Availability.UNVERIFIED


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", [VerifyOutcome.ALIVE, VerifyOutcome.DEAD, VerifyOutcome.BANNED])
async def test_an_answer_from_telegram_is_never_re_asked(imported, outcome) -> None:
    """Every outcome but UNREACHABLE is Telegram's answer. Asking twice only costs a dial."""
    imported.set_account(PHONE, outcome=outcome)

    await verify_account(PHONE)

    attempts = [c for c in imported.calls if c[0] == "whoami" and c[1] == PHONE]
    assert len(attempts) == 1, f"{outcome.value} was re-asked"


# --- the lease that has to cover it --------------------------------------------------


def test_the_lease_outlives_the_work_it_protects(data_dir: Path, monkeypatch):
    """Two clients on one .session corrupt it, so the lease must exceed the whole budget."""
    from app.server.config import get_settings, reset_settings_cache

    monkeypatch.setenv("TGSELL_VERIFY_TIMEOUT_S", "45")
    reset_settings_cache()
    try:
        timeout = get_settings().verify_timeout_s
        worst_case = (
            timeout * verification._STEPS_PER_ATTEMPT * (1 + verification.UNREACHABLE_RETRIES)
        )
        assert verify_lease_seconds() > worst_case, "the lease can expire mid-dial"
    finally:
        reset_settings_cache()


def test_the_lease_follows_the_timeout_instead_of_falling_behind_it(data_dir: Path, monkeypatch):
    """The flat 120s silently stopped covering the work as soon as the timeout was raised."""
    from app.server.config import get_settings, reset_settings_cache

    monkeypatch.setenv("TGSELL_VERIFY_TIMEOUT_S", "150")
    reset_settings_cache()
    try:
        assert get_settings().verify_timeout_s == 150
        assert verify_lease_seconds() > 150 * verification._STEPS_PER_ATTEMPT
        assert verify_lease_seconds() > verification.LEASE_SECONDS
    finally:
        reset_settings_cache()


def test_the_lease_never_shrinks_below_the_old_floor(data_dir: Path, monkeypatch):
    from app.server.config import reset_settings_cache

    monkeypatch.setenv("TGSELL_VERIFY_TIMEOUT_S", "1")
    reset_settings_cache()
    try:
        assert verify_lease_seconds() >= verification.LEASE_SECONDS
    finally:
        reset_settings_cache()
