"""The Inventory's counts do not read every account, and do not stop at 32,766 (D264).

The owner imported more than 40,000 pairs on 2026-12-23 and the Inventory page stopped
answering. Two things, both measured on a scratch copy of that size:

* **The count asked the database once per account.** ``readiness.for_account`` fetched each
  account's exit by itself, so *Ready* in the page's header was 2,000 questions for 2,000
  accounts (6.5 seconds) and 40,000 for 40,000 — asked again by every open tab every three to
  twenty seconds.
* **Past 32,766 accounts it did not answer at all.** One question named every number
  (``… WHERE account_phone IN (?, ?, …)``), and SQLite takes 32,766 names in one question:
  ``too many SQL variables``, a 500, for good.

Accounts that are alike in everything a check reads get the same verdict, so the count is now
taken by **groups** in one grouped question, and one account of each group is put through the
real checks. This file holds the two properties that makes safe: the grouped count is the
per-account count, on an inventory that takes every branch of every check; and the number of
questions does not grow with the inventory.
"""

from __future__ import annotations

import random
import sqlite3
from contextlib import contextmanager
from datetime import timedelta

import pytest
from sqlalchemy import event, select

from app.server.domain.states import (
    Availability,
    Capacity,
    Liveness,
    OfferState,
    TaskState,
    Verdict,
)
from app.server.infra import db
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import (
    Account,
    Buyer,
    BuyerCountryPrice,
    CountryCapacity,
    HubOfferMark,
    Offer,
    Proxy,
    Task,
)
from app.server.infra.telegram import VerifyOutcome
from app.server.services import app_settings, readiness
from app.server.services.proxies import NOT_CONNECTED

COUNTRIES = ("us", "de", "mx", "br", "in", "fr", None)


@pytest.fixture(autouse=True)
def _schema():
    from app.server.schema import ensure_schema

    ensure_schema()
    app_settings.reset_cache()
    yield
    app_settings.reset_cache()


def buyers_and_prices(session) -> tuple[int, int]:
    """Two buyers, and a country for every sentence the *buyer* check can say."""
    now = utcnow()
    lion = Buyer(key="lion", display_name="Lion", bot_handle="@lion_bot", active=True, peer_id=71)
    get = Buyer(key="get", display_name="Get", bot_handle="@get_bot", active=True, peer_id=72)
    gone = Buyer(key="gone", display_name="Gone", bot_handle="@gone_bot", active=False)
    session.add_all([lion, get, gone])
    session.flush()

    def price(buyer, iso, cents, *, age=timedelta(minutes=5), capacity=Capacity.OPEN, **more):
        session.add(
            BuyerCountryPrice(
                buyer_id=buyer.id,
                country_iso=iso,
                price_cents=cents,
                observed_at=now - age,
                capacity=capacity,
                **more,
            )
        )

    price(lion, "us", 90)  # two buyers, so a number one of them has seen still has the other
    price(get, "us", 70)
    price(lion, "de", 55)  # one buyer
    price(lion, "mx", 45, age=timedelta(days=30))  # too old to route on
    price(lion, "br", 40, capacity=Capacity.FULL)  # the buyer's own Full
    price(get, "in", 35)  # shut by the operator, below
    price(gone, "fr", 99)  # a buyer that is not active lists nothing
    price(get, "fr", 30, delisted_at=now)  # and a delisted country is not on offer
    session.add(
        CountryCapacity(
            buyer_id=get.id, country_iso="in", closed_by=CountryCapacity.OPERATOR, closed_at=now
        )
    )
    session.flush()
    return lion.id, get.id


