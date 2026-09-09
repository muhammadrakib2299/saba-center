"""The database travels between machines; an absolute path inside it does not.

``data/`` is git-ignored, so a working database is carried between the desktop and the laptop
by hand. ``seller_accounts.session_path`` holds an **absolute** path, written on whichever
machine signed the account in — and on 2026-09-07 a database moved from
``D:\\Projects\\SB Pro\\...`` to ``D:\\SB Projects\\...`` made every price pass fail with
``seller 8801351643115: unable to open database file``, fifty times in one evening, while the
session file sat in this machine's own vault the whole time.

Every other consumer already derives the path from the vault — ``sellers.py`` opens
``seller_session_path(phone)`` at each of its three call sites, and ``vault.session_path`` does
the same for an account. Only ``price_sync`` trusted the column, which is exactly why
``seller_health``, ``sync_buyer_history`` and ``seller_conversations`` all kept working while
``price_sync`` alone failed.

The existing suite could not have caught this: ``FakeGateway.seller_session`` drops its
``session_path`` argument, and every test seeds the column with the literal
``"ignored-by-the-fake.session"``. So these tests record the path the gateway is *asked* for and
pin it to the vault's own sellers directory.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from app.server.infra.db import session_scope
from app.server.infra.models import Buyer, SellerAccount
from app.server.infra.telegram import set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.services.sellers import seller_session_path

PHONE = "447700900123"

#: What the column actually held on the evening this was found: a path that is perfectly valid
#: on the machine that wrote it, and nowhere else.
ANOTHER_MACHINE = (
    r"D:\Projects\SB Pro\Master TG-Sell\TG_Sell_Automation\data\vault\sellers"
    rf"\{PHONE}.session"
)


class RecordingGateway(FakeGateway):
    """A fake that remembers which file it was asked to open.

    The path is the whole point here and the fake throws it away, so nothing short of
    recording it can assert on it.
    """

    def __init__(self) -> None:
        super().__init__()
        self.session_paths: list[Path] = []

    async def seller_session(self, phone: str, session_path: Path):
        self.session_paths.append(Path(session_path))
        return await super().seller_session(phone, session_path)


def _seller(**overrides) -> SellerAccount:
    row = SellerAccount(
        phone=PHONE,
        authorized=True,
        active=True,
        label="operator",
        session_path=ANOTHER_MACHINE,
    )
    for key, value in overrides.items():
        setattr(row, key, value)
    return row


def _run(coro_factory) -> RecordingGateway:
    """Run one sync against a recording gateway and hand the gateway back."""
    fake = RecordingGateway()
    set_gateway(fake)
    try:
        asyncio.run(coro_factory())
    finally:
        set_gateway(None)
    return fake


def test_sync_all_opens_this_machines_session_file(data_dir) -> None:
    """The hourly price pass. On the old code this asked for the other machine's path and
    every run failed ``unable to open database file``."""
    from app.server.services.price_sync import sync_all

    with session_scope() as session:
        session.add(_seller())

    fake = _run(lambda: sync_all(actor="test"))

    assert fake.session_paths, "the pass never tried to open a session at all"
    assert fake.session_paths[0] == seller_session_path(PHONE)
    assert "SB Pro" not in str(fake.session_paths[0])


def test_sync_one_opens_this_machines_session_file(data_dir) -> None:
    """The Prices screen's refresh button, which fails in front of the operator."""
    from app.server.services.price_sync import sync_one

    with session_scope() as session:
        session.add_all(
            [
                Buyer(
                    key="botstar",
                    display_name="BOT - STAR",
                    bot_handle="@STTAR1_BOT",
                    peer_id=777,
                    commands={"prices": "/cap"},
                    active=True,
                ),
                _seller(),
            ]
        )

    fake = _run(lambda: sync_one("botstar", actor="test"))

    assert fake.session_paths, "the refresh never tried to open a session at all"
    assert fake.session_paths[0] == seller_session_path(PHONE)


def test_buyer_books_open_this_machines_session_file(data_dir) -> None:
    """The balance mirror, which reads through each connected account in turn."""
    from app.server.domain.states import ConversationScanStatus, ConversationType
    from app.server.infra.models import AccountConversation, ConversationScan
    from app.server.services.price_sync import sync_buyer_books

    with session_scope() as session:
        buyer = Buyer(
            key="tglion",
            display_name="TG-LioN | API",
            bot_handle="@tglion",
            peer_id=555,
            commands={"settings": "/settings"},
            active=True,
        )
        seller = _seller()
        session.add_all([buyer, seller])
        session.flush()
        scan = ConversationScan(
            seller_account_id=seller.id, status=ConversationScanStatus.COMPLETED
        )
        session.add(scan)
        session.flush()
        # The observed route, without which this account is not asked at all.
        session.add(
            AccountConversation(
                seller_account_id=seller.id,
                scan_id=scan.id,
                external_conversation_id=555,
                conversation_type=ConversationType.BOT,
                title="TG-Lion",
            )
        )

    fake = _run(lambda: sync_buyer_books(actor="test"))

    assert fake.session_paths, "the mirror never tried to open a session at all"
    assert fake.session_paths[0] == seller_session_path(PHONE)


def test_a_seller_with_no_stored_path_still_opens_its_own_file(data_dir) -> None:
    """A NULL column used to become ``Path("")`` — the working directory — which is a
    different wrong answer to the same question."""
    from app.server.services.price_sync import sync_all

    with session_scope() as session:
        session.add(_seller(session_path=None))

    fake = _run(lambda: sync_all(actor="test"))

    assert fake.session_paths
    assert fake.session_paths[0] == seller_session_path(PHONE)
