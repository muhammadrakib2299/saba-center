"""P3: the one-way door, and what happens when the process dies inside it.

The fault-injection tests are the point of this file. A crash at any step must leave a
state that is either resumable or safely abandoned — never a destroyed account with no
record of the money.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from app.server.domain.states import (
    AccountDisposition,
    Availability,
    Liveness,
    OfferState,
    Verdict,
)
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, Offer, Sale, SellRun
from app.server.infra.telegram import VerifyOutcome, set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.infra.vault import Vault
from app.server.services import buyers as buyers_service
from app.server.services import inventory, settlement
from app.server.services.importing import Importer
from app.server.services.settlement import SettlementRefused
from tests.conftest import make_pair

PHONE = "34600333214"


@pytest.fixture()
def live_world(data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A verified account, a confirmed live run, and safe mode off.

    Safe mode is turned off *inside the test only* — this is the one place in the suite
    where a sign-out is allowed to happen, and it happens against the fake.
    """
    monkeypatch.setenv("TGSELL_SAFE_MODE", "false")
    from app.server import config
    from app.server.infra import db

    config.reset_settings_cache()

    fake = FakeGateway()
    set_gateway(fake)

    source = tmp_path / "delivery"
    make_pair(source, PHONE)
    Importer().run(source)

    with session_scope() as session:
        buyers_service.seed_buyers(session)
        buyer = buyers_service.get_buyer(session, "tglion")
        account = inventory.get_account(session, PHONE)
        inventory.record_verification(
            session,
            account,
            liveness=Liveness.ALIVE,
            availability=Availability.SELLABLE,
            result="alive",
        )
        token, _ = settlement.issue_confirm_token(session, buyer_key="tglion", phones=[PHONE])
        run = SellRun(
            buyer_id=buyer.id,
            state="running",
            dry_run=False,
            params={"phones": [PHONE]},
            confirm_token_hash="hashed",
        )
        session.add(run)
        session.flush()
        offer = Offer(
            run_id=run.id,
            account_id=account.id,
            account_phone=PHONE,
            buyer_id=buyer.id,
            state=OfferState.CLASSIFIED,
            verdict=Verdict.SOLD,
            price_cents=100,
            dry_run=False,
            price_source="bot_field",
        )
        session.add(offer)
        session.flush()
        offer_id = offer.id

    fake.set_account(PHONE, outcome=VerifyOutcome.ALIVE)
    yield fake, offer_id, token
    set_gateway(None)
    db.reset_engine()
    config.reset_settings_cache()


@pytest.fixture()
def handover_world(live_world):
    """The same world, but the offer carries a receipt instead of a sold verdict.

    This is what an automated run actually produces: TG-Lion's "Account Received completed
    … 18 hrs" matches no marker, so the verdict is `unknown` and the money is a day away.
    """
    fake, offer_id, token = live_world
    with session_scope() as session:
        offer = session.get(Offer, offer_id)
        offer.verdict = Verdict.UNKNOWN
        offer.price_cents = None
        offer.quoted_price_cents = 20
        offer.handover_ack_at = utcnow()
    return fake, offer_id, token


