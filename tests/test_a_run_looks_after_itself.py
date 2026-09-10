"""A run finishes its own row, whatever happens inside it — and sells under safe mode.

The automated path was reviewed end to end on 2026-09-01 (SESSION §96) after the operator
reported it "missing". It was not missing; it was gated behind an ``.env`` edit and could be
taken down by one account. Each test here is one of the things found:

* a dry run opened the account's own Telegram connection it never uses, so an exit that was
  down turned a rehearsal into a crash;
* an exception in one account escaped the loop, left the run ``running`` for ever, and the
  worker retried the task — a second run over the same numbers;
* a country the buyer has full stopped the whole batch instead of that country;
* the preview issued the confirm token over the sellable subset while the run verified it
  against every phone ticked, so a selection with one held account could never start live;
* a pre-flight stop wrote an offer row that later counted as "already offered to this buyer";
* safe mode refused a live run outright, so selling live meant editing ``.env`` and restarting
  — the hand-sale's own per-account window does the same job without either (**D48**);
* a sold account kept saying "awaiting sign-out";
* and the buyer's own credit sat on record while the sale stayed *pending* until somebody
  clicked ✓, because ``reconcile_all`` was a placeholder.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.server import worker
from app.server.domain.phones import mask
from app.server.domain.states import Availability, Liveness, OfferState, RunState, Verdict
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import (
    BuyerMessage,
    CountryCapacity,
    Offer,
    Sale,
    SellerAccount,
    SellRun,
    Task,
)
from app.server.services import buyers as buyers_service
from app.server.services import inventory, safety, selling, settlement
from app.server.services.importing import Importer
from tests.conftest import SELL_PHONE as PHONE
from tests.conftest import TEST_PASSPHRASE, TGLION_PEER, make_pair, safe_mode_off
from tests.conftest import script as _script

CSRF = {"X-Requested-With": "tg-sell"}
OTHER = "963992400915"  # Syrian, so it is never in the same country as PHONE (Spanish)

CODE = "12345"  # the fake account's login code
RECEIPT = "Account Received completed-[ 🇪🇸 ]\n• Number: +{phone}\n• Sell price: 0.70 USD ✓"


def _second_account(tmp_path, phone: str = OTHER, iso: str = "sy") -> None:
    source = tmp_path / f"pair-{phone}"
    make_pair(source, phone, reg_country=iso)
    Importer().run(source)
    with session_scope() as session:
        account = inventory.get_account(session, phone)
        inventory.record_verification(
            session,
            account,
            liveness=Liveness.ALIVE,
            availability=Availability.SELLABLE,
            result="alive",
        )


def _allow_live() -> None:
    with session_scope() as session:
        buyers_service.get_buyer(session, "tglion").live_runs_enabled = True


def _token(phones: list[str]) -> str:
    with session_scope() as session:
        token, _ = settlement.issue_confirm_token(session, buyer_key="tglion", phones=phones)
    return token


def _script_the_receipt(fake, phone: str) -> None:
    """TG-Lion's real sequence: the prompt, the code request, then the receipt naming the
    number — which is what opens the door (D29)."""
    fake.chat(TGLION_PEER).replies = {
        "/sell": ["Send phone number"],
        phone: [f"[🇪🇸]-Send Code +{phone}"],
        CODE: [RECEIPT.format(phone=phone)],
    }


def _drain(limit: int = 40) -> None:
    for _ in range(limit):
        if not worker.run_once(owner="run-test"):
            return


# ----------------------------------------------------------- what a run survives


@pytest.mark.asyncio
async def test_a_dry_run_never_opens_the_accounts_own_connection(selling_world) -> None:
    """Reading the login code is the only thing that connection is for, and a dry run never
    reads one. Opening it anyway is how an exit that was down crashed a rehearsal."""
    _script(selling_world, "Send phone number")

    outcome = await selling.run_offers(buyer_key="tglion", phones=[PHONE], dry_run=True)

    assert outcome.offers[0].verdict is Verdict.REHEARSED
    touched = [call for call in selling_world.calls if len(call) > 1 and call[1] == PHONE]
    assert touched == [], f"a dry run dialled the account: {touched}"


@pytest.mark.asyncio
async def test_a_full_country_is_skipped_not_fatal(selling_world, tmp_path) -> None:
    """The batch goes on; only that country's accounts stay behind, and the run says why."""
    _second_account(tmp_path)
    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, "tglion")
        session.add(
            CountryCapacity(
                buyer_id=buyer.id,
                country_iso="es",
                last_full_at=utcnow(),
                reopen_after_at=utcnow() + timedelta(hours=24),
            )
        )
    _script(selling_world, "Send phone number")

    outcome = await selling.run_offers(buyer_key="tglion", phones=[PHONE, OTHER], dry_run=True)

    assert outcome.stop_reason == "completed"
    assert [o.phone for o in outcome.offers] == [OTHER], "the Spanish one never went"
    with session_scope() as session:
        run = session.scalar(select(SellRun))
        assert run.state is RunState.COMPLETED
        assert run.candidate_count == 1
        assert run.params["skipped"] == [
            {"phone": PHONE, "reason": "TG-LioN | API is full for ES", "kind": "country_full"}
        ]


