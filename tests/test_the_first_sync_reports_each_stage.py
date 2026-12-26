"""A first sync is reported by the tasks it queued, one for each of its stages.

Found by the review of the installed app's first run (2026-11-25, S13): nothing in ``tests/``
asked for a first sync. ``POST /sellers/{phone}/first-sync`` queues the work a freshly connected
account needs and answers with the tasks' ids; the screen polls ``GET`` with those ids and draws
one stage per kind (``features/profile/firstSync.ts``, whose node tests hold the drawing and that
it draws every kind queued here, in this order). Polling by id is the point: "the latest task of
this kind" would report an hourly price pull as this account's first sync (``FirstSyncOut``).

Held here: one task per kind in ``FIRST_SYNC_KINDS``, in that order, each still to run, the scan's
naming the scan row it fills; the states asked for, in the order asked, with a task's own error;
ids that are not tasks, or not numbers, left out; the request on the audit log with its tasks
and no phone number; an account that is not here, and a key that may not connect accounts,
refused.

And what each stage did (the setup review's S2). A task that ended *done* is not one that did its
work: every first-sync handler can end done with nothing done — the account check turns a failure
to connect into *unreachable*, the history and price passes decline when nothing is reachable
yet, a price pass notes each buyer it could not ask and goes on. The screen drew *Done* for all
of them and toasted *prices current*. So an ended task carries an outcome read from its own
report — ``ok``, ``partial`` (with how many problems), ``skipped`` or ``failed`` — and a note in
its own words. The scan that finds the account signed out ends its run and says so, rather than
dying on a ``KeyError`` three times.

And no stage is dropped (the setup review's S9). One scan at a time per account, and the hourly
pass queues one for every account: a scan already queued or running is the one the sync follows,
where the step used to be left out without a word and its stage waited for the whole sync.

And the chat list is not walked three times in a minute (the setup review's S10): the sign-in
walks it, and the scan; the account check takes the photo alone.

And a running step says how far it has got (the setup review's S5): the price, books and history
passes write which buyer they are on, of how many, and the poll says how long the try has run,
by the server's clock.
"""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

import app.server.services.sellers as sellers_module
from app.server import worker
from app.server.api.routes.sellers import FIRST_SYNC_KINDS
from app.server.domain.states import ConversationScanStatus, SyncRunStatus, TaskState
from app.server.infra.db import session_scope
from app.server.infra.models import AuditEvent, ConversationScan, SellerAccount, SyncRun, Task
from app.server.infra.telegram import VerifyOutcome, set_gateway
from app.server.infra.telegram.fake import FakeGateway, FakeSeller
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import conversations as conversations_service
from app.server.services import seller_health
from app.server.services.buyer_history import HistoryReport
from app.server.services.price_sync import SyncReport

LOCAL = {"x-requested-with": "tg-sell"}
PHONE = "8801711000001"


@pytest.fixture
def client() -> TestClient:
    ensure_schema()
    with session_scope() as session:
        session.add(SellerAccount(phone=PHONE, label="the operator's own", authorized=True))
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


def _key(*scopes: str) -> dict[str, str]:
    from app.server.services import api_keys

    with session_scope() as session:
        token = api_keys.mint(session, name=f"k{len(scopes)}", scopes=list(scopes)).token
    return {**LOCAL, "x-api-key": token}


def _start(client: TestClient) -> list[dict]:
    answer = client.post(f"/api/v1/sellers/{PHONE}/first-sync", headers=_key("sellers.manage"))
    assert answer.status_code == 202, answer.text
    return answer.json()["tasks"]


def _poll(client: TestClient, tasks: str) -> list[dict]:
    answer = client.get(
        f"/api/v1/sellers/{PHONE}/first-sync", params={"tasks": tasks}, headers=_key()
    )
    assert answer.status_code == 200, answer.text
    return answer.json()["tasks"]


def test_one_task_for_each_stage_in_the_order_shown(client):
    tasks = _start(client)

    assert [task["kind"] for task in tasks] == list(FIRST_SYNC_KINDS)
    assert {task["state"] for task in tasks} == {"pending"}, "queued, none run yet"
    assert len({task["id"] for task in tasks}) == len(tasks)
    with session_scope() as session:
        scan = session.scalar(select(ConversationScan))
        assert scan is not None and scan.status == ConversationScanStatus.PENDING
        scan_task = session.get(
            Task, tasks[FIRST_SYNC_KINDS.index("seller_conversation_scan")]["id"]
        )
        assert scan_task.payload["scan_id"] == scan.id, (
            "the scan task fills the scan row made for it"
        )


