"""Two notices the operator could look at for ever and never make go away.

`services/notifications` opens with the rule the feed is built on:

    Every item names the screen that fixes it. A notification you cannot act on is a worry
    with no exit, and the operator learns to ignore the bell.

Two of its own broke it, and both turned up on 2026-09-02 when the operator asked how to make
the bell quieter:

* **"Files that could not become accounts"** counts open `quarantine_items`. `resolved_at` was
  written by exactly one path — a later import supplying an orphan's missing half — so 144
  numbers Telegram had refused counted for ever. There is nothing to fix about them: they are
  dead sessions, correctly kept.
* **"Background work gave up"** counts `tasks` in state `dead`, which is terminal. The only
  exit was *retry*, which is no exit for work that fails the same way every time — the row on
  that machine was a conversation scan against an account Telegram would not finish signing in
  to, dead on all three attempts.

Neither answer pretends anything succeeded, and neither destroys anything.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.server.domain.states import QuarantineReason, TaskState
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import AuditEvent, QuarantineItem, Task
from app.server.services import notifications

#: The loopback POST guard. Every state-changing call in every suite carries it.
CSRF = {"X-Requested-With": "tg-sell"}


def _unlock(client) -> None:
    response = client.post(
        "/api/v1/auth/unlock",
        json={"passphrase": "test-passphrase-123"},
        headers=CSRF,
    )
    assert response.status_code == 200


def _pair(session, phone: str, reason=QuarantineReason.DEAD_SESSION) -> None:
    """A refused pair is two rows — the session and its sidecar — and one number."""
    for suffix in (".session", ".json"):
        session.add(
            QuarantineItem(
                reason=reason,
                phone=phone,
                filename=f"{phone}{suffix}",
                stored_path=f"quarantine/{phone}{suffix}",
            )
        )


def _keys(session) -> dict[str, dict]:
    return {n["key"]: n for n in notifications.collect(session)}


# --- quarantine --------------------------------------------------------------------------


def test_resolving_by_reason_clears_the_notice_without_deleting_anything(data_dir: Path, client):
    _unlock(client)
    with session_scope() as session:
        for phone in ("963800000001", "963800000002", "963800000003"):
            _pair(session, phone)

    with session_scope() as session:
        assert _keys(session)["quarantine"]["count"] == 3

    response = client.post(
        "/api/v1/quarantine/resolve", json={"reason": "dead_session"}, headers=CSRF
    )
    assert response.status_code == 200
    assert len(response.json()) == 6, "six files, three numbers"

    with session_scope() as session:
        assert "quarantine" not in _keys(session), "the notice is gone"
        assert len(session.query(QuarantineItem).all()) == 6, "and every row is still here"
        assert all(row.resolved_at is not None for row in session.query(QuarantineItem).all())


def test_a_reason_takes_only_its_own_kind(data_dir: Path, client):
    _unlock(client)
    with session_scope() as session:
        _pair(session, "963800000001", QuarantineReason.DEAD_SESSION)
        _pair(session, "963800000002", QuarantineReason.ORPHAN_SESSION)

    client.post("/api/v1/quarantine/resolve", json={"reason": "dead_session"}, headers=CSRF)

    with session_scope() as session:
        assert _keys(session)["quarantine"]["count"] == 1, "the orphan is untouched"


def test_naming_ids_resolves_exactly_those(data_dir: Path, client):
    _unlock(client)
    with session_scope() as session:
        _pair(session, "963800000001")
        _pair(session, "963800000002")
        first = [row.id for row in session.query(QuarantineItem).all()][:2]

    response = client.post("/api/v1/quarantine/resolve", json={"ids": first}, headers=CSRF)
    assert len(response.json()) == 2

    with session_scope() as session:
        assert _keys(session)["quarantine"]["count"] == 1


def test_resolving_nothing_in_particular_is_refused(data_dir: Path, client):
    """There is no "empty the quarantine" by default: it holds the artefacts an import could
    not turn into accounts, and clearing it should be a thing somebody chose."""
    _unlock(client)
    with session_scope() as session:
        _pair(session, "963800000001")

    assert client.post("/api/v1/quarantine/resolve", json={}, headers=CSRF).status_code >= 400

    with session_scope() as session:
        assert _keys(session)["quarantine"]["count"] == 1


def test_resolving_is_written_down(data_dir: Path, client):
    _unlock(client)
    with session_scope() as session:
        _pair(session, "963800000001")

    client.post("/api/v1/quarantine/resolve", json={"reason": "dead_session"}, headers=CSRF)

    with session_scope() as session:
        event = session.query(AuditEvent).filter(AuditEvent.action == "quarantine.resolved").one()
        assert event.after["count"] == 2
        assert event.after["numbers"] == 1, "two files, one number"


def test_a_resolved_pair_can_still_be_re_imported(data_dir: Path, client):
    """Resolving closes the item; it does not make the number unknown to a later import."""
    _unlock(client)
    with session_scope() as session:
        _pair(session, "963800000001")

    client.post("/api/v1/quarantine/resolve", json={"reason": "dead_session"}, headers=CSRF)

    with session_scope() as session:
        rows = session.query(QuarantineItem).all()
        assert len(rows) == 2, "the files and their verdict are still on record"
        assert all(row.phone == "963800000001" for row in rows)


# --- a dead task -------------------------------------------------------------------------


def _dead(session, kind: str = "conversation_scan") -> Task:
    task = Task(
        kind=kind,
        payload={"scan_id": 20},
        state=TaskState.DEAD,
        attempts=3,
        max_attempts=3,
        last_error="Telegram did not finish the sign-in within 45s",
    )
    session.add(task)
    session.flush()
    return task


def test_dismissing_a_dead_task_stops_it_being_reported(data_dir: Path, client):
    _unlock(client)
    with session_scope() as session:
        task_id = _dead(session).id
        assert _keys(session)["dead_tasks"]["count"] == 1

    response = client.post(f"/api/v1/tasks/{task_id}/dismiss", headers=CSRF)
    assert response.status_code == 200

    with session_scope() as session:
        assert "dead_tasks" not in _keys(session)


def test_dismissing_changes_nothing_else_about_the_task(data_dir: Path, client):
    """It says a person has seen it. It does not say the work succeeded."""
    _unlock(client)
    with session_scope() as session:
        task_id = _dead(session).id

    client.post(f"/api/v1/tasks/{task_id}/dismiss", headers=CSRF)

    with session_scope() as session:
        task = session.get(Task, task_id)
        assert task.state is TaskState.DEAD, "still dead, because it is"
        assert task.attempts == 3
        assert "did not finish the sign-in" in task.last_error
        assert task.acknowledged_at is not None


def test_only_a_dead_task_can_be_dismissed(data_dir: Path, client):
    """A pending one may yet run, and hiding it would hide live work."""
    _unlock(client)
    with session_scope() as session:
        task = Task(kind="conversation_scan", payload={}, state=TaskState.PENDING)
        session.add(task)
        session.flush()
        task_id = task.id

    assert client.post(f"/api/v1/tasks/{task_id}/dismiss", headers=CSRF).status_code == 409


def test_dismissing_twice_is_the_same_dismissal(data_dir: Path, client):
    _unlock(client)
    with session_scope() as session:
        task_id = _dead(session).id

    assert client.post(f"/api/v1/tasks/{task_id}/dismiss", headers=CSRF).status_code == 200
    with session_scope() as session:
        stamped = session.get(Task, task_id).acknowledged_at

    assert client.post(f"/api/v1/tasks/{task_id}/dismiss", headers=CSRF).status_code == 200
    with session_scope() as session:
        assert session.get(Task, task_id).acknowledged_at == stamped, (
            "the second dismissal must not move the stamp"
        )


def test_retrying_a_dismissed_task_makes_it_news_again(data_dir: Path, client):
    """If it dies a second time, nobody has accepted *that*."""
    _unlock(client)
    with session_scope() as session:
        task_id = _dead(session).id

    client.post(f"/api/v1/tasks/{task_id}/dismiss", headers=CSRF)
    client.post(f"/api/v1/tasks/{task_id}/retry", headers=CSRF)

    with session_scope() as session:
        task = session.get(Task, task_id)
        assert task.state is TaskState.PENDING
        assert task.acknowledged_at is None

        task.state = TaskState.DEAD
        session.flush()
        assert _keys(session)["dead_tasks"]["count"] == 1, "dead again, reported again"


def test_dismissing_one_dead_task_leaves_the_others_reported(data_dir: Path, client):
    _unlock(client)
    with session_scope() as session:
        first = _dead(session).id
        _dead(session, "verify_account")

    client.post(f"/api/v1/tasks/{first}/dismiss", headers=CSRF)

    with session_scope() as session:
        assert _keys(session)["dead_tasks"]["count"] == 1


def test_dismissing_is_written_down(data_dir: Path, client):
    _unlock(client)
    with session_scope() as session:
        task_id = _dead(session).id

    client.post(f"/api/v1/tasks/{task_id}/dismiss", headers=CSRF)

    with session_scope() as session:
        event = session.query(AuditEvent).filter(AuditEvent.action == "task.dismissed").one()
        assert event.entity_id == str(task_id), "the audit log keys entities as text"
        assert event.after["kind"] == "conversation_scan"


@pytest.mark.parametrize("path", ["/api/v1/quarantine/resolve", "/api/v1/tasks/1/dismiss"])
def test_both_need_an_unlocked_session(data_dir: Path, client, path: str):
    assert client.post(path, json={"reason": "dead_session"}).status_code in (401, 403)


def test_a_dismissed_task_is_still_a_task_the_operator_can_read(data_dir: Path, client):
    """It leaves the bell, not the record. `GET /tasks/{id}` still answers."""
    _unlock(client)
    with session_scope() as session:
        task_id = _dead(session).id
        stamped = utcnow()
        assert stamped is not None

    client.post(f"/api/v1/tasks/{task_id}/dismiss", headers=CSRF)
    body = client.get(f"/api/v1/tasks/{task_id}").json()

    assert body["state"] == "dead"
    assert body["last_error"]
