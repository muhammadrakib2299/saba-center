"""Profile as an account-management centre: seller health, roles, sync runs, seller scans.

Every Telegram call goes through the fake gateway — the whole point of finishing the seller
half of the port. Nothing here signs anything out, and a test asserts it.
"""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import select

from app.server.domain.states import SellerRole, SyncRunStatus
from app.server.infra.db import session_scope
from app.server.infra.models import (
    AuditEvent,
    Base,
    Buyer,
    BuyerChannel,
    SellerAccount,
    SyncRun,
)
from app.server.infra.telegram import VerifyOutcome, set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.infra.telegram.gateway import ChatMessage, DialogMeta
from app.server.worker import run_once

CSRF = {"X-Requested-With": "tg-sell"}


@pytest.fixture()
def fake_gateway(data_dir):
    fake = FakeGateway()
    set_gateway(fake)
    yield fake
    set_gateway(None)


def _connect(phone: str, **kwargs) -> None:
    """Insert an already-connected seller row directly — the login flow is tested in P4."""
    with session_scope() as session:
        session.add(SellerAccount(phone=phone, authorized=True, active=True, label="op", **kwargs))


def _unlock(client) -> None:
    assert (
        client.post(
            "/api/v1/auth/unlock", json={"passphrase": "test-passphrase-123"}, headers=CSRF
        ).status_code
        == 200
    )


def _drain_scan(client, phone: str) -> dict:
    """Run the worker until the scan settles.

    Polls the *status* rather than ``run_once()``'s return, because the ``client`` fixture's
    own background worker may have leased the task — in which case ``run_once()`` returns False
    (nothing claimable) while the scan is still running. Each ``client.get`` pumps that worker,
    so the status reliably reaches a terminal state either way. Deterministic under the
    full-suite ordering, where a fixed ``run_once`` count raced (TODO §48).
    """
    for _ in range(60):
        run_once()
        scan = client.get(f"/api/v1/sellers/{phone}/conversation-scan").json()
        if scan["status"] in ("completed", "failed", "cancelled"):
            return scan
    return client.get(f"/api/v1/sellers/{phone}/conversation-scan").json()


def _six() -> list[DialogMeta]:
    return [
        DialogMeta(peer_id=1, is_user=True),
        DialogMeta(peer_id=2, is_user=True, is_bot=True),
        DialogMeta(peer_id=3, is_group=True),
        DialogMeta(peer_id=4, is_supergroup=True),
        DialogMeta(peer_id=5, is_channel=True),
        DialogMeta(peer_id=6),
    ]


# ------------------------------------------------------------------ health sweep


def test_health_sweep_refreshes_a_live_account_and_writes_a_run(fake_gateway) -> None:
    from app.server.services.seller_health import sweep

    _connect("447700900123")
    fake_gateway.set_seller(
        "447700900123",
        dialogs={"total": 9, "bots": 3, "groups": 2, "channels": 1},
        photo=b"jpeg-bytes",
    )

    result = asyncio.run(sweep())
    assert result == {"checked": 1, "updated": 1, "failed": 0}

    with session_scope() as session:
        row = session.scalar(select(SellerAccount).where(SellerAccount.phone == "447700900123"))
        assert row.authorized is True
        assert row.last_error is None
        assert row.last_check_at is not None
        assert row.dialogs["total"] == 9
        assert row.has_photo is True
        run = session.scalar(select(SyncRun).where(SyncRun.kind == "seller_health"))
        assert run.status is SyncRunStatus.COMPLETED
        assert run.target_type == "all"
        assert (run.discovered, run.processed, run.updated) == (1, 1, 1)
        assert run.next_run_at is not None


def test_health_sweep_deauthorises_a_dead_session_but_never_signs_out(fake_gateway) -> None:
    from app.server.services.seller_health import sweep

    _connect("447700900123")
    fake_gateway.set_seller("447700900123", outcome=VerifyOutcome.DEAD, detail="auth key gone")

    asyncio.run(sweep())

    with session_scope() as session:
        row = session.scalar(select(SellerAccount).where(SellerAccount.phone == "447700900123"))
        assert row.authorized is False, "a dead session is no longer connected"
        assert row.last_error and "reconnect" in row.last_error.lower()
    assert fake_gateway.logged_out == [], "reading health never signs an account out"


