"""A background job does not put a number a buyer may have back on sale (**D98**).

A number whose login code went to a buyer waits until somebody says what became of it. Two jobs
did not wait (2026-12-26, `todo.md` §53.20):

* the daily check asks Telegram again about a number filed *Dead* or *Banned*, and Telegram's
  *alive* put it on sale;
* a cloud-password job can run long after it was queued. Its end took a number out of *set
  aside*, and the check after it put the number on sale.

The next run could then give the number to a second buyer.

The jobs here are run by the worker itself, against the made-up Telegram, over a throwaway
database. Nothing opens the app's `data/`, and nothing leaves this computer.
"""

from __future__ import annotations

import shutil
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from app.server import worker
from app.server.api.routes.accounts import bulk
from app.server.api.schemas import BulkAction
from app.server.config import get_settings, reset_settings_cache
from app.server.domain.errors import ConflictError
from app.server.domain.sidecar import Proxy as SidecarProxy
from app.server.domain.sidecar import Sidecar
from app.server.domain.states import (
    AccountDisposition,
    Availability,
    Liveness,
    OfferState,
    TaskState,
    Verdict,
)
from app.server.infra.db import reset_engine, session_scope, utcnow
from app.server.infra.models import Account, Buyer, ImportRun, Offer, Proxy, Sale, Task
from app.server.infra.secrets import secret_box
from app.server.infra.telegram import VerifyOutcome, set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.schema import ensure_schema
from app.server.services import (
    audit,
    cloud_password,
    consistency,
    inventory,
    manual_sales,
    possession,
    scrubbing,
    twofa_recovery,
    unreachable,
)
from app.server.services.importing import Importer

PHONE = "4915550000001"  # made up
ANOTHER = "4915550000002"


@pytest.fixture(scope="module")
def an_empty_database(tmp_path_factory) -> Path:
    """One database at head, made once: running every migration for every test is slow."""
    folder = tmp_path_factory.mktemp("migrated") / "data"
    with pytest.MonkeyPatch.context() as patch:
        _use(patch, folder)
        ensure_schema()
        reset_engine()
    reset_settings_cache()
    return folder


@pytest.fixture(autouse=True)
def a_throwaway_database(an_empty_database, tmp_path, monkeypatch):
    folder = tmp_path / "own" / "data"
    shutil.copytree(an_empty_database, folder)
    _use(monkeypatch, folder)
    yield
    reset_engine()
    reset_settings_cache()


def _use(patch, folder: Path) -> None:
    patch.setenv("TGSELL_DATA_DIR", str(folder))
    patch.setenv("TGSELL_TELEGRAM_FAKE", "true")
    reset_engine()
    reset_settings_cache()
    assert Path(get_settings().data_dir).resolve() == folder.resolve()


@pytest.fixture(autouse=True)
def telegram(a_throwaway_database):
    """The made-up Telegram, with one number that signs in, for sale here with its own exit."""
    gateway = FakeGateway()
    set_gateway(gateway)
    secret_box.unlock(bytes(32))
    gateway.set_account(PHONE, cloud_password=False)
    with session_scope() as session:
        for key, name in (("first", "First Buyer"), ("second", "Second Buyer")):
            session.add(Buyer(key=key, display_name=name, bot_handle=f"{key}_bot", active=True))
        exit_ = Proxy(kind="socks5", host="exit.invalid", port=1080)
        session.add(exit_)
        session.flush()
        session.add(
            Account(
                phone=PHONE,
                vault_path=f"vault/{PHONE}",
                availability=Availability.SELLABLE,
                liveness=Liveness.ALIVE,
                api_id=1,
                api_hash_enc=_sealed("hash", "api_hash"),
                proxy_id=exit_.id,
            )
        )
    yield gateway
    secret_box.lock()
    set_gateway(None)


def _sealed(value: str, column: str) -> bytes:
    return secret_box.encrypt(value, table="accounts", column=column, row=PHONE)


# ------------------------------------------------------------------ what happened to the number


def an_offer(state: OfferState, **more) -> int:
    with session_scope() as session:
        account = inventory.get_account(session, PHONE)
        buyer = session.scalar(select(Buyer).where(Buyer.key == "first"))
        offer = Offer(
            account_id=account.id,
            account_phone=PHONE,
            buyer_id=buyer.id,
            state=state,
            dry_run=False,
            **more,
        )
        session.add(offer)
        session.flush()
        return offer.id


def a_buyer_may_have_it() -> int:
    """What a run leaves when the code went and it could not read the answer (**D98**)."""
    offer_id = an_offer(OfferState.NEEDS_ATTENTION)
    now_put_it(Availability.HELD, held_reason="the code went and the answer was not read")
    return offer_id


def the_books_say_a_buyer_has_it() -> None:
    with session_scope() as session:
        buyer = session.scalar(select(Buyer).where(Buyer.key == "first"))
        session.add(Sale(buyer_id=buyer.id, account_phone=PHONE, price_cents=100))


