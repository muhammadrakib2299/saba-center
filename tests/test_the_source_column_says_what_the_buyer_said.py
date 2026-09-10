"""The *Source* column carries the buyer's own sentence, and every sentence it can carry fits.

The column printed how a sale reached the books — *run · by hand · buyer's chat* — which on a
reconciled page is the same answer on every row. What it could not say was the one thing behind
every figure beside it: the sentence the bot sent. `Sale.raw_price_line` has held that since P2
(**972 of 972** sales on the operator's installation carry one) and reached exactly two places,
the CSV export and a per-sale evidence endpoint nothing links to.

These tests hold the two halves of moving it onto the row:

* **the API carries it** — `SaleOut.said` and `AccountSummary.sold_said`, the confirmation
  normally and the refusal once there is one, so one sale reads the same on the Sales page and
  on Inventory's Sold tab (**D66**);
* **the browser has a word for every one of them.** `saidWord` in `components/sale.tsx` is an
  ordered table of pattern → one short word, and a column 128px wide cannot print
  *"Congratulations, the number +… has been verified and 0.65$ has been added to your account"*.
  This reads that table out of the source and applies it to the wordings actually on record, so
  a buyer whose sentence nothing matches is a red test rather than a cell reading like a
  truncated paragraph.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

SALE_TSX = Path("app/web/src/components/sale.tsx")

#: Verbatim, from the operator's own chats. The three confirmations are every shape on record
#: (472 · 354 · 145 of 972); the refusals are the ones `parse_event` reads.
CONFIRMATIONS = {
    "🎉 Congrats +14734059404 Add 0.60$": "congrats",
    "🎉 Congratulations, the number +351960320803 has been verified and 0.65$ has been "
    "added to your account ✅": "verified",
    "🎉 Congratulations, number +66820937389 confirmed Send command /help to view the "
    "guide.": "confirmed",
}

#: TG-Lion's own receipt, verbatim — the message the operator was reading on 10 September.
TGLION_RECEIPT = (
    "Account Received completed-[ 🇻🇪 ]\n"
    "⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯\n"
    "• Number: +584244951134\n"
    "• Sell price: 0.90 USD ✓\n"
    "• Country wait time: 18 hrs ✓"
)

#: The receipt — the buyer holding the account with its own clock running. It is what a sale
#: says between the hand-over and the credit, which on a TG-Lion country is eighteen hours, and
#: it had no word of its own: the fallback sliced the sentence at 22 characters, so the
#: operator's own screen read *"Account Received compl"*.
RECEIPTS = {
    TGLION_RECEIPT: "account received",
    "📥 - Account received - Number • +447932325217 [ 🇬🇧 ] - Price ( 0.40 ) !": "account received",
}

REFUSALS = {
    "📵 | Number +447932325217 🇬🇧 rejected due to spam!  🔓 : TGX0gQ": "spam",
    "❄️ - The account +5978219717 is frozen by the company.": "frozen",
    "❄️ Freeze +34643850914 No Add": "frozen",
    "🔴 Spam +584245222484 No Add": "spam",
    "🔴 Deleted +584248712668 No Add": "deleted",
    "⚠️ Number verification expired.. - Number: +380964802015 - Reason: Number deleted "
    "or withdraw": "deleted",
    "👎 Number already exists": "duplicate",
    "😴 This country is full": "country full",
    "❕- Sorry, you must cancel two-step verification before adding the account.": "two-step",
    "❕ The account cannot be confirmed because the bot session with the number has been "
    "removed +584248888865!": "not verified",
}


def _table() -> list[tuple[re.Pattern[str], str]]:
    """`SAID_WORD` as the browser has it — read from the source rather than restated here.

    A copy of the table in this file would be a second home for the vocabulary, and the whole
    point of it having one home is that the two cannot drift. The patterns are JavaScript
    regexes with `/…/i`; every construct in them is one Python's `re` reads the same way, which
    is a constraint on the table worth having — a pattern only one engine understands is a
    pattern nobody can test.
    """
    source = SALE_TSX.read_text(encoding="utf-8")
    block = re.search(r"const SAID_WORD.*?\n\];", source, re.S)
    assert block is not None, "SAID_WORD is not in components/sale.tsx any more"
    pairs = re.findall(r"\[/(.+?)/i,\s*\"([^\"]+)\"\]", block.group(0))
    assert pairs, "no patterns parsed out of SAID_WORD"
    return [(re.compile(pattern, re.I), word) for pattern, word in pairs]


def _said_word(text: str) -> str:
    """`saidWord`'s ordered walk, in Python. Order is the whole of it (**B10**)."""
    for pattern, word in _table():
        if pattern.search(text):
            return word
    return ""


