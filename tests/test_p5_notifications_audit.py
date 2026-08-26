"""The notification feed, and the activity log behind it.

Both are read-only views over facts the system already established. The tests below care
about two things: that the feed *orders by consequence* rather than by volume, and that the
audit log can actually be searched — an append-only record you cannot query is a file, not
a log.
"""

from __future__ import annotations

from datetime import timedelta

from app.server.domain.states import Availability, OfferState, Verdict
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import (
    Account,
    AuditEvent,
    Buyer,
    Offer,
    Proxy,
    QuarantineItem,
)
from app.server.services import notifications


def _unlock(client):
    response = client.post(
        "/api/v1/auth/unlock",
        json={"passphrase": "test-passphrase-123"},
        headers={"X-Requested-With": "tg-sell"},
    )
    assert response.status_code == 200


# ============================================================== notifications


def test_a_quiet_system_says_nothing(data_dir) -> None:
    """No stock, no problems — and, crucially, no invented ones. The only thing a fresh
    install is told is that it has no account connected yet, which is true."""
    with session_scope() as session:
        feed = [n for n in notifications.collect(session) if n["key"] != "no_seller"]
    assert feed == []


def test_sold_but_still_signed_in_outranks_everything(data_dir) -> None:
    """Severity is about money and irreversibility, not how many rows there are."""
    with session_scope() as session:
        buyer = Buyer(key="b", display_name="B", bot_handle="@b", peer_id=1)
        session.add(buyer)
        session.flush()

        # One account sold and not signed out.
        session.add(
            Offer(
                account_phone="998000000001",
                buyer_id=buyer.id,
                state=OfferState.SETTLED,
                verdict=Verdict.SOLD,
                sign_out_required=True,
                signed_out=False,
                # A real settled offer is not a dry run, and the alert deliberately ignores
                # dry runs now — nothing was ever handed over in one.
                dry_run=False,
            )
        )
        # Twenty quarantined files — far more numerous, far less urgent.
        for index in range(20):
            session.add(
                QuarantineItem(
                    reason="orphan_session",
                    filename=f"{index}.session",
                    stored_path=f"quarantine/{index}.session",
                )
            )

    with session_scope() as session:
        feed = notifications.collect(session)

    assert feed[0]["key"] == "sold_not_signed_out"
    assert feed[0]["severity"] == "critical"
    keys = [notice["key"] for notice in feed]
    assert keys.index("sold_not_signed_out") < keys.index("quarantine")


def test_every_notice_names_a_screen_that_can_act_on_it(data_dir) -> None:
    """A notification you cannot act on is a worry with no exit."""
    with session_scope() as session:
        session.add(
            QuarantineItem(
                reason="orphan_session",
                filename="a.session",
                stored_path="quarantine/a.session",
            )
        )
        session.add(Proxy(kind="socks5", host="x.invalid", port=1, health="dead"))

    with session_scope() as session:
        feed = notifications.collect(session)

    assert feed, "expected some notices"
    for notice in feed:
        assert notice["to"].startswith("/"), notice
        assert notice["title"] and notice["detail"], notice


def test_a_2fa_gap_is_only_reported_for_stock_that_could_be_sold(data_dir) -> None:
    """An unverified account with a 2FA gap is not urgent; a sellable one is, because the
    sale fails halfway and the buyer has already been told a number."""
    with session_scope() as session:
        session.add(
            Account(
                phone="998000000010",
                availability=Availability.UNVERIFIED,
                twofa_present=True,
                twofa_password_enc=None,
                vault_path="x",
            )
        )

    with session_scope() as session:
        assert not any(n["key"] == "twofa_gap" for n in notifications.collect(session))

    with session_scope() as session:
        session.add(
            Account(
                phone="998000000011",
                availability=Availability.SELLABLE,
                twofa_present=True,
                twofa_password_enc=None,
                vault_path="y",
            )
        )

    with session_scope() as session:
        gap = [n for n in notifications.collect(session) if n["key"] == "twofa_gap"]

    assert len(gap) == 1
    assert gap[0]["count"] == 1


def test_the_notifications_endpoint_needs_an_unlocked_session(client) -> None:
    assert client.get("/api/v1/notifications").status_code in (401, 403)


def test_the_notifications_endpoint_returns_the_feed(client) -> None:
    _unlock(client)
    rows = client.get("/api/v1/notifications").json()
    assert isinstance(rows, list)
    for row in rows:
        assert set(row) >= {"key", "severity", "title", "detail", "to", "count"}
        assert row["severity"] in ("critical", "warning", "info")


# =============================================================== activity log


def _seed_events(count: int = 12) -> None:
    with session_scope() as session:
        for index in range(count):
            session.add(
                AuditEvent(
                    at=utcnow() - timedelta(minutes=index),
                    actor="operator" if index % 2 else "scheduler",
                    action="vault.unlocked" if index % 3 else "price.updated",
                    entity_type="vault" if index % 3 else "buyer",
                    entity_id=f"entity-{index}",
                    after={"index": index},
                )
            )


def test_the_log_is_paged_newest_first(client) -> None:
    _unlock(client)
    _seed_events(12)

    first = client.get("/api/v1/audit", params={"page_size": 5}).json()
    assert first["page_size"] == 5
    assert len(first["items"]) == 5
    assert first["total"] >= 12

    times = [row["at"] for row in first["items"]]
    assert times == sorted(times, reverse=True), "newest first"

    second = client.get("/api/v1/audit", params={"page_size": 5, "page": 2}).json()
    assert {row["id"] for row in first["items"]}.isdisjoint({row["id"] for row in second["items"]})


def test_the_log_can_be_searched_and_filtered(client) -> None:
    _unlock(client)
    _seed_events(12)

    by_actor = client.get("/api/v1/audit", params={"actor": "scheduler"}).json()
    assert by_actor["items"], "expected scheduler rows"
    assert {row["actor"] for row in by_actor["items"]} == {"scheduler"}

    by_entity = client.get("/api/v1/audit", params={"entity": "buyer"}).json()
    assert {row["entity_type"] for row in by_entity["items"]} == {"buyer"}

    searched = client.get("/api/v1/audit", params={"q": "entity-3"}).json()
    assert searched["total"] == 1
    assert searched["items"][0]["entity_id"] == "entity-3"


def test_the_actions_list_offers_only_actions_that_exist(client) -> None:
    """Offering a filter choice that matches nothing is a small lie the operator has to
    test to disprove."""
    _unlock(client)
    _seed_events(6)

    actions = client.get("/api/v1/audit/actions").json()
    assert actions == sorted(actions)
    for action in actions:
        found = client.get("/api/v1/audit", params={"action": action}).json()
        assert found["total"] > 0, action


def test_the_log_respects_a_date_window(client) -> None:
    _unlock(client)
    with session_scope() as session:
        session.add(AuditEvent(at=utcnow() - timedelta(days=30), action="old.event"))
        session.add(AuditEvent(at=utcnow(), action="new.event"))

    recent = client.get(
        "/api/v1/audit",
        params={"from_": (utcnow() - timedelta(days=1)).isoformat()},
    ).json()

    actions = {row["action"] for row in recent["items"]}
    assert "new.event" in actions
    assert "old.event" not in actions
