"""The bell counts the exits; it does not load them (D264).

An import gives every account an exit of its own where the provider varies the credential,
and a new exit is ``unknown`` until its first check. The bell read every dead and every
untested exit in whole — to count them. After the owner's import of 40,000 accounts
(2026-12-23) that was 40,000 rows built into objects, four seconds of the one process that
also does the dialling, every minute on every page and again each time an import moved.

The counts are the database's now. What the bell says is what it said.
"""

from __future__ import annotations

import pytest
from sqlalchemy import event

from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, Proxy
from app.server.services import notifications
from app.server.services.proxies import NOT_CONNECTED


@pytest.fixture(autouse=True)
def _schema():
    from app.server.schema import ensure_schema

    ensure_schema()


def an_exit(session, host: str, port: int, **more) -> Proxy:
    proxy = Proxy(kind="socks5", host=host, port=port, username=f"user{port}", **more)
    session.add(proxy)
    return proxy


def exits_of_every_sort(session) -> None:
    """Dead, untested, waiting for a proxy account on two providers, proved, and what the
    outage checks leave out: a retired exit and a saved spare nothing dials through."""
    for port in range(1000, 1007):  # 7 dead
        an_exit(session, "dead.example.net", port, health="dead", last_code="refused")
    for port in range(2000, 2300):  # 300 never tested
        an_exit(session, "gate.example.net", port)
    for port in range(3000, 3005):  # 5 wait for a NodeMaven account
        an_exit(session, "gate.nodemaven.com", port, last_code=NOT_CONNECTED)
    for port in range(4000, 4003):  # 3 wait for a kookeey account
        an_exit(session, "gate.kookeey.info", port, last_code=NOT_CONNECTED)
    for port in range(5000, 5010):  # 10 proved
        an_exit(session, "good.example.net", port, health="ok", last_code="reachable")
    an_exit(session, "old.example.net", 6000, health="dead", retired_at=utcnow())
    an_exit(session, "spare.example.net", 7000, health="dead", saved_at=utcnow())
    held = an_exit(session, "spare.example.net", 7001, health="dead", saved_at=utcnow())
    session.flush()
    # A saved exit an account dials through is in use, and counts.
    session.add(
        Account(
            phone="19995550001", proxy_id=held.id, country_iso="us", vault_path="vault/19995550001"
        )
    )


def said(notices: list[dict]) -> dict[str, dict]:
    return {notice["key"]: notice for notice in notices}


def test_the_bell_says_of_the_exits_what_it_said():
    with session_scope() as session:
        exits_of_every_sort(session)

    with session_scope() as session:
        bell = said(notifications.collect(session))

    in_use = 7 + 300 + 5 + 3 + 10 + 1
    assert bell["dead_exits"]["count"] == 8  # the seven, and the saved one in use
    assert bell["dead_exits"]["severity"] == "warning"
    assert f"8 of {in_use} exit(s) are down" in bell["dead_exits"]["detail"]
    assert bell["unproven_exits"]["count"] == 300
    assert f"300 of {in_use} exit(s)" in bell["unproven_exits"]["detail"]
    assert bell["unproven_exits"]["severity"] == "warning"  # ten are proved
    assert bell["exits_wait_for_nodemaven"]["count"] == 5
    assert bell["exits_wait_for_kookeey"]["count"] == 3
    assert "5 exit(s) go through NodeMaven" in bell["exits_wait_for_nodemaven"]["detail"]


def test_nothing_proved_is_still_said_to_be_critical():
    with session_scope() as session:
        for port in range(2000, 2040):
            an_exit(session, "gate.example.net", port)
        for port in range(3000, 3004):
            an_exit(session, "gate.nodemaven.com", port, last_code=NOT_CONNECTED)
        an_exit(session, "dead.example.net", 1000, health="dead")

    with session_scope() as session:
        bell = said(notifications.collect(session))

    assert bell["unproven_exits"]["severity"] == "critical"
    assert bell["exits_wait_for_nodemaven"]["severity"] == "critical"
    assert bell["dead_exits"]["severity"] == "warning"  # one of forty-five


def test_every_exit_down_is_critical():
    with session_scope() as session:
        for port in range(1000, 1004):
            an_exit(session, "dead.example.net", port, health="dead")

    with session_scope() as session:
        bell = said(notifications.collect(session))

    assert bell["dead_exits"]["severity"] == "critical" and bell["dead_exits"]["count"] == 4
    assert "unproven_exits" not in bell


def test_the_bell_builds_no_exit_to_count_it():
    with session_scope() as session:
        exits_of_every_sort(session)
    built: list[int] = []

    def note(proxy, _context) -> None:
        built.append(proxy.id)

    event.listen(Proxy, "load", note)
    try:
        with session_scope() as session:
            bell = said(notifications.collect(session))
    finally:
        event.remove(Proxy, "load", note)

    assert bell["unproven_exits"]["count"] == 300
    assert built == [], f"{len(built)} exits were read in whole to be counted"
