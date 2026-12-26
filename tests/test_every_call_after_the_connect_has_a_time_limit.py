"""Every call on a stock account's connection has a time limit, and so has the task around it.

Found by the 2026-11-11 review (`docs/REVIEW-2026-11-11.md`, **T4**). The *connect* has been
bounded since an exit that accepted TCP and never finished the handshake stalled a 55-account
import, and a verify bounds the three steps it takes. Nothing else did. The sign-out a sale is
owed, the sign-out of other devices, a clear, the cloud-password reset, a chat scan and the
login-code reader each sent a request and waited for the answer for as long as it took — and an
exit that stops carrying the connection after it has opened never sends one. Telethon reconnects
through the same exit by itself, so the wait does not end in an error either.

The worker renews a running task's lease for as long as its handler runs, which is right for a
clear that takes nine minutes and wrong for a call that will never come back: the task held one
of the two *interactive* slots, and the account, until the app was restarted.

Two limits now, one inside the other:

* **A deadline per call, inside the adapter.** A call that is not answered in time raises —
  as a :class:`TelegramError` with words, and as a ``TimeoutError`` for the callers that
  already catch one.
* **A ceiling per task kind, in the worker.** The backstop for anything a deadline does not
  cover: a handler past its ceiling is stopped, the task is filed as failed, and the slot and
  the account are free again.

And **the operator's own accounts** (the setup review's S5): every read on one of them has its
deadline too, and the two passes that send through them — a send and a button press have none,
since what they leave at the buyer's end is not known when one passes — are bounded as a whole.
The first sync's *Getting buyer prices* had a limit for each bot's answer and none for the step.

No network. The adapter is the real one, over a client that is sent everything and answers
nothing — which is what a dead exit looks like from this side.
"""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import threading
import time
from pathlib import Path

import pytest

from app.server import worker
from app.server.domain.states import TaskState
from app.server.infra.db import session_scope
from app.server.infra.models import Task
from app.server.infra.telegram import VerifyOutcome
from app.server.infra.telegram import telethon_gateway as adapter
from app.server.infra.telegram.gateway import (
    AccountCredential,
    AccountSnapshot,
    CallTimedOut,
    PinnedPeer,
    ScrubReport,
    ServiceChatState,
    TelegramError,
    VerifyResult,
)
from app.server.infra.telegram.telethon_gateway import (
    TelethonAccountSession,
    TelethonSellerSession,
)
from app.server.schema import ensure_schema
from app.server.services import task_triage

PHONE = "1000000001"

#: The deadline these tests give one call, and how long a test waits before it says the call
#: was still waiting. Far apart, so a slow machine does not turn a pass into a failure. 1.5 s
#: was not far enough: `[authorizations]` failed in the server gate's shards on both runs of
#: 2026-11-30, and about one run in ten on an office PC, and passed alone every time
#: (todo.md §33) -- the margin was spent by a busy machine, not by a call without a deadline.
#: Waiting longer costs nothing when the deadline works (the thread ends in milliseconds and the
#: join returns at once); a call that has none never ends, so it is still caught, only later.
DEADLINE = 0.05
STILL_WAITING = 10.0


# --------------------------------------------------------------------- a dead exit


class _Dialog:
    is_channel = False
    is_group = False
    is_user = True
    archived = False
    unread_count = 0
    entity = None


class _Dialogs:
    """`iter_dialogs`: ``ready`` conversations, then a page that never arrives."""

    def __init__(self, client: _Silent, ready: int) -> None:
        self._client = client
        self._left = ready

    def __aiter__(self) -> _Dialogs:
        return self

    async def __anext__(self) -> _Dialog:
        if self._left > 0:
            self._left -= 1
            return _Dialog()
        if self._client.dialogs_end:
            raise StopAsyncIteration
        await self._client.never("iter_dialogs")
        raise StopAsyncIteration  # pragma: no cover - never reached