def test_the_recurring_sweep_is_whoami_only_after_the_first_snapshot(fake_gateway) -> None:
    """A snapshot enumerates up to 500 dialogs; doing that every 15 minutes earns a flood
    wait (§49 E). The face and counts are taken once, then the sweep is whoami only."""
    from app.server.services.seller_health import sweep

    _connect("447700900123")
    fake_gateway.set_seller("447700900123", dialogs={"total": 9}, photo=b"jpeg")

    asyncio.run(sweep())  # first pass: whoami + snapshot (dialogs_at was None)
    assert ("snapshot", "447700900123") in fake_gateway.seller_calls

    fake_gateway.seller_calls.clear()
    asyncio.run(sweep())  # second pass: whoami only
    kinds = {kind for kind, _ in fake_gateway.seller_calls}
    assert "whoami" in kinds
    assert "snapshot" not in kinds, "the recurring sweep must not re-enumerate dialogs"


def test_health_sweep_never_demotes_on_an_unreachable_exit(fake_gateway) -> None:
    """A proxy outage is not a sign-out — the account stays authorised, with the reason noted."""
    from app.server.services.seller_health import sweep

    _connect("447700900123")
    fake_gateway.set_seller("447700900123", outcome=VerifyOutcome.UNREACHABLE, detail="proxy down")

    asyncio.run(sweep())

    with session_scope() as session:
        row = session.scalar(select(SellerAccount).where(SellerAccount.phone == "447700900123"))
        assert row.authorized is True, "unreachable never demotes"
        assert row.last_error and "reach" in row.last_error.lower()


# ------------------------------------------------------------------ roles / failover


def test_sellers_for_filters_by_role_and_skips_paused_and_dead(fake_gateway) -> None:
    from app.server.services.price_sync import sellers_for

    _connect("111", role=SellerRole.PRICES)
    _connect("222", role=SellerRole.OFFERS)
    _connect("333", role=SellerRole.BOTH)
    with session_scope() as session:
        session.add(SellerAccount(phone="444", authorized=True, active=False, role=SellerRole.BOTH))
        session.add(SellerAccount(phone="555", authorized=False, active=True, role=SellerRole.BOTH))

    with session_scope() as session:
        prices = {s.phone for s in sellers_for(session, SellerRole.PRICES)}
        offers = {s.phone for s in sellers_for(session, SellerRole.OFFERS)}
    assert prices == {"111", "333"}, "prices-capable = prices + both, not paused/dead"
    assert offers == {"222", "333"}


# ------------------------------------------------------------------ sync now + runs


def test_sync_now_records_a_per_account_run_visible_in_history(client, fake_gateway) -> None:
    _connect("447700900123")
    fake_gateway.set_seller("447700900123", dialogs={"total": 4})
    _unlock(client)

    accepted = client.post("/api/v1/sellers/447700900123/sync", headers=CSRF)
    assert accepted.status_code == 202
    for _ in range(20):
        if not run_once():
            break

    runs = client.get("/api/v1/sellers/447700900123/sync-runs").json()
    assert runs["total"] >= 1
    seller_runs = [r for r in runs["items"] if r["target_type"] == "seller"]
    assert seller_runs and seller_runs[0]["kind"] == "seller_health"
    assert seller_runs[0]["status"] == "completed"


# ------------------------------------------------------------------ patch / state


def test_patch_changes_label_role_and_pause(client, fake_gateway) -> None:
    _connect("447700900123")
    _unlock(client)

    body = {"label": "TR desk", "role": "prices", "active": False}
    updated = client.patch("/api/v1/sellers/447700900123", json=body, headers=CSRF).json()
    assert updated["label"] == "TR desk"
    assert updated["role"] == "prices"
    assert updated["active"] is False
    assert updated["state"] == "paused"


def test_derived_state_reads_the_four_facts(client, fake_gateway) -> None:
    _connect("111")  # authorized + active, never checked -> connected
    with session_scope() as session:
        session.add(SellerAccount(phone="222", authorized=True, active=False))
        session.add(SellerAccount(phone="333", authorized=False, active=False))
    _unlock(client)

    states = {r["phone"]: r["state"] for r in client.get("/api/v1/sellers").json()}
    assert states["111"] == "connected"
    assert states["222"] == "paused"
    assert states["333"] == "needs_reconnect"


