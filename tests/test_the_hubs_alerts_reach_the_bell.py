"""H-40: the hub's unseen alerts reach the owner's bell on center.

The hub's staff process is stood in for by a function (`hub_staff.read`); the bell reads what the
last look kept and never asks the hub itself.
"""

from __future__ import annotations

import pytest

from app.server.infra import hub_staff
from app.server.infra.db import session_scope
from app.server.schema import ensure_schema
from app.server.services import hub_alerts, notifications


@pytest.fixture
def hub(monkeypatch):
    ensure_schema()
    said: dict = {
        "unseen": 2,
        "items": [{"message": "A limit refused a client: 51 batches today", "created_at": "x"}],
    }
    asked: list = []
    monkeypatch.setattr(hub_staff, "connected", lambda: True)
    monkeypatch.setattr(hub_staff, "read", lambda path, **kw: asked.append((path, kw)) or said)
    return said, asked


def bell() -> list[dict]:
    with session_scope() as session:
        return [n for n in notifications.collect(session) if n["key"] == "hub_alerts"]


def test_unseen_alerts_ring_the_bell_with_the_newest(hub) -> None:
    said, asked = hub
    with session_scope() as session:
        assert hub_alerts.check(session) == {"unseen": 2}

    (notice,) = bell()
    assert notice["title"] == "The hub has 2 alerts nobody has seen"
    assert notice["detail"].startswith("A limit refused a client")
    assert notice["to"] == "/hub/alerts"
    assert asked[0][0] == "alerts" and asked[0][1]["params"]["unseen"] == "true"

    said["unseen"], said["items"] = 0, []
    with session_scope() as session:
        hub_alerts.check(session)
    assert bell() == []


def test_the_bell_never_asks_the_hub_itself(hub) -> None:
    _, asked = hub
    bell()
    assert asked == []


def test_a_copy_without_the_hub_does_nothing(monkeypatch) -> None:
    ensure_schema()
    monkeypatch.setattr(hub_staff, "connected", lambda: False)
    with session_scope() as session:
        assert hub_alerts.check(session) == {"skipped": "the hub is not connected to this copy"}
