"""A row is not offered an act Telegram must refuse, and a refusal Telegram gives is filed.

Two kinds of row, one shape of fault — the manual-work audit's items 9 and 10 (§255):

**A frozen account.** Telegram refuses a frozen account most of what this app asks of one: the
cloud-password reset, *sign the other devices out*, and — the part the audit's count did not
reach — every step of *Clear all data* that writes. §224 taught the reset and the sign-out to
file the freeze when they meet it. The menus, the drawer and the API went on **offering** all
three on an account already filed frozen, and the clear never learned to file anything: on this
installation **five clears met Telegram's frozen refusal** (3 of them after §224) and each was
recorded as *incomplete* and left there — no fate, and a row the operator could clear again.

**A row with no API credentials.** Nothing can dial it — no Telegram client can be built without
an ``api_id`` and ``api_hash`` — and yet *Scan again* re-queued every unsold row of an import,
and *Verify now* queued whatever it was pointed at. On the other machine that was 27 rows and
**81 failed attempts**, three per row, and nothing filed: the error was retried as though a
fourth attempt could find credentials the sidecar never had. On this machine there are 2,054
such rows, all set aside as dead (the numbers **D69** gave back), so the cost is only waiting for
the next *Scan again*.

The rule for both: say it **before** anything is queued, in a sentence, and when the work was
queued anyway — by an older build, or before the row changed — let the task finish with that
sentence instead of failing into a dead task.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from app.server.domain.errors import ConflictError
from app.server.domain.states import AccountDisposition, Availability, TaskState
from app.server.infra.db import session_scope
from app.server.infra.models import Account, Task
from app.server.services import cloud_password, inventory, manual_sales, scrubbing, verification
from app.server.services.importing import Importer, schedule_scan
from tests.conftest import SELL_PHONE, TEST_PASSPHRASE, make_pair

HEADERS = {"X-Requested-With": "tg-sell"}


def _unlock(client) -> None:
    response = client.post(
        "/api/v1/auth/unlock", json={"passphrase": TEST_PASSPHRASE}, headers=HEADERS
    )
    assert response.status_code == 200, response.text


def _file_frozen(phone: str = SELL_PHONE, **facts) -> None:
    """Filed frozen the way `outcomes.file_telegram_freeze` files it — or a buyer's spam word."""
    with session_scope() as session:
        account = inventory.get_account(session, phone)
        for name, value in facts.items():
            setattr(account, name, value)
        inventory.set_availability(
            session,
            account,
            Availability.QUARANTINED,
            reason="Telegram refuses this call while the account is frozen",
            disposition=AccountDisposition.FROZEN,
            actor="test",
        )


def _tasks(kind: str) -> list[Task]:
    with session_scope() as session:
        return list(
            session.scalars(
                select(Task).where(
                    Task.kind == kind, Task.state.in_([TaskState.PENDING, TaskState.LEASED])
                )
            )
        )


def _undialable(phone: str) -> None:
    """The shape **D69** gave the refused numbers back in: a row with no credentials."""
    with session_scope() as session:
        account = inventory.get_account(session, phone)
        account.api_id = None
        account.api_hash_enc = None


# --------------------------------------------------------------------------- frozen


def test_signing_the_others_out_of_a_frozen_account_is_refused_before_it_is_queued(
    selling_world,
) -> None:
    _file_frozen(other_sessions=2)

    with session_scope() as session, pytest.raises(ConflictError) as refused:
        manual_sales.end_other_sessions_now(session, SELL_PHONE, actor="operator")

    assert "frozen" in refused.value.message
    assert "sellable" in refused.value.message, "the sentence names the way back"
    assert _tasks("end_other_sessions") == []


def test_a_reset_on_a_frozen_account_is_refused_before_it_is_queued(selling_world) -> None:
    _file_frozen(twofa_present=True)

    with session_scope() as session, pytest.raises(ConflictError) as refused:
        cloud_password.request_reset(session, SELL_PHONE, actor="operator")

    assert "frozen" in refused.value.message
    assert _tasks("reset_cloud_password") == []


def test_the_sweep_never_queues_a_reset_for_a_frozen_account(selling_world) -> None:
    """`queue_reset` is the sweep's own door; it gets the same answer as the drawer's."""
    _file_frozen(twofa_present=True)

    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        assert cloud_password.queue_reset(session, account, reason="test") is False
    assert _tasks("reset_cloud_password") == []