def test_the_poll_reports_the_tasks_asked_for_in_the_order_asked(client):
    ids = [task["id"] for task in _start(client)]
    # The worker took the account check and finished it, gave up on the scan with its reason,
    # and is reading the history; the rest wait their turn.
    with session_scope() as session:
        session.get(Task, ids[0]).state = TaskState.DONE
        scan = session.get(Task, ids[1])
        scan.state = TaskState.DEAD
        scan.last_error = "Telegram asked us to wait 480 s"
        session.get(Task, ids[2]).state = TaskState.LEASED

    reported = _poll(client, ",".join(map(str, ids)))

    assert [(task["kind"], task["state"], task["error"]) for task in reported] == [
        ("seller_sync", "done", None),
        ("seller_conversation_scan", "dead", "Telegram asked us to wait 480 s"),
        ("seller_history_sync", "leased", None),
        ("sync_prices_all", "pending", None),
        ("sync_buyer_books", "pending", None),
    ]
    backwards = _poll(client, ",".join(map(str, reversed(ids))))
    assert [task["id"] for task in backwards] == list(reversed(ids))


def test_ids_that_are_not_tasks_are_left_out(client):
    ids = [task["id"] for task in _start(client)]

    reported = _poll(client, f"{ids[0]},999999,abc,,-3,{ids[1]}")

    assert [task["id"] for task in reported] == [ids[0], ids[1]]
    assert _poll(client, "") == []


def test_the_request_is_on_the_audit_log_with_its_tasks(client):
    ids = [task["id"] for task in _start(client)]

    with session_scope() as session:
        event = session.scalar(
            select(AuditEvent).where(AuditEvent.action == "seller.first_sync_requested")
        )
    assert event is not None
    assert event.after["tasks"] == ids
    assert PHONE not in str(event.after), "the number is masked on the log"


def test_an_account_that_is_not_here_is_refused(client):
    answer = client.post("/api/v1/sellers/8801799999999/first-sync", headers=_key("sellers.manage"))

    assert answer.status_code == 404


def test_a_key_that_may_not_connect_accounts_is_refused_and_queues_nothing(client):
    answer = client.post(f"/api/v1/sellers/{PHONE}/first-sync", headers=_key())

    assert answer.status_code == 403
    with session_scope() as session:
        queued = session.scalar(
            select(func.count(Task.id)).where(Task.kind.in_(list(FIRST_SYNC_KINDS)))
        )
    assert queued == 0


# ------------------------------------------------------------- what each stage did (S2)

SIGNED_OUT = "Signed out at Telegram's end — reconnect this account to use it."
NOTHING_REACHABLE = (
    "no buyer bot or price channel is reachable from this account yet — "
    "scan its conversations first"
)


def _ended(task_id: int, result: dict | None, *, state=TaskState.DONE, error=None) -> None:
    with session_scope() as session:
        row = session.get(Task, task_id)
        row.state = state
        row.result = result
        row.last_error = error


def _reported(client: TestClient, task_id: int) -> dict:
    (task,) = _poll(client, str(task_id))
    return task


def _said(task: dict) -> tuple:
    return task["outcome"], task["note"], task["problems"]


def _scan(buyers_reached: list[str]) -> dict:
    linked = {"buyers_reached": buyers_reached, "buyers_pinned": [], "channels_attached": []}
    return {"scan_id": 1, "total": 40, "counts": {"total": 40}, "linked": linked}


def _history(**fields) -> dict:
    report = HistoryReport(phone=PHONE, days=90)
    for name, value in fields.items():
        setattr(report, name, value)
    return report.as_dict()