def stock(session, count: int, *, seed: int = 7, start: int = 0) -> list[str]:
    """``count`` accounts that between them take every branch of every readiness check.

    Seeded, so a failure names the same accounts on every run. Each field is drawn on its own,
    which is what puts the branches in every combination: a dead exit under a held password,
    a wait under an unresolved country, and so on.
    """
    dice = random.Random(seed + start)
    now = utcnow()
    phones: list[str] = []
    for index in range(start, start + count):
        phone = f"1555{index:07d}"
        proxy_id = None
        if dice.random() < 0.85:
            health = dice.choice(["ok", "ok", "ok", "ok", "failed", "unknown"])
            proxy = Proxy(
                kind="socks5",
                host="127.0.0.1",
                port=20000 + index,
                health=health,
                last_code=NOT_CONNECTED if health == "unknown" and dice.random() < 0.5 else None,
                last_detail="refused" if health == "failed" else None,
            )
            session.add(proxy)
            session.flush()
            proxy_id = proxy.id
        liveness = dice.choice(
            [Liveness.ALIVE] * 6 + [Liveness.DEAD, Liveness.BANNED, Liveness.UNKNOWN]
        )
        password = dice.choice(
            [(False, None, False)] * 5
            + [
                (True, None, False),
                (True, b"held", False),
                (True, None, True),
                (True, b"held", True),
                # A wall session Telegram never reported a password for: the wall alone stops it.
                (False, None, True),
            ]
        )
        session.add(
            Account(
                phone=phone,
                vault_path=f"vault/{phone}",
                availability=dice.choice(
                    [Availability.SELLABLE] * 6
                    + [Availability.UNVERIFIED] * 2
                    + [
                        Availability.QUARANTINED,
                        Availability.LOCKED_2FA,
                        Availability.OFFERED,
                        Availability.SOLD,
                        Availability.HELD,
                    ]
                ),
                liveness=liveness,
                verify_result=dice.choice(
                    [None, "alive", "alive", VerifyOutcome.UNREACHABLE.value]
                ),
                last_verified_at=now
                - timedelta(days=dice.choice([0, 0, 0, 0, 0, 1, 6, 8, 30]), hours=1),
                api_id=dice.choice([6, 6, 6, 6, 6, 6, 6, None, 0]),
                api_hash_enc=None if dice.random() < 0.06 else b"hash",
                proxy_id=proxy_id,
                flood_until=dice.choice(
                    [None] * 8 + [now + timedelta(minutes=9), now - timedelta(minutes=9)]
                ),
                other_sessions=dice.choice([None, 0, 0, 0, 1, 3]),
                session_created_at=dice.choice(
                    [None, now - timedelta(days=3), now - timedelta(hours=2)]
                ),
                twofa_present=password[0],
                twofa_password_enc=password[1],
                twofa_wall=password[2],
                scrubbed_at=dice.choice([None, now - timedelta(days=1)]),
                country_iso=dice.choice(COUNTRIES),
                deleted_at=now if dice.random() < 0.04 else None,
            )
        )
        phones.append(phone)
    session.flush()
    return phones


def what_buyers_have_seen(session, phones: list[str], lion: int, get: int) -> None:
    """Offers, another computer's marks and open clears on a few of the numbers (**B6**, §261)."""
    by_phone = {
        a.phone: a for a in session.scalars(select(Account).where(Account.phone.in_(phones)))
    }
    for index, phone in enumerate(phones):
        account = by_phone[phone]
        if index % 9 == 0:  # the dearer buyer has seen it: the other one is the best left
            session.add(
                Offer(
                    account_id=account.id,
                    account_phone=phone,
                    buyer_id=lion,
                    dry_run=False,
                    state=OfferState.SETTLED,
                    verdict=Verdict.DUPLICATE,
                )
            )
        if index % 27 == 0:  # and so has the cheaper one: nobody is left
            session.add(
                Offer(
                    account_id=account.id,
                    account_phone=phone,
                    buyer_id=get,
                    dry_run=False,
                    state=OfferState.SETTLED,
                    verdict=Verdict.REJECTED,
                )
            )
        if index % 10 == 1:  # a stop before contact is not an offer (the money audit)
            session.add(
                Offer(
                    account_id=account.id,
                    account_phone=phone,
                    buyer_id=lion,
                    dry_run=False,
                    state=OfferState.ABORTED,
                    verdict=Verdict.FAILED,
                )
            )
        if index % 31 == 2:  # another computer offered it to Lion
            session.add(
                HubOfferMark(
                    phone=phone,
                    buyer_peer=71,
                    buyer_key="lion",
                    buyer_name="Lion",
                    installation_id="other-pc",
                    outcome="offered",
                    at=utcnow() - timedelta(days=20),
                )
            )
        if index % 13 == 3:
            session.add(Task(kind="scrub_account", account_id=account.id, state=dice_state(index)))
    session.flush()


def dice_state(index: int) -> TaskState:
    return TaskState.LEASED if index % 2 else TaskState.PENDING


