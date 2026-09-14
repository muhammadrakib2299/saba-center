"""The account is ours alone before it is handed over (D57).

Six TG GET refusals in two days, every one *"you have an active session you haven't logged out
from. Please wait 24 hours"*, every one on an account the app had provably signed out of within
eight seconds of the receipt — and every one on an account that carried **another device's**
session at its last verification. Nothing with another device on it has been paid for; nothing
without one has been refused. The session that blocks the sale is the registrator's, and the app
counted it and handed the number over anyway.

**Q10** said *no* to ending those sessions; **D46** named the one safe moment — before the
hand-over, never after. These tests hold that moment:

* a run signs the other devices out from the account's own connection, *before* the first
  message, and records how many;
* Telegram's day-old rule is honoured, not fought: a session too new to sign the others out
  parks the account as *Waiting* with the date, and the hourly sweep brings it back;
* the two settings mean what they say; the hand-sale drawer gets the same step; readiness
  and reconciliation say *another device*, not *sign out*.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.server.domain.states import AccountDisposition, Availability
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, Offer, Sale, Task, Transcript
from app.server.infra.telegram import VerifyOutcome
from app.server.services import (
    app_settings,
    inventory,
    possession,
    readiness,
    reconciliation,
    selling,
    settlement,
    verification,
)
from app.server.services import buyers as buyers_service
from tests.conftest import SELL_PHONE, TGLION_PEER, make_pair, script

HEADERS = {"X-Requested-With": "tg-sell"}
DEVICE = "Xiaomi Pad 5 / Telegram Android / 1.2.3.4"
BLOCKED = (
    "❗️ Cannot verify the account with number +{phone}, you have an active session you "
    "haven't logged out from. Please wait 24 hours to verify the number ⏰"
)


def _setting(monkeypatch, name: str, value: str) -> None:
    from app.server import config

    monkeypatch.setenv(name, value)
    config.reset_settings_cache()
    app_settings.reset_cache()


def _mark_shared(phone: str, *, created_ago: timedelta | None = None) -> None:
    """What a verification would have left on the row: one other device, our session's age."""
    with session_scope() as session:
        account = inventory.get_account(session, phone)
        account.other_sessions = 1
        account.other_sessions_at = utcnow()
        account.session_created_at = utcnow() - created_ago if created_ago else None


def _account(phone: str) -> Account:
    with session_scope() as session:
        account = inventory.get_account(session, phone)
        session.expunge(account)
        return account


async def _run_live(monkeypatch, phones: list[str]):
    from app.server import config

    monkeypatch.setenv("TGSELL_SAFE_MODE", "false")
    config.reset_settings_cache()
    app_settings.reset_cache()
    with session_scope() as session:
        buyers_service.get_buyer(session, "tglion").live_runs_enabled = True
        token, _ = settlement.issue_confirm_token(session, buyer_key="tglion", phones=phones)
    return await selling.run_offers(
        buyer_key="tglion", phones=phones, dry_run=False, confirm_token=token
    )


def _number_went_out(fake) -> bool:
    return any(m.outgoing and SELL_PHONE in m.text for m in fake.chat(TGLION_PEER).history)


# ----------------------------------------------------------------- verification


@pytest.mark.asyncio
async def test_verification_stores_the_devices_and_our_own_start_date(
    selling_world, tmp_path
) -> None:
    """ "1 other session" becomes a device, an app, an address — and the date from which our
    own session may sign it out."""
    created = utcnow() - timedelta(hours=3)
    selling_world.set_account(
        SELL_PHONE,
        outcome=VerifyOutcome.ALIVE,
        other_authorizations=[DEVICE],
        session_created_at=created,
    )

    await verification.verify_account(SELL_PHONE)

    account = _account(SELL_PHONE)
    assert account.other_sessions == 1
    assert account.other_sessions_detail == [
        {
            "device": "Xiaomi Pad 5",
            "app": "Telegram Android",
            "ip": "1.2.3.4",
            "country": "",
            "created_at": None,
            "active_at": None,
        }
    ]
    assert account.session_created_at is not None
    assert abs((account.session_created_at - created).total_seconds()) < 1
    endable = possession.endable_at(account)
    assert (
        endable is not None and abs((endable - (created + timedelta(hours=24))).total_seconds()) < 1
    )


