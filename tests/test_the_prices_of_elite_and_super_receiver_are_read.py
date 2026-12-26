"""The channels of @ELITETGBOT and @SuperReceiverBot are read, one country to a post.

Read in the owner's own Telegram on 2026-12-26, the day the two were added as buyers. Neither shape
was one the parser knew. SuperReceiver's has the country on one line and the price on the next, so
a post gave no price and no complaint either; each of Elite's was reported as a line that could not
be read. Their columns on the Prices page would have stayed empty, and routing blind to them.

The fixtures are the posts of that day in the buyers' own shape
(``tests/fixtures/transcripts/README.md``), a rule of ``=`` between two posts.
"""

from __future__ import annotations

from pathlib import Path

from app.server.domain.price_parsers import as_one_list, looks_like_price, parse_price_list
from app.server.domain.states import Capacity

FIXTURES = Path(__file__).parent / "fixtures" / "prices"


def _posts(name: str) -> list[str]:
    return (FIXTURES / name).read_text(encoding="utf-8").split("\n====\n")


def _read(name: str) -> tuple[dict, list[str]]:
    quotes, unread = {}, []
    for post in _posts(name):
        result = parse_price_list(post)
        quotes |= {q.country_iso: q for q in result.quotes}
        unread += result.unparsed
    return quotes, unread


def test_every_post_of_elite_is_one_price():
    quotes, unread = _read("elite_channel.txt")
    assert unread == []
    assert len(quotes) == len(_posts("elite_channel.txt")) == 21
    uae = quotes["ae"]
    assert (uae.dial_code, uae.price_cents, uae.qty_wanted) == ("+971", 60, 1000)
    # +1 is a dozen countries and +7 is two: the letters say which.
    assert quotes["us"].price_cents == 10 and quotes["pr"].price_cents == 30
    assert quotes["ru"].price_cents == 55 and "kz" not in quotes


def test_every_post_of_super_receiver_is_one_price_but_the_one_that_disagrees_with_itself():
    quotes, unread = _read("super_receiver_channel.txt")
    assert len(quotes) == len(_posts("super_receiver_channel.txt")) - 1 == 26
    libya = quotes["ly"]
    assert (libya.dial_code, libya.price_cents, libya.qty_wanted) == ("+218", 50, 1000)
    assert quotes["sa"].qty_wanted == 500 and quotes["tr"].qty_wanted == 10001
    # American Samoa with its area code on it, as TG-LioN prints Puerto Rico.
    assert (quotes["as"].dial_code, quotes["as"].price_cents) == ("+1", 50)

    # Cayman is printed with +345: its area code, and no country's calling code. A price whose two
    # halves disagree is never guessed; it is reported, with the country and the price on one line.
    assert "ky" not in quotes
    assert len(unread) == 1
    assert "🇰🇾" in unread[0] and "0.5$" in unread[0]
    assert looks_like_price(unread[0]), "the alert is not retired as something that was no price"


def test_a_country_nobody_wants_more_of_is_full():
    post = _posts("super_receiver_channel.txt")[0].replace("Quantity - 1000", "Quantity - 0")
    assert parse_price_list(post).quotes[0].capacity is Capacity.FULL
    post = _posts("elite_channel.txt")[0].replace("Stock: 1000", "Stock: 0")
    assert parse_price_list(post).quotes[0].capacity is Capacity.FULL


def test_a_price_is_never_given_to_the_country_of_another_post():
    """The price line alone names no country, and the one above it belongs to the last post."""
    first, second = _posts("super_receiver_channel.txt")[:2]
    second = second.replace("Quantity - 1000", "Quantity - 7")
    without_its_country = "\n".join(x for x in second.splitlines() if "Country" not in x)
    result = parse_price_list(f"{first}\n{without_its_country}")
    assert [(q.country_iso, q.price_cents) for q in result.quotes] == [("ly", 50)]
    assert result.quotes[0].qty_wanted == 1000, "nor its quantity"
    assert result.unparsed == ["💰 - Price - 0.5$"], "and it is reported, not dropped"


# ------------------------------------------------------------- posts that are read as one list


def _together(*posts: str):
    return parse_price_list(as_one_list(posts))


def test_the_quantity_of_a_post_that_was_not_read_is_not_the_last_countrys():
    """A channel's posts are read together, a week of them. *Stock: 0* under a price that could not
    be read closed the country of the post before it."""
    first = _posts("elite_channel.txt")[0]
    unread = "- United Kingdom 🇬🇧\n\n- $0.80 |  +44 ( UK )\n\n- Stock: 0 • Time: 3600s ."
    for result in (_together(first, unread), parse_price_list(f"{first}\n{unread}")):
        assert [(q.country_iso, q.qty_wanted) for q in result.quotes] == [("ae", 1000)]
        assert result.quotes[0].capacity is not Capacity.FULL
        assert result.unparsed == ["- $0.80 |  +44 ( UK )"]


def test_a_price_in_another_currency_is_reported_with_its_country():
    libya, tunisia = _posts("super_receiver_channel.txt")[:2]
    tunisia = tunisia.replace("0.5$", "0.5 USDT").replace("Quantity - 1000", "Quantity - 0")
    for result in (_together(libya, tunisia), parse_price_list(f"{libya}\n{tunisia}")):
        assert [(q.country_iso, q.qty_wanted) for q in result.quotes] == [("ly", 1000)]
        assert result.quotes[0].capacity is not Capacity.FULL
        assert len(result.unparsed) == 1
        assert "🇹🇳" in result.unparsed[0] and "0.5 USDT" in result.unparsed[0]
        assert looks_like_price(result.unparsed[0]), "the alert is not retired at the next pass"


def test_a_country_without_a_price_does_not_take_the_next_posts():
    tunisia = _posts("super_receiver_channel.txt")[1].replace("0.5$", "closed")
    kosovo = _posts("super_receiver_channel.txt")[0].replace("🇱🇾 Libya - +218", "Kosovo - +383")
    result = _together(tunisia, kosovo.replace("0.5$", "0.9$"))
    assert result.quotes == []
    assert result.unparsed == ["💰 - Price - 0.9$"]