# ------------------------------------------------------------------- the vocabulary


@pytest.mark.parametrize("text,word", sorted(CONFIRMATIONS.items()))
def test_every_confirmation_on_record_has_a_word(text: str, word: str) -> None:
    assert _said_word(text) == word


@pytest.mark.parametrize("text,word", sorted(REFUSALS.items()))
def test_every_refusal_has_a_word(text: str, word: str) -> None:
    assert _said_word(text) == word


@pytest.mark.parametrize("text,word", sorted(RECEIPTS.items()))
def test_every_receipt_has_a_word(text: str, word: str) -> None:
    """Both buyers' receipts, in their own words. Neither matched anything until 2026-09-10,
    so both fell to the fallback — and for TG-Lion that cut inside a word."""
    assert _said_word(text) == word


def test_a_refusal_is_read_before_the_receipt_it_was_edited_over() -> None:
    """TG GET refuses by **editing its own receipt**, so the refused bubble still carries the
    words that acknowledged the number. Testing the confirmations first would read a refusal as
    a sale — which is the whole reason the table is ordered rather than a lookup."""
    edited = (
        "📥 - Account received - Number • +447932325217 [ 🇬🇧 ] - Price ( 0.40 ) !\n"
        "📵 | Number +447932325217 🇬🇧 rejected due to spam!  🔓 : TGX0gQ"
    )
    assert _said_word(edited) == "spam"


def test_nothing_recognised_is_not_forced_into_a_word() -> None:
    assert _said_word("the weather is fine today") == ""


def test_the_table_is_ordered_refusals_before_confirmations() -> None:
    """A guard on the property rather than on the list: the words a sale reads by must all sit
    below every refusal, so no edit can quietly promote one.

    *account received* joins that tail and is deliberately the last of it. TG GET refuses by
    editing its refusal **over** its own receipt, so one message can carry both; and a receipt
    that outranked a credit would leave a paid sale still reading as one being waited on."""
    words = [word for _pattern, word in _table()]
    not_a_refusal = {"verified", "confirmed", "congrats", "account received"}
    first_good = min(words.index(w) for w in not_a_refusal if w in words)
    assert set(words[first_good:]) <= not_a_refusal, (
        "a refusal was moved below a confirmation: a refused sale would read as a sold one"
    )
    assert words[-1] == "account received", (
        "the receipt must read below the credit, or a paid sale still says it is waiting"
    )


# --------------------------------------------------------------------------- the API


