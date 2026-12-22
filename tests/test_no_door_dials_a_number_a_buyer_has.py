# ruff: noqa: F811 — see the import of `delivery` below
"""No door dials a number that is set aside because a buyer has it (**D140**).

*Verify*, *Fresh exit* and *Change proxy* refused such a number first
(``tests/test_verify_does_not_dial_a_number_a_buyer_has.py``). Seven other ways still queued a
dial for it, and two of them, *Sign out other devices* and *Clear all data*, end every other
sign-in of the account: the buyer's own is one of those.

Held here, for a sale, a receipt of our own run and a receipt read in the buyer's chat:

* every door a person presses refuses it before anything is queued, and says who has it;
* the two passes that run by themselves leave it out;
* a task that was queued before the number was held opens nothing, and ends as an answer rather
  than as a failure tried three times: the refusal is where the dial is built
  (``verification.build_credential``), so a door written later meets it too;
* the one dial a buyer is owed, the sign-out that ends its own sale, still goes through there;
* the end of a waiting period does not put such a number back on sale, and TG Lab does not open it;
* a number that is not set aside but not for sale either (never verified, held, locked behind a
  password) is asked about the same way. One that is for sale is not: a person or a run put it
  there, and a run dials it.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import delete, select
from test_a_receipt_read_in_the_chat_holds_the_number_back import RECEIVED, _the_chat_says
from test_the_same_dead_session_is_not_imported_twice import delivery  # noqa: F401
from test_verify_does_not_dial_a_number_a_buyer_has import OURS, THEIRS, _held_back

from app.server import worker
from app.server.api.routes import accounts as doors
from app.server.api.schemas import BulkAction, ConversationScanRequest
from app.server.domain.errors import BuyersNumberError, ConflictError
from app.server.domain.states import (
    AccountDisposition,
    Availability,
    ConversationScanStatus,
    Liveness,
    TaskState,
)
from app.server.infra.db import session_scope, utcnow
from app.server.infra.models import Account, ConversationScan, Proxy, Task
from app.server.infra.telegram import set_gateway
from app.server.infra.telegram.fake import FakeGateway
from app.server.services import (
    cloud_password,
    consistency,
    exit_bridge,
    inventory,
    possession,
    reproxy,
    tglab_prepare,
    unreachable,
    verification,
)


class _Anyone:
    """The principal of a person who may do all of it."""

    def allows(self, _permission: str) -> bool:
        return True


class _Watched(FakeGateway):
    """The in-memory Telegram, writing down every account it is asked to open."""

    def __init__(self) -> None:
        super().__init__()
        self.opened: list[str] = []

    async def account_session(self, credential, *, redial: bool = True):
        self.opened.append(credential.phone)
        return await super().account_session(credential, redial=redial)


@pytest.fixture
def telegram():
    gateway = _Watched()
    set_gateway(gateway)
    yield gateway
    set_gateway(None)


def _hold(delivery: Path, by: str) -> None:
    if by != "chat":
        _held_back(delivery, by=by)
    else:
        from test_the_same_dead_session_is_not_imported_twice import _import

        _the_chat_says(RECEIVED)
        _import(delivery)
        with session_scope() as session:
            exit_ = Proxy(kind="socks5", host="127.0.0.1", port=1080, health="ok")
            session.add(exit_)
            session.flush()
            for account in session.scalars(select(Account)):
                account.proxy_id = exit_.id
    with session_scope() as session:
        assert inventory.get_account(session, THEIRS).availability is Availability.QUARANTINED, (
            "the premise: held back"
        )
        session.execute(delete(Task))


def _file(phone: str, **facts) -> None:
    with session_scope() as session:
        account = inventory.get_account(session, phone)
        for name, value in facts.items():
            setattr(account, name, value)


def _queued() -> list[tuple[str, str]]:
    """Every task that names an account, as ``(kind, phone)``."""
    with session_scope() as session:
        phones = dict(session.execute(select(Account.id, Account.phone)).all())
        return sorted(
            (task.kind, phones[task.account_id])
            for task in session.scalars(select(Task))
            if task.account_id in phones
        )


def _bulk(action: str):
    def press(session):
        return doors.bulk(
            BulkAction(action=action, phones=[THEIRS]),
            session=session,
            actor="test",
            principal=_Anyone(),
        )

    return press


DOORS = {
    "sign out other devices": _bulk("end_sessions"),
    "clear all data": _bulk("scrub"),
    "recheck frozen": _bulk("recover_frozen"),
    "read login code": lambda session: doors.login_code(THEIRS, None, session=session, _="test"),
    "scan conversations again": lambda session: doors.rescan_conversations(
        THEIRS, ConversationScanRequest(), session=session, _="test"
    ),
}


# ------------------------------------------------------------- the doors a person presses


@pytest.mark.parametrize("by", ["sale", "receipt", "chat"])
@pytest.mark.parametrize("door", DOORS)
def test_the_door_refuses_it_and_says_who_has_it(delivery: Path, door: str, by: str):
    _hold(delivery, by)
    if door == "recheck frozen":
        _file(THEIRS, disposition=AccountDisposition.FROZEN)

    said, answer = "", None
    try:
        with session_scope() as session:
            answer = DOORS[door](session)
    except ConflictError as refused:
        said = refused.message

    assert _queued() == [], "a number a buyer has was queued to be dialled"
    if answer is not None:  # a door over a selection answers with what it left out, and why
        said = " ".join(str(skip["reason"]) for skip in answer["skipped"])
    assert ("TG GET" if by == "chat" else "TG-LioN") in said, said


@pytest.mark.parametrize("door", ["sign out other devices", "read login code"])
def test_a_number_nobody_has_still_goes_through(delivery: Path, door: str):
    """The same doors, for a number released by hand: the refusal is about the buyer alone."""
    _hold(delivery, "sale")
    with session_scope() as session:
        inventory.set_availability(
            session,
            inventory.get_account(session, THEIRS),
            Availability.SELLABLE,
            reason="the buyer gave it back",
        )

    with session_scope() as session:
        DOORS[door](session)

    assert [phone for _kind, phone in _queued()] == [THEIRS]


# ------------------------------------------------------------- the passes nobody presses


@pytest.mark.parametrize("by", ["sale", "receipt", "chat"])
def test_the_hourly_retry_leaves_it_out(delivery: Path, by: str):
    _hold(delivery, by)
    stuck = {
        "disposition": AccountDisposition.DEAD,
        "availability": Availability.QUARANTINED,
        "unreachable_since": utcnow() - timedelta(days=1),
        "unreachable_last_at": utcnow() - timedelta(hours=20),
        "unreachable_attempts": 1,
    }
    for phone in (THEIRS, OURS):
        _file(phone, **stuck)

    with session_scope() as session:
        unreachable.sweep(session)
        # …and the row does not promise a try that will not come.
        assert unreachable.next_try_at(inventory.get_account(session, THEIRS)) is None
        assert unreachable.next_try_at(inventory.get_account(session, OURS)) is not None

    assert {phone for _kind, phone in _queued()} == {OURS}


@pytest.mark.parametrize("by", ["sale", "receipt", "chat"])
def test_the_nightly_pass_leaves_it_out(delivery: Path, by: str):
    _hold(delivery, by)
    for phone in (THEIRS, OURS):
        _file(
            phone,
            disposition=AccountDisposition.DEAD,
            availability=Availability.QUARANTINED,
            liveness=Liveness.ALIVE,
        )

    with session_scope() as session:
        consistency.sweep(session)

    assert {phone for _kind, phone in _queued()} == {OURS}


# ------------------------------------------------------------ work queued before the hold


def _a_scan() -> dict:
    with session_scope() as session:
        scan = ConversationScan(
            account_id=inventory.get_account(session, THEIRS).id,
            status=ConversationScanStatus.PENDING,
        )
        session.add(scan)
        session.flush()
        return {"scan_id": scan.id}


QUEUED_EARLIER = {
    "verify_account": lambda: {"phone": THEIRS},
    "read_login_code": lambda: {"phone": THEIRS, "timeout_s": 1},
    "end_other_sessions": lambda: {"phone": THEIRS, "reason": "queued before"},
    "scrub_account": lambda: {"phone": THEIRS},
    "reset_cloud_password": lambda: {"phone": THEIRS},
    "conversation_scan": _a_scan,
}


@pytest.mark.parametrize("by", ["sale", "receipt", "chat"])
@pytest.mark.parametrize("kind", QUEUED_EARLIER)
def test_a_task_queued_before_the_hold_opens_nothing(
    delivery: Path, telegram: _Watched, kind: str, by: str
):
    _hold(delivery, by)
    payload = QUEUED_EARLIER[kind]()
    with session_scope() as session:
        account = inventory.get_account(session, THEIRS)
        task_id = worker.enqueue(session, kind, payload, account_id=account.id).id

    worker.run_once("w1")

    assert telegram.opened == [], "the buyer's account was dialled"
    with session_scope() as session:
        task = session.get(Task, task_id)
        assert task.state is TaskState.DONE, (task.state, task.last_error)
        assert "TG GET" in str(task.result) or "TG-LioN" in str(task.result), task.result
        assert inventory.get_account(session, THEIRS).lease_owner is None, "left leased"


# --------------------------------------------- what a review found still open (2026-12-23)


@pytest.mark.parametrize("others", [0, 2])
@pytest.mark.parametrize("by", ["sale", "receipt", "chat"])
def test_the_end_of_a_waiting_period_leaves_it_where_it_is(delivery: Path, by: str, others: int):
    """The hourly pass put it back on sale by itself, and a number on sale is not asked about."""
    _hold(delivery, by)
    past = utcnow() - timedelta(hours=1)
    for phone in (THEIRS, OURS):
        _file(
            phone,
            availability=Availability.QUARANTINED,
            disposition=AccountDisposition.WAITING,
            waiting_until=past,
            other_sessions=others,
        )

    with session_scope() as session:
        report = possession.sweep(session)
        theirs = inventory.get_account(session, THEIRS)
        assert theirs.availability is Availability.QUARANTINED
        assert report["released"] == [OURS]
        assert report["left_alone"] == [THEIRS]
    assert {phone for _, phone in _queued()} == {OURS}


@pytest.mark.parametrize("by", ["sale", "receipt", "chat"])
def test_a_password_reset_that_is_due_is_not_asked_for_again(delivery: Path, by: str):
    """It was queued every hour, and refused every hour."""
    _hold(delivery, by)
    _file(
        THEIRS,
        disposition=AccountDisposition.WAITING,
        waiting_until=utcnow() - timedelta(hours=1),
        waiting_kind="twofa_reset",
        liveness=Liveness.ALIVE,
        twofa_present=True,
    )

    with session_scope() as session:
        possession.sweep(session)
    assert _queued() == []
    with session_scope() as session:
        account = inventory.get_account(session, THEIRS)
        decision = cloud_password.reset_eligibility(session, account)
        assert decision["status"] == "blocked" and "not ours to reset" in decision["reason"]
        with pytest.raises(BuyersNumberError):
            cloud_password.request_cancel(session, THEIRS, actor="test")


@pytest.mark.parametrize("held_here", [False, True], ids=["reset", "removal"])
def test_the_hourly_password_pass_does_not_look_at_it(delivery: Path, held_here: bool, monkeypatch):
    """The pass takes 25 rows. Buyers' numbers, refused one by one, would fill it every hour."""
    _hold(delivery, "chat")
    for phone in (THEIRS, OURS):
        _file(
            phone,
            availability=Availability.LOCKED_2FA,
            disposition=None,
            liveness=Liveness.ALIVE,
            twofa_present=True,
            twofa_password_enc=b"kept" if held_here else None,
        )
    looked_at: list[str] = []
    for queue in ("queue_reset", "queue_removal"):
        monkeypatch.setattr(
            cloud_password, queue, lambda _session, account, **_: looked_at.append(account.phone)
        )
    monkeypatch.setattr(cloud_password, "automatic", lambda: True)

    with session_scope() as session:
        cloud_password.sweep(session)

    assert looked_at == [OURS]