@pytest.mark.asyncio
async def test_a_needs_2fa_verdict_records_the_cloud_password(selling_world) -> None:
    """The flag was only ever written by the importer, so the R2 readiness check stayed green
    on every account a buyer had already refused for its password."""
    selling_world.set_account(SELL_PHONE, outcome=VerifyOutcome.NEEDS_2FA)
    assert _account(SELL_PHONE).twofa_present is False

    await verification.verify_account(SELL_PHONE)

    account = _account(SELL_PHONE)
    assert account.twofa_present is True
    assert account.availability is Availability.LOCKED_2FA


# ----------------------------------------------------------------- the run


@pytest.mark.asyncio
async def test_a_live_run_signs_the_other_devices_out_before_the_number_goes_out(
    selling_world, monkeypatch
) -> None:
    # **§227**: a run no longer signs other devices out unless it is asked to. The mechanism
    # under test here is unchanged and still reachable — it is the *default for runs* that
    # moved, at the operator's instruction — so this asks for it by name.
    _setting(monkeypatch, "TGSELL_SIGN_OUT_OTHER_DEVICES_DURING_RUNS", "true")
    script(selling_world, f"🎉 Congrats +{SELL_PHONE} Add 1$")
    selling_world.accounts[SELL_PHONE].other_authorizations = [DEVICE]
    _mark_shared(SELL_PHONE, created_ago=timedelta(days=2))

    outcome = await _run_live(monkeypatch, [SELL_PHONE])

    calls = [name for name, _ in selling_world.calls]
    assert "end_other_sessions" in calls
    # Listed, ended, listed again — all on the one connection, before it was closed.
    assert calls.index("end_other_sessions") < calls.index("close")
    assert calls.count("sessions") == 2
    assert selling_world.accounts[SELL_PHONE].other_authorizations == []
    assert _number_went_out(selling_world)
    assert outcome.offers[0].verdict.value == "sold"
    with session_scope() as session:
        offer = session.scalars(select(Offer).where(Offer.account_phone == SELL_PHONE)).one()
        assert offer.sessions_ended == 1
        transcript = session.scalar(select(Transcript).where(Transcript.offer_id == offer.id))
        assert any("signed 1 other device(s) out" in m["text"] for m in transcript.messages)
        account = inventory.get_account(session, SELL_PHONE)
        assert account.other_sessions == 0
        assert account.other_sessions_detail == []


@pytest.mark.asyncio
async def test_a_session_under_a_day_old_parks_the_account_instead_of_handing_it_over(
    selling_world, monkeypatch
) -> None:
    """Telegram's rule, honoured: the number is not sent, the account waits for the day."""
    # **§227**: a run no longer signs other devices out unless it is asked to. The mechanism
    # under test here is unchanged and still reachable — it is the *default for runs* that
    # moved, at the operator's instruction — so this asks for it by name.
    _setting(monkeypatch, "TGSELL_SIGN_OUT_OTHER_DEVICES_DURING_RUNS", "true")
    script(selling_world, f"🎉 Congrats +{SELL_PHONE} Add 1$")
    created = utcnow() - timedelta(hours=2)
    state = selling_world.accounts[SELL_PHONE]
    state.other_authorizations = [DEVICE]
    state.reset_forbidden = True
    state.session_created_at = created
    _mark_shared(SELL_PHONE)  # the row does not yet know how old the session is

    outcome = await _run_live(monkeypatch, [SELL_PHONE])

    assert not _number_went_out(selling_world)
    assert outcome.offers[0].verdict.value == "failed"
    assert "parked as Waiting" in outcome.offers[0].detail
    account = _account(SELL_PHONE)
    assert account.availability is Availability.QUARANTINED
    assert account.disposition is AccountDisposition.WAITING
    assert account.waiting_until is not None
    assert abs((account.waiting_until - (created + timedelta(hours=24))).total_seconds()) < 1
    assert account.session_created_at is not None, "the list that was read is still recorded"
    with session_scope() as session:
        offer = session.scalars(select(Offer).where(Offer.account_phone == SELL_PHONE)).one()
        assert offer.error_code == "run.not_alone"
        assert offer.signed_out is False


@pytest.mark.asyncio
async def test_a_known_wait_is_skipped_at_the_preview_with_the_date(selling_world) -> None:
    """When the row already knows the session is too new, no dial is spent finding out."""
    _mark_shared(SELL_PHONE, created_ago=timedelta(hours=1))
    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, "tglion")
        taken, skipped = selling.eligible(session, buyer, [SELL_PHONE])
    assert taken == []
    assert len(skipped) == 1 and skipped[0][1].kind == "shared"
    assert "can sign it out from" in skipped[0][1].text
    assert ("sessions", SELL_PHONE) not in selling_world.calls


