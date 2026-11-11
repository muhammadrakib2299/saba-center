# ruff: noqa: F811 — see the import of `env` below
"""An account with no exit is never dialled: it would go out from this machine's own IP.

Found by the 2026-11-11 review (`docs/REVIEW-2026-11-11.md`, **T2**). Every exit in this stock
exists so that Telegram never sees one IP signing many accounts in (**R5**). A selling run has
refused an account without one since its pre-flight was written — *"no exit configured — it
would dial from your own IP"* — and TG Lab's GUI bridge refuses it too. Everything else built
the account's connection with an empty proxy and dialled: a verify, the hourly re-verify, the
login-code reader, the sign-out of other devices, a clear, the cloud-password reset, and the
sign-out a hand-sale asks for. On the operator's stock machine 276 accounts had no exit.

So the connection itself refuses: ``verification.build_credential`` raises
:class:`~app.server.domain.errors.NoExitError`, and both gateways refuse an empty proxy as a
second lock. Around it: a verify answers *no exit* without dialling, a task that meets the
refusal is an answer rather than three failures, the doors say it in words, and the hourly
sweeps stop queueing what can only be refused. Giving the account an exit — *Fresh exit*,
*Change proxy*, a proxy account — is the way out, and stays open.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

# The rig, reused — imported as the top-level module pytest loads it as, never via `tests.…`
# (see `test_one_sale_per_number_per_buyer.py`). `env` is a fixture, so it lands under that
# name here and every test's `env` parameter "redefines" it (F811).
from test_the_buyers_own_sign_in_is_never_ended import (
    BUYER,
    PHONE,
    THE_REGISTRATOR,
    _rows,
    _rows_without_an_offer,
    _seed,
    env,  # noqa: F401
)

from app.server import worker
from app.server.domain.errors import ConflictError, NoExitError
from app.server.domain.states import Availability, Liveness, TaskState
from app.server.infra.models import Task
from app.server.infra.telegram.fake import FakeGateway
from app.server.infra.telegram.gateway import AccountCredential, ProxySpec, TelegramError
from app.server.infra.telegram.telethon_gateway import TelethonGateway
from app.server.services import (
    cloud_password,
    inventory,
    manual_sales,
    possession,
    scrubbing,
    settlement,
    verification,
)

NO_EXIT = "account.no_exit"


def _without_an_exit(env) -> None:
    """The stock as the operator's machine has 276 of: an account whose row names no exit."""
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        account.proxy_id = None
        session.commit()


def _dials(env) -> list[tuple[str, str]]:
    """Every call the in-memory Telegram took on this account's own connection."""
    return [call for call in env["gw"].calls if call[1] == PHONE]


def _not_leased(env) -> None:
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        assert account.lease_owner is None, "the refusal left the account held"


# ------------------------------------------------------------------ the connection


async def test_a_verify_answers_no_exit_and_dials_nothing(env):
    """What the hourly re-verify and every import did to such an account: whoami, from here."""
    _seed(env, after_the_code=[])
    _without_an_exit(env)

    report = await verification.verify_account(PHONE, owner="worker-test")

    assert _dials(env) == [], "the account was dialled from this machine's own IP"
    assert report.outcome == "no_exit"
    assert "exit" in report.detail
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        # Written down, so the import's health scan can count it and finish, and the row can
        # say why it is not being proved.
        assert account.verify_result == "no_exit"
        # Nothing was asked of Telegram, so nothing it would have answered is changed.
        assert account.liveness is Liveness.ALIVE
        assert account.availability is Availability.SELLABLE
    _not_leased(env)


async def test_the_login_code_reader_does_not_dial_an_account_with_no_exit(env):
    """*Read login code* and TG Lab's *Live OTP* — a code read from here is a sign-in from here."""
    _seed(env, after_the_code=[])
    _without_an_exit(env)

    with pytest.raises(ConflictError) as refused:
        await verification.read_login_code(PHONE, owner="worker-test")

    assert refused.value.code == NO_EXIT
    assert _dials(env) == []
    _not_leased(env)


