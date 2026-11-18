# ruff: noqa: F811 — see the import of `env` below
"""A number already sold is held back (**D140**, the owner, 2026-11-18).

Before, *sold before* at import wrote a note and an audit row and nothing else
(`importing._note_prior_handover`): the number was dialled for verification and became
sellable, and `selling.eligible` and the pre-flight asked only about the **same** buyer — so a
number buyer A had paid for was offered to buyer B.

Now:

* at import, a pair whose number has a sale at any buyer that is not refused, or an open
  receipt, is taken in but **not** dialled, and is set aside with a reason naming the buyer and
  the date; a person releases it by hand, as any set-aside number;
* the preview and the pre-flight skip a number another buyer has an unrefused sale for, with
  that reason (the same buyer completing its own pending sale is the re-open `ledger` exists
  for, and is not this);
* the nightly consistency pass names an account not sold while an unrefused sale stands for
  its number.

Nothing already ``sold`` changes, and nothing reads ``imported_at``: a re-import over a dead
row never moves it, so the rule must not lean on it.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from test_run_offers_end_to_end import _seed, env  # noqa: F401 — the scratch database, reused
from test_the_same_dead_session_is_not_imported_twice import (
    A_NEW_KEY,
    ALIVE,
    DEAD,
    _account,
    _forge_pair,
    _import,
    _outcome,
    _proofs_queued_for,
    _telegram_refuses,
    delivery,  # noqa: F401
)

from app.server.domain.states import (
    Availability,
    ImportItemOutcome,
    Liveness,
    OfferState,
    Transport,
    Verdict,
)
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, Buyer, ImportItem, Offer, Sale
from app.server.services import consistency, selling

SOLD_ON = utcnow() - timedelta(days=3)


def _buyer(session, key: str = "tglion", name: str = "TG-LioN") -> Buyer:
    buyer = session.scalar(select(Buyer).where(Buyer.key == key))
    if buyer is None:
        buyer = Buyer(key=key, display_name=name, bot_handle=f"@{key}_bot", active=True)
        buyer.transport = Transport.BOT_CHAT
        session.add(buyer)
        session.flush()
    return buyer


def _a_sale(session, phone: str, *, refused: bool = False, paid: bool = False) -> Sale:
    buyer = _buyer(session)
    sale = Sale(
        buyer_id=buyer.id,
        account_phone=phone,
        price_cents=45,
        sold_at=SOLD_ON,
        rejected_at=utcnow() - timedelta(days=2) if refused else None,
        verified_at=utcnow() - timedelta(days=2) if paid else None,
        source="app",
    )
    session.add(sale)
    session.flush()
    return sale


def _an_open_receipt(session, phone: str) -> Offer:
    """The buyer acknowledged the number, and nothing has closed the hand-over since."""
    offer = Offer(
        account_phone=phone,
        buyer_id=_buyer(session).id,
        dry_run=False,
        state=OfferState.NEEDS_ATTENTION,
        verdict=Verdict.UNKNOWN,
        handover_ack_at=SOLD_ON,
        queued_at=SOLD_ON,
    )
    session.add(offer)
    session.flush()
    return offer


def _detail(import_id: int, phone: str) -> str:
    with session_scope() as session:
        return session.scalar(
            select(ImportItem.detail).where(
                ImportItem.import_id == import_id, ImportItem.phone == phone
            )
        )


# ------------------------------------------------------------------------- at import


def test_a_number_a_buyer_has_is_taken_in_set_aside_and_not_dialled(delivery: Path):
    with session_scope() as session:
        _a_sale(session, ALIVE)

    imported = _import(delivery, verify=True)

    account = _account(ALIVE)
    assert account.availability is Availability.QUARANTINED, "it went into stock to be sold"
    assert _proofs_queued_for(ALIVE) == 0, "a number a buyer has was dialled"
    assert _outcome(imported, ALIVE) is ImportItemOutcome.IMPORTED, "taken in, not refused"
    assert "TG-LioN" in account.notes and f"{SOLD_ON:%d %b %Y}" in account.notes
    assert "TG-LioN" in _detail(imported, ALIVE)
    # The other number of the delivery goes on as it always did.
    assert _account(DEAD).availability is Availability.UNVERIFIED
    assert _proofs_queued_for(DEAD) == 1


def test_an_open_receipt_holds_it_back_too(delivery: Path):
    with session_scope() as session:
        _an_open_receipt(session, ALIVE)

    _import(delivery, verify=True)

    assert _account(ALIVE).availability is Availability.QUARANTINED
    assert _proofs_queued_for(ALIVE) == 0


@pytest.mark.parametrize("shape", ["refused", "nothing"])
def test_a_refused_sale_or_none_at_all_holds_nothing_back(delivery: Path, shape: str):
    if shape == "refused":
        with session_scope() as session:
            _a_sale(session, ALIVE, refused=True)

    _import(delivery, verify=True)

    assert _account(ALIVE).availability is Availability.UNVERIFIED
    assert _proofs_queued_for(ALIVE) == 1


def test_a_re_import_over_a_dead_row_is_held_back_without_reading_imported_at(delivery: Path):
    """The registrator made the session again, and meanwhile the number was sold. A re-import
    over a dead row never moves ``imported_at``; the rule must not need it."""
    _import(delivery)
    _telegram_refuses(DEAD)
    with session_scope() as session:
        imported_at = session.scalar(select(Account.imported_at).where(Account.phone == DEAD))
        _a_sale(session, DEAD, paid=True)
    _forge_pair(delivery, DEAD, key=A_NEW_KEY)

    again = _import(delivery, verify=True)

    assert _outcome(again, DEAD) is ImportItemOutcome.IMPORTED
    account = _account(DEAD)
    assert account.availability is Availability.QUARANTINED
    assert _proofs_queued_for(DEAD) == 0
    assert account.imported_at == imported_at, "the premise: nothing moved it"


# ------------------------------------------------------------- the preview, the pre-flight

A = "526862462272"


def test_the_preview_and_the_pre_flight_skip_a_number_another_buyer_has(env):
    _seed(env, scripts={A: []})
    with env["sf"]() as session:
        tglion = session.scalar(select(Buyer).where(Buyer.key == "tglion"))
        tg_get = _buyer(session, "tg_get2", "TG GET")
        tg_get.dialogue = tglion.dialogue
        session.add(
            Sale(
                buyer_id=tglion.id,
                account_phone=A,
                price_cents=45,
                sold_at=SOLD_ON,
                source="app",
            )
        )
        session.commit()

    with env["sf"]() as session:
        tg_get = session.scalar(select(Buyer).where(Buyer.key == "tg_get2"))
        taken, skipped = selling.eligible(session, tg_get, [A])
        assert taken == [], "a number TG-LioN has was offered to TG GET"
        ((phone, reason),) = skipped
        assert (phone, reason.kind) == (A, "sold_before")
        assert "TG-LioN" in reason.text and f"{SOLD_ON:%d %b %Y}" in reason.text

        account = session.scalar(select(Account).where(Account.phone == A))
        check = selling.preflight(session, account, tg_get, dry_run=False)
        assert check.ok is False and "TG-LioN" in check.detail

        # The buyer the sale is with may still complete it: that is `ledger`'s re-open.
        tglion = session.scalar(select(Buyer).where(Buyer.key == "tglion"))
        taken, _skipped = selling.eligible(session, tglion, [A])
        assert [account.phone for account in taken] == [A]


def test_a_refused_sale_does_not_hold_the_number_back_from_anyone(env):
    _seed(env, scripts={A: []})
    with env["sf"]() as session:
        tglion = session.scalar(select(Buyer).where(Buyer.key == "tglion"))
        tg_get = _buyer(session, "tg_get2", "TG GET")
        tg_get.dialogue = tglion.dialogue
        session.add(
            Sale(
                buyer_id=tglion.id,
                account_phone=A,
                price_cents=45,
                sold_at=SOLD_ON,
                rejected_at=utcnow(),
                source="app",
            )
        )
        session.commit()

    with env["sf"]() as session:
        tg_get = session.scalar(select(Buyer).where(Buyer.key == "tg_get2"))
        taken, _skipped = selling.eligible(session, tg_get, [A])
        assert [account.phone for account in taken] == [A]


# ----------------------------------------------------------------------- the night


def test_the_nightly_pass_names_an_unsold_number_a_sale_stands_for(delivery: Path):
    _import(delivery)
    with session_scope() as session:
        _a_sale(session, ALIVE)  # stands: the account is not sold
        _a_sale(session, DEAD, refused=True)  # refused: nothing stands
        sold = Account(
            phone="19998887772",
            vault_path="accounts/19998887772",
            availability=Availability.SOLD,
            liveness=Liveness.DEAD,
        )
        session.add(sold)
        session.flush()
        _a_sale(session, sold.phone, paid=True)  # sold, and the books agree

    with session_scope() as session:
        findings = {finding.key: finding for finding in consistency.check(session)}

    finding = findings.get("unsold_with_a_standing_sale")
    assert finding is not None, "nothing named the number a buyer has"
    assert finding.phones == [ALIVE]
    assert finding.money is True
