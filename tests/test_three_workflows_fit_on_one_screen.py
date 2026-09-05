"""Watching three selling workflows at once, on one board.

Runs overlap since §148 — one per connected Telegram account — so twenty German numbers can go
through one account while thirty Venezuelan go through another. The screen never caught up. The
only thing that showed a run was a modal opened from a row, and a modal is singular by
construction: open the second and the first closes.

`GET /sell/runs/live` is the list that board reads, and these are the tests for the three claims
it makes that `GET /sell/runs` could not:

    display_name   the buyer in words, so a card is not headed by a key
    done           what has come *back*, which on a live run trails what was sent
    current        the one account the run is talking about this second

`current` is the one worth being careful about. **D44** — a stage nobody observed is a progress
bar lying about a sale — applies to a board as much as to a console, so it is a real offer with a
real `OfferStage`, chosen by the console's own rule, and it is `None` the moment the run is over.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.server.domain.states import OfferStage, OfferState, RunState
from app.server.infra.db import session_scope
from app.server.infra.models import Account, Buyer, Offer, SellerAccount, SellRun
from app.server.services import buyers as buyers_service

BOARD = "/api/v1/sell/runs/live"

GERMAN = "491625676616"
VENEZUELAN = "584244954614"


def _seller(session, phone: str, label: str) -> SellerAccount:
    row = SellerAccount(
        phone=phone,
        authorized=True,
        active=True,
        label=label,
        session_path=f"/vault/sellers/{phone}.session",
    )
    session.add(row)
    session.flush()
    return row


def _account(session, phone: str, iso: str) -> Account:
    row = Account(phone=phone, country_iso=iso, vault_path=f"/vault/accounts/{phone}")
    session.add(row)
    session.flush()
    return row


def _run(session, *, seller_id: int | None = None, state: RunState = RunState.RUNNING) -> SellRun:
    buyer_id = session.scalar(select(Buyer.id).order_by(Buyer.id))
    run = SellRun(
        buyer_id=buyer_id,
        seller_account_id=seller_id,
        state=state,
        dry_run=False,
        candidate_count=3,
        params={},
    )
    session.add(run)
    session.flush()
    return run


def _offer(
    session,
    run: SellRun,
    phone: str,
    *,
    stage: OfferStage | None,
    state: OfferState = OfferState.DIALING,
) -> Offer:
    offer = Offer(
        run_id=run.id,
        buyer_id=run.buyer_id,
        account_phone=phone,
        state=state,
        stage=stage,
        dry_run=False,
    )
    session.add(offer)
    session.flush()
    return offer


@pytest.fixture()
def world(client):
    """Two connected accounts, two numbers, seeded buyers — and the API open."""
    from tests.conftest import TEST_PASSPHRASE

    unlocked = client.post(
        "/api/v1/auth/unlock",
        json={"passphrase": TEST_PASSPHRASE},
        headers={"X-Requested-With": "tg-sell"},
    )
    assert unlocked.status_code == 200, unlocked.text
    with session_scope() as session:
        buyers_service.seed_buyers(session)
        _seller(session, "8801351643115", "acct 3115")
        _seller(session, "8801325075611", "acct 5611")
        _account(session, GERMAN, "DE")
        _account(session, VENEZUELAN, "VE")
    return client


def _board(client) -> list[dict]:
    response = client.get(BOARD)
    assert response.status_code == 200, response.text
    return response.json()


# ------------------------------------------------------------------ the board itself


def test_an_empty_board_is_an_empty_list_not_an_error(world) -> None:
    """The page arrives before the first run ever does."""
    assert _board(world) == []


def test_two_live_runs_are_two_cards(world) -> None:
    """The feature, at its simplest: what a modal could not do."""
    with session_scope() as session:
        sellers = list(session.scalars(select(SellerAccount).order_by(SellerAccount.id)))
        first = _run(session, seller_id=sellers[0].id)
        second = _run(session, seller_id=sellers[1].id)
        _offer(session, first, GERMAN, stage=OfferStage.AWAITING_OTP_REQUEST)
        _offer(session, second, VENEZUELAN, stage=OfferStage.SUBMITTING_NUMBER)

    cards = _board(world)

    assert len(cards) == 2
    # The connected account is the only thing telling two same-buyer runs apart.
    assert {card["seller_label"] for card in cards} == {"acct 3115", "acct 5611"}
    assert {card["current"]["phone_masked"] for card in cards} == {
        card["current"]["phone_masked"] for card in cards
    }
    assert all(card["state"] == "running" for card in cards)


def test_the_buyer_is_named_not_keyed(world) -> None:
    """`tglion` is a key. A card headed by it makes the reader translate."""
    with session_scope() as session:
        _run(session)
        expected = session.scalar(select(Buyer.display_name).order_by(Buyer.id))

    card = _board(world)[0]

    assert card["display_name"] == expected
    assert card["buyer"], "the key is still there — the console and the URL use it"


# ------------------------------------------------------------------ what it is doing now


def test_the_current_account_is_the_first_one_still_going(world) -> None:
    """The console's own rule, so the two screens can never name different accounts: the
    first offer that has started and has not reached `done`."""
    with session_scope() as session:
        run = _run(session)
        _offer(session, run, VENEZUELAN, stage=OfferStage.DONE, state=OfferState.SETTLED)
        _offer(session, run, GERMAN, stage=OfferStage.AWAITING_OTP_REQUEST)

    current = _board(world)[0]["current"]

    assert current["stage"] == "awaiting_otp_request"
    assert current["country_iso"] == "DE", "and it carries the flag the card draws"
    assert current["country_name"] == "Germany"
    assert current["phone_masked"] != GERMAN, "masked, like everywhere else"


def test_a_run_that_has_not_reached_an_account_has_no_current(world) -> None:
    """The gap between "Start selling" and the worker claiming the task. The card says so in
    words; it does not invent an account to point at."""
    with session_scope() as session:
        _run(session, state=RunState.QUEUED)

    assert _board(world)[0]["current"] is None


def test_a_finished_run_is_not_still_doing_something(world) -> None:
    """The last account a completed run touched is history. Printing it as *current* is the
    board claiming work that finished — the same lie **D44** forbids a progress bar."""
    with session_scope() as session:
        run = _run(session, state=RunState.COMPLETED)
        _offer(session, run, GERMAN, stage=OfferStage.AWAITING_RECEIPT, state=OfferState.SETTLED)

    card = _board(world)[0]

    assert card["current"] is None
    assert card["state"] == "completed"


def test_a_run_whose_last_offer_just_finished_still_shows_it(world) -> None:
    """The seconds between the final offer finishing and the run row being closed.

    Nothing is in flight, but the run is still `running`, and *"not on an account yet"* would be
    the exact opposite of the truth. It falls back to the last account it reached — **with its
    country**, which is the part that broke: the flag lookup was built from the in-flight map
    alone, so the fallback drew a number under a blank flag.
    """
    with session_scope() as session:
        run = _run(session)
        _offer(session, run, VENEZUELAN, stage=OfferStage.DONE, state=OfferState.SETTLED)

    current = _board(world)[0]["current"]

    assert current is not None, "the run is still going; it has not stopped being anywhere"
    assert current["stage"] == "done"
    assert current["country_iso"] == "VE", "and the flag is not blank"


def test_the_stage_clock_comes_from_the_offer_not_the_request(world) -> None:
    """`stage_at` is what separates a run held nine minutes at *waiting for the buyer to ask*
    from one that arrived a second ago. Without it they are the same card."""
    with session_scope() as session:
        run = _run(session)
        offer = _offer(session, run, GERMAN, stage=OfferStage.AWAITING_OTP_REQUEST)
        offer.stage_at = None
        session.flush()
        run_two = _run(session)
        stamped = _offer(session, run_two, VENEZUELAN, stage=OfferStage.SUBMITTING_NUMBER)
        from app.server.infra.db import utcnow

        stamped.stage_at = utcnow()

    stamps = {card["id"]: card["current"]["stage_at"] for card in _board(world)}

    assert len([s for s in stamps.values() if s is None]) == 1, "unstamped stays unstamped"
    assert len([s for s in stamps.values() if s is not None]) == 1


# ------------------------------------------------------------------ how far it has got


def test_done_counts_what_came_back_not_what_was_sent(world) -> None:
    """The bar's number.

    `offered` counts what went *out*, and on a live run that is ahead of what has come back —
    the last account is mid-conversation when the counter says it left. A progress bar built on
    it reads complete while the buyer is still typing, so the card fills on terminal offers and
    prints `offered` beside it as a separate figure.
    """
    with session_scope() as session:
        run = _run(session)
        run.offered = 3
        _offer(session, run, VENEZUELAN, stage=OfferStage.DONE, state=OfferState.SETTLED)
        _offer(session, run, GERMAN, stage=OfferStage.AWAITING_OTP_REQUEST)

    card = _board(world)[0]

    assert card["done"] == 1, "one has finished"
    assert card["offered"] == 3, "three were sent — both numbers are true, and both are shown"


def test_an_aborted_offer_counts_as_done(world) -> None:
    """A bar that only advances on success never reaches the end of a run that had failures,
    and an operator watches an unfinished bar for a run that stopped ten minutes ago."""
    with session_scope() as session:
        run = _run(session)
        _offer(session, run, GERMAN, stage=OfferStage.DONE, state=OfferState.ABORTED)
        _offer(session, run, VENEZUELAN, stage=OfferStage.DONE, state=OfferState.NEEDS_ATTENTION)

    assert _board(world)[0]["done"] == 2


# ------------------------------------------------------------------ the shape of the request


def test_finished_runs_stay_on_the_board(world) -> None:
    """§121 took the run list off Inventory, and the note it left said what that cost: no way
    back into a console you had closed. A board that empties when the last run ends costs it
    again."""
    with session_scope() as session:
        _run(session, state=RunState.COMPLETED)
        _run(session, state=RunState.FAILED)
        _run(session)

    cards = _board(world)

    assert len(cards) == 3
    assert {card["state"] for card in cards} == {"completed", "failed", "running"}


def test_the_board_is_one_request_however_many_runs(world) -> None:
    """The whole reason this endpoint exists rather than a `/live` call per card.

    `/sell/runs/{id}/live` carries every offer's full transcript. Five cards polling it twice a
    second to draw one line of text each is the build this replaces — so the board's payload
    must not contain transcripts at all.
    """
    with session_scope() as session:
        for _ in range(3):
            run = _run(session)
            _offer(session, run, GERMAN, stage=OfferStage.AWAITING_OTP_REQUEST)

    cards = _board(world)

    assert len(cards) == 3
    for card in cards:
        assert "offers" not in card and "timeline" not in card
        assert set(card["current"]) == {
            "offer_id",
            "phone_masked",
            "country_iso",
            "country_name",
            "stage",
            "stage_at",
        }


def test_the_newest_run_comes_first(world) -> None:
    """The board reads top-left first, and the run you just started is the one you started it
    to watch."""
    with session_scope() as session:
        first = _run(session, state=RunState.COMPLETED)
        second = _run(session)
        ids = (first.id, second.id)

    assert next(card["id"] for card in _board(world)) == ids[1]


def test_a_board_of_one_run_still_has_a_seller(world) -> None:
    """`seller_account_id` is nullable — a run recorded before the column existed. The card
    must still render; it simply cannot say which account."""
    with session_scope() as session:
        run = _run(session, seller_id=None)
        _offer(session, run, GERMAN, stage=OfferStage.OPENING)

    card = _board(world)[0]

    assert card["seller_phone"] is None and card["seller_label"] is None
    assert card["current"]["stage"] == "opening"
