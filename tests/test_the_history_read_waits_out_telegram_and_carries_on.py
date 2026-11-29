"""Telegram's wait in the middle of the ninety-day read is waited out, and the read carries on.

Found on the owner's own installed app (2026-11-29, 0.2.3). A freshly connected account's first
sync read TG-Lion's chat — 11,706 messages in ninety days — a hundred at a time, and after
about thirty pages Telegram asked for 26 seconds. The pass wrote that down as TG-Lion's problem
and went on to the next chat, into the same wait: TG GET, NewOne, BOT-STAR and both of NewOne's
channels were refused in the same second, the step ended *Done · 6 problems*, and nothing came
back for it. *Try again* read another three thousand of TG-Lion's messages and met the wait
again. Five passes in, three buyers still had no message on record.

The worker has waited out Telegram's own figure since the setup review's S6 — the task put back
past it, the attempt given back — but only for a wait that reaches it, and this pass kept every
one to itself.

Held here:

* a wait met while a chat is read ends the pass there: what was read is kept, the chats after it
  are not dialled into the same wait, and none of them is called a problem;
* the worker puts the read back past Telegram's figure with the attempt given back, the account's
  Sync history has no failure for it, and what was read before the wait is reconciled at once;
* run again, the read carries on from where it stopped and reaches every chat;
* the wait is the read's own and is not written on the account: the first sync asks the buyers
  for their prices through it meanwhile, and a pause on the account had it answer *no Telegram
  account is connected*;
* a wait on the account itself — at the connect, or when it is asked who it is — is waited out
  the same way, and so is an account in use, which was written down as a failure;
* the five-minute top-up of every account reads the others, then waits for the one Telegram
  held up, and passes over one in use.

No network: the in-memory Telegram, with a limit on how many reads it answers.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
from sqlalchemy import func, select

import app.server.services.sellers as sellers_module
from app.server import worker
from app.server.domain.states import (
    ConversationScanStatus,
    ConversationType,
    SyncRunStatus,
    TaskState,
)
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import (
    AccountConversation,
    Buyer,
    BuyerChannel,
    BuyerChannelPost,
    BuyerMessage,
    ConversationScan,
    SellerAccount,
    SyncRun,
    Task,
)
from app.server.infra.telegram import Message, VerifyOutcome, set_gateway
from app.server.infra.telegram.fake import FakeGateway, FakeSeller, FakeSellerSession
from app.server.infra.telegram.gateway import FloodWait
from app.server.schema import ensure_schema
from app.server.services import balancer, buyer_history
from app.server.services.sellers import SellerBusyError, reset_locks

PHONE = "8801711000005"
OTHER = "8801711000006"
#: Telegram's figure on the owner's account, each of the five times.
WAIT = 26
LION, GET, PRICES = 7, 8, 9


class _Reading(FakeSellerSession):
    """A connected account whose reads of a chat count against Telegram's limit."""

    async def history(self, peer, limit=100, since=None, after_id=None):
        self._gateway.spend(self._phone, peer.peer_id)
        return await super().history(peer, limit=limit, since=since, after_id=after_id)

    async def read(self, peer_id, kind, **how):
        self._gateway.spend(self._phone, peer_id)
        return await super().read(peer_id, kind, **how)


class _Telegram(FakeGateway):
    """The in-memory Telegram, with its limit on reading: so many reads are answered for an
    account, and every one after that is asked to wait."""

    def __init__(self, **answered: int) -> None:
        super().__init__()
        self.left = dict(answered)
        self.asked: list[tuple[str, int]] = []

    def spend(self, phone: str, peer_id: int) -> None:
        self.asked.append((phone, peer_id))
        left = self.left.get(phone)
        if left is None:
            return
        if left <= 0:
            raise FloodWait(
                f"Telegram is asking us to wait {WAIT}s before using this account again.",
                retry_after_s=WAIT,
            )
        self.left[phone] = left - 1

    async def seller_session(self, phone, session_path):
        return _Reading(self, phone)


def _said(peer_id: int, count: int) -> list[Message]:
    """``count`` messages in a chat, an hour apart, the newest an hour old."""
    now = utcnow()
    return [
        Message(
            id=number,
            peer_id=peer_id,
            text=f"line {number}",
            at=(now - timedelta(hours=count + 1 - number)).isoformat(),
            outgoing=False,
        )
        for number in range(1, count + 1)
    ]


