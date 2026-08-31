"""TG-Lion asks for the login code before Telegram has sent one.

The first live run against TG-Lion, 2026-08-31 (§77):

    out  /sell
    in   Send phone number ⌕ Prices
    out  5978908652
    sys  no login code arrived          <- three attempts, 120s, all wasted
    in   [🇸🇷]-Send Code +5978908652    <- the request arrived *after* we gave up

Submitting the number does not make Telegram send a code. The buyer asking for one does,
because that is when it starts the sign-in. Reading immediately after the submit therefore
hunts for something nobody has caused yet.

Two faults, one failure: no pattern matched TG-Lion's *imperative* phrasing ("Send Code")
where TG GET reports a fact ("The code sent to number"), and TG-Lion's dialogue had no
`await kind=code_requested` between the submit and the read. TG GET's has had one since §24.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.server.domain.buyer_messages import EventKind, parse_event
from app.server.infra.db import session_scope
from app.server.infra.models import Buyer
from app.server.services import buyers as buyers_service


@pytest.mark.parametrize(
    "text",
    [
        "[🇸🇷]-Send Code +5978908652",
        "[🇨🇺]-Send Code +5356621217",
        "Send Code +5978908652",
        "send code 5978908652",
    ],
)
def test_tglion_asking_for_the_code_is_recognised(text: str) -> None:
    event = parse_event(text)
    assert event is not None, "this is the moment the OTP becomes worth reading"
    assert event.kind is EventKind.CODE_REQUESTED
    assert event.phone in {"5978908652", "5356621217"}


def test_tgget_phrasing_still_works() -> None:
    """The fact-shaped one, which has always parsed. Both must, not either."""
    event = parse_event("🇨🇺 The code sent to number +5356621217 /cancel")
    assert event is not None
    assert event.kind is EventKind.CODE_REQUESTED
    assert event.phone == "5356621217"


def test_the_receipt_is_not_mistaken_for_a_code_request() -> None:
    """ "Send Code" must not swallow the receipt that follows it."""
    receipt = (
        "Account Received completed-[ 🇸🇷 ]\n"
        "• Number: +5978942416\n• Sell price: 0.70 USD ✓\n• Country wait time: 6 hrs ✓"
    )
    event = parse_event(receipt)
    assert event is not None
    assert event.kind is EventKind.RECEIVED


def test_both_buyers_wait_to_be_asked_before_reading_the_code(data_dir) -> None:
    with session_scope() as session:
        buyers_service.seed_buyers(session)

    with session_scope() as session:
        for key in ("tglion", "tg_get2"):
            buyer = session.scalar(select(Buyer).where(Buyer.key == key))
            steps = [s["step"] for s in buyer.dialogue]
            kinds = [s.get("kind") for s in buyer.dialogue]

            assert "read_otp" in steps, key
            read_at = steps.index("read_otp")
            waits = [
                i
                for i, (s, k) in enumerate(zip(steps, kinds, strict=True))
                if s == "await" and k == "code_requested"
            ]
            assert waits, f"{key} reads the code without waiting to be asked"
            assert waits[0] < read_at, f"{key} waits for the request only after reading"
            assert steps.index("submit_account") < waits[0], f"{key} waits before submitting"
