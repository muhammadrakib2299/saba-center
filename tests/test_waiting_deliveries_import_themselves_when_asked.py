"""Waiting deliveries are imported automatically, when Site Settings say so (D216).

A partner's program delivers with an import key; the delivery waits on the Imports page until a
person presses *Accept & Import*. The owner asked for the waiting ones to be imported without
that (todo.md, 2026-11-23: *auto-import of waiting deliveries*). The ``delivery_sweep`` does it,
every five minutes while the vault is open, through the button's own steps. It is off by
default, and it takes only what a program sent with a key, never a delivery whose import
stopped, and never one the importer refused before.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.server import jobs, lanes, worker
from app.server.domain.errors import ValidationError
from app.server.infra.db import session_scope
from app.server.infra.models import AuditEvent, Task
from app.server.schema import ensure_schema
from app.server.services import app_settings, delivery_sweep, incoming_deliveries

SWITCH = "import_deliveries_automatically"


@pytest.fixture(autouse=True)
def _schema() -> None:
    ensure_schema()


@pytest.fixture
def staged(monkeypatch, tmp_path: Path) -> dict[str, Any]:
    """Deliveries as the staging area would list them (newest first), with the accept step and
    the manifest writes recorded instead of done."""
    state: dict[str, Any] = {
        "listed": [],
        "accepted": [],
        "tasks": {},
        "refused": {},
        "fail": set(),
    }

    def listed(*, status: str | None = None) -> list[dict[str, Any]]:
        return [m for m in state["listed"] if status is None or m["status"] == status]

    def accept(delivery_id: str, *, actor: str) -> tuple[dict[str, Any], Path]:
        if delivery_id in state["fail"]:
            raise ValidationError("That folder holds no account the importer can take.")
        state["accepted"].append((delivery_id, actor))
        manifest = next(m for m in state["listed"] if m["id"] == delivery_id)
        return manifest, tmp_path / f"upload_{delivery_id}"

    monkeypatch.setattr(incoming_deliveries, "list_incoming_deliveries", listed)
    monkeypatch.setattr(incoming_deliveries, "extract_and_accept_delivery", accept)
    monkeypatch.setattr(
        incoming_deliveries, "mark_delivery_task", lambda d, t: state["tasks"].__setitem__(d, t)
    )
    monkeypatch.setattr(
        incoming_deliveries, "mark_auto_refused", lambda d, r: state["refused"].__setitem__(d, r)
    )
    monkeypatch.setattr(delivery_sweep.secret_box, "_dek", b"k" * 32)
    return state


def delivery(n: int, **over: Any) -> dict[str, Any]:
    return {
        "id": f"d{n}",
        "status": "pending",
        "sender": "key:Partner (importer)",
        "note": f"batch {n}",
        "received_at": f"2026-11-24T0{n}:00:00Z",
        "stopped_at": None,
        **over,
    }


def _set(value: bool) -> None:
    with session_scope() as session:
        app_settings.set_value(session, SWITCH, value)


def _sweep() -> dict[str, Any]:
    with session_scope() as session:
        return delivery_sweep.sweep(session)


@pytest.fixture(autouse=True)
def _off_again():
    yield
    _set(False)


def test_it_is_off_by_default_and_does_nothing_then(staged) -> None:
    staged["listed"] = [delivery(1)]
    assert app_settings.value(SWITCH) is False

    assert _sweep()["skipped"] == "switched off"
    assert staged["accepted"] == []
    assert jobs.enabled("delivery_sweep") is False


def test_on_it_imports_what_a_key_sent_oldest_first_as_the_button_does(staged) -> None:
    _set(True)
    # Listed newest first, as the staging area lists them.
    staged["listed"] = [delivery(3), delivery(2), delivery(1)]

    done = _sweep()

    assert [d for d, _ in staged["accepted"]] == ["d1", "d2", "d3"]
    assert all(actor == delivery_sweep.ACTOR for _, actor in staged["accepted"])
    assert len(done["accepted"]) == 3
    with session_scope() as session:
        for item in done["accepted"]:
            task = session.get(Task, item["task_id"])
            assert task.kind == "import_path"
            assert task.payload["verify_after"] is True
            assert task.payload["check_proxies"] is True
            assert staged["tasks"][item["delivery_id"]] == task.id
        events = session.query(AuditEvent).filter_by(action="import.delivery_accepted").all()
        assert {e.actor for e in events[-3:]} == {delivery_sweep.ACTOR}
    assert jobs.enabled("delivery_sweep") is True


def test_a_few_per_pass(staged) -> None:
    _set(True)
    staged["listed"] = [delivery(n) for n in range(9, 0, -1)]

    _sweep()

    assert len(staged["accepted"]) == delivery_sweep.PER_PASS


@pytest.mark.parametrize(
    "left",
    [
        delivery(1, sender="admin"),  # sent from this app's own page, by a person
        delivery(1, stopped_at="2026-11-24T05:00:00Z"),  # its import stopped part way
        delivery(1, auto_refused={"at": "x", "reason": "y"}),  # refused before
        delivery(1, status="accepted"),
    ],
)
def test_what_it_leaves_for_a_person(staged, left) -> None:
    _set(True)
    staged["listed"] = [left]

    _sweep()

    assert staged["accepted"] == []


def test_a_refusal_is_written_down_and_not_tried_again(staged) -> None:
    _set(True)
    staged["listed"] = [delivery(2), delivery(1)]
    staged["fail"] = {"d1"}

    done = _sweep()

    assert done["refused"] == ["d1"]
    assert "holds no account" in staged["refused"]["d1"]
    assert [d for d, _ in staged["accepted"]] == ["d2"], "one refusal does not stop the rest"


def test_it_is_scheduled_switched_and_laned_like_the_other_sweeps() -> None:
    job = next(job for job in jobs.JOBS if job.kind == "delivery_sweep")
    assert job.needs_vault is True
    assert jobs.SWITCHES["delivery_sweep"] == SWITCH
    assert lanes.lane_of("delivery_sweep").name == "maintenance"
    assert "delivery_sweep" in worker._handlers
