"""A run that ends leaves the stock where the buyer's own words put it, and says so on the row.

Before this, nine of the ten things a buyer can say about a number ended the same way: back in
the sellable pool, with nothing on the account to show a bot had just refused it. The next run
offered a deleted number to the next buyer; the only record of *"❄️ - The account is frozen by
the company"* was a transcript behind an offer id; and three of the operator's most common
refusals — 46 ``🔴 Deleted``, 41 ``🔴 Spam``, 38 ``cancel two-step verification`` on the record —
were not read at all.

What these tests hold:

* **the three replies that were read as nothing now parse**, and nothing that already parsed
  changed its meaning;
* **one reply, one destination** — a freeze, a deletion and a spam limit are all the ``rejected``
  verdict and three different buckets, which is why the table is keyed on the buyer's own event
  rather than on the verdict;
* **only the number's own faults leave the pool.** A full country, our own live session and a bot
  under maintenance get the note and keep the number sellable, because none of them will still be
  true tomorrow;
* **a duplicate is filed at once.** *Number already exists* from any buyer moves the number to
  the Duplicate tab, and the note names which buyers pricing its country have not seen it, so a
  release to try one of them is an informed click (§239, reversing the 10 Sept rule);
* **the note is appended, never overwritten**, and the buyer's sentence is quoted rather than
  paraphrased — the operator's own note survives a run, and a marker can be written against the
  evidence;
* **a sold account is never touched here.** Settlement is the one door (**B7**, **I3**).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from app.server.domain.buyer_messages import EventKind, parse_event
from app.server.domain.states import AccountDisposition, Availability, Liveness
from app.server.infra.db import session_scope
from app.server.infra.models import Account, Buyer, BuyerCountryPrice, Offer
from app.server.services import inventory, outcomes, selling
from app.server.services.importing import Importer
from tests.conftest import make_pair

PHONE = "584248712668"
OTHER = "584245222484"


# ------------------------------------------------------------- the three unread replies


@pytest.mark.parametrize(
    "text,kind,phone",
    [
        ("🔴 Deleted +584248712668 No Add", EventKind.DELETED, "584248712668"),
        ("🔴 Spam +584245222484 No Add", EventKind.REJECTED, "584245222484"),
        (
            "❕- Sorry, you must cancel two-step verification before adding the account "
            "due to tight restrictions.",
            EventKind.TWO_STEP_REFUSED,
            "",
        ),
    ],
)
def test_the_replies_that_were_read_as_nothing(text: str, kind: EventKind, phone: str) -> None:
    """TG-Lion's other two per-number verdicts, and the two-step refusal both other buyers send.

    The first two arrive in the same burst as that buyer's ``🎉 Congrats … Add 0.90$`` lines, so
    the buyer signed in and is reporting what it found. The third arrives instead of the receipt
    and names nobody — it is the answer to the number just sent.
    """
    event = parse_event(text)
    assert event is not None, text
    assert event.kind is kind
    assert event.phone == phone


def test_the_spam_line_files_where_the_other_buyers_spam_line_files() -> None:
    """One fact, one bucket, whichever of the three buyers said it.

    TG-Lion's ``🔴 Spam … No Add`` and TG GET's ``rejected due to spam`` are the same news, and
    ``refusals.is_spam`` reads the detail's opening words to recognise either.
    """
    from app.server.services import refusals

    lion = parse_event("🔴 Spam +584245222484 No Add")
    tgget = parse_event("📵 | Number +447932325217 🇬🇧 rejected due to spam!  🔓 : TGX0gQ")
    assert lion is not None and tgget is not None
    assert refusals.is_spam(lion) and refusals.is_spam(tgget)
    assert outcomes.outcome_for(lion) == outcomes.outcome_for(tgget)


def test_asking_for_the_password_and_refusing_it_are_different_events_one_bucket() -> None:
    """TG-Lion asks for the cloud password and will go on if it is given one; the other two want
    it removed. Only one of those can be answered, so they are two events — and both end with
    the account in the 2FA bucket, which is where the operator clears it."""
    asked = parse_event("[🇩🇪]-Send Password [two-step]")
    refused = parse_event("Sorry, you must cancel two-step verification before adding the account")
    assert asked is not None and refused is not None
    assert asked.kind is not refused.kind
    assert outcomes.outcome_for(asked).availability is Availability.LOCKED_2FA
    assert outcomes.outcome_for(refused).availability is Availability.LOCKED_2FA


# ------------------------------------------------------------------- one reply, one bucket


@pytest.mark.parametrize(
    "text,availability,disposition",
    [
        ("🔴 Deleted +584248712668 No Add", Availability.QUARANTINED, AccountDisposition.DELETED),
        ("🔴 Spam +584245222484 No Add", Availability.QUARANTINED, AccountDisposition.FROZEN),
        ("❄️ Freeze +34643850914 No Add", Availability.QUARANTINED, AccountDisposition.FROZEN),
        (
            "❄️ - The account +5978219717 is frozen by the company.",
            Availability.QUARANTINED,
            AccountDisposition.FROZEN,
        ),
        ("[🇩🇪]-Send Password [two-step]", Availability.LOCKED_2FA, None),
    ],
)
def test_a_fault_of_the_number_takes_it_out_of_the_pool(text, availability, disposition) -> None:
    outcome = outcomes.outcome_for(parse_event(text))
    assert outcome is not None and outcome.leaves_pool
    assert outcome.availability is availability
    assert outcome.disposition is disposition


@pytest.mark.parametrize(
    "text",
    [
        "😴 This country is full",
        "❗ Cannot verify the account with number +447507346261, you have an active session. "
        "Please wait 24 hours to verify the number",
        "-The bot is under maintenance, please be patient..",
    ],
)
def test_what_is_not_the_numbers_fault_keeps_it_sellable(text: str) -> None:
    """A full country is the buyer's business, a live session is ours, and a bot under
    maintenance is nobody's. None of the three will still be true tomorrow, and a number set
    aside for one of them is stock removed from sale for a reason that has already passed."""
    outcome = outcomes.outcome_for(parse_event(text))
    assert outcome is not None
    assert not outcome.leaves_pool
    assert outcome.availability is None and outcome.disposition is None


def test_a_reply_about_nothing_files_nothing() -> None:
    assert outcomes.outcome_for(parse_event("hello there")) is None
    assert outcomes.outcome_for(None) is None


def test_a_duplicate_is_not_in_the_table_at_all() -> None:
    """It is the one answer that depends on something other than the reply — whether a buyer is
    left — so it has a function of its own rather than a row here."""
    event = parse_event("👎 Number already exists")
    assert event is not None and event.kind is EventKind.DUPLICATE
    assert outcomes.outcome_for(event) is None


# --------------------------------------------------------------------------- the world


@pytest.fixture()
def stock(data_dir: Path, tmp_path: Path):
    """One sellable Venezuelan number, and three buyers that publish a price for Venezuela."""
    from app.server.services import buyers as buyers_service

    source = tmp_path / "delivery"
    make_pair(source, PHONE)
    Importer().run(source, verify_after=False, check_proxies=False)
    with session_scope() as session:
        buyers_service.seed_buyers(session)
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        assert account is not None
        account.availability = Availability.SELLABLE
        account.liveness = Liveness.ALIVE
        account.country_iso = "ve"
        for key, cents in (("tglion", 90), ("tg_get2", 85), ("botstar", 80)):
            buyer = buyers_service.get_buyer(session, key)
            # Live runs are earned, never defaulted (**C1**), and *buyers left to try* means
            # buyers a run can be started for: a bot the operator has not reviewed is a hand
            # sale, and naming it as "left to try" is the defect **D85** cites (§239–§243
            # review, finding 7). So the fixture says what the real installation says.
            buyer.live_runs_enabled = True
            session.add(BuyerCountryPrice(buyer_id=buyer.id, country_iso="ve", price_cents=cents))
    yield


def _account(session):
    return session.scalar(select(Account).where(Account.phone == PHONE))


def _buyer_id(session, key: str) -> int:
    return session.scalar(select(Buyer.id).where(Buyer.key == key))


def _spend(session, account, buyer_key: str, verdict: str = "duplicate") -> None:
    """Record that this buyer has already been offered this number, the way **B6** reads it."""
    session.add(
        Offer(
            account_id=account.id,
            account_phone=account.phone,
            buyer_id=_buyer_id(session, buyer_key),
            attempt_no=1,
            state="settled",
            verdict=verdict,
            dry_run=False,
        )
    )
    session.flush()


# ------------------------------------------------------------------------ the duplicate


def test_a_duplicate_is_filed_at_once_and_the_note_says_who_has_not_seen_it(stock) -> None:
    """The operator's decision of 2026-09-15 (§239): *Number already exists* from any buyer
    puts the number on the Duplicate tab there and then. The words name the buyers pricing the
    country that have not been offered it — by display name — so a release is informed."""
    with session_scope() as session:
        account = _account(session)
        outcome = outcomes.duplicate_outcome(
            session, account, buyer_id=_buyer_id(session, "tglion")
        )
        assert outcome.leaves_pool
        assert outcome.availability is Availability.QUARANTINED
        assert outcome.disposition is AccountDisposition.DUPLICATE
        assert outcome.words == "already sent — not yet: BOT - STAR, TG GET"

        outcomes.file_outcome(
            session,
            account,
            buyer_name="TG_Lion",
            outcome=outcome,
            event=parse_event("👎 Number already exists"),
        )
        assert account.availability is Availability.QUARANTINED
        assert account.disposition is AccountDisposition.DUPLICATE
        assert "TG_Lion: already sent — not yet: BOT - STAR, TG GET" in account.notes
        assert "👎 Number already exists" in account.notes


def test_the_last_buyer_says_so_and_a_buyer_already_spent_is_not_named(stock) -> None:
    with session_scope() as session:
        account = _account(session)
        _spend(session, account, "tglion")
        second = outcomes.duplicate_outcome(
            session, account, buyer_id=_buyer_id(session, "tg_get2")
        )
        assert second.leaves_pool
        assert second.words == "already sent — not yet: BOT - STAR"

        _spend(session, account, "tg_get2")
        _spend(session, account, "botstar")
        final = outcomes.duplicate_outcome(session, account, buyer_id=_buyer_id(session, "botstar"))
        assert final.leaves_pool
        assert final.words == "already sent — every buyer for this country has seen it"
        assert final.disposition is AccountDisposition.DUPLICATE


def test_a_country_nobody_else_prices_is_still_a_duplicate(stock) -> None:
    """*Nobody else prices this country* and *everybody has seen it* are different facts and
    the note keeps them apart — but since §239 neither keeps the number in the pool."""
    with session_scope() as session:
        account = _account(session)
        for row in session.scalars(select(BuyerCountryPrice)).all():
            if row.buyer_id != _buyer_id(session, "tglion"):
                session.delete(row)
        session.flush()
        outcome = outcomes.duplicate_outcome(
            session, account, buyer_id=_buyer_id(session, "tglion")
        )
        assert outcome.leaves_pool
        assert outcome.words == "already sent — nobody else prices this country"


def test_a_country_nobody_prices_has_no_next_buyer(stock) -> None:
    """An account with no country cannot be routed at all, so there is no buyer to wait for."""
    with session_scope() as session:
        account = _account(session)
        account.country_iso = None
        assert outcomes.buyers_left_for(session, account) == []


def test_a_full_country_is_not_a_buyer_spent(stock) -> None:
    """`country_full` and `stopped` mean the run never asked — the same exception the run's own
    pre-flight makes when it decides whether a number is still offerable (**B6**)."""
    with session_scope() as session:
        account = _account(session)
        _spend(session, account, "tglion", verdict="country_full")
        assert "tglion" in outcomes.buyers_left_for(session, account)


# ------------------------------------------------------------------------------ the note


def test_the_buyers_own_sentence_is_quoted_on_the_row(stock) -> None:
    with session_scope() as session:
        account = _account(session)
        event = parse_event("🔴 Deleted +584248712668 No Add")
        moved = outcomes.file_outcome(
            session,
            account,
            buyer_name="TG_Lion",
            outcome=outcomes.outcome_for(event),
            event=event,
        )
        assert moved is True
        assert account.availability is Availability.QUARANTINED
        assert account.disposition is AccountDisposition.DELETED
        assert "TG_Lion" in account.notes
        assert "the account is deleted" in account.notes
        # The evidence, verbatim — it is what a marker would be written against.
        assert "🔴 Deleted +584248712668 No Add" in account.notes


def test_an_operators_own_note_survives_a_run(stock) -> None:
    """The note is shared with whatever the operator typed there themselves, and losing that to
    a bot's sentence would be the worst possible trade."""
    with session_scope() as session:
        account = _account(session)
        account.notes = "bought cheap, worth a retry"
        event = parse_event("😴 This country is full")
        outcomes.file_outcome(
            session,
            account,
            buyer_name="TG_Lion",
            outcome=outcomes.outcome_for(event),
            event=event,
        )
        assert account.notes.startswith("bought cheap, worth a retry")
        assert "stopped taking this country" in account.notes
        assert account.availability is Availability.SELLABLE


