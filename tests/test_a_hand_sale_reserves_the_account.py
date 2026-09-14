"""A hand-sale is held by the server, not by a browser tab.

Opening the drawer used to be a purely local event. Nothing on the server knew a sale was under
way, so three things followed and none of them were caught: a reload lost the sale, two tabs
raced for the same number, and — worst — an automated run's pre-flight saw a plain `sellable`
account and could offer it to a buyer while the operator was mid-sale by hand. §69 found the
last of these and fixed it in the *drawer* (`canSellByHand` excludes `offered`), leaving the
service accepting exactly what the drawer refused.

The reservation is the fix: the account is `offered` for as long as the sale is open, which is
what `offered` has always meant, and it is given back on cancel, on record, or by the reaper.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.server.domain.states import Availability, OfferState, TaskState, Verdict
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, AuditEvent, Buyer, Offer, Sale, Task
from app.server.services import manual_sales
from app.server.services.importing import Importer
from tests.conftest import TEST_PASSPHRASE, make_pair

PHONE = "34600555101"
CSRF = {"X-Requested-With": "tg-sell"}


@pytest.fixture()
def sellable(client: TestClient, tmp_path: Path) -> TestClient:
    """One unlocked app holding one sellable account."""
    source = tmp_path / "delivery"
    make_pair(source, PHONE)
    Importer().run(source, verify_after=False, check_proxies=False)
    with session_scope() as session:
        session.scalar(
            select(Account).where(Account.phone == PHONE)
        ).availability = Availability.SELLABLE
    client.post("/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF)
    return client


def _start(client: TestClient, buyer: str = "tglion"):
    return client.post(
        f"/api/v1/accounts/{PHONE}/manual-sale/start",
        json={"buyer": buyer, "sign_out": False},
        headers=CSRF,
    )


def _availability() -> Availability:
    with session_scope() as session:
        return session.scalar(select(Account).where(Account.phone == PHONE)).availability


def test_starting_a_hand_sale_takes_the_account_out_of_the_pool(sellable) -> None:
    response = _start(sellable)

    assert response.status_code == 200
    assert response.json()["availability"] == "offered"
    assert _availability() is Availability.OFFERED, "a run's pre-flight will not see it"


def test_starting_twice_is_the_same_sale(sellable) -> None:
    """A reload, a double click and a second tab all resume — they do not open a second sale."""
    first = _start(sellable).json()
    second = _start(sellable).json()

    assert first["offer_id"] == second["offer_id"]
    with session_scope() as session:
        offers = session.scalars(select(Offer).where(Offer.account_phone == PHONE)).all()
    assert len(offers) == 1, "one hand-sale is one offer"


def test_a_reserved_account_cannot_be_sold_by_hand_a_second_time(sellable) -> None:
    """The state the reservation puts it in is the state that stops everyone else."""
    _start(sellable)
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        # Somebody else's offer: not our reservation, so nothing to re-enter through.
        session.delete(session.scalar(select(Offer).where(Offer.account_phone == PHONE)))
        account.availability = Availability.OFFERED

    refused = sellable.post(
        f"/api/v1/accounts/{PHONE}/manual-sale",
        json={"buyer": "tglion", "price_cents": 100, "sign_out": False},
        headers=CSRF,
    )
    assert refused.status_code == 409, "an account a run is offering is not ours to sell"


def test_a_run_will_not_offer_an_account_a_hand_sale_is_holding(sellable) -> None:
    """The whole point. Pre-flight already refuses `offered`; the reservation is what makes an
    account *be* offered while a person is selling it in a buyer's bot."""
    from app.server.services.buyers import get_buyer
    from app.server.services.selling import preflight

    _start(sellable)

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        result = preflight(session, account, get_buyer(session, "tglion"))

    assert result.ok is False
    assert result.detail == "is offered"


def test_cancelling_gives_the_account_back(sellable) -> None:
    _start(sellable)

    cancelled = sellable.post(f"/api/v1/accounts/{PHONE}/manual-sale/cancel", headers=CSRF).json()

    assert cancelled == {"cancelled": True, "availability": "sellable"}
    assert _availability() is Availability.SELLABLE
    with session_scope() as session:
        offer = session.scalar(select(Offer).where(Offer.account_phone == PHONE))
    assert offer.state is OfferState.ABORTED
    assert offer.verdict is None, "nothing was sold"