@pytest.mark.parametrize(
    ("kind", "result", "said"),
    [
        # The account check: alive, or what it found instead, in the check's own words.
        ("seller_sync", {"phone": PHONE, "outcome": "alive"}, ("ok", None, 0)),
        (
            "seller_sync",
            {"phone": PHONE, "outcome": "unreachable", "detail": "Could not reach Telegram: no"},
            ("failed", "Could not reach Telegram: no", 0),
        ),
        ("seller_sync", {"phone": PHONE, "outcome": "dead"}, ("failed", SIGNED_OUT, 0)),
        (
            "seller_sync",
            {"phone": PHONE, "skipped": True, "reason": "The account has no exit"},
            ("skipped", "The account has no exit", 0),
        ),
        # The scan: read, and whether any buyer's bot was among the chats.
        ("seller_conversation_scan", _scan(["tglion"]), ("ok", None, 0)),
        (
            "seller_conversation_scan",
            _scan([]),
            ("ok", "No buyer's bot is in this account's chats yet", 0),
        ),
        (
            "seller_conversation_scan",
            {"scan_id": 1, "total": 0, "counts": {}, "session_dead": True},
            ("failed", SIGNED_OUT, 0),
        ),
        # The history: declined, read with problems, or nothing read at all.
        (
            "seller_history_sync",
            HistoryReport(phone=PHONE, days=90).decline(NOTHING_REACHABLE).as_dict(),
            ("skipped", NOTHING_REACHABLE, 0),
        ),
        (
            "seller_history_sync",
            _history(buyers=["tglion"], errors=["tgget: timed out"]),
            ("partial", "tgget: timed out", 1),
        ),
        (
            "seller_history_sync",
            _history(errors=[f"seller {PHONE}: could not open it"]),
            ("failed", f"seller {PHONE}: could not open it", 1),
        ),
        (
            "seller_history_sync",
            _history(buyers=["tglion"], channels=["tglion:Prices"]),
            ("ok", None, 0),
        ),
        # The prices: asked, asked with problems, none asked, or not asked at all.
        ("sync_prices_all", SyncReport(asked=["tglion"]).as_dict(), ("ok", None, 0)),
        (
            "sync_prices_all",
            SyncReport(asked=["tglion"], errors=["tgget: no reply to /list", "x: y"]).as_dict(),
            ("partial", "tgget: no reply to /list", 2),
        ),
        (
            "sync_prices_all",
            SyncReport(errors=["tglion: Could not find the input entity"]).as_dict(),
            ("failed", "tglion: Could not find the input entity", 1),
        ),
        (
            "sync_prices_all",
            SyncReport().decline("no Telegram account is connected").as_dict(),
            ("skipped", "no Telegram account is connected", 0),
        ),
        (
            # A decline that came with errors tried every account and reached none.
            "sync_prices_all",
            SyncReport(errors=[f"seller {PHONE}: unreachable"])
            .decline("no connected account could be reached to pull prices")
            .as_dict(),
            ("failed", "no connected account could be reached to pull prices", 1),
        ),
        (
            "sync_prices_all",
            SyncReport(skipped=["tglion: no price command configured"]).as_dict(),
            ("skipped", "tglion: no price command configured", 0),
        ),
        # The books: read, or nothing to read through this account yet.
        ("sync_buyer_books", SyncReport(balances=["tglion"]).as_dict(), ("ok", None, 0)),
        (
            "sync_buyer_books",
            SyncReport().as_dict(),
            ("skipped", "No buyer's books could be read through this account yet", 0),
        ),
    ],
)
def test_an_ended_stage_says_what_its_task_did(client, kind, result, said):
    task = next(task for task in _start(client) if task["kind"] == kind)

    _ended(task["id"], result)

    assert _said(_reported(client, task["id"])) == said


def test_a_stage_still_to_run_has_no_outcome_and_one_that_gave_up_failed(client):
    ids = [task["id"] for task in _start(client)]
    with session_scope() as session:
        session.get(Task, ids[1]).state = TaskState.LEASED
    _ended(ids[2], None, state=TaskState.DEAD, error="Telegram asked us to wait 480 s")

    reported = _poll(client, ",".join(map(str, ids)))

    assert [_said(task) for task in reported[:3]] == [
        (None, None, 0),
        (None, None, 0),
        ("failed", "Telegram asked us to wait 480 s", 0),
    ]