NOT_FOR_SALE = [Availability.UNVERIFIED, Availability.HELD, Availability.LOCKED_2FA]


@pytest.mark.parametrize("by", ["sale", "receipt", "chat"])
@pytest.mark.parametrize("state", NOT_FOR_SALE)
def test_a_number_in_stock_that_a_buyer_has_is_not_dialled_either(
    delivery: Path, telegram: _Watched, state: Availability, by: str
):
    """It came in before its receipt was read, or waits for its sign-out: nobody set it aside."""
    _hold(delivery, by)
    _file(THEIRS, availability=state, disposition=None)

    with session_scope() as session:
        account = inventory.get_account(session, THEIRS)
        task_id = worker.enqueue(
            session, "verify_account", {"phone": THEIRS}, account_id=account.id
        ).id
    worker.run_once("w1")

    assert telegram.opened == [], "the buyer's account was dialled"
    with session_scope() as session:
        assert session.get(Task, task_id).state is TaskState.DONE
        account = inventory.get_account(session, THEIRS)
        assert possession.with_a_buyer(session, account) is not None
        with pytest.raises(BuyersNumberError) as refusal:
            inventory.refuse_dial(account)
        assert "is with a buyer" in refusal.value.message


@pytest.mark.parametrize("state", [Availability.UNVERIFIED, Availability.HELD])
def test_the_hourly_retry_leaves_such_a_number_out(delivery: Path, state: Availability):
    _hold(delivery, "chat")
    since = utcnow() - timedelta(days=1)
    for phone in (THEIRS, OURS):
        _file(
            phone,
            availability=state,
            disposition=None,
            verify_result="unreachable",
            unreachable_since=since,
            unreachable_last_at=since,
            unreachable_attempts=1,
        )

    with session_scope() as session:
        assert [account.phone for account in unreachable.due(session)] == [OURS]
        assert unreachable.next_try_at(inventory.get_account(session, OURS)) is not None
        assert unreachable.next_try_at(inventory.get_account(session, THEIRS)) is None


