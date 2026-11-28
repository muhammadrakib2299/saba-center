"""A delisting is not a line that could not be read (D67).

The bell's *Price lines that could not be read* counted every price alert nobody had excluded
yet. On 2026-11-29 center.sabamobela.com said "27 line(s) looked like prices and were not
understood" over 24 *delisted* alerts and 3 *parse_failed* -- and those three were TG-LioN's
channel talking about money, not prices at all. A delisting was read perfectly well, and waits
quietly for its country to come back (D67); a short list answers itself when a whole one arrives
(§259); a bot that does not answer while its channel carries the prices has nothing to read.
*parse_failed* is the one code that means a line the parser could not read, and the bell now
names it rather than counting what is left over.
"""

from __future__ import annotations

from datetime import timedelta

from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Buyer, PriceAlert
from app.server.schema import ensure_schema
from app.server.services import notifications

#: A figure beside a calling code that no pattern reads: a line that meant to be a price.
UNREAD = "+212 Morocco 0.30$"


def _bell() -> dict[str, dict]:
    with session_scope() as session:
        return {notice["key"]: notice for notice in notifications.collect(session)}


def _open(*alerts: tuple[str, str, timedelta]) -> None:
    """Open price alerts, each ``(code, detail, how long ago)``, on one buyer."""
    ensure_schema()
    now = utcnow()
    with session_scope() as session:
        buyer = Buyer(key="newone", display_name="NewOne Receiver", bot_handle="newone_bot")
        session.add(buyer)
        session.flush()
        for code, detail, ago in alerts:
            session.add(
                PriceAlert(buyer_id=buyer.id, code=code, detail=detail, created_at=now - ago)
            )


def _delisted(iso: str) -> tuple[str, str, timedelta]:
    return (
        "delisted",
        f"{iso} is no longer in NewOne Receiver's list; it last paid 40c",
        timedelta(0),
    )


def test_delistings_short_lists_and_silences_are_not_lines_that_could_not_be_read() -> None:
    _open(
        _delisted("SD"),
        _delisted("US"),
        (
            "short_list",
            "NewOne Receiver answered with 3 countries where it was publishing 60; not treating "
            "the difference as a withdrawal",
            timedelta(0),
        ),
        (
            "no_reply",
            "NewOne Receiver has not answered /cap; its prices are coming from its channel",
            timedelta(0),
        ),
    )

    assert "unreadable_prices" not in _bell()


def test_a_line_that_could_not_be_read_is_counted_alone() -> None:
    _open(("parse_failed", UNREAD, timedelta(0)), _delisted("SD"), _delisted("US"))

    notice = _bell()["unreadable_prices"]

    assert notice["count"] == 1, "two delistings were counted as lines nobody could read"
    assert notice["detail"].startswith("1 line(s) looked like prices and were not understood")


def test_sixty_delistings_do_not_push_a_line_that_could_not_be_read_out_of_the_bell() -> None:
    """The bell reads the newest fifty open alerts. Asked for every code, a buyer that dropped
    sixty countries after a line went unread filled all fifty, and that line's notice was gone."""
    _open(
        ("parse_failed", UNREAD, timedelta(hours=1)),
        *(_delisted(f"Z{i:02d}") for i in range(60)),
    )

    assert _bell()["unreadable_prices"]["count"] == 1