# ------------------------------------------------------------------ seller conversation scan


def test_seller_conversation_scan_end_to_end(client, fake_gateway) -> None:
    _connect("447700900123")
    fake_gateway.set_seller("447700900123", conversations=_six())
    _unlock(client)

    accepted = client.post(
        "/api/v1/sellers/447700900123/conversation-scan", json={"store_details": True}, headers=CSRF
    )
    assert accepted.status_code == 202
    # Queued — a background worker may already be running it, so accept any non-terminal state.
    assert client.get("/api/v1/sellers/447700900123/conversation-scan").json()["status"] in (
        "pending",
        "running",
        "completed",
    )

    scan = _drain_scan(client, "447700900123")
    assert scan["status"] == "completed"
    assert scan["total_conversations"] == 6
    assert scan["seller_account_id"] is not None
    assert scan["account_id"] is None

    convs = client.get("/api/v1/sellers/447700900123/conversations").json()
    assert convs["total"] == 6
    kinds = sorted(row["conversation_type"] for row in convs["items"])
    assert kinds == ["bot", "channel", "group", "person", "supergroup", "unknown"]

    # The scan also shows up as a sync run in the account's history.
    runs = client.get("/api/v1/sellers/447700900123/sync-runs").json()
    assert any(
        r["kind"] == "seller_conversations" and r["status"] == "completed" for r in runs["items"]
    )


def test_seller_conversation_scan_double_click_is_a_conflict(client, fake_gateway) -> None:
    _connect("447700900123")
    fake_gateway.set_seller("447700900123", conversations=_six())
    _unlock(client)

    first = client.post("/api/v1/sellers/447700900123/conversation-scan", json={}, headers=CSRF)
    second = client.post("/api/v1/sellers/447700900123/conversation-scan", json={}, headers=CSRF)
    assert first.status_code == 202
    assert second.status_code == 409


def test_seller_conversations_search_and_type_filter(client, fake_gateway) -> None:
    _connect("447700900123")
    fake_gateway.set_seller(
        "447700900123",
        conversations=[
            DialogMeta(peer_id=1, is_user=True, is_bot=True, title="TG-Lion", username="tglion"),
            DialogMeta(peer_id=2, is_channel=True, title="Lion prices", username="lionprices"),
            DialogMeta(peer_id=3, is_group=True, title="Sellers chat"),
        ],
    )
    _unlock(client)
    client.post(
        "/api/v1/sellers/447700900123/conversation-scan", json={"store_details": True}, headers=CSRF
    )
    assert _drain_scan(client, "447700900123")["status"] == "completed"

    only_bots = client.get(
        "/api/v1/sellers/447700900123/conversations", params={"type": "bot"}
    ).json()
    assert only_bots["total"] == 1 and only_bots["items"][0]["title"] == "TG-Lion"

    found = client.get("/api/v1/sellers/447700900123/conversations", params={"q": "prices"}).json()
    assert found["total"] == 1 and found["items"][0]["title"] == "Lion prices"


# ------------------------------------------------------------------ photo


def test_photo_is_a_real_404_when_there_is_none(client, fake_gateway) -> None:
    _connect("447700900123")
    _unlock(client)
    assert client.get("/api/v1/sellers/447700900123/photo").status_code == 404


# ------------------------------------------------------------------ price sync records a run


def test_price_sync_records_a_run_and_reads_the_three_day_window(fake_gateway) -> None:
    from app.server.infra.telegram import Message
    from app.server.services.price_sync import sync_all

    _connect("447700900123")
    with session_scope() as session:
        buyer = Buyer(
            key="tglion",
            display_name="TG-Lion",
            bot_handle="@tglion",
            peer_id=555,
            commands={"prices": "/list"},
            active=True,
        )
        session.add(buyer)
        session.flush()
        session.add(
            BuyerChannel(buyer_id=buyer.id, channel_peer_id=777, title="prices", active=True)
        )

    fake_gateway.add_chat(555, handle="@tglion", replies={"/list": ["🇺🇿+998–UZ: 0.40$"]})
    channel = fake_gateway.add_chat(777, handle="@lionprices")
    channel.history.append(Message(id=1, peer_id=777, text="🇷🇺+7–RU: 1.40$", at=""))

    report = asyncio.run(sync_all(actor="test"))
    assert report.parsed >= 1
    assert fake_gateway.logged_out == []

    with session_scope() as session:
        run = session.scalar(select(SyncRun).where(SyncRun.kind == "price_sync"))
        assert run is not None
        assert run.status is SyncRunStatus.COMPLETED
        assert run.target_type == "seller"
        assert run.target_id == "447700900123"