def a_person_said_it_does_not_have_it() -> None:
    a_buyer_may_have_it()
    assert click("release", buyer_does_not_have_it=True)["changed"] == 1


def a_cloud_password_stands(telegram, *, held_here: bool) -> None:
    telegram.set_account(PHONE, cloud_password=True)
    now_put_it(
        twofa_present=True, twofa_password_enc=_sealed("pass", "twofa") if held_here else None
    )


def sold_by_hand(recorded: str | None, *, a_code_was_read: bool = True, meanwhile=None) -> dict:
    """*Sell by hand*, what the person recorded in the window, and the window closes.

    ``meanwhile`` is what a job did to the number while the window was still open.
    """
    with session_scope() as session:
        manual_sales.start(session, PHONE, "first")
    if a_code_was_read:
        a_code_is_read()
    if recorded is not None:
        assert click(recorded)["changed"] == 1
    if meanwhile is not None:
        meanwhile()
    with session_scope() as session:
        return manual_sales.cancel(session, PHONE)


def a_fresh_pair_is_imported() -> None:
    """The importer's own step over a number that is filed dead. The fate goes with the old pair."""
    with session_scope() as session:
        account = inventory.get_account(session, PHONE)
        batch = ImportRun(source_path="made up")
        session.add(batch)
        session.flush()
        pair = Sidecar(
            phone=PHONE,
            telegram_user_id=1000,
            first_name="",
            last_name="",
            username="",
            api_id=1,
            api_hash="hash",
            twofa=None,
            register_time=None,
            status=None,
            reg_country=None,
            reg_outcome=None,
            reg_provider=None,
            proxy=SidecarProxy(kind="socks5", host="exit.invalid", port=1080),
        )
        Importer()._update_account(session, batch.id, account, pair, Path(account.vault_path))


def the_wait_ends() -> None:
    now_put_it(waiting_until=utcnow() - timedelta(minutes=1))
    with session_scope() as session:
        possession.sweep(session)
    the_jobs_run()


def a_code_is_read() -> None:
    with session_scope() as session:
        audit.record(
            session,
            action=manual_sales.CODE_READ,
            actor="worker",
            entity_type="account",
            entity_id=PHONE,
        )


def an_hour_passes() -> None:
    """Two things done one after the other can carry the same time: the clock moves in steps."""
    with session_scope() as session:
        for offer in session.scalars(select(Offer)):
            offer.queued_at -= timedelta(hours=1)
            offer.settled_at -= timedelta(hours=1)


def click(action: str, **more) -> dict:
    """One press in the list's menu: the request the page sends."""
    with session_scope() as session:
        payload = BulkAction(action=action, phones=[PHONE], **more)
        return bulk(payload, session=session, actor="operator", principal=None)


def now_put_it(availability: Availability | None = None, **more) -> None:
    with session_scope() as session:
        account = inventory.get_account(session, PHONE)
        if availability is not None:
            account.availability = availability
        for column, value in more.items():
            setattr(account, column, value)


# ------------------------------------------------------------------ the jobs


def the_jobs_run() -> list[Task]:
    """The worker takes what is due until nothing is. Returns every task there is, oldest first."""
    for _ in range(12):
        if not worker.run_once("test"):
            break
    else:
        pytest.fail("the jobs queue one another for ever")
    with session_scope() as session:
        tasks = list(session.scalars(select(Task).order_by(Task.id)))
        session.expunge_all()
    assert not [task.last_error for task in tasks if task.state is TaskState.DEAD]
    return tasks


def a_job_asked_for_earlier(kind: str) -> list[Task]:
    """One that was in the queue already, before the buyer was known. Its turn comes now."""
    with session_scope() as session:
        account = inventory.get_account(session, PHONE)
        worker.enqueue(session, kind, {"phone": PHONE}, account_id=account.id)
    return the_jobs_run()


def the_daily_check() -> list[Task]:
    with session_scope() as session:
        consistency.sweep(session)
    return the_jobs_run()


def the_hourly_password_pass() -> list[Task]:
    with session_scope() as session:
        cloud_password.sweep(session)
    return the_jobs_run()


def a_removal_telegram_put_off(telegram) -> None:
    """The hourly pass asks for it, and Telegram says *not today* to a fresh session."""
    a_cloud_password_stands(telegram, held_here=True)
    telegram.set_account(PHONE, removal_retry_at=utcnow() + timedelta(hours=20))
    (task,) = the_hourly_password_pass()
    assert (task.kind, task.state) == ("remove_cloud_password", TaskState.PENDING)


def a_day_passes(telegram) -> None:
    telegram.set_account(PHONE, removal_retry_at=None)
    telegram.calls.clear()
    telegram.opens.clear()
    with session_scope() as session:
        for task in session.scalars(select(Task).where(Task.state == TaskState.PENDING)):
            task.next_run_at = utcnow()