def one_of_each(session, lion: int, get: int) -> None:
    """A number that is ready, and that number again with one thing changed at a time.

    The drawn stock above puts the branches in combination; this is what makes sure each one
    is somebody's **first** failure, whatever the dice gave.
    """
    now = utcnow()
    made: list[int] = []

    def exit_(health: str = "ok", code: str | None = None) -> int:
        proxy = Proxy(kind="socks5", host="127.0.0.2", port=30000 + len(made), health=health)
        proxy.last_code = code
        session.add(proxy)
        session.flush()
        return proxy.id

    def number(**changed) -> Account:
        fields = {
            "availability": Availability.SELLABLE,
            "liveness": Liveness.ALIVE,
            "verify_result": "alive",
            "last_verified_at": now - timedelta(days=1),
            "api_id": 6,
            "api_hash_enc": b"hash",
            "other_sessions": 0,
            "session_created_at": now - timedelta(days=3),
            "scrubbed_at": now - timedelta(days=1),
            "country_iso": "us",
        }
        fields.update(changed)
        if "proxy_id" not in fields:
            fields["proxy_id"] = exit_()
        phone = f"1777{len(made):07d}"
        account = Account(phone=phone, vault_path=f"vault/{phone}", **fields)
        session.add(account)
        session.flush()
        made.append(account.id)
        return account

    number()
    for availability in Availability:
        number(availability=availability)
    number(api_id=None)
    number(api_id=0)
    number(api_hash_enc=None)
    number(proxy_id=None)
    number(proxy_id=exit_("failed"))
    number(proxy_id=exit_("unknown"))
    number(proxy_id=exit_("unknown", NOT_CONNECTED))
    number(flood_until=now + timedelta(minutes=9))
    number(flood_until=now - timedelta(minutes=9))
    number(flood_until=now - timedelta(minutes=9), verify_result=VerifyOutcome.UNREACHABLE.value)
    number(verify_result=VerifyOutcome.UNREACHABLE.value)
    number(last_verified_at=now - timedelta(days=8))
    number(last_verified_at=None)
    for liveness in (Liveness.DEAD, Liveness.BANNED, Liveness.UNKNOWN):
        number(liveness=liveness)
    number(other_sessions=None)
    number(other_sessions=2)
    number(other_sessions=2, session_created_at=now - timedelta(hours=2))
    number(other_sessions=1, session_created_at=None)
    number(twofa_present=True)
    number(twofa_present=True, twofa_password_enc=b"held")
    number(twofa_present=True, twofa_wall=True)
    number(twofa_present=True, twofa_password_enc=b"held", twofa_wall=True)
    number(twofa_wall=True)
    number(scrubbed_at=None)
    for state in (TaskState.PENDING, TaskState.LEASED):
        clearing = number()
        session.add(Task(kind="scrub_account", account_id=clearing.id, state=state))
    done = number()
    session.add(Task(kind="scrub_account", account_id=done.id, state=TaskState.DONE))
    for iso in COUNTRIES:
        number(country_iso=iso)
    number(country_iso="US")  # as an old row may spell it
    seen = number()
    session.add(_offer(seen, lion))
    by_both = number()
    session.add_all([_offer(by_both, lion), _offer(by_both, get)])
    stopped = number()
    session.add(_offer(stopped, lion, state=OfferState.ABORTED, verdict=Verdict.FAILED))
    session.flush()


def _offer(account: Account, buyer: int, **changed) -> Offer:
    fields = {"dry_run": False, "state": OfferState.SETTLED, "verdict": Verdict.DUPLICATE}
    fields.update(changed)
    return Offer(account_id=account.id, account_phone=account.phone, buyer_id=buyer, **fields)


def inventory_of(count: int) -> None:
    with session_scope() as session:
        lion, get = buyers_and_prices(session)
        phones = stock(session, count)
        what_buyers_have_seen(session, phones, lion, get)
        one_of_each(session, lion, get)


class Questions:
    """How many statements the database was sent, and how many accounts were built from rows."""

    def __init__(self) -> None:
        self.statements: list[str] = []

    def _note(self, _conn, _cursor, statement, *_rest) -> None:
        self.statements.append(statement)

    def __enter__(self) -> Questions:
        event.listen(db.get_engine(), "before_cursor_execute", self._note)
        return self

    def __exit__(self, *_exc) -> None:
        event.remove(db.get_engine(), "before_cursor_execute", self._note)

    @property
    def count(self) -> int:
        return len(self.statements)