class _Silent:
    """A connected client whose exit has stopped carrying anything.

    Every request is accepted and none is answered. ``answers`` names the calls that still
    work, so one call can be made to hang in the middle of a pass that was going well.
    """

    def __init__(self, *, answers: frozenset[str] = frozenset(), dialogs: int = 0) -> None:
        self.asked: list[str] = []
        self.answers = answers
        self.dialogs = dialogs
        self.dialogs_end = "iter_dialogs" in answers
        self._authorized = True

    async def never(self, what: str) -> None:
        self.asked.append(what)
        if what in self.answers:
            return
        await asyncio.Event().wait()

    async def __call__(self, request):
        await self.never(type(request).__name__)
        return _Answer()

    async def get_messages(self, *args, **kwargs):
        await self.never("get_messages")
        return []

    async def get_me(self):
        await self.never("get_me")
        return _Answer()

    async def is_user_authorized(self) -> bool:
        await self.never("is_user_authorized")
        return True

    async def delete_dialog(self, *args, **kwargs) -> None:
        await self.never("delete_dialog")

    async def download_profile_photo(self, *args, **kwargs):
        await self.never("download_profile_photo")
        return None

    async def get_entity(self, *args, **kwargs):
        await self.never("get_entity")
        return _Answer()

    async def get_dialogs(self, *args, **kwargs):
        await self.never("get_dialogs")
        return []

    async def disconnect(self) -> None:
        await self.never("disconnect")

    def iter_dialogs(self, limit=None) -> _Dialogs:
        return _Dialogs(self, self.dialogs)

    def add_event_handler(self, *args, **kwargs) -> None:
        return None

    def remove_event_handler(self, *args, **kwargs) -> None:
        return None


class _Answer:
    """Whatever Telegram would have said: empty of everything, so each step has nothing to do."""

    username = ""
    photos = ()
    users = ()
    authorizations = ()
    has_password = False


@pytest.fixture(autouse=True)
def _a_short_deadline(monkeypatch):
    monkeypatch.setattr(adapter, "call_deadline_s", lambda: DEADLINE, raising=False)
    monkeypatch.setattr(adapter, "CLOSE_DEADLINE_S", DEADLINE, raising=False)
    monkeypatch.setattr("app.server.services.safety.active", lambda phone=None: False)


def _session(client: _Silent, tmp_path: Path) -> TelethonAccountSession:
    session_file = tmp_path / "account.session"
    session_file.write_bytes(b"session")
    credential = AccountCredential(
        phone=PHONE, session_path=session_file, api_id=1, api_hash="0" * 32
    )
    return TelethonAccountSession(client, credential)


def _run(coroutine_function):
    """Run one adapter call, and fail in words if nothing stopped it waiting.

    On a thread of its own, and abandoned rather than cancelled when it overstays. A call
    with no deadline cannot be cancelled either: the adapter puts the connection down in a
    ``finally``, and through a dead exit that waits as well — so ``asyncio.wait_for`` around
    it never returns, which is the finding from the other side.
    """
    box: dict[str, object] = {}

    def target() -> None:
        try:
            box["value"] = asyncio.run(coroutine_function())
        except BaseException as exc:
            box["error"] = exc

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    thread.join(STILL_WAITING)
    if thread.is_alive():
        pytest.fail(
            f"still waiting for Telegram after {STILL_WAITING}s — nothing gave this call a "
            "time limit"
        )
    if "error" in box:
        raise box["error"]  # type: ignore[misc]
    return box.get("value")


# --------------------------------------------------------------------- a deadline per call

