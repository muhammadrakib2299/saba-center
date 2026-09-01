"""What ninety days of the operator's own buyer chats said, and the classifier could not.

The three buyer conversations were exported on 2026-09-01 through the drawer — 4,076 messages
from TG-Lion, 2,991 from TG GET, 1,673 from BOT - STAR — and re-judged against the markers
that were live at the time. TG GET could name 27% of what it was told; five real outcomes had
no marker at all, and the two costliest were not about an account:

    📵 | You are banned due to too many incorrect code requests!
    Your ban will end in : 2026-08-26 02:08:29 AM

The *seller* is shut out there, not the number. Every account sent while it lasts gets the
same answer, and under **B6** each one spends its single offer to that buyer. Four more went
over after the first notice on 2026-08-25.

Every string below was sent by a real bot to the operator's real account.
"""

from __future__ import annotations

import pytest

from app.server.domain.classifier import (
    DEFAULT_MARKERS,
    KIND_VERDICT,
    Marker,
    classify,
    danger_report,
)
from app.server.domain.states import DESTRUCTIVE_VERDICTS, Verdict

PHONE = "380964802015"


def _markers(key: str) -> list[Marker]:
    return [
        Marker(id=i, kind=s["kind"], pattern=s["pattern"], is_regex=bool(s.get("is_regex")))
        for i, s in enumerate(DEFAULT_MARKERS[key], 1)
    ]


# ------------------------------------------------------------------- the gaps


@pytest.mark.parametrize(
    ("text", "verdict", "seen"),
    [
        ("⚠️ Error, the entered code is incorrect", Verdict.FAILED, 134),
        (
            "⚠️ Number verification expired.. \n- Number: +380964802015\n"
            "- Nothing was added to your balance..\n- Reason: Number deleted or withdrawn..",
            Verdict.REJECTED,
            24,
        ),
        (
            "❕- Sorry, you must cancel two-step verification before adding the account "
            "due to tight restrictions.",
            Verdict.NEEDS_2FA,
            14,
        ),
        (
            "📵 | You are banned due to too many incorrect code requests!\n"
            "Your ban will end in : 2026-08-26 02:08:29 AM",
            Verdict.BLOCKED,
            5,
        ),
        (
            "🖐| Your account has been temporarily banned due to excessive code requests, "
            "please be patient",
            Verdict.BLOCKED,
            1,
        ),
    ],
)
def test_a_tg_get_outcome_that_used_to_be_nothing(text: str, verdict: Verdict, seen: int) -> None:
    assert classify(text, _markers("tg_get2"), expect_phone=PHONE).verdict is verdict, (
        f"seen {seen}x in the real transcript and still unclassified"
    )


def test_none_of_the_new_markers_can_destroy_an_account() -> None:
    """The whole reason these five were safe to add without an operator seeing a report.

    `danger_report` exists because a marker that newly turns past replies into `sold` — or
    `duplicate`, which also reaches the door — would have signed those accounts out. These
    five are non-destructive by kind, and this is the assertion that keeps them that way if
    anyone ever changes what a kind means.
    """
    added = [
        "the entered code is incorrect",
        "Number verification expired",
        "cancel two-step verification",
        "banned due to too many incorrect code",
        "temporarily banned due to excessive code",
    ]
    for spec in DEFAULT_MARKERS["tg_get2"]:
        if spec["pattern"] in added:
            assert KIND_VERDICT[spec["kind"]] not in DESTRUCTIVE_VERDICTS


def test_the_new_markers_change_no_existing_verdict() -> None:
    """Added, never redefined. Anything the old set already named keeps its answer."""
    old = [
        {"kind": "blocked", "pattern": "active session you haven't logged out", "is_regex": False},
        {"kind": "blocked", "pattern": "cannot verify the account", "is_regex": False},
        {"kind": "failed", "pattern": "capacity for this country is full", "is_regex": False},
        {"kind": "rejected", "pattern": "cannot verify the number", "is_regex": False},
        {"kind": "sold", "pattern": r"has been verified and .* has been added", "is_regex": True},
    ]
    already_named = [
        "❗ Cannot verify the account with number +447507346261, you have an active session",
        "❕| Error, phone number capacity for this country is full!",
        "❗ Cannot verify the number +5581985014584",
        "🎉 Congratulations, the number +351960320803 has been verified and 0.65$ has been added",
    ]
    before = [
        Marker(id=i, kind=s["kind"], pattern=s["pattern"], is_regex=bool(s.get("is_regex")))
        for i, s in enumerate(old, 1)
    ]
    report = danger_report(
        [(i, t, None) for i, t in enumerate(already_named)], before, _markers("tg_get2")
    )
    assert report.changed == [], f"a verdict moved: {report.changed}"
    assert report.newly_destructive == 0