def test_a_clear_on_a_frozen_account_is_refused_before_it_is_queued(selling_world) -> None:
    _file_frozen()

    with session_scope() as session, pytest.raises(ConflictError) as refused:
        scrubbing.queue(session, SELL_PHONE, actor="operator")

    assert "frozen" in refused.value.message
    assert _tasks("scrub_account") == []


def test_the_selection_bar_names_the_frozen_row_it_left_out(selling_world, client) -> None:
    """Over a selection, a frozen row is a skip with the reason, and the rest still go."""
    _unlock(client)
    _file_frozen(other_sessions=2)

    response = client.post(
        "/api/v1/accounts/bulk",
        json={"action": "end_sessions", "phones": [SELL_PHONE]},
        headers=HEADERS,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["changed"] == 0
    [skip] = body["skipped"]
    assert skip["phone"] == SELL_PHONE
    assert "frozen" in skip["reason"]


@pytest.mark.asyncio
async def test_a_clear_that_meets_telegrams_freeze_files_it(selling_world) -> None:
    """The fate the reset and the sign-out already file (§224), filed by the clear as well.

    Before this the pass was written up as *incomplete* and nothing else happened, so the row
    stayed in Active Stock looking like a clear that had half worked, and could be cleared again.
    """
    selling_world.set_account(SELL_PHONE, account_frozen=True)

    result = await scrubbing.scrub_account(SELL_PHONE, owner="worker-1", actor="operator")

    assert result["ok"] is False
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        assert account.availability is Availability.QUARANTINED
        assert account.disposition is AccountDisposition.FROZEN
        assert "not available for frozen accounts" in account.notes
        assert "NO LONGER SIGNED IN" not in account.notes


@pytest.mark.asyncio
async def test_a_clear_that_finds_the_session_revoked_asks_telegram_instead_of_alarming(
    selling_world,
) -> None:
    """Every step refused with *the key is not registered*: the session was already gone.

    The pass used to end on its own last check — *are we still signed in?* — and write **THE
    ACCOUNT IS NO LONGER SIGNED IN — this should not happen** on the row, which is the alarm
    for a clear that signed an account out. This one signed nothing out; somebody else had.
    Whose verdict that is has been settled since **D41**: verification's.
    """
    selling_world.set_account(SELL_PHONE, scrub_revoked=True)

    result = await scrubbing.scrub_account(SELL_PHONE, owner="worker-1", actor="operator")

    assert result["ok"] is False
    assert "revoked" in result["detail"]
    assert _tasks("verify_account"), "a revoked credential is verification's to file"
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        assert "NO LONGER SIGNED IN" not in (account.notes or "")


@pytest.mark.asyncio
async def test_a_clear_whose_account_went_to_a_buyer_meanwhile_finishes_without_it(
    selling_world,
) -> None:
    """Queued while sellable, reached by the worker after a run took the number.

    The guard is right to refuse — a clear must never touch an account mid-sale — but refusing
    by raising made the worker retry it twice more and file it dead. It is an answer, not a
    failure: the clear is not owed any more.
    """
    with session_scope() as session:
        scrubbing.queue(session, SELL_PHONE, actor="operator")
        inventory.get_account(session, SELL_PHONE).availability = Availability.OFFERED

    result = await scrubbing.scrub_account(SELL_PHONE, owner="worker-1", actor="operator")

    assert result["skipped"] is True
    assert "offered" in result["reason"]
    assert selling_world.calls.count(("scrub", SELL_PHONE)) == 0, "nothing dialled"


def test_a_frozen_row_says_so_in_the_list(selling_world, client) -> None:
    """The screens ask one question — the row's own fate — and the row carries it already."""
    _unlock(client)
    _file_frozen()

    rows = client.get("/api/v1/accounts", params={"page_size": 200}, headers=HEADERS).json()[
        "items"
    ]
    [row] = [row for row in rows if row["phone"] == SELL_PHONE]
    assert row["disposition"] == "frozen"


# ---------------------------------------------------------------- no credentials


def test_scan_again_leaves_out_a_row_that_cannot_be_dialled(data_dir: Path, tmp_path: Path) -> None:
    """The row is still named in the answer — left out is not the same as never seen."""
    good, bare = "34600333214", "34600333215"
    make_pair(tmp_path / "d", good)
    make_pair(tmp_path / "d", bare)
    report = Importer().run(tmp_path / "d", verify_after=False, check_proxies=False)
    _undialable(bare)

    with session_scope() as session:
        answer = schedule_scan(session, report.import_id, rerun=True, proxies=False)

    assert answer["verify_queued"] == 1
    assert answer["undialable"] == 1
    queued = [task.payload["phone"] for task in _tasks("verify_account")]
    assert queued == [good]


def test_verify_now_on_a_row_that_cannot_be_dialled_is_refused(selling_world, client) -> None:
    _unlock(client)
    _undialable(SELL_PHONE)

    response = client.post(f"/api/v1/accounts/{SELL_PHONE}/verify", headers=HEADERS)

    assert response.status_code == 409, response.text
    assert "API credentials" in response.text
    assert _tasks("verify_account") == []


def test_verify_now_on_a_sold_account_is_refused_before_it_is_queued(selling_world, client) -> None:
    """The task has always refused a sold account — by raising, three times, into a dead task."""
    _unlock(client)
    with session_scope() as session:
        inventory.get_account(session, SELL_PHONE).availability = Availability.SOLD

    response = client.post(f"/api/v1/accounts/{SELL_PHONE}/verify", headers=HEADERS)

    assert response.status_code == 409, response.text
    assert _tasks("verify_account") == []


@pytest.mark.asyncio
async def test_the_verification_itself_answers_instead_of_failing(selling_world) -> None:
    """Queued before the row lost its credentials, or by an older build: an answer, once."""
    _undialable(SELL_PHONE)

    report = await verification.verify_account(SELL_PHONE, owner="worker-1")

    assert report.outcome == "undialable"
    assert "API credentials" in report.detail
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        assert account.lease_owner is None, "nothing was held"
        # Out of the pool: a row nothing can dial cannot be sold by a run or by hand.
        assert account.availability is Availability.QUARANTINED
        assert "cannot be dialled" in account.notes


def test_fresh_exit_for_every_unreachable_account_leaves_out_what_it_cannot_dial(
    selling_world, client, tmp_path: Path
) -> None:
    """The header's *Fresh exit · N* took every row whose last dial was unreachable.

    That included a sold one — the re-proxy refuses a sold account by raising, three times — and
    one with no credentials, which no exit can help. The count on the button and the work it
    queues are the same set, and neither holds those two.
    """
    _unlock(client)
    sold, bare = "34600333216", "34600333217"
    make_pair(tmp_path / "more", sold)
    make_pair(tmp_path / "more", bare)
    Importer().run(tmp_path / "more", verify_after=False, check_proxies=False)
    with session_scope() as session:
        for phone in (SELL_PHONE, sold, bare):
            inventory.get_account(session, phone).verify_result = "unreachable"
        inventory.get_account(session, sold).availability = Availability.SOLD
    _undialable(bare)

    stats = client.get("/api/v1/accounts/stats", headers=HEADERS).json()
    body = client.post("/api/v1/accounts/reproxy:unreachable", headers=HEADERS).json()

    assert body["unreachable"] == 1
    assert body["queued"] == 1
    assert stats["unreachable"] == 1, "the button's count is the set it acts on"
    assert [task.payload["phone"] for task in _tasks("reproxy_and_verify")] == [SELL_PHONE]


def test_the_row_says_whether_it_can_be_dialled(selling_world, client) -> None:
    _unlock(client)
    _undialable(SELL_PHONE)

    rows = client.get("/api/v1/accounts", params={"page_size": 200}, headers=HEADERS).json()[
        "items"
    ]
    [row] = [row for row in rows if row["phone"] == SELL_PHONE]
    assert row["dialable"] is False

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == SELL_PHONE))
        assert account.dialable is False


@pytest.mark.asyncio
async def test_a_verify_that_reaches_a_sold_account_answers_instead_of_failing(
    selling_world,
) -> None:
    """Eleven of these died at 07:31 on 2026-09-18 on the laptop, three attempts each: a *Verify*
    over a selection that held sold rows. The door refuses them now; a task queued before it, or
    before the account sold, answers once and is done (§260)."""
    from app.server.services.reproxy import reproxy_and_verify

    with session_scope() as session:
        inventory.get_account(session, SELL_PHONE).availability = Availability.SOLD

    report = await verification.verify_account(SELL_PHONE, owner="worker-1")
    again = await reproxy_and_verify(SELL_PHONE, owner="worker-1")

    assert report.outcome == again.outcome == "sold"
    assert ("whoami", SELL_PHONE) not in selling_world.calls, "nothing was dialled"
