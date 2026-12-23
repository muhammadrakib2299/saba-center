"""The proxy account card counts its exits, and loads none of them (D264).

``GET /proxy-provider`` is asked by *Connects*, by *Connects → Proxy* and by the set-up page.
To say how many exits each provider has, and how many of them answer, it read every exit in
service into memory five times over — once for each provider's count and twice more to find
the developer id — and every unreachable account three times, to count them. With the 40,000
exits a 40,000-account import brings that was **17 seconds** of this one process, of which the
database's own share was a twentieth of a second (measured, 2026-12-23).

The counts are the database's. The developer id is read from the usernames, as text, and the
reading stops at the first that carries one.
"""

from __future__ import annotations

import pytest
from sqlalchemy import event

from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, Proxy
from app.server.services import proxy_provider


@pytest.fixture(autouse=True)
def _a_fresh_app():
    from app.server.schema import ensure_schema

    ensure_schema()
    proxy_provider.reset()
    yield
    proxy_provider.reset()


def an_exit(session, host: str, port: int, **more) -> Proxy:
    proxy = Proxy(kind="socks5", host=host, port=port, **more)
    session.add(proxy)
    return proxy


def an_account(session, phone: str, proxy: Proxy, **more) -> None:
    session.flush()
    session.add(Account(phone=phone, proxy_id=proxy.id, vault_path=f"vault/{phone}", **more))


def exits_of_three_providers() -> None:
    with session_scope() as session:
        # Kookeey: 3 answering, 2 dead, 1 degraded, 4 untested, 1 with a health nobody knows.
        # The first one's username carries no developer id; the second one's does.
        an_exit(session, "gate.kookeey.info", 1000, health="ok", username="plain")
        stranded = an_exit(session, "gate.kookeey.info", 1001, health="ok", username="7714421-ab")
        an_exit(session, "GATE.KOOKEEY.INFO", 1002, health="ok", username="9900000-zz")
        for port in (1003, 1004):
            an_exit(session, "gate.kookeey.info", port, health="dead", username=f"7714421-{port}")
        an_exit(session, "gate.kookeey.info", 1005, health="degraded")
        for port in range(1006, 1010):
            an_exit(session, "gate.kookeey.info", port)
        an_exit(session, "gate.kookeey.info", 1010, health="checking")
        # One retired: out of service, counted nowhere.
        an_exit(session, "gate.kookeey.info", 1999, health="dead", retired_at=utcnow())
        # NodeMaven: 2 answering, 1 dead.
        maven = an_exit(session, "gate.nodemaven.com", 2000, health="ok")
        an_exit(session, "gate.nodemaven.com", 2001, health="ok")
        an_exit(session, "gate.nodemaven.com", 2002, health="dead")
        # Oxylabs: 1 untested. And an exit of nobody's.
        an_exit(session, "pr.oxylabs.io", 3000)
        other = an_exit(session, "exit.example.net", 4000, health="ok")

        # Unreachable through Kookeey: two held, one deleted (not counted). Through
        # NodeMaven: one. Through nobody's exit: one, counted for neither.
        an_account(session, "19995550001", stranded, verify_result="unreachable")
        an_account(session, "19995550002", stranded, verify_result="unreachable")
        an_account(
            session, "19995550003", stranded, verify_result="unreachable", deleted_at=utcnow()
        )
        an_account(session, "19995550004", stranded, verify_result="alive")
        an_account(session, "19995550005", maven, verify_result="unreachable")
        an_account(session, "19995550006", other, verify_result="unreachable")


def by_id(card: dict) -> dict[str, dict]:
    return {provider["id"]: provider for provider in card["providers"]}


def test_the_card_says_of_each_providers_exits_what_it_said():
    exits_of_three_providers()

    with session_scope() as session:
        card = proxy_provider.state(session)

    providers = by_id(card)
    # A health nobody knows is counted with the untested, as it was.
    assert providers["kookeey"]["exits"] == {
        "total": 11,
        "ok": 3,
        "degraded": 1,
        "dead": 2,
        "unknown": 5,
    }
    assert providers["nodemaven"]["exits"] == {
        "total": 3,
        "ok": 2,
        "degraded": 0,
        "dead": 1,
        "unknown": 0,
    }
    assert providers["oxylabs"]["exits"] == {
        "total": 1,
        "ok": 0,
        "degraded": 0,
        "dead": 0,
        "unknown": 1,
    }
    assert providers["oxylabs"]["connected"] is True
    assert card["exits"] == providers["kookeey"]["exits"]
    assert providers["kookeey"]["unreachable_accounts"] == 2
    assert providers["nodemaven"]["unreachable_accounts"] == 1
    assert card["unreachable_accounts"] == 2


def test_the_developer_id_is_the_first_one_an_exit_carries():
    exits_of_three_providers()

    with session_scope() as session:
        card = proxy_provider.state(session)

    # Not "plain", which carries none, and not the later exit's.
    assert card["developer_id"] == "7714421"
    assert by_id(card)["kookeey"]["developer_id"] == "7714421"


def test_no_exits_is_a_card_of_noughts():
    with session_scope() as session:
        card = proxy_provider.state(session)

    nothing = {"total": 0, "ok": 0, "degraded": 0, "dead": 0, "unknown": 0}
    assert card["exits"] == nothing
    assert [provider["exits"] for provider in card["providers"]] == [nothing] * 3
    assert card["developer_id"] is None
    assert by_id(card)["oxylabs"]["connected"] is False


def test_the_card_builds_no_exit_and_no_account_to_count_them():
    exits_of_three_providers()
    built: list[str] = []

    def note(target, _context) -> None:
        built.append(type(target).__name__)

    event.listen(Proxy, "load", note)
    event.listen(Account, "load", note)
    try:
        with session_scope() as session:
            proxy_provider.state(session)
    finally:
        event.remove(Proxy, "load", note)
        event.remove(Account, "load", note)

    assert built == [], f"{len(built)} rows were read in whole to be counted"