def now_it_is() -> tuple[Availability, AccountDisposition | None, str]:
    with session_scope() as session:
        account = inventory.get_account(session, PHONE)
        return account.availability, account.disposition, account.held_reason or ""


def the_password_is_still_held_here() -> bool:
    with session_scope() as session:
        account = inventory.get_account(session, PHONE)
        return account.twofa_present and account.twofa_password_enc is not None


def the_question_is_open(offer_id: int | None = None) -> None:
    """The number is held with its buyer named, and only a person's word puts it on sale."""
    where, fate, why = now_it_is()
    assert (where, fate) == (Availability.HELD, None)
    assert "First Buyer" in why and "offer #" in why
    assert offer_id is None or f"offer #{offer_id} " in why
    asked = click("release")
    assert asked["changed"] == 0, "it went on sale with nobody asked"
    assert asked["skipped"][0]["code"] == possession.WITH_A_BUYER
    assert asked["skipped"][0]["buyer"] == "First Buyer"
    with session_scope() as session, pytest.raises(ConflictError) as refused:
        manual_sales.start(session, PHONE, "second")
    assert refused.value.code == manual_sales.WITH_ANOTHER_BUYER


# ------------------------------------------------------------------ the daily check


@pytest.mark.parametrize("fate", ["dead", "banned"])
def test_the_daily_check_finds_it_alive_and_holds_it(fate):
    offer_id = a_buyer_may_have_it()
    click(fate)

    the_daily_check()

    the_question_is_open(offer_id)


def test_so_does_a_check_that_a_person_asks_for():
    offer_id = a_buyer_may_have_it()
    click("dead")

    assert click("verify")["changed"] == 1
    the_jobs_run()

    the_question_is_open(offer_id)


def test_and_the_hourly_pass_over_numbers_that_gave_no_answer():
    """That pass goes on asking about a number a person marked dead, inside its fourteen days."""
    offer_id = a_buyer_may_have_it()
    week = utcnow() - timedelta(days=8)
    now_put_it(
        unreachable_since=week,
        unreachable_attempts=9,
        unreachable_last_at=week,
        flood_until=week,  # what stopped it is known, so no exit is asked over the network
    )
    with session_scope() as session:
        assert unreachable.mark_dead(session, [PHONE], actor="operator")["marked"] == [PHONE]

    with session_scope() as session:
        assert unreachable.sweep(session)["queued"] == [PHONE]
    the_jobs_run()

    the_question_is_open(offer_id)


def test_a_password_the_buyer_may_have_set_is_not_reset(telegram):
    """Nobody here holds it. It can be the buyer's own, set after it took the number (**D140**)."""
    offer_id = a_buyer_may_have_it()
    click("dead")
    telegram.set_account(PHONE, cloud_password=True)

    the_daily_check()

    the_question_is_open(offer_id)
    assert ("reset_cloud_password", PHONE) not in telegram.calls


def test_a_number_taken_in_again_is_asked_about_at_its_first_check():
    """An import over a dead session leaves the old offer open: it is no answer either."""
    offer_id = a_buyer_may_have_it()
    now_put_it(Availability.UNVERIFIED, held_reason=None)

    click("verify")
    the_jobs_run()

    the_question_is_open(offer_id)


@pytest.mark.parametrize("word", ["dead", "banned"])
def test_dead_recorded_after_the_code_is_a_question_again_once_it_signs_in(word):
    """In the sale window *Dead* ends the sale (**D42**). Telegram says that it was not so."""
    sold_by_hand(word)
    assert now_it_is()[1] is AccountDisposition(word), "until then the person's word stands"

    the_daily_check()

    the_question_is_open()
    with session_scope() as session:
        offer = session.scalar(select(Offer))
        assert (offer.state, offer.settled_at) == (OfferState.NEEDS_ATTENTION, None)
        assert "First Buyer" in offer.error_detail and "a login code was read" in offer.error_detail


def test_an_offer_written_for_the_number_later_does_not_hide_that_one():
    """The history sync writes a closed one for every number another buyer's chat mentions."""
    sold_by_hand("dead")
    an_offer(OfferState.SETTLED, verdict=Verdict.REJECTED, source="history")

    the_daily_check()

    the_question_is_open()


def test_one_answer_is_enough():
    """It is about the number, so it answers for every hand-sale that was before it."""
    sold_by_hand("dead")
    assert click("release")["changed"] == 1
    sold_by_hand("dead")
    the_daily_check()
    the_question_is_open()
    assert click("release", buyer_does_not_have_it=True)["changed"] == 1

    click("dead")
    the_daily_check()

    assert now_it_is() == (Availability.SELLABLE, None, "")
    with session_scope() as session:
        first, second = session.scalars(select(Offer).order_by(Offer.id))
        assert (first.state, second.state) == (OfferState.ABORTED, OfferState.NEEDS_ATTENTION)


