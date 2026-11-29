# ruff: noqa: F811 — see the import of `env` below
"""*Change proxy → From a proxy account*: every selected account gets its **own** exit from the
chosen provider, in its own country, tested before it is used and verified through.

Asked on 2026-10-20 for Active Stock sitting on kookeey exits: move them to NodeMaven, and when
two proxy accounts are connected, let the operator choose. The rules held here:

* a provider that cannot be used — not connected, a locked vault, credentials missing — refuses
  the whole request, in words, before a single account is touched;
* each account that cannot move is named with its reason, and the rest move — sold, offered, no
  country to target, already on that provider, already being moved;
* a composed exit carries the account's own country and a sticky session of its own, and keeps
  the provider's password *template*, resolved at every dial;
* an account is only ever pointed at an exit that answered, and is verified through it; when none
  answers it keeps the exit it had, and the row says why.

No network: the probe is stubbed, and Telegram is the in-memory one.
"""

from __future__ import annotations

import re

import pytest
from sqlalchemy import select

# The end-to-end rig, reused — imported as the top-level module pytest loads it as, never via
# `tests.…` (see `test_sign_out_at_end_of_batch.py`). `env` is a fixture (F811).
from test_run_offers_end_to_end import (
    _seed,
    env,  # noqa: F401
)

from app.server.domain.errors import ConflictError
from app.server.domain.states import Availability, Liveness
from app.server.infra.models import Account, AuditEvent, Proxy, SettingRow, Task
from app.server.infra.secrets import secret_box
from app.server.services import provider_exits, proxy_provider
from app.server.services import proxies as proxy_service
from app.server.services.proxies import ProxyProbe

A, B, C, D = "5215512340001", "5215512340002", "5215512340003", "5215512340004"
NM_USER, NM_PASS = "rakib_tgsell", "nmPass123secret"


@pytest.fixture(autouse=True)
def _forget_providers():
    proxy_provider.reset()
    yield
    proxy_provider.reset()


def _connect_nodemaven(env, *, user: str = NM_USER, port: int = 8080, scheme: str = "http"):
    """What *Connect NodeMaven* seals, without the network round trip it makes to get there."""
    seal = proxy_provider._seal
    column = proxy_provider.KEY_NODEMAVEN
    value = {
        "provider": "nodemaven",
        "api_key": seal("an-api-key-of-sixteen", "api_key", column=column),
        "proxy_username": seal(user, "proxy_username", column=column),
        "proxy_password": seal(NM_PASS, "proxy_password", column=column),
        "gateway_host": "gate.nodemaven.com",
        "gateway_port": port,
        "gateway_scheme": scheme,
        "ip_type": "residential",
        "filter": "medium",
    }
    with env["sf"]() as session:
        session.add(SettingRow(key=column, value=value, updated_by="test"))
        session.commit()
        proxy_provider.load(session)


def _connect_kookeey(env):
    seal = proxy_provider._seal
    value = {
        "security_name": seal("secName01", "security_name"),
        "security_pass": seal("secPass0123", "security_pass"),
        "developer_id": "8851089",
    }
    with env["sf"]() as session:
        session.add(SettingRow(key=proxy_provider.KEY, value=value, updated_by="test"))
        session.commit()
        proxy_provider.load(session)


def _put_on(
    env,
    phone: str,
    host: str,
    *,
    country: str | None = "MX",
    liveness: Liveness = Liveness.UNKNOWN,
) -> None:
    """Point a seeded account at its own exit on ``host``.

    ``_seed`` makes an account ALIVE/SELLABLE, and an ALIVE account is never moved (its exit
    works — changing it can get the live session revoked, 2026-10-21). An account is re-exited
    only when its exit is in doubt, so the default here is ``UNKNOWN``; a test that wants the
    block passes ``liveness=Liveness.ALIVE``.
    """
    with env["sf"]() as session:
        account = session.scalar(select(Account).where(Account.phone == phone))
        row = Proxy(kind="socks5", host=host, port=1000, username=f"u-{phone}", health="ok")
        session.add(row)
        session.flush()
        account.proxy_id = row.id
        account.country_iso = country
        account.liveness = liveness
        session.commit()


def _probes(answer):
    """A stand-in for `probe_many`: ``answer(value) -> ProxyProbe`` for each distinct exit."""

    def probe_many(values, **_kwargs):
        return {value.identity: answer(value) for value in values if value is not None}

    return probe_many


