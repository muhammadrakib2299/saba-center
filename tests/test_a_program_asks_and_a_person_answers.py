# ruff: noqa: F811 — see the import of `env` below
"""A program asks for a live run; a person says yes or no.

Review §7, item 6 (`docs/REVIEW-2026-11-11.md`) — the half that builds something to knock
on. **D108** closed the door: a key cannot give itself the confirmation a live run needs, so
a program could not start one at all. That is safe and it is not useful. A program that
watches prices is exactly the thing that knows *now is the moment to sell these twelve*.

So it may **ask**. The ask names the buyer and the numbers; the app works out which of them
can be offered right now and records exactly that set. It appears on the bell and under
Settings → API keys, with who asked and what for. A signed-in person approves or refuses
it. Approved, the run is queued as that person's — against the set that was asked for and
nothing else: if the stock has changed in between, the approval fails and says so, as a
confirmation does (**B15**). Unanswered for half an hour, it lapses.

A key cannot approve. A key cannot refuse. A key can ask, and look at what became of it.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

# The end-to-end rig, reused — imported as the top-level module pytest loads it as, never via
# `tests.…` (see `test_sign_out_at_end_of_batch.py`). `env` is a fixture (F811).
from people import a_person
from sqlalchemy import func, select
from test_run_offers_end_to_end import (
    _seed,
    env,  # noqa: F401
)

from app.server.domain.errors import ConflictError
from app.server.domain.states import Availability, TaskState
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, Approval, AuditEvent, Buyer, Task
from app.server.main import create_app
from app.server.services import api_keys, approvals, notifications

A, B = "526862462272", "526862462299"
LOCAL = {"x-requested-with": "tg-sell"}
PROGRAM = "key:price-bot"


def _ask(*phones: str, by: str = PROGRAM, **more) -> int:
    with session_scope() as session:
        return approvals.ask_for_live_run(
            session, requested_by=by, buyer_key="tglion", phones=list(phones or (A,)), **more
        ).id


def _approval(approval_id: int) -> Approval:
    with session_scope() as session:
        row = session.get(Approval, approval_id)
        session.expunge(row)
        return row


def _runs() -> list[dict]:
    with session_scope() as session:
        return [
            dict(task.payload)
            for task in session.scalars(
                select(Task).where(Task.kind == "sell_run", Task.state == TaskState.PENDING)
            )
        ]


def _on_the_bell() -> list[dict]:
    with session_scope() as session:
        return [n for n in notifications.collect(session) if n["key"] == "approvals_waiting"]


def _approve(approval_id: int) -> Approval:
    with session_scope() as session:
        approvals.approve(session, approval_id, person="owner")
    return _approval(approval_id)


# ------------------------------------------------------------------ asking


def test_an_ask_is_written_down_and_starts_nothing(env):
    _seed(env, scripts={A: [], B: []})

    row = _approval(_ask(A, B))

    assert row.state == "pending"
    assert row.requested_by == PROGRAM
    assert sorted(row.payload["phones"]) == [A, B]
    assert "2 numbers" in row.summary and "TG-LioN" in row.summary and PROGRAM in row.summary
    assert _runs() == []


def test_it_is_on_the_bell_with_somewhere_to_answer_it(env):
    _seed(env, scripts={A: []})
    assert _on_the_bell() == []

    _ask()

    (notice,) = _on_the_bell()
    assert notice["count"] == 1
    # The API keys page, where they are listed with Approve and Refuse: a page of its own since
    # 2026-11-19 (D178). It was a tab of App settings.
    assert notice["to"] == "/api-keys"
    assert PROGRAM in notice["detail"]


def test_what_is_asked_for_is_what_can_be_offered_now(env):
    """A number that is held, sold or already with a buyer is not part of the ask — the
    person approves the set that would really go out, not a list with holes in it."""
    _seed(env, scripts={A: [], B: []})
    with session_scope() as session:
        held = session.scalar(select(Account).where(Account.phone == B))
        held.availability = Availability.HELD

    row = _approval(_ask(A, B))

    assert row.payload["phones"] == [A]
    assert "1 number" in row.summary


def test_an_ask_for_nothing_that_can_be_offered_is_refused(env):
    _seed(env, scripts={A: []})
    with session_scope() as session:
        session.scalar(select(Account).where(Account.phone == A)).availability = Availability.HELD

    with pytest.raises(ConflictError):
        _ask(A)


def test_asking_again_for_the_same_thing_is_the_same_ask(env):
    """A program that retries does not fill the bell."""
    _seed(env, scripts={A: []})

    assert _ask(A) == _ask(A)
    assert len(_on_the_bell()) == 1 and _on_the_bell()[0]["count"] == 1


def test_a_buyer_with_live_runs_off_cannot_be_asked_for(env):
    _seed(env, scripts={A: []})
    with session_scope() as session:
        session.scalar(select(Buyer).where(Buyer.key == "tglion")).live_runs_enabled = False

    with pytest.raises(ConflictError):
        _ask(A)


# ------------------------------------------------------------------ answering


def test_approved_the_run_is_queued_for_exactly_what_was_asked(env):
    _seed(env, scripts={A: [], B: []})
    approval_id = _ask(A, B, sign_out_at_end=True)

    row = _approve(approval_id)

    (run,) = _runs()
    assert run["dry_run"] is False
    assert sorted(run["phones"]) == [A, B]
    assert run["confirm_set_hash"] == row.set_hash, "the run is not bound to the set asked for"
    assert run["sign_out_at_end"] is True
    assert (row.state, row.decided_by) == ("approved", "owner")
    assert row.result["task_id"]
    assert _on_the_bell() == []


def test_the_trail_says_who_asked_and_who_said_yes(env):
    _seed(env, scripts={A: []})
    approval_id = _ask(A)
    _approve(approval_id)

    with session_scope() as session:
        trail = {
            row.action: row
            for row in session.scalars(
                select(AuditEvent).where(AuditEvent.entity_type == "approval")
            )
        }
    assert set(trail) == {"approval.asked", "approval.approved"}
    assert trail["approval.asked"].actor == PROGRAM
    assert trail["approval.approved"].actor == "owner"
    assert trail["approval.approved"].after["requested_by"] == PROGRAM


def test_refused_nothing_is_queued_and_the_reason_is_kept(env):
    _seed(env, scripts={A: []})
    approval_id = _ask(A)

    with session_scope() as session:
        approvals.refuse(session, approval_id, person="owner", reason="not at this price")

    row = _approval(approval_id)
    assert (row.state, row.decided_by, row.note) == ("refused", "owner", "not at this price")
    assert _runs() == [] and _on_the_bell() == []


def test_an_answer_is_given_once(env):
    _seed(env, scripts={A: []})
    approval_id = _ask(A)
    _approve(approval_id)

    with session_scope() as session, pytest.raises(ConflictError):
        approvals.approve(session, approval_id, person="owner")
    with session_scope() as session, pytest.raises(ConflictError):
        approvals.refuse(session, approval_id, person="owner", reason="")

    assert len(_runs()) == 1


def test_stock_that_changed_since_the_ask_fails_the_approval(env):
    """The person is approving a list. If it is no longer that list, it is not approved —
    the rule a confirmation has always had (**B15**) — and the row says what happened."""
    _seed(env, scripts={A: [], B: []})
    approval_id = _ask(A, B)
    with session_scope() as session:
        session.scalar(select(Account).where(Account.phone == B)).availability = Availability.HELD

    row = _approve(approval_id)

    assert row.state == "failed"
    assert "changed" in row.note
    assert _runs() == []


def test_an_ask_nobody_answers_lapses(env):
    _seed(env, scripts={A: []})
    approval_id = _ask(A)
    with session_scope() as session:
        session.get(Approval, approval_id).expires_at = utcnow() - timedelta(seconds=1)

    assert _on_the_bell() == []
    with session_scope() as session, pytest.raises(ConflictError):
        approvals.approve(session, approval_id, person="owner")
    assert _approval(approval_id).state == "expired"
    assert _runs() == []


# ------------------------------------------------------------------ through the door


@pytest.fixture
def client(env) -> TestClient:
    _seed(env, scripts={A: []})
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


def _key(*scopes: str) -> dict[str, str]:
    with session_scope() as session:
        token = api_keys.mint(session, name=f"bot-{len(scopes)}", scopes=list(scopes)).token
    return {**LOCAL, "x-api-key": token}


def test_a_key_asks_and_then_looks(client):
    seller = _key("sell.run")

    asked = client.post(
        "/api/v1/approvals/live-run",
        headers=seller,
        json={"buyer": "tglion", "phones": [A], "note": "TH is at its week's high"},
    )

    assert asked.status_code == 201, asked.text
    body = asked.json()
    assert (body["state"], body["count"], body["buyer"]) == ("pending", 1, "tglion")
    assert body["requested_by"].startswith("key:")
    assert "week's high" in body["summary"]
    assert A not in asked.text, "the whole number is in an answer the bell also shows"

    looked = client.get(f"/api/v1/approvals/{body['id']}", headers=seller)
    assert looked.status_code == 200 and looked.json()["state"] == "pending"


def test_a_key_without_the_permission_to_sell_cannot_ask(client):
    answer = client.post(
        "/api/v1/approvals/live-run", headers=_key(), json={"buyer": "tglion", "phones": [A]}
    )

    assert answer.status_code == 403


def test_a_key_can_neither_approve_nor_refuse(client):
    """Whatever it holds. The answer is a person's — that is the whole of the rail."""
    seller = _key("sell.run")
    asked = client.post(
        "/api/v1/approvals/live-run", headers=seller, json={"buyer": "tglion", "phones": [A]}
    ).json()

    approved = client.post(f"/api/v1/approvals/{asked['id']}/approve", headers=seller)
    refused = client.post(f"/api/v1/approvals/{asked['id']}/refuse", headers=seller, json={})

    assert (approved.status_code, refused.status_code) == (403, 403)
    assert _approval(asked["id"]).state == "pending"
    assert _runs() == []


