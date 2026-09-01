"""BOT - STAR stops being inert.

The row had sat since the first seed carrying ``active = 0``, ``dialogue = NULL`` and the
note *"Entry: unknown — connected but never used"* — while the operator sold to that bot by
hand the whole time. 1,673 real messages (2026-06-03 → 09-01) and the live chat gave the
protocol, and it is unlike the other two in the way that matters:

    →  +66623499250
    ←  🇹🇭 Account +66623499250 received!
       ❗️ To confirm the account, please log out
       then return to the bot and use the button below
       [ You will get 0.32$ ]        ← the offer is *in the button*
    →  (sign out) then press
    ←  🎉 Congratulations, number +66623499250 confirmed     — hours later, unprompted

So the receipt is the **middle** of the hand-over, not the end, and the press cannot live in
the dialogue: the dialogue runs before settlement, and settlement is what signs the account
out. It belongs after the door closes.

Every string quoted below is one the bot actually sent.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.server.domain import price_parsers as pp
from app.server.domain.buyer_messages import EventKind, parse_event
from app.server.domain.classifier import DEFAULT_MARKERS, Marker, classify
from app.server.domain.states import Verdict
from app.server.infra.db import session_scope
from app.server.infra.models import Buyer, BuyerMarker
from app.server.services import buyers as buyers_service

PHONE = "66623499250"
BOTSTAR_PEER = 7791593059

RECEIPT = (
    "\U0001f1f9\U0001f1ed Account +{phone} received!\n"
    "❗️ To confirm the account, please log out\n"
    "then return to the bot and use the button below"
)
CONFIRMED = (
    "\U0001f389 Congratulations, number +{phone} confirmed\nSend command /help to view the guide."
)

#: The first lines of a real ``/cap`` reply, numbered exactly as the bot numbers them.
CAP = "\n".join(
    [
        "1-\U0001f1eb\U0001f1f0 +500-FK: $8",
        "2-\U0001f1fd\U0001f1f0 +383-XK: $1",
        "3-\U0001f1f8\U0001f1f3 +221-SN: $0.40",
        "6-\U0001f1e8\U0001f1ed +41-CH: $1.80",
        "17-\U0001f1ed\U0001f1f7 +385-HR: $1",
        "29-\U0001f1e7\U0001f1f1 +590-BL: $0.85",
    ]
)


def _markers() -> list[Marker]:
    return [
        Marker(id=i, kind=s["kind"], pattern=s["pattern"], is_regex=bool(s.get("is_regex")))
        for i, s in enumerate(DEFAULT_MARKERS["botstar"], 1)
    ]


# ------------------------------------------------------------------- the prices


def test_the_cap_list_is_read() -> None:
    """``1-🇫🇰 +500-FK: $8`` — the fifth format, and the reason the card said 'no prices yet'.

    Two things differ from TG-Lion's otherwise identical colon shape: the line is numbered,
    and the currency mark comes *before* the amount.
    """
    result = pp.parse_price_list(CAP)
    by_iso = {q.country_iso: q.price_cents for q in result.quotes}
    assert len(result.quotes) == 6, "every line, or the routing is quietly partial"
    assert by_iso == {"fk": 800, "xk": 100, "sn": 40, "ch": 180, "hr": 100, "bl": 85}


@pytest.mark.parametrize(
    "line",
    [
        "\U0001f1fa\U0001f1ff+998–UZ: 0.40$",  # TG-Lion's list — amount then $
        "\U0001f1fd\U0001f1f0XK +383 → $1",  # TG GET's /cap
        "+7 | \U0001f1f7\U0001f1fa | Russia | 1.4$",  # the pipe format
        "62 | \U0001f1ee\U0001f1e9 | Indonesia | 0.20$",  # …with a bare dial code
    ],
)
def test_the_four_older_formats_still_read(line: str) -> None:
    """A fifth pattern must not shadow the four that were already working."""
    assert pp.parse_line(line) is not None


# ------------------------------------------------------------------- the events


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        (RECEIPT.format(phone=PHONE), EventKind.RECEIVED),
        (CONFIRMED.format(phone=PHONE), EventKind.SOLD),
        # Already covered by TG GET's pattern — two bots, one sentence.
        (
            "- Enter the code sent to the number 963982272117 \U0001f1f8\U0001f1fe .\n/cancel",
            EventKind.CODE_REQUESTED,
        ),
        (
            "\U0001f4f5 | The number +584146015673 \U0001f1fb\U0001f1ea is rejected due to spam!",
            EventKind.REJECTED,
        ),
        (
            "❕ The account cannot be confirmed because the bot session with the number "
            "has been removed +584248888865!",
            EventKind.REJECTED,
        ),
    ],
)
def test_the_bots_own_sentences_become_events(text: str, kind: EventKind) -> None:
    event = parse_event(text)
    assert event is not None, f"nothing parsed: {text[:60]!r}"
    assert event.kind is kind


def test_the_receipt_carries_no_price_because_the_button_does() -> None:
    """Unlike TG GET, nothing in the text is a quote — the offer is the button's label."""
    event = parse_event(RECEIPT.format(phone=PHONE))
    assert event is not None and event.kind is EventKind.RECEIVED
    assert event.phone == PHONE
    assert event.price_cents is None