#: Every public call the adapter offers on a stock account's connection, and what a dead exit
#: must make of it: ``raises`` — the caller is told, in words — or the value it answers with
#: when the call is one that never raises by design.
RAISES = "raises"
CALLS: dict[str, tuple] = {
    "dialogs": (lambda s: s.dialogs(), RAISES),
    "sessions": (lambda s: s.sessions(), RAISES),
    "authorizations": (lambda s: s.authorizations(), RAISES),
    "end_other_sessions": (lambda s: s.end_other_sessions(), RAISES),
    "has_cloud_password": (lambda s: s.has_cloud_password(), RAISES),
    "reset_cloud_password": (lambda s: s.reset_cloud_password(), RAISES),
    "cancel_cloud_password_reset": (lambda s: s.cancel_cloud_password_reset(), RAISES),
    # Two questions, the password asked for and then its removal, and a deadline on each: the
    # library's own `edit_2fa` asks both with none (the adapter says so where it does not use it).
    "remove_cloud_password": (lambda s: s.remove_cloud_password("the held one"), RAISES),
    # The one call in this system that cannot be taken back. A sign-out that did not happen
    # must raise: returning would write the account sold with our session still on it.
    "log_out": (lambda s: s.log_out(), RAISES),
    # *Who am I?* answers with a verdict, never an exception: not reached is *unreachable*.
    "whoami": (lambda s: s.whoami(), VerifyResult),
    # A code that could not be read is *no code*; whether the chat could be read at all is
    # the next call's question, and it says *unreadable* rather than *empty*.
    "recent_login_code": (lambda s: s.recent_login_code(60), type(None)),
    "service_chat_state": (lambda s: s.service_chat_state(), ServiceChatState),
    # Has always had its own limit: it is a wait by design.
    "wait_for_login_code": (lambda s: s.wait_for_login_code(DEADLINE), type(None)),
    # A picture and a count, never a verdict: whatever was gathered, and no exception.
    "snapshot": (lambda s: s.snapshot(), AccountSnapshot),
    # Each step is guarded on its own against a *refusal*. Silence is the connection, and it
    # ends the pass: a report full of steps that could not be done is written on the row as
    # a clear.
    "scrub": (lambda s: s.scrub(), RAISES),
    # Must never raise upward: a failure here would mask the verdict before it.
    "close": (lambda s: s.close(), type(None)),
}


@pytest.mark.parametrize("name", sorted(CALLS))
def test_a_call_that_is_never_answered_ends(name, tmp_path):
    call, expected = CALLS[name]
    session = _session(_Silent(), tmp_path)

    if expected is RAISES:
        with pytest.raises(TelegramError) as stopped:
            _run(lambda: call(session))
        # For every caller that already catches a timeout — a verify's own retry does.
        assert isinstance(stopped.value, TimeoutError)
        assert "did not answer" in stopped.value.message
        assert PHONE in stopped.value.message
    else:
        assert isinstance(_run(lambda: call(session)), expected)


def test_the_table_above_is_every_call_the_adapter_offers():
    """A call added to the adapter without a line above is a call nobody asked this of."""
    offered = {
        name
        for name, member in inspect.getmembers(TelethonAccountSession, inspect.isfunction)
        if inspect.iscoroutinefunction(member) and not name.startswith("_")
    }
    assert offered == set(CALLS)


def test_who_am_i_through_a_dead_exit_is_unreachable_not_dead(tmp_path):
    """Not reached is never a verdict about the account (**D41**)."""
    result = _run(lambda: _session(_Silent(), tmp_path).whoami())

    assert result.outcome is VerifyOutcome.UNREACHABLE


def test_a_chat_that_could_not_be_read_is_unreadable_not_empty(tmp_path):
    """The caller that decides *the login code never came* must not decide it on a hang."""
    state = _run(lambda: _session(_Silent(), tmp_path).service_chat_state())

    assert state.unreadable is True
    assert "did not answer" in state.error


def test_a_sign_out_that_was_not_answered_still_puts_the_connection_down(tmp_path):
    client = _Silent()
    session = _session(client, tmp_path)

    with pytest.raises(TelegramError) as stopped:
        _run(session.log_out)

    assert client.asked == ["LogOutRequest", "disconnect"]
    # What settlement writes on the offer as *why the sign-out failed*: a sentence, where a
    # bare timeout is an empty line.
    assert "did not answer the sign-out" in stopped.value.message