@pytest.mark.asyncio
async def test_handing_over_shared_accounts_can_be_allowed_and_is_written_down(
    selling_world, monkeypatch
) -> None:
    _setting(monkeypatch, "TGSELL_OFFER_SHARED_ACCOUNTS", "true")
    # **§227**: a run no longer signs other devices out unless it is asked to. The mechanism
    # under test here is unchanged and still reachable — it is the *default for runs* that
    # moved, at the operator's instruction — so this asks for it by name.
    _setting(monkeypatch, "TGSELL_SIGN_OUT_OTHER_DEVICES_DURING_RUNS", "true")
    script(selling_world, f"🎉 Congrats +{SELL_PHONE} Add 1$")
    state = selling_world.accounts[SELL_PHONE]
    state.other_authorizations = [DEVICE]
    state.reset_forbidden = True
    _mark_shared(SELL_PHONE)

    await _run_live(monkeypatch, [SELL_PHONE])

    assert _number_went_out(selling_world)
    with session_scope() as session:
        offer = session.scalars(select(Offer).where(Offer.account_phone == SELL_PHONE)).one()
        assert offer.sessions_ended is None
        transcript = session.scalar(select(Transcript).where(Transcript.offer_id == offer.id))
        assert any("handed over shared" in m["text"] for m in transcript.messages)


@pytest.mark.asyncio
async def test_with_the_policy_off_a_shared_account_is_stopped_at_preflight(
    selling_world, monkeypatch
) -> None:
    """The pre-D57 world, kept reachable: report it, never touch it, never hand it over."""
    _setting(monkeypatch, "TGSELL_SOLE_POSSESSION_BEFORE_HANDOVER", "false")
    _mark_shared(SELL_PHONE)
    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, "tglion")
        account = inventory.get_account(session, SELL_PHONE)
        check = selling.preflight(session, account, buyer, dry_run=False)
    assert check.ok is False
    assert "sign them out first" in check.detail
    assert check.park_until is None


@pytest.mark.asyncio
async def test_a_dry_run_never_touches_the_other_devices(selling_world) -> None:
    selling_world.accounts[SELL_PHONE].other_authorizations = [DEVICE]
    _mark_shared(SELL_PHONE, created_ago=timedelta(days=2))
    await selling.run_offers(buyer_key="tglion", phones=[SELL_PHONE], dry_run=True)
    assert ("end_other_sessions", SELL_PHONE) not in selling_world.calls
    assert selling_world.accounts[SELL_PHONE].other_authorizations == [DEVICE]


# ----------------------------------------------------------------- the sweep and the task


@pytest.mark.asyncio
async def test_the_end_other_sessions_task_reports_what_it_did(selling_world) -> None:
    selling_world.accounts[SELL_PHONE].other_authorizations = [DEVICE]
    result = await possession.end_other_sessions_task(SELL_PHONE, owner="test", reason="test")
    assert result["ended"] == 1 and result["alone"] is True
    assert result["devices"][0]["device"] == "Xiaomi Pad 5"
    assert _account(SELL_PHONE).other_sessions == 0

    created = utcnow() - timedelta(hours=1)
    state = selling_world.accounts[SELL_PHONE]
    state.other_authorizations = [DEVICE]
    state.reset_forbidden = True
    state.session_created_at = created
    result = await possession.end_other_sessions_task(SELL_PHONE, owner="test", reason="test")
    assert result["alone"] is False and result["ended"] == 0
    assert result["too_young_until"] is not None
    account = _account(SELL_PHONE)
    assert account.other_sessions == 1 and account.lease_owner is None


