"""What a run files when Telegram refuses the account, and when a sign-out counts as done.

Two regressions from the session-preservation change (c812f31):

* the run filed an account *banned and dead* whenever ``"ban"`` appeared anywhere in an
  exception's text — including Telegram's *"You're banned from sending messages in
  supergroups/channels"*, a spam limit on a live account — and it read the freeze sentence
  before the code that already filed freezes properly;
* ``log_out`` swallowed every error, so a sign-out that timed out was written up as done and
  the account as sold, with our session still live on the buyer's number.
"""

from __future__ import annotations

import asyncio
import shutil
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from telethon import errors

from app.server.domain.buyer_messages import BuyerEvent, EventKind
from app.server.domain.states import AccountDisposition, Availability, Liveness
from app.server.infra.models import Account, Base, Task
from app.server.infra.telegram.gateway import AccountCredential
from app.server.infra.telegram.telethon_gateway import TelethonAccountSession
from app.server.services import outcomes, selling

PHONE = "1000000001"


@pytest.fixture
def db(monkeypatch):
    temp_dir = tempfile.mkdtemp(prefix="tgsell_dial_refusal_")
    engine = create_engine(
        f"sqlite:///{(Path(temp_dir) / 'test.db').as_posix()}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr("app.server.infra.db._engine", engine)
    monkeypatch.setattr("app.server.infra.db._SessionFactory", factory)
    with factory() as session:
        session.add(
            Account(
                phone=PHONE,
                availability=Availability.SELLABLE,
                liveness=Liveness.ALIVE,
                vault_path=f"accounts/{PHONE}",
            )
        )
        session.commit()
    yield factory
    engine.dispose()
    shutil.rmtree(temp_dir, ignore_errors=True)


def _account(factory) -> Account:
    with factory() as session:
        return session.scalar(select(Account).where(Account.phone == PHONE))


def test_a_spam_limit_mentioning_banned_is_not_a_ban(db):
    exc = errors.UserBannedInChannelError(request=None)
    assert "banned" in str(exc).lower()

    assert selling._file_dial_refusal(PHONE, exc, actor="run") is False
    account = _account(db)
    assert account.availability is Availability.SELLABLE
    assert account.disposition is None
    assert account.liveness is Liveness.ALIVE


@pytest.mark.parametrize(
    ("exc", "disposition"),
    [
        (errors.AuthKeyUnregisteredError(request=None), AccountDisposition.DEAD),
        (errors.SessionRevokedError(request=None), AccountDisposition.DEAD),
        (errors.UserDeactivatedBanError(request=None), AccountDisposition.BANNED),
    ],
)
def test_telegrams_own_401_files_the_account_and_queues_the_confirmation(db, exc, disposition):
    assert selling._file_dial_refusal(PHONE, exc, actor="run") is True

    account = _account(db)
    assert account.availability is Availability.QUARANTINED
    assert account.disposition is disposition
    assert "Telegram answered" in (account.notes or "")
    with db() as session:
        kinds = [task.kind for task in session.scalars(select(Task))]
    assert kinds == ["verify_account"]


def test_telegrams_freeze_files_frozen_not_dead(db):
    exc = errors.FrozenMethodInvalidError(request=None)
    assert selling._file_dial_refusal(PHONE, exc, actor="run") is True

    account = _account(db)
    assert account.availability is Availability.QUARANTINED
    assert account.disposition is AccountDisposition.FROZEN
    assert account.liveness is Liveness.ALIVE


def test_an_account_on_offer_is_never_refused(db):
    with db() as session:
        session.scalar(
            select(Account).where(Account.phone == PHONE)
        ).availability = Availability.OFFERED
        session.commit()

    selling._file_dial_refusal(PHONE, errors.AuthKeyUnregisteredError(request=None), actor="run")
    assert _account(db).availability is Availability.OFFERED


@pytest.mark.parametrize(
    ("detail", "raw", "expected"),
    [
        ("refused as spam", "", outcomes._SPAM),
        ("frozen, no payment", "❄️ +880 Bangladesh number is frozen", outcomes._FROZEN),
        ("frozen, no payment", "abandoned verification; please delete 2FA", outcomes._FROZEN),
        ("the buyer could not verify the number", "This account is BANNED", outcomes._BANNED),
        ("not spam related", "", outcomes._FROZEN),
    ],
)
def test_a_buyer_refusal_is_read_by_words_not_letters(detail, raw, expected):
    event = BuyerEvent(EventKind.REJECTED, PHONE, price_cents=0, detail=detail, raw=raw)
    assert outcomes.outcome_for(event) is expected


class _Client:
    """Just enough of a TelegramClient for `log_out`."""

    def __init__(self, raises: BaseException | None) -> None:
        self.raises = raises
        self.disconnected = False
        self._authorized = True

    async def __call__(self, request):
        if self.raises is not None:
            raise self.raises
        return True

    async def disconnect(self) -> None:
        self.disconnected = True


def _session(client: _Client, tmp_path: Path) -> tuple[TelethonAccountSession, Path]:
    session_file = tmp_path / "account.session"
    session_file.write_bytes(b"session")
    credential = AccountCredential(
        phone=PHONE, session_path=session_file, api_id=1, api_hash="0" * 32
    )
    return TelethonAccountSession(client, credential), session_file


@pytest.fixture
def no_safe_mode(monkeypatch):
    monkeypatch.setattr("app.server.services.safety.active", lambda phone=None: False)


@pytest.mark.parametrize(
    "raises",
    [None, errors.AuthKeyUnregisteredError(request=None), errors.SessionRevokedError(request=None)],
)
def test_a_sign_out_telegram_confirms_returns_and_keeps_the_file(no_safe_mode, tmp_path, raises):
    client = _Client(raises)
    session, session_file = _session(client, tmp_path)
    asyncio.run(session.log_out())
    assert client.disconnected
    assert session_file.read_bytes() == b"session"


@pytest.mark.parametrize(
    "raises",
    [
        ConnectionError("Connection to Telegram failed 5 time(s)"),
        TimeoutError(),
        errors.FloodWaitError(request=None, capture=600),
        errors.FrozenMethodInvalidError(request=None),
    ],
)
def test_a_sign_out_that_did_not_happen_raises(no_safe_mode, tmp_path, raises):
    """`settlement` rolls the archive back and leaves the offer needing attention on a raise;
    returning normally would write the account sold with our session still on it."""
    client = _Client(raises)
    session, session_file = _session(client, tmp_path)
    with pytest.raises(type(raises)):
        asyncio.run(session.log_out())
    assert client.disconnected
    assert session_file.read_bytes() == b"session"