def test_a_clear_through_a_dead_exit_ends_at_the_first_silence(tmp_path):
    """Eight steps at a deadline apiece is six minutes to learn what the first one said — and
    what comes back is recorded on the row as a clear, ending *no longer signed in*."""
    client = _Silent()

    with pytest.raises(TelegramError) as stopped:
        _run(lambda: _session(client, tmp_path).scrub())

    assert isinstance(stopped.value, TimeoutError)
    assert client.asked == ["GetUserPhotosRequest"], "it went on to the next step"


def test_a_clear_does_not_wait_once_for_every_chat(tmp_path):
    """Each chat's delete is guarded on its own, so that one refusal does not abandon the
    rest. A *hang* is not one chat's refusal: 950 chats at a deadline apiece is twelve hours
    of a pass that was over at the first one."""
    working = frozenset(
        {
            "GetUserPhotosRequest",
            "UpdateProfileRequest",
            "get_me",
            "GetContactsRequest",
            "ResetSavedRequest",
            "ClearAllDraftsRequest",
            "iter_dialogs",
        }
    )
    client = _Silent(answers=working, dialogs=40)

    with pytest.raises(TelegramError) as stopped:
        _run(lambda: _session(client, tmp_path).scrub())

    assert "clearing a chat" in stopped.value.message
    assert client.asked.count("delete_dialog") == 1, "it went on to the next chat"
    assert "GetBlockedRequest" not in client.asked, "it went on to the next step"


def test_a_step_telegram_refuses_is_still_only_that_step(tmp_path):
    """What the per-step guard is for, and must go on doing: a refusal is about the step."""
    from telethon import errors

    class _RefusesTheProfile(_Silent):
        async def __call__(self, request):
            if type(request).__name__ == "UpdateProfileRequest":
                raise errors.FrozenMethodInvalidError(request=None)
            return await super().__call__(request)

    everything = frozenset(
        {
            "GetUserPhotosRequest",
            "get_me",
            "GetContactsRequest",
            "ResetSavedRequest",
            "ClearAllDraftsRequest",
            "GetBlockedRequest",
            "GetAuthorizationsRequest",
            "is_user_authorized",
            "iter_dialogs",
        }
    )
    report = _run(lambda: _session(_RefusesTheProfile(answers=everything), tmp_path).scrub())

    assert isinstance(report, ScrubReport)
    assert report.failed == ["bio and last name"]
    assert report.still_signed_in is True


def test_a_call_that_is_answered_in_time_is_not_touched(tmp_path):
    client = _Silent(answers=frozenset({"GetPasswordRequest"}))

    assert _run(lambda: _session(client, tmp_path).has_cloud_password()) is False


def test_telegrams_own_refusal_still_arrives_as_itself(tmp_path):
    """A deadline is for silence. An answer — any answer — is passed on as it came."""
    from telethon import errors

    class _Refuses(_Silent):
        async def __call__(self, request):
            raise errors.FrozenMethodInvalidError(request=None)

    with pytest.raises(errors.FrozenMethodInvalidError):
        _run(lambda: _session(_Refuses(), tmp_path).reset_cloud_password())


# --------------------------------------------- the operator's own account (setup review S5)

