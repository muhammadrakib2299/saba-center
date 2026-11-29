"""A country whose line could not be read is not a country the buyer stopped buying.

Found by the 2026-11-11 review (`docs/REVIEW-2026-11-11.md`, **P4**). A price command's
answer is the buyer's whole list, so a country absent from it is delisted. *Absent* was
decided from the lines that **parsed**: a line the parser could not read — a new word after
the price, a range where a number was — left its country out of the count, and the country
was delisted with *"… is no longer in the list"* while its line was sitting in the answer.
The same pass raised a *cannot read this line* notice about it, so the bell said two things
about one country and only one of them was true.

A line that was not read still says which country it is about: its flag, or its calling
code. Those countries are left as they are — not delisted, not relisted, their old price
going stale by itself — and the notice about the line is what a person acts on.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.server.domain.price_parsers import countries_named
from app.server.domain.states import Transport
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Buyer, BuyerCountryPrice, PriceAlert
from app.server.schema import ensure_schema
from app.server.services import pricing

#: Twelve countries, enough for the short-list guard to be awake (it sleeps under ten).
LIST = {
    "mx": "+52 | 🇲🇽 | Mexico | 0.45$",
    "uz": "+998 | 🇺🇿 | Uzbekistan | 0.40$",
    "de": "+49 | 🇩🇪 | Germany | 1.85$",
    "fr": "+33 | 🇫🇷 | France | 1.20$",
    "es": "+34 | 🇪🇸 | Spain | 0.95$",
    "br": "+55 | 🇧🇷 | Brazil | 0.60$",
    "ar": "+54 | 🇦🇷 | Argentina | 0.55$",
    "co": "+57 | 🇨🇴 | Colombia | 0.50$",
    "pe": "+51 | 🇵🇪 | Peru | 0.50$",
    "cl": "+56 | 🇨🇱 | Chile | 0.70$",
    "tr": "+90 | 🇹🇷 | Turkey | 0.80$",
    "eg": "+20 | 🇪🇬 | Egypt | 0.35$",
}
MX_UNREADABLE = "+52 | 🇲🇽 | Mexico | from 0.45$ to 0.50$"


@pytest.fixture
def buyer():
    ensure_schema()
    with session_scope() as session:
        row = Buyer(
            key="tglion",
            display_name="TG-Lion",
            bot_handle="tglion_bot",
            active=True,
            transport=Transport.BOT_CHAT,
        )
        session.add(row)
        session.flush()
        buyer_id = row.id
    _the_bot_answers(buyer_id, LIST.values())
    return buyer_id


def _the_bot_answers(buyer_id: int, lines, *, whole: bool = True) -> pricing.PriceSyncReport:
    with session_scope() as session:
        return pricing.ingest_price_list(
            session,
            session.get(Buyer, buyer_id),
            "\n".join(lines),
            source="command",
            actor="test",
            full_list=whole,
        )


def _row(buyer_id: int, iso: str) -> BuyerCountryPrice:
    with session_scope() as session:
        row = session.get(BuyerCountryPrice, (buyer_id, iso))
        session.expunge(row)
        return row


def _open_alerts(buyer_id: int, code: str) -> list[str]:
    with session_scope() as session:
        return [
            alert.detail or ""
            for alert in session.scalars(
                select(PriceAlert).where(
                    PriceAlert.buyer_id == buyer_id,
                    PriceAlert.code == code,
                    PriceAlert.acknowledged_at.is_(None),
                )
            )
        ]


def _the_list_with(**changed: str | None) -> list[str]:
    """The same list with some lines replaced, or left out (``None``)."""
    lines = dict(LIST)
    for iso, line in changed.items():
        if line is None:
            del lines[iso]
        else:
            lines[iso] = line
    return list(lines.values())


def test_the_rig_reads_all_twelve(buyer):
    with session_scope() as session:
        on_record = session.scalars(
            select(BuyerCountryPrice.country_iso).where(BuyerCountryPrice.buyer_id == buyer)
        ).all()
    assert sorted(on_record) == sorted(LIST)


def test_a_country_whose_line_was_not_read_is_not_delisted(buyer):
    report = _the_bot_answers(buyer, _the_list_with(mx=MX_UNREADABLE))

    assert _row(buyer, "mx").delisted_at is None, "delisted, with its line in the answer"
    assert "mx" not in report.delisted
    assert _open_alerts(buyer, "delisted") == []


def test_the_line_is_still_reported_as_unreadable(buyer):
    """The one true thing the bell has to say about it."""
    _the_bot_answers(buyer, _the_list_with(mx=MX_UNREADABLE))

    assert _open_alerts(buyer, "parse_failed") == [MX_UNREADABLE]


def test_its_old_price_is_left_to_go_stale(buyer):
    """Nothing is invented for it: the price and the moment it was last read stay."""
    before = _row(buyer, "mx")

    _the_bot_answers(buyer, _the_list_with(mx=MX_UNREADABLE))

    after = _row(buyer, "mx")
    assert (after.price_cents, after.observed_at) == (before.price_cents, before.observed_at)


def test_a_country_that_is_really_gone_is_still_delisted(buyer):
    """The sweep itself, in the same answer as an unreadable line."""
    report = _the_bot_answers(buyer, _the_list_with(mx=MX_UNREADABLE, uz=None))

    assert report.delisted == ["uz"]
    assert _row(buyer, "uz").delisted_at is not None
    assert _row(buyer, "mx").delisted_at is None


def test_a_calling_code_two_countries_share_keeps_them_both(buyer):
    """`+7` is Russia and Kazakhstan. The line does not say which, so neither is called gone:
    keeping one too many costs an offer; delisting one that is still bought costs the board."""
    with session_scope() as session:
        for iso in ("ru", "kz"):
            session.add(
                BuyerCountryPrice(
                    buyer_id=buyer,
                    country_iso=iso,
                    price_cents=120,
                    source="command",
                    observed_at=utcnow() - timedelta(hours=1),
                )
            )

    _the_bot_answers(buyer, [*LIST.values(), "+7 | Russia / Kazakhstan | 1.2$ each"])

    assert _row(buyer, "ru").delisted_at is None
    assert _row(buyer, "kz").delisted_at is None


def test_a_delisted_country_is_not_relisted_by_a_line_nobody_could_read(buyer):
    """Left as it is, both ways: there is no price to relist it at."""
    _the_bot_answers(buyer, _the_list_with(mx=None))
    assert _row(buyer, "mx").delisted_at is not None

    report = _the_bot_answers(buyer, _the_list_with(mx=MX_UNREADABLE))

    assert _row(buyer, "mx").delisted_at is not None
    assert report.relisted == []


def test_prose_with_a_dollar_in_it_protects_nobody(buyer):
    """`Bonus: $5 for 100 accounts` is reported unreadable and names no country."""
    report = _the_bot_answers(buyer, [*_the_list_with(uz=None), "Bonus: $5 for 100 accounts"])

    assert report.delisted == ["uz"]


def test_a_fragment_still_delists_nothing(buyer):
    _the_bot_answers(buyer, [LIST["de"], MX_UNREADABLE], whole=False)

    with session_scope() as session:
        gone = session.scalars(
            select(BuyerCountryPrice.country_iso).where(
                BuyerCountryPrice.buyer_id == buyer, BuyerCountryPrice.delisted_at.is_not(None)
            )
        ).all()
    assert gone == []


@pytest.mark.parametrize(
    ("line", "named"),
    [
        (MX_UNREADABLE, {"mx"}),
        ("🇲🇽 Mexico ~ $0.45 each", {"mx"}),  # the flag alone
        ("Mexico (+52) ~ $0.45 each", {"mx"}),  # the calling code alone
        ("+7 | Russia / Kazakhstan | 1.2$ each", {"ru", "kz"}),
        ("Bonus: $5 for 100 accounts", set()),
        ("[ $0.7 | Quantity: +300000 ]", set()),  # a quantity is not a calling code
        ("+0 | 🇦🇶 | Antarctica | 0.1$", {"aq"}),  # no calling code; the flag still says
    ],
)
def test_which_countries_a_line_names(line, named):
    assert countries_named(line) == named


def test_a_shared_code_with_an_area_code_on_it_names_the_whole_code():
    """`+1787` is Puerto Rico, written with its area code. All of `+1` is kept."""
    named = countries_named("+1787 | Puerto Rico | 0.3$ each")

    assert {"pr", "us", "ca"} <= named
