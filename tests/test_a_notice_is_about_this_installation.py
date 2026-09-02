"""A notice must be about something the operator can still do.

Three counts in the feed were about rows rather than about the business, and the operator
read all three off one screen on 2026-09-02:

* **168 critical** "Handed over, but still signed in -- settle them, or the sale never
  lands", on a machine holding 97 accounts and zero sold. Every one of the 168 was an offer
  ``reconciliation`` had reconstructed from the buyer's own chat: a sale somebody already
  completed, already paid for and already verified, naming no account this installation
  holds. Nothing sets ``signed_out`` on such a row, so the alarm could never clear.
* **296** artefacts in quarantine, beside a rail badge reading **144** about the same
  quarantine -- the count §104 settled in numbers, still done in files here.
* **14 of 254** exits down, where 157 of the 254 belong to numbers that never became
  accounts. Measured against that total, every exit in use could be dead and the notice
  would still read *warning* -- the sixteen-hour silence of §64, rebuilt out of leftovers.
"""

from __future__ import annotations

import itertools

from app.server.domain.states import Availability, OfferState, Verdict
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, Buyer, Offer, Proxy, QuarantineItem, Sale
from app.server.services import notifications
from app.server.services.reconciliation import RECONSTRUCTED

_n = itertools.count(1)


def _keys(session) -> dict[str, dict]:
    return {notice["key"]: notice for notice in notifications.collect(session)}


def _buyer(session) -> Buyer:
    row = Buyer(key="tg_get2", display_name="TG GET", bot_handle="@tg_get2_bot", peer_id=7727979280)
    session.add(row)
    session.flush()
    return row


def _handed_over(session, buyer: Buyer, *, source: str, verified: bool = False) -> Offer:
    """The shape every one of the 168 had: sold, sign-out wanted, never signed out."""
    phone = f"35196400{next(_n):04d}"
    offer = Offer(
        account_phone=phone,
        buyer_id=buyer.id,
        state=OfferState.SETTLED,
        verdict=Verdict.SOLD,
        sign_out_required=True,
        signed_out=False,
        dry_run=False,
        source=source,
    )
    session.add(offer)
    session.flush()
    session.add(
        Sale(
            offer_id=offer.id,
            buyer_id=buyer.id,
            account_phone=phone,
            price_cents=65,
            sold_at=utcnow(),
            verified_at=utcnow() if verified else None,
            source=source,
        )
    )
    return offer


# --- the hand-over alarm ---------------------------------------------------------------


def test_a_sale_read_out_of_the_buyers_chat_is_not_ours_to_settle(data_dir) -> None:
    """The 168. Reconstructed, so there is no credential here to revoke and never was."""
    with session_scope() as session:
        buyer = _buyer(session)
        for _ in range(168):
            _handed_over(session, buyer, source=RECONSTRUCTED, verified=True)

    with session_scope() as session:
        assert "sold_not_signed_out" not in _keys(session)


def test_a_hand_over_this_app_performed_still_raises_the_alarm(data_dir) -> None:
    """The control, and the whole point of the notice -- it must still fire."""
    with session_scope() as session:
        buyer = _buyer(session)
        _handed_over(session, buyer, source="app")
        _handed_over(session, buyer, source="manual")

    with session_scope() as session:
        notice = _keys(session)["sold_not_signed_out"]

    assert notice["severity"] == "critical"
    assert notice["count"] == 2, "a run and a hand-sale both hand a real account over"


def test_a_sale_the_buyer_has_paid_for_is_not_still_waiting(data_dir) -> None:
    """``verified_at`` is the money landing. The harm this notice names did not happen."""
    with session_scope() as session:
        buyer = _buyer(session)
        _handed_over(session, buyer, source="app", verified=True)

    with session_scope() as session:
        assert "sold_not_signed_out" not in _keys(session)


def test_the_two_populations_do_not_add_up(data_dir) -> None:
    """One real one among a hundred and sixty-eight reconstructed: the count is one."""
    with session_scope() as session:
        buyer = _buyer(session)
        for _ in range(168):
            _handed_over(session, buyer, source=RECONSTRUCTED, verified=True)
        _handed_over(session, buyer, source="app")

    with session_scope() as session:
        assert _keys(session)["sold_not_signed_out"]["count"] == 1


# --- quarantine ------------------------------------------------------------------------


def test_the_feed_counts_quarantine_in_numbers_like_everywhere_else(data_dir, client) -> None:
    """A refused pair is two files and one number. The feed used to say two."""
    with session_scope() as session:
        for phone in ("963800000001", "963800000002"):
            for suffix in (".session", ".json"):
                session.add(
                    QuarantineItem(
                        reason="dead_session",
                        phone=phone,
                        filename=f"{phone}{suffix}",
                        stored_path=f"quarantine/{phone}{suffix}",
                    )
                )
        # A file too broken to name a number counts as itself, never as nothing.
        session.add(
            QuarantineItem(
                reason="orphan_session",
                filename="stray.session",
                stored_path="quarantine/stray.session",
            )
        )

    with session_scope() as session:
        notice = _keys(session)["quarantine"]

    assert notice["count"] == 3, "two numbers and one nameless file, not five rows"
    assert "3 number(s)" in notice["detail"], "and it says so in the words it counts in"
    assert notice["count"] == client.get("/api/v1/health").json()["open_quarantine"]


# --- the exits -------------------------------------------------------------------------


def _exit(session, health: str) -> Proxy:
    row = Proxy(
        kind="socks5",
        host="gate.kookeey.info",
        port=1000,
        credential_fingerprint=f"fp{next(_n)}",
        health=health,
    )
    session.add(row)
    session.flush()
    return row


def _stock(session, proxy: Proxy | None) -> Account:
    phone = f"5842400{next(_n):04d}"
    row = Account(
        phone=phone,
        vault_path=f"data/vault/accounts/{phone}",
        availability=Availability.SELLABLE,
        proxy_id=proxy.id if proxy else None,
    )
    session.add(row)
    session.flush()
    return row


def test_every_exit_carrying_stock_being_dead_is_critical(data_dir) -> None:
    """The escalation this notice exists for, with leftovers standing beside it."""
    from app.server.services.proxies import retire_unused

    with session_scope() as session:
        for _ in range(2):
            _stock(session, _exit(session, "dead"))
        # Eight exits belonging to numbers Telegram refused. They carry nothing.
        for _ in range(8):
            _exit(session, "ok")
        retired, revived = retire_unused(session)

    assert (retired, revived) == (8, 0), "the leftovers left service, the two in use did not"

    with session_scope() as session:
        notice = _keys(session)["dead_exits"]

    assert notice["severity"] == "critical", "nothing this operator holds can dial out"
    assert "2 of 2" in notice["detail"], "and the denominator is the exits in service"


def test_one_dead_exit_among_working_ones_is_still_a_warning(data_dir) -> None:
    with session_scope() as session:
        _stock(session, _exit(session, "dead"))
        _stock(session, _exit(session, "ok"))

    with session_scope() as session:
        assert _keys(session)["dead_exits"]["severity"] == "warning"


def test_an_exit_nothing_has_retired_still_counts(data_dir) -> None:
    """Before the first import nothing has been retired, so every exit is in service -- which
    is what every fixture in ``test_outage_is_announced`` relies on."""
    with session_scope() as session:
        _exit(session, "dead")

    with session_scope() as session:
        assert _keys(session)["dead_exits"]["severity"] == "critical"
