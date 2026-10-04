"""NewOne Receiver's sell flow, driven over the buyer's own HTTP backend.

The capture (`docs/capture/newone-miniapp.md`) and the buyer's own bundle give the protocol;
these tests pin the parts that are ours: the exchange walks membership → send-code → code →
sign-in, the buyer's `error_code` maps to a verdict, a rehearsal stops before the number goes
over, and a live rejection files the account as deleted — because NewOne says so itself:
*"Rejected accounts are deleted right away and can't be returned."*

**Every test here takes `data_dir`.** The seven exchange tests took no fixture at all, and
`data_dir` is the fixture — not autouse — that points `TGSELL_DATA_DIR` at a temp directory
and builds the schema. Without it they resolved the *default* data directory, which on the
operator's machine is the live `data/app.db`: `_buyer()` calls `seed_buyers`, so the suite
opened production and wrote to it. It passed for the worst possible reason — the live
database already had the rows these tests needed — and failed the moment it ran anywhere
clean (a fresh clone, CI, a worktree) with `no such table: buyers`. A test that only passes
on the one machine it must not touch is worse than a failing one.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.server.domain.buyer_messages import EventKind
from app.server.domain.states import AccountDisposition, Availability, Verdict
from app.server.infra.db import session_scope
from app.server.infra.miniapp import Membership, set_miniapp
from app.server.infra.miniapp.fake import FakeMiniApp, FakeMiniAppGateway
from app.server.infra.telegram import PinnedPeer
from app.server.services import buyers as buyers_service
from app.server.services import inventory, selling, settlement
from app.server.services.miniapp_selling import run_exchange
from tests.conftest import SELL_PHONE, safe_mode_off

NEWONE_PEER = 6507648134
pytestmark = pytest.mark.asyncio


class StubSeller:
    """Mints a launch blob, like the real connected account does."""

    def __init__(self, blob: str = "stub-init-data") -> None:
        self.blob = blob
        self.calls: list[int] = []

    async def mini_app_init_data(self, peer: PinnedPeer) -> str:
        self.calls.append(peer.peer_id)
        return self.blob


class StubAccount:
    """The account's own Telegram: the code lands in its service chat."""

    def __init__(self, code: str = "12345") -> None:
        self.code = code

    async def recent_login_code(self, max_age_s: int) -> str | None:
        return None

    async def wait_for_login_code(self, timeout_s: int) -> str | None:
        return self.code

    async def service_chat_state(self) -> SimpleNamespace:
        return SimpleNamespace(unreadable=False, code_age_s=None, newest_age_s=2)


def _buyer():
    with session_scope() as session:
        buyers_service.seed_buyers(session)
        return buyers_service.get_buyer(session, "newone")


def _peer() -> PinnedPeer:
    return PinnedPeer(peer_id=NEWONE_PEER, handle="@Virtual_Nuumberr_bot")


async def _run(app: FakeMiniApp, *, dry_run: bool = False, code: str = "12345"):
    set_miniapp(FakeMiniAppGateway(app))
    try:
        return await run_exchange(
            seller_client=StubSeller(),
            account_client=StubAccount(code),
            peer=_peer(),
            buyer=_buyer(),
            phone=SELL_PHONE,
            dry_run=dry_run,
        )
    finally:
        set_miniapp(None)


async def test_the_happy_path_is_a_sale_with_the_quote(data_dir) -> None:
    app = FakeMiniApp()
    exchange = await _run(app)

    assert exchange.result.verdict is Verdict.SOLD
    assert exchange.result.price_cents == 120, "the quote comes back with send-code"
    assert exchange.result.quoted_price_cents == 120
    assert exchange.sign_out_required, "the buyer has the account; settlement is owed"
    assert exchange.handover_event is not None
    assert exchange.handover_event.kind is EventKind.RECEIVED
    assert exchange.raw_reply == "Your account has been added"

    verbs = [call[0] for call in app.sell_calls]
    assert verbs == ["send_code", "sign_in"]
    assert app.sell_calls[0][1].startswith(f"+{SELL_PHONE}|login|"), "E.164, login, idempotency key"
    # The code itself never appears in the transcript.
    joined = " ".join(entry["text"] for entry in exchange.transcript)
    assert "12345" not in joined


async def test_product_rejected_means_rejected_and_deleted(data_dir) -> None:
    app = FakeMiniApp()
    app.sign_in_error = "product_rejected"
    exchange = await _run(app)

    assert exchange.result.verdict is Verdict.REJECTED
    assert exchange.handover_event is not None
    assert exchange.handover_event.kind is EventKind.REJECTED
    assert "rejected" in exchange.result.reason


async def test_a_cloud_password_lands_in_the_2fa_bucket(data_dir) -> None:
    app = FakeMiniApp()
    app.sign_in_error = "session_password_needed"
    exchange = await _run(app)

    assert exchange.result.verdict is Verdict.NEEDS_2FA
    assert exchange.handover_event is None, "the buyer never finished the sign-in"