def test_a_buyer_names_the_connected_accounts_that_can_reach_it(client, fake_gateway) -> None:
    """The Buyers screen's source line is observed, not configured.

    A buyer is pinned by ``peer_id``; a connected account's scan records the peer ids that
    account can see. Their intersection is the only honest answer to "where did this buyer's
    data come from" — and with several accounts connected it is the difference between one
    buyer card and three duplicates.
    """
    with session_scope() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == "tg_get2"))
        peer_id, buyer_key = buyer.peer_id, buyer.key
    assert peer_id, "the seeded buyer is pinned by peer id"

    _connect("447700900123")
    fake_gateway.set_seller(
        "447700900123",
        conversations=[
            DialogMeta(
                peer_id=peer_id, is_user=True, is_bot=True, title="TG GET", username="tg_get2_bot"
            ),
            DialogMeta(peer_id=peer_id + 1000, is_channel=True, title="Something else"),
        ],
    )
    _unlock(client)

    # Before any scan the honest answer is "no proven route", not "every account".
    before = client.get("/api/v1/buyers").json()
    assert next(b for b in before if b["key"] == buyer_key)["sources"] == []

    client.post(
        "/api/v1/sellers/447700900123/conversation-scan", json={"store_details": True}, headers=CSRF
    )
    assert _drain_scan(client, "447700900123")["status"] == "completed"

    after = client.get("/api/v1/buyers").json()
    reached = next(b for b in after if b["key"] == buyer_key)
    assert [source["phone"] for source in reached["sources"]] == ["447700900123"]
    assert reached["sources"][0]["label"] == "op"
    # The channel it also saw is not a buyer, so it adds no source anywhere.
    assert all(not b["sources"] for b in after if b["key"] != buyer_key), (
        "only the buyer whose peer id was seen gains a source"
    )


def test_first_sync_queues_the_tasks_that_make_an_account_useful(client, fake_gateway) -> None:
    """Connecting an account used to leave it inert until someone found the Sync button. The
    books pull comes last, so the scan above has recorded this account's routes to the buyers
    before we try to read its books through them."""
    _connect("447700900123")
    fake_gateway.set_seller("447700900123", conversations=_six())
    _unlock(client)

    started = client.post("/api/v1/sellers/447700900123/first-sync", headers=CSRF)
    assert started.status_code == 202
    tasks = started.json()["tasks"]
    assert [task["kind"] for task in tasks] == [
        "seller_sync",
        "seller_conversation_scan",
        "seller_history_sync",
        "sync_prices_all",
        "sync_buyer_books",
    ]

    # Status is correlated by the ids POST handed back — never by "the most recent of that
    # kind", which would happily report the hourly price pull as this account's first sync.
    ids = ",".join(str(task["id"]) for task in tasks)
    live = client.get("/api/v1/sellers/447700900123/first-sync", params={"tasks": ids}).json()
    assert [task["id"] for task in live["tasks"]] == [task["id"] for task in tasks]

    for _ in range(30):
        if not run_once(owner="first-sync-test"):
            break
    done = client.get("/api/v1/sellers/447700900123/first-sync", params={"tasks": ids}).json()
    assert [task["state"] for task in done["tasks"]] == ["done"] * 5

    # And the account is genuinely no longer inert: its chats are known.
    assert client.get("/api/v1/sellers/447700900123/conversations").json()["total"] == 6


def test_first_sync_status_without_ids_is_empty_rather_than_a_guess(client) -> None:
    _connect("447700900123")
    _unlock(client)
    assert client.get("/api/v1/sellers/447700900123/first-sync").json()["tasks"] == []


