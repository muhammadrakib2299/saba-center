"""Import → verify → price → sell → sign out → get paid, through the real HTTP API.

Every other test in this suite exercises one service. This one walks the path the operator
actually walks, over HTTP, with the worker draining the queue between steps — because the
defects that hurt live *between* the pieces, and each piece passing says nothing about the
seam. Three of the four criticals in the 2026-08-26 audit were seams.

Nothing here reaches Telegram: the gateway is the in-memory fake, and the vault is a
throwaway directory.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from app.server import worker
from app.server.domain.states import Availability
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, Offer, Sale, SaleAdjustment
from app.server.infra.telegram import VerifyOutcome, set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.services import safety
from tests.conftest import TGGET_PEER, make_pair

PHONE = "963969457613"  # Syrian; TG GET pays most for SY (BUYERS.md §6)
HEADERS = {"X-Requested-With": "tg-sell"}

CAP = "🇸🇾SY +963 → $0.55\n🇪🇸ES +34 → $0.75"
RECEIVED = (
    "📥 - Account received - Number • +963969457613 [ 🇸🇾 ] - Price ( 0.55 ) ! "
    "Account will be automatically verified after 3600 seconds •"
)
CREDITED = (
    "Congratulations, the number +963969457613 has been verified and 0.55$ "
    "has been added to your account ✅"
)


def _drain(limit: int = 40) -> None:
    """Run the worker until the queue is empty, the way the real loop would."""
    for _ in range(limit):
        if not worker.run_once(owner="flow-test"):
            return


@pytest.fixture()
def world(client, data_dir: Path, tmp_path: Path, monkeypatch):
    from app.server import config
    from app.server.infra.models import SellerAccount

    fake = FakeGateway()
    set_gateway(fake)
    fake.add_chat(TGGET_PEER, handle="@tg_get2_bot")
    fake.set_account(PHONE, outcome=VerifyOutcome.ALIVE, login_code="55555")

    with session_scope() as session:
        session.add(
            SellerAccount(phone="10000000000", authorized=True, active=True, label="seller")
        )

    client.post("/api/v1/auth/unlock", json={"passphrase": "test-passphrase-123"}, headers=HEADERS)
    yield fake
    set_gateway(None)
    config.reset_settings_cache()


def test_import_verify_price_sell_sign_out_and_get_paid(world, client, tmp_path, monkeypatch):
    delivery = tmp_path / "delivery"
    make_pair(delivery, PHONE, reg_country="sy")

    # -- 1. import ------------------------------------------------------------
    preview = client.post(
        "/api/v1/imports/preview", json={"source_path": str(delivery)}, headers=HEADERS
    ).json()
    assert preview["found"] == 1 and preview["new"] == 1, "the preview must see it as new"

    started = client.post(
        "/api/v1/imports",
        json={"source_path": str(delivery), "verify_after": True, "check_proxies": False},
        headers=HEADERS,
    )
    assert started.status_code == 202
    _drain()

    report_id = client.get("/api/v1/imports").json()[0]["id"]
    report = client.get(f"/api/v1/imports/{report_id}/report").json()
    assert report["imported"] == 1
    assert report["reconciles"], "found = imported + duplicates + quarantined"

    # -- 2. verify: the import queued it, the worker ran it -------------------
    account = client.get(f"/api/v1/accounts/{PHONE}").json()
    assert account["liveness"] == "alive"
    assert account["availability"] == "sellable", "B3 — a proved sign-in is what promotes it"

    # -- 3. prices ------------------------------------------------------------
    client.post(
        "/api/v1/buyers/tg_get2/prices", json={"text": CAP, "source": "command"}, headers=HEADERS
    )
    overview = client.post("/api/v1/sell/overview", json={}, headers=HEADERS).json()
    row = next(c for c in overview["countries"] if c["country"] == "sy")
    assert row["best_buyer"] == "tg_get2" and row["price_cents"] == 55

    # readiness agrees, and names a buyer
    readiness = client.get(f"/api/v1/accounts/{PHONE}/readiness").json()
    assert readiness["best_buyer"] == "tg_get2"

    # -- 4. a dry run rehearses and hands over nothing ------------------------
    world.chat(TGGET_PEER).default_reply = [RECEIVED]
    preview_dry = client.post(
        "/api/v1/sell/runs/preview",
        json={"buyer": "tg_get2", "phones": [PHONE], "dry_run": True, "limit": 1},
        headers=HEADERS,
    ).json()
    assert preview_dry["blockers"] == [], preview_dry["blockers"]

    client.post(
        "/api/v1/sell/runs",
        json={"buyer": "tg_get2", "phones": [PHONE], "dry_run": True, "limit": 1},
        headers=HEADERS,
    )
    _drain()
    assert PHONE not in [text for _peer, text in world.sent], "D30 — a dry run does not submit"
    assert "55555" not in [text for _peer, text in world.sent], "nor send the login code"
    assert world.logged_out == []

    # -- 5. a live run without its token is refused before it is queued (B15) -------
    with session_scope() as session:
        from app.server.services import buyers as buyers_service

        buyers_service.set_live_runs(session, "tg_get2", True)

    untokened = client.post(
        "/api/v1/sell/runs",
        json={"buyer": "tg_get2", "phones": [PHONE], "dry_run": False, "limit": 1},
        headers=HEADERS,
    )
    assert untokened.status_code == 409
    assert untokened.json()["code"] == "run.confirm_token_invalid"
    assert world.logged_out == [], "and nothing was handed over on the way to being refused"

    # -- 6. live, deliberately — with safe mode ON the whole way (D48) ----------
    # No .env edit and no restart: the confirmed run opens the one-way door for exactly this
    # account, for as long as it is selling it, and shuts it again after.
    assert safety.active(PHONE), "safe mode is on, and stays on"

    live_preview = client.post(
        "/api/v1/sell/runs/preview",
        json={"buyer": "tg_get2", "phones": [PHONE], "dry_run": False, "limit": 1},
        headers=HEADERS,
    ).json()
    assert live_preview["blockers"] == [], live_preview["blockers"]
    assert live_preview["confirm_token"], "B15 — a live run is bound to this account set"

    client.post(
        "/api/v1/sell/runs",
        json={
            "buyer": "tg_get2",
            "phones": [PHONE],
            "dry_run": False,
            "limit": 1,
            "confirm_token": live_preview["confirm_token"],
        },
        headers=HEADERS,
    )
    _drain()

    # The buyer acknowledged the number, so the sign-out is owed (D29) and happened.
    sent = [text for _peer, text in world.sent]
    # E.164 on the wire, never the stored identity — what TG GET refused on 2026-09-01 (§97).
    assert f"+{PHONE}" in sent and "55555" in sent, (
        "a live run does submit — with the plus — and does send the code"
    )
    assert PHONE not in sent, "the bare digits are the database's identity, not the buyer's"
    assert world.logged_out == [PHONE], "D29 — signed out on the receipt, not on the credit"
    assert safety.active(PHONE), "the window shut the moment the account was done"

    with session_scope() as session:
        offer = session.scalar(select(Offer).where(Offer.dry_run.is_(False)))
        assert offer.handover_ack_at is not None
        assert offer.signed_out is True
        assert offer.otp_attempts > 0 and offer.otp_received is True, "R3's metric is recorded"
        sold = session.scalar(select(Account).where(Account.phone == PHONE))
        assert sold.availability is Availability.SOLD
        assert sold.sold_offer_id == offer.id, "the column that was silently dropped for 3 phases"

    # The sale is booked at the buyer's quoted price, pending.
    sale = client.get("/api/v1/sales").json()["items"][0]
    assert sale["price_cents"] == 55
    assert sale["verified_at"] is None, "quoted at receipt is not money yet (B12b, B18)"

    # -- 7. payment confirmed: reconcile the buyer's own message --------------
    what_would_change = client.post(
        "/api/v1/buyers/tg_get2/reconcile:preview",
        json={"messages": [CREDITED], "source": "paste"},
        headers=HEADERS,
    ).json()
    assert what_would_change["events_parsed"] == 1
    assert what_would_change["sales_verified"] == [PHONE], "the preview says what will happen"

    client.post(
        "/api/v1/buyers/tg_get2/reconcile",
        json={"messages": [CREDITED], "source": "paste"},
        headers=HEADERS,
    )
    _drain()

    settled = client.get("/api/v1/sales").json()["items"][0]
    assert settled["verified_at"] is not None, "the credit landed and the sale is finalised"

    # -- 8. and a correction is a signed row, never an edit (B19) -------------
    adjusted = client.post(
        f"/api/v1/sales/{settled['id']}/adjust",
        json={"delta_cents": -10, "reason": "the buyer's balance shows 0.45"},
        headers=HEADERS,
    ).json()
    assert adjusted["net_cents"] == 45
    with session_scope() as session:
        assert session.scalar(select(Sale).where(Sale.id == settled["id"])).price_cents == 55
        assert session.scalar(select(SaleAdjustment)).delta_cents == -10

    # -- 9. the books agree with themselves ----------------------------------
    internal = client.get("/api/v1/reports/reconciliation").json()
    assert internal["sold_but_not_signed_out"] == []
    assert internal["signed_out_without_a_sale"] == []

    keys = {n["key"] for n in client.get("/api/v1/notifications").json()}
    assert "signed_out_no_sale" not in keys, "the designed happy path raises no critical"
    assert "sold_not_signed_out" not in keys


def test_an_adjustment_shows_up_in_the_sales_list(world, client, tmp_path):
    """A correction the operator records has to be visible in the row they corrected.

    `POST /sales/{id}/adjust` returned the new net and `GET /sales/summary` netted it off
    the total, but `GET /sales` did not carry it — so the operator recorded a correction,
    got a toast saying the sale now nets less, and watched the table go on showing the
    buyer's original figure. Worse than either alone: the column stopped adding up to the
    total printed above it.
    """
    from app.server.infra.models import Buyer, Offer, Sale, SellRun

    with session_scope() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == "tg_get2"))
        assert buyer is not None
        run = SellRun(buyer_id=buyer.id, dry_run=False, state="completed")
        session.add(run)
        session.flush()
        offer = Offer(
            run_id=run.id, account_phone=PHONE, buyer_id=buyer.id, attempt_no=1, dry_run=False
        )
        session.add(offer)
        session.flush()
        session.add(
            Sale(
                offer_id=offer.id,
                buyer_id=buyer.id,
                account_phone=PHONE,
                account_country_iso="sy",
                price_cents=55,
                price_source="reply",
                sold_at=utcnow(),
                source="run",
            )
        )

    before = client.get("/api/v1/sales").json()["items"][0]
    assert before["net_cents"] == 55 and before["adjustment_cents"] == 0

    sale_id = before["id"]
    client.post(
        f"/api/v1/sales/{sale_id}/adjust",
        json={"delta_cents": -10, "reason": "the buyer's balance shows 0.45"},
        headers=HEADERS,
    )

    after = client.get("/api/v1/sales").json()["items"][0]
    assert after["price_cents"] == 55, "B19 — the sale itself is never edited"
    assert after["adjustment_cents"] == -10
    assert after["net_cents"] == 45, "the row must show what the sale actually earned"

    # And the rows still add up to the total the summary prints above them.
    summary = client.get("/api/v1/sales/summary").json()
    rows = client.get("/api/v1/sales").json()["items"]
    assert summary["net_cents"] == sum(r["net_cents"] for r in rows)


def test_every_screen_reports_the_same_money_after_a_correction(world, client, tmp_path):
    """The dashboard, the summary and the rows must not disagree about what was earned.

    `net_cents` landed on the sale rows first, then on the Δ column, then here — three
    passes over one idea, each leaving a screen still quoting the buyer's opening figure
    while the one beside it showed the corrected one. Two numbers that disagree are worse
    than two that are merely stale: the operator cannot tell which to believe.
    """
    from app.server.infra.models import Buyer, Offer, Sale, SellRun

    with session_scope() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == "tg_get2"))
        assert buyer is not None
        run = SellRun(buyer_id=buyer.id, dry_run=False, state="completed")
        session.add(run)
        session.flush()
        offer = Offer(
            run_id=run.id, account_phone=PHONE, buyer_id=buyer.id, attempt_no=1, dry_run=False
        )
        session.add(offer)
        session.flush()
        session.add(
            Sale(
                offer_id=offer.id,
                buyer_id=buyer.id,
                account_phone=PHONE,
                account_country_iso="sy",
                price_cents=55,
                price_source="reply",
                sold_at=utcnow(),
                source="run",
            )
        )

    sale_id = client.get("/api/v1/sales").json()["items"][0]["id"]
    client.post(
        f"/api/v1/sales/{sale_id}/adjust",
        json={"delta_cents": -10, "reason": "the buyer's balance shows 0.45"},
        headers=HEADERS,
    )

    rows = client.get("/api/v1/sales").json()["items"]
    summary = client.get("/api/v1/sales/summary").json()
    dashboard = client.get("/api/v1/reports/dashboard").json()

    net = sum(row["net_cents"] for row in rows)
    assert net == 45
    assert summary["net_cents"] == net, "the summary and the rows must agree"
    assert dashboard["earned_today_cents"] == net, "and so must the dashboard"
    assert dashboard["earned_week_cents"] == net
    assert dashboard["unverified_money_cents"] == net, "money still owed is net too"