def test_the_api_carries_the_buyers_sentence(client, selling_world) -> None:
    """`said` on the sale row, and `sold_said` on the account row, from the same field."""
    from app.server.domain.states import Availability
    from app.server.infra.db import session_scope
    from app.server.infra.models import Sale
    from app.server.services import inventory
    from tests.conftest import SELL_PHONE, TEST_PASSPHRASE

    headers = {"X-Requested-With": "tg-sell"}
    client.post("/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=headers)

    line = "🎉 Congrats +34600333214 Add 0.90$"
    with session_scope() as session:
        from app.server.infra.db import utcnow
        from app.server.services import buyers as buyers_service

        account = inventory.get_account(session, SELL_PHONE)
        account.availability = Availability.SOLD
        session.add(
            Sale(
                account_phone=SELL_PHONE,
                account_country_iso=account.country_iso,
                buyer_id=buyers_service.get_buyer(session, "tglion").id,
                price_cents=90,
                currency="USD",
                price_source="bot_field",
                raw_price_line=line,
                source="buyer_history",
                sold_at=utcnow(),
            )
        )

    sales = client.get("/api/v1/sales", params={"buyer": "tglion"}).json()
    assert sales["items"], sales
    assert sales["items"][0]["said"] == line

    rows = client.get("/api/v1/accounts", params={"availability": "sold"}).json()
    row = next(r for r in rows["items"] if r["phone"] == SELL_PHONE)
    assert row["sold_said"] == line
    # And the browser has a word for it, which is the point of carrying it at all.
    assert _said_word(row["sold_said"]) == "congrats"


def test_a_sale_nobody_recorded_a_line_for_says_nothing(client, selling_world) -> None:
    """`null`, not an invented sentence. A reconstructed sale with no line is a real case and
    the cell draws *nothing recorded* rather than guessing at one."""
    from app.server.domain.states import Availability
    from app.server.infra.db import session_scope, utcnow
    from app.server.infra.models import Sale
    from app.server.services import buyers as buyers_service
    from app.server.services import inventory
    from tests.conftest import SELL_PHONE, TEST_PASSPHRASE

    headers = {"X-Requested-With": "tg-sell"}
    client.post("/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=headers)
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        account.availability = Availability.SOLD
        session.add(
            Sale(
                account_phone=SELL_PHONE,
                account_country_iso=account.country_iso,
                buyer_id=buyers_service.get_buyer(session, "tglion").id,
                price_cents=0,
                currency="USD",
                price_source="unstated",
                raw_price_line=None,
                source="manual",
                sold_at=utcnow(),
            )
        )
    sales = client.get("/api/v1/sales", params={"buyer": "tglion"}).json()
    assert sales["items"][0]["said"] is None


# ------------------------------------------------------------------- the column order


def test_the_buyers_come_back_in_the_order_this_installation_knows_them(client) -> None:
    """TG-LioN · TG GET · NewOne · BOT - STAR — the order the operator names them in, and the
    order `SEEDS` has defined since the beginning.

    It used to be alphabetical by `Buyer.key`, which is a machine order over a string no screen
    shows: it put *BOT - STAR* first and *TG-LioN* last on every picker and on the price
    matrix's columns, for no reason a person could see. The matrix draws one column per active
    buyer in the order this list returns them, so this is the test that keeps them in it.
    """
    from app.server.infra.db import session_scope
    from app.server.services import buyers as buyers_service
    from tests.conftest import TEST_PASSPHRASE

    headers = {"X-Requested-With": "tg-sell"}
    client.post("/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=headers)
    with session_scope() as session:
        buyers_service.seed_buyers(session)

    rows = client.get("/api/v1/buyers").json()
    assert [row["key"] for row in rows] == ["tglion", "tg_get2", "newone", "botstar"]
    # …which is the seed order rather than a list written out twice.
    assert [row["key"] for row in rows] == [seed.key for seed in buyers_service.SEEDS]


def test_a_switched_off_buyer_sinks_below_the_ones_in_use(client) -> None:
    from app.server.infra.db import session_scope
    from app.server.services import buyers as buyers_service
    from tests.conftest import TEST_PASSPHRASE

    headers = {"X-Requested-With": "tg-sell"}
    client.post("/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=headers)
    with session_scope() as session:
        buyers_service.seed_buyers(session)
        buyers_service.get_buyer(session, "tglion").active = False

    keys = [row["key"] for row in client.get("/api/v1/buyers").json()]
    assert keys == ["tg_get2", "newone", "botstar", "tglion"]