def _account(phone: str) -> None:
    """A connected account that has TG-Lion's bot, TG GET's bot and TG-Lion's channel among its
    chats."""
    with session_scope() as session:
        seller = SellerAccount(phone=phone, label="the operator's own", authorized=True)
        session.add(seller)
        session.flush()
        scan = ConversationScan(
            seller_account_id=seller.id, status=ConversationScanStatus.COMPLETED
        )
        session.add(scan)
        session.flush()
        for peer, kind in (
            (LION, ConversationType.BOT),
            (GET, ConversationType.BOT),
            (PRICES, ConversationType.CHANNEL),
        ):
            session.add(
                AccountConversation(
                    seller_account_id=seller.id,
                    scan_id=scan.id,
                    external_conversation_id=peer,
                    conversation_type=kind,
                )
            )


@pytest.fixture
def telegram(monkeypatch):
    """One account, two buyers and a price channel; TG-Lion's chat is longer than one read."""
    ensure_schema()
    reset_locks()
    balancer.reset()
    # A first read of four and pages of two, for the chat of ten that follows: the real figures
    # (3,000 and 100) are the same shape and a test of thousands of rows.
    monkeypatch.setattr(buyer_history, "HISTORY_MESSAGE_LIMIT", 4)
    monkeypatch.setattr(buyer_history, "BACKFILL_PAGE", 2)
    with session_scope() as session:
        lion = Buyer(
            key="tglion", display_name="TG-Lion", bot_handle="@tglion", active=True, peer_id=LION
        )
        get = Buyer(
            key="tgget", display_name="TG GET", bot_handle="@tgget", active=True, peer_id=GET
        )
        session.add_all([lion, get])
        session.flush()
        session.add(
            BuyerChannel(
                buyer_id=lion.id, channel_peer_id=PRICES, title="TG-Lion Prices", active=True
            )
        )
    _account(PHONE)
    # Two reads are answered — the first four messages, and one page back — and then the wait.
    gateway = _Telegram(**{PHONE: 2})
    gateway.sellers[PHONE] = FakeSeller()
    gateway.chat(LION).history = _said(LION, 10)
    gateway.chat(GET).history = _said(GET, 2)
    gateway.chat(PRICES).history = _said(PRICES, 2)
    set_gateway(gateway)
    yield gateway
    set_gateway(None)
    reset_locks()
    balancer.reset()


def _on_record(peer_id: int, phone: str = PHONE) -> int:
    with session_scope() as session:
        seller = session.scalar(select(SellerAccount).where(SellerAccount.phone == phone))
        return session.scalar(
            select(func.count(BuyerMessage.id)).where(
                BuyerMessage.seller_account_id == seller.id, BuyerMessage.peer_id == peer_id
            )
        )


def _task(task_id: int) -> Task:
    with session_scope() as session:
        row = session.get(Task, task_id)
        session.expunge(row)
        return row


def _seller(phone: str = PHONE) -> SellerAccount:
    with session_scope() as session:
        row = session.scalar(select(SellerAccount).where(SellerAccount.phone == phone))
        session.expunge(row)
        return row


def _history_runs() -> list[SyncRun]:
    with session_scope() as session:
        rows = session.scalars(
            select(SyncRun).where(SyncRun.kind == "buyer_history").order_by(SyncRun.id)
        ).all()
        session.expunge_all()
        return rows


def _about(moment, seconds: float) -> bool:
    return moment is not None and abs((moment - utcnow()).total_seconds() - seconds) < 20


def _now(task_id: int) -> None:
    """Telegram's wait has passed: the task's turn has come again."""
    with session_scope() as session:
        session.get(Task, task_id).next_run_at = utcnow() - timedelta(seconds=1)


# ------------------------------------------------------------------- the pass


def test_a_wait_ends_the_pass_there_and_the_chats_after_it_are_not_dialled(telegram):
    report = asyncio.run(buyer_history.sync_seller_history(PHONE))

    assert report.wait_s == WAIT
    assert _on_record(LION) == 6, "what was read before the wait is kept"
    assert report.messages_stored == 6
    # The read that met the wait was the last one made: TG GET and the channel were not asked.
    assert telegram.asked == [(PHONE, LION)] * 3
    assert report.errors == [], "a wait is not a problem with a chat"
    assert report.buyers == [] and report.channels == [], "TG-Lion's chat is only part read"