def test_a_number_for_sale_is_dialled(delivery: Path):
    """A person released it, or a run offers it again after the buyer's day: their word stands."""
    _hold(delivery, "receipt")
    with session_scope() as session:
        account = inventory.get_account(session, THEIRS)
        inventory.set_availability(session, account, Availability.SELLABLE, reason="it came back")
        inventory.refuse_dial(account)
        assert verification.build_credential(session, account).phone == THEIRS


def test_a_held_number_can_be_given_an_exit_for_its_sign_out(delivery: Path):
    """The buyer waits for that sign-out, and it cannot be made through a dead exit. The exit is
    changed; the verify that would follow is refused."""
    _hold(delivery, "receipt")
    _file(THEIRS, availability=Availability.HELD, disposition=None, verify_result="unreachable")

    with session_scope() as session:
        account = inventory.get_account(session, THEIRS)
        inventory.refuse_dial(account, new_exit=True)
        reach = session.scalars(select(Account.phone).where(*inventory.fresh_exit_can_reach()))
        assert THEIRS in reach.all()
        with pytest.raises(BuyersNumberError):
            verification.build_credential(session, account)


@pytest.mark.parametrize("by", ["sale", "receipt", "chat"])
def test_a_fresh_exit_queued_before_the_hold_looks_for_no_exit(
    delivery: Path, telegram: _Watched, by: str, monkeypatch
):
    _hold(delivery, by)
    looked: list[str] = []
    monkeypatch.setattr(reproxy, "_rotation_template", lambda phone: looked.append(phone))
    with session_scope() as session:
        account = inventory.get_account(session, THEIRS)
        task_id = worker.enqueue(
            session, "reproxy_and_verify", {"phone": THEIRS}, account_id=account.id
        ).id
    worker.run_once("w1")

    assert (looked, telegram.opened) == ([], [])
    with session_scope() as session:
        assert session.get(Task, task_id).state is TaskState.DONE