def test_two_buyers_two_lines(stock) -> None:
    with session_scope() as session:
        account = _account(session)
        for name, text in (
            ("TG_Lion", "😴 This country is full"),
            ("Tg_gete", "-The bot is under maintenance, please be patient.."),
        ):
            event = parse_event(text)
            outcomes.file_outcome(
                session,
                account,
                buyer_name=name,
                outcome=outcomes.outcome_for(event),
                event=event,
            )
        assert len([line for line in account.notes.split("\n") if line.strip()]) == 2
        assert account.availability is Availability.SELLABLE


def test_a_reply_is_flattened_to_one_line(stock) -> None:
    """One reply is one line: the Note column draws two, and a bot that answers in a paragraph
    must not push the rest of the record off the row."""
    with session_scope() as session:
        account = _account(session)
        event = parse_event(
            "❗ Cannot verify the account with number +584248712668,\nyou have an active session.\n"
            "Please wait 24 hours to verify the number"
        )
        outcomes.file_outcome(
            session,
            account,
            buyer_name="Tg_gete",
            outcome=outcomes.outcome_for(event),
            event=event,
        )
        assert len([line for line in account.notes.split("\n") if line.strip()]) == 1


# --------------------------------------------------------------------------- the one door


def test_a_sold_account_is_never_moved_by_this(stock) -> None:
    """Nothing that reached this module sold — but a read-back can arrive after settlement has
    already moved the row, and this must never be the thing that takes a number out of `sold`."""
    with session_scope() as session:
        account = _account(session)
        account.availability = Availability.SOLD
        before = account.notes
        event = parse_event("🔴 Deleted +584248712668 No Add")
        moved = outcomes.file_outcome(
            session,
            account,
            buyer_name="TG_Lion",
            outcome=outcomes.outcome_for(event),
            event=event,
        )
        assert moved is False
        assert account.availability is Availability.SOLD
        assert account.notes == before


