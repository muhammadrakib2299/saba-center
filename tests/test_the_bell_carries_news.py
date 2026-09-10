"""The bell carries news; the pages carry states (D65).

The feed used to be states only — *fifty-nine numbers could not become accounts*, *thirteen
tasks gave up*, *thirty-seven sales inside their window* — rebuilt every minute and marked new
whenever a count moved, so the operator opened the bell to five permanent worries and "3 new"
every hour, and asked why. Now an item is either a **state** (standing until fixed, the page's
to fix, never news) or an **event** (something that happened, with a time, listed for two
days). These tests hold the events, the one state that was missing, and the line between them.
"""

from __future__ import annotations

from datetime import timedelta

from app.server.domain.states import Availability, OfferState, RunState, Verdict
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import (
    Account,
    AuditEvent,
    Buyer,
    ImportRun,
    Offer,
    PriceAlert,
    Sale,
    SellRun,
)
from app.server.services import notifications

CSRF = {"X-Requested-With": "tg-sell"}


def _buyer(session, key: str = "b", name: str = "B") -> Buyer:
    buyer = Buyer(key=key, display_name=name, bot_handle=f"@{key}", peer_id=len(key) * 1000 + 7)
    session.add(buyer)
    session.flush()
    return buyer


def _news(session) -> list[dict]:
    return [n for n in notifications.collect(session) if n["kind"] == "event"]


def _states(session) -> dict[str, dict]:
    return {n["key"]: n for n in notifications.collect(session) if n["kind"] == "state"}


def _unlock(client) -> None:
    response = client.post(
        "/api/v1/auth/unlock", json={"passphrase": "test-passphrase-123"}, headers=CSRF
    )
    assert response.status_code == 200


# ------------------------------------------------------------------------------- events


def test_a_finished_run_is_news_and_a_rehearsal_is_not(data_dir) -> None:
    with session_scope() as session:
        buyer = _buyer(session, "tglion", "TG-LioN")
        run = SellRun(
            buyer_id=buyer.id,
            state=RunState.COMPLETED,
            dry_run=False,
            offered=3,
            failed=1,
            stop_reason="completed",
            ended_at=utcnow() - timedelta(minutes=5),
        )
        rehearsal = SellRun(
            buyer_id=buyer.id, state=RunState.COMPLETED, dry_run=True, offered=1, ended_at=utcnow()
        )
        session.add_all([run, rehearsal])
        session.flush()
        offer = Offer(
            run_id=run.id,
            account_phone="998000000001",
            buyer_id=buyer.id,
            state=OfferState.SETTLED,
            verdict=Verdict.UNKNOWN,
            sign_out_required=True,
            signed_out=True,
        )
        session.add(offer)
        session.flush()
        session.add(
            Sale(
                offer_id=offer.id,
                buyer_id=buyer.id,
                account_phone=offer.account_phone,
                price_cents=40,
                verification_deadline_at=utcnow() + timedelta(hours=1),
            )
        )
        session.flush()
        run_id, rehearsal_id = run.id, rehearsal.id
        news = _news(session)

    runs = [n for n in news if n["key"].startswith("run:")]
    assert [n["key"] for n in runs] == [f"run:{run_id}"], "the dry run is not news"
    (item,) = runs
    assert item["title"] == f"Run #{run_id} to TG-LioN finished"
    assert item["to"] == f"/inventory?run={run_id}" and item["at"] is not None
    assert "3 offered" in item["detail"] and "1 booked ($0.40)" in item["detail"]
    assert "1 failed" in item["detail"]
    assert item["severity"] == "warning", "a run with a failure is worth a second look"
    assert f"run:{rehearsal_id}" not in {n["key"] for n in news}


