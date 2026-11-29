"""A price pass that fell back to the second account asks only the buyers that account knows.

Seen on the operator's PC on 2026-11-18, at 05:16, while a run to TG-LioN held the default
account (Bakibullah Sharif). The hourly pass fell back to the second account (Ariful Islam) —
D74's failover, as designed — and asked every buyer through it:

* **BOT - STAR** — that account has never talked to it, so Telethon has no access hash for the
  bot's id: *"Could not find the input entity for PeerUser(user_id=…)"*.
* **NewOne** — that account is not registered with their app, which answers
  ``referral_required`` (*"A referral is required to register"*).

Two warnings, and a red row on the Sync runs page, for a pass that did all it could: the
default account had read all four buyers at 02:33 and read them again an hour later. The books
pass (`sync_buyer_books`) already had the rule this one lacked — never cold-open a chat with a
buyer from an account that does not know it — so the fallback now asks only the buyers its
account has an observed route to, and reads an app that does not know the account as *not
asked*, not as a failure. The default account still asks everyone, as it always has.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

import app.server.infra.miniapp as miniapp_module
from app.server.domain.states import (
    ConversationScanStatus,
    ConversationType,
    SellerRole,
    SyncRunStatus,
    Transport,
)
from app.server.infra.db import session_scope
from app.server.infra.miniapp import MiniAppError
from app.server.infra.models import (
    AccountConversation,
    Buyer,
    ConversationScan,
    SellerAccount,
    SyncRun,
)
from app.server.infra.telegram import VerifyOutcome
from app.server.schema import ensure_schema
from app.server.services import price_sync
from app.server.services.sellers import SellerBusyError

FIRST = "8801300000115"  # the default account, busy selling
SECOND = "8801700000718"  # the fallback

#: Made-up bots. ``knows_both`` is in both accounts' chats, ``knows_first`` only in the default's.
PEERS = {"knows_both": 900001, "knows_first": 900002, "the_app": 900003}


def _seed() -> dict[str, int]:
    ensure_schema()
    with session_scope() as session:
        ids: dict[str, int] = {}
        for phone, default in ((FIRST, True), (SECOND, False)):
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
        for key, peer in PEERS.items():
            app = key == "the_app"
            session.add(
                Buyer(
                    key=key,
                    display_name=key,
                    bot_handle=f"{key}_bot",
                    active=True,
                    transport=Transport.MINI_APP if app else Transport.BOT_CHAT,
                    peer_id=peer,
                    commands={} if app else {"prices": "/prices"},
                )
            )
        # What each account's own chat scan saw.
        seen = {FIRST: PEERS.values(), SECOND: (PEERS["knows_both"], PEERS["the_app"])}
        for phone, peers in seen.items():
            scan = ConversationScan(
                seller_account_id=ids[phone], status=ConversationScanStatus.COMPLETED
            )
            session.add(scan)
            session.flush()
            for peer in peers:
                session.add(
                    AccountConversation(
                        seller_account_id=ids[phone],
                        scan_id=scan.id,
                        external_conversation_id=peer,
                        conversation_type=ConversationType.BOT,
                    )
                )
        return ids


class _Account:
    """Just enough of a connected account for the pass to choose it."""

    def __init__(self, phone: str) -> None:
        self.phone = phone

    async def whoami(self):
        return SimpleNamespace(outcome=VerifyOutcome.ALIVE, detail="", retry_after_s=None)

    async def close(self) -> None:
        return None


@pytest.fixture
def asked(monkeypatch):
    """Which buyers the pass asked, and through which account — the asking itself is stubbed."""
    calls: list[tuple[str, str]] = []

    async def ask(client, target, report, *, actor):
        calls.append((target["key"], client.phone))
        report.asked.append(target["key"])

    async def ask_app(client, target, report, *, actor, failover=False):
        calls.append((target["key"], client.phone))
        report.asked.append(target["key"])

    async def listen(*args, **kwargs):
        return None

    monkeypatch.setattr(price_sync, "_ask", ask)
    monkeypatch.setattr(price_sync, "_ask_mini_app", ask_app)
    monkeypatch.setattr(price_sync, "_listen", listen)
    return calls


def _first_is(state: str, monkeypatch) -> None:
    async def open_seller(phone: str):
        if phone == FIRST and state == "busy":
            raise SellerBusyError(f"{phone} is being used by something else right now.")
        return _Account(phone)

    monkeypatch.setattr(price_sync, "open_seller", open_seller)


def _ours(calls: list[tuple[str, str]]) -> dict[str, str]:
    return {key: phone for key, phone in calls if key in PEERS}


def test_the_fallback_asks_only_the_buyers_its_account_knows(asked, monkeypatch):
    _seed()
    _first_is("busy", monkeypatch)

    report = asyncio.run(price_sync.sync_all(actor="test"))

    assert _ours(asked) == {"knows_both": SECOND, "the_app": SECOND}, (
        "a buyer the second account has never talked to was asked through it"
    )
    assert any(s.startswith("knows_first:") for s in report.skipped), "and the note says why"
    assert report.errors == []
    with session_scope() as session:
        run = session.query(SyncRun).order_by(SyncRun.id.desc()).first()
        assert run.status is SyncRunStatus.COMPLETED, "a red row for a pass that did all it could"


def test_the_default_account_still_asks_every_buyer(asked, monkeypatch):
    _seed()
    _first_is("free", monkeypatch)

    asyncio.run(price_sync.sync_all(actor="test"))

    assert _ours(asked) == dict.fromkeys(PEERS, FIRST)


def test_with_no_route_known_anywhere_the_fallback_asks_as_before(asked, monkeypatch):
    """A fresh installation whose chats were never scanned knows no routes at all; the rule
    must not stop it asking anyone."""
    _seed()
    with session_scope() as session:
        session.query(AccountConversation).delete()
    _first_is("busy", monkeypatch)

    asyncio.run(price_sync.sync_all(actor="test"))

    assert _ours(asked) == dict.fromkeys(PEERS, SECOND)


# ----------------------------------------------------------------- an app that does not know us


class _App:
    def __init__(self, error_code: str) -> None:
        self.error_code = error_code

    async def membership(self):
        raise MiniAppError("A referral is required to register", error_code=self.error_code)

    async def orders(self):  # pragma: no cover - membership fails first
        return []

    async def close(self) -> None:
        return None


class _Apps:
    def __init__(self, error_code: str) -> None:
        self.error_code = error_code

    async def open(self, *, init_data: str):
        return _App(self.error_code)


class _AppAccount(_Account):
    async def mini_app_init_data(self, peer):
        return "init-data"


def _target() -> dict:
    return {"key": "the_app", "peer_id": PEERS["the_app"], "transport": Transport.MINI_APP}


@pytest.mark.parametrize("failover", [True, False])
def test_an_app_that_wants_a_referral(monkeypatch, failover):
    """Through the fallback it is *not asked*; through the default it stays an error, because
    then nobody is reading that buyer and the operator has something to do."""
    ensure_schema()
    monkeypatch.setattr(miniapp_module, "get_miniapp", lambda: _Apps("referral_required"))
    report = price_sync.SyncReport()

    asyncio.run(
        price_sync._ask_mini_app(
            _AppAccount(SECOND), _target(), report, actor="test", failover=failover
        )
    )

    if failover:
        assert report.errors == []
        assert any("referral" in s for s in report.skipped)
    else:
        assert report.errors and "referral" in report.errors[0].lower()


def test_any_other_refusal_from_the_app_is_still_an_error(monkeypatch):
    ensure_schema()
    monkeypatch.setattr(miniapp_module, "get_miniapp", lambda: _Apps("internal_error"))
    report = price_sync.SyncReport()

    asyncio.run(
        price_sync._ask_mini_app(
            _AppAccount(SECOND), _target(), report, actor="test", failover=True
        )
    )

    assert report.errors, "only the app not knowing this account is quiet"
