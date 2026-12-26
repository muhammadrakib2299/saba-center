"""A wait Telegram names during the first sync is waited out, and the steps behind it wait too.

Found by the review of the installed app's first run (2026-11-25, the setup review's S6). The
operator's own account's client is built with ``flood_sleep_threshold=0``, so that a wait is
raised rather than slept through — but only the connect turned it into the gateway's
:class:`FloodWait`. On the chat list itself, the read Telegram is quickest to answer with one, it
came out as Telethon's ``FloodWaitError``. The worker's ``except FloodWait`` did not match it, so
the scan was an ordinary failure: tried again after two seconds and four, and dead on the third,
inside a wait that is routinely minutes long. Its retry also put it behind the history, the
prices and the books, which then ran first and read nothing.

Held here:

* the seller session raises Telegram's waits as the gateway's, with the seconds, on the chat
  list, a chat's messages, a send and a button press;
* the scan that meets one is waiting, not failed, and the wait is written on the account;
* the worker puts the scan back past Telegram's figure, with the attempt given back and the
  words on the row, and the account's Sync history does not call it a failure;
* a first sync's history, prices and books wait for their scan, and say so, and run once it
  has ended;
* and a task that waits for an account in use gives up after a day of it, counted from the first
  wait rather than from when it was queued, rather than every ninety seconds for ever; a scan
  that gives up closes its row, so the next hour's scan is not refused;
* and a scan's wait leaves the card well once it has passed (the second review of the setup
  work): the wait is written on the account, not its sentence.

No network: the adapter is the real one, over a client that answers with Telegram's waits.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from telethon import errors

from app.server import worker
from app.server.domain.states import ConversationScanStatus, SyncRunStatus, TaskState
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import ConversationScan, SellerAccount, SettingRow, SyncRun, Task
from app.server.infra.telegram import PinnedPeer, VerifyOutcome, set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.infra.telegram.gateway import FloodWait
from app.server.infra.telegram.telethon_gateway import TelethonSellerSession
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import conversations
from app.server.services.sellers import SellerBusyError, reset_locks

PHONE = "8801711000003"
LOCAL = {"x-requested-with": "tg-sell"}
#: Telegram's figure: eight minutes, the size of wait a fresh account's chat list meets.
WAIT = 480


def _wait(kind=errors.FloodWaitError, seconds: int = WAIT):
    return kind(request=None, capture=seconds)


class _Waiting:
    """A connected account's client that Telegram answers with a wait on every call."""

    def __init__(self, wait=None) -> None:
        self.wait = wait or _wait()

    def iter_dialogs(self, **_):
        return self

    def __aiter__(self):
        return self

    async def __anext__(self):
        raise self.wait

    async def get_messages(self, *_, **__):
        raise self.wait

    async def send_message(self, *_, **__):
        raise self.wait

    async def disconnect(self) -> None:
        return None


class _Gateway(FakeGateway):
    """The in-memory Telegram, except that this account's session is the real adapter."""

    def __init__(self, client) -> None:
        super().__init__()
        self.client = client

    async def seller_session(self, phone, session_path):
        return TelethonSellerSession(self.client)


@pytest.fixture(autouse=True)
def _account():
    ensure_schema()
    reset_locks()
    with session_scope() as session:
        session.add(SellerAccount(phone=PHONE, label="the operator's own", authorized=True))
    yield
    set_gateway(None)
    reset_locks()


def _seller() -> SellerAccount:
    with session_scope() as session:
        row = session.scalar(select(SellerAccount).where(SellerAccount.phone == PHONE))
        session.expunge(row)
        return row


def _task(task_id: int) -> Task:
    with session_scope() as session:
        row = session.get(Task, task_id)
        session.expunge(row)
        return row


def _about(moment, seconds: float) -> bool:
    return moment is not None and abs((moment - utcnow()).total_seconds() - seconds) < 30


# ------------------------------------------------------------------- the adapter


@pytest.mark.parametrize(
    ("call", "wait"),
    [
        (lambda s: s.dialogs(), _wait()),
        (lambda s: s.history(PinnedPeer(peer_id=7, kind="channel")), _wait()),
        (lambda s: s.read(7, "bot"), _wait(errors.FloodPremiumWaitError)),
        (lambda s: s.send(PinnedPeer(peer_id=7), "/prices"), _wait(errors.SlowModeWaitError)),
        (lambda s: s.click(PinnedPeer(peer_id=7), 1, "Sell"), _wait()),
    ],
    ids=["chat list", "history", "read", "send", "button"],
)
def test_the_seller_session_raises_telegrams_wait_as_the_gateways(call, wait):
    session = TelethonSellerSession(_Waiting(wait))

    with pytest.raises(FloodWait) as asked:
        asyncio.run(call(session))

    assert asked.value.retry_after_s == WAIT
    assert f"wait {WAIT}s" in asked.value.message
    assert PHONE not in asked.value.message, "the number is not put on a screen in a sentence"


