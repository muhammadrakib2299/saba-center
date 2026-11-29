"""A live API key is revoked before it can be deleted for good.

*Delete* sat beside every key on the API keys page, live ones too, and removed the row in one
step — while :func:`api_keys.revoke` keeps the row *"because the audit log names what it
did"*. Deleting a live key took a working credential's history with it: every ``key:<name>``
line in the audit log pointed at nothing, and nobody had first seen it refused. Decided with
the owner on 2026-11-23: a live key is revoked first (the next call it makes is refused and
written down); only a revoked or expired key can then be deleted.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.server.domain.errors import ConflictError
from app.server.infra.db import utcnow
from app.server.infra.models import ApiKey, Base
from app.server.services import api_keys


@pytest.fixture
def session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as db:
        yield db
    engine.dispose()


def test_a_live_key_is_not_deleted(session):
    minted = api_keys.mint(session, name="Price checker")

    with pytest.raises(ConflictError, match="Revoke it first"):
        api_keys.delete_key(session, minted.row.id)

    assert session.get(ApiKey, minted.row.id) is not None
    assert api_keys.resolve(session, minted.token) is not None, "and it still works"


def test_a_revoked_key_can_be_deleted(session):
    minted = api_keys.mint(session, name="Old importer")
    api_keys.revoke(session, minted.row.id)

    api_keys.delete_key(session, minted.row.id)

    assert session.get(ApiKey, minted.row.id) is None


def test_an_expired_key_can_be_deleted(session):
    minted = api_keys.mint(session, name="Trial partner", expires_in_days=1)
    minted.row.expires_at = utcnow() - timedelta(minutes=1)
    session.flush()

    api_keys.delete_key(session, minted.row.id)

    assert session.get(ApiKey, minted.row.id) is None


def test_the_page_offers_delete_only_once_a_key_is_off():
    """The page draws *Delete* where the server will take it, and nowhere else."""
    from pathlib import Path

    page = (
        Path(__file__).resolve().parents[1] / "app/web/src/features/settings/ApiKeys.tsx"
    ).read_text(encoding="utf-8")
    assert (
        '{row.state !== "live" && (\n                <IconButton size="sm" tone="danger" label="Delete"'
        in page
    )