def test_the_other_buyers_events_are_unchanged() -> None:
    """The new patterns sit last and must shadow nothing above them."""
    tgget = parse_event(
        "\U0001f4e5 - Account received - Number • +351960320803 [ \U0001f1f5\U0001f1f9 ] "
        "- Price ( 0.65 ) !\nAccount will be automatically verified after 3600 seconds •"
    )
    assert tgget is not None and tgget.kind is EventKind.RECEIVED
    assert tgget.price_cents == 65, "TG GET's quote still comes off the text"
    frozen = parse_event("❄️ - The account +5978219717 is frozen by the company.")
    assert frozen is not None and frozen.kind is EventKind.FROZEN


# ------------------------------------------------------------------ the verdicts


@pytest.mark.parametrize(
    ("text", "verdict"),
    [
        (CONFIRMED.format(phone=PHONE), Verdict.SOLD),
        ("⚠️ ⚠️ Error, the number is already registered.", Verdict.DUPLICATE),
        ("- ⚠️ Error, the number capacity for this country is full!", Verdict.COUNTRY_FULL),
        (
            "❕- Sorry, you must cancel two-step verification before adding the account "
            "due to tight restrictions.",
            Verdict.NEEDS_2FA,
        ),
        ("- ⚠️ Error, the sent code is incorrect\n/cancel", Verdict.FAILED),
        ("- ⚠️ To continue, you must join the following channel.", Verdict.BLOCKED),
        ("- Welcome to the account reception bot .", Verdict.UNKNOWN),
    ],
)
def test_a_real_reply_gets_the_right_verdict(text: str, verdict: Verdict) -> None:
    assert classify(text, _markers(), expect_phone=PHONE).verdict is verdict


def test_the_receipt_is_deliberately_not_a_marker() -> None:
    """`Account +… received!` must never classify as `sold`.

    It is an acknowledgement, not a credit — this buyer pays only after the sign-out and the
    press. A `sold` marker on it would open the one-way door on a message that promises
    nothing. The receipt reaches settlement as a RECEIVED *event* instead, which is what
    `_handover_acknowledged` reads.
    """
    result = classify(RECEIPT.format(phone=PHONE), _markers(), expect_phone=PHONE)
    assert result.verdict is Verdict.UNKNOWN


def test_someone_elses_confirmation_is_not_ours() -> None:
    """This bot confirms other people's accounts into the same window, constantly."""
    result = classify(CONFIRMED.format(phone="999888777666"), _markers(), expect_phone=PHONE)
    assert result.verdict is Verdict.UNKNOWN
    assert "999888777666" in result.reason


# --------------------------------------------------------------- the buyer row


def test_the_seed_configures_a_buyer_that_can_actually_sell(data_dir) -> None:
    with session_scope() as session:
        buyers_service.seed_buyers(session)
        buyer = buyers_service.get_buyer(session, "botstar")

        assert buyer.active is True
        assert buyer.requires_sign_out is True, "it pays only once our session is gone"
        assert buyer.dialogue, "a buyer with no dialogue can never be offered anything"
        assert (buyer.commands or {}).get("prices") == "/cap"
        assert (buyer.commands or {}).get("confirm_button") == "You will get"

        # No `read_otp`: the bot only sometimes asks for a code, and a step that fires on
        # both paths spends three rate-limited code requests on the common one (§77).
        steps = [s.get("step") for s in buyer.dialogue]
        assert "read_otp" not in steps
        assert steps == [
            "submit_account",
            "await",
            "capture",
            "sign_out_required",
            "classify",
        ]
        assert buyer.expects_otp is False, "derived from the dialogue, never asserted"

        # "Error, the number is already registered" is ambiguous, and DUPLICATE reaches the
        # one-way door. Until a real run shows what it means here, it must not destroy one.
        assert buyer.signout_on_duplicate is False

        markers = session.scalars(select(BuyerMarker).where(BuyerMarker.buyer_id == buyer.id)).all()
        assert len(markers) == len(DEFAULT_MARKERS["botstar"])
        assert buyer.live_runs_enabled is False, "earned by a reviewed dry run, never seeded"


def test_markers_are_backfilled_for_a_buyer_that_was_seeded_without_them(data_dir) -> None:
    """The row is never overwritten — operator edits win — but a buyer with *no* markers
    classifies everything as `unknown` and can never sell. That is the state botstar shipped
    in. Filling an empty set is not an overwrite."""
    with session_scope() as session:
        buyers_service.seed_buyers(session)
        buyer = session.scalar(select(Buyer).where(Buyer.key == "botstar"))
        for marker in session.scalars(
            select(BuyerMarker).where(BuyerMarker.buyer_id == buyer.id)
        ).all():
            session.delete(marker)

    with session_scope() as session:
        buyers_service.seed_buyers(session)  # a later startup

    with session_scope() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == "botstar"))
        assert len(
            session.scalars(select(BuyerMarker).where(BuyerMarker.buyer_id == buyer.id)).all()
        ) == len(DEFAULT_MARKERS["botstar"])