class TestTheHandoverDoor:
    """A buyer that will not credit while our session is live is owed the sign-out from the
    moment it acknowledges the number. Waiting for a `sold` verdict that is gated on that
    sign-out is a deadlock, and it is why an automated run had never signed out of
    anything."""

    async def test_an_acknowledged_handover_settles_without_a_sold_verdict(
        self, handover_world
    ) -> None:
        fake, offer_id, _token = handover_world

        result = await settlement.settle(offer_id, actor="test")

        assert result.signed_out is True
        assert PHONE in fake.logged_out
        with session_scope() as session:
            offer = session.get(Offer, offer_id)
            account = session.scalar(select(Account).where(Account.phone == PHONE))
            sale = session.scalar(select(Sale).where(Sale.offer_id == offer_id))
            assert offer.signed_out is True
            assert offer.verdict is Verdict.UNKNOWN, "the verdict is still the buyer's to give"
            assert account.availability is Availability.SOLD
            # The buyer's own quote, booked pending. Zero would read as given away.
            assert sale.price_cents == 20
            assert sale.verified_at is None, "not money until the credit arrives"

    async def test_a_receipt_alone_settles_nothing_for_a_buyer_that_never_asked(
        self, handover_world
    ) -> None:
        """The door needs evidence *and* a standing instruction. `requires_sign_out` is the
        operator's switch, and turning it off must actually stop the destruction."""
        fake, offer_id, _token = handover_world
        with session_scope() as session:
            buyer = buyers_service.get_buyer(session, "tglion")
            buyer.requires_sign_out = False

        with pytest.raises(SettlementRefused, match="not marked as requiring a sign-out"):
            await settlement.settle(offer_id, actor="test")

        assert fake.logged_out == []
        with session_scope() as session:
            account = session.scalar(select(Account).where(Account.phone == PHONE))
            assert account.availability is not Availability.SOLD

    async def test_no_receipt_and_no_verdict_still_settles_nothing(self, live_world) -> None:
        fake, offer_id, _token = live_world
        with session_scope() as session:
            offer = session.get(Offer, offer_id)
            offer.verdict = Verdict.UNKNOWN
            offer.handover_ack_at = None

        with pytest.raises(SettlementRefused, match="no acknowledgement"):
            await settlement.settle(offer_id, actor="test")

        assert fake.logged_out == []

    async def test_a_dry_run_never_settles_on_a_receipt(self, handover_world) -> None:
        fake, offer_id, _token = handover_world
        with session_scope() as session:
            session.get(Offer, offer_id).dry_run = True

        with pytest.raises(SettlementRefused, match="dry run"):
            await settlement.settle(offer_id, actor="test")

        assert fake.logged_out == []


class TestConfirmToken:
    def test_a_token_binds_a_buyer_and_an_exact_account_set(self, data_dir: Path) -> None:
        with session_scope() as session:
            token, _ = settlement.issue_confirm_token(
                session, buyer_key="tglion", phones=["1", "2"]
            )
            claims = settlement.verify_confirm_token(
                session, token, buyer_key="tglion", phones=["2", "1"]
            )
            assert claims.count == 2  # order does not matter

    def test_a_changed_account_set_is_refused(self, data_dir: Path) -> None:
        """B15 — if the UI's list and the server's disagree, nothing runs."""
        with session_scope() as session:
            token, _ = settlement.issue_confirm_token(session, buyer_key="tglion", phones=["1"])
            with pytest.raises(SettlementRefused, match="accounts changed"):
                settlement.verify_confirm_token(
                    session, token, buyer_key="tglion", phones=["1", "2"]
                )

    def test_a_different_buyer_is_refused(self, data_dir: Path) -> None:
        with session_scope() as session:
            token, _ = settlement.issue_confirm_token(session, buyer_key="tglion", phones=["1"])
            with pytest.raises(SettlementRefused, match="different buyer"):
                settlement.verify_confirm_token(session, token, buyer_key="tg_get2", phones=["1"])

    def test_a_forged_token_is_refused(self, data_dir: Path) -> None:
        with session_scope() as session:
            _token, _ = settlement.issue_confirm_token(session, buyer_key="tglion", phones=["1"])
            forged = (
                "deadbeef."
                + '{"buyer":"tglion","set":"x","issued":"2026-01-01T00:00:00+00:00","count":1}'
            )
            with pytest.raises(SettlementRefused, match="not issued by this server"):
                settlement.verify_confirm_token(session, forged, buyer_key="tglion", phones=["1"])