def test_the_account_check_says_what_it_found_in_words(client, monkeypatch):
    """The note is the check's own sentence, kept with the task: the row's error can change by
    the next check."""

    async def unreachable(phone: str, **_: object) -> str:
        with session_scope() as session:
            row = session.scalar(select(SellerAccount).where(SellerAccount.phone == phone))
            row.last_error = "Could not reach Telegram: the exit did not answer"
        return "unreachable"

    monkeypatch.setattr(seller_health, "check_one", unreachable)

    result = asyncio.run(seller_health.sync_one_seller(PHONE))

    assert result == {
        "phone": PHONE,
        "outcome": "unreachable",
        "detail": "Could not reach Telegram: the exit did not answer",
    }


def test_a_scan_that_finds_the_account_signed_out_ends_its_run_and_says_so(client, monkeypatch):
    """It died on ``report["counts"]["total"]`` — a ``KeyError`` three times over, a run left
    *running* for each try, and a stage that read *Failed: 'total'*."""
    with session_scope() as session:
        seller = session.scalar(select(SellerAccount).where(SellerAccount.phone == PHONE))
        scan_id = conversations_service.create_seller_scan(session, seller.id).id

    async def signed_out(phone: str):
        raise RuntimeError("The key is not registered in the system (caused by GetDialogsRequest)")

    monkeypatch.setattr(sellers_module, "open_seller", signed_out)

    result = asyncio.run(
        worker._seller_conversation_scan({"scan_id": scan_id, "store_details": True})
    )

    assert result["session_dead"] is True and result["total"] == 0
    with session_scope() as session:
        (run,) = session.scalars(select(SyncRun).where(SyncRun.kind == "seller_conversations"))
        assert run.status is SyncRunStatus.FAILED and run.finished_at is not None
        assert run.error == SIGNED_OUT


# --------------------------------------------------------- running steps again (S7)


def _first_scan_finished() -> None:
    """A retry is offered once the sync has settled, so its scan is no longer running."""
    with session_scope() as session:
        for scan in session.scalars(select(ConversationScan)):
            scan.status = ConversationScanStatus.COMPLETED


def _retry(client: TestClient, kinds: list[str]):
    return client.post(
        f"/api/v1/sellers/{PHONE}/first-sync",
        json={"kinds": kinds},
        headers=_key("sellers.manage"),
    )


def test_a_retry_queues_only_the_steps_it_names_in_the_order_shown(client):
    """*Try again* on the first sync's screen runs the steps that did not do their work. The
    toast it replaced sent the person to the card's *Sync now*, which runs the check alone."""
    _start(client)
    _first_scan_finished()

    answer = _retry(client, ["sync_buyer_books", "seller_history_sync", "seller_conversation_scan"])

    assert answer.status_code == 202, answer.text
    assert [task["kind"] for task in answer.json()["tasks"]] == [
        "seller_conversation_scan",
        "seller_history_sync",
        "sync_buyer_books",
    ]
    with session_scope() as session:
        events = session.scalars(
            select(AuditEvent)
            .where(AuditEvent.action == "seller.first_sync_requested")
            .order_by(AuditEvent.id)
        ).all()
    assert [event.after["kinds"] for event in events] == [
        list(FIRST_SYNC_KINDS),
        ["seller_conversation_scan", "seller_history_sync", "sync_buyer_books"],
    ]


@pytest.mark.parametrize("body", [{}, {"kinds": []}])
def test_no_steps_named_runs_them_all(client, body):
    answer = client.post(
        f"/api/v1/sellers/{PHONE}/first-sync", json=body, headers=_key("sellers.manage")
    )

    assert answer.status_code == 202, answer.text
    assert [task["kind"] for task in answer.json()["tasks"]] == list(FIRST_SYNC_KINDS)


def test_a_step_the_first_sync_does_not_have_is_refused_and_nothing_is_queued(client):
    answer = _retry(client, ["seller_sync", "verify_account"])

    assert answer.status_code == 422
    assert "verify_account" in answer.json()["detail"]
    with session_scope() as session:
        assert session.scalar(select(func.count(Task.id))) == 0


# --------------------------------------------------- the newest first sync, again (S4)


def _latest(client: TestClient, phone: str = PHONE):
    return client.get(f"/api/v1/sellers/{phone}/first-sync/latest", headers=_key())


def test_an_account_with_no_first_sync_has_none_to_open(client):
    answer = _latest(client)

    assert answer.status_code == 200, answer.text
    assert answer.json() == {"tasks": [], "requested_at": None}