def test_cancelling_restores_what_the_account_actually_was(sellable) -> None:
    """A held account that is not sold comes back held, not promoted to sellable."""
    with session_scope() as session:
        session.scalar(
            select(Account).where(Account.phone == PHONE)
        ).availability = Availability.HELD
    _start(sellable)

    sellable.post(f"/api/v1/accounts/{PHONE}/manual-sale/cancel", headers=CSRF)

    assert _availability() is Availability.HELD


def test_cancelling_never_undoes_a_fate_recorded_meanwhile(sellable) -> None:
    """The drawer can end with "frozen" and then close — closing must not put it back on sale."""
    _start(sellable)
    sellable.post(
        "/api/v1/accounts/bulk", json={"action": "frozen", "phones": [PHONE]}, headers=CSRF
    )

    sellable.post(f"/api/v1/accounts/{PHONE}/manual-sale/cancel", headers=CSRF)

    assert _availability() is Availability.QUARANTINED, "frozen stays frozen"


def test_cancelling_nothing_is_not_an_error(sellable) -> None:
    """Closing a drawer twice is not a failure."""
    response = sellable.post(f"/api/v1/accounts/{PHONE}/manual-sale/cancel", headers=CSRF)

    assert response.status_code == 200
    assert response.json()["cancelled"] is False


def test_recording_reuses_the_reservation_rather_than_opening_a_second_offer(sellable) -> None:
    """One hand-sale is one offer: the timeline the operator started carries the verdict."""
    reservation = _start(sellable).json()

    recorded = sellable.post(
        f"/api/v1/accounts/{PHONE}/manual-sale",
        json={"buyer": "tglion", "price_cents": 250, "sign_out": False},
        headers=CSRF,
    )

    assert recorded.status_code == 201
    assert recorded.json()["offer_id"] == reservation["offer_id"]
    with session_scope() as session:
        offers = session.scalars(select(Offer).where(Offer.account_phone == PHONE)).all()
        sales = session.scalars(select(Sale).where(Sale.account_phone == PHONE)).all()
    assert len(offers) == 1, "the reservation became the sale"
    assert len(sales) == 1
    assert offers[0].verdict is Verdict.SOLD
    assert _availability() is Availability.SOLD


def test_a_sale_recorded_without_a_reservation_still_works(sellable) -> None:
    """The old path is untouched — an operator who never opened a drawer can still record."""
    recorded = sellable.post(
        f"/api/v1/accounts/{PHONE}/manual-sale",
        json={"buyer": "tglion", "price_cents": 250, "sign_out": False},
        headers=CSRF,
    )

    assert recorded.status_code == 201
    assert _availability() is Availability.SOLD


def test_the_preview_does_not_block_the_sale_it_reserved(sellable) -> None:
    """`offered` blocks a preview — unless the reservation doing the offering is this one."""
    _start(sellable)

    preview = sellable.post(
        f"/api/v1/accounts/{PHONE}/manual-sale/preview",
        json={"buyer": "tglion", "sign_out": False},
        headers=CSRF,
    ).json()

    assert preview["blockers"] == []


def test_recording_the_same_reservation_twice_books_one_sale(sellable) -> None:
    """Finding 4. A double click, a retried request, a resent POST — one sale, one answer.

    The reservation is the idempotency key, so the replay is a lookup of what this sale already
    got rather than a guess about what the caller meant."""
    reservation = _start(sellable).json()
    body = {
        "buyer": "tglion",
        "price_cents": 250,
        "sign_out": False,
        "offer_id": reservation["offer_id"],
    }

    first = sellable.post(f"/api/v1/accounts/{PHONE}/manual-sale", json=body, headers=CSRF).json()
    second = sellable.post(f"/api/v1/accounts/{PHONE}/manual-sale", json=body, headers=CSRF).json()

    assert first["replayed"] is False
    assert second["replayed"] is True, "the second POST wrote nothing"
    assert first["sale_id"] == second["sale_id"]
    with session_scope() as session:
        assert len(session.scalars(select(Sale).where(Sale.account_phone == PHONE)).all()) == 1


def test_a_reservation_from_a_stale_tab_is_refused(sellable) -> None:
    """An `offer_id` that is not the reservation now open is not this sale."""
    _start(sellable)

    refused = sellable.post(
        f"/api/v1/accounts/{PHONE}/manual-sale",
        json={"buyer": "tglion", "price_cents": 250, "sign_out": False, "offer_id": 9999},
        headers=CSRF,
    )

    assert refused.status_code == 409