class TestTheDoor:
    async def test_a_confirmed_sale_settles_completely(self, live_world) -> None:
        fake, offer_id, _token = live_world

        result = await settlement.settle(offer_id)

        assert result.signed_out is True
        assert result.price_cents == 100
        assert fake.logged_out == [PHONE]

        with session_scope() as session:
            offer = session.get(Offer, offer_id)
            account = session.scalar(select(Account).where(Account.phone == PHONE))
            sale = session.scalar(select(Sale))
            assert offer.state is OfferState.SETTLED
            assert offer.signed_out is True
            assert account.availability is Availability.SOLD
            assert account.liveness is Liveness.DEAD
            assert sale.price_cents == 100

    async def test_a_sold_duplicate_leaves_the_duplicate_tab(self, live_world) -> None:
        """Finding 15. `settle` wrote `availability = sold`, `liveness = dead` and
        `sold_offer_id`, and never cleared `disposition` — which §239 now writes on **every**
        duplicate rather than only the last buyer's. The Duplicate tab filters on `disposition`,
        not on `availability`, so a sold number went on showing as set-aside stock: the status
        cell read *duplicate*, `by_disposition` double-counted it, and the row offered *Put back
        to sellable*, which `set_availability` then refused with *A sold account is terminal*.
        """
        _fake, offer_id, _token = live_world
        with session_scope() as session:
            offer = session.get(Offer, offer_id)
            offer.verdict = Verdict.DUPLICATE
            # `signout_on_duplicate` defaults to True on the model, so this is every buyer
            # the operator adds; the two seeds that turn it off never reach the door at all.
            buyers_service.get_buyer(session, "tglion").signout_on_duplicate = True
            account = session.scalar(select(Account).where(Account.phone == PHONE))
            account.disposition = AccountDisposition.DUPLICATE

        await settlement.settle(offer_id)

        with session_scope() as session:
            account = session.scalar(select(Account).where(Account.phone == PHONE))
            assert account.availability is Availability.SOLD
            assert account.disposition is None, "sold is not a fate, and the tab reads the fate"
            rows, _total = inventory.list_accounts(
                session,
                inventory.AccountFilter(disposition=[AccountDisposition.DUPLICATE]),
            )
            assert [row.phone for row in rows] == []

    async def test_the_sale_carries_the_sentence_the_buyer_sent(self, live_world) -> None:
        """*Buyer said* reads `Sale.raw_price_line`, and this path wrote ``None`` into it.

        Reconciliation has filled that field since P2, from the credit it reads out of a chat.
        Every automated sale comes through here instead, and here it was left empty — so a run
        sale showed **nothing recorded** on both screens while the buyer's own receipt sat in
        that offer's transcript, one table away. Three of the operator's four sold numbers said
        it on 10 September, and the fourth spoke only because it was sold by hand with a note.
        """
        from app.server.infra.models import Transcript

        _fake, offer_id, _token = live_world
        receipt = (
            "Account Received completed-[ 🇻🇪 ]\n"
            f"• Number: +{PHONE}\n"
            "• Sell price: 1.00 USD ✓\n"
            "• Country wait time: 18 hrs ✓"
        )
        with session_scope() as session:
            session.add(Transcript(offer_id=offer_id, messages=[], raw_reply=receipt))

        await settlement.settle(offer_id)

        with session_scope() as session:
            sale = session.scalar(select(Sale).where(Sale.offer_id == offer_id))
            assert sale.raw_price_line == receipt

    async def test_a_sale_with_no_reply_on_file_still_says_nothing(self, live_world) -> None:
        """A silence stays a silence. Nothing is invented to fill the column."""
        _fake, offer_id, _token = live_world

        await settlement.settle(offer_id)

        with session_scope() as session:
            assert (
                session.scalar(select(Sale).where(Sale.offer_id == offer_id)).raw_price_line is None
            )

    async def test_the_archive_is_written_and_hash_verified_before_logout(self, live_world) -> None:
        _fake, offer_id, _token = live_world
        await settlement.settle(offer_id)

        vault = Vault()
        archive = vault.account_dir(PHONE) / "sold"
        assert (archive / "account.session").is_file()
        assert (archive / "manifest.json").is_file()

        with session_scope() as session:
            manifest = session.get(Offer, offer_id).archive_manifest
            assert "account.session" in manifest["files"]
            assert len(manifest["files"]["account.session"]) == 64  # sha256 hex

    async def test_settling_twice_is_harmless(self, live_world) -> None:
        fake, offer_id, _token = live_world
        await settlement.settle(offer_id)
        again = await settlement.settle(offer_id)

        assert again.step_reached == "already_settled"
        assert fake.logged_out == [PHONE]  # not twice
        with session_scope() as session:
            assert len(session.scalars(select(Sale)).all()) == 1

    async def test_a_dry_run_offer_can_never_settle(self, live_world) -> None:
        _fake, offer_id, _token = live_world
        with session_scope() as session:
            session.get(Offer, offer_id).dry_run = True

        with pytest.raises(SettlementRefused, match="dry run"):
            await settlement.settle(offer_id)

    async def test_only_sold_or_duplicate_may_settle(self, live_world) -> None:
        """B7 — the entry condition to the door."""
        fake, offer_id, _token = live_world
        for verdict in (Verdict.UNKNOWN, Verdict.FAILED, Verdict.REJECTED, Verdict.BLOCKED):
            with session_scope() as session:
                session.get(Offer, offer_id).verdict = verdict
            with pytest.raises(SettlementRefused, match="sold or duplicate"):
                await settlement.settle(offer_id)
        assert fake.logged_out == []

    async def test_an_account_outside_the_confirmed_set_is_refused(self, live_world) -> None:
        fake, offer_id, _token = live_world
        with session_scope() as session:
            run_id = session.get(Offer, offer_id).run_id
            session.get(SellRun, run_id).params = {"phones": ["999999999"]}

        with pytest.raises(SettlementRefused, match="confirmed set"):
            await settlement.settle(offer_id)
        assert fake.logged_out == []

    async def test_a_run_without_a_token_cannot_destroy_anything(self, live_world) -> None:
        fake, offer_id, _token = live_world
        with session_scope() as session:
            run_id = session.get(Offer, offer_id).run_id
            session.get(SellRun, run_id).confirm_token_hash = None

        with pytest.raises(SettlementRefused, match="no confirmation token"):
            await settlement.settle(offer_id)
        assert fake.logged_out == []

    async def test_safe_mode_refuses_even_a_perfect_sale(
        self, live_world, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        fake, offer_id, _token = live_world
        from app.server import config

        monkeypatch.setenv("TGSELL_SAFE_MODE", "true")
        config.reset_settings_cache()

        with pytest.raises(SettlementRefused, match=r"[Ss]afe mode"):
            await settlement.settle(offer_id)
        assert fake.logged_out == []

    async def test_the_mini_app_buyer_cannot_settle_automatically(self, live_world) -> None:
        _fake, offer_id, _token = live_world
        with session_scope() as session:
            newone = buyers_service.get_buyer(session, "newone")
            session.get(Offer, offer_id).buyer_id = newone.id

        # §275 renamed the refusal after the switch it names — *settle by hand*, on the Buyers
        # page — and left this asserting the old word, so the suite was red from then on. The
        # code is what stays put when the words move again.
        with pytest.raises(SettlementRefused, match="settle by hand") as refused:
            await settlement.settle(offer_id)
        assert refused.value.code == "buyer.settlement_not_automated"


class TestFaultInjection:
    async def test_a_failed_logout_rolls_the_archive_back_and_keeps_the_account(
        self, live_world
    ) -> None:
        """The account stays ours, the sale stays recorded, and it can be settled again."""
        fake, offer_id, _token = live_world

        class FailingSession:
            def __init__(self, inner):
                self._inner = inner

            async def log_out(self):
                raise RuntimeError("network died mid-logout")

            async def close(self):
                await self._inner.close()

        original = fake.account_session

        async def failing(credential):
            return FailingSession(await original(credential))

        fake.account_session = failing

        with pytest.raises(SettlementRefused, match=r"[Ss]ign-out failed"):
            await settlement.settle(offer_id)

        assert fake.logged_out == []
        assert not (Vault().account_dir(PHONE) / "sold").exists()  # rolled back

        with session_scope() as session:
            offer = session.get(Offer, offer_id)
            account = session.scalar(select(Account).where(Account.phone == PHONE))
            assert offer.state is OfferState.NEEDS_ATTENTION
            assert offer.signed_out is False
            assert account.availability is not Availability.SOLD  # still ours
            assert session.scalar(select(Sale)) is not None  # the money survived

    async def test_a_crash_after_the_sale_write_is_resumable(self, live_world) -> None:
        """The whole reason the sale is written first."""
        _fake, offer_id, _token = live_world

        # Simulate the process dying between step 2 and step 4.
        with session_scope() as session:
            offer = session.get(Offer, offer_id)
            offer.state = OfferState.SETTLING
            session.add(
                Sale(
                    offer_id=offer.id,
                    buyer_id=offer.buyer_id,
                    account_phone=PHONE,
                    price_cents=100,
                    price_source="bot_field",
                )
            )

        report = settlement.recover()
        assert offer_id in report["resumable"]

        result = await settlement.settle(offer_id)
        assert result.signed_out is True
        with session_scope() as session:
            assert len(session.scalars(select(Sale)).all()) == 1  # not duplicated

    async def test_an_interrupted_offer_awaiting_a_reply_is_never_resent(self, live_world) -> None:
        """A duplicate command can sell an account that is already gone."""
        _fake, offer_id, _token = live_world
        with session_scope() as session:
            session.get(Offer, offer_id).state = OfferState.AWAITING_REPLY

        report = settlement.recover()

        assert offer_id in report["needs_attention"]
        assert offer_id not in report["resumable"]
        with session_scope() as session:
            offer = session.get(Offer, offer_id)
            assert offer.state is OfferState.NEEDS_ATTENTION
            assert offer.error_code == "run.interrupted_awaiting_reply"

    async def test_an_interrupted_dial_returns_the_account_to_the_shelf(self, live_world) -> None:
        _fake, offer_id, _token = live_world
        with session_scope() as session:
            offer = session.get(Offer, offer_id)
            offer.state = OfferState.DIALING
            account = session.scalar(select(Account).where(Account.phone == PHONE))
            account.availability = Availability.OFFERED

        report = settlement.recover()

        assert offer_id in report["aborted"]
        with session_scope() as session:
            account = session.scalar(select(Account).where(Account.phone == PHONE))
            assert account.availability is Availability.SELLABLE

    async def test_reconciliation_names_a_sold_but_unsigned_offer(self, live_world) -> None:
        _fake, offer_id, _token = live_world
        with session_scope() as session:
            report = settlement.reconcile_internal(session)
            assert offer_id in report["sold_but_not_signed_out"]

        await settlement.settle(offer_id)

        with session_scope() as session:
            report = settlement.reconcile_internal(session)
            assert offer_id not in report["sold_but_not_signed_out"]


class TestSingleCallSite:
    def test_log_out_is_called_from_exactly_one_place(self) -> None:
        """I3 — enforced by parsing the code, not by convention.

        Walks the AST so a docstring that *mentions* ``log_out()`` is not mistaken for a
        call to it. If a second call site ever appears, this fails and says where.
        """
        import ast

        root = Path(__file__).resolve().parents[1] / "app" / "server"
        callers: list[str] = []

        for path in root.rglob("*.py"):
            if "telegram" in path.parts:
                continue  # the adapter and the fake *define* it; they do not call it
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                func = node.func
                name = getattr(func, "attr", None) or getattr(func, "id", None)
                if name == "log_out":
                    callers.append(f"{path.relative_to(root)}:{node.lineno}")

        assert callers == ["services/settlement.py:266".replace("/", "\\")] or (
            len(callers) == 1 and "settlement.py" in callers[0]
        ), callers