def test_a_session_stopped_at_the_password_step_is_not_for_sale_and_is_asked_about_later(telegram):
    offer_id = a_buyer_may_have_it()
    click("dead")
    telegram.set_account(PHONE, outcome=VerifyOutcome.NEEDS_2FA, cloud_password=True)
    the_daily_check()
    assert now_it_is() == (Availability.LOCKED_2FA, None, "")

    telegram.set_account(PHONE, outcome=VerifyOutcome.ALIVE)
    a_job_asked_for_earlier("verify_account")

    the_question_is_open(offer_id)


def test_while_telegram_agrees_that_it_is_dead_that_word_is_the_end_of_it(telegram):
    sold_by_hand("dead")
    telegram.set_account(PHONE, outcome=VerifyOutcome.DEAD)

    the_daily_check()

    assert now_it_is()[1] is AccountDisposition.DEAD
    with session_scope() as session:
        assert session.scalar(select(Offer)).state is OfferState.ABORTED, "nobody is asked"


# ------------------------------------------------------------------ a hand-sale that ended after
#                                                                    its code, by any way back

IT_WILL_NOT_BE_SOLD = ["dead", "banned", "frozen", "deleted"]


@pytest.mark.parametrize("word", ["dead", "banned"])
def test_a_fresh_pair_over_a_number_filed_dead_after_the_code_is_asked_about(word):
    sold_by_hand(word)

    a_fresh_pair_is_imported()
    a_job_asked_for_earlier("verify_account")

    the_question_is_open()


def test_so_is_one_whose_window_closes_after_the_import():
    said = sold_by_hand("dead", meanwhile=a_fresh_pair_is_imported)
    assert "First Buyer" in said["detail"], "the window says why the number is not simply back"

    a_job_asked_for_earlier("verify_account")

    the_question_is_open()


def test_or_after_the_daily_check_found_a_password_in_the_way(telegram):
    def the_check_stops_at_the_password():
        telegram.set_account(PHONE, outcome=VerifyOutcome.NEEDS_2FA, cloud_password=True)
        the_daily_check()
        assert now_it_is()[0] is Availability.LOCKED_2FA

    sold_by_hand("dead", meanwhile=the_check_stops_at_the_password)
    telegram.set_account(PHONE, outcome=VerifyOutcome.ALIVE, cloud_password=False)
    a_job_asked_for_earlier("verify_account")

    the_question_is_open()


@pytest.mark.parametrize("word", IT_WILL_NOT_BE_SOLD)
def test_the_end_of_a_wait_on_such_a_number_does_not_put_it_on_sale(word):
    sold_by_hand(word)
    assert click("waiting")["changed"] == 1

    the_wait_ends()

    the_question_is_open()


@pytest.mark.parametrize("word", IT_WILL_NOT_BE_SOLD)
def test_a_person_can_still_take_that_word_back_with_one_click(word):
    """It was their own, and a misclick costs one click (**D42**). A job is not a person."""
    sold_by_hand(word)

    assert click("release")["changed"] == 1

    assert now_it_is() == (Availability.SELLABLE, None, "")


def test_kept_by_hand_after_that_it_is_still_that_buyers(telegram):
    """*Hold back* says nothing about the buyer, and the hourly pass ends other sign-ins."""
    sold_by_hand("dead")
    assert click("hold")["changed"] == 1

    now_put_it(other_sessions=1, session_created_at=utcnow() - timedelta(days=9))
    with session_scope() as session:
        assert possession.sweep(session)["left_alone"] == [PHONE]
    assert the_jobs_run() == []
    with session_scope() as session, pytest.raises(ConflictError, match="First Buyer"):
        possession.refuse_with_a_buyer(session, inventory.get_account(session, PHONE))
    with session_scope() as session, pytest.raises(ConflictError, match="First Buyer"):
        manual_sales.start(session, PHONE, "second")
    (asked,) = click("release")["skipped"]
    assert (asked["code"], asked["buyer"]) == (possession.WITH_A_BUYER, "First Buyer")
    assert "is not closed" not in asked["reason"], "the hand-sale did end"


def test_the_answer_for_it_is_the_answer_for_the_offer_before_it():
    a_buyer_may_have_it()
    sold_by_hand("dead")
    assert click("release", buyer_does_not_have_it=True)["changed"] == 1

    click("dead")
    the_daily_check()

    assert now_it_is() == (Availability.SELLABLE, None, "")


def test_once_answered_for_it_is_kept_and_put_back_like_any_other():
    sold_by_hand("dead")
    a_fresh_pair_is_imported()
    assert click("release")["skipped"][0]["buyer"] == "First Buyer", "the verdict is gone"
    assert click("release", buyer_does_not_have_it=True)["changed"] == 1

    assert click("hold")["changed"] == 1
    with session_scope() as session:
        possession.refuse_with_a_buyer(session, inventory.get_account(session, PHONE))
    assert click("release")["changed"] == 1