async def test_a_refused_code_is_resent_and_retried(data_dir) -> None:
    app = FakeMiniApp()
    app.sign_in_error = "phone_code_invalid"
    exchange = await _run(app)

    verbs = [call[0] for call in app.sell_calls]
    assert verbs == ["send_code", "sign_in", "resend_code", "sign_in", "resend_code", "sign_in"]
    assert exchange.result.verdict is Verdict.FAILED, "three refused codes, account stays ours"
    assert "refused 3 login code" in exchange.result.reason


async def test_a_number_the_buyer_has_seen_is_a_duplicate(data_dir) -> None:
    app = FakeMiniApp()
    app.send_code_error = "idempotency_key_reused"
    exchange = await _run(app)

    assert exchange.result.verdict is Verdict.DUPLICATE
    assert exchange.submitted


async def test_a_shut_door_stops_the_run_not_the_account(data_dir) -> None:
    app = FakeMiniApp()
    from app.server.infra.miniapp import Channel

    app.membership = Membership(
        is_member=False,
        channels=(Channel(channel_id=1, url="t.me/+x", is_member=False, title="News"),),
    )
    exchange = await _run(app)

    assert exchange.buyer_unavailable
    assert app.sell_calls == [], "the number never went over a shut door"


async def test_a_rehearsal_opens_the_door_and_stops_before_the_number(data_dir) -> None:
    app = FakeMiniApp()
    exchange = await _run(app, dry_run=True)

    assert exchange.result.verdict is Verdict.REHEARSED
    assert app.sell_calls == [], "a dry run never submits the number"
    assert exchange.submitted is False


async def test_a_live_run_files_the_buyers_rejection_as_deleted(selling_world, monkeypatch) -> None:
    """End to end: the offer row, the verdict, and the account's fate from NewOne's own word."""
    safe_mode_off(monkeypatch)
    app = FakeMiniApp()
    app.sign_in_error = "product_rejected"
    set_miniapp(FakeMiniAppGateway(app))

    with session_scope() as session:
        buyers_service.seed_buyers(session)
        buyer = buyers_service.get_buyer(session, "newone")
        buyer.live_runs_enabled = True
        buyer.supports_automated_settlement = True
        selling.seed_markers(session, buyer)
        token, _ = settlement.issue_confirm_token(session, buyer_key="newone", phones=[SELL_PHONE])

    outcome = await selling.run_offers(
        buyer_key="newone", phones=[SELL_PHONE], dry_run=False, confirm_token=token
    )

    assert outcome.offers[0].verdict is Verdict.REJECTED
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        assert account.availability is Availability.QUARANTINED
        assert account.disposition is AccountDisposition.DELETED
        assert "deleted" in (account.notes or "")


async def test_a_buyer_that_signed_in_holds_the_account_until_the_sign_out(
    selling_world, monkeypatch
) -> None:
    """A successful sign-in *is* the hand-over: NewOne holds the account from that moment.

    Settlement can still refuse after it — the account is leased by something else, or the
    log-out itself fails — and the run records that and moves on. What must not happen is
    the number going back into sellable stock while the buyer is signed into it: the next
    run would hand the same account to a *different* buyer (**B6** is per buyer, so it
    would not stop it), and both sales would be refused.
    """
    from app.server.services.settlement import SettlementRefused

    safe_mode_off(monkeypatch)
    set_miniapp(FakeMiniAppGateway(FakeMiniApp()))

    async def _refuse(offer_id, *, actor, lease_owner=None):
        raise SettlementRefused("in use right now", code="settlement.account_in_use")

    monkeypatch.setattr(settlement, "settle", _refuse)

    with session_scope() as session:
        buyers_service.seed_buyers(session)
        buyer = buyers_service.get_buyer(session, "newone")
        buyer.live_runs_enabled = True
        buyer.supports_automated_settlement = True
        selling.seed_markers(session, buyer)
        token, _ = settlement.issue_confirm_token(session, buyer_key="newone", phones=[SELL_PHONE])

    outcome = await selling.run_offers(
        buyer_key="newone", phones=[SELL_PHONE], dry_run=False, confirm_token=token
    )

    assert outcome.offers[0].verdict is Verdict.SOLD
    assert outcome.offers[0].handover_ack, "the sign-in is the acknowledgement"
    with session_scope() as session:
        account = inventory.get_account(session, SELL_PHONE)
        assert account.availability is Availability.HELD, (
            "the buyer is signed in; the number is not sellable stock"
        )
        assert "NewOne" in (account.held_reason or "")


async def test_newone_is_marked_as_wanting_the_sign_out(data_dir) -> None:
    """The row says what the transport does, so every screen and gate reads the same fact."""
    buyer = _buyer()
    assert buyer.requires_sign_out, (
        "a completed mini-app sign-in hands the account over; the sign-out is owed"
    )
