# ruff: noqa: F811 — see the import of `env` below
"""A key Telegram revoked while we were connecting is the account's news, not the exit's.

Found by the 2026-11-11 review (`docs/REVIEW-2026-11-11.md`, **T6**). ``AUTH_KEY_DUPLICATED``
at the connect is raised by the adapter in the gateway's own words, as ``SessionEnded``: the
key was seen in two places and Telegram revoked it; dialling again cannot change it.
`possession.session_revoked` — the one function every caller asks *is this session gone?* —
knew Telethon's class names only. So a run read it as *"could not connect through its exit"*,
filed nothing, and put the number back to **sellable**, to be dialled again by the next run;
and the tasks that dial one account raised it three times into a dead task.

Verification has read it correctly since §2b: *dead*. This holds the other callers to the
same answer.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

# The rig, reused — imported as the top-level module pytest loads it as, never via `tests.…`
# (see `test_one_sale_per_number_per_buyer.py`). `env` is a fixture, so it lands under that
# name here and every test's `env` parameter "redefines" it (F811).
from test_the_buyers_own_sign_in_is_never_ended import (
    PHONE,
    _rows,
    _rows_without_an_offer,
    _run,
    _seed,
    env,  # noqa: F401
)

from app.server.domain.states import AccountDisposition, Availability, OfferState, TaskState
from app.server.infra.models import Task
from app.server.infra.telegram.gateway import SessionEnded, TelegramError
from app.server.services import cloud_password, conversations, possession, scrubbing

REVOKED = f"{PHONE}: Telegram revoked the key: it was in use from two places (AUTH_KEY_DUPLICATED)"


def _revoked_at_the_connect(env) -> None:
    env["gw"].accounts[PHONE].connect_error = SessionEnded(REVOKED)


def _verifications_queued(env) -> int:
    with env["sf"]() as session:
        return len(
            list(
                session.scalars(
                    select(Task).where(
                        Task.kind == "verify_account", Task.state == TaskState.PENDING
                    )
                )
            )
        )


def _not_leased(env) -> None:
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        assert account.lease_owner is None, "the account was left held"


# ------------------------------------------------------------------ the one question


def test_the_gateways_own_word_for_a_revoked_key_is_a_revoked_session():
    assert possession.session_revoked(SessionEnded(REVOKED))
    # …and as a clear's step records a refusal: the class name, a colon, the sentence.
    assert possession.session_revoked(f"SessionEnded: {REVOKED}")


def test_an_exit_that_did_not_answer_is_still_not_a_revoked_session():
    assert not possession.session_revoked(TelegramError(f"Could not connect as {PHONE}: timed out"))


# ------------------------------------------------------------------ a run


async def test_a_run_files_the_number_dead_and_does_not_blame_the_exit(env):
    token = _seed(env, after_the_code=[])
    _revoked_at_the_connect(env)

    await _run(token)

    with env["sf"]() as session:
        offer, account = _rows(session)
        said = offer.error_detail or ""
        assert "could not connect through its exit" not in said, (
            "the exit was blamed for a key Telegram revoked"
        )
        assert "session" in said.lower()
        assert offer.state is OfferState.ABORTED
        # Not back in Sellable, for the next run to dial again.
        assert account.availability is Availability.QUARANTINED
        assert account.disposition is AccountDisposition.DEAD
    # Verification is what confirms the verdict, and what lifts it if the number signs in.
    assert _verifications_queued(env) == 1
    assert env["gw"].sent == []


# ------------------------------------------------------------------ the tasks that dial one account


async def test_the_sign_out_of_other_devices_answers_instead_of_failing_three_times(env):
    _seed(env, after_the_code=[])
    _revoked_at_the_connect(env)

    result = await possession.end_other_sessions_task(
        PHONE, owner="worker-test", reason="the hourly sweep found another device"
    )

    assert "revoked" in result["detail"]
    assert _verifications_queued(env) == 1
    _not_leased(env)


async def test_a_clear_answers_instead_of_failing_three_times(env):
    _seed(env, after_the_code=[])
    _revoked_at_the_connect(env)

    result = await scrubbing.scrub_account(PHONE, owner="worker-test")

    assert result["ok"] is False and "revoked" in result["detail"]
    assert _verifications_queued(env) == 1
    _not_leased(env)


async def test_a_cloud_password_reset_answers_instead_of_failing_three_times(env):
    _seed(env, after_the_code=[])
    _revoked_at_the_connect(env)

    result = await cloud_password.reset_task(PHONE, owner="worker-test", reason="the sweep")

    assert result["state"] == "revoked"
    assert _verifications_queued(env) == 1
    _not_leased(env)


async def test_a_chat_scan_answers_instead_of_failing_three_times(env):
    _seed(env, after_the_code=[])
    _revoked_at_the_connect(env)
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        scan_id = conversations.create_scan(session, account.id).id
        session.commit()

    result = await conversations.run_scan(scan_id, owner="worker-test")

    assert result.get("session_dead") is True
    _not_leased(env)


# ------------------------------------------------------------------ what must stay as it was


@pytest.mark.parametrize(
    "task",
    ["sign_out_of_other_devices", "clear", "reset"],
)
async def test_an_exit_that_does_not_answer_is_still_a_failure_to_try_again(env, task):
    """Only Telegram's own word about the session is an answer. A dead exit is not."""
    _seed(env, after_the_code=[])
    env["gw"].accounts[PHONE].connect_error = TelegramError(
        f"Could not connect as {PHONE}: timed out"
    )
    calls = {
        "sign_out_of_other_devices": lambda: possession.end_other_sessions_task(
            PHONE, owner="worker-test", reason="the hourly sweep found another device"
        ),
        "clear": lambda: scrubbing.scrub_account(PHONE, owner="worker-test"),
        "reset": lambda: cloud_password.reset_task(PHONE, owner="worker-test", reason="x"),
    }

    with pytest.raises(TelegramError):
        await calls[task]()

    assert _verifications_queued(env) == 0


async def test_a_reset_refused_because_somebody_else_holds_the_account_leaves_their_hold(env):
    """The reset gives its own lease back when its connect fails. Not anybody else's: a run
    mid-offer on this number holds it, and clearing that is two clients on one session."""
    from app.server.domain.errors import ConflictError
    from app.server.services import verification

    _seed(env, after_the_code=[])
    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        assert verification._acquire_lease(session, account, "run 24")
        session.commit()

    with pytest.raises(ConflictError):
        await cloud_password.reset_task(PHONE, owner="worker-test", reason="the sweep")

    with env["sf"]() as session:
        _, account = _rows_without_an_offer(session)
        assert account.lease_owner == "run 24"