@pytest.mark.parametrize("back", [a_fresh_pair_is_imported, the_wait_ends, None])
def test_one_that_ended_before_any_code_comes_back_with_nobody_asked(back):
    sold_by_hand("dead", a_code_was_read=False)
    if back is None:
        assert click("release")["changed"] == 1
    elif back is the_wait_ends:
        assert click("waiting")["changed"] == 1
        back()
    else:
        back()
        a_job_asked_for_earlier("verify_account")

    assert now_it_is() == (Availability.SELLABLE, None, "")


@pytest.mark.parametrize("where", [Availability.UNVERIFIED, Availability.LOCKED_2FA])
def test_before_its_check_too_it_is_sold_by_hand_to_the_same_buyer_only(where):
    a_buyer_may_have_it()
    now_put_it(where, held_reason=None)

    with session_scope() as session, pytest.raises(ConflictError) as refused:
        manual_sales.start(session, PHONE, "second")
    assert refused.value.code == manual_sales.WITH_ANOTHER_BUYER
    with session_scope() as session:
        assert manual_sales.start(session, PHONE, "first")["buyer"] == "first"


@pytest.mark.parametrize("where", [Availability.UNVERIFIED, Availability.LOCKED_2FA])
def test_and_to_any_buyer_once_a_person_has_answered(where):
    a_person_said_it_does_not_have_it()
    now_put_it(where)

    with session_scope() as session:
        assert manual_sales.start(session, PHONE, "second")["buyer"] == "second"


# ------------------------------------------------------------------ the cloud-password jobs


@pytest.mark.parametrize("recorded", [None, "duplicate", "quarantine", "waiting", "dead"])
def test_a_removal_that_was_put_off_leaves_the_buyers_number_alone(telegram, recorded):
    a_removal_telegram_put_off(telegram)
    sold_by_hand(recorded)
    before = now_it_is()

    a_day_passes(telegram)
    tasks = the_jobs_run()

    assert now_it_is() == before
    assert telegram.opens == [], "the account was opened while a buyer may be signed in to it"
    assert the_password_is_still_held_here()
    assert [task.kind for task in tasks] == ["remove_cloud_password"], "no check, and no clear"
    assert tasks[0].state is TaskState.DONE and tasks[0].result["skipped"] is True


def test_the_job_says_who_may_have_it(telegram):
    a_removal_telegram_put_off(telegram)
    sold_by_hand(None)

    a_day_passes(telegram)
    (task,) = the_jobs_run()

    assert "First Buyer" in task.result["reason"]


@pytest.mark.parametrize("fate", ["frozen", "duplicate", "quarantine"])
def test_a_removal_does_not_undo_a_fate_either(telegram, fate):
    """Nobody has the number. It was set aside while the job waited, and it stays set aside."""
    a_removal_telegram_put_off(telegram)
    click(fate)
    before = now_it_is()

    a_day_passes(telegram)
    the_jobs_run()

    assert now_it_is() == before
    assert telegram.opens == [] and the_password_is_still_held_here()


@pytest.mark.parametrize("held_here", [True, False], ids=["removal", "reset"])
def test_behind_a_password_the_buyer_is_asked_about_too(telegram, held_here):
    offer_id = a_buyer_may_have_it()
    a_cloud_password_stands(telegram, held_here=held_here)
    now_put_it(Availability.LOCKED_2FA, held_reason=None)

    ask = cloud_password.request_removal if held_here else cloud_password.request_reset
    with session_scope() as session, pytest.raises(ConflictError, match="First Buyer"):
        ask(session, PHONE, actor="operator")

    (job,) = a_job_asked_for_earlier(
        "remove_cloud_password" if held_here else "reset_cloud_password"
    )
    assert now_it_is()[0] is Availability.LOCKED_2FA

    # Left there it would be refused every hour, and nobody would be told why it does not move.
    assert [task.id for task in the_hourly_password_pass()] == [job.id], "nothing new is asked for"
    assert telegram.opens == []
    the_question_is_open(offer_id)


@pytest.mark.parametrize("held_here", [True, False], ids=["removal", "reset"])
def test_such_numbers_do_not_keep_the_pass_from_the_others(telegram, held_here):
    """It takes the first few, by age. Numbers it always refused would fill it for ever."""
    a_buyer_may_have_it()
    a_cloud_password_stands(telegram, held_here=held_here)
    now_put_it(Availability.LOCKED_2FA, held_reason=None)
    with session_scope() as session:
        first = inventory.get_account(session, PHONE)
        session.add(
            Account(
                phone=ANOTHER,
                vault_path=f"vault/{ANOTHER}",
                availability=Availability.LOCKED_2FA,
                liveness=Liveness.ALIVE,
                api_id=1,
                api_hash_enc=first.api_hash_enc,
                proxy_id=first.proxy_id,
                twofa_present=True,
                twofa_password_enc=first.twofa_password_enc,
            )
        )

    asked_for, left_alone = [], []
    for _ in range(2):
        with session_scope() as session:
            done = cloud_password.sweep(session, limit=1)
            asked_for += done["queued"] + done["queued_removals"]
            left_alone += done.get("left_alone", [])

    assert asked_for == [ANOTHER]
    assert left_alone == [PHONE]