def test_a_wait_at_a_button_is_the_callers_not_a_press_that_came_to_nothing():
    """The press is guarded against anything going wrong, and read as *no answer*: a wait put
    in that guard would be spent as a 45-second listen for a reply that cannot come."""

    sell = SimpleNamespace(text="Sell")
    menu = SimpleNamespace(rows=[SimpleNamespace(buttons=[sell])])

    class _Menu(_Waiting):
        """TG-Lion's *Select price list type* with its *Sell* button, which Telegram makes wait."""

        def add_event_handler(self, *_, **__) -> None:
            return None

        def remove_event_handler(self, *_, **__) -> None:
            return None

        async def get_messages(self, *_, **__):
            async def click(**_):
                raise _wait()

            return SimpleNamespace(
                id=1, message="Select price list type", reply_markup=menu, click=click
            )

    with pytest.raises(FloodWait) as asked:
        asyncio.run(TelethonSellerSession(_Menu()).click(PinnedPeer(peer_id=7), 1, "Sell"))

    assert asked.value.retry_after_s == WAIT


# ------------------------------------------------------------------- the scan


def _scan() -> int:
    with session_scope() as session:
        seller = session.scalar(select(SellerAccount).where(SellerAccount.phone == PHONE))
        return conversations.create_seller_scan(session, seller.id).id


def test_a_scan_that_meets_a_wait_is_waiting_and_the_wait_is_on_the_account():
    set_gateway(_Gateway(_Waiting()))
    scan_id = _scan()

    with pytest.raises(FloodWait):  # the worker's to defer
        asyncio.run(conversations.run_seller_scan(scan_id))

    with session_scope() as session:
        scan = session.get(ConversationScan, scan_id)
        assert scan.status is ConversationScanStatus.PENDING, "a wait was written down as failed"
        assert scan.error is None
    assert _about(_seller().cooldown_until, WAIT), "the wait was not written on the account"


def test_the_worker_waits_out_telegrams_figure_instead_of_trying_again_in_two_seconds():
    """Three tries in six seconds, inside an eight-minute wait, and a dead scan."""
    set_gateway(_Gateway(_Waiting()))
    with session_scope() as session:
        task_id = worker.enqueue(
            session, "seller_conversation_scan", {"scan_id": _scan(), "store_details": True}
        ).id

    assert worker.run_once("worker-test") is True

    task = _task(task_id)
    assert task.state is TaskState.PENDING
    assert task.attempts == 0, "a wait is not an attempt"
    assert _about(task.next_run_at, WAIT), "put back on its own clock, not Telegram's"
    assert task.last_error == f"Telegram asked us to wait {WAIT}s before trying again."
    with session_scope() as session:
        (run,) = session.scalars(select(SyncRun).where(SyncRun.kind == "seller_conversations"))
        # As a price pass's try that met a busy account is closed (D74): no red row for a wait.
        assert run.status is SyncRunStatus.COMPLETED and run.skipped == 1
        assert run.error is None and run.finished_at is not None


# ------------------------------------------------------------------- the steps behind it


@pytest.fixture
def client() -> TestClient:
    set_gateway(FakeGateway())
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


def _key() -> dict[str, str]:
    from app.server.services import api_keys

    with session_scope() as session:
        token = api_keys.mint(session, name="k", scopes=["sellers.manage"]).token
    return {**LOCAL, "x-api-key": token}


def _first_sync(client: TestClient) -> dict[str, int]:
    answer = client.post(f"/api/v1/sellers/{PHONE}/first-sync", headers=_key())
    assert answer.status_code == 202, answer.text
    return {task["kind"]: task["id"] for task in answer.json()["tasks"]}


def _put_back(task_id: int, seconds: float) -> None:
    """Where the worker leaves a task it defers: queued, for later."""
    with session_scope() as session:
        row = session.get(Task, task_id)
        row.state = TaskState.PENDING
        row.next_run_at = utcnow() + timedelta(seconds=seconds)
        row.last_error = f"Telegram asked us to wait {WAIT}s before trying again."


