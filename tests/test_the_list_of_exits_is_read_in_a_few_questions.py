"""The list of exits is read in a few questions, and never grows past what a page shows (D264).

``GET /proxies`` built every exit in service and then asked the database, once for each, how
many accounts dial through it. With the 40,000 exits a 40,000-account import brings, that was
40,004 questions and **62 seconds** of this one process (measured, 2026-12-23) — asked again
every thirty seconds for as long as *Connects → Proxy* was open, by the tab's badge on every
*Connects* page, and by *Change proxy* on Inventory. While it ran, nothing else here answered.

Now the accounts of the exits listed are counted together, the answer carries at most
``EXITS_LISTED`` rows — the failing first, when not all fit — and what the page needs of
*every* exit (how many answer, fail, are untested) is counted by the database and built from
no row at all. The filters the page used to apply to the whole list are asked of the database,
so *Failing* lists the failing exits wherever they fall.

*Check exits* dialled every exit inside the request. Past a handful that is queued instead, in
parts, exactly as an import queues the check of its own exits.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select

from app.server.domain.states import TaskState
from app.server.infra import db
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, Proxy, Task
from app.server.infra.secrets import secret_box
from app.server.main import create_app
from app.server.services import proxies

LOCAL = {"host": "127.0.0.1:8765"}


@pytest.fixture
def client():
    from app.server.schema import ensure_schema

    ensure_schema()
    secret_box.unlock(b"12345678901234567890123456789012")
    yield TestClient(create_app(), base_url="http://127.0.0.1:8765")
    secret_box.lock()


@pytest.fixture
def headers(client) -> dict:
    from app.server.services import api_keys

    with session_scope() as session:
        token = api_keys.mint(session, name="operator", scopes=["settings.manage"]).token
    return {**LOCAL, "x-api-key": token}


def an_exit(session, host: str, port: int, **more) -> Proxy:
    proxy = Proxy(kind=more.pop("kind", "socks5"), host=host, port=port, **more)
    session.add(proxy)
    return proxy


def dialled_through(session, proxy: Proxy, count: int) -> None:
    session.flush()
    for index in range(count):
        phone = f"1999{proxy.id:04d}{index:03d}"
        session.add(Account(phone=phone, proxy_id=proxy.id, vault_path=f"vault/{phone}"))


def exits_of_every_sort() -> None:
    """Twenty-one exits in service and one retired: 4 dead, 2 degraded, 6 never tested, 8
    answering (one of them HTTP), and a saved spare that answers and carries nothing."""
    with session_scope() as session:
        for port in range(1000, 1004):
            an_exit(
                session,
                "dead.example.net",
                port,
                health="dead",
                last_code="refused",
                last_detail="connection refused",
            )
        for port in range(2000, 2002):
            an_exit(session, "slow.example.net", port, health="degraded", last_code="unreachable")
        for port in range(3000, 3006):
            an_exit(session, "gate.kookeey.info", port, username=f"user{port}")
        for port in range(4000, 4007):
            an_exit(session, "good.example.net", port, health="ok", last_code="reachable")
        an_exit(session, "good.example.net", 4100, kind="http", health="ok", last_code="reachable")
        an_exit(session, "old.example.net", 5000, health="dead", retired_at=utcnow())
        an_exit(
            session,
            "spare.example.net",
            6000,
            health="ok",
            last_code="reachable",
            saved_at=utcnow(),
        )
        session.flush()
        carrying = session.scalars(select(Proxy).where(Proxy.host == "good.example.net")).all()
        for proxy, count in zip(carrying, (3, 1, 2), strict=False):
            dialled_through(session, proxy, count)
        dead = session.scalars(select(Proxy).where(Proxy.host == "dead.example.net")).first()
        dialled_through(session, dead, 5)


class Questions:
    """Every statement the database is sent while this is open."""

    def __init__(self) -> None:
        self.statements: list[str] = []

    def _note(self, _conn, _cursor, statement, *_rest) -> None:
        self.statements.append(statement)

    def __enter__(self) -> Questions:
        event.listen(db.get_engine(), "before_cursor_execute", self._note)
        return self

    def __exit__(self, *_exc) -> None:
        event.remove(db.get_engine(), "before_cursor_execute", self._note)


def listed(client, headers, **asked) -> list[dict]:
    answer = client.get("/api/v1/proxies", params=asked, headers=headers)
    assert answer.status_code == 200, answer.text
    return answer.json()


def counted(client, headers, **asked) -> dict:
    answer = client.get("/api/v1/proxies/counts", params=asked, headers=headers)
    assert answer.status_code == 200, answer.text
    return answer.json()


def test_exits_that_fit_are_listed_whole_by_host_with_their_accounts(client, headers):
    exits_of_every_sort()

    rows = listed(client, headers)

    # Every exit in service, and not the retired one; by host and port, as the list always was.
    assert len(rows) == 21
    assert [(row["host"], row["port"]) for row in rows] == sorted(
        (row["host"], row["port"]) for row in rows
    )
    assert "old.example.net" not in {row["host"] for row in rows}
    accounts = {(row["host"], row["port"]): row["accounts"] for row in rows}
    assert accounts[("dead.example.net", 1000)] == 5
    assert sorted(count for (host, _), count in accounts.items() if host == "good.example.net") == [
        0,
        0,
        0,
        0,
        0,
        1,
        2,
        3,
    ]
    assert sum(accounts.values()) == 11
    spare = next(row for row in rows if row["host"] == "spare.example.net")
    assert spare["saved"] is True and spare["accounts"] == 0
    assert all(row["has_credentials"] for row in rows if row["host"] == "gate.kookeey.info")


def test_the_accounts_of_the_exits_are_counted_together_not_one_exit_at_a_time(client, headers):
    exits_of_every_sort()
    listed(client, headers)  # the key's own questions are asked once

    with Questions() as few:
        listed(client, headers)
    with session_scope() as session:
        for port in range(7000, 7060):
            an_exit(session, "more.example.net", port)
    with Questions() as still_few:
        rows = listed(client, headers)

    assert len(rows) == 81
    # Sixty more exits, and not one more question.
    assert len(still_few.statements) == len(few.statements)
    counting = [s for s in still_few.statements if "count(" in s.lower() and "accounts" in s]
    assert len(counting) <= 2, counting


def test_past_what_the_list_carries_the_failing_come_first(client, headers, monkeypatch):
    exits_of_every_sort()
    monkeypatch.setattr(proxies, "EXITS_LISTED", 8)

    rows = listed(client, headers)

    assert len(rows) == 8
    assert [row["health"] for row in rows] == ["dead"] * 4 + ["degraded"] * 2 + ["unknown"] * 2
    # And never more than asked for, whatever is asked for.
    assert len(listed(client, headers, limit=3)) == 3
    assert (
        client.get("/api/v1/proxies", params={"limit": 100000}, headers=headers).status_code == 422
    )


def test_the_counts_are_of_every_exit_in_service(client, headers, monkeypatch):
    exits_of_every_sort()
    monkeypatch.setattr(proxies, "EXITS_LISTED", 8)

    counts = counted(client, headers)

    assert counts == {
        "total": 21,
        "ok": 9,
        "degraded": 2,
        "dead": 4,
        "unknown": 6,
        "saved": 1,
        "matching": 21,
    }


def test_the_counts_build_no_exit(client, headers):
    exits_of_every_sort()
    built: list[int] = []

    def note(target, _context) -> None:
        built.append(target.id)

    event.listen(Proxy, "load", note)
    try:
        counted(client, headers, health="failing")
    finally:
        event.remove(Proxy, "load", note)

    assert built == [], f"{len(built)} exits were read in whole to be counted"


@pytest.mark.parametrize(
    ("asked", "found"),
    [
        ({"health": "ok"}, 9),
        ({"health": "failing"}, 6),
        ({"health": "untested"}, 6),
        ({"saved": "true"}, 1),
        ({"kind": "http"}, 1),
        ({"kind": "socks5"}, 20),
        ({"provider": "kookeey"}, 6),
        ({"provider": "nodemaven"}, 0),
        ({"usage": "in_use"}, 4),
        ({"usage": "idle"}, 17),
        ({"q": "slow.example"}, 2),
        ({"q": "4100"}, 1),
        ({"q": "REFUSED"}, 4),
        ({"q": "connection refused"}, 4),
        ({"health": "ok", "usage": "in_use"}, 3),
        ({"health": "failing", "q": "dead.example.net:1002"}, 1),
    ],
)
def test_a_filter_is_asked_of_the_database_and_counted_by_it(client, headers, asked, found):
    exits_of_every_sort()

    rows = listed(client, headers, **asked)
    counts = counted(client, headers, **asked)

    assert len(rows) == found
    assert counts["matching"] == found
    # The tabs' own figures do not move with the filter: they are of every exit.
    assert (counts["total"], counts["ok"], counts["dead"]) == (21, 9, 4)


def test_a_filter_finds_what_the_list_would_have_left_out(client, headers, monkeypatch):
    exits_of_every_sort()
    monkeypatch.setattr(proxies, "EXITS_LISTED", 5)

    # The answering exits are the last a cut list reaches; asked for, they are what it lists.
    answering = listed(client, headers, health="ok")

    assert len(answering) == 5
    assert {row["health"] for row in answering} == {"ok"}
    assert counted(client, headers, health="ok")["matching"] == 9


def test_a_wildcard_typed_into_the_search_is_looked_for_as_typed(client, headers):
    exits_of_every_sort()

    assert listed(client, headers, q="%") == []
    assert listed(client, headers, q="_") == []


def test_a_few_exits_are_checked_at_once_as_they_were(client, headers, monkeypatch):
    exits_of_every_sort()
    dialled: list[str] = []

    def check_all(session):
        dialled.append("every exit")
        return []

    monkeypatch.setattr(proxies, "check_all", check_all)

    answer = client.post("/api/v1/proxies/check", headers=headers)

    assert answer.status_code == 200, answer.text
    assert dialled == ["every exit"]
    assert len(answer.json()) == 21
    with session_scope() as session:
        assert session.scalars(select(Task).where(Task.kind == "check_proxies")).all() == []


def test_a_great_many_exits_are_queued_to_be_checked_and_none_is_dialled_in_the_request(
    client, headers, monkeypatch
):
    exits_of_every_sort()
    monkeypatch.setattr(proxies, "EXITS_CHECKED_NOW", 10)
    monkeypatch.setattr(proxies, "EXITS_A_CHECK", 8)

    def check_all(session):
        raise AssertionError("twenty-one exits were dialled inside the request")

    monkeypatch.setattr(proxies, "check_all", check_all)

    answer = client.post("/api/v1/proxies/check", headers=headers)

    assert answer.status_code == 202, answer.text
    assert answer.json() == {"queued": 3, "exits": 21, "already_queued": False}
    with session_scope() as session:
        tasks = session.scalars(select(Task).where(Task.kind == "check_proxies")).all()
        assert [task.state for task in tasks] == [TaskState.PENDING] * 3
        named = [proxy_id for task in tasks for proxy_id in task.payload["proxy_ids"]]
        in_service = session.scalars(select(Proxy.id).where(Proxy.retired_at.is_(None))).all()
        # Every exit in service once, the failing first, and not the retired one.
        assert sorted(named) == sorted(in_service)
        first = session.get(Proxy, named[0])
        assert first.health == "dead"

    # Pressed again while those wait: nothing more is queued.
    again = client.post("/api/v1/proxies/check", headers=headers)
    assert again.status_code == 202
    assert again.json() == {"queued": 0, "exits": 21, "already_queued": True}
    with session_scope() as session:
        assert len(session.scalars(select(Task).where(Task.kind == "check_proxies")).all()) == 3
