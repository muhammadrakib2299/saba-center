"""A first sync is reported by the tasks it queued, one for each of its stages.

Found by the review of the installed app's first run (2026-11-25, S13): nothing in ``tests/``
asked for a first sync. ``POST /sellers/{phone}/first-sync`` queues the work a freshly connected
account needs and answers with the tasks' ids; the screen polls ``GET`` with those ids and draws
one stage per kind (``features/profile/firstSync.ts``, whose node tests hold the drawing and that
it draws every kind queued here, in this order). Polling by id is the point: "the latest task of
this kind" would report an hourly price pull as this account's first sync (``FirstSyncOut``).

Held here: one task per kind in ``FIRST_SYNC_KINDS``, in that order, each still to run, the scan's
naming the scan row it fills; the states asked for, in the order asked, with a task's own error;
ids that are not tasks, or not numbers, left out; the request on the audit log with its tasks
and no phone number; an account that is not here, and a key that may not connect accounts,
refused.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.server.api.routes.sellers import FIRST_SYNC_KINDS
from app.server.domain.states import ConversationScanStatus, TaskState
from app.server.infra.db import session_scope
from app.server.infra.models import AuditEvent, ConversationScan, SellerAccount, Task
from app.server.main import create_app
from app.server.schema import ensure_schema

LOCAL = {"x-requested-with": "tg-sell"}
PHONE = "8801711000001"


@pytest.fixture
def client() -> TestClient:
    ensure_schema()
    with session_scope() as session:
        session.add(SellerAccount(phone=PHONE, label="the operator's own", authorized=True))
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


def _key(*scopes: str) -> dict[str, str]:
    from app.server.services import api_keys

    with session_scope() as session:
        token = api_keys.mint(session, name=f"k{len(scopes)}", scopes=list(scopes)).token
    return {**LOCAL, "x-api-key": token}


def _start(client: TestClient) -> list[dict]:
    answer = client.post(f"/api/v1/sellers/{PHONE}/first-sync", headers=_key("sellers.manage"))
    assert answer.status_code == 202, answer.text
    return answer.json()["tasks"]


def _poll(client: TestClient, tasks: str) -> list[dict]:
    answer = client.get(
        f"/api/v1/sellers/{PHONE}/first-sync", params={"tasks": tasks}, headers=_key()
    )
    assert answer.status_code == 200, answer.text
    return answer.json()["tasks"]


def test_one_task_for_each_stage_in_the_order_shown(client):
    tasks = _start(client)

    assert [task["kind"] for task in tasks] == list(FIRST_SYNC_KINDS)
    assert {task["state"] for task in tasks} == {"pending"}, "queued, none run yet"
    assert len({task["id"] for task in tasks}) == len(tasks)
    with session_scope() as session:
        scan = session.scalar(select(ConversationScan))
        assert scan is not None and scan.status == ConversationScanStatus.PENDING
        scan_task = session.get(
            Task, tasks[FIRST_SYNC_KINDS.index("seller_conversation_scan")]["id"]
        )
        assert scan_task.payload["scan_id"] == scan.id, (
            "the scan task fills the scan row made for it"
        )


def test_the_poll_reports_the_tasks_asked_for_in_the_order_asked(client):
    ids = [task["id"] for task in _start(client)]
    # The worker took the account check and finished it, gave up on the scan with its reason,
    # and is reading the history; the rest wait their turn.
    with session_scope() as session:
        session.get(Task, ids[0]).state = TaskState.DONE
        scan = session.get(Task, ids[1])
        scan.state = TaskState.DEAD
        scan.last_error = "Telegram asked us to wait 480 s"
        session.get(Task, ids[2]).state = TaskState.LEASED

    reported = _poll(client, ",".join(map(str, ids)))

    assert [(task["kind"], task["state"], task["error"]) for task in reported] == [
        ("seller_sync", "done", None),
        ("seller_conversation_scan", "dead", "Telegram asked us to wait 480 s"),
        ("seller_history_sync", "leased", None),
        ("sync_prices_all", "pending", None),
        ("sync_buyer_books", "pending", None),
    ]
    backwards = _poll(client, ",".join(map(str, reversed(ids))))
    assert [task["id"] for task in backwards] == list(reversed(ids))


def test_ids_that_are_not_tasks_are_left_out(client):
    ids = [task["id"] for task in _start(client)]

    reported = _poll(client, f"{ids[0]},999999,abc,,-3,{ids[1]}")

    assert [task["id"] for task in reported] == [ids[0], ids[1]]
    assert _poll(client, "") == []


def test_the_request_is_on_the_audit_log_with_its_tasks(client):
    ids = [task["id"] for task in _start(client)]

    with session_scope() as session:
        event = session.scalar(
            select(AuditEvent).where(AuditEvent.action == "seller.first_sync_requested")
        )
    assert event is not None
    assert event.after["tasks"] == ids
    assert PHONE not in str(event.after), "the number is masked on the log"


def test_an_account_that_is_not_here_is_refused(client):
    answer = client.post("/api/v1/sellers/8801799999999/first-sync", headers=_key("sellers.manage"))

    assert answer.status_code == 404


def test_a_key_that_may_not_connect_accounts_is_refused_and_queues_nothing(client):
    answer = client.post(f"/api/v1/sellers/{PHONE}/first-sync", headers=_key())

    assert answer.status_code == 403
    with session_scope() as session:
        queued = session.scalar(
            select(func.count(Task.id)).where(Task.kind.in_(list(FIRST_SYNC_KINDS)))
        )
    assert queued == 0
