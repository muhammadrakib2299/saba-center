"""H-41: center keeps the hub's daily anchors, once each, and says so when the hub changes one.

The hub's staff process is stood in for by a function (`hub_staff.read`), the owner's webhook by
an `httpx.MockTransport`; center's own database is the test's.
"""

from __future__ import annotations

import json

import httpx
import pytest
from sqlalchemy import select

from app.server.config import get_settings
from app.server.infra import hub_staff
from app.server.infra.db import session_scope
from app.server.infra.models import AuditEvent, HubAnchor
from app.server.schema import ensure_schema
from app.server.services import hub_anchors, notifications

ONE = {"day": "2026-11-23", "chain_seq": 10, "chain_hash": "a" * 64}
TWO = {"day": "2026-11-24", "chain_seq": 25, "chain_hash": "b" * 64}


@pytest.fixture
def hub(monkeypatch):
    ensure_schema()
    said: dict = {"items": [TWO, ONE]}
    monkeypatch.setattr(hub_staff, "connected", lambda: True)
    monkeypatch.setattr(hub_staff, "read", lambda path, **kwargs: said)
    yield said
    hub_anchors.use_transport_for_tests(None)


def turn() -> dict:
    with session_scope() as session:
        return hub_anchors.copy(session)


def test_each_anchor_is_kept_once(hub) -> None:
    assert turn() == {"kept": 2, "changed": 0, "sent": 0}
    assert turn() == {"kept": 0, "changed": 0, "sent": 0}
    with session_scope() as session:
        kept = {
            row.day: (row.chain_seq, row.chain_hash) for row in session.scalars(select(HubAnchor))
        }
    assert kept == {"2026-11-23": (10, "a" * 64), "2026-11-24": (25, "b" * 64)}


def test_a_changed_anchor_is_written_beside_the_first_and_rings_the_bell(hub) -> None:
    turn()
    hub["items"] = [{**ONE, "chain_hash": "c" * 64}]

    assert turn()["changed"] == 1

    with session_scope() as session:
        row = session.get(HubAnchor, "2026-11-23")
        assert (row.chain_hash, row.changed_hash) == ("a" * 64, "c" * 64)
        actions = list(session.scalars(select(AuditEvent.action)))
        notices = notifications.collect(session)
    assert "hub.anchor_changed" in actions
    assert any(
        notice["title"] == "The hub's log was changed after it was anchored" for notice in notices
    )


def test_new_anchors_go_to_the_owners_place_off_the_server_once(hub, monkeypatch) -> None:
    sent: list[dict] = []
    hub_anchors.use_transport_for_tests(
        httpx.MockTransport(
            lambda request: sent.append(json.loads(request.content)) or httpx.Response(200)
        )
    )
    monkeypatch.setenv("TGSELL_HUB_ANCHOR_WEBHOOK", "https://hooks.example.test/anchors")
    get_settings.cache_clear()

    assert turn()["sent"] == 2
    assert turn()["sent"] == 0
    assert [item["day"] for item in sent] == ["2026-11-23", "2026-11-24"]


def test_a_webhook_that_is_not_https_is_never_used(hub, monkeypatch) -> None:
    sent: list[httpx.Request] = []
    hub_anchors.use_transport_for_tests(
        httpx.MockTransport(lambda request: sent.append(request) or httpx.Response(200))
    )
    monkeypatch.setenv("TGSELL_HUB_ANCHOR_WEBHOOK", "http://hooks.example.test/anchors")
    get_settings.cache_clear()

    assert turn()["sent"] == 0
    assert sent == []


def test_a_copy_without_the_hub_does_nothing(monkeypatch) -> None:
    ensure_schema()
    monkeypatch.setattr(hub_staff, "connected", lambda: False)
    assert turn() == {"skipped": "the hub is not connected to this copy"}