def test_a_refusal_after_the_hand_over_is_news_per_buyer_and_names_the_numbers(data_dir) -> None:
    with session_scope() as session:
        buyer = _buyer(session, "tg_get2", "TG GET")
        # One clock reading for both: two `utcnow()` calls a microsecond apart made CI's
        # Linux list the later one first, which is right — newest first, then by id.
        refused_at = utcnow() - timedelta(hours=3)
        for phone in ("447000000001", "447000000002"):
            session.add(
                Sale(
                    buyer_id=buyer.id,
                    account_phone=phone,
                    price_cents=40,
                    rejected_at=refused_at,
                )
            )
        session.flush()
        (item,) = [n for n in _news(session) if n["key"] == "refused:tg_get2"]

    assert item["title"] == "TG GET refused 2 account(s) after the hand-over"
    assert "+447000000001, +447000000002" in item["detail"]
    assert item["severity"] == "warning" and item["to"] == "/sales" and item["count"] == 2


def test_money_that_landed_is_news_and_a_buyer_that_names_no_amount_reads_confirmed(
    data_dir,
) -> None:
    with session_scope() as session:
        lion = _buyer(session, "tglion", "TG-LioN")
        star = _buyer(session, "star", "BOT - STAR")
        credited_at = utcnow() - timedelta(hours=2)
        for cents in (40, 45, 60):
            session.add(
                Sale(
                    buyer_id=lion.id,
                    account_phone=f"9980000000{cents}",
                    price_cents=cents,
                    verified_at=credited_at,
                )
            )
        session.add(
            Sale(
                buyer_id=star.id,
                account_phone="998000000099",
                price_cents=0,
                price_source="unstated",
                verified_at=utcnow() - timedelta(hours=1),
            )
        )
        session.flush()
        by_key = {n["key"]: n for n in _news(session)}

    assert by_key["credited:tglion"]["title"] == "TG-LioN credited $1.45"
    assert by_key["credited:tglion"]["detail"] == "3 sale(s) verified."
    assert by_key["credited:tglion"]["severity"] == "info"
    assert by_key["credited:star"]["title"] == "BOT - STAR confirmed 1 sale(s)"
    assert "No amount named" in by_key["credited:star"]["detail"]


def test_an_import_is_news_and_a_quarantine_makes_it_worth_a_look(data_dir) -> None:
    with session_scope() as session:
        session.add(
            ImportRun(
                source_path=r"D:\Deepseek\AC files",
                finished_at=utcnow() - timedelta(minutes=30),
                found_pairs=17,
                imported=14,
                quarantined=3,
            )
        )
        session.add(
            ImportRun(
                source_path="/deliveries/Batch-07",
                finished_at=utcnow() - timedelta(minutes=10),
                found_pairs=28,
                imported=28,
            )
        )
        session.flush()
        imports = [n for n in _news(session) if n["key"].startswith("import:")]

    assert [n["title"] for n in imports] == [
        "Import finished — 28 taken in",
        "Import finished — 14 taken in",
    ], "newest first"
    clean, batch8 = imports
    assert clean["severity"] == "info" and clean["detail"].startswith("Batch-07: 28 pair(s)")
    assert batch8["severity"] == "warning"
    assert batch8["detail"] == "AC files: 17 pair(s) — 14 imported, 3 could not become accounts."
    assert batch8["to"] == "/imports"


def test_numbers_telegram_refused_are_news_with_the_reason(data_dir) -> None:
    with session_scope() as session:
        refused_at = utcnow() - timedelta(hours=1)
        for phone, reason in (
            ("447000000001", "dead_session"),
            ("447000000002", "dead_session"),
            ("447000000003", "banned_account"),
        ):
            session.add(
                AuditEvent(
                    at=refused_at,
                    actor="worker",
                    action="account.rejected",
                    entity_type="account",
                    entity_id=phone,
                    after={"reason": reason, "result": "dead"},
                )
            )
        session.flush()
        (item,) = [n for n in _news(session) if n["key"] == "left_inventory"]

    # The words and the destination both moved with **D69**: a refusal no longer takes the row
    # out of inventory, so *"left inventory"* stopped being true and *"cannot be sold"* is what
    # it always meant, and there is now a row to open — on Inventory, not on Imports.
    #
    # `key` is still `left_inventory`. It is an identifier, not a sentence: the browser stores
    # dismissals against it, and renaming it would quietly un-dismiss every notice an operator
    # has already dealt with.
    assert item["title"] == "3 number(s) cannot be sold — Telegram refused them"
    assert "2 no authorisation, 1 banned" in item["detail"]
    assert item["phones"] == ["447000000001", "447000000002", "447000000003"]
    assert item["to"] == "/inventory?disposition=dead"


