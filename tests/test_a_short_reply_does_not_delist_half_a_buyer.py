"""A price list that arrived short must not be read as a buyer withdrawing.

From the 2026-09-07 audit. ``_ask`` ingests the bot's answer with ``full_list=True``, and
``_sweep_delisted`` then marks **every country absent from it** as delisted. That is the right
reading of a complete answer and a catastrophic reading of an incomplete one.

TG-Lion's list measures 3,843 UTF-16 units against Telegram's 4,096-unit cap on a single
message. About thirteen more countries and it splits in two — at which point half the buyer's
countries are delisted every hour, relisted the moment a whole one arrives, and delisted again
on the next split. Nothing in the run would look wrong; the buyer would simply appear to have
stopped buying half the world.

The guard is deliberately not a byte count. A reply can be short because the buyer genuinely
withdrew, and the app cannot tell those apart from the text — but it *can* tell that a list
carrying a fraction of what the same buyer published an hour ago deserves a human before it
takes 60 countries off the board.
"""

from __future__ import annotations

from sqlalchemy import select

from app.server.infra.db import session_scope
from app.server.infra.models import Buyer, BuyerCountryPrice, PriceAlert


def _buyer(session) -> Buyer:
    buyer = session.scalar(select(Buyer).where(Buyer.key == "tglion"))
    if buyer is None:
        buyer = Buyer(
            key="tglion",
            display_name="TG-LioN | API",
            bot_handle="@tglion",
            peer_id=555,
            active=True,
        )
        session.add(buyer)
        session.flush()
    return buyer


#: Real dial codes, in a shape the parser reads (`+963\u2013SY: 0.50$`).
DIAL = {
    "sy": 963,
    "th": 66,
    "fk": 500,
    "xk": 383,
    "sn": 221,
    "bn": 673,
    "nr": 674,
    "iq": 964,
    "ve": 58,
    "kz": 7,
}
ISOS = list(DIAL)


def _list(isos: list[str]) -> str:
    return "\n".join(f"+{DIAL[i]}\u2013{i.upper()}: 0.50$" for i in isos)


def _delisted(session) -> set[str]:
    return {
        r.country_iso
        for r in session.scalars(
            select(BuyerCountryPrice).where(BuyerCountryPrice.delisted_at.is_not(None))
        )
    }


def test_a_complete_list_still_delists_what_the_buyer_dropped(data_dir) -> None:
    """The behaviour being guarded, not removed: a whole answer that omits a country is
    evidence the buyer has stopped buying it."""
    from app.server.services.pricing import ingest_price_list

    with session_scope() as session:
        buyer = _buyer(session)
        ingest_price_list(session, buyer, _list(ISOS), source="command", full_list=True)
        session.flush()
        # One country genuinely gone, the rest intact.
        ingest_price_list(session, buyer, _list(ISOS[:-1]), source="command", full_list=True)
        session.flush()
        assert _delisted(session) == {"kz"}


def test_a_reply_carrying_a_fraction_of_the_list_does_not_sweep(data_dir) -> None:
    """The split-message case. Half the list arriving must not take the other half off."""
    from app.server.services.pricing import ingest_price_list

    with session_scope() as session:
        buyer = _buyer(session)
        ingest_price_list(session, buyer, _list(ISOS), source="command", full_list=True)
        session.flush()

        # Telegram delivered only the first three of ten.
        ingest_price_list(session, buyer, _list(ISOS[:3]), source="command", full_list=True)
        session.flush()

        assert _delisted(session) == set(), "a short answer is not a withdrawal"


def test_a_truncated_reply_says_so_once(data_dir) -> None:
    """It is not silent about refusing — a guard nobody hears about is a guard that hides a
    real withdrawal — but it says it once, not once an hour."""
    from app.server.services.pricing import ingest_price_list

    with session_scope() as session:
        buyer = _buyer(session)
        ingest_price_list(session, buyer, _list(ISOS), source="command", full_list=True)
        session.flush()
        for _ in range(3):
            ingest_price_list(session, buyer, _list(ISOS[:3]), source="command", full_list=True)
            session.flush()

        open_alerts = list(
            session.scalars(
                select(PriceAlert).where(
                    PriceAlert.code == "short_list", PriceAlert.acknowledged_at.is_(None)
                )
            )
        )
    assert len(open_alerts) == 1


def test_a_buyer_with_nothing_on_record_is_not_guarded(data_dir) -> None:
    """The first list a buyer ever publishes has nothing to be short against."""
    from app.server.services.pricing import ingest_price_list

    with session_scope() as session:
        buyer = _buyer(session)
        ingest_price_list(session, buyer, _list(ISOS[:2]), source="command", full_list=True)
        session.flush()
        assert _delisted(session) == set()
        rows = session.scalars(select(BuyerCountryPrice)).all()
    assert len(rows) == 2