#: What a dead connection makes of each public call on one of the operator's own accounts. A
#: send and a button press are not asked: they have no deadline, by design (``NO_DEADLINE``).
SELLER_CALLS: dict[str, tuple] = {
    "dialogs": (lambda s: s.dialogs(), RAISES),
    "read": (lambda s: s.read(7, "bot"), RAISES),
    "history": (lambda s: s.history(PinnedPeer(peer_id=7, kind="channel")), RAISES),
    "resolve": (lambda s: s.resolve("@a_buyer_bot"), RAISES),
    "mini_app_init_data": (lambda s: s.mini_app_init_data(PinnedPeer(peer_id=7)), RAISES),
    # The wait for a bot's answer has always had its own limit; the read it falls back on when
    # nothing came has one now.
    "await_reply": (lambda s: s.await_reply(PinnedPeer(peer_id=7), 1, 0), RAISES),
    # The read of the message whose button is pressed. The press itself has none (below).
    "click": (lambda s: s.click(PinnedPeer(peer_id=7), 1, "Sell"), RAISES),
    # Not reached is *unreachable*, never a verdict about the account (**D41**).
    "whoami": (lambda s: s.whoami(), VerifyResult),
    "snapshot": (lambda s: s.snapshot(), AccountSnapshot),
    "close": (lambda s: s.close(), type(None)),
    # Another copy's QR sign-in, approved (D259): changes nothing here if it is cut off.
    "approve_login": (lambda s: s.approve_login(b"token"), RAISES),
}

#: What a send leaves at the buyer's end is not known when a deadline passes, and a sale decides
#: whether a number reached the buyer from what it sent: a send cut off might have landed, and
#: the number would go back on sale. The passes that send have a ceiling instead.
NO_DEADLINE = {"send", "send_chat_message"}


@pytest.mark.parametrize("name", sorted(SELLER_CALLS))
def test_a_read_on_the_operators_own_account_that_is_never_answered_ends(name):
    call, expected = SELLER_CALLS[name]
    session = TelethonSellerSession(_Silent())

    if expected is RAISES:
        with pytest.raises(TelegramError) as stopped:
            _run(lambda: call(session))
        assert isinstance(stopped.value, TimeoutError)
        assert "did not answer" in stopped.value.message
        # It dials with no exit in between: the words must not send the person to one.
        assert "exit" not in stopped.value.message
        assert task_triage.is_transient(stopped.value.message)
    else:
        assert isinstance(_run(lambda: call(session)), expected)


def test_the_seller_table_is_every_call_the_operators_own_account_offers():
    offered = {
        name
        for name, member in inspect.getmembers(TelethonSellerSession, inspect.isfunction)
        if inspect.iscoroutinefunction(member) and not name.startswith("_")
    }
    assert offered == set(SELLER_CALLS) | NO_DEADLINE


def test_who_am_i_on_the_operators_own_account_unanswered_is_unreachable():
    result = _run(lambda: TelethonSellerSession(_Silent()).whoami())

    assert result.outcome is VerifyOutcome.UNREACHABLE


def test_every_kind_that_sends_through_a_connected_account_has_a_ceiling():
    """A send and a press have no deadline, so the passes that make them are bounded whole."""
    for kind in ("sync_prices_all", "sync_buyer_books"):
        ceiling = worker.CEILING_SECONDS.get(kind)
        assert ceiling and ceiling > 0, f"{kind} may run for ever"
        # Several times its own work: a few minutes, a bot that does not answer given 45 s.
        assert ceiling >= 30 * 60