# --------------------------------------------------------------- which providers


def test_each_proxy_account_is_offered_with_why_it_cannot_be_used(env):
    _seed(env, scripts={A: []})
    with env["sf"]() as session:
        offered = {choice.key: choice for choice in provider_exits.choices(session)}
    assert set(offered) == {"nodemaven", "kookeey"}
    assert not offered["nodemaven"].usable and "not connected" in offered["nodemaven"].reason

    _connect_nodemaven(env)
    with env["sf"]() as session:
        nodemaven = next(c for c in provider_exits.choices(session) if c.key == "nodemaven")
        assert nodemaven.usable and nodemaven.reason is None
        assert nodemaven.gateway == "http://gate.nodemaven.com:8080"

        secret_box.lock()
        try:
            locked = next(c for c in provider_exits.choices(session) if c.key == "nodemaven")
            assert not locked.usable and "vault is locked" in locked.reason
            with pytest.raises(ConflictError) as refused:
                provider_exits.queue(session, [A], "nodemaven", actor="test")
            assert "vault is locked" in refused.value.message
        finally:
            secret_box.unlock(b"12345678901234567890123456789012")


# --------------------------------------------------------------- composing


def test_a_nodemaven_exit_is_its_own_country_and_its_own_sticky_session(env):
    _seed(env, scripts={A: []})
    # Connected with a targeting tail already on: cut back to the base, so no exit carries two.
    _connect_nodemaven(env, user=f"{NM_USER}-country-us-filter-high")
    with env["sf"]() as session:
        candidates = provider_exits.compose(session, "nodemaven", "MX", count=3)

    assert len(candidates) == 3
    shape = re.compile(rf"^{NM_USER}-country-mx-sid-[0-9a-f]{{13}}-filter-medium$")
    assert all(shape.match(c.stored.username) for c in candidates), [
        c.stored.username for c in candidates
    ]
    assert len({c.stored.username for c in candidates}) == 3, "a session of its own each"
    for candidate in candidates:
        assert candidate.stored.password == "NODEMAVEN_PROXYPWD", "the template is what is kept"
        assert candidate.dialled.password == NM_PASS, "the probe dials what a real dial would"
        assert (candidate.stored.kind, candidate.stored.host, candidate.stored.port) == (
            "http",
            "gate.nodemaven.com",
            8080,
        )


def test_a_kookeey_exit_keeps_its_template_and_its_country(env):
    _seed(env, scripts={A: []})
    _connect_kookeey(env)
    with env["sf"]() as session:
        (candidate,) = provider_exits.compose(session, "kookeey", "mx", count=1)

    assert candidate.stored.username == "8851089-secName01"
    assert re.match(r"^KOOKEEY_AUTHPWD-MX-\d{8}$", candidate.stored.password)
    assert re.match(r"^secPass0123-MX-\d{8}$", candidate.dialled.password)
    assert (candidate.stored.kind, candidate.stored.host, candidate.stored.port) == (
        "socks5",
        "gate.kookeey.info",
        1000,
    )


# --------------------------------------------------------------- the batch


def test_the_batch_queues_one_move_per_account_and_names_every_refusal(env):
    _seed(env, scripts={A: [], B: [], C: [], D: []})
    _connect_nodemaven(env)
    _put_on(env, A, "gate.kookeey.info")
    _put_on(env, B, "gate.kookeey.info", country=None)
    _put_on(env, C, "gate.nodemaven.com")
    _put_on(env, D, "gate.kookeey.info")
    with env["sf"]() as session:
        session.scalar(select(Account).where(Account.phone == D)).availability = Availability.SOLD
        session.commit()

    with env["sf"]() as session:
        answer = provider_exits.queue(session, [A, B, C, D], "nodemaven", actor="test")
        again = provider_exits.queue(session, [A], "nodemaven", actor="test")
        session.commit()

    assert answer["changed"] == 1
    reasons = {row["phone"]: row["reason"] for row in answer["skipped"]}
    assert set(reasons) == {B, C, D}
    assert "country is unknown" in reasons[B]
    assert "already dials through NodeMaven" in reasons[C]
    assert "sold" in reasons[D]
    assert again["changed"] == 0 and "already being moved" in again["skipped"][0]["reason"]

    with env["sf"]() as session:
        (task,) = session.scalars(select(Task).where(Task.kind == provider_exits.TASK)).all()
        assert task.payload == {"phone": A, "provider": "nodemaven"}
        assert task.account_id is not None, "one task per account, so two never dial one file"