@pytest.mark.parametrize("held_here", [True, False], ids=["removal", "reset"])
def test_nor_one_that_a_person_files_while_the_account_is_open(telegram, monkeypatch, held_here):
    a_cloud_password_stands(telegram, held_here=held_here)
    telegram.set_account(PHONE, reset_until=utcnow() - timedelta(minutes=1))
    now_put_it(Availability.LOCKED_2FA)
    opened = cloud_password._open

    async def and_a_person_clicks(phone: str, owner: str):
        client = await opened(phone, owner)
        assert click("duplicate")["changed"] == 1
        return client

    monkeypatch.setattr(cloud_password, "_open", and_a_person_clicks)
    the_hourly_password_pass()

    assert now_it_is()[:2] == (Availability.QUARANTINED, AccountDisposition.DUPLICATE)
    with session_scope() as session:
        assert not inventory.get_account(session, PHONE).twofa_present, (
            "the password itself is gone"
        )


@pytest.mark.parametrize("click_", ["duplicate", "frozen", "quarantine", "hold"])
def test_nor_does_a_reset_that_telegram_puts_off(telegram, monkeypatch, click_):
    """*In seven days* is its usual answer, and it made *Waiting* of whatever a person had said."""
    a_cloud_password_stands(telegram, held_here=False)
    now_put_it(Availability.LOCKED_2FA)
    opened, before = cloud_password._open, []

    async def and_a_person_clicks(phone: str, owner: str):
        client = await opened(phone, owner)
        assert click(click_)["changed"] == 1
        before.append(now_it_is())
        return client

    monkeypatch.setattr(cloud_password, "_open", and_a_person_clicks)
    the_hourly_password_pass()

    assert now_it_is() == before[0]
    with session_scope() as session:
        account = inventory.get_account(session, PHONE)
        assert account.waiting_until is None
        assert "Telegram completes" in account.notes, "the date is not lost"


def test_nor_does_one_take_a_number_out_of_a_hand_sale(telegram):
    a_cloud_password_stands(telegram, held_here=False)
    now_put_it(Availability.LOCKED_2FA)
    with session_scope() as session:
        manual_sales.start(session, PHONE, "first")

    a_job_asked_for_earlier("reset_cloud_password")

    assert now_it_is()[0] is Availability.OFFERED


@pytest.mark.parametrize("a_buyer", [True, False], ids=["a buyer may have it", "set aside"])
def test_a_batch_of_resets_says_which_one_was_not_done(telegram, a_buyer):
    a_cloud_password_stands(telegram, held_here=False)
    now_put_it(Availability.LOCKED_2FA)
    with session_scope() as session:
        batch = twofa_recovery.preview(session, [PHONE], actor="operator")["batch_id"]
    with session_scope() as session:
        twofa_recovery.confirm(session, batch, actor="operator")
    a_buyer_may_have_it() if a_buyer else click("duplicate")

    (*_, job) = the_jobs_run()

    assert telegram.opens == []
    with session_scope() as session:
        said = twofa_recovery.get_batch(session, batch, actor="operator")
    assert (said["completed_count"], said["skipped_count"]) == (0, 1)
    assert (said["items"][0]["status"], said["items"][0]["reason"]) == (
        "skipped",
        job.result["reason"],
    )


def test_a_removal_does_end_the_wait_that_its_own_password_was_in(telegram):
    a_cloud_password_stands(telegram, held_here=True)
    with session_scope() as session:
        account = inventory.get_account(session, PHONE)
        cloud_password.park(session, account, utcnow() + timedelta(days=7), actor="worker")

    a_job_asked_for_earlier("remove_cloud_password")

    assert now_it_is() == (Availability.SELLABLE, None, "")


def test_a_reset_does_not_end_a_fate_that_is_not_its_own(telegram):
    a_cloud_password_stands(telegram, held_here=False)
    now_put_it(Availability.LOCKED_2FA)
    with session_scope() as session:
        cloud_password.request_reset(session, PHONE, actor="operator")
    click("duplicate")

    the_jobs_run()

    assert now_it_is()[1] is AccountDisposition.DUPLICATE
    assert telegram.opens == []


def test_nor_does_taking_a_reset_back_put_it_on_sale():
    offer_id = a_buyer_may_have_it()
    with session_scope() as session:
        account = inventory.get_account(session, PHONE)
        cloud_password.park(session, account, utcnow() + timedelta(days=7), actor="worker")

    with session_scope() as session:
        cloud_password.request_cancel(session, PHONE, actor="operator")
    the_jobs_run()

    the_question_is_open(offer_id)


