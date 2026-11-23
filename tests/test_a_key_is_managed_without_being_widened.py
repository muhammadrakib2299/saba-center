"""API keys: full management without ever widening a key (D213, 2026-11-24).

The owner asked for the API keys page to have *full management* (todo.md, 2026-11-23). What a
key is, is fixed by who holds its secret: somebody else's configuration file. So a live key can
be renamed, have permissions taken off it, and have its end brought closer -- never more
permissions and never more time, which would be handed to whoever holds that file. More is a
new key: *Rotate* gives the same key a new secret (same name, permissions and length of life)
and stops the old one now or after a grace of up to a day.

Also here: the live-key limit counts keys that work, not keys that have expired.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.server.domain.errors import ConflictError, NotFoundError, ValidationError
from app.server.infra.db import utcnow
from app.server.infra.models import ApiKey, AuditEvent, Base
from app.server.services import api_keys


@pytest.fixture
def session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as db:
        yield db
    engine.dispose()


def _actions(session) -> list[str]:
    return [row.action for row in session.query(AuditEvent).order_by(AuditEvent.id)]


# ------------------------------------------------------------------------------- update


def test_a_live_key_is_renamed_and_narrowed(session):
    minted = api_keys.mint(session, name="Partner", scopes=["imports.run", "prices.read"])

    row = api_keys.update(session, minted.row.id, name="Partner (Dhaka)", scopes=["prices.read"])

    assert row.name == "Partner (Dhaka)"
    assert row.scopes == ["prices.read"]
    assert api_keys.resolve(session, minted.token) is not None, "the same secret still works"
    assert _actions(session)[-1] == "apikey.updated"


def test_a_key_is_never_given_a_permission_it_was_not_minted_with(session):
    minted = api_keys.mint(session, name="Prices", scopes=["prices.read"])

    with pytest.raises(ValidationError, match="more than it was minted with"):
        api_keys.update(session, minted.row.id, scopes=["prices.read", "imports.run"])

    assert session.get(ApiKey, minted.row.id).scopes == ["prices.read"]


def test_an_end_is_brought_closer_never_moved_later(session):
    minted = api_keys.mint(session, name="Trial", expires_in_days=30)
    first_end = minted.row.expires_at

    with pytest.raises(ValidationError, match="never moved later"):
        api_keys.update(session, minted.row.id, expires_in_days=60)
    row = api_keys.update(session, minted.row.id, expires_in_days=7)

    assert row.expires_at < first_end


def test_a_key_that_never_expired_can_be_given_an_end(session):
    minted = api_keys.mint(session, name="Feed")

    row = api_keys.update(session, minted.row.id, expires_in_days=10)

    assert row.expires_at is not None


def test_nothing_changed_writes_nothing(session):
    minted = api_keys.mint(session, name="Feed", scopes=["prices.read"])
    written = len(_actions(session))

    api_keys.update(session, minted.row.id, name="Feed", scopes=["prices.read"])

    assert len(_actions(session)) == written


@pytest.mark.parametrize("off", ["revoked", "expired"])
def test_a_key_that_is_off_is_not_changed(session, off):
    minted = api_keys.mint(session, name="Old", expires_in_days=5)
    if off == "revoked":
        api_keys.revoke(session, minted.row.id)
    else:
        minted.row.expires_at = utcnow() - timedelta(minutes=1)
        session.flush()

    with pytest.raises(ConflictError, match=off):
        api_keys.update(session, minted.row.id, name="New name")
    with pytest.raises(ConflictError):
        api_keys.rotate(session, minted.row.id)


def test_an_unknown_key_is_not_found(session):
    with pytest.raises(NotFoundError):
        api_keys.update(session, 999, name="x")
    with pytest.raises(NotFoundError):
        api_keys.rotate(session, 999)


# ------------------------------------------------------------------------------- rotate


def test_rotating_revokes_the_old_key_and_keeps_what_it_was(session):
    minted = api_keys.mint(session, name="Importer", scopes=["imports.run"], expires_in_days=90)

    successor = api_keys.rotate(session, minted.row.id)

    assert api_keys.resolve(session, minted.token) is None, "the old secret stops at once"
    assert api_keys.resolve(session, successor.token) is not None
    assert successor.row.name == "Importer"
    assert successor.row.scopes == ["imports.run"]
    life = successor.row.expires_at - successor.row.created_at
    assert timedelta(days=89) < life <= timedelta(days=90, minutes=1)
    assert api_keys.state_of(session.get(ApiKey, minted.row.id)) == "revoked"
    assert "apikey.rotated" in _actions(session)


def test_a_key_that_never_expired_rotates_to_one_that_never_does(session):
    minted = api_keys.mint(session, name="Feed")

    successor = api_keys.rotate(session, minted.row.id)

    assert successor.row.expires_at is None


def test_a_grace_lets_the_old_key_work_until_it_ends(session):
    minted = api_keys.mint(session, name="Importer", expires_in_days=90)

    successor = api_keys.rotate(session, minted.row.id, grace_minutes=60)

    old = session.get(ApiKey, minted.row.id)
    assert old.revoked_at is None
    assert old.expires_at <= utcnow() + timedelta(minutes=60)
    assert api_keys.resolve(session, minted.token) is not None, "still works in the grace"
    assert api_keys.resolve(session, successor.token) is not None
    old.expires_at = utcnow() - timedelta(seconds=1)
    session.flush()
    assert api_keys.resolve(session, minted.token) is None, "and stops by itself after it"


def test_a_grace_never_lengthens_an_old_key(session):
    minted = api_keys.mint(session, name="Short", expires_in_days=1)
    minted.row.expires_at = utcnow() + timedelta(minutes=10)
    session.flush()
    end = minted.row.expires_at

    api_keys.rotate(session, minted.row.id, grace_minutes=600)

    assert session.get(ApiKey, minted.row.id).expires_at == end


@pytest.mark.parametrize("grace", [-1, 1441])
def test_a_grace_is_at_most_a_day(session, grace):
    minted = api_keys.mint(session, name="Importer")
    with pytest.raises(ValidationError, match="grace"):
        api_keys.rotate(session, minted.row.id, grace_minutes=grace)


def test_rotating_at_the_limit_is_allowed(session, monkeypatch):
    monkeypatch.setattr(api_keys, "MAX_KEYS", 2)
    first = api_keys.mint(session, name="One")
    api_keys.mint(session, name="Two")

    with pytest.raises(ValidationError, match="the limit"):
        api_keys.mint(session, name="Three")
    api_keys.rotate(session, first.row.id, grace_minutes=30)


# ------------------------------------------------------------------------------- the limit


def test_expired_keys_do_not_count_against_the_limit(session, monkeypatch):
    monkeypatch.setattr(api_keys, "MAX_KEYS", 1)
    old = api_keys.mint(session, name="Old", expires_in_days=1)
    old.row.expires_at = utcnow() - timedelta(minutes=1)
    session.flush()

    assert api_keys.live_count(session) == 0
    api_keys.mint(session, name="New")


# ------------------------------------------------------------------------------- the routes


def test_the_routes_are_a_persons_not_a_keys():
    """Rotating and editing are gated as minting is: a key cannot give itself a new secret."""
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "app/server/api/routes/api_keys.py").read_text(
        encoding="utf-8"
    )
    for route in ('@router.patch("/{key_id}"', '@router.post("/{key_id}/rotate"'):
        block = source.split(route, 1)[1].split("@router.", 1)[0]
        assert "require_claimed" in block, route
        assert 'require_permission("settings.manage")' in block, route
