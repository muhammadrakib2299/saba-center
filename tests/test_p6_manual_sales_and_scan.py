"""P6: selling one account by hand, and the scan that follows an import.

Two things the operator asked for on the same day:

* **Sell by hand.** Copy the number, read the login code Telegram sends to the account,
  record the sale — and, only when asked and only with a token, walk the account through
  the same one-way door an automated run uses.
* **Scan on import.** Duplicates and orphans are found *before* anything is copied, and
  every new account is asked whether it still signs in once the copy is done.

Everything dials the in-memory Telegram. The sign-out case runs with safe mode off inside
the test only, exactly like the settlement suite.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.server.domain.phones import country_name, dial_code_for
from app.server.domain.states import Availability, Liveness, OfferState
from app.server.infra.db import session_scope
from app.server.infra.models import Account, AuditEvent, Offer, Sale, Task
from app.server.infra.telegram import VerifyOutcome, set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.services import buyers as buyers_service
from app.server.services import inventory, manual_sales, onboarding
from app.server.services.importing import Importer, preview, schedule_scan
from app.server.services.verification import read_login_code
from app.server.worker import run_once
from tests.conftest import TEST_PASSPHRASE, make_pair, make_session_file, make_sidecar

CSRF = {"X-Requested-With": "tg-sell"}
PHONE_A = "2385912118"  # +238 Cabo Verde
PHONE_B = "34643850914"  # +34 Spain
PHONE_C = "963992400915"  # +963 Syria


@pytest.fixture()
def gateway(data_dir: Path):
    fake = FakeGateway()
    set_gateway(fake)
    yield fake
    set_gateway(None)


def _unlock(client: TestClient) -> None:
    assert (
        client.post(
            "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=CSRF
        ).status_code
        == 200
    )


# ------------------------------------------------------------------ names


def test_country_names_and_dial_codes_come_from_the_number_library() -> None:
    assert country_name("es") == "Spain"
    assert country_name("SY") == "Syria"
    assert country_name(None) is None
    assert country_name("zz") is None
    assert dial_code_for("es") == "+34"
    assert dial_code_for("cv") == "+238"


def test_account_rows_carry_the_country_name(
    client: TestClient, data_dir: Path, tmp_path: Path
) -> None:
    make_pair(tmp_path / "d", PHONE_B)
    Importer().run(tmp_path / "d")
    _unlock(client)
    row = client.get("/api/v1/accounts").json()["items"][0]
    assert row["country_name"] == "Spain"
    assert row["dial_code"] == "+34"
    assert row["proxy_health"] == "unknown"


# ------------------------------------------------------------- preview scan


def test_preview_finds_duplicates_orphans_and_unreadables_without_copying(
    data_dir: Path, tmp_path: Path
) -> None:
    held = tmp_path / "held"
    make_pair(held, PHONE_A)
    Importer().run(held)

    delivery = tmp_path / "delivery"
    make_pair(delivery, PHONE_A)  # already held → duplicate
    make_pair(delivery, PHONE_B)  # new
    # An orphan since §209 means a lone *sidecar*: there is no account in a JSON file and
    # nothing can make one, while a lone session in a delivery like this one — two readable
    # sidecars to borrow api credentials from — is rebuilt and imported.
    make_sidecar(delivery / f"{PHONE_C}.json", PHONE_C)  # orphan
    (delivery / "notaphone.json").write_text("{}", encoding="utf-8")  # unreadable
    before = sorted(p.name for p in delivery.iterdir())

    report = preview(delivery)

    assert (report.found, report.new, report.duplicates, report.orphans, report.unreadable) == (
        4,
        1,
        1,
        1,
        1,
    )
    assert report.by_country == {"es": 1}
    statuses = {item.phone_masked: item.status for item in report.items}
    assert statuses["23859…118"] == "duplicate"
    assert statuses["34643…914"] == "new"
    # Nothing was copied and nothing was written: the source is untouched and no account exists.
    assert sorted(p.name for p in delivery.iterdir()) == before
    with session_scope() as session:
        assert session.scalar(select(Account).where(Account.phone == PHONE_B)) is None


def test_preview_says_when_a_pair_completes_an_orphan(data_dir: Path, tmp_path: Path) -> None:
    first = tmp_path / "first"
    make_session_file(first / f"{PHONE_C}.session")
    Importer().run(first)  # quarantines the orphan session

    second = tmp_path / "second"
    make_sidecar(second / f"{PHONE_C}.json", PHONE_C)
    report = preview(second)

    assert report.resolves_orphans == 1
    assert report.items[0].status == "resolves_orphan"


def test_preview_is_an_endpoint(client: TestClient, data_dir: Path, tmp_path: Path) -> None:
    make_pair(tmp_path / "d", PHONE_A)
    _unlock(client)
    body = client.post(
        "/api/v1/imports/preview", json={"source_path": str(tmp_path / "d")}, headers=CSRF
    ).json()
    assert body["new"] == 1 and body["duplicates"] == 0
    # "Cabo Verde", not the bundled library's "Cape Verde": `phonenumbers` ships a CLDR
    # snapshot that predates five renames, and the browser's own region names — which the
    # price matrix uses — disagreed with it on every screen (§131).
    assert body["items"][0]["country_name"] == "Cabo Verde"


# ------------------------------------------------------------- health scan


def test_an_import_queues_a_verification_per_account_and_one_exit_check(
    gateway: FakeGateway, client: TestClient, tmp_path: Path
) -> None:
    source = tmp_path / "delivery"
    make_pair(source, PHONE_A)
    make_pair(source, PHONE_B)
    _unlock(client)

    accepted = client.post("/api/v1/imports", json={"source_path": str(source)}, headers=CSRF)
    assert accepted.status_code == 202
    assert run_once() is True  # the import itself

    with session_scope() as session:
        kinds = sorted(t.kind for t in session.scalars(select(Task).where(Task.state == "pending")))
    assert kinds == ["check_proxies", "verify_account", "verify_account"]

    import_id = client.get(f"/api/v1/tasks/{accepted.json()['id']}").json()["result"]["import_id"]
    scan = client.get(f"/api/v1/imports/{import_id}/scan").json()
    assert (scan["total"], scan["checked"], scan["pending"], scan["done"]) == (2, 0, 2, False)

    gateway.set_account(PHONE_A, outcome=VerifyOutcome.ALIVE)
    # A password *stands* on B, so the reset the parked number now queues on its own (D84)
    # answers "wait, seven days" the way Telegram does — and not the fake's "ok" for an
    # account with no password at all, which put B straight back into stock mid-test.
    #
    # B signs in and Telegram says a password stands — `ALIVE` with `has_cloud_password`, the
    # shape D84 says real accounts take. It was scripted as `NEEDS_2FA`, which the real adapter
    # never produced until todo.md §2a; it now means the session stopped *at* the password
    # step, where no reset can be asked for (`test_telegram_is_read_for_what_it_said`).
    gateway.set_account(PHONE_B, outcome=VerifyOutcome.ALIVE, cloud_password=True)
    while run_once():
        pass

    scan = client.get(f"/api/v1/imports/{import_id}/scan").json()
    assert scan["done"] is True
    assert scan["checked"] == 2 and scan["pending"] == 0
    assert scan["outcomes"] == {"alive": 1, "needs_2fa": 1}
    assert scan["sellable"] == 1
    assert scan["proxies"][0]["accounts"] == 2
    with session_scope() as session:
        resets = session.scalars(select(Task).where(Task.kind == "reset_cloud_password")).all()
    assert len(resets) == 1, "the parked number's reset was started without a click"


def test_the_import_route_always_queues_verification(
    gateway: FakeGateway, client: TestClient, tmp_path: Path
) -> None:
    """The scan is no longer switchable per import. The three switches were removed from the
    screen and forced on in the backend (SESSION §58): a request that asks to skip verification
    is honoured by ignoring it, so a proof-of-sign-in is queued regardless."""
    make_pair(tmp_path / "d", PHONE_A)
    _unlock(client)
    client.post(
        "/api/v1/imports",
        json={"source_path": str(tmp_path / "d"), "verify_after": False, "check_proxies": False},
        headers=CSRF,
    )
    assert run_once() is True  # the import itself
    assert run_once() is True  # a verify task was queued despite verify_after=False


def test_a_retried_import_does_not_queue_the_same_proof_twice(
    gateway: FakeGateway, data_dir: Path, tmp_path: Path
) -> None:
    make_pair(tmp_path / "d", PHONE_A)
    report = Importer().run(tmp_path / "d")
    with session_scope() as session:
        first = schedule_scan(session, report.import_id)
        second = schedule_scan(session, report.import_id)
        again = schedule_scan(session, report.import_id, rerun=True)
        pending = session.scalar(select(Task).where(Task.kind == "verify_account"))
        assert pending is not None
        count = len(session.scalars(select(Task).where(Task.kind == "verify_account")).all())
    assert first["verify_queued"] == second["verify_queued"] == again["verify_queued"] == 1
    assert count == 2  # one idempotent first scan, one deliberate rerun


def test_rescan_endpoint(gateway: FakeGateway, client: TestClient, tmp_path: Path) -> None:
    make_pair(tmp_path / "d", PHONE_A)
    report = Importer().run(tmp_path / "d")
    _unlock(client)
    body = client.post(f"/api/v1/imports/{report.import_id}/rescan", headers=CSRF).json()
    # The whole answer, as `docs/API.md` states it. `wall_named` joined it with §240 — how many
    # sessions a re-scan found saved at the cloud-password wall — and this assertion still
    # described the answer from before, so it failed on every full run from then on (§256).
    # `undialable` joined it with §258: the rows left out because nothing can dial them.
    # `twofa_waiting` with todo.md §3: the rows left in 2FA Waiting, undialled, for a password
    # nobody here holds.
    assert body == {
        "verify_queued": 1,
        "proxy_check": 1,
        "wall_named": 0,
        "undialable": 0,
        "twofa_waiting": 0,
    }


# ------------------------------------------------------------ login codes


@pytest.mark.asyncio
async def test_the_login_code_is_read_from_the_service_chat_first(
    gateway: FakeGateway, tmp_path: Path
) -> None:
    make_pair(tmp_path / "d", PHONE_A)
    Importer().run(tmp_path / "d")
    gateway.set_account(PHONE_A, recent_login_code="77777", login_code="55555")

    report = await read_login_code(PHONE_A, timeout_s=10, owner="test")

    assert (report.code, report.source) == ("77777", "recent")
    assert ("wait_for_login_code", PHONE_A) not in gateway.calls
    # The trail says a code was read. It never says which.
    with session_scope() as session:
        events = session.scalars(
            select(AuditEvent).where(AuditEvent.action == "account.login_code_read")
        ).all()
        assert len(events) == 1
        assert "77777" not in str(events[0].after)
        account = session.scalar(select(Account).where(Account.phone == PHONE_A))
        assert account.lease_owner is None  # released


@pytest.mark.asyncio
async def test_the_login_code_waits_when_nothing_is_there_yet(
    gateway: FakeGateway, tmp_path: Path
) -> None:
    make_pair(tmp_path / "d", PHONE_A)
    Importer().run(tmp_path / "d")
    gateway.set_account(PHONE_A, recent_login_code=None, login_code="12345")

    report = await read_login_code(PHONE_A, timeout_s=10, owner="test")

    assert (report.code, report.source) == ("12345", "waited")


@pytest.mark.asyncio
async def test_no_code_is_reported_honestly(gateway: FakeGateway, tmp_path: Path) -> None:
    make_pair(tmp_path / "d", PHONE_A)
    Importer().run(tmp_path / "d")
    gateway.set_account(PHONE_A, recent_login_code=None, login_code=None)

    report = await read_login_code(PHONE_A, timeout_s=10, owner="test")

    assert report.code is None and report.source == "none"
    assert gateway.logged_out == []


def test_the_login_code_endpoint_is_a_task(
    gateway: FakeGateway, client: TestClient, tmp_path: Path
) -> None:
    make_pair(tmp_path / "d", PHONE_A)
    Importer().run(tmp_path / "d")
    gateway.set_account(PHONE_A, recent_login_code="24680")
    _unlock(client)

    accepted = client.post(f"/api/v1/accounts/{PHONE_A}/login-code", headers=CSRF)
    assert accepted.status_code == 202
    assert run_once() is True
    task = client.get(f"/api/v1/tasks/{accepted.json()['id']}").json()
    assert task["state"] == "done"
    # The task says a code arrived; it never carries one. A task result is written to the
    # database and served by GET, which is no place for a login code — it is held in memory and
    # taken once through the audited reveal below.
    assert task["result"]["code_available"] is True
    assert "24680" not in str(task)

    revealed = client.post(f"/api/v1/accounts/{PHONE_A}/login-code/reveal", headers=CSRF)
    assert revealed.status_code == 200
    assert revealed.json()["value"] == "24680"
    assert gateway.logged_out == []


# ------------------------------------------------------------ manual sales


@pytest.fixture()
def stock(gateway: FakeGateway, tmp_path: Path) -> FakeGateway:
    make_pair(tmp_path / "d", PHONE_B)
    Importer().run(tmp_path / "d")
    with session_scope() as session:
        buyers_service.seed_buyers(session)
        account = inventory.get_account(session, PHONE_B)
        inventory.record_verification(
            session,
            account,
            liveness=Liveness.ALIVE,
            availability=Availability.SELLABLE,
            result="alive",
        )
    return gateway


def test_recording_a_hand_sale_keeps_the_books_and_signs_nothing_out(stock: FakeGateway) -> None:
    with session_scope() as session:
        result = manual_sales.record(
            session, PHONE_B, buyer_key="tglion", price_cents=100, note="sold in the bot by hand"
        )

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == PHONE_B))
        assert account.availability is Availability.SOLD
        assert account.liveness is Liveness.ALIVE  # untouched: nothing was signed out
        sale = session.get(Sale, result["sale_id"])
        assert (sale.price_cents, sale.source, sale.account_country_iso) == (100, "manual", "es")
        offer = session.get(Offer, result["offer_id"])
        assert offer.source == "manual" and offer.state is OfferState.SETTLED
        assert offer.signed_out is False
    assert stock.logged_out == []
    assert result["sign_out_task_id"] is None


def test_a_hand_sale_cannot_be_recorded_twice(stock: FakeGateway) -> None:
    from app.server.domain.errors import ConflictError

    with session_scope() as session:
        manual_sales.record(session, PHONE_B, buyer_key="tglion", price_cents=100)
    with session_scope() as session, pytest.raises(ConflictError):
        manual_sales.record(session, PHONE_B, buyer_key="tglion", price_cents=100)


def test_signing_out_still_needs_the_confirmation_token(stock: FakeGateway) -> None:
    # Safe mode is no longer the manual gate (it releases automatically around the sign-out),
    # but the confirmation token still is: a sign-out without it is refused before anything runs.
    from app.server.domain.errors import ConflictError

    with session_scope() as session, pytest.raises(ConflictError) as refused:
        manual_sales.record(session, PHONE_B, buyer_key="tg_get2", price_cents=65, sign_out=True)
    assert refused.value.code == "run.confirm_token_invalid"
    assert stock.logged_out == []


def test_a_hand_sale_with_sign_out_goes_through_the_door(
    stock: FakeGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TGSELL_SAFE_MODE", "false")
    from app.server import config

    config.reset_settings_cache()
    try:
        with session_scope() as session:
            shown = manual_sales.preview(session, PHONE_B, "tg_get2", sign_out=True)
            assert shown["requires_sign_out"] is True
            assert shown["can_sign_out_now"] is True
            token = shown["confirm_token"]
            assert token

        with session_scope() as session:
            result = manual_sales.record(
                session,
                PHONE_B,
                buyer_key="tg_get2",
                price_cents=65,
                sign_out=True,
                confirm_token=token,
            )
        assert result["sign_out_task_id"] is not None

        assert run_once() is True  # settle_offer
        with session_scope() as session:
            offer = session.get(Offer, result["offer_id"])
            assert offer.signed_out is True and offer.state is OfferState.SETTLED
            account = session.scalar(select(Account).where(Account.phone == PHONE_B))
            assert account.availability is Availability.SOLD
            assert account.liveness is Liveness.DEAD
            assert len(session.scalars(select(Sale)).all()) == 1  # settle() found the sale
        assert stock.logged_out == [PHONE_B]
    finally:
        config.reset_settings_cache()


def test_a_hand_sale_sign_out_uses_the_auto_safe_mode_release(stock: FakeGateway) -> None:
    """Safe mode stays ON by default; the sign-out runs inside a scoped release window that
    settlement re-locks as soon as the account is logged out. No TGSELL_SAFE_MODE=false needed."""
    from app.server.services import safety

    assert safety.active() is True  # baseline: locked
    with session_scope() as session:
        token = manual_sales.preview(session, PHONE_B, "tg_get2", sign_out=True)["confirm_token"]
        assert token  # offered even though safe mode is on

    # record() opens the account-scoped window and queues the sign-out.
    with session_scope() as session:
        result = manual_sales.record(
            session,
            PHONE_B,
            buyer_key="tg_get2",
            price_cents=65,
            sign_out=True,
            confirm_token=token,
        )
    # Window open: the guard is released for this account only — the global baseline
    # (active() with no phone, used by automated run previews) stays ON so an automated
    # live run can never slip through a manual sign-out window.
    assert safety.active(PHONE_B) is False
    assert safety.active() is True

    assert run_once() is True  # settle_offer

    with session_scope() as session:
        offer = session.get(Offer, result["offer_id"])
        assert offer.signed_out is True and offer.state is OfferState.SETTLED
        account = session.scalar(select(Account).where(Account.phone == PHONE_B))
        assert account.availability is Availability.SOLD
        assert account.liveness is Liveness.DEAD
    assert stock.logged_out == [PHONE_B]

    # The moment the sign-out finished, the window closed and safe mode is back on for everyone.
    assert safety.active(PHONE_B) is True
    assert safety.active() is True


def test_the_sign_out_window_is_renewed_for_the_operation_itself(
    stock: FakeGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The window opened when the sale is recorded is a *queue* budget, not the whole story.

    Between the worker picking the task up and the `log_out` guard sit the sale write, a
    hash-verified archive copy and a Telegram connect through a SOCKS5 exit. If the window
    lapsed there, the sign-out would be refused *after* the sale was already booked — so
    settlement renews it the moment it commits to the attempt.
    """
    import time as _time

    from app.server.infra.telegram.fake import FakeAccountSession
    from app.server.services import safety

    unlocked_at_the_door: list[bool] = []
    original = FakeAccountSession.log_out

    async def slow_log_out(self) -> None:
        _time.sleep(0.3)  # stands in for the archive plus a proxied connect
        unlocked_at_the_door.append(not safety.active(self._credential.phone))
        await original(self)

    monkeypatch.setattr(FakeAccountSession, "log_out", slow_log_out)

    with session_scope() as session:
        token = manual_sales.preview(session, PHONE_B, "tg_get2", sign_out=True)["confirm_token"]
    with session_scope() as session:
        manual_sales.record(
            session,
            PHONE_B,
            buyer_key="tg_get2",
            price_cents=65,
            sign_out=True,
            confirm_token=token,
        )

    # A busy worker: almost the whole queue budget is gone by the time the task is picked up.
    safety.relock(PHONE_B)
    safety.defuse(PHONE_B, seconds=0.1)

    assert run_once() is True
    assert unlocked_at_the_door == [True], (
        "safe mode re-locked before the sign-out reached the guard: the window covered the "
        "queue wait but not the operation"
    )
    assert stock.logged_out == [PHONE_B]
    # And it is locked again the instant the door closed.
    assert safety.active(PHONE_B) is True
    assert safety.active() is True