@pytest.mark.parametrize("where", [Availability.UNVERIFIED, Availability.LOCKED_2FA])
def test_before_its_check_its_other_devices_are_left_alone(where):
    """The buyer's own sign-in is one of them, and the last step of a clear ends them all."""
    a_buyer_may_have_it()
    now_put_it(where, held_reason=None, other_sessions=1)

    with session_scope() as session, pytest.raises(ConflictError) as refused:
        manual_sales.end_other_sessions_now(session, PHONE, actor="operator")
    assert refused.value.code == possession.WITH_A_BUYER
    with session_scope() as session, pytest.raises(ConflictError, match="First Buyer"):
        scrubbing.queue(session, PHONE, actor="operator")


# ------------------------------------------------------------------ both kinds of job


@pytest.mark.parametrize(
    "kind", ["verify_account", "remove_cloud_password", "reset_cloud_password"]
)
def test_neither_opens_a_number_the_books_say_a_buyer_has(telegram, kind):
    """As before: that one is not in doubt, and it is not dialled at all (**D140**)."""
    the_books_say_a_buyer_has_it()
    if kind == "verify_account":
        click("dead")
    else:
        a_cloud_password_stands(telegram, held_here=kind.startswith("remove"))
        now_put_it(Availability.LOCKED_2FA)
    before = now_it_is()

    assert the_daily_check() == [] and the_hourly_password_pass() == []
    a_job_asked_for_earlier(kind)

    assert now_it_is() == before
    assert telegram.opens == []


@pytest.mark.parametrize("kind", ["verify_account", "remove_cloud_password"])
def test_a_number_in_the_middle_of_a_run_stays_with_that_run(telegram, kind):
    """It always has an open offer. That one is not a question yet: the run is still asking."""
    a_cloud_password_stands(telegram, held_here=True)
    an_offer(OfferState.AWAITING_REPLY)
    now_put_it(Availability.OFFERED)

    a_job_asked_for_earlier(kind)

    assert now_it_is() == (Availability.OFFERED, None, "")
    assert the_password_is_still_held_here()


# ------------------------------------------------------------------ ordinary stock, as before


def a_run_stopped_before_its_buyer() -> None:
    an_offer(OfferState.ABORTED)
    a_code_is_read()  # by a person, in the drawer. No buyer asked for it


def a_hand_sale_its_buyer_refused() -> None:
    """After the code: the buyer's own chat said so, and the sale is settled with that."""
    with session_scope() as session:
        manual_sales.start(session, PHONE, "first")
    a_code_is_read()
    with session_scope() as session:
        offer = session.scalar(select(Offer))
        offer.state, offer.verdict, offer.settled_at = (
            OfferState.SETTLED,
            Verdict.REJECTED,
            utcnow(),
        )
    now_put_it(Availability.SELLABLE, held_reason=None)


ANSWERED = {
    "never offered": lambda: None,
    "refused by its buyer": lambda: an_offer(OfferState.SETTLED, verdict=Verdict.REJECTED),
    "stopped before the buyer": a_run_stopped_before_its_buyer,
    "released by a person": a_person_said_it_does_not_have_it,
    "a window closed before the code": lambda: sold_by_hand(None, a_code_was_read=False),
    "a hand-sale its buyer refused": a_hand_sale_its_buyer_refused,
}
"""Nobody has these. Whatever is on their books has had its answer."""

answered = pytest.mark.parametrize("history", ANSWERED.values(), ids=ANSWERED.keys())


@answered
@pytest.mark.parametrize("fate", ["dead", "banned"])
def test_an_ordinary_number_that_signs_in_again_is_back_on_sale(history, fate):
    history()
    click(fate)

    the_daily_check()

    assert now_it_is() == (Availability.SELLABLE, None, "")


@pytest.mark.parametrize("one_was_read_later", [False, True])
def test_dead_recorded_before_any_code_is_back_on_sale_too(one_was_read_later):
    sold_by_hand("dead", a_code_was_read=False)
    if one_was_read_later:
        an_hour_passes()
        a_code_is_read()  # after the window closed: it is not that buyer's

    the_daily_check()

    assert now_it_is()[0] is Availability.SELLABLE


@pytest.mark.parametrize("held_here", [None, True], ids=["no password", "a held password"])
def test_a_number_that_is_for_sale_stays_for_sale(telegram, held_here):
    """A run or a person put it there. An offer that still wants a look does not take it out."""
    if held_here:
        a_cloud_password_stands(telegram, held_here=True)
    an_offer(OfferState.NEEDS_ATTENTION)

    a_job_asked_for_earlier("verify_account")
    the_hourly_password_pass()

    assert now_it_is() == (Availability.SELLABLE, None, "")
    assert not the_password_is_still_held_here()


def test_nor_does_the_hourly_password_pass_take_it_off_sale(telegram):
    a_cloud_password_stands(telegram, held_here=True)
    an_offer(OfferState.NEEDS_ATTENTION)

    assert "remove_cloud_password" in [task.kind for task in the_hourly_password_pass()]

    assert now_it_is() == (Availability.SELLABLE, None, "")
    assert not the_password_is_still_held_here()