def test_a_first_sync_closed_on_screen_can_be_opened_again(client):
    """Its ids lived only in the dialog that started it: the ✕, a stray click on the dimmed page
    or Escape lost the progress for good, with the sync still running."""
    started = _start(client)

    answer = _latest(client).json()

    assert [task["id"] for task in answer["tasks"]] == [task["id"] for task in started]
    assert answer["requested_at"] is not None


def test_after_a_retry_each_stage_is_its_newest_task(client):
    started = {task["kind"]: task["id"] for task in _start(client)}
    _first_scan_finished()
    again = {
        task["kind"]: task["id"]
        for task in _retry(client, ["seller_conversation_scan", "seller_history_sync"]).json()[
            "tasks"
        ]
    }

    answer = _latest(client).json()

    assert [task["id"] for task in answer["tasks"]] == [
        started["seller_sync"],
        again["seller_conversation_scan"],
        again["seller_history_sync"],
        started["sync_prices_all"],
        started["sync_buyer_books"],
    ]


def test_an_older_first_sync_is_not_mixed_into_a_newer_one(client):
    first = {task["kind"]: task["id"] for task in _start(client)}
    _first_scan_finished()
    second = _start(client)

    answer = _latest(client).json()

    assert [task["id"] for task in answer["tasks"]] == [task["id"] for task in second]
    assert not set(first.values()) & {task["id"] for task in answer["tasks"]}


# ------------------------------------------------- a scan already running is followed (S9)


def _scans() -> list[ConversationScan]:
    with session_scope() as session:
        scans = session.scalars(select(ConversationScan).order_by(ConversationScan.id)).all()
        session.expunge_all()
        return list(scans)


def test_a_scan_the_hourly_pass_queued_is_the_one_the_sync_follows(client):
    """The comment said a scan already running was reused; the code dropped the step. Its stage
    then had no task, waited for the whole sync, and kept the bar short of full."""
    worker._seller_conversation_rescan({})
    with session_scope() as session:
        (hourly,) = session.scalars(select(Task).where(Task.kind == "seller_conversation_scan"))
        hourly_id = hourly.id

    tasks = _start(client)

    assert [task["kind"] for task in tasks] == list(FIRST_SYNC_KINDS), "no stage is dropped"
    scan_task = tasks[FIRST_SYNC_KINDS.index("seller_conversation_scan")]
    assert scan_task["id"] == hourly_id, "the scan already queued is the one followed"
    assert len(_scans()) == 1, "and no second scan of the account was made"
    assert _latest(client).json()["tasks"][1]["id"] == hourly_id


def test_a_scan_already_running_is_followed_while_it_runs(client):
    """Connected again, or the sync started again, while a scan is under way."""
    first = {task["kind"]: task["id"] for task in _start(client)}
    with session_scope() as session:
        session.get(Task, first["seller_conversation_scan"]).state = TaskState.LEASED

    again = _retry(client, ["seller_conversation_scan", "seller_history_sync"]).json()["tasks"]

    assert [task["kind"] for task in again] == ["seller_conversation_scan", "seller_history_sync"]
    assert again[0]["id"] == first["seller_conversation_scan"]
    assert again[0]["state"] == "leased"
    assert len(_scans()) == 1


def test_a_scan_no_task_will_finish_is_closed_and_a_new_one_queued(client):
    """A scan row whose task was lost with the app reads *running* for ever, and refused every
    scan after it: the first sync, the card's *Scan conversations* and the hourly pass alike."""
    with session_scope() as session:
        seller = session.scalar(select(SellerAccount).where(SellerAccount.phone == PHONE))
        session.add(
            ConversationScan(seller_account_id=seller.id, status=ConversationScanStatus.RUNNING)
        )

    tasks = _start(client)

    left, fresh = _scans()
    assert left.status is ConversationScanStatus.FAILED and left.finished_at is not None
    assert "No task was left to finish this scan" in left.error
    assert fresh.status is ConversationScanStatus.PENDING
    with session_scope() as session:
        scan_task = session.get(
            Task, tasks[FIRST_SYNC_KINDS.index("seller_conversation_scan")]["id"]
        )
        assert scan_task.payload == {"scan_id": fresh.id, "store_details": True}


def test_another_accounts_first_sync_is_not_this_ones(client):
    other = "8801711000002"
    with session_scope() as session:
        session.add(SellerAccount(phone=other, label="another", authorized=True))
    _start(client)

    assert _latest(client, other).json()["tasks"] == []
    assert _latest(client, "8801799999999").status_code == 404