@contextmanager
def a_database_that_takes_few_names(limit: int):
    """SQLite's own ceiling on the names in one question, lowered from 32,766 to ``limit``.

    The real ceiling needs 32,767 accounts to meet; this is the same refusal at a size a test
    can build. Set on every connection opened while it is in force.
    """
    engine = db.get_engine()

    def lower(dbapi_connection, _record) -> None:
        dbapi_connection.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, limit)

    event.listen(engine, "connect", lower)
    engine.dispose()  # the connections already open were opened without it
    try:
        yield
    finally:
        event.remove(engine, "connect", lower)
        engine.dispose()


def _by_accounts(session) -> readiness.ReadinessSummary:
    """The count the slow way: every account through the checks, one by one."""
    accounts = list(session.scalars(select(Account).where(Account.deleted_at.is_(None))))
    return readiness.summarise(session, accounts)


def _same(left: readiness.ReadinessSummary, right: readiness.ReadinessSummary) -> None:
    assert (left.total, left.ready, left.in_flight, left.set_aside) == (
        right.total,
        right.ready,
        right.in_flight,
        right.set_aside,
    )
    assert left.blockers == right.blockers
    assert left.revenue_cents == right.revenue_cents


SETTINGS = [
    {},
    {"clear_new_stock_automatically": True},
    {"sole_possession_before_handover": False},
    {"sole_possession_before_handover": False, "offer_shared_accounts": True},
    {"sole_possession_before_handover": True, "offer_shared_accounts": True},
    {"clear_new_stock_automatically": True, "offer_shared_accounts": True},
]


@pytest.mark.parametrize("settings", SETTINGS, ids=lambda s: "+".join(sorted(s)) or "as installed")
def test_the_count_by_groups_is_the_count_by_accounts(settings):
    inventory_of(700)
    with session_scope() as session:
        for key, raw in settings.items():
            app_settings.set_value(session, key, raw)
    app_settings.reset_cache()

    with session_scope() as session:
        slow = _by_accounts(session)
        fast = readiness.summarise(session)

    _same(fast, slow)
    # The inventory above is only a test of anything if it reaches the branches: every key a
    # check can fail with is somebody's first failure, and some accounts are ready.
    expected = {"credentials", "exit", "flood", "alive", "other_sessions", "twofa", "twofa_held"}
    expected |= {"country", "buyer"}
    if settings.get("clear_new_stock_automatically"):
        expected.add("cleared")
    if settings.get("offer_shared_accounts"):
        expected.discard("other_sessions")
    assert expected <= set(slow.blockers), sorted(expected - set(slow.blockers))
    assert slow.ready > 0 and slow.in_flight > 0 and slow.set_aside > 0
    assert slow.revenue_cents > 0


def test_the_count_asks_no_more_of_a_larger_inventory():
    inventory_of(150)
    with session_scope() as session, Questions() as small:
        readiness.summarise(session)

    with session_scope() as session:
        stock(session, 450, start=150)
    with session_scope() as session, Questions() as large:
        readiness.summarise(session)

    # One question per account's exit made this 150 and then 600. A few more groups appear as
    # the inventory grows; a question per account does not.
    assert large.count <= small.count + 4, (small.count, large.count)
    assert large.count < 40, large.count


def test_a_page_is_judged_without_asking_for_each_exit():
    inventory_of(120)
    with session_scope() as session:
        page = list(session.scalars(select(Account).order_by(Account.id).limit(20)))
        more = list(session.scalars(select(Account).order_by(Account.id).limit(100)))
        with Questions() as twenty:
            readiness.evaluate(session, page)
        with Questions() as hundred:
            readiness.evaluate(session, more)

    assert hundred.count <= twenty.count + 1, (twenty.count, hundred.count)


def test_more_accounts_than_one_question_can_name_are_still_counted():
    # 999 is what SQLite took before its 3.32, and the lists are cut under that on purpose
    # (`db.IN_LIST`): more accounts than that, and one list of them all is refused.
    inventory_of(1100)
    with a_database_that_takes_few_names(999), session_scope() as session:
        accounts = list(session.scalars(select(Account).where(Account.deleted_at.is_(None))))
        assert len(accounts) > 999
        # The whole inventory, the way the page's header asks…
        by_groups = readiness.summarise(session)
        # …and a list of accounts in hand, the way a report and a page ask.
        by_accounts = readiness.summarise(session, accounts)
        verdicts = readiness.evaluate(session, accounts)

    _same(by_groups, by_accounts)
    assert len(verdicts) == len(accounts)
