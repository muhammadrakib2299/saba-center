from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.server.domain.errors import ConflictError
from app.server.domain.states import AccountDisposition, Availability, Liveness, TaskState
from app.server.infra.db import utcnow
from app.server.infra.models import Account, Base, Proxy, Task
from app.server.services import account_recovery, cloud_password


@pytest.fixture
def session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as db:
        yield db
    engine.dispose()


def _an_exit(session: Session) -> int:
    exit_ = session.scalar(select(Proxy).limit(1))
    if exit_ is None:
        exit_ = Proxy(kind="socks5", host="127.0.0.1", port=1080, health="ok")
        session.add(exit_)
        session.flush()
    return exit_.id


def _account(session: Session, phone: str, **overrides) -> Account:
    values = {
        "phone": phone,
        "vault_path": f"accounts/{phone}",
        "availability": Availability.QUARANTINED,
        "disposition": AccountDisposition.FROZEN,
        "liveness": Liveness.UNKNOWN,
        "api_id": 12345,
        "api_hash_enc": b"encrypted-api-hash",
    }
    values.update(overrides)
    if "proxy_id" not in overrides:
        # Every dial goes through the account's exit, and one with none is refused (review T2).
        values["proxy_id"] = _an_exit(session)
    row = Account(**values)
    session.add(row)
    session.flush()
    return row


def test_frozen_recheck_queues_verification_and_keeps_quarantine(session: Session) -> None:
    row = _account(session, "15550001001")

    task = account_recovery.queue_frozen_recheck(session, row.phone, actor="operator")

    session.flush()
    assert task.kind == "verify_account"
    assert task.account_id == row.id
    assert row.availability is Availability.QUARANTINED
    assert row.disposition is AccountDisposition.FROZEN


def test_frozen_recheck_rejects_non_frozen_rows(session: Session) -> None:
    row = _account(
        session,
        "15550001002",
        availability=Availability.SELLABLE,
        disposition=None,
    )

    with pytest.raises(ConflictError, match="Only an account in Frozen quarantine"):
        account_recovery.queue_frozen_recheck(session, row.phone, actor="operator")

    assert session.scalar(select(Task)) is None


def test_frozen_recheck_refuses_banned_or_undialable_accounts(session: Session) -> None:
    banned = _account(session, "15550001003", liveness=Liveness.BANNED)
    with pytest.raises(ConflictError, match="already marked this account banned"):
        account_recovery.queue_frozen_recheck(session, banned.phone, actor="operator")

    no_credentials = _account(session, "15550001004", api_id=None, api_hash_enc=None)
    with pytest.raises(ConflictError, match="no API credentials"):
        account_recovery.queue_frozen_recheck(session, no_credentials.phone, actor="operator")

    assert session.scalar(select(Task)) is None


def test_frozen_recheck_refuses_active_lease_and_duplicate_verification(session: Session) -> None:
    busy = _account(session, "15550001005")
    busy.lease_owner = "worker-a"
    busy.lease_until = utcnow() + timedelta(minutes=2)
    with pytest.raises(ConflictError, match="currently being used"):
        account_recovery.queue_frozen_recheck(session, busy.phone, actor="operator")

    queued = _account(session, "15550001006")
    session.add(
        Task(
            kind="verify_account",
            payload={"phone": queued.phone},
            state=TaskState.PENDING,
            account_id=queued.id,
        )
    )
    session.flush()
    with pytest.raises(ConflictError, match="already queued or running"):
        account_recovery.queue_frozen_recheck(session, queued.phone, actor="operator")


def test_password_wall_cannot_request_cloud_password_reset(session: Session) -> None:
    row = _account(
        session,
        "15550001007",
        availability=Availability.LOCKED_2FA,
        disposition=None,
        liveness=Liveness.ALIVE,
        twofa_present=True,
        twofa_wall=True,
    )

    with pytest.raises(ConflictError, match="saved at the cloud-password wall"):
        cloud_password.request_reset(session, row.phone, actor="operator")

    assert session.scalar(select(Task)) is None


def test_authorized_2fa_gap_can_still_request_reset(session: Session) -> None:
    row = _account(
        session,
        "15550001008",
        availability=Availability.LOCKED_2FA,
        disposition=None,
        liveness=Liveness.ALIVE,
        twofa_present=True,
        twofa_wall=False,
    )

    task = cloud_password.request_reset(session, row.phone, actor="operator")

    assert task.kind == "reset_cloud_password"
    assert task.account_id == row.id