def test_cancelling_stops_a_code_read_nobody_is_waiting_for(sellable) -> None:
    """Finding 7. Closing the drawer used to leave the reader dialling for an audience of none."""
    from app.server.services import login_codes

    _start(sellable)
    queued = sellable.post(f"/api/v1/accounts/{PHONE}/login-code", json={}, headers=CSRF).json()
    login_codes.stash(PHONE, "12345")

    sellable.post(f"/api/v1/accounts/{PHONE}/manual-sale/cancel", headers=CSRF)

    with session_scope() as session:
        assert session.get(Task, queued["id"]).state is TaskState.DEAD
    assert login_codes.waiting(PHONE) is False, "a code for a sale that is over is dropped"
    login_codes.reset()


def test_a_signout_the_operator_asked_for_is_a_signout_the_alert_watches(sellable) -> None:
    """Finding 6. The sale is written before the credential is destroyed — deliberately, since
    the reverse loses the money when the sign-out lands and the record does not. What was
    missing is the window that order opens: an *optional* sign-out that then failed left an
    account marked sold with a live session, and the "Handed over, but still signed in" alert
    counted only sign-outs the **buyer** demanded."""
    from app.server.services import notifications

    with session_scope() as session:
        session.scalar(select(Buyer).where(Buyer.key == "tglion")).requires_sign_out = False
    reservation = _start(sellable).json()
    token = sellable.post(
        f"/api/v1/accounts/{PHONE}/manual-sale/preview",
        json={"buyer": "tglion", "sign_out": True},
        headers=CSRF,
    ).json()["confirm_token"]

    sellable.post(
        f"/api/v1/accounts/{PHONE}/manual-sale",
        json={
            "buyer": "tglion",
            "price_cents": 250,
            "sign_out": True,
            "confirm_token": token,
            "offer_id": reservation["offer_id"],
        },
        headers=CSRF,
    )

    with session_scope() as session:
        offer = session.scalar(select(Offer).where(Offer.account_phone == PHONE))
        assert offer.sign_out_required is True, "a sign-out was asked for, so one is owed"
        feed = {notice["key"] for notice in notifications.collect(session)}
    assert "sold_not_signed_out" in feed, "and it is watched until it happens"


def test_asking_for_the_code_is_the_operator_saying_the_buyer_asked(sellable) -> None:
    """The one thing the manual path can honestly record about the buyer's turn.

    The drawer's button reads *"The buyer asked — get the code"*, so requesting a read is that
    assertion and nothing more: no receipt, no "code sent", no stage the operator has not
    reached (**D44**). Its use is resumption — a reload opens at step 2, not step 1."""
    reservation = _start(sellable).json()
    assert reservation["stage"] == "submitting_number"

    sellable.post(f"/api/v1/accounts/{PHONE}/login-code", json={}, headers=CSRF)

    resumed = _start(sellable).json()
    assert resumed["offer_id"] == reservation["offer_id"]
    assert resumed["stage"] == "otp_requested"


def test_the_row_offers_the_way_back_into_a_sale_left_open(sellable) -> None:
    """The reservation makes the account `offered`, and the inventory row refuses *Sell by hand*
    on `offered` — correctly, since that is usually a run mid-conversation. Without telling the
    two apart, a drawer closed by closing the tab could not be reopened until the reaper ran."""
    reservation = _start(sellable).json()

    row = sellable.get("/api/v1/accounts", params={"q": PHONE}).json()["items"][0]

    assert row["availability"] == "offered"
    assert row["hand_sale_offer_id"] == reservation["offer_id"]

    sellable.post(f"/api/v1/accounts/{PHONE}/manual-sale/cancel", headers=CSRF)
    back = sellable.get("/api/v1/accounts", params={"q": PHONE}).json()["items"][0]
    assert back["hand_sale_offer_id"] is None, "and it is gone once the sale is given back"


def test_the_reaper_gives_back_a_sale_nobody_finished(sellable) -> None:
    """An operator who closes the tab reserves an account by accident; it must come back."""
    _start(sellable)
    with session_scope() as session:
        # Age it rather than sleep: the reaper's question is "how long has this been open".
        session.scalar(select(Offer).where(Offer.account_phone == PHONE)).queued_at = (
            utcnow() - timedelta(hours=2)
        )

    with session_scope() as session:
        assert manual_sales.release_abandoned(session, older_than_minutes=60) == 1

    assert _availability() is Availability.SELLABLE


