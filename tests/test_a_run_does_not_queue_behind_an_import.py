"""A run the operator is standing over must not wait for a folder to finish verifying.

The operator ticked one number, pressed **Sell**, chose **Dry run**, and was told *"Dry run
started"*. Nothing happened for a quarter of an hour. Four `sell_run` tasks sat `pending` with
`attempts = 0` and `sell_runs` was empty — the run had never begun.

Nothing was broken. `POST /runs` enqueues a task; the worker creates the run when it claims
it, and the claim order put that task behind an import's backlog: **15 `verify_account` and 17
`reproxy_and_verify`**, each dialling a SOCKS5 exit with a 45-second timeout. The queue was
doing exactly what it was told.

What was wrong is what it had been told. `INTERACTIVE_KINDS` exists precisely for this — its
own comment says *"tasks a person is watching a spinner for"* — and `sell_run`, the one an
operator watches hardest, was not in it. The console makes it worse in the honest way: it
opens on the run once the run exists, so while the task waits there is nothing to look at.
"""

from __future__ import annotations

from app.server.infra.db import session_scope
from app.server.worker import INTERACTIVE_KINDS, claim_one, enqueue


def test_a_sell_run_is_claimed_before_an_import_backlog(data_dir) -> None:
    """The operator's exact queue: an import's sweep, then the run they pressed Sell for."""
    with session_scope() as session:
        # What an import leaves behind, and what the run had to wait for.
        for index in range(15):
            enqueue(session, "verify_account", {"phone": f"3800000000{index:02d}"})
        for index in range(17):
            enqueue(session, "reproxy_and_verify", {"phone": f"3810000000{index:02d}"})
        # Pressed last, and still the one a person is standing over.
        run_task = enqueue(session, "sell_run", {"buyer": "tg_get2", "dry_run": True})
        run_id = run_task.id

    with session_scope() as session:
        claimed = claim_one(session, owner="test")
        assert claimed is not None
        assert claimed.id == run_id, (
            f"the run queued behind the import again: claimed {claimed.kind} instead"
        )


def test_the_other_watched_kinds_keep_their_place(data_dir) -> None:
    """Adding one must not demote the two that were already there."""
    assert set(INTERACTIVE_KINDS) >= {"read_login_code", "settle_offer", "sell_run"}

    with session_scope() as session:
        enqueue(session, "check_proxies", {})
        code_task = enqueue(session, "read_login_code", {"phone": "380000000000"})
        enqueue(session, "sell_run", {"buyer": "tg_get2"})
        code_id = code_task.id

    with session_scope() as session:
        # Among equals the oldest still wins, so the code read — queued first — goes first.
        claimed = claim_one(session, owner="test")
        assert claimed.id == code_id


def test_scheduled_work_still_runs_when_nobody_is_waiting(data_dir) -> None:
    """The priority is an ordering, not a gate: background work is not starved."""
    with session_scope() as session:
        sweep = enqueue(session, "verify_sweep", {})
        sweep_id = sweep.id

    with session_scope() as session:
        claimed = claim_one(session, owner="test")
        assert claimed is not None and claimed.id == sweep_id


def test_pressing_sell_twice_does_not_queue_two_runs(client, data_dir) -> None:
    """Four identical dry runs is what a silent screen produces.

    The operator pressed *Dry run* four times because nothing visibly happened, and got four
    `sell_run` tasks over the same number. The queue jump above is why the first one now
    starts; this is the guard that should have been there regardless — `settle_offer`, three
    lines above it in the same file, has had one since it was written.
    """
    from app.server.services.buyers import seed_buyers
    from tests.conftest import TEST_PASSPHRASE

    headers = {"X-Requested-With": "tg-sell"}
    client.post("/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=headers)
    with session_scope() as session:
        seed_buyers(session)

    body = {"buyer": "tg_get2", "phones": ["5926270412"], "dry_run": True, "limit": 1}
    first = client.post("/api/v1/sell/runs", json=body, headers=headers)
    assert first.status_code == 202, first.text

    second = client.post("/api/v1/sell/runs", json=body, headers=headers)
    assert second.status_code == 409, second.text
    assert second.json()["code"] == "run.already_queued"

    # A different number is a different run, and is not blocked by the first.
    other = client.post(
        "/api/v1/sell/runs",
        json={**body, "phones": ["5926270999"]},
        headers=headers,
    )
    assert other.status_code == 202, other.text


def test_a_finished_run_never_blocks_the_next_one(client, data_dir) -> None:
    """Only work that has not run yet can block new work.

    An idempotency key would have matched for ever, including against runs finished hours
    ago — and a deliberate re-offer of the same number is a thing B6 reserves to the operator.
    """
    from sqlalchemy import select as _select

    from app.server.domain.states import TaskState
    from app.server.infra.models import Task
    from app.server.services.buyers import seed_buyers
    from tests.conftest import TEST_PASSPHRASE

    headers = {"X-Requested-With": "tg-sell"}
    client.post("/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=headers)
    with session_scope() as session:
        seed_buyers(session)

    body = {"buyer": "tg_get2", "phones": ["5926270412"], "dry_run": True, "limit": 1}
    assert client.post("/api/v1/sell/runs", json=body, headers=headers).status_code == 202

    # The worker finishes it.
    with session_scope() as session:
        task = session.scalar(_select(Task).where(Task.kind == "sell_run"))
        task.state = TaskState.DONE

    assert client.post("/api/v1/sell/runs", json=body, headers=headers).status_code == 202
