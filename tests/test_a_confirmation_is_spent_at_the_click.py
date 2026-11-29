"""A live run's confirmation is verified, and spent, when the operator clicks — not when the
worker gets round to the run.

The token lives five minutes from the preview. That was measured in `run_offers`, i.e. when
the task was *claimed*, and the balancer deliberately holds `sell_run` back while every
connected account is mid-run: a run confirmed at 10:00 behind run #24 was admitted at 10:12
and died on *"That confirmation has expired"* — `max_attempts = 1`, so no retry, no run row,
no console, one dead task in the bell. Now `POST /sell/runs` spends the token and hands the
run the fingerprint of the confirmed set; the run checks the set it is about to touch against
that fingerprint, however long it queued. The raw token never reaches the queue.
"""

from __future__ import annotations

import shutil
import tempfile
from datetime import timedelta
from pathlib import Path

import pytest
from people import a_person
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.server.api.routes.selling import start_run
from app.server.api.schemas import RunRequest
from app.server.domain.errors import ConflictError
from app.server.domain.states import Transport
from app.server.infra.db import utcnow
from app.server.infra.models import Base, Buyer, Task
from app.server.services import settlement
from app.server.services.selling import confirmed_set_hash
from app.server.services.settlement import (
    SettlementRefused,
    account_set_hash,
    issue_confirm_token,
    verify_confirm_token,
)


@pytest.fixture
def db(monkeypatch):
    temp_dir = tempfile.mkdtemp(prefix="tgsell_confirm_test_")
    db_url = f"sqlite:///{(Path(temp_dir) / 'test.db').as_posix()}"
    engine = create_engine(db_url, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr("app.server.infra.db._engine", engine)
    monkeypatch.setattr("app.server.infra.db._SessionFactory", session_factory)
    yield session_factory
    shutil.rmtree(temp_dir, ignore_errors=True)


def _buyer(session) -> Buyer:
    buyer = Buyer(
        key="tglion",
        display_name="TG-Lion",
        bot_handle="tglion_bot",
        peer_id=7407502440,
        active=True,
        live_runs_enabled=True,
        transport=Transport.BOT_CHAT,
    )
    session.add(buyer)
    session.flush()
    return buyer


def test_the_run_trusts_the_fingerprint_it_was_handed_however_old(db) -> None:
    with db() as session:
        phones = ["5215550000001", "5215550000002"]
        fingerprint = account_set_hash(phones)
        # No token at all — the click already spent it — and the set is the confirmed one.
        assert (
            confirmed_set_hash(
                session, "tglion", phones, confirm_token=None, confirm_set_hash=fingerprint
            )
            == fingerprint
        )
        # The set changed since the click (a number sold meanwhile): refused, not run.
        with pytest.raises(SettlementRefused, match="accounts changed"):
            confirmed_set_hash(
                session, "tglion", phones[:1], confirm_token=None, confirm_set_hash=fingerprint
            )
        # Neither a fingerprint nor a token is no confirmation.
        with pytest.raises(ConflictError):
            confirmed_set_hash(session, "tglion", phones, confirm_token=None, confirm_set_hash=None)


def test_a_stale_token_is_refused_at_the_click_not_in_the_queue(db, monkeypatch) -> None:
    with db() as session:
        _buyer(session)
        six_minutes_ago = utcnow() - timedelta(minutes=6)
        monkeypatch.setattr(settlement, "utcnow", lambda: six_minutes_ago)
        token, _ = issue_confirm_token(session, buyer_key="tglion", phones=[])
        monkeypatch.undo()
        session.commit()

    with db() as session, pytest.raises(SettlementRefused, match="expired"):
        verify_confirm_token(session, token, buyer_key="tglion", phones=[])


def test_the_click_spends_the_token_and_queues_only_the_fingerprint(db) -> None:
    with db() as session:
        _buyer(session)
        # Nothing in inventory, so the eligible set is empty — and that is what is confirmed.
        token, _ = issue_confirm_token(session, buyer_key="tglion", phones=[])
        session.commit()

    request = RunRequest(
        buyer="tglion", phones=["5215550000001"], dry_run=False, confirm_token=token
    )
    with db() as session:
        queued = start_run(request, session=session, principal=a_person())
        session.commit()
    with db() as session:
        task = session.get(Task, queued.id)
        assert task.kind == "sell_run"
        assert task.payload["confirm_set_hash"] == account_set_hash([])
        assert "confirm_token" not in task.payload

    # Pressing again with the same confirmation is not a second run.
    with db() as session:
        session.scalar(select(Task).where(Task.id == queued.id)).state = "done"
        session.commit()
    with db() as session, pytest.raises(SettlementRefused, match="already been used"):
        start_run(request, session=session, principal=a_person())