def test_filing_the_same_landing_twice_moves_it_once(stock) -> None:
    with session_scope() as session:
        account = _account(session)
        event = parse_event("❄️ - The account +5978219717 is frozen by the company.")
        outcome = outcomes.outcome_for(event)
        assert outcomes.file_outcome(
            session, account, buyer_name="Tg_gete", outcome=outcome, event=event
        )
        assert not outcomes.file_outcome(
            session, account, buyer_name="Tg_gete", outcome=outcome, event=event
        )
        assert account.disposition is AccountDisposition.FROZEN


def test_a_release_puts_a_filed_number_back(stock) -> None:
    """Every fate a run writes is reversible in exactly the way a hand-set one is: Release
    clears the disposition and the account is sellable again (**D42**)."""
    with session_scope() as session:
        account = _account(session)
        event = parse_event("🔴 Deleted +584248712668 No Add")
        outcomes.file_outcome(
            session,
            account,
            buyer_name="TG_Lion",
            outcome=outcomes.outcome_for(event),
            event=event,
        )
        inventory.set_availability(session, account, Availability.SELLABLE)
        assert account.availability is Availability.SELLABLE
        assert account.disposition is None
        # The record of what happened is not undone with it.
        assert "TG_Lion" in account.notes


# ------------------------------------------------------------------ through a whole run


