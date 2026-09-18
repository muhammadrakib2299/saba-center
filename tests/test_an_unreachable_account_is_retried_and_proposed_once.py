"""An account Telegram cannot be reached for is retried by the app, and proposed to a person once.

The manual-work audit's item 3 (§255), the largest item that needed no decision first. Measured
on the operator's other machine over eleven days: **482** verifications ended *unreachable*,
**96** accounts sat at *unknown* liveness, and **240 unverified accounts were marked dead by
hand** ahead of any verdict — 126 of which Telegram later refused (so the call was right) and 98
of which were still unreachable when the audit ran. On this machine, all **86** accounts stuck at
*unknown* are the same shape: marked dead by hand, never answered by Telegram, every one with
credentials and an exit.

*Unreachable* is a fact about the network, not the account (**D41**), so retrying it belongs to
the app. The verdict *dead* does not — an unreachable account may be alive — so the app's part
ends in **one** proposal, carrying the evidence, where there used to be a click per account:

* **A streak.** The first dial that does not reach Telegram starts it; every later one counts;
  any answer at all — alive, dead, banned, a password — ends it. Three columns on the account,
  because a streak is a fact with more than one writer (**D86**).
* **A ladder.** The hourly ``unreachable_sweep`` gives each account in a streak a fresh exit
  and a re-verify — at 1h, 3h, 6h, 12h and then daily after each miss — for fourteen days.
  A fresh exit that finds no working exit at all is the *network's* failure: the ladder backs
  off, and the account is not charged an attempt.
* **One proposal.** An account still in the pool after seven days and at least three real
  attempts is proposed: *these N have not reached Telegram for a week through fresh exits —
  mark them dead?* One decision, with the evidence, in the bell and on Inventory.

An account already marked dead by hand is retried as well, inside the same fourteen days: a late
*alive* already clears a hand-dead fate and puts the number back (**D69**), so a retry can only
ever recover stock.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from app.server.domain.states import AccountDisposition, Availability, Liveness, TaskState
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, Task
from app.server.infra.telegram import VerifyOutcome, set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.services import app_settings, inventory, notifications, unreachable
from app.server.services import proxies as proxy_service
from app.server.services.importing import Importer
from app.server.services.reproxy import reproxy_and_verify
from app.server.services.verification import verify_account
from tests.conftest import TEST_PASSPHRASE, make_pair

HEADERS = {"X-Requested-With": "tg-sell"}

PHONE = "34600333214"
#: A kookeey sidecar, so a fresh session applies — Spain (`ES`), session `40343079`.
KOOKEEY = [2, "gate.kookeey.info", 1000, True, "8851089-testname", "KOOKEEY_AUTHPWD-ES-40343079"]


@pytest.fixture()
def world(data_dir: Path, tmp_path: Path):
    fake = FakeGateway()
    set_gateway(fake)
    make_pair(tmp_path / "delivery", PHONE, proxy=KOOKEEY)
    Importer().run(tmp_path / "delivery", verify_after=False, check_proxies=False)
    fake.set_account(PHONE, outcome=VerifyOutcome.UNREACHABLE, detail="connection reset")
    yield fake
    set_gateway(None)


def _account(phone: str = PHONE) -> Account:
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == phone))
        session.expunge(account)
        return account


def _set(phone: str = PHONE, **facts) -> None:
    with session_scope() as session:
        account = inventory.get_account(session, phone)
        for name, value in facts.items():
            setattr(account, name, value)


def _in_a_streak(phone: str = PHONE, *, days: float, attempts: int, last_hours: float, **facts):
    now = utcnow()
    _set(
        phone,
        verify_result="unreachable",
        liveness=Liveness.UNKNOWN,
        unreachable_since=now - timedelta(days=days),
        unreachable_attempts=attempts,
        unreachable_last_at=now - timedelta(hours=last_hours),
        **facts,
    )


def _queued(kind: str = "reproxy_and_verify") -> list[str]:
    with session_scope() as session:
        return [
            str(task.payload.get("phone"))
            for task in session.scalars(
                select(Task).where(
                    Task.kind == kind, Task.state.in_([TaskState.PENDING, TaskState.LEASED])
                )
            )
        ]


def _probes(candidates, ok: bool, code: str):
    return {
        c.identity: proxy_service.ProxyProbe(ok, code, code, 300 if ok else 0) for c in candidates
    }


# --------------------------------------------------------------------------- the streak


@pytest.mark.asyncio
async def test_a_dial_that_reaches_nothing_starts_a_streak(world) -> None:
    await verify_account(PHONE)

    account = _account()
    assert account.unreachable_since is not None
    assert account.unreachable_attempts == 1
    assert account.unreachable_last_at is not None


@pytest.mark.asyncio
async def test_a_second_miss_counts_and_keeps_the_start(world) -> None:
    await verify_account(PHONE)
    started = _account().unreachable_since
    await verify_account(PHONE)

    account = _account()
    assert account.unreachable_since == started
    assert account.unreachable_attempts == 2


@pytest.mark.asyncio
async def test_any_answer_from_telegram_ends_the_streak(world) -> None:
    await verify_account(PHONE)
    world.set_account(PHONE, outcome=VerifyOutcome.DEAD, detail="auth key is not registered")
    await verify_account(PHONE)

    account = _account()
    assert account.unreachable_since is None
    assert account.unreachable_attempts == 0
    assert account.unreachable_last_at is None


@pytest.mark.asyncio
async def test_no_working_exit_is_the_networks_miss_not_the_accounts(world, monkeypatch) -> None:
    """The ladder backs off; the attempt count — the evidence the proposal rests on — does not
    move, because the account was never dialled."""
    monkeypatch.setattr(
        proxy_service, "probe_many", lambda c, **k: _probes(c, False, "unreachable")
    )
    _in_a_streak(days=1, attempts=2, last_hours=30)

    report = await reproxy_and_verify(PHONE)

    assert report.outcome == "unreachable"
    account = _account()
    assert account.unreachable_attempts == 2
    assert account.unreachable_last_at > utcnow() - timedelta(minutes=5)


# --------------------------------------------------------------------------- the ladder


def test_the_ladder_retries_an_account_whose_wait_is_up(world) -> None:
    _in_a_streak(days=1, attempts=2, last_hours=4)  # the wait after a second miss is 3h

    with session_scope() as session:
        answer = unreachable.sweep(session)

    assert answer["queued"] == [PHONE]
    assert _queued() == [PHONE]


def test_the_ladder_waits_longer_after_each_miss(world) -> None:
    _in_a_streak(days=2, attempts=4, last_hours=8)  # the wait after a fourth miss is 12h

    with session_scope() as session:
        answer = unreachable.sweep(session)

    assert answer["queued"] == []


def test_the_ladder_does_not_queue_an_account_twice(world) -> None:
    _in_a_streak(days=1, attempts=1, last_hours=2)

    with session_scope() as session:
        unreachable.sweep(session)
    with session_scope() as session:
        unreachable.sweep(session)

    assert _queued() == [PHONE]


def test_the_ladder_retries_an_account_marked_dead_by_hand(world) -> None:
    """The 86 on this machine. A late *alive* puts the number back (D69); nothing else moves."""
    _in_a_streak(
        days=3,
        attempts=5,
        last_hours=30,
        availability=Availability.QUARANTINED,
        disposition=AccountDisposition.DEAD,
    )

    with session_scope() as session:
        assert unreachable.sweep(session)["queued"] == [PHONE]


@pytest.mark.parametrize(
    "facts",
    [
        {"availability": Availability.SOLD},
        {"availability": Availability.OFFERED},
        {"availability": Availability.QUARANTINED, "disposition": AccountDisposition.FROZEN},
        {"availability": Availability.QUARANTINED, "disposition": AccountDisposition.DUPLICATE},
        {"api_id": None},
    ],
    ids=["sold", "offered", "frozen", "duplicate", "no credentials"],
)
def test_the_ladder_leaves_alone_what_it_must_not_dial(world, facts) -> None:
    _in_a_streak(days=1, attempts=1, last_hours=30, **facts)

    with session_scope() as session:
        assert unreachable.sweep(session)["queued"] == []


def test_the_ladder_stops_after_fourteen_days(world) -> None:
    _in_a_streak(days=15, attempts=12, last_hours=30)

    with session_scope() as session:
        assert unreachable.sweep(session)["queued"] == []


def test_the_ladder_is_a_switch(world) -> None:
    _in_a_streak(days=1, attempts=1, last_hours=30)
    with session_scope() as session:
        app_settings.set_value(session, "retry_unreachable_accounts", False, actor="test")

    with session_scope() as session:
        answer = unreachable.sweep(session)

    assert answer["queued"] == []
    assert answer["skipped"] == "switched off"


# ------------------------------------------------------------------------- the proposal


def test_a_week_of_misses_is_proposed(world) -> None:
    _in_a_streak(days=8, attempts=6, last_hours=30)

    with session_scope() as session:
        [proposed] = unreachable.proposal(session)
    assert proposed.phone == PHONE


@pytest.mark.parametrize(
    ("days", "attempts", "facts"),
    [
        (5, 6, {}),
        (8, 2, {}),
        (8, 6, {"availability": Availability.QUARANTINED, "disposition": AccountDisposition.DEAD}),
    ],
    ids=["too soon", "too few real attempts", "already decided"],
)
def test_what_is_not_proposed(world, days, attempts, facts) -> None:
    _in_a_streak(days=days, attempts=attempts, last_hours=30, **facts)

    with session_scope() as session:
        assert unreachable.proposal(session) == []


def test_the_bell_carries_the_proposal_once(world) -> None:
    _in_a_streak(days=8, attempts=6, last_hours=30)

    with session_scope() as session:
        [notice] = [n for n in notifications.collect(session) if n["key"] == "unreachable_week"]
    assert notice["count"] == 1
    assert notice["phones"] == [PHONE]
    assert notice["to"].startswith("/inventory")


def test_the_proposal_carries_its_evidence(world, client) -> None:
    client.post("/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=HEADERS)
    _in_a_streak(days=8, attempts=6, last_hours=30)

    body = client.get("/api/v1/accounts/unreachable:proposal", headers=HEADERS).json()

    assert body["days"] == 7
    [row] = body["accounts"]
    assert row["phone"] == PHONE
    assert row["attempts"] == 6
    assert row["since"] is not None
    assert row["country_iso"] == "es"


def test_marking_the_proposal_dead_sets_them_aside_with_the_evidence(world, client) -> None:
    client.post("/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=HEADERS)
    _in_a_streak(days=8, attempts=6, last_hours=30)

    response = client.post(
        "/api/v1/accounts/unreachable:mark-dead", json={"phones": [PHONE]}, headers=HEADERS
    )

    assert response.status_code == 200, response.text
    assert response.json()["marked"] == [PHONE]
    account = _account()
    assert account.availability is Availability.QUARANTINED
    assert account.disposition is AccountDisposition.DEAD
    assert "6 attempts" in account.notes
    assert "8 days" in account.notes


@pytest.mark.asyncio
async def test_a_number_that_answered_since_is_not_marked(world, client) -> None:
    """The proposal was read a minute ago; Telegram answered in between. The mark checks again."""
    client.post("/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=HEADERS)
    _in_a_streak(days=8, attempts=6, last_hours=30)
    world.set_account(PHONE, outcome=VerifyOutcome.ALIVE)
    await verify_account(PHONE)

    response = client.post(
        "/api/v1/accounts/unreachable:mark-dead", json={"phones": [PHONE]}, headers=HEADERS
    )

    body = response.json()
    assert body["marked"] == []
    [skip] = body["skipped"]
    assert skip["phone"] == PHONE
    assert _account().availability is not Availability.QUARANTINED
