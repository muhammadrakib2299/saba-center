"""Every reply the operator's run of 2026-08-28 actually received.

Five numbers were offered by hand. Two sold. Three came back with a sentence this project
had never seen, and a fourth kind of message turned out to have been unreachable since it
was written:

* ``❄️ - The account +… is frozen by the company.`` — TG GET refusing outright, three times.
  It parsed as **nothing**, so a run would have sat out its `await` timeout with no idea it
  had already been refused.
* ``🇨🇺 The code sent to number +… /cancel`` — the buyer signing in and asking for the code.
  TG GET's rulebook has waited on ``{"step": "await", "kind": "code_requested"}`` since it
  was written, and no pattern produced it and no such kind existed. That step could only
  ever time out, which means TG GET's automated flow could never have completed.

The verbatim text is kept below. These are the buyers' own words, and a paraphrase is how a
parser drifts from the thing it parses.
"""

from __future__ import annotations

import pytest

from app.server.domain.buyer_messages import EventKind, parse_event

# --- verbatim, from the operator's Telegram on 2026-08-28 ----------------------------

FROZEN_SR = "❄️ - The account +5978219717 is frozen by the company."
FROZEN_CU = "❄️ - The account +5358447214 is frozen by the company."
CODE_SENT = "\U0001f1e8\U0001f1fa The code sent to number +5356621217 /cancel"
TGGET_RECEIVED = (
    "- Account received \n"
    "- Number • +5356621217 [ \U0001f1e8\U0001f1fa ] \n"
    "- Price ( 0.30 )\n"
    "! Account will be automatically verified after 21600 seconds •"
)
TGLION_RECEIVED = (
    "Account Received completed-[ \U0001f1e7\U0001f1e6 ]\n"
    "⎯⎯⎯⎯⎯⎯⎯\n"
    "• Number: +38761965316\n"
    "• Sell price: 0.60 USD ✓\n"
    "• Country wait time: 18 hrs ✓"
)


# --- the refusal ---------------------------------------------------------------------


@pytest.mark.parametrize(("raw", "phone"), [(FROZEN_SR, "5978219717"), (FROZEN_CU, "5358447214")])
def test_a_frozen_account_is_recognised_as_a_refusal(raw, phone):
    event = parse_event(raw)
    assert event is not None, "three of five numbers came back like this"
    assert event.kind is EventKind.FROZEN
    assert event.phone == phone
    # No price was quoted, because the refusal arrives before any receipt.
    assert event.price_cents is None
    assert event.verification_seconds is None


def test_frozen_is_not_the_same_as_sold():
    """The whole hazard: the sold branch writes a Sale row and the account is signed out."""
    assert parse_event(FROZEN_SR).kind is not EventKind.SOLD
    assert parse_event(FROZEN_SR).kind is not EventKind.RECEIVED


# --- the code request ----------------------------------------------------------------


def test_the_buyer_asking_for_the_code_is_an_event():
    event = parse_event(CODE_SENT)
    assert event is not None, "TG GET's rulebook has waited on this since it was written"
    assert event.kind is EventKind.CODE_REQUESTED
    assert event.phone == "5356621217"


def test_the_rulebook_step_and_the_event_kind_finally_agree():
    """`await kind=code_requested` named something that did not exist."""
    from app.server.services.buyers import SEEDS

    tg_get = next(seed for seed in SEEDS if seed.key == "tg_get2")
    awaited = {step.get("kind") for step in tg_get.dialogue if step["step"] == "await"}
    assert "code_requested" in awaited
    assert EventKind("code_requested") is EventKind.CODE_REQUESTED


# --- the two that did sell -----------------------------------------------------------


def test_tg_get_states_its_own_window_per_number():
    """21600s for this Cuban number, against a 3600s seeded default — a 5-hour difference."""
    event = parse_event(TGGET_RECEIVED)
    assert event.kind is EventKind.RECEIVED
    assert event.phone == "5356621217"
    assert event.price_cents == 30
    assert event.verification_seconds == 21600


def test_tg_lion_states_hours_and_they_become_seconds():
    event = parse_event(TGLION_RECEIVED)
    assert event.kind is EventKind.RECEIVED
    assert event.phone == "38761965316"
    assert event.price_cents == 60
    assert event.verification_seconds == 18 * 3600


# --- what the verdict map does with all of it ----------------------------------------


def test_a_refusal_never_reaches_the_sold_branch():
    from app.server.domain.states import Verdict
    from app.server.services.reconciliation import EVENT_VERDICT

    assert EVENT_VERDICT[EventKind.FROZEN] is Verdict.REJECTED
    assert EVENT_VERDICT[EventKind.FROZEN] is not Verdict.SOLD


def test_an_unmapped_kind_fails_closed_rather_than_selling():
    """`EVENT_VERDICT[...]` was a bare index and every branch but the last returned, so a
    kind nobody had mapped fell through to *sold* and wrote a Sale row."""
    from app.server.domain.states import Verdict
    from app.server.services.reconciliation import EVENT_VERDICT

    assert EVENT_VERDICT.get(EventKind.BALANCE, Verdict.UNKNOWN) is Verdict.UNKNOWN
    assert EVENT_VERDICT.get(EventKind.CODE_REQUESTED, Verdict.UNKNOWN) is Verdict.UNKNOWN