# ------------------------------------------- the chat list, walked once by the sync (S10)


@pytest.fixture
def telegram():
    """The in-memory Telegram, with this account on it: a face and forty chats."""
    gateway = FakeGateway()
    gateway.sellers[PHONE] = FakeSeller(
        photo=b"\xff\xd8 a face",
        dialogs={"total": 40, "private": 30, "bots": 6, "groups": 3, "channels": 1},
    )
    set_gateway(gateway)
    yield gateway
    set_gateway(None)


def _check(payload: dict) -> dict:
    return asyncio.run(worker._seller_sync(payload))


def _account() -> SellerAccount:
    with session_scope() as session:
        row = session.scalar(select(SellerAccount).where(SellerAccount.phone == PHONE))
        session.expunge(row)
        return row


def test_the_first_syncs_check_takes_the_photo_and_leaves_the_chats_to_the_scan(client, telegram):
    """The sign-in walks the account's chat list, the check walked it again, and the scan a third
    time, all inside a minute: the read Telegram is quickest to answer with a flood wait. The
    counts the check wrote were rewritten by the scan moments later."""
    check = next(task for task in _start(client) if task["kind"] == "seller_sync")
    with session_scope() as session:
        payload = dict(session.get(Task, check["id"]).payload)

    assert _check(payload)["outcome"] == "alive"

    assert ("photo", PHONE) in telegram.seller_calls
    assert ("snapshot", PHONE) not in telegram.seller_calls, "the chat list was walked"
    account = _account()
    assert account.has_photo is True
    assert account.dialogs_at is None, "the counts are the scan's to write"


def test_sync_now_still_reads_the_face_and_the_chats(client, telegram):
    """The card's *Sync now* is the one way to refresh the counts by hand: it still walks."""
    assert _check({"phone": PHONE})["outcome"] == "alive"

    assert ("snapshot", PHONE) in telegram.seller_calls
    account = _account()
    assert account.dialogs["total"] == 40 and account.dialogs_at is not None
    assert account.has_photo is True


def test_the_adapter_takes_the_photo_alone_when_asked():
    """The real adapter, over a client that records what it was asked: no chat list is walked."""
    from app.server.infra.telegram.telethon_gateway import TelethonSellerSession

    class _Client:
        walked = False

        async def download_profile_photo(self, who, file):
            file.write(b"\xff\xd8 a face")
            return who

        def iter_dialogs(self, **_):
            self.walked = True
            raise AssertionError("the chat list was walked")

    client = _Client()
    snapshot = asyncio.run(TelethonSellerSession(client).snapshot(chats=False))

    assert snapshot.photo == b"\xff\xd8 a face"
    assert snapshot.scanned is False and snapshot.dialogs == {}
    assert client.walked is False


# ------------------------------------------------ a running step says how far it has got (S5)


def test_a_running_pass_says_which_buyer_it_is_on_and_for_how_long(client):
    """*Getting buyer prices* was one *Working…* for minutes, naming no buyer and no time."""
    from datetime import timedelta

    from app.server.infra.db import utcnow

    prices = next(task for task in _start(client) if task["kind"] == "sync_prices_all")
    with session_scope() as session:
        row = session.get(Task, prices["id"])
        row.state = TaskState.LEASED
        row.started_at = utcnow() - timedelta(seconds=95)
        row.result = {"progress": {"done": 1, "total": 4, "current": "TG-Lion"}}

    reported = _reported(client, prices["id"])

    assert reported["progress"] == {"done": 1, "total": 4, "current": "TG-Lion"}
    assert 95 <= reported["running_s"] < 125, "counted by the server, from when this try began"


def test_a_step_not_running_has_no_progress_and_no_time(client):
    ids = [task["id"] for task in _start(client)]
    _ended(ids[3], {"progress": {"done": 4, "total": 4, "current": "x"}, "asked": ["tglion"]})

    for task in _poll(client, ",".join(map(str, ids))):
        assert task["progress"] is None and task["running_s"] is None


