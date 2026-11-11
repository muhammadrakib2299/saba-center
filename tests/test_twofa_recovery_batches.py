from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.server.api.schemas import TwofaRecoveryBatchPreviewRequest
from app.server.domain.errors import ConflictError
from app.server.domain.states import AccountDisposition, Availability, Liveness, TaskState
from app.server.infra.db import utcnow
from app.server.infra.models import Account, Base, Proxy, Task, TwofaRecoveryBatch
from app.server.services import cloud_password, twofa_recovery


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
        "availability": Availability.LOCKED_2FA,
        "disposition": None,
        "liveness": Liveness.ALIVE,
        "twofa_present": True,
        "twofa_wall": False,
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


def test_preview_is_read_only_and_masks_phones(session: Session) -> None:
    row = _account(session, "15550002001")

    result = twofa_recovery.preview(session, [row.phone], actor="operator")

    assert result["state"] == "preview"
    assert result["eligible_count"] == 1
    assert result["items"][0]["status"] == "eligible"
    assert result["items"][0]["phone_masked"] != row.phone
    assert row.phone not in str(result["items"])
    assert session.scalar(select(Task)) is None
    assert session.scalar(select(TwofaRecoveryBatch)) is not None


def test_preview_blocks_password_wall_ban_and_frozen_rows(session: Session) -> None:
    wall = _account(session, "15550002002", twofa_wall=True)
    banned = _account(
        session,
        "15550002003",
        availability=Availability.QUARANTINED,
        disposition=AccountDisposition.BANNED,
        liveness=Liveness.BANNED,
    )
    frozen = _account(
        session,
        "15550002004",
        availability=Availability.QUARANTINED,
        disposition=AccountDisposition.FROZEN,
    )

    result = twofa_recovery.preview(
        session, [wall.phone, banned.phone, frozen.phone], actor="operator"
    )

    assert result["eligible_count"] == 0
    assert result["blocked_count"] == 3
    assert all(item["status"] == "blocked" for item in result["items"])
    assert session.scalar(select(Task)) is None


def test_confirmation_rechecks_and_skips_account_that_became_frozen(session: Session) -> None:
    row = _account(session, "15550002005")
    preview = twofa_recovery.preview(session, [row.phone], actor="operator")
    row.availability = Availability.QUARANTINED
    row.disposition = AccountDisposition.FROZEN

    result = twofa_recovery.confirm(session, preview["batch_id"], actor="operator")

    assert result["skipped_count"] == 1
    assert result["items"][0]["status"] == "skipped"
    assert session.scalar(select(Task)) is None


def test_confirmation_is_idempotent_and_queues_one_child_task(session: Session) -> None:
    row = _account(session, "15550002006")
    preview = twofa_recovery.preview(session, [row.phone], actor="operator")

    first = twofa_recovery.confirm(session, preview["batch_id"], actor="operator")
    second = twofa_recovery.confirm(session, preview["batch_id"], actor="operator")

    tasks = session.scalars(select(Task).where(Task.kind == "reset_cloud_password")).all()
    assert len(tasks) == 1
    assert first["batch_id"] == second["batch_id"]
    assert first["queued_count"] == second["queued_count"] == 1


def test_batch_progress_tracks_worker_completion(session: Session) -> None:
    row = _account(session, "15550002010")
    preview = twofa_recovery.preview(session, [row.phone], actor="operator")
    queued = twofa_recovery.confirm(session, preview["batch_id"], actor="operator")
    task = session.scalar(select(Task).where(Task.account_id == row.id))
    assert task is not None
    task.state = TaskState.DONE

    progress = twofa_recovery.get_batch(session, queued["batch_id"], actor="operator")

    assert progress["state"] == "completed"
    assert progress["completed_count"] == 1
    assert progress["items"][0]["status"] == "completed"


def test_batch_progress_surfaces_telegram_restriction_for_review(session: Session) -> None:
    row = _account(session, "15550002011")
    preview = twofa_recovery.preview(session, [row.phone], actor="operator")
    queued = twofa_recovery.confirm(session, preview["batch_id"], actor="operator")
    task = session.scalar(select(Task).where(Task.account_id == row.id))
    assert task is not None
    task.state = TaskState.DONE
    row.availability = Availability.QUARANTINED
    row.disposition = AccountDisposition.FROZEN

    progress = twofa_recovery.get_batch(session, queued["batch_id"], actor="operator")

    assert progress["state"] == "review"
    assert progress["restricted_count"] == 1
    assert progress["items"][0]["status"] == "restricted"


def test_existing_reset_timer_is_never_requested_again(session: Session) -> None:
    row = _account(
        session,
        "15550002007",
        availability=Availability.QUARANTINED,
        waiting_kind="twofa_reset",
        waiting_until=utcnow() + timedelta(days=5),
    )

    preview = twofa_recovery.preview(session, [row.phone], actor="operator")
    confirmed = twofa_recovery.confirm(session, preview["batch_id"], actor="operator")

    assert preview["already_active_count"] == 1
    assert confirmed["state"] == "already_active"
    assert confirmed["items"][0]["status"] == "already_active"
    assert session.scalar(select(Task)) is None
    with pytest.raises(ConflictError, match="already waiting"):
        cloud_password.request_reset(session, row.phone, actor="operator")


def test_preview_owner_and_expiry_are_enforced(session: Session) -> None:
    row = _account(session, "15550002008")
    preview = twofa_recovery.preview(session, [row.phone], actor="operator-a")
    batch = session.get(TwofaRecoveryBatch, preview["batch_id"])
    assert batch is not None
    batch.expires_at = utcnow() - timedelta(seconds=1)

    with pytest.raises(ConflictError, match="belongs to another operator"):
        twofa_recovery.get_batch(session, batch.id, actor="operator-b")
    with pytest.raises(ConflictError, match="expired"):
        twofa_recovery.confirm(session, batch.id, actor="operator-a")
    assert session.scalar(select(Task)) is None


def test_request_schema_normalizes_and_rejects_duplicate_numbers() -> None:
    assert TwofaRecoveryBatchPreviewRequest(phones=["+15550002009"]).phones == ["15550002009"]
    with pytest.raises(ValueError, match="Duplicate"):
        TwofaRecoveryBatchPreviewRequest(phones=["+15550002009", "15550002009"])
    with pytest.raises(ValueError, match="5–20 digits"):
        TwofaRecoveryBatchPreviewRequest(phones=["not-a-phone"])
