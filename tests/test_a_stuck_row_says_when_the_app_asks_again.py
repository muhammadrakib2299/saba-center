"""A stuck account's row says when the app asks Telegram about it again, by itself.

**D175** made the fixing of stuck accounts the app's own work, and the operator's standing brief
(`docs/TODO.md`, 2026-09-15) asks that *every automated behaviour* have *an obvious UI state*.
Inventory printed one word for these rows — *unreachable* — whether the ladder was about to try
again in ten minutes, had given up after its fourteen days, or was switched off altogether. The
word that sends a person to *Try a fresh exit* was on every row the app was already mending.

The row now carries ``retry_at``: the moment the account's wait on the ladder is up, read from
the same columns and the same rules the hourly pass reads (``unreachable.due``), so the screen
and the pass cannot describe different accounts.

* in a streak, the switch on → the last try plus the ladder's wait for that many misses;
* a wait Telegram named that ends later → Telegram's time, as the pass obeys it (review T3);
* ``None`` when the app will **not** ask by itself: the switch is off, the fourteen days are
  over, the account is not in a streak, or it is not the ladder's to dial (sold, offered, set
  aside under a fate a retry cannot overturn, a row with no credentials).
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.server.domain.states import AccountDisposition, Availability, Liveness
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account
from app.server.main import create_app
from app.server.services import app_settings, unreachable

LOCAL = {"host": "127.0.0.1:8765"}
STUCK = "526862462272"
SWITCH = "retry_unreachable_accounts"


@pytest.fixture(autouse=True)
def _schema():
    from app.server.schema import ensure_schema

    ensure_schema()


@pytest.fixture
def client():
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


def _reader() -> dict[str, str]:
    from app.server.services import api_keys

    with session_scope() as session:
        token = api_keys.mint(session, name="reader", scopes=[]).token
    return {**LOCAL, "x-api-key": token}


def _set(key: str, value: object) -> None:
    with session_scope() as session:
        app_settings.set_value(session, key, value)


def _stuck(
    *,
    misses: int = 1,
    last: timedelta = timedelta(minutes=10),
    since: timedelta | None = None,
    **columns,
) -> datetime:
    """One account in a streak: ``misses`` dials that never reached Telegram's answer, the last
    of them ``last`` ago. Returns the moment of that last try."""
    now = utcnow()
    with session_scope() as session:
        account = Account(
            phone=STUCK,
            country_iso="mx",
            availability=Availability.UNVERIFIED,
            liveness=Liveness.UNKNOWN,
            vault_path=f"/vault/accounts/{STUCK}",
            api_id=12345,
            api_hash_enc=b"sealed",
            verify_result="unreachable",
            unreachable_since=now - (since if since is not None else last),
            unreachable_attempts=misses,
            unreachable_last_at=now - last,
        )
        for name, value in columns.items():
            setattr(account, name, value)
        session.add(account)
    return now - last


def _next_try() -> datetime | None:
    with session_scope() as session:
        account = session.query(Account).filter(Account.phone == STUCK).one()
        return unreachable.next_try_at(account)


def _close(a: datetime | None, b: datetime) -> bool:
    return a is not None and abs((a - b).total_seconds()) < 2


# ------------------------------------------------------------------ the ladder's own clock


@pytest.mark.parametrize(
    ("misses", "wait"),
    [
        (1, timedelta(hours=1)),
        (2, timedelta(hours=3)),
        (3, timedelta(hours=6)),
        (4, timedelta(hours=12)),
        (5, timedelta(hours=24)),
        (9, timedelta(hours=24)),
    ],
)
def test_the_next_try_is_the_last_one_plus_the_ladders_wait(misses, wait) -> None:
    last = _stuck(misses=misses)

    assert _close(_next_try(), last + wait), (_next_try(), last + wait)
    assert wait == unreachable.wait_after(misses), "the screen and the pass count differently"


def test_a_row_whose_wait_is_up_is_one_the_pass_takes_next() -> None:
    """The same account in both: what the row calls due, ``unreachable.due`` returns."""
    last = _stuck(misses=1, last=timedelta(hours=2))

    assert _close(_next_try(), last + timedelta(hours=1))
    with session_scope() as session:
        assert [account.phone for account in unreachable.due(session)] == [STUCK]


def test_telegrams_own_wait_outranks_the_ladders() -> None:
    """Review T3: the pass does not ask inside a wait Telegram named, so the row does not
    promise it will."""
    until = utcnow() + timedelta(hours=5)
    _stuck(misses=1, flood_until=until)

    assert _close(_next_try(), until)


# ------------------------------------------------------------------ when the app will not ask


def test_switched_off_the_row_promises_nothing() -> None:
    _stuck()
    _set(SWITCH, False)

    assert _next_try() is None


def test_after_fourteen_days_the_ladder_has_stopped() -> None:
    _stuck(misses=12, since=unreachable.GIVE_UP_AFTER + timedelta(hours=1))

    assert _next_try() is None
    with session_scope() as session:
        assert unreachable.due(session) == []


def test_an_account_that_is_not_in_a_streak_has_no_next_try() -> None:
    _stuck(unreachable_since=None, unreachable_attempts=0, unreachable_last_at=None)

    assert _next_try() is None


@pytest.mark.parametrize(
    "columns",
    [
        {"availability": Availability.SOLD},
        {"availability": Availability.OFFERED},
        {"availability": Availability.QUARANTINED, "disposition": AccountDisposition.FROZEN},
        {"availability": Availability.LOCKED_2FA},
        {"api_id": None},
    ],
    ids=["sold", "offered", "frozen", "locked-2fa", "no-credentials"],
)
def test_what_the_ladder_does_not_dial_has_no_next_try(columns) -> None:
    _stuck(**columns)

    assert _next_try() is None
    with session_scope() as session:
        assert unreachable.due(session) == [], "the row and the pass disagree"


def test_a_hand_dead_account_is_still_asked_about() -> None:
    """D69: a late *alive* clears a hand-dead fate, so the ladder keeps asking inside its
    fourteen days — and the row says so."""
    last = _stuck(availability=Availability.QUARANTINED, disposition=AccountDisposition.DEAD)

    assert _close(_next_try(), last + timedelta(hours=1))


# ------------------------------------------------------------------ on the row the screen reads


def test_the_inventory_row_carries_it(client) -> None:
    last = _stuck(misses=2)

    (row,) = client.get("/api/v1/accounts", headers=_reader()).json()["items"]

    assert row["verify_result"] == "unreachable"
    assert "retry_at" in row, "the list does not say when the app asks again"
    sent = datetime.fromisoformat(row["retry_at"].replace("Z", "+00:00"))
    assert _close(sent, last + timedelta(hours=3)), (row["retry_at"], last)


def test_the_row_says_nothing_when_the_switch_is_off(client) -> None:
    _stuck()
    _set(SWITCH, False)

    (row,) = client.get("/api/v1/accounts", headers=_reader()).json()["items"]

    assert row["retry_at"] is None