def test_a_working_account_is_not_moved_but_an_unreachable_one_is(env):
    """Block moving alive accounts (2026-10-21). An ALIVE account proved a sign-in through the exit
    it has, so moving it only risks the live session Telegram can revoke; it is refused. An account
    whose exit is in doubt (unknown/unreachable) still moves — that is who re-exiting is for."""
    _seed(env, scripts={A: [], B: []})
    _connect_nodemaven(env)
    _put_on(env, A, "gate.kookeey.info", liveness=Liveness.ALIVE)
    _put_on(env, B, "gate.kookeey.info", liveness=Liveness.UNKNOWN)

    with env["sf"]() as session:
        account_a = session.scalar(select(Account).where(Account.phone == A))
        with pytest.raises(ConflictError) as refused:
            provider_exits.refuse_move(session, account_a, "nodemaven")
        assert refused.value.code == "account.alive"
        assert "working" in refused.value.message

        # The unknown one is not refused for being alive.
        provider_exits.refuse_move(
            session, session.scalar(select(Account).where(Account.phone == B)), "nodemaven"
        )

        # The batch moves only the one in doubt, and names the working one with its word.
        answer = provider_exits.queue(session, [A, B], "nodemaven", actor="test")
        preview = provider_exits.preview(session, [A, B])
    assert answer["changed"] == 1
    assert {row["phone"] for row in answer["skipped"]} == {A}
    assert "working" in answer["skipped"][0]["reason"]
    nodemaven = next(p for p in preview["providers"] if p["key"] == "nodemaven")
    assert nodemaven["movable"] == 1
    assert nodemaven["skipped"] == {"working — not moved": 1}


def test_the_move_has_a_lane_and_a_handler():
    """A task kind no lane names is never claimed — `cleanup_sold_accounts` sat a week that way."""
    from app.server import lanes, worker

    assert provider_exits.TASK in worker._handlers
    assert any(provider_exits.TASK in lane.kinds for lane in lanes.LANES)


def test_the_preview_says_what_each_provider_would_do_to_the_selection(env):
    """Read before choosing: how many move, and why the rest would not — nothing written."""
    _seed(env, scripts={A: [], B: [], C: []})
    _connect_nodemaven(env)
    _put_on(env, A, "gate.kookeey.info")
    _put_on(env, B, "gate.kookeey.info")
    _put_on(env, C, "gate.nodemaven.com")

    with env["sf"]() as session:
        out = provider_exits.preview(session, [A, B, C, "4400000000000"])
        assert session.scalar(select(Task.id)) is None, "a preview queues nothing"

    assert out["on"] == {"kookeey": 2, "nodemaven": 1}
    by_key = {provider["key"]: provider for provider in out["providers"]}
    nodemaven = by_key["nodemaven"]
    assert nodemaven["usable"] is True and nodemaven["accounts"] == 1
    assert nodemaven["movable"] == 2
    assert nodemaven["skipped"] == {"already on it": 1, "not in inventory": 1}
    assert by_key["kookeey"]["usable"] is False, "not connected — offered, but not choosable"


def test_the_preview_is_served_and_asks_who_is_calling():
    """A path that matched nothing would answer 404 or 405; this one is the route, asking for a
    sign-in — and `exits:providers` is not read as an account's phone number."""
    from fastapi.testclient import TestClient

    from app.server.main import create_app

    client = TestClient(create_app(), base_url="http://127.0.0.1:8765")
    response = client.post("/api/v1/accounts/exits:providers", json={"phones": [A]})
    assert response.status_code == 401, response.text
    assert response.json()["code"] == "auth.locked"


def test_the_request_names_its_provider_and_only_that_action_takes_one():
    from pydantic import ValidationError

    from app.server.api.schemas import BulkAction

    with pytest.raises(ValidationError, match="needs the proxy account"):
        BulkAction(action="provider_exit", phones=[A])
    with pytest.raises(ValidationError):
        BulkAction(action="provider_exit", phones=[A], provider="oxylabs")
    with pytest.raises(ValidationError, match="only read by provider_exit"):
        BulkAction(action="verify", phones=[A], provider="nodemaven")
    assert BulkAction(action="provider_exit", phones=[A], provider="kookeey").provider == "kookeey"


