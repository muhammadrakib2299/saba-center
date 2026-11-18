# ruff: noqa: F811 — see the import of `env` below
"""A buyer's "rejected due to …" is a refusal, whatever the reason (2026-11-18).

Seen on the operator's PC, in a live run of ten Syrian numbers to TG GET. Twice a receipt was
followed, three to four seconds later and *before* the sign-out, by

    🚧 | The number +963…615 🇸🇾 is rejected due to contact address restrictions!
    🔓 : ho4Acp

The parser and the shipped markers knew one reason only — *rejected due to spam*. So the line was
stored with no kind, the offer stayed a receipt, and the account was signed out: against the
owner's rule that nothing is signed out on a refusal. The sale then read *pending $0.80* —
money that will never come — and the number was never set aside. The same run's
*rejected due to spam!* was read, refused and left signed in, exactly as it should be.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select
from test_run_offers_end_to_end import _run, _seed, env, tg_get_receipt  # noqa: F401

from app.server import schema
from app.server.domain.buyer_messages import EventKind, parse_event
from app.server.domain.classifier import DEFAULT_MARKERS, Marker, classify, rules_version
from app.server.domain.states import Transport, Verdict
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Buyer, BuyerMarker, Sale
from app.server.services import manual_sales, reconciliation

#: A made-up Syrian number.
A = "963900000615"

#: The revision before the one this fix adds; the migration tests then go to the head.
BEFORE = "e8b2c6f41d07"


def _contact(phone: str) -> str:
    """TG GET's refusal as the run recorded it, with a reason other than spam."""
    return (
        f"\U0001f6a7 | The number +{phone} \U0001f1f8\U0001f1fe is rejected due to contact "
        "address restrictions!\n\n\U0001f513 : ho4Acp"
    )


def _spam(phone: str) -> str:
    return f"\U0001f4f5 | Number +{phone} \U0001f1f8\U0001f1fe rejected due to spam!\n\U0001f513 : ZyHvaZ"


def _shipped(key: str) -> list[Marker]:
    return [
        Marker(id=i, kind=m["kind"], pattern=m["pattern"], is_regex=bool(m.get("is_regex")))
        for i, m in enumerate(DEFAULT_MARKERS[key], start=1)
    ]


# ----------------------------------------------------------------- reading the line


def test_the_parser_reads_a_refusal_for_another_reason_as_a_refusal():
    event = parse_event(_contact(A))
    assert event is not None, "the line was stored with no kind at all"
    assert event.kind is EventKind.REJECTED
    assert event.phone == A
    assert event.code == "ho4Acp"
    assert "contact address restrictions" in event.detail, "the buyer's own reason is kept"
    assert "spam" not in event.detail, "a reason the buyer did not give is not written"


def test_a_spam_refusal_reads_as_before():
    """The guard: the reason that was already understood keeps its words, which are what file
    the number under *Frozen or banned* as spam (`outcomes`)."""
    event = parse_event(_spam(A))
    assert event is not None and event.kind is EventKind.REJECTED
    assert event.detail == "refused as spam; 🔓 ZyHvaZ"


@pytest.mark.parametrize("key", ["tg_get2", "botstar"])
def test_the_shipped_markers_read_it_as_rejected(key):
    assert classify(_contact(A), _shipped(key), expect_phone=A).verdict is Verdict.REJECTED


# ----------------------------------------------------------------- the run


@pytest.mark.asyncio
async def test_a_receipt_then_this_refusal_signs_nothing_out(env):
    """The owner's rule, on the sequence the run met: the receipt, then the refusal."""
    token = _seed(env, buyer_key="tg_get2", scripts={A: [tg_get_receipt(A), _contact(A)]})

    outcome = await _run(env, token, [A], "tg_get2")

    assert env["gw"].logged_out == [], "an account the buyer refused was signed out"
    assert outcome.offers[0].verdict is Verdict.REJECTED


# ----------------------------------------------------------------- the record


def test_the_record_pass_voids_a_sale_on_this_refusal(env):
    """A refusal read after the sign-out (an edit of the receipt) voids the sale."""
    _seed(env, buyer_key="tg_get2", scripts={A: []})
    receipt_at = utcnow() - timedelta(minutes=2)
    with env["sf"]() as session:
        booked = manual_sales.record(session, A, buyer_key="tg_get2", price_cents=80)
        session.commit()

    with env["sf"]() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == "tg_get2"))
        reconciliation.ingest(session, buyer, [(_contact(A), receipt_at)], actor="test")
        session.commit()

    with env["sf"]() as session:
        assert session.get(Sale, booked["sale_id"]).rejected_at is not None, (
            "the sale still reads pending: money that will never come"
        )


# ----------------------------------------------------------------- an installation already seeded