def test_the_hourly_sweep_releases_waiting_accounts_and_queues_the_reset(
    selling_world, tmp_path
) -> None:
    from app.server.services.importing import Importer

    # A second sellable account whose session is too new: not queued yet.
    young = "34600333215"
    make_pair(tmp_path / "young", young)
    Importer().run(tmp_path / "young")
    _mark_shared(young, created_ago=timedelta(hours=1))
    with session_scope() as session:
        inventory.set_availability(
            session, inventory.get_account(session, young), Availability.SELLABLE
        )

    # The account under test: parked yesterday, and its day is up.
    _mark_shared(SELL_PHONE, created_ago=timedelta(days=2))
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        possession.park_until_alone(session, account, None, actor="test")
        assert account.availability is Availability.QUARANTINED
        account.waiting_until = utcnow() - timedelta(minutes=1)  # the day is up

    with session_scope() as session:
        report = possession.sweep(session)

    assert report["released"] == [SELL_PHONE]
    assert report["queued"] == [SELL_PHONE]
    account = _account(SELL_PHONE)
    assert account.availability is Availability.SELLABLE
    assert account.disposition is None and account.waiting_until is None
    with session_scope() as session:
        kinds = {(t.kind, t.payload["phone"]) for t in session.scalars(select(Task))}
    assert ("end_other_sessions", SELL_PHONE) in kinds
    assert ("end_other_sessions", young) not in kinds

    # Idempotent within the hour: nothing is queued twice.
    with session_scope() as session:
        again = possession.sweep(session)
    assert again == {"released": [], "queued": []}


def test_parking_never_lands_in_the_past(selling_world) -> None:
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        when = possession.park_until_alone(session, account, None, actor="test")
        assert when > utcnow() + timedelta(hours=23)
        assert account.held_reason is None
        assert account.waiting_until == when


# ----------------------------------------------------------------- the hand-sale and the API


def _unlock(client) -> None:
    from tests.conftest import TEST_PASSPHRASE

    response = client.post(
        "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=HEADERS
    )
    assert response.status_code == 200, response.text


def test_a_hand_sale_queues_the_reset_with_the_reservation(selling_world, client) -> None:
    _unlock(client)
    _mark_shared(SELL_PHONE, created_ago=timedelta(days=2))
    with session_scope() as session:
        buyers_service.get_buyer(session, "tglion").requires_sign_out = True

    started = client.post(
        f"/api/v1/accounts/{SELL_PHONE}/manual-sale/start",
        json={"buyer": "tglion"},
        headers=HEADERS,
    )
    assert started.status_code == 200, started.text
    body = started.json()
    assert body["other_sessions"] == 1
    assert body["sessions_endable_at"] is None
    assert body["possession_task_id"] is not None
    assert body["possession_task_state"] == "pending"

    # Idempotent with the reservation: a second start joins the one task.
    again = client.post(
        f"/api/v1/accounts/{SELL_PHONE}/manual-sale/start",
        json={"buyer": "tglion"},
        headers=HEADERS,
    ).json()
    assert again["possession_task_id"] == body["possession_task_id"]

    state = client.get(f"/api/v1/accounts/{SELL_PHONE}/manual-sale", headers=HEADERS).json()
    assert state["possession_task_id"] == body["possession_task_id"]


def test_a_hand_sale_with_a_session_too_new_gets_the_date_and_no_task(
    selling_world, client
) -> None:
    _unlock(client)
    _mark_shared(SELL_PHONE, created_ago=timedelta(hours=1))
    body = client.post(
        f"/api/v1/accounts/{SELL_PHONE}/manual-sale/start",
        json={"buyer": "tglion"},
        headers=HEADERS,
    ).json()
    assert body["possession_task_id"] is None
    assert body["sessions_endable_at"] is not None


def test_the_sessions_end_route_queues_a_task_and_refuses_a_sold_account(
    selling_world, client
) -> None:
    _unlock(client)
    response = client.post(f"/api/v1/accounts/{SELL_PHONE}/sessions/end", headers=HEADERS)
    assert response.status_code == 202, response.text
    assert response.json()["kind"] == "end_other_sessions"

    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        account.availability = Availability.SOLD
    refused = client.post(f"/api/v1/accounts/{SELL_PHONE}/sessions/end", headers=HEADERS)
    assert refused.status_code == 409


def test_the_preview_and_the_account_carry_the_facts(selling_world, client) -> None:
    _unlock(client)
    _mark_shared(SELL_PHONE, created_ago=timedelta(hours=1))
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        account.other_sessions_detail = [
            {"device": "Xiaomi Pad 5", "app": "Telegram Android", "ip": "1.2.3.4"}
        ]

    preview = client.post(
        f"/api/v1/accounts/{SELL_PHONE}/manual-sale/preview",
        json={"buyer": "tglion", "sign_out": False},
        headers=HEADERS,
    ).json()
    assert preview["other_sessions"] == 1
    assert preview["sessions_endable_at"] is not None
    assert preview["sole_possession_policy"] is True and preview["shared_allowed"] is False

    detail = client.get(f"/api/v1/accounts/{SELL_PHONE}", headers=HEADERS).json()
    assert detail["other_sessions_detail"][0]["device"] == "Xiaomi Pad 5"
    assert detail["sessions_endable_at"] is not None
    assert not any(key in detail for key in ("twofa_password_enc", "api_hash", "auth_key"))