def test_the_refusal_at_the_run_door_says_where_to_ask(client):
    answer = client.post(
        "/api/v1/sell/runs",
        headers=_key("sell.run"),
        json={"buyer": "tglion", "phones": [A], "dry_run": False},
    )

    assert answer.status_code == 409 and answer.json()["code"] == "approval.required"
    assert "/api/v1/approvals/live-run" in answer.json()["detail"]


def test_a_persons_yes_through_the_route(client):
    """The route's own function, called as the person it is for."""
    from app.server.api.routes.approvals import approve_request

    approval_id = _ask(A)

    with session_scope() as session:
        out = approve_request(approval_id, session=session, principal=a_person())

    assert (out.state, out.decided_by) == ("approved", "owner")
    assert out.task_id and len(_runs()) == 1


def test_the_document_says_who_may_do_what(client):
    document = client.app.openapi()["paths"]

    assert document["/api/v1/approvals/live-run"]["post"]["x-person-only"] is False
    assert document["/api/v1/approvals/live-run"]["post"]["x-permissions"] == ["sell.run"]
    assert document["/api/v1/approvals/{approval_id}/approve"]["post"]["x-person-only"] is True
    assert document["/api/v1/approvals/{approval_id}/refuse"]["post"]["x-person-only"] is True


def test_the_list_shows_what_is_waiting_first(client):
    first = _ask(A)
    with session_scope() as session:
        approvals.refuse(session, first, person="owner", reason="")
    waiting = _ask(A)

    listed = client.get("/api/v1/approvals", headers=_key()).json()

    assert [row["id"] for row in listed][:2] == [waiting, first]
    assert [row["state"] for row in listed][:2] == ["pending", "refused"]
    with session_scope() as session:
        assert session.scalar(select(func.count(Approval.id))) == 2