def test_a_price_pass_stopped_at_its_ceiling_closes_its_run_and_its_account(monkeypatch):
    """Stopped inside a send that never came back: the account's lock is given back, and the
    run on its Sync history is closed rather than *running* for good."""
    from types import SimpleNamespace

    from sqlalchemy import select

    from app.server.domain.states import SellerRole, SyncRunStatus
    from app.server.infra.models import Buyer, SellerAccount, SyncRun
    from app.server.services import price_sync

    ensure_schema()
    with session_scope() as session:
        session.add(SellerAccount(phone=PHONE, label="own", authorized=True, role=SellerRole.BOTH))
        session.add(
            Buyer(
                key="tglion",
                display_name="TG-Lion",
                bot_handle="@tglion_bot",
                active=True,
                peer_id=7,
                commands={"prices": "/list"},
            )
        )
    closed: list[str] = []

    class _Stuck:
        async def whoami(self):
            return SimpleNamespace(outcome=VerifyOutcome.ALIVE, detail="", retry_after_s=None)

        async def send(self, *_):
            await asyncio.Event().wait()

        async def close(self) -> None:
            closed.append("closed")

    async def opened(_phone):
        return _Stuck()

    monkeypatch.setattr(price_sync, "open_seller", opened)
    monkeypatch.setitem(worker.CEILING_SECONDS, "sync_prices_all", DEADLINE)
    with session_scope() as session:
        task_id = worker.enqueue(session, "sync_prices_all", {}).id

    assert worker.run_once("worker-test") is True

    task = _task(task_id)
    assert "stopped after" in (task.last_error or "")
    # An hour more, and an hour more again, asked every buyer three times over: the hourly pass
    # is its next try.
    assert task.state is TaskState.DEAD, "a pass stopped at its limit was queued again"
    assert closed == ["closed"], "the account was not given back"
    with session_scope() as session:
        (run,) = session.scalars(select(SyncRun).where(SyncRun.kind == "price_sync"))
        assert run.status is SyncRunStatus.FAILED and run.finished_at is not None
        assert "time limit" in (run.error or "")


def test_a_pass_stopped_while_it_waited_for_the_account_leaves_no_one_holding_it():
    """The wait for an account in use was a thread blocked in ``acquire``, which a stop cannot
    reach: it took the lock a moment after the pass was stopped, and kept it, so every later
    open of the account waited out the wait and was refused as busy until a restart."""
    from app.server.services import sellers

    sellers.reset_locks()
    lock = sellers._seller_lock(PHONE)

    async def stopped_while_waiting() -> bool:
        lock.acquire()  # a run holds the account
        waiting = asyncio.ensure_future(sellers.open_seller(PHONE))
        await asyncio.sleep(0.2)
        waiting.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await waiting
        lock.release()  # the run ends
        await asyncio.sleep(0.3)
        free = lock.acquire(blocking=False)
        if free:
            lock.release()
        return free

    try:
        assert _run(stopped_while_waiting) is True, "something took the lock and kept it"
    finally:
        sellers.reset_locks()


# --------------------------------------------------------------------- a ceiling per task


def _queued(kind: str) -> int:
    ensure_schema()
    with session_scope() as session:
        return worker.enqueue(session, kind, {"phone": PHONE}).id


def _task(task_id: int) -> Task:
    with session_scope() as session:
        task = session.get(Task, task_id)
        session.expunge(task)
        return task


def test_a_task_that_never_comes_back_is_stopped_at_its_ceiling(monkeypatch):
    """What a dead exit did to an interactive slot: held it until the app was restarted."""
    put_down: list[str] = []

    async def never(_payload):
        try:
            await asyncio.Event().wait()
        finally:
            put_down.append("the handler's own finally ran")

    monkeypatch.setitem(worker._handlers, "end_other_sessions", never)
    monkeypatch.setitem(worker.CEILING_SECONDS, "end_other_sessions", DEADLINE)
    task_id = _queued("end_other_sessions")

    started = time.monotonic()
    assert worker.run_once("worker-test") is True
    assert time.monotonic() - started < STILL_WAITING, "the slot was not given back"

    task = _task(task_id)
    # A failure like any other: tried again, and dead — with its notice — on the last attempt.
    assert task.state is TaskState.PENDING
    assert task.lease_owner is None
    assert "stopped" in (task.last_error or "") and "ceiling" not in (task.last_error or "")
    assert put_down, "the handler was abandoned, not stopped: its connection is still open"


def test_a_task_that_finishes_in_time_is_not_touched(monkeypatch):
    async def quick(_payload):
        return {"done": True}

    monkeypatch.setitem(worker._handlers, "end_other_sessions", quick)
    monkeypatch.setitem(worker.CEILING_SECONDS, "end_other_sessions", 5)
    task_id = _queued("end_other_sessions")

    assert worker.run_once("worker-test") is True

    task = _task(task_id)
    assert task.state is TaskState.DONE and task.result == {"done": True}


