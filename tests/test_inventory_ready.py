"""Inventory readiness on the account list.

`sellable` is an availability state — "in the pool". `ready` is the server's six-check
readiness verdict — "can actually be sold right now". The list endpoint must carry both,
so the Inventory page can never present a blocked account as ready.
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import select

from app.server.domain.states import Availability, Capacity, Liveness
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, Buyer, BuyerCountryPrice, Proxy
from app.server.services import buyers as buyers_service
from app.server.services import inventory
from app.server.services.importing import Importer
from tests.conftest import TEST_PASSPHRASE, make_pair

PHONE_A = "2385912118"  # +238 Cape Verde → cv
PHONE_B = "34643850914"  # +34 Spain → es
CSRF = {"X-Requested-With": "tg-sell"}


def _unlock(client) -> None:
    assert (
        client.post(
            "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF
        ).status_code
        == 200
    )


def _world(data_dir: Path, tmp_path: Path, phone: str, proxy_health: str | None) -> None:
    source = tmp_path / "delivery"
    make_pair(source, phone)
    Importer().run(source)

    with session_scope() as session:
        buyers_service.seed_buyers(session)
        buyer = session.scalar(select(Buyer).where(Buyer.key == "tglion"))
        assert buyer is not None
        session.add(
            BuyerCountryPrice(
                buyer_id=buyer.id,
                country_iso="cv",
                price_cents=60,
                capacity=Capacity.OPEN,
                source="test",
                observed_at=utcnow(),
            )
        )
        account = session.scalar(select(Account).where(Account.phone == phone))
        assert account is not None
        inventory.record_verification(
            session,
            account,
            liveness=Liveness.ALIVE,
            availability=Availability.SELLABLE,
            result="alive",
        )
        proxy = session.scalar(select(Proxy).where(Proxy.host == "203.0.113.10"))
        assert proxy is not None
        proxy.health = proxy_health or "unknown"


def test_sellable_account_with_dead_proxy_is_not_ready(
    data_dir: Path, tmp_path: Path, client
) -> None:
    _world(data_dir, tmp_path, PHONE_A, proxy_health="dead")
    _unlock(client)

    page = client.get("/api/v1/accounts?availability=sellable").json()
    assert page["total"] == 1
    row = page["items"][0]
    assert row["availability"] == "sellable"
    assert row["ready"] is False
    assert row["blocker"] == "exit"


def test_sellable_account_with_everything_working_is_ready(
    data_dir: Path, tmp_path: Path, client
) -> None:
    _world(data_dir, tmp_path, PHONE_A, proxy_health="ok")
    _unlock(client)

    page = client.get("/api/v1/accounts?availability=sellable").json()
    row = page["items"][0]
    assert row["ready"] is True
    assert row["blocker"] is None


def test_non_sellable_account_has_no_ready_signal(data_dir: Path, tmp_path: Path, client) -> None:
    source = tmp_path / "delivery"
    make_pair(source, PHONE_B)
    Importer().run(source)
    _unlock(client)

    page = client.get("/api/v1/accounts?availability=unverified").json()
    assert page["total"] == 1
    row = page["items"][0]
    assert row["availability"] == "unverified"
    assert row["ready"] is False
    assert row["blocker"] is None


def test_inventory_list_totals_reconcile_with_stats_for_every_state(
    data_dir: Path, tmp_path: Path, client
) -> None:
    source = tmp_path / "delivery"
    for phone in (PHONE_A, PHONE_B):
        make_pair(source, phone)
    Importer().run(source, verify_after=False, check_proxies=False)

    with session_scope() as session:
        sellable = session.scalar(select(Account).where(Account.phone == PHONE_A))
        quarantined = session.scalar(select(Account).where(Account.phone == PHONE_B))
        assert sellable is not None and quarantined is not None
        sellable.availability = Availability.SELLABLE
        sellable.liveness = Liveness.ALIVE
        quarantined.availability = Availability.QUARANTINED
        quarantined.liveness = Liveness.DEAD

    _unlock(client)
    stats = client.get("/api/v1/accounts/stats").json()
    all_accounts = client.get("/api/v1/accounts", params={"page_size": 50}).json()

    assert all_accounts["total"] == stats["total"]
    assert sum(stats["by_availability"].values()) == stats["total"]
    for state, count in stats["by_availability"].items():
        filtered = client.get(
            "/api/v1/accounts", params={"availability": state, "page_size": 50}
        ).json()
        assert filtered["total"] == count, state

    ready = client.get("/api/v1/accounts", params={"ready": True, "page_size": 50}).json()
    assert ready["total"] == stats["ready"]