def test_tglion_still_names_everything_it_already_named() -> None:
    """Its one real gap in 4,076 messages was `👎 Number already exists` (40 times), now a
    `duplicate` — with `signout_on_duplicate` off, so naming it destroys nothing. Nothing
    else about this buyer moved: its dialogue matched the real chat step for step."""
    assert classify("😴 This country is full", _markers("tglion")).verdict is Verdict.COUNTRY_FULL
    assert (
        classify("[🇩🇪]-Send Password [two-step]", _markers("tglion")).verdict is Verdict.NEEDS_2FA
    )


def test_a_receipt_is_still_judged_by_its_event_not_a_marker() -> None:
    """TG-Lion's and TG GET's receipts classify as `unknown` on purpose — they are
    acknowledgements, and `_handover_acknowledged` reads them as RECEIVED events with the
    quoted price. A `sold` marker on either would open the door on a promise."""
    from app.server.domain.buyer_messages import EventKind, parse_event

    for text, price in [
        (
            "Account Received completed-[ 🇻🇪 ]\n• Number: +584121234567\n"
            "• Sell price: 0.70 USD ✓\n• Country wait time: 18 hrs ✓",
            70,
        ),
        (
            "📥 - Account received - Number • +351960320803 [ 🇵🇹 ] - Price ( 0.65 ) !\n"
            "Account will be automatically verified after 3600 seconds •",
            65,
        ),
    ]:
        event = parse_event(text)
        assert event is not None and event.kind is EventKind.RECEIVED
        assert event.price_cents == price


# ------------------------------------------------- the duplicate, and the door


@pytest.mark.parametrize(
    ("key", "text", "seen"),
    [
        ("tglion", "👎 Number already exists", 40),
        ("tg_get2", "⚠️ ⚠️ Error, the sent number is already registered !⚠️", 67),
    ],
)
def test_a_duplicate_is_named_rather_than_left_unknown(key: str, text: str, seen: int) -> None:
    assert classify(text, _markers(key)).verdict is Verdict.DUPLICATE, f"seen {seen}x"


def test_no_buyer_may_sign_out_on_a_duplicate_it_has_never_been_watched_doing() -> None:
    """The marker and the flag are one change, and this is the assertion that keeps them one.

    `DUPLICATE` is in `DESTRUCTIVE_VERDICTS`, so the marker alone would have let 107 past
    replies open the one-way door. What "already registered" means is not established — it
    says the number is spent for that buyer, not that the buyer holds the account — so every
    buyer carrying a duplicate marker ships with the door shut on it.
    """
    from app.server.services.buyers import SEEDS

    assert Verdict.DUPLICATE in DESTRUCTIVE_VERDICTS, "the premise of this test"
    for seed in SEEDS:
        has_duplicate_marker = any(
            spec["kind"] == "duplicate" for spec in DEFAULT_MARKERS.get(seed.key, [])
        )
        if has_duplicate_marker:
            assert not seed.signout_on_duplicate, (
                f"{seed.key} can name a duplicate and destroy on it, and nobody has watched "
                "one happen"
            )


def test_the_duplicate_markers_are_the_only_newly_destructive_thing_and_they_are_shut_off() -> None:
    """`danger_report` over the real replies, which is how this was decided rather than
    guessed: 107 would newly reach the door, and the flag is what stops them."""
    from app.server.services.buyers import SEEDS

    replies = [
        (1, "👎 Number already exists", None),
        (2, "⚠️ ⚠️ Error, the sent number is already registered !⚠️", None),
    ]
    for key in ("tglion", "tg_get2"):
        without = [m for m in _markers(key) if m.kind != "duplicate"]
        report = danger_report(replies, without, _markers(key))
        assert report.newly_destructive >= 1, "the marker really is destructive by kind"
    # …and every seed that carries one has the door shut.
    for seed in SEEDS:
        if seed.key in ("tglion", "tg_get2", "botstar"):
            assert seed.signout_on_duplicate is False