@pytest.mark.parametrize("state", [Availability.QUARANTINED, Availability.SOLD])
@pytest.mark.parametrize("open_it", ["prepare_portable", "prepare_android"])
def test_tg_lab_does_not_open_it(delivery: Path, state: Availability, open_it: str, monkeypatch):
    """A client that is signed in there connects as the number the moment it starts."""
    _hold(delivery, "sale")
    _file(THEIRS, availability=state)
    started: list[str] = []

    def _start(phone, *_args, **_kwargs):
        started.append(phone)
        raise ConflictError("the test stops here", code="test.stop")

    monkeypatch.setattr(exit_bridge, "start_bridge", _start)
    monkeypatch.setattr(tglab_prepare.sw, "_find_adb_path", lambda: "adb")
    monkeypatch.setattr(tglab_prepare, "_pick_device", lambda _adb: "a-device")

    with pytest.raises(ConflictError) as refusal:
        getattr(tglab_prepare, open_it)(THEIRS)

    assert started == []
    assert refusal.value.code in {"account.sold_before", "account.sold"}, refusal.value.message


# ------------------------------------------------------------- where every dial is built


@pytest.mark.parametrize("by", ["sale", "receipt", "chat"])
def test_no_dial_is_built_for_it_but_the_sign_out_that_ends_its_sale(delivery: Path, by: str):
    _hold(delivery, by)

    with session_scope() as session:
        account = inventory.get_account(session, THEIRS)
        with pytest.raises(BuyersNumberError):
            verification.build_credential(session, account)
        owed = verification.build_credential(session, account, ends_the_sale=True)
        assert owed.phone == THEIRS
        assert verification.build_credential(session, inventory.get_account(session, OURS))