def test_a_pass_that_met_a_wait_is_not_a_failure_on_the_sync_history(telegram):
    asyncio.run(buyer_history.sync_seller_history(PHONE))

    (run,) = _history_runs()
    assert run.status is SyncRunStatus.COMPLETED and run.finished_at is not None
    assert (run.failed, run.error) == (0, None)
    assert (run.discovered, run.processed, run.updated) == (3, 0, 6)


def test_the_wait_is_the_reads_own_and_the_account_stays_free_for_the_prices(telegram):
    """Telegram limits how fast a chat's history is read; the buyers still answer through the
    account meanwhile, as they did on the owner's — *Getting buyer prices · Done* inside the
    wait. A pause on the account would have that step say no account is connected."""
    from app.server.domain.states import SellerRole
    from app.server.services.price_sync import sellers_for

    with session_scope() as session:
        session.scalar(
            select(SellerAccount).where(SellerAccount.phone == PHONE)
        ).role = SellerRole.BOTH

    asyncio.run(buyer_history.sync_seller_history(PHONE))

    assert _seller().cooldown_until is None
    with session_scope() as session:
        assert [row.phone for row in sellers_for(session, SellerRole.PRICES)] == [PHONE]


# ------------------------------------------------------------------- the worker


def test_the_worker_puts_the_read_back_past_telegrams_wait_and_it_carries_on(telegram):
    with session_scope() as session:
        task_id = worker.enqueue(session, "seller_history_sync", {"phone": PHONE}).id

    assert worker.run_once("worker-test") is True

    task = _task(task_id)
    assert task.state is TaskState.PENDING, "the step ended with the chats unread"
    assert task.attempts == 0, "a wait is not an attempt"
    assert _about(task.next_run_at, WAIT), "put back on its own clock, not Telegram's"
    assert task.last_error == f"Telegram asked us to wait {WAIT}s before trying again."
    with session_scope() as session:
        reconciling = session.scalars(select(Task).where(Task.kind == "reconcile_all")).all()
        assert len(reconciling) == 1, "what was read before the wait waits for the rest"

    # The wait passes, and Telegram answers again.
    telegram.left[PHONE] = 100
    _now(task_id)
    while worker.run_once("worker-test"):
        pass

    task = _task(task_id)
    assert task.state is TaskState.DONE and task.last_error is None
    assert task.result["buyers"] == ["tglion", "tgget"]
    assert task.result["channels"] == ["tglion:TG-Lion Prices"]
    assert task.result["errors"] == [] and "wait_s" not in task.result
    assert (_on_record(LION), _on_record(GET)) == (10, 2), "carried on from where it stopped"
    with session_scope() as session:
        assert session.scalar(select(func.count(BuyerChannelPost.id))) == 2
    assert _seller().history_synced_at is not None


def test_a_read_that_keeps_meeting_the_wait_gets_further_each_time(telegram):
    """The owner's account: three thousand messages a pass, and the wait again."""
    with session_scope() as session:
        task_id = worker.enqueue(session, "seller_history_sync", {"phone": PHONE}).id
    seen = []

    for _ in range(4):
        telegram.left[PHONE] = 2
        _now(task_id)
        assert worker.run_once("worker-test") is True
        seen.append(_on_record(LION))
        if _task(task_id).state is TaskState.DONE:
            break
        # The reconcile it queued takes its turn before the read's next one.
        while _task(task_id).next_run_at > utcnow() and worker.run_once("worker-test"):
            pass

    assert seen == sorted(seen) and seen[-1] == 10, seen
    assert _task(task_id).attempts <= 1, "no attempt was spent on a wait"


# ------------------------------------------------------------------- the account itself


def test_an_account_in_use_is_waited_for_not_failed(telegram, monkeypatch):
    async def busy(phone: str):
        raise SellerBusyError(f"{phone} is being used by something else right now.")

    monkeypatch.setattr(sellers_module, "open_seller", busy)
    with session_scope() as session:
        task_id = worker.enqueue(session, "seller_history_sync", {"phone": PHONE}).id

    assert worker.run_once("worker-test") is True

    task = _task(task_id)
    assert task.state is TaskState.PENDING and task.attempts == 0
    assert task.last_error == "the connected account was in use; waiting for it"
    (run,) = _history_runs()
    assert run.status is SyncRunStatus.COMPLETED and run.error is None
    # Its three chats, none of them read and none of them failed.
    assert (run.discovered, run.skipped, run.failed) == (3, 3, 0)


