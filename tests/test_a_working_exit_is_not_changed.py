# ruff: noqa: F811 — see the imports of `env` below
"""An exit that still answers is not changed by the app — whatever made the last dial miss.

Found by the 2026-11-11 review (`docs/REVIEW-2026-11-11.md`, **T1**). Verification files a miss
as *unreachable* for three different reasons: the exit did not answer, Telegram named a flood
wait, or Telegram did not finish the exchange after the exit had connected. All three start the
same streak, and the hourly ladder answered all three the same way: `reproxy_and_verify`
composed fresh exits, probed **them**, and wrote the first that answered onto the account. It
never probed the exit the account was on, and never asked why the dial had missed.

So a signed-in account that met a flood wait was dialled an hour later from a new IP — the
move `lessons.md` §28 records as what made Telegram revoke sessions on 2026-10-20, and the one
*Change proxy* and *Fresh exit* already refuse at their door for an account that is working.

Now the exit the account is on is asked first. When it answers, the account is verified again
through it and nothing is changed; a fresh exit is written only when the current one does not.

No network: the probe is a seam, and Telegram is the in-memory one.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select
from test_provider_exits import _connect_nodemaven, _probes
from test_run_offers_end_to_end import (
    _seed,
    env,  # noqa: F401
)
from test_tglab_uses_the_current_exit import NM_USERNAME, _on_nodemaven

from app.server.domain.states import TaskState
from app.server.infra.db import utcnow
from app.server.infra.models import Account, AuditEvent, Proxy, Task
from app.server.infra.telegram import VerifyOutcome
from app.server.infra.telegram.fake import FakeAccount
from app.server.services import proxies as proxy_service
from app.server.services import proxy_provider, reproxy, unreachable
from app.server.services.proxies import ProxyProbe
from app.server.services.verification import verify_account

A = "5215512340001"

#: Two misses that are not the exit's: Telegram's own wait, and Telegram's own silence.
A_FLOOD_WAIT = {"detail": "A wait of 3600 seconds is required", "retry_after_s": 3600}
A_SLOW_TELEGRAM = {"detail": "Telegram did not answer within 20s after the exit connected"}

ANSWERS = ProxyProbe(True, "reachable", "ok", ms=300)
DOES_NOT_ANSWER = ProxyProbe(False, "unreachable", "the exit did not answer")


@pytest.fixture(autouse=True)
def _forget_providers():
    proxy_provider.reset()
    yield
    proxy_provider.reset()


def _on_a_rotating_exit(env) -> int:
    """One account on its own NodeMaven exit, with the proxy account connected."""
    _seed(env, scripts={A: []})
    _connect_nodemaven(env)
    exit_id = _on_nodemaven(env)
    assert exit_id is not None
    return exit_id


def _probe(monkeypatch, *, current: ProxyProbe, fresh: ProxyProbe) -> list:
    """Stand in for the probe, and remember every exit that was asked."""
    asked: list = []

    def answer(value):
        asked.append(value)
        return current if value.username == NM_USERNAME else fresh

    monkeypatch.setattr(proxy_service, "probe_many", _probes(answer))
    return asked


async def _miss_once(env, *, detail: str, retry_after_s: int | None = None) -> None:
    """One real verification that did not reach an answer, so the account is in a streak."""
    env["gw"].accounts[A] = FakeAccount(
        outcome=VerifyOutcome.UNREACHABLE, detail=detail, retry_after_s=retry_after_s
    )
    report = await verify_account(A, owner="test")
    assert report.outcome == "unreachable"
    # Whatever it was has passed: Telegram answers the next dial.
    env["gw"].accounts[A] = FakeAccount()


def _account(session) -> Account:
    account = session.scalar(select(Account).where(Account.phone == A))
    assert account is not None
    return account


def _exit_of(env) -> tuple[int | None, str | None]:
    with env["sf"]() as session:
        account = _account(session)
        row = session.get(Proxy, account.proxy_id) if account.proxy_id else None
        return account.proxy_id, (row.username if row is not None else None)


# ------------------------------------------------------- an exit that still answers


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "miss", [A_FLOOD_WAIT, A_SLOW_TELEGRAM], ids=["a_flood_wait", "telegram_was_slow"]
)
async def test_an_account_whose_exit_still_answers_keeps_it(env, monkeypatch, miss):
    """The miss was Telegram's. The exit carried the connection, and it still does."""
    was = _on_a_rotating_exit(env)
    asked = _probe(monkeypatch, current=ANSWERS, fresh=ANSWERS)
    await _miss_once(env, **miss)

    report = await reproxy.reproxy_and_verify(A, owner="test")

    assert report.outcome == "alive", report.detail
    assert _exit_of(env) == (was, NM_USERNAME), "a working exit was changed"
    assert [value.username for value in asked] == [NM_USERNAME], "no fresh exit was composed"


