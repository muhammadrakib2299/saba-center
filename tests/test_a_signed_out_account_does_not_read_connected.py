# ruff: noqa: F811 — see the import of `env` below
"""A connected account that Telegram has signed out does not go on reading *connected*.

On 2026-12-22 the owner's account was signed out at Telegram's end. The price pass met *no longer
knows this session's key* every minute for hours, the books pass, the history and the chat scan
met it too, and each wrote it in its own report and nowhere else: the row stayed ``authorized``,
the card said *connected*, no notice came, and the reconnect was refused with *already
connected*. The one job that would have filed it, ``seller_health``, is off whatever the settings
say (**D175**).

Held here:

* whoever asks the account who it is files the answer, in the one place they all go through
  (``sellers.open_seller``), and so does the chat scan, which asks no such question;
* a network failure or a wait changes nothing;
* the bell says which account it is and what to do, also while another account still works;
* an account a person disconnected is not reported as signed out;
* the reconnect is then let through.

Every account here is the in-memory Telegram's. Nothing reaches a real one.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from test_a_dead_read_is_written_on_the_row import PHONE, _connect, _row
from test_run_offers_end_to_end import env  # noqa: F401 — the in-memory Telegram and a database

from app.server.domain.states import ConversationType, SellerRole
from app.server.infra.models import AccountConversation, AuditEvent, Buyer, SellerAccount
from app.server.infra.telegram import VerifyOutcome
from app.server.infra.telegram.gateway import TelegramError
from app.server.services import (
    buyer_history,
    conversations,
    notifications,
    price_sync,
    seller_health,
    sellers,
)

OTHER = "8801700000002"


@pytest.fixture(autouse=True)
def _no_pending_logins():
    sellers._pending.clear()
    yield
    sellers._pending.clear()


def _a_buyer_with_a_bot(env) -> None:
    """A buyer whose bot is in the account's own chats: with none, the history opens nothing."""
    with env["sf"]() as session:
        seller = session.scalar(select(SellerAccount).where(SellerAccount.phone == PHONE))
        session.add(
            AccountConversation(
                seller_account_id=seller.id,
                scan_id=conversations.create_seller_scan(session, seller.id).id,
                external_conversation_id=77,
                conversation_type=ConversationType.BOT,
                title="TG GET",
            )
        )
        session.add(
            Buyer(
                key="tg_get2",
                display_name="TG GET",
                bot_handle="@tg_get2_bot",
                peer_id=77,
                active=True,
                commands={"prices": "/cap", "account": "/account"},
            )
        )
        session.commit()


async def _the_scan(env) -> None:
    with env["sf"]() as session:
        seller = session.scalar(select(SellerAccount).where(SellerAccount.phone == PHONE))
        scan_id = conversations.create_seller_scan(session, seller.id).id
        session.commit()
    await conversations.run_seller_scan(scan_id)


PASSES = {
    "the prices": lambda env: price_sync.sync_all(),
    "the books": lambda env: price_sync.sync_buyer_books(),
    "the history": lambda env: buyer_history.sync_seller_history(PHONE),
    "the check": lambda env: seller_health.check_one(PHONE),
}


def _notices(env) -> dict[str, dict]:
    with env["sf"]() as session:
        return {notice["key"]: notice for notice in notifications.collect(session)}


# ------------------------------------------------------------------ whoever meets it, files it


@pytest.mark.parametrize("reader", PASSES)
@pytest.mark.parametrize(
    "outcome", [VerifyOutcome.DEAD, VerifyOutcome.BANNED, VerifyOutcome.NEEDS_2FA]
)
async def test_the_pass_that_meets_it_writes_it_down_once(env, reader: str, outcome) -> None:
    _connect(env)
    _a_buyer_with_a_bot(env)
    env["gw"].sellers[PHONE].outcome = outcome

    await PASSES[reader](env)

    row = _row(env)
    assert row.authorized is False, "the card still reads connected"
    said = (row.last_error or "").lower()
    if outcome is VerifyOutcome.BANNED:
        # A ban is not mended by signing in again, so it is never told to (2026-12-26).
        assert "banned" in said and "reconnect" not in said
    else:
        assert "reconnect" in said
    with env["sf"]() as session:
        filed = session.scalars(
            select(AuditEvent).where(AuditEvent.action == "seller.deauthorized")
        ).all()
    assert len(filed) == 1