@pytest.mark.asyncio
async def test_an_exit_that_will_not_connect_fails_that_account_only(
    selling_world, tmp_path, monkeypatch
) -> None:
    """One account's exit is one account's problem. The next one is still offered, the run
    completes, and the failed account goes back to sellable with the reason on its offer."""
    safe_mode_off(monkeypatch)
    _second_account(tmp_path)
    _allow_live()
    _script(selling_world, f"\U0001f389 Congrats +{OTHER} Add 1$")

    original = selling_world.account_session

    async def flaky(credential):
        if credential.phone == PHONE:
            raise RuntimeError("SOCKS5 connect timed out")
        return await original(credential)

    monkeypatch.setattr(selling_world, "account_session", flaky)

    outcome = await selling.run_offers(
        buyer_key="tglion",
        phones=[PHONE, OTHER],
        dry_run=False,
        confirm_token=_token([PHONE, OTHER]),
    )

    assert outcome.stop_reason == "completed"
    first, second = outcome.offers
    assert first.verdict is Verdict.FAILED and first.error
    assert "connect" in first.detail
    assert second.verdict is Verdict.SOLD, "the batch went on"
    with session_scope() as session:
        assert session.scalar(select(SellRun)).state is RunState.COMPLETED
        failed = session.scalar(select(Offer).where(Offer.account_phone == PHONE))
        assert failed.state is OfferState.ABORTED
        assert failed.error_code == "run.offer_error"
        assert inventory.get_account(session, PHONE).availability is Availability.SELLABLE
    assert selling_world.logged_out == [OTHER]


@pytest.mark.asyncio
async def test_a_seller_that_will_not_connect_fails_the_run_cleanly(
    selling_world, monkeypatch
) -> None:
    """Nothing escapes. The run row reads *failed* with the reason, the account is untouched,
    and — because the task is never retried — there is no second run."""
    safe_mode_off(monkeypatch)
    _allow_live()

    async def dead(phone, path):
        raise RuntimeError("AUTH_KEY_UNREGISTERED")

    monkeypatch.setattr(selling_world, "seller_session", dead)

    outcome = await selling.run_offers(
        buyer_key="tglion", phones=[PHONE], dry_run=False, confirm_token=_token([PHONE])
    )

    assert outcome.stop_reason == "error" and outcome.offers == []
    with session_scope() as session:
        run = session.scalar(select(SellRun))
        assert run.state is RunState.FAILED
        assert "AUTH_KEY_UNREGISTERED" in run.params["error"]
        assert inventory.get_account(session, PHONE).availability is Availability.SELLABLE
    assert selling_world.sent == []