def test_a_price_cut_is_news_and_louder_where_we_hold_stock(data_dir) -> None:
    with session_scope() as session:
        buyer = _buyer(session, "tglion", "TG-LioN")
        session.add(
            Account(
                phone="34600000001",
                country_iso="es",
                availability=Availability.SELLABLE,
                vault_path="x",
            )
        )
        for iso, hours_ago in (("es", 2), ("de", 1)):
            session.add(
                PriceAlert(
                    buyer_id=buyer.id,
                    country_iso=iso,
                    code="price_drop",
                    detail="fell",
                    from_cents=100,
                    to_cents=70,
                    created_at=utcnow() - timedelta(hours=hours_ago),
                )
            )
        session.flush()
        drops = [n for n in _news(session) if n["key"].startswith("price_drop:")]

    assert [n["title"] for n in drops] == [
        "TG-LioN cut Germany $1.00 → $0.70",
        "TG-LioN cut Spain $1.00 → $0.70",
    ]
    germany, spain = drops
    assert germany["severity"] == "info" and germany["detail"] == "No stock there."
    assert spain["severity"] == "warning" and spain["detail"] == "1 sellable there."


def test_news_older_than_two_days_is_the_activity_logs_not_the_bells(data_dir) -> None:
    with session_scope() as session:
        buyer = _buyer(session)
        session.add(
            SellRun(
                buyer_id=buyer.id,
                state=RunState.COMPLETED,
                dry_run=False,
                offered=1,
                ended_at=utcnow() - timedelta(days=3),
            )
        )
        session.add(
            Sale(
                buyer_id=buyer.id,
                account_phone="998000000001",
                price_cents=40,
                verified_at=utcnow() - timedelta(days=3),
            )
        )
        session.flush()
        assert _news(session) == []


# ------------------------------------------------------------------------------- states


def test_money_inside_its_window_is_a_quiet_state_and_money_past_it_is_not(data_dir) -> None:
    with session_scope() as session:
        buyer = _buyer(session)
        session.add(
            Sale(
                buyer_id=buyer.id,
                account_phone="998000000001",
                price_cents=40,
                verification_deadline_at=utcnow() + timedelta(hours=5),
            )
        )
        session.add(
            Sale(
                buyer_id=buyer.id,
                account_phone="998000000002",
                price_cents=60,
                verification_deadline_at=utcnow() - timedelta(hours=5),
            )
        )
        session.add(
            Sale(
                buyer_id=buyer.id,
                account_phone="998000000003",
                price_cents=80,
                verification_deadline_at=utcnow() - timedelta(hours=5),
                blocked_at=utcnow() - timedelta(hours=6),
            )
        )
        session.flush()
        states = _states(session)

    waiting = states["awaiting_verification"]
    assert waiting["severity"] == "info" and waiting["count"] == 1, "a wait, not a worry"
    overdue = states["sales_overdue"]
    assert overdue["severity"] == "warning" and overdue["count"] == 1
    assert overdue["detail"].startswith("1 sale(s) worth $0.60 are past the window")
    assert overdue["to"] == "/sales"
    # The blocked one is neither: the buyer said why, and the Sales page names it.


def test_every_standing_notice_says_so_and_the_endpoint_carries_the_kind(data_dir, client) -> None:
    with session_scope() as session:
        buyer = _buyer(session)
        session.add(
            SellRun(
                buyer_id=buyer.id,
                state=RunState.COMPLETED,
                dry_run=False,
                offered=1,
                ended_at=utcnow(),
            )
        )
        session.flush()
        feed = notifications.collect(session)
    assert {n["kind"] for n in feed} <= {"state", "event"}
    assert all(n["at"] is not None for n in feed if n["kind"] == "event"), "news has a time"
    states = [n for n in feed if n["kind"] == "state"]
    events = [n for n in feed if n["kind"] == "event"]
    assert feed == states + events, "states first, worst first; then the news, newest first"

    _unlock(client)
    rows = client.get("/api/v1/notifications").json()
    assert {row["kind"] for row in rows} == {"state", "event"}