def test_the_steps_after_a_waiting_scan_wait_for_it_and_say_so(client):
    ids = _first_sync(client)
    with session_scope() as session:
        session.get(Task, ids["seller_sync"]).state = TaskState.DONE
    _put_back(ids["seller_conversation_scan"], WAIT)

    while worker.run_once("worker-test"):
        pass

    later = ("seller_history_sync", "sync_prices_all", "sync_buyer_books")
    for kind in later:
        task = _task(ids[kind])
        assert task.state is TaskState.PENDING, f"{kind} ran before the scan it reads along"
        assert task.attempts == 0
        assert task.last_error == "waiting for the scan of this account's chats to finish"
        assert _about(task.next_run_at, WAIT + worker.SCAN_LOOK_AGAIN.total_seconds())
    polled = client.get(
        f"/api/v1/sellers/{PHONE}/first-sync",
        params={"tasks": ",".join(str(ids[kind]) for kind in later)},
        headers=_key(),
    ).json()["tasks"]
    assert {task["error"] for task in polled} == {
        "waiting for the scan of this account's chats to finish"
    }, "the screen is told why each step waits"


def test_a_step_runs_once_its_scan_has_ended_however_it_ended(client):
    ids = _first_sync(client)
    with session_scope() as session:
        session.get(Task, ids["seller_sync"]).state = TaskState.DONE
        scan = session.get(Task, ids["seller_conversation_scan"])
        scan.state = TaskState.DEAD
        scan.last_error = "gave up"

    while worker.run_once("worker-test"):
        pass

    history = _task(ids["seller_history_sync"])
    assert history.state is TaskState.DONE, "a scan that ended holds nothing back"
    assert history.last_error is None


def test_a_step_with_no_scan_named_is_not_held_back(client):
    """The hourly passes, and *Try again* without the scan: nothing to wait for."""
    with session_scope() as session:
        task_id = worker.enqueue(session, "seller_history_sync", {"phone": PHONE}).id

    assert worker.run_once("worker-test") is True

    assert _task(task_id).state is TaskState.DONE


# ------------------------------------------------------------------- an account in use


def _in_use_since(task_id: int, ago: timedelta) -> None:
    """A task the worker put back for an account in use, ``ago`` since the first time."""
    with session_scope() as session:
        row = session.get(Task, task_id)
        row.result = {"busy_since": (utcnow() - ago).isoformat()}


def test_a_task_that_waited_a_day_for_an_account_in_use_gives_up_and_says_so(monkeypatch):
    async def busy(_payload):
        raise SellerBusyError(f"{PHONE} is being used by something else right now.")

    monkeypatch.setitem(worker._handlers, "sync_buyer_books", busy)
    with session_scope() as session:
        task_id = worker.enqueue(session, "sync_buyer_books", {}).id
    _in_use_since(task_id, worker.BUSY_GIVE_UP_AFTER + timedelta(minutes=1))

    assert worker.run_once("worker-test") is True

    task = _task(task_id)
    assert task.state is TaskState.DEAD
    assert "stayed in use for 1d" in (task.last_error or "")
    assert PHONE not in (task.last_error or "")


def test_the_day_is_counted_from_the_first_wait_for_the_account_not_from_the_task(monkeypatch):
    """A first-sync step that sat a day behind its scan, or a pass held a day by a locked vault,
    died at its first ninety-second wait for an account in use: *in use for 1d*."""

    async def busy(_payload):
        raise SellerBusyError(f"{PHONE} is being used by something else right now.")

    monkeypatch.setitem(worker._handlers, "sync_buyer_books", busy)
    with session_scope() as session:
        old = worker.enqueue(session, "sync_buyer_books", {})
        old.created_at = utcnow() - timedelta(days=2)
        task_id = old.id

    assert worker.run_once("worker-test") is True

    task = _task(task_id)
    assert task.state is TaskState.PENDING, "a task two days old met the account in use once"
    assert task.last_error == "the connected account was in use; waiting for it"
    first = datetime.fromisoformat(task.result["busy_since"])
    assert abs((utcnow() - first).total_seconds()) < 30, "the first wait is the one kept"

    # Put back and met in use again: the day still runs from the first time.
    with session_scope() as session:
        session.get(Task, task_id).next_run_at = utcnow()
    assert worker.run_once("worker-test") is True
    assert _task(task_id).result["busy_since"] == first.isoformat()


