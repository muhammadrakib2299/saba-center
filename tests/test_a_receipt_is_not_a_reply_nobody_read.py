"""A receipt is not a reply nobody read, and a warning is not a memo (§198).

Three faults found by reading the Dashboard and Inventory screens against the database:

1. the run console offered **Mark as read** on every successful hand-over, because it tested
   the verdict and not the receipt — while the server's count of the same thing has excluded
   an acknowledged offer since **D29**. Three offers in the operator's database carry a
   ``reviewed_at`` spent that way, on a button that moved no number anywhere;
2. *Unread* on a connected account read **47,928** — the sum of every chat's own count,
   24,012 of it one university supergroup and 15,304 an archived bus group;
3. the importer's *"Handed over before…"* warning was **assigned** to ``account.notes``,
   throwing away whatever the operator had written there.

The console fix is in the browser; what is held here is the payload it needs, the count it
must agree with, and the two server-side faults.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from app.server.domain.states import (
    ConversationScanStatus,
    ConversationType,
    OfferState,
    Verdict,
)
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import (
    Account,
    AccountConversation,
    Buyer,
    ConversationScan,
    Offer,
    SellerAccount,
    SellRun,
)
from app.server.services import conversations, reporting
from app.server.services.buyers import seed_buyers
from tests.conftest import TEST_PASSPHRASE

CSRF = {"X-Requested-With": "tg-sell"}


def _unlock(client) -> None:
    response = client.post(
        "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF
    )
    assert response.status_code in (200, 204), response.text


# --------------------------------------------- 1. the receipt, and who calls it unread


def _run_with_offers(session) -> tuple[int, list[Offer]]:
    """One live run: a receipt, a genuinely unreadable reply, and a receipt already read."""
    seed_buyers(session)
    buyer = session.scalar(select(Buyer))
    assert buyer is not None
    run = SellRun(buyer_id=buyer.id, candidate_count=3, offered=3, dry_run=False)
    session.add(run)
    session.flush()

    now = utcnow()
    made: list[Offer] = []
    for phone, ack, reviewed in (
        ("111111111", now, None),  # a receipt nobody has looked at
        ("222222222", None, None),  # "- Checking code.." — genuinely unreadable
        ("333333333", now, now),  # a receipt somebody already read
    ):
        session.add(Account(phone=phone, country_iso="gb", vault_path=""))
        offer = Offer(
            run_id=run.id,
            account_phone=phone,
            buyer_id=buyer.id,
            state=OfferState.SETTLED,
            verdict=Verdict.UNKNOWN,
            handover_ack_at=ack,
            reviewed_at=reviewed,
            dry_run=False,
        )
        session.add(offer)
        made.append(offer)
    session.flush()
    return run.id, made


def test_only_a_reply_with_no_receipt_counts_as_unread(client, data_dir) -> None:
    """The rule the dashboard has kept since D29, stated as a test."""
    _unlock(client)
    with session_scope() as session:
        _run_with_offers(session)
        counted = reporting.dashboard(session)["unreviewed_unknowns"]

    assert counted == 1, (
        "one of the three is a reply nobody could read; the other two are receipts, "
        "and a receipt reads `unknown` by design"
    )


def test_the_console_is_told_which_offers_are_a_receipt_and_which_were_read(
    client, data_dir
) -> None:
    """`handover_ack` and `reviewed` are what the browser needs to agree with the count above.

    `handover_ack` was already on the payload and unused; `reviewed` was not there at all, so
    a reload re-armed the button on an offer somebody had already read.
    """
    _unlock(client)
    with session_scope() as session:
        run_id, _ = _run_with_offers(session)

    body = client.get(f"/api/v1/sell/runs/{run_id}/live").json()
    by_phone = {row["phone_masked"]: row for row in body["offers"]}
    assert len(by_phone) == 3

    receipts = [row for row in body["offers"] if row["handover_ack"]]
    assert len(receipts) == 2, "two of the three were acknowledged by the buyer"
    assert sum(1 for row in body["offers"] if row["reviewed"]) == 1

    # What the console now asks, in the same words it asks it in.
    unread = [
        row
        for row in body["offers"]
        if not row["reviewed"]
        and not row["dry_run"]
        and not row["handover_ack"]
        and (row["verdict"] == "unknown" or row["state"] == "needs_attention")
    ]
    assert len(unread) == 1, "the button belongs on the unreadable reply and nowhere else"


# ------------------------------------------------- 2. unread is a number of chats


def test_unread_counts_the_chats_not_the_messages_inside_them(data_dir) -> None:
    """A supergroup nobody reads must not become the account's headline figure."""
    with session_scope() as session:
        seller = SellerAccount(phone="447700900123", authorized=True, active=True, label="op")
        session.add(seller)
        session.flush()
        scan = ConversationScan(
            seller_account_id=seller.id, status=ConversationScanStatus.COMPLETED
        )
        session.add(scan)
        session.flush()
        # The shape of the real account: two enormous group chats and one buyer bot.
        for peer, kind, unread in (
            (1, "supergroup", 24_012),
            (2, "supergroup", 15_304),
            (3, "bot", 2),
            (4, "bot", 0),
        ):
            session.add(
                AccountConversation(
                    seller_account_id=seller.id,
                    scan_id=scan.id,
                    external_conversation_id=peer,
                    conversation_type=ConversationType(kind),
                    title=f"chat {peer}",
                    unread_count=unread,
                )
            )
        session.flush()
        dialogs = conversations.refresh_seller_dialogs(session, scan.id)

    assert dialogs is not None
    assert dialogs["unread"] == 39_318, "the total is kept — it is the tooltip"
    assert dialogs["unread_chats"] == 3, "and this is the one the screen shows"