class TestARunFilesWhatItCouldNotSell:
    """The map is only half of it: these drive a real run to the end and read the row after.

    Same harness the duplicate tests use — safe mode off, a confirm token over this exact
    number, TG-Lion scripted to answer the way the operator's own chat shows it answering.
    """

    @pytest.mark.asyncio
    async def test_a_deleted_number_is_filed_and_the_row_says_who_said_so(
        self, selling_world, monkeypatch
    ) -> None:
        from tests.conftest import SELL_PHONE, TGLION_PEER
        from tests.test_a_number_the_buyer_already_has_moves_on import _run_live

        selling_world.chat(TGLION_PEER).replies = {
            "/sell": ["Send phone number"],
            SELL_PHONE: [f"🔴 Deleted +{SELL_PHONE} No Add"],
        }
        await _run_live(monkeypatch, [SELL_PHONE])

        with session_scope() as session:
            account = inventory.get_account(session, SELL_PHONE)
            assert account.availability is Availability.QUARANTINED
            assert account.disposition is AccountDisposition.DELETED
            assert "the account is deleted" in account.notes
            assert f"🔴 Deleted +{SELL_PHONE} No Add" in account.notes
        # Nothing was handed over, so nothing may be destroyed.
        assert not [c for c in selling_world.calls if c[0] == "log_out"]

    @pytest.mark.asyncio
    async def test_a_duplicate_goes_to_the_duplicate_tab_and_the_row_says_who_said_so(
        self, selling_world, monkeypatch
    ) -> None:
        """The operator's decision (§239): *already exists* from any buyer moves the number to
        the Duplicate tab at once, and the row records who said it and who has not seen it."""
        from tests.conftest import SELL_PHONE, TGLION_PEER
        from tests.test_a_number_the_buyer_already_has_moves_on import _run_live

        selling_world.chat(TGLION_PEER).replies = {
            "/sell": ["Send phone number"],
            SELL_PHONE: ["👎 Number already exists"],
        }
        await _run_live(monkeypatch, [SELL_PHONE])

        with session_scope() as session:
            account = inventory.get_account(session, SELL_PHONE)
            assert account.availability is Availability.QUARANTINED
            assert account.disposition is AccountDisposition.DUPLICATE
            assert "already sent" in account.notes
            assert "👎 Number already exists" in account.notes

    @pytest.mark.asyncio
    async def test_a_full_country_leaves_the_number_where_it_was(
        self, selling_world, monkeypatch
    ) -> None:
        from tests.conftest import SELL_PHONE, TGLION_PEER
        from tests.test_a_number_the_buyer_already_has_moves_on import _run_live

        selling_world.chat(TGLION_PEER).replies = {
            "/sell": ["Send phone number"],
            SELL_PHONE: ["😴 This country is full"],
        }
        await _run_live(monkeypatch, [SELL_PHONE])

        with session_scope() as session:
            account = inventory.get_account(session, SELL_PHONE)
            assert account.availability is Availability.SELLABLE
            assert account.disposition is None
            assert "stopped taking this country" in account.notes

    @pytest.mark.asyncio
    async def test_a_rehearsal_files_nothing(self, selling_world, monkeypatch) -> None:
        """A dry run never submits the number, so there is no answer to file it on — and a
        rehearsal that quarantined stock would be a rehearsal with consequences."""
        from tests.conftest import SELL_PHONE, TGLION_PEER

        selling_world.chat(TGLION_PEER).replies = {
            "/sell": ["Send phone number"],
            SELL_PHONE: [f"🔴 Deleted +{SELL_PHONE} No Add"],
        }
        await selling.run_offers(buyer_key="tglion", phones=[SELL_PHONE], dry_run=True)

        with session_scope() as session:
            account = inventory.get_account(session, SELL_PHONE)
            assert account.availability is Availability.SELLABLE
            assert account.disposition is None
            assert not account.notes