def test_an_edited_marker_set_is_never_topped_up(data_dir) -> None:
    """One live marker means somebody has been here. Leave it alone."""
    with session_scope() as session:
        buyers_service.seed_buyers(session)
        buyer = session.scalar(select(Buyer).where(Buyer.key == "botstar"))
        markers = session.scalars(select(BuyerMarker).where(BuyerMarker.buyer_id == buyer.id)).all()
        for marker in markers[1:]:
            session.delete(marker)

    with session_scope() as session:
        buyers_service.seed_buyers(session)

    with session_scope() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == "botstar"))
        remaining = session.scalars(
            select(BuyerMarker).where(BuyerMarker.buyer_id == buyer.id)
        ).all()
        assert len(remaining) == 1, "a set with one marker in it is an edited set"


# ------------------------------------------------- the button, and when it is pressed


@pytest.mark.asyncio
async def test_a_button_whose_label_carries_the_price_is_still_found(data_dir) -> None:
    """The offer is *in* the label — `You will get 0.32$` for one account, `1.50$` for the
    next — so no script can name it exactly. `{"match": "prefix"}` names the stable half and
    the click uses the button's own full text, so what is pressed is what was offered.
    """
    from app.server.infra.telegram import PinnedPeer, set_gateway
    from app.server.infra.telegram.fake import FakeGateway
    from app.server.services.selling import OfferOutcome, _confirm_after_sign_out

    fake = FakeGateway()
    set_gateway(fake)
    try:
        receipt = RECEIPT.format(phone=PHONE)
        fake.add_chat(BOTSTAR_PEER, handle="@STTAR1_BOT")
        fake.add_button(
            BOTSTAR_PEER,
            receipt,
            ("You will get 0.32$",),
            {"You will get 0.32$": [CONFIRMED.format(phone=PHONE)]},
        )
        # Scripted before the send: the fake queues a reply at send time and only builds the
        # message — with its buttons — when the reply is awaited.
        fake.chat(BOTSTAR_PEER).replies = {f"+{PHONE}": [receipt]}
        peer = PinnedPeer(peer_id=BOTSTAR_PEER, handle="@STTAR1_BOT")
        seller = await fake.seller_session("10000000000", data_dir / "s.session")
        await seller.send(peer, f"+{PHONE}")
        replies = await seller.await_reply(peer, 0, 1)
        assert replies and replies[0].buttons == ("You will get 0.32$",)

        result = OfferOutcome(phone=PHONE, verdict=Verdict.UNKNOWN, offer_id=None)
        await _confirm_after_sign_out(seller, peer, "You will get", result, run_id=1)

        assert fake.clicked, "nothing was pressed"
        _peer_id, _message_id, label = fake.clicked[-1]
        assert label == "You will get 0.32$", "the full label is clicked, not the prefix"
    finally:
        set_gateway(None)


@pytest.mark.asyncio
async def test_a_missing_button_never_fails_a_settled_sale(data_dir) -> None:
    """By the time the press runs, the sale is written and the credential is destroyed.

    Raising here would turn a completed sale into a failed one over a button that the
    operator can press by hand and that the buyer honours on its own schedule anyway. So it
    records what happened and returns.
    """
    from app.server.infra.telegram import PinnedPeer, set_gateway
    from app.server.infra.telegram.fake import FakeGateway
    from app.server.services.selling import OfferOutcome, _confirm_after_sign_out

    fake = FakeGateway()
    set_gateway(fake)
    try:
        fake.add_chat(BOTSTAR_PEER, handle="@STTAR1_BOT")
        peer = PinnedPeer(peer_id=BOTSTAR_PEER, handle="@STTAR1_BOT")
        seller = await fake.seller_session("10000000000", data_dir / "s.session")
        result = OfferOutcome(phone=PHONE, verdict=Verdict.UNKNOWN, offer_id=None)

        await _confirm_after_sign_out(seller, peer, "You will get", result, run_id=1)

        assert not fake.clicked
    finally:
        set_gateway(None)


@pytest.mark.asyncio
async def test_a_buyer_with_no_confirm_button_presses_nothing(data_dir) -> None:
    """Every other buyer. An empty label must be a no-op, not a search for ''."""
    from app.server.infra.telegram import PinnedPeer, set_gateway
    from app.server.infra.telegram.fake import FakeGateway
    from app.server.services.selling import OfferOutcome, _confirm_after_sign_out

    fake = FakeGateway()
    set_gateway(fake)
    try:
        receipt = RECEIPT.format(phone=PHONE)
        fake.add_chat(BOTSTAR_PEER, handle="@STTAR1_BOT")
        fake.add_button(BOTSTAR_PEER, receipt, ("You will get 0.32$",), {})
        peer = PinnedPeer(peer_id=BOTSTAR_PEER, handle="@STTAR1_BOT")
        seller = await fake.seller_session("10000000000", data_dir / "s.session")
        result = OfferOutcome(phone=PHONE, verdict=Verdict.UNKNOWN, offer_id=None)

        await _confirm_after_sign_out(seller, peer, "", result, run_id=1)

        assert not fake.clicked
    finally:
        set_gateway(None)