def test_a_scan_that_gave_up_on_an_account_in_use_is_closed_and_the_next_hour_scans_again(
    monkeypatch,
):
    """The scan row was put back to *pending* at each wait, and a task that gave up never ran
    it again. The row then refused every scan after it: the hourly pass skipped the account each
    hour without a word, and *Rescan* answered 409, where before the cap the scan was tried
    until the account came free."""
    import app.server.services.sellers as sellers_module

    async def busy(phone: str):
        raise SellerBusyError(f"{phone} is being used by something else right now.")

    monkeypatch.setattr(sellers_module, "open_seller", busy)
    scan_id = _scan()
    with session_scope() as session:
        task_id = worker.enqueue(
            session, "seller_conversation_scan", {"scan_id": scan_id, "store_details": True}
        ).id
    _in_use_since(task_id, worker.BUSY_GIVE_UP_AFTER + timedelta(minutes=1))

    assert worker.run_once("worker-test") is True

    assert _task(task_id).state is TaskState.DEAD
    with session_scope() as session:
        scan = session.get(ConversationScan, scan_id)
        assert scan.status is ConversationScanStatus.FAILED, "the scan was left pending"
        assert "stayed in use for 1d" in scan.error and scan.finished_at is not None

    queued = worker._seller_conversation_rescan({})

    assert queued == {"queued": [PHONE]}, "the next hour passed the account over"


def test_a_scan_no_task_will_finish_does_not_refuse_the_cards_rescan(client):
    """A scan row left *pending* with nothing behind it — its task lost with the app, or given
    up before its row was closed — was closed only by the first sync."""
    stale = _scan()

    for path in ("conversation-scan", "conversation-scan/rescan"):
        answer = client.post(
            f"/api/v1/sellers/{PHONE}/{path}", json={"store_details": True}, headers=_key()
        )
        assert answer.status_code == 202, answer.text
        with session_scope() as session:
            session.get(Task, answer.json()["id"]).state = TaskState.DEAD

    with session_scope() as session:
        left = session.get(ConversationScan, stale)
        assert left.status is ConversationScanStatus.FAILED
        assert "No task was left to finish this scan" in left.error


def test_a_scan_that_waited_out_telegrams_wait_leaves_the_card_well(client):
    """The scan wrote Telegram's sentence on the account with the wait. Only a health check
    clears that sentence, so once the wait had passed and the scan had gone through, the card
    read *failing*, *Telegram asked us to wait 480s*, and the header picked it as the worst
    account. The scan meets a wait more than anything else: every account, every hour."""
    set_gateway(_Gateway(_Waiting()))
    with session_scope() as session:
        task_id = worker.enqueue(
            session, "seller_conversation_scan", {"scan_id": _scan(), "store_details": True}
        ).id
    assert worker.run_once("worker-test") is True
    assert _task(task_id).state is TaskState.PENDING
    waiting = client.get(f"/api/v1/sellers/{PHONE}", headers=_key()).json()
    assert waiting["state"] == "cooldown", "while the wait lasts, the card says so"

    # The wait passes, and the scan goes through.
    with session_scope() as session:
        account = session.scalar(select(SellerAccount).where(SellerAccount.phone == PHONE))
        account.cooldown_until = utcnow() - timedelta(seconds=1)
        session.get(Task, task_id).next_run_at = utcnow() - timedelta(seconds=1)
    set_gateway(FakeGateway())
    assert worker.run_once("worker-test") is True
    assert _task(task_id).state is TaskState.DONE

    card = client.get(f"/api/v1/sellers/{PHONE}", headers=_key()).json()
    assert card["state"] != "error" and card["sync_health"] != "failing", card
    assert card["last_error"] is None


# ------------------------------------------------------------------- one buyer's menu