def test_the_reaper_leaves_a_fresh_reservation_alone(sellable) -> None:
    _start(sellable)

    with session_scope() as session:
        assert manual_sales.release_abandoned(session, older_than_minutes=60) == 0

    assert _availability() is Availability.OFFERED


def test_a_verification_marked_in_error_can_be_taken_back(sellable) -> None:
    """Marking money confirmed is a claim about the buyer's balance, and the only way to
    withdraw one used to be the database. It is not a *rejection* — that is `rejected_at`, a
    different fact with a different cause, and an undo must not be able to write it."""
    reservation = _start(sellable).json()
    recorded = sellable.post(
        f"/api/v1/accounts/{PHONE}/manual-sale",
        json={
            "buyer": "tglion",
            "price_cents": 250,
            "sign_out": False,
            "offer_id": reservation["offer_id"],
        },
        headers=CSRF,
    ).json()
    sale_id = recorded["sale_id"]

    sellable.post(f"/api/v1/sales/{sale_id}/verify", headers=CSRF)
    with session_scope() as session:
        assert session.get(Sale, sale_id).verified_at is not None

    back = sellable.post(f"/api/v1/sales/{sale_id}/unverify", headers=CSRF)

    assert back.status_code == 200
    with session_scope() as session:
        sale = session.get(Sale, sale_id)
        assert sale.verified_at is None
        assert sale.rejected_at is None, "cleared, not rejected"
        actions = set(session.scalars(select(AuditEvent.action)).all())
    assert {"sale.verified", "sale.unverified"} <= actions, "both are on the record"


def test_starting_and_cancelling_are_both_on_the_record(sellable) -> None:
    _start(sellable)
    sellable.post(f"/api/v1/accounts/{PHONE}/manual-sale/cancel", headers=CSRF)

    with session_scope() as session:
        actions = set(
            session.scalars(
                select(AuditEvent.action).where(AuditEvent.entity_type == "offer")
            ).all()
        )

    assert {"sale.started_manually", "sale.cancelled_manually"} <= actions


# ------------------------------------------------- looking costs nothing (§221)


def test_looking_at_a_hand_sale_reserves_nothing(sellable) -> None:
    """Reading the state and the preview must leave the account exactly as they found it.

    The drawer takes its reservation when the operator *commits* — copies the number, reads a
    code, signs the other devices out, records the sale — and not when it opens, because on
    this installation the operator opened it **25 times and cancelled 20**, four different
    numbers inside eighty seconds, using it to see what a number was worth. Every one of those
    looks used to move the account to `offered`, write an offer and two audit rows, and queue a
    Telegram sign-out.

    That is a property of the two *reads*, so it is pinned here: whatever the drawer does on
    open, these two answers cost nothing.
    """
    state = sellable.get(f"/api/v1/accounts/{PHONE}/manual-sale")
    preview = sellable.post(
        f"/api/v1/accounts/{PHONE}/manual-sale/preview",
        json={"buyer": "tglion", "sign_out": False},
        headers=CSRF,
    )

    assert state.status_code == 200 and state.json() is None, "no sale is open"
    assert preview.status_code == 200
    assert _availability() is Availability.SELLABLE, "still in the pool, still offerable"
    with session_scope() as session:
        assert session.scalars(select(Offer).where(Offer.account_phone == PHONE)).all() == []
        started = session.scalars(
            select(AuditEvent).where(AuditEvent.action == "sale.started_manually")
        ).all()
        tasks = [t.kind for t in session.scalars(select(Task))]
    assert started == [], "nothing was recorded as a sale beginning"
    assert "end_other_sessions" not in tasks, "and nothing was asked of Telegram"


def test_the_reservation_is_what_reaches_telegram(sellable) -> None:
    """The control, and the reason the drawer waits for a commit.

    `start` queues the possession sign-out (**D57**) — so everything before it has to be a
    read, or a look at a shared number signs the operator's other devices out of it.
    """
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE))
        account.other_sessions = 2
        account.session_created_at = utcnow() - timedelta(days=3)
        session.scalar(select(Buyer).where(Buyer.key == "tglion")).requires_sign_out = True
    from app.server.services import app_settings

    with session_scope() as session:
        app_settings.set_value(session, "sole_possession_before_handover", True, actor="test")

    _start(sellable)

    with session_scope() as session:
        tasks = [t.kind for t in session.scalars(select(Task))]
    assert "end_other_sessions" in tasks, "the commit is what dials Telegram"
