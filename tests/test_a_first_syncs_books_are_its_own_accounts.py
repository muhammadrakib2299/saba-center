"""A first sync's books are read through the account being connected, and graded by it alone.

Found by the second review of the setup work (2026-11-25), after the setup review's S2 gave each
first-sync step an outcome read from its task's report. The books step was graded from a pass
over *every* connected account, so with two accounts its line was about the wrong one:

* the other account held by a selling run, the new one with no route to any buyer: *Failed*,
  with the other account's full number as the reason — an account in use landed in the pass's
  errors, where ``sync_all`` has kept a list of its own for that since D74;
* the same, the new account reading its balance: *Done · 1 problem*, and *Try again* could not
  change that while the run lasted;
* the other account reading, the new one with no route: *Done*, though nothing was read through
  the account being connected.

The first sync now names its account, and the books are read through it alone; an account in
use is waited for there, as the history step waits for it, and is not an error in the hourly
pass. The price pass is the same whoever reads it, so it still reads through the first account
that answers, but the accounts it passed over on the way are said apart and are not its errors.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.server import worker
from app.server.api.routes.sellers import _outcome
from app.server.domain.states import (
    ConversationScanStatus,
    ConversationType,
    SellerRole,
    SyncRunStatus,
    TaskState,
    Transport,
)
from app.server.infra.db import session_scope
from app.server.infra.models import (
    AccountConversation,
    Buyer,
    ConversationScan,
    SellerAccount,
    SyncRun,
    Task,
)
from app.server.infra.telegram import VerifyOutcome
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import price_sync
from app.server.services.sellers import SellerBusyError

OTHER = "8801300000115"  # the default account, the one a run holds
NEW = "8801700000718"  # the account being connected
LOCAL = {"x-requested-with": "tg-sell"}
#: A made-up buyer whose bot answers an account command.
PEER = 900001


def _seed(*, new_knows_the_buyer: bool) -> None:
    """Two connected accounts and one buyer; the other account has talked to it, and the new
    one has when asked."""
    ensure_schema()
    with session_scope() as session:
        ids: dict[str, int] = {}
        for phone, default in ((OTHER, True), (NEW, False)):
            seller = SellerAccount(
                phone=phone,
                label=phone[-3:],
                authorized=True,
                active=True,
                role=SellerRole.BOTH,
                is_default=default,
            )
            session.add(seller)
            session.flush()
            ids[phone] = seller.id
        session.add(
            Buyer(
                key="tglion",
                display_name="TG-Lion",
                bot_handle="tglion_bot",
                active=True,
                transport=Transport.BOT_CHAT,
                peer_id=PEER,
                commands={"prices": "/prices", "settings": "/settings"},
            )
        )
        for phone in (OTHER, NEW) if new_knows_the_buyer else (OTHER,):
            scan = ConversationScan(
                seller_account_id=ids[phone], status=ConversationScanStatus.COMPLETED
            )
            session.add(scan)
            session.flush()
            session.add(
                AccountConversation(
                    seller_account_id=ids[phone],
                    scan_id=scan.id,
                    external_conversation_id=PEER,
                    conversation_type=ConversationType.BOT,
                )
            )


class _Account:
    """Just enough of a connected account for a pass to read through it."""

    def __init__(self, phone: str, outcome: VerifyOutcome = VerifyOutcome.ALIVE) -> None:
        self.phone = phone
        self.outcome = outcome

    async def whoami(self):
        return SimpleNamespace(outcome=self.outcome, detail="", retry_after_s=None)

    async def close(self) -> None:
        return None


@pytest.fixture
def read(monkeypatch):
    """Which account each buyer's books and prices were read through; the asking is stubbed."""
    calls: list[str] = []

    async def ask_balance(client, target, report, *, seller_account_id):
        calls.append(client.phone)
        report.balances.append(target["key"])

    async def ask(client, target, report, *, actor):
        calls.append(client.phone)
        report.asked.append(target["key"])

    async def listen(*args, **kwargs):
        return None

    monkeypatch.setattr(price_sync, "_ask_balance", ask_balance)
    monkeypatch.setattr(price_sync, "_ask", ask)
    monkeypatch.setattr(price_sync, "_listen", listen)
    return calls


def _accounts(monkeypatch, *, other: str = "free", new: str = "free") -> None:
    """``busy`` is held by a run, ``unreachable`` answers but is not alive."""

    async def open_seller(phone: str):
        state = other if phone == OTHER else new
        if state == "busy":
            raise SellerBusyError(f"{phone} is being used by something else right now.")
        if state == "unreachable":
            return _Account(phone, VerifyOutcome.UNREACHABLE)
        return _Account(phone)

    monkeypatch.setattr(price_sync, "open_seller", open_seller)


def _graded(kind: str, report: price_sync.SyncReport) -> tuple:
    return _outcome(Task(kind=kind, state=TaskState.DONE, result=report.as_dict()))


# ----------------------------------------------------------------- the first sync's books


def test_the_other_account_in_use_does_not_fail_the_new_accounts_books(read, monkeypatch):
    _seed(new_knows_the_buyer=False)
    _accounts(monkeypatch, other="busy")

    report = asyncio.run(price_sync.sync_buyer_books(phone=NEW))

    outcome, note, problems = _graded("sync_buyer_books", report)
    assert (outcome, problems) == ("skipped", 0), "a run on another account failed this one"
    assert OTHER not in (note or ""), "the reason named another account"
    assert note == "no buyer's bot is in this account's chats yet"
    assert read == []


