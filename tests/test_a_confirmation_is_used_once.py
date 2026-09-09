"""A confirm token is single use, which API.md has always said and nothing enforced.

Phase 7.3. ``docs/API.md`` describes the run confirmation as *"TTL 5 minutes · single use ·
stored hashed on the run row"*. Two of the three were true. The token is an HMAC over
``{buyer, set, issued, count}`` and nothing else, so it verified as many times as it was
presented: within its five minutes, the same confirmation would start the same run again,
against the same accounts, as often as it was replayed.

That is not a remote risk — this app answers on loopback only — but it is the difference
between a document that describes the system and one that describes an intention. And the
concrete failure is ordinary rather than adversarial: a double-submitted form, a retried
request after a timeout, a browser replaying a POST on refresh. Each is a second live run
handing the same stock to the same buyer.

The nonce is spent in the database rather than in memory, so a restart inside the five-minute
window does not quietly reopen it.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.server.domain.errors import AppError
from app.server.infra.db import session_scope
from app.server.infra.models import Buyer
from app.server.services import settlement

PHONES = ["66820937389", "33775774615"]


def _buyer(session) -> Buyer:
    buyer = session.scalar(select(Buyer).where(Buyer.key == "botstar"))
    if buyer is None:
        buyer = Buyer(
            key="botstar",
            display_name="BOT - STAR",
            bot_handle="@STTAR1_BOT",
            peer_id=7791593059,
            active=True,
        )
        session.add(buyer)
        session.flush()
    return buyer


def test_a_confirmation_verifies_once_and_then_never_again(data_dir) -> None:
    with session_scope() as session:
        _buyer(session)
        token, _set_hash = settlement.issue_confirm_token(
            session, buyer_key="botstar", phones=PHONES
        )

        claims = settlement.verify_confirm_token(session, token, buyer_key="botstar", phones=PHONES)
        assert claims.buyer_key == "botstar"

        with pytest.raises(AppError) as refused:
            settlement.verify_confirm_token(session, token, buyer_key="botstar", phones=PHONES)
    assert "confirm_token" in str(refused.value.code)


def test_two_confirmations_are_independent(data_dir) -> None:
    """Spending one must not spend the other — the run before this one is not this one."""
    with session_scope() as session:
        _buyer(session)
        first, _ = settlement.issue_confirm_token(session, buyer_key="botstar", phones=PHONES)
        second, _ = settlement.issue_confirm_token(session, buyer_key="botstar", phones=PHONES)

        settlement.verify_confirm_token(session, first, buyer_key="botstar", phones=PHONES)
        claims = settlement.verify_confirm_token(
            session, second, buyer_key="botstar", phones=PHONES
        )
    assert claims.count == len(PHONES)


def test_the_earlier_refusals_still_come_first(data_dir) -> None:
    """A token for the wrong accounts is refused for *that* reason, and is not spent by the
    attempt — otherwise a mistyped run would burn a confirmation the operator still needs."""
    with session_scope() as session:
        _buyer(session)
        token, _ = settlement.issue_confirm_token(session, buyer_key="botstar", phones=PHONES)

        with pytest.raises(AppError):
            settlement.verify_confirm_token(
                session, token, buyer_key="botstar", phones=["44000000000"]
            )

        claims = settlement.verify_confirm_token(session, token, buyer_key="botstar", phones=PHONES)
    assert claims.set_hash == settlement.account_set_hash(PHONES)