@pytest.mark.asyncio
async def test_an_offer_that_dies_after_the_number_went_over_is_parked_not_resold(
    selling_world, monkeypatch
) -> None:
    """The one question that matters is whether the buyer may be holding it. If the number
    had gone over, the account is *held* with the reason and the offer waits for a person —
    never quietly back to sellable, where the next run would offer it again."""
    safe_mode_off(monkeypatch)
    _allow_live()
    _script_the_receipt(selling_world, PHONE)

    async def explode(timeout_s):
        raise RuntimeError("the exit dropped mid-read")

    original = selling_world.account_session

    async def wired(credential):
        client = await original(credential)
        client.wait_for_login_code = explode
        return client

    monkeypatch.setattr(selling_world, "account_session", wired)

    outcome = await selling.run_offers(
        buyer_key="tglion", phones=[PHONE], dry_run=False, confirm_token=_token([PHONE])
    )

    assert outcome.offers[0].verdict is Verdict.FAILED and outcome.offers[0].error
    with session_scope() as session:
        offer = session.scalar(select(Offer))
        assert offer.state is OfferState.NEEDS_ATTENTION
        account = inventory.get_account(session, PHONE)
        assert account.availability is Availability.HELD
        assert "after the number was sent" in (account.held_reason or "")
    assert selling_world.logged_out == []


# ----------------------------------------------------------- the door, under safe mode


@pytest.mark.asyncio
async def test_a_confirmed_live_run_opens_the_door_for_its_own_accounts_only(
    selling_world, tmp_path, monkeypatch
) -> None:
    """Safe mode is ON throughout. The run defuses the account it is selling, for as long as
    it is selling it, and no other — then the guard is back the moment it is done (D48)."""
    assert safety.active() and safety.active(PHONE), "the default, and the premise"
    _second_account(tmp_path)  # in inventory, not in this run
    _allow_live()
    _script(selling_world, f"\U0001f389 Congrats +{PHONE} Add 1$")

    seen: dict[str, bool] = {}
    original = settlement.settle

    async def spy(offer_id: int, *, actor: str = "worker", lease_owner: str | None = None):
        seen["door_open_for_this_one"] = not safety.active(PHONE)
        seen["other_still_guarded"] = safety.active(OTHER)
        return await original(offer_id, actor=actor, lease_owner=lease_owner)

    monkeypatch.setattr(settlement, "settle", spy)

    outcome = await selling.run_offers(
        buyer_key="tglion", phones=[PHONE], dry_run=False, confirm_token=_token([PHONE])
    )

    assert outcome.offers[0].verdict is Verdict.SOLD
    assert selling_world.logged_out == [PHONE]
    assert seen == {"door_open_for_this_one": True, "other_still_guarded": True}
    assert safety.active(PHONE), "shut again the moment the account was done"


@pytest.mark.asyncio
async def test_a_sold_account_no_longer_says_awaiting_sign_out(selling_world, monkeypatch) -> None:
    """The run parks an acknowledged account as *held — awaiting sign-out* while the door is
    open. Once it is through, the row must not go on saying so."""
    safe_mode_off(monkeypatch)
    _allow_live()
    _script_the_receipt(selling_world, PHONE)

    await selling.run_offers(
        buyer_key="tglion", phones=[PHONE], dry_run=False, confirm_token=_token([PHONE])
    )

    with session_scope() as session:
        account = inventory.get_account(session, PHONE)
        assert account.availability is Availability.SOLD
        assert account.held_reason is None
        assert session.scalar(select(Sale)).verified_at is None, "paid at receipt, pending"


# ----------------------------------------------------------- the selection, over HTTP