def _scan_one_bot(client, fake_gateway, phone: str = "447700900123") -> dict:
    """Connect, scan one bot chat with real-looking counts, and return its stored row."""
    _connect(phone)
    fake_gateway.set_seller(
        phone,
        conversations=[
            DialogMeta(
                peer_id=77,
                is_user=True,
                is_bot=True,
                title="TG GET",
                username="tg_get2_bot",
                unread_count=2,
            ),
            DialogMeta(
                peer_id=78, is_supergroup=True, title="Sellers", participants=1200, unread_count=0
            ),
        ],
    )
    _unlock(client)
    client.post(
        f"/api/v1/sellers/{phone}/conversation-scan", json={"store_details": True}, headers=CSRF
    )
    assert _drain_scan(client, phone)["status"] == "completed"
    rows = client.get(f"/api/v1/sellers/{phone}/conversations").json()["items"]
    return next(row for row in rows if row["title"] == "TG GET")


def test_the_scan_keeps_member_and_unread_counts(client, fake_gateway) -> None:
    """Telethon reported both on every dialog; the scan had been throwing them away."""
    bot = _scan_one_bot(client, fake_gateway)
    assert bot["unread_count"] == 2 and bot["member_count"] is None
    rows = client.get("/api/v1/sellers/447700900123/conversations").json()["items"]
    group = next(row for row in rows if row["title"] == "Sellers")
    assert group["member_count"] == 1200 and group["unread_count"] == 0


def test_reading_a_conversation_is_live_and_stores_nothing(client, fake_gateway) -> None:
    """The one place message content crosses the API — and it must not land anywhere."""
    bot = _scan_one_bot(client, fake_gateway)
    fake_gateway.chat(77).messages = [
        ChatMessage(id=1, at="2026-08-27T10:00:00Z", outgoing=True, text="/cap xq7731"),
        ChatMessage(
            id=2, at="2026-08-27T10:00:05Z", sender="TG GET", text="🇸🇾SY +963 → $0.55 xq7731"
        ),
        ChatMessage(
            id=3, at="2026-08-27T10:01:00Z", sender="TG GET", media="photo", text="receipt"
        ),
    ]
    base = f"/api/v1/sellers/447700900123/conversations/{bot['id']}/messages"

    page = client.get(base)
    assert page.status_code == 200
    assert page.headers["cache-control"] == "no-store"
    body = page.json()
    assert body["title"] == "TG GET"
    assert [m["id"] for m in body["items"]] == [3, 2, 1], "newest first"
    assert body["items"][1]["text"] == "🇸🇾SY +963 → $0.55 xq7731"
    assert body["items"][0]["media"] == "photo"
    assert body["items"][2]["outgoing"] is True
    assert body["has_more"] is False

    # Search is Telegram's, and older pages are addressed by message id.
    assert [m["id"] for m in client.get(base, params={"q": "CAP"}).json()["items"]] == [1]
    older = client.get(base, params={"before": 3, "limit": 1}).json()
    assert [m["id"] for m in older["items"]] == [2] and older["has_more"] is True

    with session_scope() as session:
        # Three reads, on the record — as counts, never as text.
        reads = session.scalars(
            select(AuditEvent).where(AuditEvent.action == "seller.conversation_read")
        ).all()
        assert len(reads) == 3
        assert all("xq7731" not in repr(event.after) for event in reads)
        # And nothing, in any table, carries what the messages said.
        for table in Base.metadata.sorted_tables:
            for row in session.execute(table.select()).all():
                # A sentinel, not a real-looking value: `/cap` is TG GET's configured
                # price command and lives in `buyers` legitimately.
                assert "xq7731" not in repr(row), f"message text found in {table.name}"


def test_a_conversation_cannot_be_read_through_another_account(client, fake_gateway) -> None:
    bot = _scan_one_bot(client, fake_gateway)
    _connect("447700900999")
    fake_gateway.set_seller("447700900999")
    other = client.get(f"/api/v1/sellers/447700900999/conversations/{bot['id']}/messages")
    assert other.status_code == 404
    # And the read never reached Telegram.
    assert not any(call[0] == "read" and call[1] == "447700900999" for call in fake_gateway.calls)