def test_an_account_with_nothing_unread_says_so(data_dir) -> None:
    with session_scope() as session:
        seller = SellerAccount(phone="447700900124", authorized=True, active=True, label="op")
        session.add(seller)
        session.flush()
        scan = ConversationScan(
            seller_account_id=seller.id, status=ConversationScanStatus.COMPLETED
        )
        session.add(scan)
        session.flush()
        session.add(
            AccountConversation(
                seller_account_id=seller.id,
                scan_id=scan.id,
                external_conversation_id=1,
                conversation_type=ConversationType.BOT,
                title="quiet",
                unread_count=0,
            )
        )
        session.flush()
        dialogs = conversations.refresh_seller_dialogs(session, scan.id)

    assert dialogs is not None
    assert (dialogs["unread"], dialogs["unread_chats"]) == (0, 0)


# ------------------------------------------- 3. the warning stops eating the memo


def _sold_before(session, phone: str, notes: str | None) -> Account:
    """An account that was sold once, is back, and may carry a note of the operator's."""
    from app.server.infra.models import Sale

    seed_buyers(session)
    buyer = session.scalar(select(Buyer))
    account = session.scalar(select(Account).where(Account.phone == phone))
    if account is None:
        account = Account(phone=phone, country_iso="gb", vault_path="")
        session.add(account)
    account.notes = notes
    session.add(
        Sale(
            buyer_id=buyer.id,
            account_phone=phone,
            price_cents=40,
            sold_at=utcnow() - timedelta(days=3),
            source="app",
        )
    )
    session.flush()
    return account


def test_the_importers_warning_is_added_to_the_note_not_written_over_it(data_dir) -> None:
    """`account.notes = note` threw away what the operator had typed."""
    from app.server.services.importing import Importer

    with session_scope() as session:
        account = _sold_before(session, "447700900125", "hold for the Dhaka client")
        Importer._note_prior_handover(Importer, session, account)  # type: ignore[arg-type]
        session.flush()
        after = account.notes or ""

    assert "hold for the Dhaka client" in after, "the operator's own words survive"
    assert after.startswith("Handed over before:"), "and the warning leads, because it is news"


def test_importing_the_same_number_twice_does_not_stack_the_same_warning(data_dir) -> None:
    from app.server.services.importing import Importer

    with session_scope() as session:
        account = _sold_before(session, "447700900126", "keep")
        Importer._note_prior_handover(Importer, session, account)  # type: ignore[arg-type]
        session.flush()
        Importer._note_prior_handover(Importer, session, account)  # type: ignore[arg-type]
        session.flush()
        after = account.notes or ""

    assert after.count("Handed over before:") == 1, "the newer reading replaces the older"
    assert "keep" in after
