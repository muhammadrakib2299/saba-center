"""Of two orders a buyer holds for one country, the one that can be sold into is the price.

Found by the 2026-11-11 review (`docs/REVIEW-2026-11-11.md`, **P6**). A mini-app buyer's
order book can carry two orders for one country, and the price table holds one row per buyer
and country, so one of them is picked. It was picked on price first: the dearer order won
even with nothing left to buy, the country was written *Full*, and routing stopped sending
stock to a buyer that had an open order for it a few cents lower.

An order with nothing left is not an offer. Open comes first; price decides among the open
ones, and only when every order for the country is full does the country read *Full*.
"""

from __future__ import annotations

from app.server.domain.states import Capacity
from app.server.infra.miniapp.gateway import Order
from app.server.services.price_sync import _best_per_country, _quote_from_order


def _order(iso: str, cents: int, capacity: int) -> Order:
    return Order(
        uuid=f"{iso}-{cents}-{capacity}",
        country_iso=iso,
        country_name=iso.upper(),
        dial_code="+1",
        required_prefix="+1",
        price_cents=cents,
        capacity=capacity,
        verification_seconds=86400,
    )


def _the_price(orders: list[Order]) -> tuple[int, Capacity, int]:
    (best,) = _best_per_country(orders)
    quote = _quote_from_order(best)
    return quote.price_cents, quote.capacity, quote.qty_wanted


def test_a_full_order_does_not_hide_an_open_one() -> None:
    """The review's case: 50c with nothing left, 40c wanting fifty."""
    orders = [_order("bb", 50, 0), _order("bb", 40, 50)]

    assert _the_price(orders) == (40, Capacity.OPEN, 50)
    assert _the_price(list(reversed(orders))) == (40, Capacity.OPEN, 50)


def test_among_open_orders_the_dearer_one_is_still_the_price() -> None:
    """Barbados on 2026-09-09, as it always was."""
    orders = [_order("bb", 40, 50), _order("bb", 50, 3)]

    assert _the_price(orders) == (50, Capacity.OPEN, 3)
    assert _the_price(list(reversed(orders))) == (50, Capacity.OPEN, 3)


def test_a_tie_on_price_goes_to_the_one_with_more_left() -> None:
    orders = [_order("bb", 50, 3), _order("bb", 50, 80)]

    assert _the_price(orders) == (50, Capacity.OPEN, 80)


def test_a_country_reads_full_only_when_every_order_for_it_is() -> None:
    """…and then at the dearer figure, which is what the buyer would pay if it reopened."""
    orders = [_order("bb", 40, 0), _order("bb", 50, 0)]

    assert _the_price(orders) == (50, Capacity.FULL, 0)


def test_each_country_is_judged_on_its_own() -> None:
    best = {
        order.country_iso: order.price_cents
        for order in _best_per_country(
            [_order("bb", 50, 0), _order("bb", 40, 50), _order("jm", 70, 0), _order("jm", 30, 0)]
        )
    }

    assert best == {"bb": 40, "jm": 70}