@pytest.mark.parametrize("at", ["the send", "the press", "the opening of its app"])
def test_a_wait_ends_the_price_pass_through_that_account_and_is_written_on_it(monkeypatch, at):
    """The wait is the account's and not the buyer's. Filed as TG-Lion's error, it sent the pass
    straight on to the next buyer through the same account, into the same wait, and nothing told
    the next pass or the worker (``todo.md`` §27). The run is closed, not left *running*."""
    from app.server.domain.states import SellerRole, Transport
    from app.server.infra.models import Buyer
    from app.server.infra.telegram import Message
    from app.server.services import price_sync

    with session_scope() as session:
        session.scalar(
            select(SellerAccount).where(SellerAccount.phone == PHONE)
        ).role = SellerRole.BOTH
        for key, peer in (("tglion", 7), ("tgget", 8)):
            session.add(
                Buyer(
                    key=key,
                    display_name=key,
                    bot_handle=f"@{key}",
                    active=True,
                    peer_id=peer,
                    commands={"prices": "/list"},
                )
            )
        session.flush()
        if at == "the opening of its app":
            first = session.scalar(select(Buyer).where(Buyer.key == "tglion"))
            first.transport = Transport.MINI_APP
    asked: list[int] = []

    class _Account:
        async def whoami(self):
            return SimpleNamespace(outcome=VerifyOutcome.ALIVE, detail="", retry_after_s=None)

        async def mini_app_init_data(self, peer):
            asked.append(peer.peer_id)
            raise FloodWait("Telegram is asking us to wait 30s.", retry_after_s=30)

        async def send(self, peer, text):
            asked.append(peer.peer_id)
            if at == "the send":
                raise FloodWait("Telegram is asking us to wait 30s.", retry_after_s=30)
            return Message(id=1, peer_id=peer.peer_id, text=text, at="", outgoing=True)

        async def await_reply(self, peer, after_id, timeout_s, *, quiet_s=None):
            if peer.peer_id != 7:
                return []
            menu = "Select price list type"
            return [Message(id=2, peer_id=7, text=menu, at="", buttons=("Sell",))]

        async def click(self, peer, message_id, label):
            raise FloodWait("Telegram is asking us to wait 30s.", retry_after_s=30)

        async def close(self) -> None:
            return None

    async def opened(_phone):
        return _Account()

    monkeypatch.setattr(price_sync, "open_seller", opened)

    before = utcnow()
    with pytest.raises(FloodWait) as waited:
        asyncio.run(price_sync.sync_all())

    assert waited.value.retry_after_s == 30, "the worker puts the task back past it"
    assert asked == [7], "the next buyer was asked through an account Telegram told to wait"
    with session_scope() as session:
        account = session.scalar(select(SellerAccount).where(SellerAccount.phone == PHONE))
        assert account.cooldown_until is not None
        assert account.cooldown_until >= before + timedelta(seconds=29)
        (run,) = session.scalars(select(SyncRun).where(SyncRun.kind == "price_sync"))
        assert run.status is not SyncRunStatus.RUNNING and run.finished_at is not None
        assert "30" in (run.error or "")


def test_a_wait_met_by_the_refresh_button_is_written_on_the_account_too(monkeypatch):
    """*Refresh* beside one buyer's prices. The next hour's pass walked into the same wait."""
    from app.server.domain.states import SellerRole
    from app.server.infra.models import Buyer
    from app.server.services import price_sync

    with session_scope() as session:
        session.scalar(
            select(SellerAccount).where(SellerAccount.phone == PHONE)
        ).role = SellerRole.BOTH
        session.add(
            Buyer(
                key="tglion",
                display_name="tglion",
                bot_handle="@tglion",
                active=True,
                peer_id=7,
                commands={"prices": "/list"},
            )
        )

    class _Account:
        async def send(self, peer, text):
            raise FloodWait("Telegram is asking us to wait 30s.", retry_after_s=30)

        async def close(self) -> None:
            return None

    async def opened(_phone):
        return _Account()

    monkeypatch.setattr(price_sync, "open_seller", opened)
    before = utcnow()
    with pytest.raises(FloodWait):
        asyncio.run(price_sync.sync_one("tglion"))
    with session_scope() as session:
        account = session.scalar(select(SellerAccount).where(SellerAccount.phone == PHONE))
        assert account.cooldown_until is not None
        assert account.cooldown_until >= before + timedelta(seconds=29)


def test_a_first_sync_waiting_for_its_scan_does_not_hold_the_hourly_pass_back(client):
    """Its price and books steps stand in the queue for as long as the scan is put back, and the
    hour's own pass, for every buyer and account, was taken for queued already."""
    from app.server import jobs

    with session_scope() as session:
        worker.enqueue(session, "sync_prices_all", {"after_scan": 1})
    with session_scope() as session:
        assert "sync_prices_all" in jobs.schedule_due(session)
    with session_scope() as session:
        session.delete(session.get(SettingRow, jobs.last_run_key("sync_prices_all")))
    with session_scope() as session:
        assert "sync_prices_all" not in jobs.schedule_due(session), "the hour's own is queued once"