def test_the_price_pass_tells_each_buyer_as_it_comes_to_it(client, monkeypatch):
    from types import SimpleNamespace

    from app.server.domain.states import SellerRole
    from app.server.infra.models import Buyer
    from app.server.services import price_sync

    with session_scope() as session:
        session.scalar(
            select(SellerAccount).where(SellerAccount.phone == PHONE)
        ).role = SellerRole.BOTH
        for key, name, peer in (("tglion", "TG-Lion", 7), ("tgget", "TG GET", 8)):
            session.add(
                Buyer(key=key, display_name=name, bot_handle=f"@{key}", active=True, peer_id=peer)
            )

    class _Account:
        async def whoami(self):
            return SimpleNamespace(outcome=VerifyOutcome.ALIVE, detail="", retry_after_s=None)

        async def close(self) -> None:
            return None

    async def opened(_phone):
        return _Account()

    monkeypatch.setattr(price_sync, "open_seller", opened)
    told: list[tuple[int, int, str]] = []

    asyncio.run(price_sync.sync_all(progress=lambda *step: told.append(step)))

    assert told == [(0, 2, "TG-Lion"), (1, 2, "TG GET")]


def test_the_worker_writes_a_passes_progress_on_its_task(client):
    prices = next(task for task in _start(client) if task["kind"] == "sync_prices_all")
    with session_scope() as session:
        row = session.get(Task, prices["id"])
        row.state = TaskState.LEASED
        row.result = {"progress": {"done": 3, "total": 4, "current": "an earlier try's"}}
    token = worker._current_task_id.set(prices["id"])
    try:
        tell = worker._pass_progress()
        with session_scope() as session:
            assert session.get(Task, prices["id"]).result is None, "a try starts with none"
        tell(0, 2, "TG-Lion")
    finally:
        worker._current_task_id.reset(token)

    with session_scope() as session:
        assert session.get(Task, prices["id"]).result == {
            "progress": {"done": 0, "total": 2, "current": "TG-Lion"}
        }


def test_the_history_pass_tells_each_buyer_and_channel_as_it_comes_to_them(client, telegram):
    from app.server.domain.states import ConversationType
    from app.server.infra.models import AccountConversation, Buyer, BuyerChannel
    from app.server.services.buyer_history import sync_seller_history

    with session_scope() as session:
        seller = session.scalar(select(SellerAccount).where(SellerAccount.phone == PHONE))
        buyer = Buyer(
            key="tglion", display_name="TG-Lion", bot_handle="@tglion", active=True, peer_id=7
        )
        session.add(buyer)
        session.flush()
        session.add(
            BuyerChannel(buyer_id=buyer.id, channel_peer_id=9, title="TG-Lion Prices", active=True)
        )
        scan = ConversationScan(
            seller_account_id=seller.id, status=ConversationScanStatus.COMPLETED
        )
        session.add(scan)
        session.flush()
        for peer, kind in ((7, ConversationType.BOT), (9, ConversationType.CHANNEL)):
            session.add(
                AccountConversation(
                    seller_account_id=seller.id,
                    scan_id=scan.id,
                    external_conversation_id=peer,
                    conversation_type=kind,
                )
            )
    told: list[tuple[int, int, str]] = []

    asyncio.run(sync_seller_history(PHONE, progress=lambda *step: told.append(step)))

    assert told == [(0, 2, "TG-Lion"), (1, 2, "TG-Lion Prices")]


def test_a_retry_that_meets_a_running_scan_names_it_and_the_steps_after_it(client):
    """The answer once left the step out when a scan was under way already, and the line that opens
    the sync again kept the older one."""
    _start(client)
    _first_scan_finished()
    worker._seller_conversation_rescan({})
    with session_scope() as session:
        hourly = session.scalar(
            select(Task.id)
            .where(Task.kind == "seller_conversation_scan", Task.state == TaskState.PENDING)
            .order_by(Task.id.desc())
        )

    alone = _retry(client, ["seller_conversation_scan"]).json()["tasks"]
    assert [task["id"] for task in alone] == [hourly]

    more = _retry(client, ["seller_conversation_scan", "seller_history_sync"]).json()["tasks"]
    assert [task["kind"] for task in more] == ["seller_conversation_scan", "seller_history_sync"]
    assert more[0]["id"] == hourly

    latest = {task["kind"]: task["id"] for task in _latest(client).json()["tasks"]}
    assert latest["seller_conversation_scan"] == hourly
    assert latest["seller_history_sync"] == more[1]["id"]