def _buyer(session, key: str, *rows: tuple[str, str, str]) -> int:
    buyer = Buyer(
        key=key,
        display_name=key,
        bot_handle=f"@{key}_bot",
        active=True,
        transport=Transport.BOT_CHAT,
        rules_version="stale",
    )
    session.add(buyer)
    session.flush()
    for kind, pattern, by in rows:
        session.add(
            BuyerMarker(
                buyer_id=buyer.id,
                kind=kind,
                pattern=pattern,
                is_regex=False,
                source="captured" if by == "system" else "operator",
                created_by=by,
            )
        )
    return buyer.id


def _live(session, buyer_id: int) -> list[Marker]:
    return [
        Marker(id=row.id, kind=row.kind, pattern=row.pattern, is_regex=row.is_regex)
        for row in session.scalars(
            select(BuyerMarker).where(
                BuyerMarker.buyer_id == buyer_id, BuyerMarker.retired_at.is_(None)
            )
        )
    ]


@pytest.mark.parametrize("key", ["tg_get2", "botstar"])
def test_the_migration_teaches_an_installation_already_seeded(key):
    schema.run_upgrade(schema.alembic_config(), BEFORE)
    with session_scope() as session:
        buyer_id = _buyer(session, key, ("rejected", "rejected due to spam", "system"))

    schema.run_upgrade(schema.alembic_config())

    with session_scope() as session:
        markers = _live(session, buyer_id)
        assert classify(_contact(A), markers, expect_phone=A).verdict is Verdict.REJECTED, (
            "an installation seeded before today still reads the line as nothing"
        )
        buyer = session.get(Buyer, buyer_id)
        assert buyer.rules_version == rules_version(markers, buyer.dialogue)


def test_the_migration_leaves_a_buyer_it_does_not_know_alone():
    schema.run_upgrade(schema.alembic_config(), BEFORE)
    with session_scope() as session:
        buyer_id = _buyer(session, "newone", ("rejected", "rejected due to spam", "system"))

    schema.run_upgrade(schema.alembic_config())

    with session_scope() as session:
        assert [(m.kind, m.pattern) for m in _live(session, buyer_id)] == [
            ("rejected", "rejected due to spam")
        ]
        assert session.get(Buyer, buyer_id).rules_version == "stale"


# ----------------------------------------------------------------- the rest of the record


#: Every buyer answer the 2026-11-18 read of both connected accounts' chats (24,810 lines, from
#: 2026-08-20) found that the shipped markers read as *unknown* although it decides the offer.
#: Each was left *held for a person* when it should be filed. Counts are how often each was seen.
FOUND_IN_THE_RECORD = [
    # TG GET
    (
        "tg_get2",
        f"❌ | The number you sent is not a phone number, you must use a valid phone number.\nNumber : +{A}",
        Verdict.FAILED,
    ),  # 61×
    ("tg_get2", f"⚠️ | Login timeout, please try again later!\n⛔️| +{A}", Verdict.FAILED),  # 8×
    ("tg_get2", "❌ Invalid number", Verdict.FAILED),  # 6×
    ("tg_get2", "- ❌ Error, the sent number is banned", Verdict.REJECTED),  # 2×
    # TG-LioN
    ("tglion", "✖️Code is incorrect or expired", Verdict.FAILED),  # 11×
    ("tglion", "👎 Number is incorrect", Verdict.FAILED),  # 9×
    ("tglion", "👎 Number is not working", Verdict.REJECTED),  # 2×
    ("tglion", f"🔴 Reset +{A} No Add", Verdict.REJECTED),  # 1×
    ("tglion", "✖️Password is incorrect try again", Verdict.NEEDS_2FA),  # 1×
    # BOT - STAR
    ("botstar", "❌ The number is incorrect", Verdict.FAILED),  # 1×
    ("botstar", "- ❌ Error, the sent number is banned", Verdict.REJECTED),  # 1×
]


@pytest.mark.parametrize(("key", "line", "verdict"), FOUND_IN_THE_RECORD)
def test_every_answer_the_record_holds_is_read(key, line, verdict):
    assert classify(line, _shipped(key), expect_phone=A).verdict is verdict


def test_tg_lions_reset_no_add_is_read_as_the_account_gone():
    event = parse_event(f"🔴 Reset +{A} No Add")
    assert event is not None and event.phone == A
    assert event.kind is EventKind.DELETED


@pytest.mark.parametrize("key", ["tg_get2", "tglion", "botstar"])
def test_the_migration_teaches_an_installation_every_answer(key):
    schema.run_upgrade(schema.alembic_config(), BEFORE)
    with session_scope() as session:
        buyer_id = _buyer(session, key, ("duplicate", "Number already exists", "system"))

    schema.run_upgrade(schema.alembic_config())

    with session_scope() as session:
        markers = _live(session, buyer_id)
        for buyer_key, line, verdict in FOUND_IN_THE_RECORD:
            if buyer_key == key:
                assert classify(line, markers, expect_phone=A).verdict is verdict, line