@pytest.mark.parametrize("held_here", [True, False], ids=["removal", "reset"])
def test_once_a_person_has_answered_the_password_goes_as_it_does_for_any_other(telegram, held_here):
    a_buyer_may_have_it()
    a_cloud_password_stands(telegram, held_here=held_here)
    now_put_it(Availability.LOCKED_2FA, held_reason=None)
    the_hourly_password_pass()
    assert now_it_is()[0] is Availability.HELD

    assert click("release", buyer_does_not_have_it=True)["changed"] == 1
    a_job_asked_for_earlier("verify_account")
    the_hourly_password_pass()

    if held_here:
        assert now_it_is()[0] is Availability.SELLABLE
        assert not the_password_is_still_held_here()
    else:
        assert now_it_is()[1] is AccountDisposition.WAITING, "Telegram's seven days have begun"


@pytest.mark.parametrize("a_buyer", [True, False], ids=["a buyer may have it", "nobody has it"])
def test_a_number_telegram_still_refuses_stays_dead(telegram, a_buyer):
    if a_buyer:
        a_buyer_may_have_it()
    click("dead")
    telegram.set_account(PHONE, outcome=VerifyOutcome.DEAD)

    the_daily_check()

    assert now_it_is()[:2] == (Availability.QUARANTINED, AccountDisposition.DEAD)


@answered
def test_a_held_password_is_still_removed_and_the_number_goes_on_sale(telegram, history):
    history()
    a_cloud_password_stands(telegram, held_here=True)
    now_put_it(Availability.LOCKED_2FA)

    the_hourly_password_pass()

    assert now_it_is()[0] is Availability.SELLABLE
    assert not the_password_is_still_held_here()


def test_so_is_one_that_telegram_put_off_for_a_day(telegram):
    a_removal_telegram_put_off(telegram)

    a_day_passes(telegram)
    the_jobs_run()

    assert now_it_is()[0] is Availability.SELLABLE
    assert not the_password_is_still_held_here()


def test_and_it_is_still_cleared_on_its_way_out_when_that_is_switched_on(telegram, monkeypatch):
    monkeypatch.setattr(scrubbing, "automatic", lambda: True)
    a_cloud_password_stands(telegram, held_here=True)

    the_hourly_password_pass()

    assert ("scrub", PHONE) in telegram.calls
    assert now_it_is()[0] is Availability.SELLABLE


def test_a_hold_with_no_buyer_behind_it_does_not_stop_a_removal(telegram):
    a_removal_telegram_put_off(telegram)
    click("hold")

    a_day_passes(telegram)
    the_jobs_run()

    assert now_it_is()[0] is Availability.HELD, "a hold is a person's decision"
    assert not the_password_is_still_held_here()


def test_nor_does_a_hand_sale_that_no_code_was_read_for(telegram):
    """Its buyer has nothing to sign in with yet, and wants the password gone."""
    a_removal_telegram_put_off(telegram)
    with session_scope() as session:
        manual_sales.start(session, PHONE, "first")

    a_day_passes(telegram)
    the_jobs_run()

    assert now_it_is()[0] is Availability.OFFERED
    assert not the_password_is_still_held_here()


@answered
def test_a_password_nobody_holds_is_still_reset_and_the_number_goes_on_sale(telegram, history):
    history()
    a_cloud_password_stands(telegram, held_here=False)
    now_put_it(Availability.LOCKED_2FA)

    the_hourly_password_pass()
    assert now_it_is()[1] is AccountDisposition.WAITING, "Telegram's seven days have begun"

    telegram.set_account(PHONE, reset_until=utcnow() - timedelta(minutes=1))
    now_put_it(waiting_until=utcnow() - timedelta(minutes=1))
    with session_scope() as session:
        assert possession.sweep(session)["queued"] == [PHONE]
    the_jobs_run()

    assert now_it_is()[0] is Availability.SELLABLE


def test_a_reset_that_telegram_puts_off_again_on_its_day_goes_on_waiting(telegram):
    a_cloud_password_stands(telegram, held_here=False)
    now_put_it(Availability.LOCKED_2FA)
    the_hourly_password_pass()

    the_wait_ends()

    assert telegram.calls.count(("reset_cloud_password", PHONE)) == 2, "asked again on the day"
    assert now_it_is()[1] is AccountDisposition.WAITING


@pytest.mark.parametrize("a_password_stands", [True, False])
def test_a_reset_taken_back_still_leaves_the_number_where_it_belongs(telegram, a_password_stands):
    a_cloud_password_stands(telegram, held_here=False)
    now_put_it(twofa_present=a_password_stands)
    with session_scope() as session:
        account = inventory.get_account(session, PHONE)
        cloud_password.park(session, account, utcnow() + timedelta(days=7), actor="worker")

    with session_scope() as session:
        cloud_password.request_cancel(session, PHONE, actor="operator")
    the_jobs_run()

    where = Availability.LOCKED_2FA if a_password_stands else Availability.SELLABLE
    assert now_it_is()[0] is where
