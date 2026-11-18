"""A chat scan that finds its connected account busy waits for it; it has not failed (2026-11-18).

Seen in the operator's log during a run, at 05:18:47::

    ERROR conversation_scan.failed  "88013…115 is being used by something else right now.
                                     It will be tried again."

The run held the account (**D74**), so the worker deferred the scan and ran it again moments
later — the deferral is the design. But the scan had already been written down as *failed*,
with an ERROR in the log, for a wait the message itself says is temporary. A busy account now
puts its scan back in the queue, logs at info, and is handed to the worker to defer as before.
"""

from __future__ import annotations

import asyncio

import pytest

import app.server.services.sellers as sellers_module
from app.server.domain.states import ConversationScanStatus, SellerRole
from app.server.infra.db import session_scope
from app.server.infra.models import ConversationScan, SellerAccount
from app.server.schema import ensure_schema
from app.server.services import conversations
from app.server.services.sellers import SellerBusyError

PHONE = "8801300000115"


class _Log:
    def __init__(self) -> None:
        self.lines: list[tuple[str, str]] = []

    def __getattr__(self, level: str):
        def record(event: str, **_: object) -> None:
            self.lines.append((level, event))

        return record


def _scan() -> int:
    ensure_schema()
    with session_scope() as session:
        seller = SellerAccount(phone=PHONE, authorized=True, active=True, role=SellerRole.BOTH)
        session.add(seller)
        session.flush()
        scan = ConversationScan(seller_account_id=seller.id)
        session.add(scan)
        session.flush()
        return scan.id


def test_a_busy_account_puts_the_scan_back_in_the_queue(monkeypatch):
    scan_id = _scan()
    log = _Log()
    monkeypatch.setattr(conversations, "log", log)

    async def busy(phone: str):
        raise SellerBusyError(f"{phone} is being used by something else right now.")

    monkeypatch.setattr(sellers_module, "open_seller", busy)

    with pytest.raises(SellerBusyError):  # the worker's to defer, exactly as before
        asyncio.run(conversations.run_seller_scan(scan_id))

    with session_scope() as session:
        scan = session.get(ConversationScan, scan_id)
        assert scan.status is ConversationScanStatus.PENDING, "a wait was written down as a failure"
        assert scan.error is None
    assert ("error", "conversation_scan.failed") not in log.lines


def test_a_real_failure_is_still_a_failure(monkeypatch):
    scan_id = _scan()
    log = _Log()
    monkeypatch.setattr(conversations, "log", log)

    async def broken(phone: str):
        raise RuntimeError("the session file is unreadable")

    monkeypatch.setattr(sellers_module, "open_seller", broken)

    with pytest.raises(RuntimeError):
        asyncio.run(conversations.run_seller_scan(scan_id))

    with session_scope() as session:
        assert session.get(ConversationScan, scan_id).status is ConversationScanStatus.FAILED
    assert ("error", "conversation_scan.failed") in log.lines