async def test_the_chat_scan_files_it_too(env, monkeypatch) -> None:
    """The scan asks for the chats and never who the account is, so it meets the key's own error."""
    _connect(env)

    async def refused(self, **_):
        raise RuntimeError("The key is not registered in the system (caused by GetDialogsRequest)")

    monkeypatch.setattr("app.server.infra.telegram.fake.FakeSellerSession.dialogs", refused)

    await _the_scan(env)

    assert _row(env).authorized is False


@pytest.mark.parametrize("reader", PASSES)
async def test_a_network_failure_is_not_a_sign_out(env, reader: str) -> None:
    _connect(env)
    _a_buyer_with_a_bot(env)
    env["gw"].sellers[PHONE].outcome = VerifyOutcome.UNREACHABLE

    await PASSES[reader](env)

    assert _row(env).authorized is True
    assert "seller_signed_out" not in _notices(env)


# ---------------------------------------------------------------------- what the bell says


@pytest.mark.parametrize("met", ["revoked", "network"])
async def test_a_sign_out_met_while_connecting_is_filed(env, monkeypatch, met: str) -> None:
    """Telegram can refuse the key before the account is asked anything. A dead line is not that."""
    from telethon.errors import AuthKeyDuplicatedError

    _connect(env)
    refusal = AuthKeyDuplicatedError(None) if met == "revoked" else TelegramError("no answer")

    async def _refused(*_args, **_kwargs):
        raise refusal

    monkeypatch.setattr(env["gw"], "seller_session", _refused)
    for _ in range(2):
        with pytest.raises(type(refusal)):
            await sellers.open_seller(PHONE)

    assert _row(env).authorized is (met == "network")


async def test_an_answer_that_cannot_be_written_down_is_still_an_answer(env, monkeypatch) -> None:
    """The database can be busy. The reader still gets its answer, and gives the account back."""
    _connect(env)
    env["gw"].sellers[PHONE].outcome = VerifyOutcome.DEAD

    def _busy(*_args, **_kwargs):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(sellers, "note_signed_out", _busy)
    client = await sellers.open_seller(PHONE)
    try:
        assert (await client.whoami()).outcome is VerifyOutcome.DEAD
    finally:
        await client.close()


async def test_the_bell_names_the_account_and_the_way_back(env) -> None:
    _connect(env)
    assert "seller_signed_out" not in _notices(env), "the premise: it works"
    env["gw"].sellers[PHONE].outcome = VerifyOutcome.DEAD

    await price_sync.sync_all()

    notices = _notices(env)
    notice = notices["seller_signed_out"]
    assert PHONE in notice["detail"] and "Reconnect" in notice["detail"]
    assert notice["to"] == "/profile" and notice["severity"] == "critical"
    assert "no_seller" not in notices, "the same fact twice"


async def test_it_is_said_while_another_account_still_works(env) -> None:
    _connect(env)
    with env["sf"]() as session:
        session.add(
            SellerAccount(
                phone=OTHER, label="second", authorized=True, active=True, role=SellerRole.BOTH
            )
        )
        session.commit()
    env["gw"].set_seller(OTHER, authorized=True)
    env["gw"].sellers[PHONE].outcome = VerifyOutcome.DEAD

    await price_sync.sync_all()

    notice = _notices(env)["seller_signed_out"]
    assert notice["count"] == 1 and OTHER not in notice["detail"]


def test_an_account_a_person_disconnected_is_not_signed_out(env) -> None:
    _connect(env)
    with env["sf"]() as session:
        row = session.scalar(select(SellerAccount).where(SellerAccount.phone == PHONE))
        row.last_error = "an old failure"
        sellers.disconnect(session, PHONE)
        session.commit()

    notices = _notices(env)
    assert "seller_signed_out" not in notices
    assert "no_seller" in notices


# ----------------------------------------------------------------------------- the way back


async def test_the_reconnect_is_let_through_and_the_notice_goes(env) -> None:
    _connect(env)
    env["gw"].sellers[PHONE].outcome = VerifyOutcome.DEAD
    await price_sync.sync_all()

    env["gw"].sellers[PHONE].outcome = VerifyOutcome.ALIVE
    env["gw"].sellers[PHONE].authorized = False
    asked = await sellers.start_login(PHONE)
    assert asked["status"] == "code_sent", "refused as already connected"
    await sellers.submit_code(asked["login_id"], "12345")

    assert _row(env).authorized is True
    assert "seller_signed_out" not in _notices(env)