def test_the_duplicate_note_never_names_a_buyer_the_run_cannot_try(stock) -> None:
    """Finding 7. `buyers_left_for` filtered on `Buyer.active`, a live price and *not spent*,
    and on nothing else — so it named buyers with live runs off, buyers whose country the
    operator had just closed (§242), buyers reporting the country full, and buyers whose price
    is too old for `readiness` to route on. Since §239 that note is the only information behind
    the Release click: Release returns the number to the pool and the pre-flight refuses it.
    """
    from app.server.services import buyers as buyers_service

    with session_scope() as session:
        account = _account(session)

        # The operator shuts VE for TG GET, and BOT - STAR is hand-sale only.
        buyers_service.close_country(session, "tg_get2", "ve", note="no codes from here")
        buyers_service.get_buyer(session, "botstar").live_runs_enabled = False
        session.flush()

        outcome = outcomes.duplicate_outcome(
            session, account, buyer_id=_buyer_id(session, "tglion")
        )
        assert outcome.words == "already sent — by hand only: BOT - STAR, TG GET"

        # And a run agrees with the note, which is the whole point of the note: the closed
        # country is refused at the door, and the hand-sale-only bot cannot start a run at all.
        shut = buyers_service.get_buyer(session, "tg_get2")
        taken, skipped = selling.eligible(session, shut, [PHONE])
        assert taken == []
        assert [why.kind for _phone, why in skipped] == ["country_closed"]
        assert not buyers_service.get_buyer(session, "botstar").live_runs_enabled


def test_a_price_too_old_to_route_on_is_not_a_buyer_left_to_try(stock) -> None:
    """The freshness rule `readiness.for_account` applies three lines from where it names the
    best buyer, applied here too: a six-hour-old price does not route, so a run started on the
    strength of it would be refused.
    """
    from datetime import timedelta

    from app.server.infra.db import utcnow

    with session_scope() as session:
        account = _account(session)
        for key in ("tg_get2", "botstar"):
            row = session.scalar(
                select(BuyerCountryPrice).where(
                    BuyerCountryPrice.buyer_id == _buyer_id(session, key),
                    BuyerCountryPrice.country_iso == "ve",
                )
            )
            assert row is not None
            row.observed_at = utcnow() - timedelta(hours=9)
        session.flush()

        outcome = outcomes.duplicate_outcome(
            session, account, buyer_id=_buyer_id(session, "tglion")
        )
        assert outcome.words == "already sent — by hand only: BOT - STAR, TG GET"