def test_the_waiting_fate_takes_a_date_from_the_bulk_action(selling_world, client) -> None:
    _unlock(client)
    until = (utcnow() + timedelta(days=7)).isoformat()
    response = client.post(
        "/api/v1/accounts/bulk",
        json={"action": "waiting", "phones": [SELL_PHONE], "reason": "2FA reset", "until": until},
        headers=HEADERS,
    )
    assert response.status_code == 200, response.text
    account = _account(SELL_PHONE)
    assert account.disposition is AccountDisposition.WAITING
    assert account.waiting_until is not None
    row = client.get(f"/api/v1/accounts/{SELL_PHONE}", headers=HEADERS).json()
    assert row["waiting_until"] is not None

    client.post(
        "/api/v1/accounts/bulk", json={"action": "release", "phones": [SELL_PHONE]}, headers=HEADERS
    )
    assert _account(SELL_PHONE).waiting_until is None


# ----------------------------------------------------------------- words


def test_readiness_says_what_will_happen_not_what_we_cannot_do(selling_world, monkeypatch) -> None:
    _mark_shared(SELL_PHONE)
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        check = next(
            c for c in readiness.for_account(session, account).checks if c.key == "other_sessions"
        )
    assert check.ok is True
    assert "signed out right before" in check.detail

    _mark_shared(SELL_PHONE, created_ago=timedelta(hours=1))
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        check = next(
            c for c in readiness.for_account(session, account).checks if c.key == "other_sessions"
        )
    assert check.ok is False
    assert "can sign it out from" in check.detail
    # One device is one device. This read "1 other session(s) ... sign them out", which is a
    # plural nobody writes by hand and a pronoun that disagrees with the count in front of it.
    assert "session(s)" not in check.detail
    assert "1 other device signed in" in check.detail

    _setting(monkeypatch, "TGSELL_OFFER_SHARED_ACCOUNTS", "true")
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        check = next(
            c for c in readiness.for_account(session, account).checks if c.key == "other_sessions"
        )
    assert check.ok is True and "handed over shared" in check.detail


def test_a_block_after_our_sign_out_is_not_asked_to_sign_out_again(selling_world) -> None:
    """The Sales page used to say "blocked · sign out" about an account the app had signed out
    of seconds after the receipt — which is exactly what sent the operator looking for a
    sign-out bug. The offer knows which session the buyer meant."""
    with session_scope() as session:
        buyer = buyers_service.get_buyer(session, "tg_get2")
        buyers_service.seed_buyers(session)
        buyer = buyers_service.get_buyer(session, "tg_get2")
        account = inventory.get_account(session, SELL_PHONE)
        offer = Offer(
            account_id=account.id,
            account_phone=SELL_PHONE,
            buyer_id=buyer.id,
            state="settled",
            dry_run=False,
            source="app",
            signed_out=True,
            sign_out_required=False,
        )
        session.add(offer)
        session.flush()
        session.add(
            Sale(
                account_phone=SELL_PHONE,
                buyer_id=buyer.id,
                offer_id=offer.id,
                price_cents=75,
                price_source="marker",
                source="app",
            )
        )
        session.flush()
        reconciliation.ingest(session, buyer, [BLOCKED.format(phone=SELL_PHONE)], source="app")
        assert offer.sign_out_required is False, "ours is gone; the buyer means another device"
        sale = session.scalars(select(Sale).where(Sale.offer_id == offer.id)).one()
        assert sale.blocked_at is not None
        assert sale.verification_deadline_at is not None


def test_the_two_settings_live_in_a_selling_section(client) -> None:
    _unlock(client)
    rows = {row["key"]: row for row in client.get("/api/v1/settings", headers=HEADERS).json()}
    assert rows["sole_possession_before_handover"]["section"] == "selling"
    assert rows["sole_possession_before_handover"]["value"] is True
    assert rows["offer_shared_accounts"]["section"] == "selling"
    assert rows["offer_shared_accounts"]["value"] is False