def test_a_manual_sale_may_sign_out_even_for_the_mini_app_buyer(
    stock: FakeGateway, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D20 forbids *automating* NewOne. A person who has already been paid in its app may
    still ask for the sign-out, through the same door."""
    monkeypatch.setenv("TGSELL_SAFE_MODE", "false")
    from app.server import config

    config.reset_settings_cache()
    try:
        with session_scope() as session:
            token = manual_sales.preview(session, PHONE_B, "newone", sign_out=True)["confirm_token"]
        with session_scope() as session:
            manual_sales.record(
                session,
                PHONE_B,
                buyer_key="newone",
                price_cents=45,
                sign_out=True,
                confirm_token=token,
            )
        assert run_once() is True
        assert stock.logged_out == [PHONE_B]
    finally:
        config.reset_settings_cache()


def test_the_manual_sale_endpoints(stock: FakeGateway, client: TestClient) -> None:
    _unlock(client)
    shown = client.post(
        f"/api/v1/accounts/{PHONE_B}/manual-sale/preview",
        json={"buyer": "tglion", "sign_out": False},
        headers=CSRF,
    ).json()
    assert shown["country_name"] == "Spain"
    assert "Sell Account" in shown["entry_hint"]
    assert shown["blockers"] == []

    recorded = client.post(
        f"/api/v1/accounts/{PHONE_B}/manual-sale",
        json={"buyer": "tglion", "price_cents": 100, "note": "by hand"},
        headers=CSRF,
    )
    assert recorded.status_code == 201, recorded.text
    assert recorded.json()["availability"] == "sold"
    assert client.get(f"/api/v1/accounts/{PHONE_B}").json()["availability"] == "sold"
    sales = client.get("/api/v1/sales").json()
    assert sales["total"] == 1 and sales["items"][0]["source"] == "manual"


# ------------------------------------------------------------ onboarding


def test_onboarding_reads_progress_from_the_tables(
    gateway: FakeGateway, client: TestClient, tmp_path: Path
) -> None:
    _unlock(client)
    empty = client.get("/api/v1/onboarding").json()
    assert empty["complete"] is False
    # Five steps, not six. The rehearsal step went when the selling dialog stopped offering a
    # *Dry run* button: it was never a gate — the buyer's own `live_runs_enabled` switch is —
    # and a checklist asking for a button that no longer exists is one nobody can finish.
    assert {s["key"]: s["done"] for s in empty["steps"]} == {
        "seller": False,
        "import": False,
        "verify": False,
        "prices": False,
        "live": False,
    }

    make_pair(tmp_path / "d", PHONE_A)
    Importer().run(tmp_path / "d")
    after = {s["key"]: s for s in client.get("/api/v1/onboarding").json()["steps"]}
    assert after["import"]["done"] is True and after["import"]["count"] == 1
    assert after["verify"]["done"] is False and after["verify"]["pending"] == 1


def test_onboarding_service_matches_the_endpoint(data_dir: Path) -> None:
    with session_scope() as session:
        assert onboarding.status(session)["complete"] is False


# ------------------------------------------------------------ export


def test_inventory_export_masks_unless_asked(
    client: TestClient, data_dir: Path, tmp_path: Path
) -> None:
    make_pair(tmp_path / "d", PHONE_B)
    Importer().run(tmp_path / "d")
    _unlock(client)

    masked = client.get("/api/v1/accounts/export.csv").text
    assert "34643…914" in masked and PHONE_B not in masked
    assert "Spain" in masked

    revealed = client.get("/api/v1/accounts/export.csv", params={"reveal": True}).text
    assert PHONE_B in revealed


def test_health_reports_the_fake_switch(client: TestClient) -> None:
    assert client.get("/api/v1/health").json()["telegram_fake"] is False