@pytest.mark.asyncio
async def test_the_hourly_ladder_does_not_give_a_working_account_a_new_ip(env, monkeypatch):
    """The review's sentence, end to end: a flood wait, an hour, and the ladder's own task."""
    was = _on_a_rotating_exit(env)
    _probe(monkeypatch, current=ANSWERS, fresh=ANSWERS)
    await _miss_once(env, **A_FLOOD_WAIT)

    with env["sf"]() as session:
        found = unreachable.sweep(session, now=utcnow() + timedelta(hours=2))
        session.commit()
        queued = [
            dict(task.payload)
            for task in session.scalars(
                select(Task).where(
                    Task.kind == "reproxy_and_verify", Task.state == TaskState.PENDING
                )
            )
        ]
    assert found["queued"] == [A] and len(queued) == 1
    for payload in queued:
        await reproxy.reproxy_and_verify(str(payload["phone"]), owner="worker-test")

    assert _exit_of(env) == (was, NM_USERNAME), "a working exit was changed"
    with env["sf"]() as session:
        account = _account(session)
        # Telegram answered through the exit it had, so the streak is over.
        assert account.verify_result == "alive"
        assert account.unreachable_since is None


@pytest.mark.asyncio
async def test_keeping_an_exit_is_written_down(env, monkeypatch):
    """A person reading the trail sees that the exit was asked, and that it answered."""
    _on_a_rotating_exit(env)
    _probe(monkeypatch, current=ANSWERS, fresh=ANSWERS)
    await _miss_once(env, **A_FLOOD_WAIT)

    await reproxy.reproxy_and_verify(A, owner="test")

    with env["sf"]() as session:
        actions = list(
            session.scalars(
                select(AuditEvent.action).where(
                    AuditEvent.entity_type == "account", AuditEvent.entity_id == A
                )
            )
        )
    assert "account.exit_kept" in actions
    assert "account.exit_refreshed" not in actions


# ------------------------------------------------------- what must stay as it was


@pytest.mark.asyncio
async def test_an_account_whose_exit_does_not_answer_gets_a_fresh_one(env, monkeypatch):
    """A dead exit is what *Fresh exit* is for: a new session in the same country."""
    was = _on_a_rotating_exit(env)
    asked = _probe(monkeypatch, current=DOES_NOT_ANSWER, fresh=ANSWERS)
    await _miss_once(env, detail="the exit did not answer")

    report = await reproxy.reproxy_and_verify(A, owner="test")

    assert report.outcome == "alive", report.detail
    exit_id, username = _exit_of(env)
    assert exit_id != was and username != NM_USERNAME
    assert "-country-mx-" in (username or "")
    assert any(value.username != NM_USERNAME for value in asked), "fresh exits were composed"


@pytest.mark.asyncio
async def test_when_no_exit_answers_the_account_keeps_the_one_it_has(env, monkeypatch):
    """The provider's outage, not the account's: nothing is moved and no attempt is charged."""
    was = _on_a_rotating_exit(env)
    _probe(monkeypatch, current=DOES_NOT_ANSWER, fresh=DOES_NOT_ANSWER)
    await _miss_once(env, detail="the exit did not answer")

    report = await reproxy.reproxy_and_verify(A, owner="test")

    assert report.outcome == "unreachable"
    assert _exit_of(env) == (was, NM_USERNAME)
    with env["sf"]() as session:
        assert _account(session).unreachable_attempts == 1
