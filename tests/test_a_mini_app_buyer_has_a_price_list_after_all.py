"""The buyer with no price command turns out to publish the best list of the four.

**D20** left NewOne Receiver read-and-assist because its backend was undocumented, and
**[Q13]** was the observation that would lift that. It was made on 2026-09-09 and written up
in `docs/capture/newone-miniapp.md`. The consequence for prices is immediate and was never
about selling at all:

Until now the hourly pass reached this buyer, found no ``prices`` command, and skipped it by
name — *"newone: no price command configured"*, every hour, for ever. Its prices came only
from a channel that publishes **44 countries as prose, with no capacity**. Its own order book
carries **194 countries, each with the quantity it still wants**, its own verification delay,
and the three rules its sell screen states in words.

These tests pin the parts that are ours: the dispatch, the mapping, what happens when the
buyer shuts its door, and the two things that must never happen — a stale launch blob being
reused, and an empty answer wiping a good price (**B29**).
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select

from app.server.domain.states import Capacity, Transport
from app.server.infra.db import session_scope, utcnow
from app.server.infra.miniapp import Membership, Order, set_miniapp
from app.server.infra.miniapp.fake import FakeMiniApp, FakeMiniAppGateway
from app.server.infra.models import Buyer, BuyerCountryPrice, CountryCapacity, SellerAccount
from app.server.infra.telegram import set_gateway
from app.server.infra.telegram.fake import FakeGateway

NEWONE_PEER = 6507648134


def _seed() -> str:
    """The mini-app buyer, and an account to read through. No price command — it has none."""
    with session_scope() as session:
        buyer = Buyer(
            key="newone",
            display_name="NewOne Receiver",
            bot_handle="@Virtual_Nuumberr_bot",
            peer_id=NEWONE_PEER,
            transport=Transport.MINI_APP,
            commands={"start": "/start"},
            active=True,
            live_runs_enabled=False,
            supports_automated_settlement=False,
        )
        session.add(buyer)
        session.add(
            SellerAccount(
                phone="8801611345818",
                authorized=True,
                active=True,
                session_path=str(Path("ignored-by-the-fake.session")),
                label="operator",
            )
        )
        session.flush()
        return buyer.key


def _run(app: FakeMiniApp | None = None) -> tuple:
    """One hourly pass, against a faked Telegram and a faked buyer."""
    from app.server.services.price_sync import sync_all

    telegram = FakeGateway()
    miniapp = FakeMiniAppGateway(app)
    set_gateway(telegram)
    set_miniapp(miniapp)
    try:
        report = asyncio.run(sync_all(actor="test"))
    finally:
        set_gateway(None)
        set_miniapp(None)
    return report, telegram, miniapp


def _price(iso: str) -> BuyerCountryPrice | None:
    with session_scope() as session:
        return session.scalar(select(BuyerCountryPrice).where(BuyerCountryPrice.country_iso == iso))


def test_the_hourly_pass_reads_the_order_book_instead_of_skipping_the_buyer(data_dir) -> None:
    """The whole point. This buyer used to be skipped for want of a command it never had."""
    _seed()
    report, _telegram, miniapp = _run()

    assert report.asked == ["newone"]
    assert not any("no price command" in line for line in report.skipped)
    # Four countries in the sample book, and every one of them landed.
    assert report.parsed == 4
    assert miniapp.app.opened == 1

    venezuela = _price("ve")
    assert venezuela is not None
    assert venezuela.price_cents == 120
    assert venezuela.source == "orders"
    # The thing the channel could never give: how many more they want.
    assert venezuela.qty_wanted == 9545


def test_the_launch_blob_is_minted_fresh_and_never_reused(data_dir) -> None:
    """It is a bearer credential and it is short-lived (**T10**).

    The blob observed on 2026-09-09 was refused when it was presented again minutes later, so
    a pass that cached one would work in a test and fail against the buyer. The fake hands
    back a different blob every time; two passes must therefore present two.
    """
    _seed()
    _report, telegram, _miniapp = _run()
    _report2, telegram2, _miniapp2 = _run()

    minted = [c for c in telegram.seller_calls if c[0] == "mini_app_init_data"]
    assert minted == [("mini_app_init_data", str(NEWONE_PEER))]
    assert [c for c in telegram2.seller_calls if c[0] == "mini_app_init_data"]

    # And it is nowhere in what we wrote down. `raw_line` is the one column that keeps a
    # verbatim trace of where a price came from, so it is the one to check.
    with session_scope() as session:
        lines = list(session.scalars(select(BuyerCountryPrice.raw_line)))
    assert lines and not any("init_data" in (line or "") for line in lines)


def test_a_country_they_have_stopped_taking_is_full_not_missing(data_dir) -> None:
    """``capacity`` is how many more they want, so **zero means full**.

    Every row published a positive number on the day this was read, which is exactly why the
    zero has to be handled now rather than discovered on the day it happens. A full country
    writes the capacity row that stops routing sending stock at it.
    """
    _seed()
    app = FakeMiniApp(
        orders=[
            Order(
                uuid="o-ve",
                country_iso="ve",
                country_name="Venezuela",
                dial_code="+58",
                required_prefix="+58",
                price_cents=120,
                capacity=0,
                verification_seconds=86400,
            )
        ]
    )
    _run(app)

    venezuela = _price("ve")
    assert venezuela is not None
    assert venezuela.capacity == Capacity.FULL.value
    with session_scope() as session:
        assert session.scalar(select(CountryCapacity).where(CountryCapacity.country_iso == "ve"))


def test_two_orders_for_one_country_keep_the_better_price(data_dir) -> None:
    """A country is not always one order, and the table holds one row per country.

    Barbados carried two on 2026-09-09, at $0.50 and $0.40. Written in arrival order the
    cheaper one stood, so the matrix would have routed Barbados ten cents under what this
    buyer was actually offering — and nothing anywhere would have said so.
    """
    _seed()

    def bb(price_cents: int, capacity: int, uuid: str) -> Order:
        return Order(
            uuid=uuid,
            country_iso="bb",
            country_name="Barbados",
            dial_code="+1",
            required_prefix="+1",
            price_cents=price_cents,
            capacity=capacity,
            verification_seconds=86400,
        )

    # The better one first, so passing cannot be an accident of ordering.
    _run(FakeMiniApp(orders=[bb(50, 3938, "a"), bb(40, 1000, "b")]))
    assert _price("bb").price_cents == 50
    assert _price("bb").qty_wanted == 3938


def test_a_shut_door_is_said_in_words_and_does_not_fail_the_pass(data_dir) -> None:
    """The buyer can gate its own app behind a channel join, and did on 2026-09-09.

    Prices still read while it is shut, so this is reported rather than raised — but it has to
    be reported, because a run that reaches a closed door has already chosen an account.
    """
    from app.server.infra.miniapp import Channel

    _seed()
    app = FakeMiniApp(
        membership=Membership(
            is_member=False,
            channels=(
                Channel(channel_id=1, url="t.me/first", is_member=False, title="Channel 1"),
                Channel(channel_id=2, url="t.me/second", is_member=True, title="Channel 2"),
            ),
        )
    )
    report, _telegram, _miniapp = _run(app)

    assert report.errors == []
    assert any("t.me/first" in line for line in report.skipped)
    # It is only the channel that is missing that is named.
    assert not any("t.me/second" in line for line in report.skipped)
    # And the prices still landed.
    assert report.parsed == 4


def test_the_freeze_risk_they_publish_is_reported(data_dir) -> None:
    """**[Q15]** as a boolean. The channel showed *Risk control active* and we never read it."""
    _seed()
    report, _telegram, _miniapp = _run()

    assert any("freeze risk on UA" in line for line in report.skipped)
    # The price is still recorded. Refusing to write down a true price is the worse mistake.
    assert _price("ua").price_cents == 130


def test_an_empty_answer_changes_nothing(data_dir) -> None:
    """**B29**: a bad read never overwrites a good price.

    An order book that comes back empty is a fault at their end or ours, and treating it as
    *"they have stopped buying everywhere"* would delist every country this buyer has.
    """
    _seed()
    _run()
    assert _price("ve").price_cents == 120

    report, _telegram, _miniapp = _run(FakeMiniApp(orders=[]))

    assert any("no orders at all" in line for line in report.errors)
    assert _price("ve").price_cents == 120  # untouched


def test_an_order_book_outranks_a_channel_post_from_the_same_hour(data_dir) -> None:
    """A direct answer outranks a headline — and an order book *is* a direct answer.

    Their channel publishes 44 countries and their app publishes 194 with capacity beside
    each. If the book did not count as direct, a post read a minute later would overwrite a
    list read seconds ago: the failure **D26** exists to prevent, running backwards.
    """
    from app.server.services.pricing import ingest_price_list

    _seed()
    _run()
    assert _price("ve").price_cents == 120

    with session_scope() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == "newone"))
        ingest_price_list(
            session,
            buyer,
            "+58 | Venezuela | 0.90$ | 🇻🇪",
            source="channel",
            observed_at=utcnow() + timedelta(minutes=1),
        )

    assert _price("ve").price_cents == 120  # the book still stands


def test_the_refresh_button_asks_the_app_too(data_dir) -> None:
    """`sync_one` is what the Prices screen's refresh button calls.

    Without the same dispatch the hourly pass makes, it would answer *"no price command
    configured"* for the one buyer whose prices do not come from a command — and that button
    is exactly where an operator goes when a price looks wrong.
    """
    from app.server.services.price_sync import sync_one

    _seed()
    set_gateway(FakeGateway())
    set_miniapp(FakeMiniAppGateway())
    try:
        report = asyncio.run(sync_one("newone", actor="test"))
    finally:
        set_gateway(None)
        set_miniapp(None)

    assert report.asked == ["newone"]
    assert report.parsed == 4