async def test_the_sign_out_of_other_devices_does_not_dial_an_account_with_no_exit(env):
    _seed(env, after_the_code=[])
    _without_an_exit(env)

    with pytest.raises(ConflictError) as refused:
        await possession.end_other_sessions_task(
            PHONE, owner="worker-test", reason="the hourly sweep found another device"
        )

    assert refused.value.code == NO_EXIT
    assert env["gw"].accounts[PHONE].other_authorizations == [THE_REGISTRATOR]
    _not_leased(env)


async def test_a_hand_sales_sign_out_does_not_leave_from_this_machines_ip(env):
    """The one call that cannot be taken back, made from the one IP every exit hides.

    A hand-sale may be recorded on an account with no exit — its preview warns and does not
    refuse, because recording dials nothing — and the sign-out it asks for is queued. The door
    refuses it before anything is written, and says why.
    """
    _seed(env, after_the_code=[])
    _without_an_exit(env)
    with env["sf"]() as session:
        opened = manual_sales.start(session, PHONE, BUYER["key"], actor="operator")
        preview = manual_sales.preview(session, PHONE, BUYER["key"], sign_out=True)
        sold = manual_sales.record(
            session,
            PHONE,
            buyer_key=BUYER["key"],
            price_cents=45,
            sign_out=True,
            confirm_token=preview["confirm_token"],
            offer_id=opened["offer_id"],
        )
        session.commit()

    with pytest.raises(settlement.SettlementRefused) as refused:
        await settlement.settle(sold["offer_id"])

    assert refused.value.code == "settlement.no_exit"
    assert PHONE not in env["gw"].logged_out
    with env["sf"]() as session:
        offer, _ = _rows(session)
        assert offer.signed_out is False
    _not_leased(env)


def _a_credential_with_no_exit(tmp_path: Path) -> AccountCredential:
    return AccountCredential(
        phone=PHONE,
        session_path=tmp_path / "account.session",
        api_id=12345,
        api_hash="test_api_hash_abc",
        proxy=None,
    )


async def test_the_real_gateway_refuses_an_empty_proxy_before_it_builds_a_client(
    tmp_path: Path, monkeypatch
):
    """The second lock, for any path that builds a connection without asking the first.

    Asked of the client itself: a refusal after a client was built is a connection attempted.
    Without this, the test passed with the lock removed — the adapter dialled, failed, and its
    own failure happened to mention an exit.
    """
    import telethon

    built: list[dict] = []

    class _NoClient:
        def __init__(self, *args, **kwargs) -> None:
            built.append(kwargs)
            raise AssertionError("a Telegram client was built for an account with no exit")

    monkeypatch.setattr(telethon, "TelegramClient", _NoClient)

    with pytest.raises(TelegramError) as refused:
        await TelethonGateway().account_session(_a_credential_with_no_exit(tmp_path))

    assert built == []
    assert "no exit" in str(refused.value)


async def test_the_fake_gateway_refuses_an_empty_proxy_as_the_real_one_does(tmp_path: Path):
    """So a path that builds a credential by hand meets the refusal in a test first."""
    gateway = FakeGateway()

    with pytest.raises(TelegramError) as refused:
        await gateway.account_session(_a_credential_with_no_exit(tmp_path))

    assert "no exit" in str(refused.value)
    assert gateway.calls == []


async def test_the_fake_gateway_still_dials_through_an_exit(tmp_path: Path):
    """A guard on the guard: the refusal is about the empty proxy and nothing else."""
    credential = AccountCredential(
        phone=PHONE,
        session_path=tmp_path / "account.session",
        api_id=12345,
        api_hash="test_api_hash_abc",
        proxy=ProxySpec(kind="socks5", host="127.0.0.1", port=1080),
    )

    client = await FakeGateway().account_session(credential)

    assert (await client.whoami()).outcome is not None


# ------------------------------------------------------------------ a task that meets it