# --------------------------------------------------------------- one account


@pytest.mark.asyncio
async def test_a_move_keeps_the_first_exit_that_answers_and_verifies_through_it(env, monkeypatch):
    _seed(env, scripts={A: []})
    _connect_nodemaven(env)
    _put_on(env, A, "gate.kookeey.info")
    seen: list[str] = []

    def answer(value):
        seen.append(value.username)
        if len(seen) == 1:
            return ProxyProbe(False, "unreachable", "did not answer")
        return ProxyProbe(True, "reachable", "ok", ms=420)

    monkeypatch.setattr(proxy_service, "probe_many", _probes(answer))

    report = await provider_exits.move_and_verify(A, "nodemaven", owner="test")

    assert report.outcome == "alive", report.detail
    with env["sf"]() as session:
        account = session.scalar(select(Account).where(Account.phone == A))
        row = session.get(Proxy, account.proxy_id)
        assert row.host == "gate.nodemaven.com"
        assert row.username == seen[1], "the one that answered — never the one that did not"
        assert proxy_service.decrypt_password(row) == "NODEMAVEN_PROXYPWD"
        assert account.availability is Availability.SELLABLE
        actions = set(session.scalars(select(AuditEvent.action)))
        assert {"account.exit_set", "account.exit_moved"} <= actions


@pytest.mark.asyncio
async def test_a_session_at_the_password_wall_moves_but_is_not_dialled(env, monkeypatch):
    """It has never signed in, so there is nothing to prove — the import does not dial these
    either (todo.md §3). It takes the new exit; the dial waits for the password."""
    _seed(env, scripts={A: []})
    _connect_nodemaven(env)
    _put_on(env, A, "gate.kookeey.info")
    with env["sf"]() as session:
        account = session.scalar(select(Account).where(Account.phone == A))
        account.availability, account.twofa_wall = Availability.LOCKED_2FA, True
        session.commit()
    monkeypatch.setattr(
        proxy_service, "probe_many", _probes(lambda _v: ProxyProbe(True, "reachable", "ok"))
    )

    async def no_dial(*_args, **_kwargs):
        pytest.fail("a session at the password wall was dialled")

    monkeypatch.setattr(provider_exits, "verify_account", no_dial)

    report = await provider_exits.move_and_verify(A, "nodemaven", owner="test")

    assert report.outcome == "moved", report.detail
    assert "not dialled" in report.detail
    with env["sf"]() as session:
        account = session.scalar(select(Account).where(Account.phone == A))
        assert session.get(Proxy, account.proxy_id).host == "gate.nodemaven.com"
        assert account.availability is Availability.LOCKED_2FA


@pytest.mark.asyncio
async def test_when_nothing_answers_the_account_keeps_its_exit_and_says_why(env, monkeypatch):
    _seed(env, scripts={A: []})
    _connect_nodemaven(env)
    _put_on(env, A, "gate.kookeey.info")
    with env["sf"]() as session:
        before = session.scalar(select(Account).where(Account.phone == A)).proxy_id

    monkeypatch.setattr(
        proxy_service,
        "probe_many",
        _probes(lambda _value: ProxyProbe(False, "auth_failed", "407")),
    )
    report = await provider_exits.move_and_verify(A, "nodemaven", owner="test")

    assert report.outcome == "unreachable"
    assert "credentials look stale" in report.detail
    with env["sf"]() as session:
        assert session.scalar(select(Account).where(Account.phone == A)).proxy_id == before
        failed = session.scalar(
            select(AuditEvent).where(AuditEvent.action == "account.exit_move_failed")
        )
        assert failed is not None and failed.after["tried"] == provider_exits.DEFAULT_TRIES


@pytest.mark.asyncio
async def test_an_account_offered_since_the_batch_was_queued_is_left_alone(env, monkeypatch):
    _seed(env, scripts={A: []})
    _connect_nodemaven(env)
    _put_on(env, A, "gate.kookeey.info")
    with env["sf"]() as session:
        session.scalar(
            select(Account).where(Account.phone == A)
        ).availability = Availability.OFFERED
        session.commit()
    monkeypatch.setattr(proxy_service, "probe_many", lambda *_a, **_k: pytest.fail("no probe"))

    report = await provider_exits.move_and_verify(A, "nodemaven", owner="test")

    assert report.outcome == "skipped"
    assert "offered" in report.detail