def test_a_selection_with_a_held_account_still_starts(client, selling_world, tmp_path) -> None:
    """The token is issued over what the run will take, and the run verifies it against the
    same set — so one held account in the selection no longer refuses the whole run."""
    client.post("/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF)
    _second_account(tmp_path)
    with session_scope() as session:
        inventory.get_account(session, OTHER).availability = Availability.HELD
    _allow_live()
    _script(selling_world, "Send phone number")

    preview = client.post(
        "/api/v1/sell/runs/preview",
        json={"buyer": "tglion", "phones": [PHONE, OTHER], "dry_run": False, "limit": 2},
        headers=CSRF,
    ).json()
    assert preview["blockers"] == [], preview["blockers"]
    assert preview["count"] == 1
    assert preview["skipped"] == [
        {"phone_masked": mask(OTHER), "reason": "is held", "kind": "not_sellable"}
    ]
    assert preview["confirm_token"]

    started = client.post(
        "/api/v1/sell/runs",
        json={
            "buyer": "tglion",
            "phones": [PHONE, OTHER],
            "dry_run": False,
            "limit": 2,
            "confirm_token": preview["confirm_token"],
        },
        headers=CSRF,
    )
    assert started.status_code == 202, started.text
    with session_scope() as session:
        assert session.get(Task, started.json()["id"]).max_attempts == 1, "a run is never retried"
    _drain()

    run = client.get("/api/v1/sell/runs").json()[0]
    live = client.get(f"/api/v1/sell/runs/{run['id']}/live").json()
    assert live["state"] in ("completed", "stopped"), live
    assert [o["phone_masked"] for o in live["offers"]] == [mask(PHONE)]
    assert live["skipped"] == [
        {"phone_masked": mask(OTHER), "reason": "is held", "kind": "not_sellable"}
    ]
    with session_scope() as session:
        assert inventory.get_account(session, OTHER).availability is Availability.HELD


@pytest.mark.asyncio
async def test_a_pre_flight_stop_does_not_count_as_an_offer(selling_world, monkeypatch) -> None:
    """B6 is about offers that reached the buyer. An account skipped once as *held* must not
    read as "already offered to this buyer" after it is released."""
    safe_mode_off(monkeypatch)
    _allow_live()
    with session_scope() as session:
        inventory.get_account(session, PHONE).availability = Availability.HELD
        session.add(
            Offer(
                account_phone=PHONE,
                buyer_id=buyers_service.get_buyer(session, "tglion").id,
                state=OfferState.ABORTED,
                verdict=Verdict.SKIPPED_ALREADY_TRIED,
                dry_run=False,
                error_detail="is held",
            )
        )
        inventory.get_account(session, PHONE).availability = Availability.SELLABLE

    with session_scope() as session:
        taken, skipped = selling.eligible(
            session, buyers_service.get_buyer(session, "tglion"), [PHONE]
        )
    assert [a.phone for a in taken] == [PHONE] and skipped == []


# ----------------------------------------------------------- the record pays the sale


def test_the_record_verifies_a_pending_sale_at_the_buyers_own_time(
    selling_world, monkeypatch
) -> None:
    """The credit sits on record with the time it was sent; ``reconcile_all`` reads it and the
    sale is verified *then* — and reading the record twice changes nothing."""
    import asyncio

    safe_mode_off(monkeypatch)
    _allow_live()
    _script_the_receipt(selling_world, PHONE)
    asyncio.run(
        selling.run_offers(
            buyer_key="tglion", phones=[PHONE], dry_run=False, confirm_token=_token([PHONE])
        )
    )
    with session_scope() as session:
        sale = session.scalar(select(Sale))
        assert sale.verified_at is None
        credited_at = sale.sold_at + timedelta(hours=6)
        buyer = buyers_service.get_buyer(session, "tglion")
        seller = session.scalar(select(SellerAccount))
        session.add(
            BuyerMessage(
                buyer_id=buyer.id,
                seller_account_id=seller.id,
                peer_id=TGLION_PEER,
                message_id=777,
                sent_at=credited_at,
                outgoing=False,
                text=f"\U0001f389 Congrats +{PHONE} Add 0.70$",
                event_kind="sold",
                event_phone=PHONE,
                price_cents=70,
            )
        )

    first = worker._handlers["reconcile_all"]({})
    assert first["verified"] == [PHONE]
    with session_scope() as session:
        sale = session.scalar(select(Sale))
        assert sale.verified_at is not None
        assert abs((sale.verified_at - credited_at).total_seconds()) < 1, (
            "verified when the buyer paid, not when we read it"
        )
        assert session.scalar(select(Offer)).verdict is Verdict.SOLD

    second = worker._handlers["reconcile_all"]({})
    assert second["buyers"] == [] and "nothing new" in second["note"]