def test_a_task_that_meets_the_refusal_is_an_answer_not_three_failures(env):
    """Queued before the exit was cleared, reached after it. No retry can find an exit.

    Not ``async``: the worker runs a handler in an event loop of its own.
    """
    _seed(env, after_the_code=[])
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        task_id = worker.enqueue(
            session, "read_login_code", {"phone": PHONE}, account_id=account.id
        ).id
        session.commit()
    _without_an_exit(env)

    assert worker.run_once("worker-test") is True

    with env["sf"]() as session:
        task = session.get(Task, task_id)
        assert task.state is TaskState.DONE, task.last_error
        assert task.attempts <= 1
        assert task.result["skipped"] is True
        assert "exit" in task.result["reason"]
    assert _dials(env) == []


# ------------------------------------------------------------------ the doors


async def test_the_doors_say_it_in_words(env):
    """*Verify now*, *Read login code*, *Sign out other devices* and *Clear all data*."""
    _seed(env, after_the_code=[])
    _without_an_exit(env)

    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        doors = {
            "verify": lambda: inventory.refuse_dial(account),
            "login code": lambda: inventory.refuse_undialable(account),
            "sign out others": lambda: manual_sales.end_other_sessions_now(
                session, PHONE, actor="operator"
            ),
            "clear": lambda: scrubbing.queue(session, PHONE, actor="operator"),
        }
        for name, door in doors.items():
            with pytest.raises(ConflictError) as refused:
                door()
            assert refused.value.code == NO_EXIT, name
            assert "exit" in refused.value.message, name
        assert session.scalar(select(Task)) is None


async def test_the_cloud_password_reset_is_not_offered_without_an_exit(env):
    """One eligibility check behind the drawer's preview, its button and the hourly sweep."""
    _seed(env, after_the_code=[])
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        account.availability = Availability.LOCKED_2FA
        account.twofa_present = True
        account.proxy_id = None
        session.commit()

    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        answer = cloud_password.reset_eligibility(session, account)
        swept = cloud_password.sweep(session)

    assert answer["status"] == "blocked"
    assert "exit" in answer["reason"]
    assert PHONE not in swept["queued"]


async def test_an_exit_can_still_be_given_to_a_working_account_that_has_none(env):
    """*Change proxy* and *Fresh exit* refuse to move a working account off the exit it has
    (`lessons.md` §28). An account with none has nothing to keep, and they are its way out."""
    _seed(env, after_the_code=[])
    _without_an_exit(env)

    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        assert account.liveness is Liveness.ALIVE
        inventory.refuse_dial(account, new_exit=True)  # does not raise


# ------------------------------------------------------------------ the sweeps


async def test_the_hourly_sweeps_do_not_queue_an_account_with_no_exit(env):
    """Each would queue a task the dial refuses, every hour, for every such account."""
    _seed(env, after_the_code=[])
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        account.last_verified_at = None  # due a re-check
        account.other_sessions = 1  # and shared
        account.proxy_id = None
        session.commit()

    with env["sf"]() as session:
        stale = verification.stale_candidates(session)
        found = possession.sweep(session)
        session.commit()

    assert PHONE not in stale
    assert PHONE not in found["queued"]
    with env["sf"]() as session:
        assert session.scalar(select(Task)) is None


async def test_the_sweeps_still_queue_an_account_that_has_an_exit(env):
    _seed(env, after_the_code=[])
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        account.last_verified_at = None
        account.other_sessions = 1
        session.commit()

    with env["sf"]() as session:
        stale = verification.stale_candidates(session)
        found = possession.sweep(session)
        session.commit()

    assert PHONE in stale
    assert found["queued"] == [PHONE]


async def test_an_account_with_an_exit_is_verified_as_before(env):
    _seed(env, after_the_code=[])

    report = await verification.verify_account(PHONE, owner="worker-test")

    assert report.outcome == "alive"
    assert ("whoami", PHONE) in env["gw"].calls


def test_the_refusal_is_a_conflict_with_its_own_code():
    """A 409 with a code the interface can switch on, like every refusal at a door."""
    refused = NoExitError.for_phone(PHONE)

    assert isinstance(refused, ConflictError)
    assert refused.code == NO_EXIT
    assert refused.http_status == 409
    assert PHONE in refused.message and "exit" in refused.message