def test_the_new_accounts_balance_read_is_done_whatever_the_other_is_doing(read, monkeypatch):
    _seed(new_knows_the_buyer=True)
    _accounts(monkeypatch, other="busy")

    report = asyncio.run(price_sync.sync_buyer_books(phone=NEW))

    assert _graded("sync_buyer_books", report) == ("ok", None, 0), "Done · 1 problem"
    assert read == [NEW], "only the account being connected is read through"


def test_another_account_reading_is_not_this_ones_books_done(read, monkeypatch):
    _seed(new_knows_the_buyer=False)
    _accounts(monkeypatch)

    report = asyncio.run(price_sync.sync_buyer_books(phone=NEW))

    outcome, _, _ = _graded("sync_buyer_books", report)
    assert outcome == "skipped", "Done, though nothing was read through this account"
    assert read == []


def test_the_new_account_in_use_is_waited_for(read, monkeypatch):
    """As the history step waits for it: the worker puts the task back until the account is
    free, rather than ending the step having read nothing."""
    _seed(new_knows_the_buyer=True)
    _accounts(monkeypatch, new="busy")

    with pytest.raises(SellerBusyError):
        asyncio.run(price_sync.sync_buyer_books(phone=NEW))


def test_an_account_prices_are_not_read_through_says_why_its_books_were_not_read(read):
    _seed(new_knows_the_buyer=True)
    with session_scope() as session:
        new = session.scalar(select(SellerAccount).where(SellerAccount.phone == NEW))
        new.active = False

    report = asyncio.run(price_sync.sync_buyer_books(phone=NEW))

    assert _graded("sync_buyer_books", report) == (
        "skipped",
        "this account's books cannot be read now: paused",
        0,
    )


def test_the_first_sync_names_its_account_for_the_books(monkeypatch):
    _seed(new_knows_the_buyer=True)
    from app.server.services import api_keys

    with session_scope() as session:
        token = api_keys.mint(session, name="k", scopes=["sellers.manage"]).token
    client = TestClient(create_app(), base_url="http://127.0.0.1:8765")

    answer = client.post(f"/api/v1/sellers/{NEW}/first-sync", headers={**LOCAL, "x-api-key": token})

    assert answer.status_code == 202, answer.text
    books = next(task for task in answer.json()["tasks"] if task["kind"] == "sync_buyer_books")
    with session_scope() as session:
        assert session.get(Task, books["id"]).payload["phone"] == NEW
    # And the worker's handler passes it on.
    seen: dict = {}

    async def books_of(*, progress=None, phone=None):
        seen["phone"] = phone
        return price_sync.SyncReport(balances=["tglion"])

    monkeypatch.setattr(price_sync, "sync_buyer_books", books_of)
    asyncio.run(worker._sync_buyer_books({"phone": NEW}))
    assert seen == {"phone": NEW}


# ----------------------------------------------------------------- the hourly books


def test_an_account_in_use_is_not_an_error_in_the_hourly_books(read, monkeypatch):
    _seed(new_knows_the_buyer=True)
    _accounts(monkeypatch, other="busy")

    report = asyncio.run(price_sync.sync_buyer_books())

    assert report.errors == []
    assert report.balances == ["tglion"] and read == [NEW]
    assert any(OTHER in note and "in use" in note for note in report.skipped)
    assert report.declined is None


def test_hourly_books_with_every_account_in_use_decline(read, monkeypatch):
    _seed(new_knows_the_buyer=True)
    _accounts(monkeypatch, other="busy", new="busy")

    report = asyncio.run(price_sync.sync_buyer_books())

    assert report.errors == []
    assert report.declined is not None and "in use" in report.declined


# ----------------------------------------------------------------- the price pass


def test_an_account_passed_over_on_the_way_is_not_the_price_passs_problem(read, monkeypatch):
    """The prices are the same whoever reads them: a pass that read every buyer through the
    second account was *Done · 1 problem* for the first, on the first sync's screen too."""
    _seed(new_knows_the_buyer=True)
    _accounts(monkeypatch, other="unreachable")

    report = asyncio.run(price_sync.sync_all(actor="test"))

    assert report.asked == ["tglion"] and read == [NEW]
    assert report.errors == []
    assert report.passed_over and OTHER in report.passed_over[0], "it is still said"
    assert _graded("sync_prices_all", report) == ("ok", None, 0)
    with session_scope() as session:
        run = session.scalars(select(SyncRun).order_by(SyncRun.id.desc())).first()
        assert run.status is SyncRunStatus.COMPLETED


def test_a_price_pass_that_reached_no_account_still_fails_with_each_reason(read, monkeypatch):
    _seed(new_knows_the_buyer=True)
    _accounts(monkeypatch, other="unreachable", new="unreachable")

    report = asyncio.run(price_sync.sync_all(actor="test"))

    assert len(report.errors) == 2 and report.passed_over == []
    assert _graded("sync_prices_all", report)[0] == "failed"


def test_a_buyer_that_tells_no_balance_does_not_keep_the_sync_from_finishing(read, monkeypatch):
    """BOT - STAR and NewOne have no command for it. The step ended *skipped*, which *Try again*
    ran again with the whole chat scan, and nothing the person did could make it pass."""
    _seed(new_knows_the_buyer=True)
    with session_scope() as session:
        session.scalar(select(Buyer)).commands = {"start": "/start"}
    _accounts(monkeypatch)

    report = asyncio.run(price_sync.sync_buyer_books(phone=NEW))

    outcome, note, problems = _graded("sync_buyer_books", report)
    assert (outcome, problems) == ("ok", 0)
    assert "tells a balance" in (note or "")
    assert read == []
