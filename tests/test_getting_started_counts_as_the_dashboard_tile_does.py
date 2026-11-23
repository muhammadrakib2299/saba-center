"""*Getting started* and the Dashboard's tile give one count of what is waiting to be checked.

Seen on the hosted copy on 2026-11-23: the *Let the health scan prove they sign in* step said
"78 waiting to be checked" while the stock tile beside it said "Not yet verified 3" (169 held,
166 set aside). The step counted every account never verified, sold and set-aside ones
included; the tile counts ``availability = unverified`` — stock not yet proved. An account that was
sold, or set aside as dead, is not waiting for anything. One definition now, the tile's.

It is the tile's count, not either scan's selection (``importing.schedule_scan``,
``verification.stale_candidates``): those also weigh the exit, 2FA and staleness.
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.server.domain.states import AccountDisposition, Availability, Liveness
from app.server.infra.db import utcnow
from app.server.infra.models import Account, Base
from app.server.services import onboarding


@pytest.fixture
def session():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as db:
        yield db
    engine.dispose()


def _account(session, phone: str, availability: Availability, **overrides) -> None:
    values = {
        "phone": phone,
        "vault_path": f"accounts/{phone}",
        "availability": availability,
        "liveness": Liveness.UNKNOWN,
        "api_id": 12345,
        "api_hash_enc": b"encrypted-api-hash",
    }
    values.update(overrides)
    session.add(Account(**values))
    session.flush()


def _verify_step(session) -> dict:
    return next(s for s in onboarding.status(session)["steps"] if s["key"] == "verify")


def test_only_accounts_the_scan_will_check_are_waiting(session):
    # Waiting: imported, never checked.
    _account(session, "8801000000001", Availability.UNVERIFIED)
    _account(session, "8801000000002", Availability.UNVERIFIED)
    # Never verified, and not waiting: sold, set aside as dead, quarantined.
    _account(session, "8801000000003", Availability.SOLD)
    _account(
        session,
        "8801000000004",
        Availability.QUARANTINED,
        disposition=AccountDisposition.DEAD,
    )
    _account(session, "8801000000005", Availability.QUARANTINED)
    # Deleted: not held at all.
    _account(session, "8801000000006", Availability.UNVERIFIED, deleted_at=utcnow())
    # Verified and sellable.
    _account(session, "8801000000007", Availability.SELLABLE, last_verified_at=utcnow())

    step = _verify_step(session)

    assert step["pending"] == 2, "the same count as the Dashboard's *Not yet verified* tile"
    assert step["count"] == 1
