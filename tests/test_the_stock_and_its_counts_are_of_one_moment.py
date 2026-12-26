"""The Inventory list brings the counts it is held against, read in the same moment.

The page asked for its rows and for the counts over them in two requests. While an import or a
health scan moved the stock, the two were answers of two moments, so the page said *Totals do not
reconcile; bulk actions paused* for most of a large import, over figures that were both right
(``todo.md`` §50; ``bugs.md``, 2026-12-23).
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.server.api.deps import require_operator
from app.server.domain.states import Availability, Liveness
from app.server.infra.db import session_scope
from app.server.infra.models import Account
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import inventory


def _account(n: int) -> Account:
    return Account(
        phone=f"57300123{n:04d}",
        vault_path=f"57300123{n:04d}",
        country_iso="CO",
        availability=Availability.SELLABLE,
        liveness=Liveness.ALIVE,
    )


@pytest.fixture
def client():
    ensure_schema()
    with session_scope() as session:
        session.add_all([_account(1), _account(2)])
    app = create_app()
    app.dependency_overrides[require_operator] = lambda: "operator"
    return TestClient(app, base_url="http://127.0.0.1:8765")


def test_the_counts_are_there_when_asked_for_and_not_otherwise(client) -> None:
    asked = client.get("/api/v1/accounts", params={"with_counts": True}).json()
    assert asked["total"] == 2
    assert asked["counts"] == client.get("/api/v1/accounts/stats").json()
    assert client.get("/api/v1/accounts").json()["counts"] is None


def test_an_account_that_arrives_between_the_two_is_in_neither(client, monkeypatch) -> None:
    listed = inventory.list_accounts

    def and_then_one_arrives(session, *args, **more):
        answer = listed(session, *args, **more)
        with session_scope() as another:
            another.add(_account(3))
        return answer

    monkeypatch.setattr(inventory, "list_accounts", and_then_one_arrives)
    answer = client.get("/api/v1/accounts", params={"with_counts": True}).json()

    assert answer["total"] == 2
    assert answer["counts"]["total"] == 2
    assert answer["counts"]["by_availability"] == {"sellable": 2}
    # And the moment is over with the request: the next one sees it.
    monkeypatch.setattr(inventory, "list_accounts", listed)
    after = client.get("/api/v1/accounts", params={"with_counts": True}).json()
    assert (after["total"], after["counts"]["total"]) == (3, 3)
