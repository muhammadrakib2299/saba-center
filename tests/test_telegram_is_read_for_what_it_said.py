"""Telegram's answer to "who am I?" is read for what it says, not collapsed into "dead" (todo.md §2a, §2d).

`whoami` asked Telethon `is_user_authorized()`, and Telethon answers that by catching **every**
`RPCError` from its probe and returning `False`. The app filed `False` as **dead** — *"Telegram holds
no authorisation"* — so a session stopped at the cloud-password step (alive, behind a password), a
banned account, and any other refusal all became the same dead row with the same sentence. On the
operator's machine that sentence was 2,214 of 2,258 notes.

These run the **real** Telethon client — its own `get_me`, its own `is_user_authorized` — with only
the network call replaced by Telegram's scripted answer, so they test Telethon's actual behaviour
and not an imitation of it. Classes are Telegram's: `SESSION_PASSWORD_NEEDED`, `AUTH_KEY_UNREGISTERED`…
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from telethon import TelegramClient, errors, types
from telethon.sessions import StringSession

from app.server.infra.telegram.gateway import VerifyOutcome
from app.server.infra.telegram.telethon_gateway import TelethonAccountSession, TelethonSellerSession


def _client(answer) -> TelegramClient:
    """A real client whose every request gets `answer` — raised if it is an error."""
    client = TelegramClient(StringSession(), 6, "0" * 32)

    async def call(_sender, _request, ordered=False, flood_sleep_threshold=None):
        if isinstance(answer, BaseException):
            raise answer
        return answer

    client._call = call  # what `client(request)` delegates to
    return client


def _account(answer) -> TelethonAccountSession:
    credential = SimpleNamespace(phone="447911000001", session_path=Path("unused.session"))
    return TelethonAccountSession(_client(answer), credential)


ME = types.User(id=8788869583, first_name="Custódio", last_name="Sá", phone="447911000001")

#: Telegram's answer → the verdict, and a word the row's detail must carry so a person can tell
#: one cause from another.
ANSWERS = [
    pytest.param(
        errors.SessionPasswordNeededError(None),
        VerifyOutcome.NEEDS_2FA,
        "password",
        id="password-step",
    ),
    pytest.param(errors.UserDeactivatedBanError(None), VerifyOutcome.BANNED, "banned", id="banned"),
    pytest.param(
        errors.AuthKeyUnregisteredError(None),
        VerifyOutcome.DEAD,
        "AUTH_KEY_UNREGISTERED",
        id="unregistered",
    ),
    pytest.param(
        errors.SessionRevokedError(None), VerifyOutcome.DEAD, "SESSION_REVOKED", id="revoked"
    ),
    pytest.param(
        errors.SessionExpiredError(None), VerifyOutcome.DEAD, "SESSION_EXPIRED", id="expired"
    ),
    pytest.param(
        errors.UserDeactivatedError(None), VerifyOutcome.DEAD, "USER_DEACTIVATED", id="deleted"
    ),
    pytest.param(
        errors.AuthKeyDuplicatedError(None),
        VerifyOutcome.DEAD,
        "AUTH_KEY_DUPLICATED",
        id="duplicated",
    ),
    # Not a verdict on the account: Telegram did not say the session is gone.
    pytest.param(
        errors.AuthKeyPermEmptyError(None),
        VerifyOutcome.UNREACHABLE,
        "AuthKeyPermEmpty",
        id="other-401",
    ),
    pytest.param(
        errors.FloodWaitError(None, capture=30), VerifyOutcome.UNREACHABLE, "30", id="flood-wait"
    ),
    pytest.param(
        errors.ServerError(None, "INTERNAL"),
        VerifyOutcome.UNREACHABLE,
        "INTERNAL",
        id="server-error",
    ),
    pytest.param(
        errors.ApiIdPublishedFloodError(None),
        VerifyOutcome.UNREACHABLE,
        "ApiIdPublishedFlood",
        id="api-id",
    ),
]


@pytest.mark.parametrize(("answer", "outcome", "said"), ANSWERS)
async def test_an_account_is_judged_by_telegrams_own_words(answer, outcome, said) -> None:
    result = await _account(answer).whoami()

    assert result.outcome is outcome, result.detail
    assert said in result.detail


async def test_only_telegrams_own_finality_is_dead() -> None:
    """The rule the table above is an instance of: nothing that is not Telegram saying *this
    session is gone* may file an account dead — that row is the one nothing re-checks."""
    for param in ANSWERS:
        answer, outcome, _ = param.values
        if outcome is VerifyOutcome.DEAD:
            assert isinstance(answer, errors.UnauthorizedError | errors.AuthKeyDuplicatedError)


async def test_a_flood_wait_carries_telegrams_figure() -> None:
    result = await _account(errors.FloodWaitError(None, capture=30)).whoami()

    assert result.retry_after_s == 30


async def test_an_answering_account_is_alive() -> None:
    result = await _account([ME]).whoami()

    assert result.outcome is VerifyOutcome.ALIVE
    assert result.identity is not None and result.identity.user_id == 8788869583


@pytest.mark.parametrize(
    ("answer", "outcome"),
    [
        (errors.SessionPasswordNeededError(None), VerifyOutcome.NEEDS_2FA),
        (errors.UserDeactivatedBanError(None), VerifyOutcome.BANNED),
        (errors.SessionRevokedError(None), VerifyOutcome.DEAD),
        (errors.FloodWaitError(None, capture=30), VerifyOutcome.UNREACHABLE),
        (errors.ServerError(None, "INTERNAL"), VerifyOutcome.UNREACHABLE),
    ],
)
async def test_a_connected_account_is_judged_the_same_way(answer, outcome) -> None:
    """The operator's own accounts' five-minute check had the same collapse (§2d)."""
    result = await TelethonSellerSession(_client(answer)).whoami()

    assert result.outcome is outcome, result.detail


async def test_a_connected_account_at_the_password_step_is_signed_out(data_dir) -> None:
    """The collapse used to sign such an account out as *dead*. Read properly it is the password
    step — and it is still not signed in, so it is still signed out, now saying why."""
    from sqlalchemy import select

    from app.server.infra.db import session_scope
    from app.server.infra.models import SellerAccount
    from app.server.infra.telegram import set_gateway
    from app.server.infra.telegram.fake import FakeGateway
    from app.server.infra.telegram.telethon_gateway import PASSWORD_STEP
    from app.server.services import seller_health

    with session_scope() as session:
        session.add(
            SellerAccount(
                phone="10000000000",
                authorized=True,
                active=True,
                session_path="ignored-by-the-fake.session",
                label="operator",
            )
        )
    fake = FakeGateway()
    fake.set_seller("10000000000", outcome=VerifyOutcome.NEEDS_2FA, detail=PASSWORD_STEP)
    set_gateway(fake)
    try:
        outcome = await seller_health.check_one("10000000000", actor="test")
    finally:
        set_gateway(None)

    with session_scope() as session:
        row = session.scalars(select(SellerAccount)).one()
    assert outcome == "needs_2fa"
    assert row.authorized is False, "an account Telegram will not let in is not connected"
    assert "password" in (row.last_error or "")


# ------------------------------------------------------------------ and what verification does with it

STEP = "447911000021"


@pytest.fixture()
def stepped(data_dir, tmp_path: Path):
    """One imported number whose session Telegram says stopped at the password step."""
    from app.server.infra.telegram import set_gateway
    from app.server.infra.telegram.fake import FakeGateway

    gateway = FakeGateway()
    set_gateway(gateway)
    gateway.set_account(STEP, outcome=VerifyOutcome.NEEDS_2FA)
    yield tmp_path
    set_gateway(None)


def _import_step(folder: Path, **sidecar) -> None:
    from app.server.services.importing import Importer
    from tests.conftest import make_pair

    make_pair(folder, STEP, **sidecar)
    Importer().run(folder)


def _step_row():
    from sqlalchemy import select

    from app.server.infra.db import session_scope
    from app.server.infra.models import Account, Task

    with session_scope() as session:
        row = session.scalar(select(Account).where(Account.phone == STEP))
        resets = session.scalars(select(Task).where(Task.kind == "reset_cloud_password")).all()
        return (
            row.availability.value,
            row.disposition,
            bool(row.twofa_wall),
            row.notes or "",
            len(resets),
        )


async def test_a_session_at_the_password_step_waits_in_2fa_waiting_as_a_wall(stepped) -> None:
    """No password here: 2FA Waiting, not Dead — and a wall, so nothing asks Telegram for a
    reset it can only refuse to a session that was never signed in."""
    from app.server.services import verification

    _import_step(stepped / "delivery")

    report = await verification.verify_account(STEP)

    availability, fate, wall, notes, resets = _step_row()
    assert report.outcome == "needs_2fa"
    assert (availability, fate) == ("locked_2fa", None)
    assert wall is True
    assert resets == 0
    assert "password step" in notes and "No password is held" in notes


async def test_with_the_password_held_it_waits_but_is_no_wall(stepped) -> None:
    from app.server.services import verification

    _import_step(stepped / "delivery", twoFA="pw-held-2026")

    await verification.verify_account(STEP)

    availability, _fate, wall, notes, resets = _step_row()
    assert availability == "locked_2fa"
    assert wall is False, "the password is here: it is not a wall"
    assert resets == 0, "a held password is never reset"
    assert "The password is held" in notes


async def test_a_number_filed_dead_for_the_password_step_comes_back(stepped) -> None:
    """What the collapse filed dead is recovered by a re-verify: Telegram's acceptance of the
    session — at the password step — clears the *dead* fate (D69) and it lands in 2FA Waiting."""
    from sqlalchemy import select

    from app.server.domain.states import AccountDisposition, Availability, Liveness
    from app.server.infra.db import session_scope
    from app.server.infra.models import Account
    from app.server.services import verification

    _import_step(stepped / "delivery")
    with session_scope() as session:
        row = session.scalar(select(Account).where(Account.phone == STEP))
        row.availability = Availability.QUARANTINED
        row.disposition = AccountDisposition.DEAD
        row.liveness = Liveness.DEAD

    await verification.verify_account(STEP)

    availability, fate, _wall, _notes, _resets = _step_row()
    assert (availability, fate) == ("locked_2fa", None)
