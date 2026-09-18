"""The defects found in the 2026-08-26 audit, each pinned by a test.

Every test here fails against the code as it stood before that audit. They are gathered in
one file rather than scattered because they share a cause: each is a guard that existed one
code path over and had not been applied here.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.server.domain.classifier import DEFAULT_MARKERS, Marker, classify
from app.server.domain.errors import LockedError
from app.server.domain.states import Availability, OfferState, TaskState, Verdict
from app.server.infra.db import session_scope
from app.server.infra.models import Account, Buyer, Offer, Sale, Task
from app.server.services import buyers as buyers_service
from app.server.services import inventory, notifications, selling, settlement
from tests.conftest import SELL_PHONE as PHONE
from tests.conftest import make_pair, safe_mode_off
from tests.conftest import script as _script

OTHER = "99988877766"

TGLION_MARKERS = [
    Marker(id=i, kind=m["kind"], pattern=m["pattern"], is_regex=bool(m.get("is_regex")))
    for i, m in enumerate(DEFAULT_MARKERS["tglion"], start=1)
]


async def _token(phones: list[str]) -> str:
    with session_scope() as session:
        buyers_service.get_buyer(session, "tglion").live_runs_enabled = True
        token, _ = settlement.issue_confirm_token(session, buyer_key="tglion", phones=phones)
    return token


# --------------------------------------------------------------- the classifier


class TestAReplyAboutAnotherAccount:
    """Both bots confirm accounts unprompted, one line each, so somebody else's
    ``Congrats`` lands in our window sooner or later. A marker matches the words; only the
    phone number can tell whose sale it was."""

    def test_someone_elses_congrats_is_not_our_sale(self) -> None:
        text = f"\U0001f389 Congrats +{OTHER} Add 1$"
        result = classify(text, TGLION_MARKERS, expect_phone=PHONE)
        assert result.verdict is Verdict.UNKNOWN
        assert result.is_destructive is False
        assert OTHER in result.reason and PHONE in result.reason

    def test_our_own_congrats_still_sells_at_its_price(self) -> None:
        result = classify(
            f"\U0001f389 Congrats +{PHONE} Add 1$", TGLION_MARKERS, expect_phone=PHONE
        )
        assert result.verdict is Verdict.SOLD
        assert result.price_cents == 100

    def test_a_reply_naming_nobody_is_still_judged(self) -> None:
        """ "This country is full" carries no number — it is about the offer in hand."""
        result = classify("This country is full", TGLION_MARKERS, expect_phone=PHONE)
        assert result.verdict is Verdict.COUNTRY_FULL

    async def test_a_run_signs_nothing_out_on_it(self, selling_world, monkeypatch) -> None:
        safe_mode_off(monkeypatch)
        _script(selling_world, f"\U0001f389 Congrats +{OTHER} Add 1$")

        await selling.run_offers(
            buyer_key="tglion",
            phones=[PHONE],
            dry_run=False,
            confirm_token=await _token([PHONE]),
        )

        assert selling_world.logged_out == []
        with session_scope() as session:
            assert session.scalar(select(Sale).where(Sale.account_phone == PHONE)) is None
            account = session.scalar(select(Account).where(Account.phone == PHONE))
            assert account.availability is not Availability.SOLD

    async def test_the_door_refuses_it_even_if_a_marker_slips_through(
        self, selling_world, monkeypatch
    ) -> None:
        """Defence in depth: settlement re-reads the evidence rather than trusting the
        verdict on the row."""
        safe_mode_off(monkeypatch)
        _script(selling_world, f"\U0001f389 Congrats +{PHONE} Add 1$")
        await selling.run_offers(
            buyer_key="tglion",
            phones=[PHONE],
            dry_run=False,
            confirm_token=await _token([PHONE]),
        )

        # Rewrite history: the stored reply turns out to be about someone else.
        from app.server.infra.models import Transcript

        with session_scope() as session:
            offer = session.scalar(select(Offer))
            offer.signed_out = False
            offer.state = OfferState.CLASSIFIED
            transcript = session.scalar(select(Transcript).where(Transcript.offer_id == offer.id))
            transcript.raw_reply = f"\U0001f389 Congrats +{OTHER} Add 1$"
            offer_id = offer.id

        with pytest.raises(settlement.SettlementRefused) as refused:
            await settlement.settle(offer_id)
        assert refused.value.code == "settlement.reply_is_about_another_account"


# ------------------------------------------------------------------- safe mode


class TestSafeModeGuardsTheHandover:
    """Safe mode used to guard only ``log_out``. But a run gives the account away long
    before it signs out — it sends the number, then the login code — so refusing at the
    door left the buyer holding a live credential nobody had signed out of, which is the
    one state neither buyer pays for.

    Since **D48** the answer is not to refuse the run but to make it able to finish: a
    confirmed live run opens the door for exactly the account it is offering, for as long
    as it is offering it, the way a hand-sale does — so it can never hand over what it could
    not sign out, and safe mode stays on for everything else."""

    async def test_a_live_run_completes_under_safe_mode_through_its_own_window(
        self, selling_world
    ) -> None:
        from app.server.services import safety

        assert safety.active(PHONE), "safe mode is on, and stays on"
        _script(selling_world, f"\U0001f389 Congrats +{PHONE} Add 1$")
        token = await _token([PHONE])

        outcome = await selling.run_offers(
            buyer_key="tglion", phones=[PHONE], dry_run=False, confirm_token=token
        )

        assert outcome.offers[0].verdict is Verdict.SOLD
        assert selling_world.logged_out == [PHONE], "handed over *and* signed out"
        assert safety.active(PHONE), "and the guard is back the moment the account is done"

    async def test_a_dry_run_is_unaffected(self, selling_world) -> None:
        """Safe mode is about what a run destroys. A dry run destroys nothing."""
        _script(selling_world, "unrecognised")
        outcome = await selling.run_offers(buyer_key="tglion", phones=[PHONE], dry_run=True)
        # A finished rehearsal, not an unclassifiable reply (§76): a dry run never sends the
        # number, so no receipt can come and no marker can match.
        assert outcome.offers[0].verdict is Verdict.REHEARSED


# ------------------------------------------------------- what a dry run is for


class TestADryRunIsDry:
    async def test_it_never_sends_the_number_or_the_code(self, selling_world) -> None:
        _script(selling_world, "unrecognised")

        await selling.run_offers(buyer_key="tglion", phones=[PHONE], dry_run=True)

        sent = [text for _peer, text in selling_world.sent]
        assert PHONE not in sent
        assert "12345" not in sent  # the fake's login code
        assert sent == ["/sell"]

    async def test_it_does_not_block_the_live_run_afterwards(
        self, selling_world, monkeypatch
    ) -> None:
        """The ritual every document prescribes: dry-run it, read it, then run it live."""
        safe_mode_off(monkeypatch)
        _script(selling_world, f"\U0001f389 Congrats +{PHONE} Add 1$")

        await selling.run_offers(buyer_key="tglion", phones=[PHONE], dry_run=True)
        with session_scope() as session:
            inventory.get_account(session, PHONE).availability = Availability.SELLABLE

        live = await selling.run_offers(
            buyer_key="tglion",
            phones=[PHONE],
            dry_run=False,
            confirm_token=await _token([PHONE]),
        )
        assert live.offers[0].verdict is Verdict.SOLD
        assert selling_world.logged_out == [PHONE]

    async def test_a_real_offer_still_blocks_a_second_one(self, selling_world, monkeypatch) -> None:
        """B6 holds where it always did: over offers that actually happened."""
        safe_mode_off(monkeypatch)
        _script(selling_world, "unrecognised")
        await selling.run_offers(
            buyer_key="tglion",
            phones=[PHONE],
            dry_run=False,
            confirm_token=await _token([PHONE]),
        )
        with session_scope() as session:
            inventory.get_account(session, PHONE).availability = Availability.SELLABLE

        second = await selling.run_offers(buyer_key="tglion", phones=[PHONE], dry_run=True)
        # Filtered out *before* the loop now (§96): the run never reaches it, writes no offer
        # row for it, and says why on the run itself.
        assert second.offers == []
        from app.server.infra.models import SellRun

        with session_scope() as session:
            latest = session.scalar(select(SellRun).order_by(SellRun.id.desc()))
            assert latest.params["skipped"] == [
                {
                    "phone": PHONE,
                    "reason": "already offered to TG-LioN | API",
                    "kind": "already_offered",
                }
            ]

    async def test_retry_tried_is_the_documented_way_past_it(
        self, selling_world, monkeypatch
    ) -> None:
        """**B6**'s deliberate re-offer. It is documented in API.md and PRODUCT.md and did
        not exist anywhere in the code."""
        safe_mode_off(monkeypatch)
        _script(selling_world, "unrecognised")
        await selling.run_offers(
            buyer_key="tglion",
            phones=[PHONE],
            dry_run=False,
            confirm_token=await _token([PHONE]),
        )
        with session_scope() as session:
            inventory.get_account(session, PHONE).availability = Availability.SELLABLE

        again = await selling.run_offers(
            buyer_key="tglion", phones=[PHONE], dry_run=True, retry_tried=True
        )
        assert again.offers[0].verdict is not Verdict.SKIPPED_ALREADY_TRIED


# ------------------------------------------------------------------ the worker


class TestALockedVaultDefersRatherThanDies:
    """Thirty-one verifications died against a locked vault ninety seconds before the
    operator typed the passphrase. The ordinary backoff — 2s, 4s, 8s — spent the whole
    retry budget in seven seconds on a condition that takes a person minutes."""

    @pytest.fixture(autouse=True)
    def _forget_the_handlers_these_register(self):
        """``zz_locked`` and ``zz_broken`` go on the process-wide handler table. Left behind,
        they are kinds of work with no lane, and ``test_every_kind_of_work_has_a_lane`` fails
        for a reason that is not its own whenever it shares a process with this file — which
        the chunked run never happens to do, and a plain ``pytest`` over the suite does (§258).
        """
        from app.server import worker

        yield
        for kind in ("zz_locked", "zz_broken"):
            worker._handlers.pop(kind, None)

    def test_a_locked_vault_gives_the_attempt_back(self, data_dir) -> None:
        from app.server import worker

        @worker.handler("zz_locked")
        def _locked(_payload: dict) -> dict:
            raise LockedError("The vault is locked. Unlock it before touching secrets.")

        with session_scope() as session:
            worker.enqueue(session, "zz_locked", {})

        for _ in range(5):
            worker.run_once(owner="test")

        with session_scope() as session:
            task = session.scalar(select(Task).where(Task.kind == "zz_locked"))
            assert task.state is TaskState.PENDING, "a locked vault must not kill the task"
            assert task.attempts == 0, "waiting is not an attempt"
            assert task.next_run_at > worker.utcnow()

    def test_an_ordinary_failure_still_dies_after_its_retries(self, data_dir) -> None:
        from app.server import worker

        @worker.handler("zz_broken")
        def _broken(_payload: dict) -> dict:
            raise RuntimeError("this one is genuinely broken")

        with session_scope() as session:
            task = worker.enqueue(session, "zz_broken", {})
            task.max_attempts = 2

        for _ in range(4):
            with session_scope() as session:
                stuck = session.scalar(select(Task).where(Task.kind == "zz_broken"))
                stuck.next_run_at = worker.utcnow()
            worker.run_once(owner="test")

        with session_scope() as session:
            task = session.scalar(select(Task).where(Task.kind == "zz_broken"))
            assert task.state is TaskState.DEAD

    def test_the_sweep_names_the_account_it_queues(self, data_dir, tmp_path) -> None:
        """Per-account exclusivity (**B23**, **I6**) is enforced on ``Task.account_id``, so
        a sweep that leaves it null is invisible to the guard."""
        from app.server import worker
        from app.server.services.importing import Importer

        source = tmp_path / "delivery"
        make_pair(source, PHONE)
        Importer().run(source)

        worker._verify_sweep({"limit": 10})

        with session_scope() as session:
            queued = session.scalars(select(Task).where(Task.kind == "verify_account")).all()
            assert queued, "the sweep queued nothing"
            assert all(t.account_id is not None for t in queued)


# ----------------------------------------------------------- the alerting feed


class TestTheFeedUnderstandsD29:
    """Signing out on the receipt made ``verdict != sold`` the healthy state. Written
    against the old rule, the two critical alerts inverted: the designed happy path fired
    one, and the state that is genuinely dangerous fired nothing."""

    def _buyer(self, session) -> Buyer:
        buyer = Buyer(key="b", display_name="B", bot_handle="@b", peer_id=1)
        session.add(buyer)
        session.flush()
        return buyer

    def test_a_completed_handover_sale_is_not_called_a_destroyed_account(self, data_dir) -> None:
        from app.server.infra.db import utcnow

        with session_scope() as session:
            buyer = self._buyer(session)
            offer = Offer(
                account_phone="998000000001",
                buyer_id=buyer.id,
                state=OfferState.SETTLED,
                verdict=Verdict.UNKNOWN,  # a receipt, exactly as D29 leaves it
                handover_ack_at=utcnow(),
                sign_out_required=True,
                signed_out=True,
                dry_run=False,
            )
            session.add(offer)
            session.flush()
            session.add(
                Sale(
                    offer_id=offer.id,
                    buyer_id=buyer.id,
                    account_phone="998000000001",
                    price_cents=100,
                )
            )

        with session_scope() as session:
            keys = {n["key"] for n in notifications.collect(session)}
        assert "signed_out_no_sale" not in keys
        assert "unknown_replies" not in keys, "a receipt is not an unread reply"

    def test_a_handover_that_was_never_signed_out_is_critical(self, data_dir) -> None:
        from app.server.infra.db import utcnow

        with session_scope() as session:
            buyer = self._buyer(session)
            session.add(
                Offer(
                    account_phone="998000000002",
                    buyer_id=buyer.id,
                    state=OfferState.NEEDS_ATTENTION,
                    verdict=Verdict.UNKNOWN,
                    handover_ack_at=utcnow(),
                    sign_out_required=True,
                    signed_out=False,
                    dry_run=False,
                )
            )

        with session_scope() as session:
            feed = {n["key"]: n for n in notifications.collect(session)}
        assert feed["sold_not_signed_out"]["severity"] == "critical"

    def test_a_signout_with_no_sale_row_is_still_critical(self, data_dir) -> None:
        with session_scope() as session:
            buyer = self._buyer(session)
            session.add(
                Offer(
                    account_phone="998000000003",
                    buyer_id=buyer.id,
                    state=OfferState.SETTLED,
                    verdict=Verdict.SOLD,
                    signed_out=True,
                    dry_run=False,
                )
            )

        with session_scope() as session:
            feed = {n["key"]: n for n in notifications.collect(session)}
        assert feed["signed_out_no_sale"]["severity"] == "critical"


# ------------------------------------------------------------------ the schema


def test_sold_offer_id_survives_a_flush(data_dir, tmp_path) -> None:
    """It was assigned in two services and was not a column, so SQLAlchemy dropped it."""
    from app.server.services.importing import Importer

    source = tmp_path / "delivery"
    make_pair(source, PHONE)
    Importer().run(source)

    with session_scope() as session:
        inventory.get_account(session, PHONE).sold_offer_id = 4242

    with session_scope() as session:
        assert inventory.get_account(session, PHONE).sold_offer_id == 4242


# ----------------------------------------------------------------- the backup


def test_a_backup_is_encrypted_and_restores(data_dir, tmp_path) -> None:
    """SECURITY.md T6 names "encrypt before writing" as the control; a plain zip of 31 live
    sessions is what it actually wrote."""
    import zipfile

    from app.server.config import get_settings
    from app.server.services.backup import restore_file, run_backup

    settings = get_settings()
    session_file = settings.accounts_dir / "555" / "account.session"
    session_file.parent.mkdir(parents=True, exist_ok=True)
    session_file.write_bytes(b"SQLite format 3\x00" + b"an-auth-key" * 16)

    report = run_backup()
    assert report["encrypted"] is True
    archive = tmp_path / "vault.enc"
    archive.write_bytes(__import__("pathlib").Path(report["vault_archive"]).read_bytes())

    raw = archive.read_bytes()
    assert raw[:2] != b"PK", "the archive must not be a readable zip"
    assert b"an-auth-key" not in raw

    restored = restore_file(
        __import__("pathlib").Path(report["vault_archive"]), tmp_path / "out.zip"
    )
    assert "accounts/555/account.session" in zipfile.ZipFile(restored).namelist()


def test_a_locked_vault_skips_the_backup_rather_than_writing_plaintext(data_dir) -> None:
    from app.server.infra.secrets import secret_box
    from app.server.services.backup import run_backup

    secret_box.lock()
    report = run_backup()
    assert report["skipped"] is True
    assert "locked" in report["reason"].lower()


# ------------------------------------------------------------------- readiness


def test_readiness_and_routing_agree_about_a_stale_price(data_dir, tmp_path) -> None:
    """The drawer used to say "ready — pays 100c" about a price a run would refuse."""
    from datetime import timedelta

    from app.server.infra.db import utcnow
    from app.server.infra.models import BuyerCountryPrice
    from app.server.services import readiness
    from app.server.services.importing import Importer

    source = tmp_path / "delivery"
    make_pair(source, PHONE)
    Importer().run(source)

    with session_scope() as session:
        buyers_service.seed_buyers(session)
        buyer = buyers_service.get_buyer(session, "tglion")
        account = inventory.get_account(session, PHONE)
        session.add(
            BuyerCountryPrice(
                buyer_id=buyer.id,
                country_iso=account.country_iso,
                price_cents=100,
                observed_at=utcnow() - timedelta(days=3),
            )
        )

    with session_scope() as session:
        report = readiness.for_account(session, inventory.get_account(session, PHONE))
        check = next(c for c in report.checks if c.key == "buyer")
    assert check.ok is False
    assert "too old" in check.detail