def test_a_wait_at_the_connect_is_waited_out_too(telegram, monkeypatch):
    async def asked_to_wait(phone: str):
        raise FloodWait("Telegram is asking us to wait 300s.", retry_after_s=300)

    monkeypatch.setattr(sellers_module, "open_seller", asked_to_wait)
    with session_scope() as session:
        task_id = worker.enqueue(session, "seller_history_sync", {"phone": PHONE}).id

    assert worker.run_once("worker-test") is True

    task = _task(task_id)
    assert task.state is TaskState.PENDING and task.attempts == 0
    assert _about(task.next_run_at, 300)
    (run,) = _history_runs()
    assert run.status is SyncRunStatus.COMPLETED and (run.failed, run.error) == (0, None)


def test_a_wait_when_the_account_is_asked_who_it_is_is_the_accounts(telegram):
    """That wait is on the account, not on a read, so it is written there: the passes that
    choose an account pass over it until it is over."""
    telegram.sellers[PHONE] = FakeSeller(
        outcome=VerifyOutcome.UNREACHABLE,
        detail="Telegram is asking us to wait 40s before using this account again.",
        retry_after_s=40,
    )

    report = asyncio.run(buyer_history.sync_seller_history(PHONE))

    assert report.wait_s == 40 and report.errors == []
    assert telegram.asked == [], "no chat was asked for"
    assert _about(_seller().cooldown_until, 40)
    (run,) = _history_runs()
    assert run.status is SyncRunStatus.COMPLETED and run.error is None


def test_a_chat_that_cannot_be_read_is_still_one_chats_problem(telegram, monkeypatch):
    """What the pass has always done for anything that is not a wait: say so, and go on."""
    telegram.left = {}
    reading = _Reading.history

    async def history(self, peer, limit=100, since=None, after_id=None):
        if peer.peer_id == LION:
            raise RuntimeError("the peer could not be resolved")
        return await reading(self, peer, limit=limit, since=since, after_id=after_id)

    monkeypatch.setattr(_Reading, "history", history)

    report = asyncio.run(buyer_history.sync_seller_history(PHONE))

    assert report.wait_s is None
    assert report.errors == ["tglion: the peer could not be resolved"]
    assert report.buyers == ["tgget"] and report.channels == ["tglion:TG-Lion Prices"]


# ------------------------------------------------------------------- every account


def test_the_top_up_reads_the_other_accounts_then_waits_for_the_one(telegram):
    _account(OTHER)
    telegram.sellers[OTHER] = FakeSeller()
    with session_scope() as session:
        task_id = worker.enqueue(session, "sync_buyer_history", {}).id

    assert worker.run_once("worker-test") is True

    assert _on_record(LION, OTHER) == 10 and _on_record(GET, OTHER) == 2, (
        "the other was held up too"
    )
    task = _task(task_id)
    assert task.state is TaskState.PENDING and task.attempts == 0
    assert _about(task.next_run_at, WAIT)

    telegram.left[PHONE] = 100
    _now(task_id)
    while worker.run_once("worker-test"):
        pass

    assert _task(task_id).state is TaskState.DONE
    assert (_on_record(LION), _on_record(GET)) == (10, 2)


def test_the_top_up_passes_over_an_account_in_use(telegram, monkeypatch):
    """Put back for it, the pass would read every other account again each ninety seconds for
    as long as a run holds this one. It is read on the next pass, five minutes on — as it was
    on the owner's own run that morning, written down as an error."""
    _account(OTHER)
    telegram.sellers[OTHER] = FakeSeller()
    opening = sellers_module.open_seller

    async def one_in_use(phone: str):
        if phone == PHONE:
            raise SellerBusyError(f"{phone} is being used by something else right now.")
        return await opening(phone)

    monkeypatch.setattr(sellers_module, "open_seller", one_in_use)
    with session_scope() as session:
        task_id = worker.enqueue(session, "sync_buyer_history", {}).id

    assert worker.run_once("worker-test") is True

    task = _task(task_id)
    assert task.state is TaskState.DONE
    assert task.result["errors"] == [], "an account in use was written down as a failure"
    assert _on_record(LION, OTHER) == 10
    assert all(run.status is SyncRunStatus.COMPLETED for run in _history_runs())