def test_a_handlers_own_timeout_is_its_own_failure(monkeypatch):
    """The words on the task must be the handler's, not *ran too long*."""

    async def times_out(_payload):
        raise TimeoutError("the buyer did not answer")

    monkeypatch.setitem(worker._handlers, "end_other_sessions", times_out)
    monkeypatch.setitem(worker.CEILING_SECONDS, "end_other_sessions", 5)
    task_id = _queued("end_other_sessions")

    assert worker.run_once("worker-test") is True

    assert _task(task_id).last_error == "the buyer did not answer"


def test_every_kind_that_dials_a_stock_account_has_a_ceiling():
    """The kinds T4 named, and the others that open the same connection."""
    for kind in (
        "verify_account",
        "reproxy_and_verify",
        "provider_exit_and_verify",
        "conversation_scan",
        "read_login_code",
        "settle_offer",
        "end_other_sessions",
        "scrub_account",
        "reset_cloud_password",
        "cancel_cloud_password_reset",
        "remove_cloud_password",
    ):
        ceiling = worker.CEILING_SECONDS.get(kind)
        assert ceiling and ceiling > 0, f"{kind} may run for ever"


def test_every_async_kind_has_a_ceiling_or_says_it_has_none():
    """Named, like the lanes: a new kind chooses, rather than inheriting *no limit* by
    being forgotten."""
    asynchronous = {
        kind for kind, func in worker._handlers.items() if inspect.iscoroutinefunction(func)
    }

    assert asynchronous - set(worker.CEILING_SECONDS) == set()
    # …and nothing is listed that cannot be stopped: a thread is not a coroutine.
    assert set(worker.CEILING_SECONDS) - asynchronous == set()


def test_a_ceiling_is_longer_than_the_work_it_bounds():
    """A verify's own budget is three bounded steps and a retry; a ceiling under that would
    stop work that is going well."""
    from app.server.services.verification import verify_lease_seconds

    assert worker.CEILING_SECONDS["verify_account"] > verify_lease_seconds()
    # A clear of 950 chats ran nine minutes on the operator's machine.
    assert worker.CEILING_SECONDS["scrub_account"] >= 30 * 60
    # A login-code read may be asked to wait ten minutes (`timeout_s`, le=600), between a
    # connect, two reads of the service chat and a close.
    assert worker.CEILING_SECONDS["read_login_code"] > 600 + 4 * 45 + 10


# --------------------------------------------------------------------- and afterwards


def test_a_task_that_died_of_silence_is_given_its_one_later_try(tmp_path):
    """The triage gives a dead task one more attempt, an hour on, when what killed it was
    passing: *a timeout, a refused connection, an exit that was down*. It tells by the words,
    and these two sentences are written for a person, so neither says *timeout*."""
    with pytest.raises(TelegramError) as stopped:
        _run(lambda: _session(_Silent(), tmp_path).dialogs())

    assert task_triage.is_transient(stopped.value.message)
    assert task_triage.is_transient(
        "stopped after 30 minutes without finishing — longer than conversation_scan is ever "
        "given. Whatever it was waiting for did not answer"
    )
    # …and Telegram's own answer about the account is still not one.
    assert not task_triage.is_transient(
        "You tried to use a method that is not available for frozen accounts"
    )


def test_the_operators_own_number_is_not_written_out_in_an_error():
    """The words go onto a task row, into the log and onto the screen."""
    session = TelethonSellerSession(_Silent(), "8801711000003")
    with pytest.raises(CallTimedOut) as silent:
        _run(lambda: session.history(PinnedPeer(peer_id=7, kind="channel")))
    assert "8801711000003" not in str(silent.value), str(silent.value)
    assert "003" in str(silent.value), "and it still says which account"
