"""Can this account actually be sold — and if not, what is the first thing to fix?

Six facts that already existed in six different places. The point of gathering them is that
reading them one at a time is exactly how a blocker goes unnoticed, so these tests care as
much about *which* blocker is reported as about the yes/no.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select

from app.server.domain.states import Availability, Liveness
from app.server.infra.db import session_scope
from app.server.infra.models import Account, Buyer, Proxy
from app.server.services import pricing, readiness
from app.server.services.importing import Importer
from tests.conftest import make_pair

PHONE = "34643850914"  # +34 Spain


@pytest.fixture()
def one_account(data_dir: Path, tmp_path: Path):
    """A real imported account, so the checks read the same rows production writes."""
    source = tmp_path / "src"
    source.mkdir()
    make_pair(source, PHONE)
    Importer().run(source)

    with session_scope() as session:
        proxy = session.scalar(select(Proxy))
        proxy.health = "ok"
        account = session.scalar(select(Account))
        account.liveness = Liveness.ALIVE
        account.availability = Availability.SELLABLE
        buyer = Buyer(key="tglion", display_name="TG-Lion", bot_handle="@x", peer_id=1, active=True)
        session.add(buyer)
        session.flush()
        pricing.ingest_price_list(session, buyer, "ES +34 → $1.00", full_list=True)
    return PHONE


def _report(phone: str):
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == phone))
        return readiness.for_account(session, account)


def test_an_account_with_everything_in_place_is_ready(one_account) -> None:
    report = _report(one_account)
    assert report.ready, {c.key: c.detail for c in report.checks if not c.ok}
    assert report.blocker is None
    assert report.best_buyer == "tglion"
    assert report.best_price_cents == 100


def test_a_dead_exit_outranks_an_unverified_account(one_account) -> None:
    """Liveness is *learned through* the exit, so reporting "needs verifying" when the exit
    is down names a symptom and hides the one fix that would clear it."""
    with session_scope() as session:
        session.scalar(select(Proxy)).health = "dead"
        session.scalar(select(Account)).liveness = Liveness.UNKNOWN

    report = _report(one_account)

    assert report.blocker is not None
    assert report.blocker.key == "exit", "the exit must be reported above liveness"
    assert not report.ready


def test_missing_api_credentials_outrank_everything(one_account) -> None:
    """Nothing can be dialled without them, so no other fix helps."""
    with session_scope() as session:
        account = session.scalar(select(Account))
        account.api_id = None
        session.scalar(select(Proxy)).health = "dead"

    assert _report(one_account).blocker.key == "credentials"


def test_the_r2_two_fa_gap_blocks_a_sale(one_account) -> None:
    """A cloud password we do not hold means the buyer cannot finish (R2)."""
    with session_scope() as session:
        account = session.scalar(select(Account))
        account.twofa_present = True
        account.twofa_password_enc = None

    report = _report(one_account)
    assert report.blocker.key == "twofa"
    assert "do not hold" in report.blocker.detail


def test_a_delisted_country_means_no_buyer_wants_it(one_account) -> None:
    """§24: TG GET dropped CU, FJ and GB. A stale row must not read as a live offer."""
    with session_scope() as session:
        buyer = session.scalar(select(Buyer))
        pricing.ingest_price_list(session, buyer, "FR +33 → $0.90", full_list=True)

    report = _report(one_account)
    assert report.blocker.key == "buyer"
    assert report.best_price_cents is None


def test_the_summary_counts_each_account_once_against_its_first_blocker(
    data_dir: Path, tmp_path: Path
) -> None:
    """Counting every failure would report the same accounts under four headings and hide
    that a single fix clears them all."""
    source = tmp_path / "src"
    source.mkdir()
    make_pair(source, PHONE)
    make_pair(source, "2385912118")
    Importer().run(source)

    with session_scope() as session:
        # One exit, both accounts, and it is down — plus neither is verified.
        session.scalar(select(Proxy)).health = "dead"

    with session_scope() as session:
        summary = readiness.summarise(session)

    assert summary.total == 2
    assert summary.ready == 0
    assert summary.blockers == {"exit": 2}, "one blocker, both accounts — not four entries"


def test_a_set_aside_account_is_not_a_blocker_to_fix(data_dir: Path, tmp_path: Path) -> None:
    """Import #13's panel read *35 not verified yet — fix this first* about numbers Telegram
    had just verified and refused. Set aside is counted on its own, and the total adds up."""
    from app.server.domain.states import AccountDisposition

    source = tmp_path / "src"
    source.mkdir()
    make_pair(source, PHONE)
    make_pair(source, "2385912118")
    Importer().run(source)

    with session_scope() as session:
        dead = session.scalar(select(Account).where(Account.phone == PHONE))
        assert dead is not None
        dead.liveness = Liveness.DEAD
        dead.availability = Availability.QUARANTINED
        dead.disposition = AccountDisposition.DEAD

    with session_scope() as session:
        summary = readiness.summarise(session)

    assert summary.total == 2
    assert summary.set_aside == 1
    assert "alive" not in summary.blockers, "a refused number is not 'not verified yet'"
    assert (
        summary.ready + summary.in_flight + summary.set_aside + sum(summary.blockers.values())
        == summary.total
    )


def test_offered_and_sold_accounts_are_in_flight_not_blocked(one_account) -> None:
    """Saying "not ready" about an account already with a buyer would be noise."""
    with session_scope() as session:
        session.scalar(select(Account)).availability = Availability.SOLD

    with session_scope() as session:
        summary = readiness.summarise(session)

    assert summary.in_flight == 1
    assert summary.blockers == {}
    assert summary.ready == 0


def test_readiness_never_reveals_a_secret(one_account) -> None:
    """I7 — the exit's credentials exist; they are never in a detail string.

    The password is read back out of the vault rather than out of a fixture file, so this
    also proves the stored one is what would leak if a detail string ever carried it.
    """
    from app.server.services.proxies import decrypt_password

    with session_scope() as session:
        password = decrypt_password(session.scalar(select(Proxy)))
    assert password, "the fixture's exit does carry a password, or this proves nothing"

    rendered = " ".join(c.detail for c in _report(one_account).checks)
    assert password not in rendered


# ------------------------------------- a buyer that already has it is not worth anything (§223)


def _second_buyer(price: str = "ES +34 → $0.60") -> Buyer:
    with session_scope() as session:
        buyer = Buyer(key="tg_get2", display_name="TG GET", bot_handle="@y", peer_id=2, active=True)
        session.add(buyer)
        session.flush()
        pricing.ingest_price_list(session, buyer, price, full_list=True)
        session.expunge(buyer)
        return buyer


def _already_offered(phone: str, buyer_key: str, verdict: str = "duplicate") -> None:
    """What *"number already exists"* leaves behind: a settled offer to that buyer (**B6**)."""
    from app.server.domain.states import OfferStage, OfferState
    from app.server.infra.db import utcnow
    from app.server.infra.models import Offer

    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == phone))
        buyer = session.scalar(select(Buyer).where(Buyer.key == buyer_key))
        session.add(
            Offer(
                account_id=account.id,
                account_phone=phone,
                buyer_id=buyer.id,
                state=OfferState.SETTLED,
                stage=OfferStage.DONE,
                verdict=verdict,
                dry_run=False,
                queued_at=utcnow(),
                settled_at=utcnow(),
            )
        )


def test_the_best_buyer_is_one_that_has_not_seen_it(one_account) -> None:
    """TG-Lion pays more and already has the number, so the row must name TG GET.

    Before §223 this check ignored **B6** entirely: the row read *Worth: TG-Lion $1.00* for a
    number TG-Lion had already answered *"number already exists"* to, and counted it ready.
    """
    _second_buyer()
    _already_offered(one_account, "tglion")

    report = _report(one_account)

    assert report.ready is True, "another buyer can still take it"
    assert report.best_buyer == "tg_get2"
    assert report.best_price_cents == 60
    detail = next(c.detail for c in report.checks if c.key == "buyer")
    assert "1 buyer already has it" in detail


def test_when_every_buyer_has_seen_it_the_row_says_so(one_account) -> None:
    """The sentence `outcomes.duplicate_outcome` files a *Duplicate* on, said on the row."""
    _second_buyer()
    _already_offered(one_account, "tglion")
    _already_offered(one_account, "tg_get2")

    report = _report(one_account)

    assert report.ready is False
    assert report.blocker is not None and report.blocker.key == "buyer"
    assert "already been offered it" in report.blocker.detail
    assert report.best_buyer is None, "nothing to promise"


def test_a_full_country_is_not_the_buyer_having_seen_it(one_account) -> None:
    """`country_full` and `stopped` are excluded, the same two `buyers_left_for` excludes:
    neither is the buyer having seen the number, and a full country reopens on its own."""
    _already_offered(one_account, "tglion", verdict="country_full")

    report = _report(one_account)

    assert report.best_buyer == "tglion", "it may be offered again when the country reopens"


def test_a_number_parked_in_2fa_waiting_is_not_a_blocker_either(
    data_dir: Path, tmp_path: Path
) -> None:
    """Finding 12 — §243's own bug, one bucket over, on the same panel.

    The exempt list was `QUARANTINED` alone, so `locked_2fa` rows were still run through the
    seven checks and still failed the `twofa` one. The Health scan's callout says *"25 carry a
    cloud password nobody here holds — in **2FA Waiting**, with the reset queued"*, whose whole
    point is that nothing needs clicking, and three lines below it the blockers list said
    *25 · cloud password we do not hold — fix this first* about the same rows. `HELD` has the
    same shape and belongs with *offered* — a buyer is holding the number.
    """
    source = tmp_path / "src"
    source.mkdir()
    make_pair(source, PHONE)
    make_pair(source, "2385912118")
    Importer().run(source)

    with session_scope() as session:
        parked = session.scalar(select(Account).where(Account.phone == PHONE))
        assert parked is not None
        parked.availability = Availability.LOCKED_2FA
        parked.twofa_present = True

        held = session.scalar(select(Account).where(Account.phone != PHONE))
        assert held is not None
        held.availability = Availability.HELD

    with session_scope() as session:
        summary = readiness.summarise(session)

    assert summary.set_aside == 1, "the reset is already under way (D84)"
    assert summary.in_flight == 1, "a buyer is holding it"
    assert summary.blockers == {}, "and neither is a thing to fix first"
    assert (
        summary.ready + summary.in_flight + summary.set_aside + sum(summary.blockers.values())
        == summary.total
    )


def test_a_wall_session_is_told_it_cannot_be_reset(one_account) -> None:
    """Finding 3, on the readiness check that points at the way out.

    `cloud_password_gap` is *a password we do not hold* **and can ask Telegram to remove*.
    A session saved at the wall was never signed in, so the reset the detail names is not a
    thing it can do, and the check has to say the other sentence.
    """
    with session_scope() as session:
        account = session.scalar(select(Account))
        account.twofa_present = True
        account.twofa_wall = True
        session.flush()

        check = next(c for c in readiness.for_account(session, account).checks if c.key == "twofa")
        assert not check.ok
        assert "never signed in" in check.detail
        assert "reset it from the drawer" not in check.detail
