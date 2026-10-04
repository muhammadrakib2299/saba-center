"""Selling the accounts the operator ticked on Inventory, rather than a filter's first N.

The Sell page starts from a filter. Inventory's selection bar starts from a *selection*: the
operator looked at rows, ticked some, and wants exactly those sold. It goes through the same
endpoints, so the point of this file is that the selection is honoured **exactly** — the run
must not quietly widen to accounts that were never ticked, and the confirm token must not
authorise a different set than the one the modal showed.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from app.server import worker
from app.server.domain.states import Availability
from app.server.infra.db import session_scope
from app.server.infra.models import Account, Buyer, Offer, Sale
from app.server.infra.telegram import VerifyOutcome, set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.services import safety
from tests.conftest import TGGET_PEER, make_pair

HEADERS = {"X-Requested-With": "tg-sell"}
CAP = "🇸🇾SY +963 → $0.55"

#: Four sellable Syrian numbers. The operator will tick two of them.
PHONES = ["963970000001", "963970000002", "963970000003", "963970000004"]
TICKED = PHONES[:2]

RECEIVED = "📥 - Account received - Number • +{phone} [ 🇸🇾 ] - Price ( 0.55 ) !"
CREDITED = "Congratulations, the number +{phone} has been verified and 0.55$ has been added"


def _drain(limit: int = 60) -> None:
    for _ in range(limit):
        if not worker.run_once(owner="selection-test"):
            return


@pytest.fixture()
def world(client, data_dir: Path, tmp_path: Path, monkeypatch):
    """Four sellable Syrian accounts, imported the way the operator imports them.

    Hand-inserting the rows was tried first and is not enough: settlement archives the
    `.session`/`.json` pair before it signs anything out, and refuses with
    `settlement.nothing_to_archive` when the vault has no files behind the row. The importer
    is also what seals `api_hash` with the right key. Going through it gets both right.
    """
    from app.server import config
    from app.server.infra.models import SellerAccount
    from app.server.services import buyers as buyers_service

    fake = FakeGateway()
    set_gateway(fake)
    fake.add_chat(TGGET_PEER, handle="@tg_get2_bot")
    for phone in PHONES:
        fake.set_account(phone, outcome=VerifyOutcome.ALIVE, login_code="55555")

    client.post("/api/v1/auth/unlock", json={"passphrase": "test-passphrase-123"}, headers=HEADERS)

    with session_scope() as session:
        session.add(
            SellerAccount(phone="10000000000", authorized=True, active=True, label="seller")
        )

    delivery = tmp_path / "delivery"
    for phone in PHONES:
        make_pair(delivery, phone, reg_country="sy")
    client.post(
        "/api/v1/imports",
        json={"source_path": str(delivery), "verify_after": True, "check_proxies": False},
        headers=HEADERS,
    )
    _drain()

    client.post(
        "/api/v1/buyers/tg_get2/prices", json={"text": CAP, "source": "command"}, headers=HEADERS
    )
    with session_scope() as session:
        buyers_service.set_live_runs(session, "tg_get2", True)
        for phone in PHONES:
            account = session.scalar(select(Account).where(Account.phone == phone))
            assert account is not None, f"{phone} did not import"
            account.availability = Availability.SELLABLE

    # Live only after the world is built, so the import and its sweep run under safe mode.
    monkeypatch.setenv("TGSELL_SAFE_MODE", "false")
    config.reset_settings_cache()
    safety.reset()

    yield fake
    set_gateway(None)
    config.reset_settings_cache()


def _preview(client, phones):
    return client.post(
        "/api/v1/sell/runs/preview",
        json={"buyer": "tg_get2", "phones": phones, "dry_run": False, "limit": len(phones)},
        headers=HEADERS,
    ).json()


def test_only_the_ticked_accounts_are_sold(world, client):
    """Two of four are ticked. The other two must be untouched at the end."""
    # Keyed on the number, not a single default — the bot must answer about the account it
    # was actually sent. One shared default replies about the *last* phone to every offer,
    # and D31 then correctly refuses it as a reply about somebody else.
    chat = world.chat(TGGET_PEER)
    for phone in TICKED:
        chat.replies[phone] = [RECEIVED.format(phone=phone)]

    preview = _preview(client, TICKED)
    assert preview["count"] == 2, "the preview counts exactly what was ticked"
    assert preview["per_country"] == {"sy": 2}
    assert preview["expected_revenue_cents"] == 110
    assert preview["blockers"] == [], preview["blockers"]
    assert preview["confirm_token"]

    started = client.post(
        "/api/v1/sell/runs",
        json={
            "buyer": "tg_get2",
            "phones": TICKED,
            "dry_run": False,
            "limit": 2,
            "confirm_token": preview["confirm_token"],
        },
        headers=HEADERS,
    )
    assert started.status_code == 202, started.text
    _drain()

    with session_scope() as session:
        offered = {o.account_phone for o in session.scalars(select(Offer))}
        assert offered == set(TICKED), f"the run reached accounts nobody ticked: {offered}"

        for phone in TICKED:
            account = session.scalar(select(Account).where(Account.phone == phone))
            assert account.availability is Availability.SOLD, f"{phone} should read sold"
            assert account.sold_offer_id is not None

        for phone in PHONES[2:]:
            account = session.scalar(select(Account).where(Account.phone == phone))
            assert account.availability is Availability.SELLABLE, (
                f"{phone} was never ticked and must be untouched"
            )

    assert sorted(world.logged_out) == sorted(TICKED), (
        "signed out exactly the two that were sold — the buyer will not credit an account "
        "while our session is still live on it (D29)"
    )


def test_the_token_does_not_authorise_a_set_it_was_not_minted_for(world, client):
    """**B15**. The modal shows a set; the token must only open that set.

    Otherwise a stale modal left open while the selection changed underneath would start a
    run over accounts the operator never saw.
    """
    preview = _preview(client, TICKED)
    token = preview["confirm_token"]
    assert token

    client.post(
        "/api/v1/sell/runs",
        json={
            "buyer": "tg_get2",
            "phones": PHONES,  # all four, with a token minted for two
            "dry_run": False,
            "limit": 4,
            "confirm_token": token,
        },
        headers=HEADERS,
    )
    # The endpoint queues and answers 202; `run_offers` is what checks the token, so the
    # refusal lands in the worker. What matters is that nothing was offered and nothing was
    # signed out — not which side of the queue said no.
    _drain()

    with session_scope() as session:
        assert session.scalar(select(Offer)) is None, (
            "a token minted for two accounts started a run over four"
        )
    assert world.logged_out == []


def test_a_sale_is_only_finished_when_the_buyer_confirms_payment(world, client):
    """Signed out and recorded is not the same as paid. Sold, then verified (**B12b**)."""
    phone = TICKED[0]
    world.chat(TGGET_PEER).replies[phone] = [RECEIVED.format(phone=phone)]

    preview = _preview(client, [phone])
    client.post(
        "/api/v1/sell/runs",
        json={
            "buyer": "tg_get2",
            "phones": [phone],
            "dry_run": False,
            "limit": 1,
            "confirm_token": preview["confirm_token"],
        },
        headers=HEADERS,
    )
    _drain()

    sale = client.get("/api/v1/sales").json()["items"][0]
    assert sale["price_cents"] == 55
    assert sale["verified_at"] is None, "the buyer has acknowledged, not yet paid"

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == phone))
        assert account.availability is Availability.SOLD, "the account reads sold at handover"

    # The buyer's own credit message is what finishes it.
    client.post(
        "/api/v1/buyers/tg_get2/reconcile",
        json={"messages": [CREDITED.format(phone=phone)], "source": "paste"},
        headers=HEADERS,
    )
    _drain()

    assert client.get("/api/v1/sales").json()["items"][0]["verified_at"] is not None
    with session_scope() as session:
        assert session.scalar(select(Sale)).verified_at is not None


def test_the_preview_says_when_a_ticked_account_will_be_skipped(world, client):
    """The modal subtracts what the server will not take, so 4 ticked never sells 3 silently."""
    with session_scope() as session:
        held = session.scalar(select(Account).where(Account.phone == PHONES[3]))
        held.availability = Availability.HELD

    preview = _preview(client, PHONES)
    assert preview["count"] == 3, "the held one is not a candidate"
    assert preview["per_country"] == {"sy": 3}
    # The modal renders `len(ticked) - count` as "1 of the 4 you ticked will be skipped".
    assert len(PHONES) - preview["count"] == 1


def test_the_selection_path_sells_under_safe_mode_through_its_own_window(
    world, client, monkeypatch
):
    """The entry point is new; the one-way door's guard is not optional on it — and since
    **D48** the guard is per account and per sale, not an ``.env`` edit. Safe mode is ON
    here throughout: the confirmed run defuses the account it is selling while it sells it,
    and nothing else."""
    from app.server import config

    monkeypatch.setenv("TGSELL_SAFE_MODE", "true")
    config.reset_settings_cache()
    safety.reset()
    phone = TICKED[0]
    world.chat(TGGET_PEER).replies[phone] = [RECEIVED.format(phone=phone)]

    preview = _preview(client, [phone])
    assert "safe mode is on" not in preview["blockers"], preview["blockers"]
    assert preview["confirm_token"], "the token, not an environment variable, is the gate"

    # Without the token it is refused before it is even queued (B15).
    refused = client.post(
        "/api/v1/sell/runs",
        json={"buyer": "tg_get2", "phones": [phone], "dry_run": False, "limit": 1},
        headers=HEADERS,
    )
    assert refused.status_code == 409
    assert refused.json()["code"] == "run.confirm_token_invalid"

    started = client.post(
        "/api/v1/sell/runs",
        json={
            "buyer": "tg_get2",
            "phones": [phone],
            "dry_run": False,
            "limit": 1,
            "confirm_token": preview["confirm_token"],
        },
        headers=HEADERS,
    )
    assert started.status_code == 202, started.text
    _drain()

    assert world.logged_out == [phone], "sold and signed out, with safe mode on"
    assert safety.active(phone), "the window shut again"
    assert safety.active(TICKED[1]), "and was never open for an account not in the run"


def test_a_buyer_that_settles_by_hand_cannot_be_started_from_here(world, client):
    """The switch is off, so the live run does not arm — and the reason says where it lives.

    This was **D20** ("NewOne is a mini app; no script may drive it") and for a while that was
    the whole truth. §272 built the mini-app sell flow, so the refusal is no longer a fact
    about the transport: it is a switch the operator holds. The words matter because this
    string is the whole explanation an operator gets — "settles manually in v1" named a
    release and gave them nowhere to go, which is how a buyer with a working automated path
    sat unsellable.
    """
    with session_scope() as session:
        newone = session.scalar(select(Buyer).where(Buyer.key == "newone"))
        assert newone is not None
        newone.active = True
        newone.peer_id = 6507648134
        assert newone.supports_automated_settlement is False, "the seeded state"

    preview = client.post(
        "/api/v1/sell/runs/preview",
        json={"buyer": "newone", "phones": TICKED, "dry_run": False, "limit": 2},
        headers=HEADERS,
    ).json()
    assert preview["blockers"] == [], "a dry run is still possible"
    assert any("settle by hand" in reason for reason in preview["live_blockers"]), preview
    assert any("Buyers page" in reason for reason in preview["live_blockers"]), (
        "the blocker has to name the handle, or it is a riddle"
    )
    assert preview["confirm_token"] is None


def test_with_both_switches_on_a_mini_app_run_arms(world, client):
    """The other side of the same gate: a live NewOne run is reachable from the product.

    Both of **D53**'s switches are the operator's, both are set here through the API they are
    actually set through, and the preview then issues the confirm token the Start button needs.
    Without this the previous test passes just as well when the gate is welded shut — which is
    exactly the state the product shipped in: live runs on, settlement unreachable, and no way
    to sell to this buyer at all.
    """
    client.patch(
        "/api/v1/buyers/newone",
        json={"supports_automated_settlement": True, "live_runs_enabled": True},
        headers=HEADERS,
    )
    with session_scope() as session:
        newone = session.scalar(select(Buyer).where(Buyer.key == "newone"))
        newone.peer_id = 6507648134

    preview = client.post(
        "/api/v1/sell/runs/preview",
        json={"buyer": "newone", "phones": TICKED, "dry_run": False, "limit": 2},
        headers=HEADERS,
    ).json()

    assert preview["blockers"] == [], preview
    assert preview["live_blockers"] == [], preview
    assert preview["confirm_token"], "no token means the Start button can never arm"
