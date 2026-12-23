"""A large delivery is taken several pairs at a time (D264).

The owner's import of 40,000 pairs took close to an hour, one pair after another: 85 ms each,
most of it waiting for the disk to say three files were written. Waiting is what several
threads do well, so a few pairs are now in hand at once. Nothing a pair is owed changes:

* each is still its own lock, its own transaction and its own commit;
* the report still reads in the folder's order, whatever order they finished in;
* a cancel is still asked before each pair and stops at that pair;
* a number twice in one folder is still taken once, and the first file is the one taken;
* an exit every pair of a delivery shares is still one row, made once.

And three things nobody read are no longer done for each pair: the stored files hashed, the
whole delivery read through before the first pair, and five questions about sales put for a
number no sale, offer or buyer's message has ever named.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

import pytest
from sqlalchemy import event, func, select

from app.server.config import get_settings
from app.server.domain.states import Availability, ImportItemOutcome, TaskState
from app.server.infra import vault as vault_module
from app.server.infra.db import get_engine, session_scope, utcnow
from app.server.infra.models import Account, Buyer, ImportItem, Proxy, Sale, Task
from app.server.infra.secrets import secret_box
from app.server.infra.vault import Vault
from app.server.services import importing
from app.server.services.importing import Importer

SIDECAR = {
    "app_id": 2040,
    "app_hash": "b18441a1ff607e10a989891a5462e627",
    "sdk": "Windows 11",
    "app_version": "5.0.1",
    "device": "PC 64bit",
    "twoFA": "",
}

#: How long a test waits for a second pair to be in hand before it says none came.
SOON = 10


@pytest.fixture(autouse=True)
def _an_open_vault():
    from app.server.schema import ensure_schema

    ensure_schema()
    secret_box.unlock(b"12345678901234567890123456789012")
    yield
    secret_box.lock()


def forge_pair(folder: Path, phone: str, *, auth: int = 0, **sidecar) -> None:
    """A session file the importer can read, and the sidecar beside it."""
    folder.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(folder / f"{phone}.session")
    con.execute(
        "CREATE TABLE sessions (dc_id INTEGER, server_address TEXT, port INTEGER, "
        "auth_key BLOB, takeout_id INTEGER)"
    )
    con.execute("CREATE TABLE version (version INTEGER)")
    con.execute("INSERT INTO version VALUES (7)")
    key = bytes((index + auth) % 256 for index in range(256))
    con.execute("INSERT INTO sessions VALUES (2, '149.154.167.51', 443, ?, NULL)", (key,))
    con.commit()
    con.close()
    (folder / f"{phone}.json").write_text(json.dumps({"phone": phone, **SIDECAR, **sidecar}))


def a_delivery(tmp_path: Path, count: int, **sidecar) -> tuple[Path, list[str]]:
    folder = tmp_path / "delivery"
    phones = [f"1999888{index:04d}" for index in range(count)]
    for index, phone in enumerate(phones):
        forge_pair(folder, phone, auth=index, **sidecar)
    return folder, phones


def test_two_pairs_are_in_hand_at_once(tmp_path, monkeypatch):
    """Each pair's copy waits for another pair to be copying too. One at a time, none comes."""
    folder, phones = a_delivery(tmp_path, 8)
    together = threading.Barrier(2, timeout=SOON)
    real = Vault.store_pair

    def store_pair(self, phone, **files):
        together.wait()
        return real(self, phone, **files)

    monkeypatch.setattr(Vault, "store_pair", store_pair)

    report = Importer().run(folder)

    assert report.imported == len(phones)
    assert report.quarantined == 0 and report.failed == 0


def test_the_report_reads_in_the_folders_order_whatever_finished_first(tmp_path, monkeypatch):
    folder, phones = a_delivery(tmp_path, 12)
    real = Vault.store_pair
    first = phones[0]
    others_done = threading.Event()
    stored: list[str] = []

    def store_pair(self, phone, **files):
        if phone == first:
            others_done.wait(SOON)  # the first pair of the folder is the last to be stored
        result = real(self, phone, **files)
        stored.append(phone)
        if len(stored) >= 3:
            others_done.set()
        return result

    monkeypatch.setattr(Vault, "store_pair", store_pair)
    seen: list[int] = []

    report = Importer().run(folder, progress=lambda r: seen.append(r.found))

    assert stored[0] != first, "the premise: the pairs did not finish in the folder's order"
    assert [item.phone for item in report.items] == phones
    assert seen == sorted(seen) and seen[-1] == len(phones)  # counted up, never back
    assert report.imported == len(phones) and report.reconciles
    with session_scope() as session:
        assert session.scalar(select(func.count(Account.id))) == len(phones)
        assert session.scalar(select(func.count(ImportItem.id))) == len(phones)


def test_an_exit_the_whole_delivery_shares_is_made_once(tmp_path):
    """Found, or made: asked by two pairs at once, both found nothing and both made it."""
    folder, phones = a_delivery(tmp_path, 16, proxy=[2, "127.0.0.1", 1080, True, "user", "pass"])

    report = Importer().run(folder)

    assert (report.imported, report.quarantined, report.failed) == (len(phones), 0, 0)
    with session_scope() as session:
        (exit_id,) = session.scalars(select(Proxy.id)).all()
        assert set(session.scalars(select(Account.proxy_id))) == {exit_id}


def test_a_number_twice_in_a_folder_is_taken_once_and_the_first_file_is_the_one(tmp_path):
    root = tmp_path / "delivery"
    for index in range(6):
        forge_pair(root / "a", f"1999777{index:04d}", auth=index)
        forge_pair(root / "b", f"1999777{index:04d}", auth=100 + index)  # the same numbers again

    report = Importer().run(root)

    assert (report.imported, report.duplicates_skipped) == (6, 6)
    outcomes = [item.outcome for item in report.items]
    assert outcomes == [ImportItemOutcome.IMPORTED] * 6 + [ImportItemOutcome.DUPLICATE] * 6
    vault = Vault(get_settings())
    for index in range(6):
        phone = f"1999777{index:04d}"
        stored = sqlite3.connect(vault.session_path(phone))
        try:
            (key,) = stored.execute("SELECT auth_key FROM sessions").fetchone()
        finally:
            stored.close()
        assert key[0] == index, "the session kept is folder a's, the first read"


def test_two_files_for_one_number_are_never_in_hand_together(tmp_path, monkeypatch):
    """…and that holds for two files next to each other, which would both be in hand. The
    second waits until the first has been counted: with both in hand, the file kept was
    whichever thread reached the number first. (The test above has its twins six files apart
    with four in hand, and passed with this rule taken out: review, 2026-12-23.)"""
    root = tmp_path / "delivery"
    forge_pair(root / "a", "19997770000", auth=1)
    forge_pair(root / "b", "19997770000", auth=2)  # the same number, and the very next file
    real = Importer._take
    in_hand: list[str] = []
    together: list[int] = []
    guard = threading.Lock()

    def _take(self, import_id, candidate):
        folder = candidate.session.parent.name
        with guard:
            in_hand.append(folder)
            together.append(len(in_hand))
        try:
            if folder == "a":
                time.sleep(0.3)  # the first file is slow to begin, as a cold disk makes it
            return real(self, import_id, candidate)
        finally:
            with guard:
                in_hand.remove(folder)

    monkeypatch.setattr(Importer, "_take", _take)

    report = Importer().run(root)

    assert together == [1, 1]
    outcomes = [item.outcome for item in report.items]
    assert outcomes == [ImportItemOutcome.IMPORTED, ImportItemOutcome.DUPLICATE]
    stored = sqlite3.connect(Vault(get_settings()).session_path("19997770000"))
    try:
        (key,) = stored.execute("SELECT auth_key FROM sessions").fetchone()
    finally:
        stored.close()
    assert key[0] == 1, "the session kept is folder a's, the first read"


def test_a_cancel_stops_at_the_pair_it_was_asked_before(tmp_path, monkeypatch):
    """Pairs in hand are finished; none is started after the answer (the pinned sentence)."""
    folder, phones = a_delivery(tmp_path, 9)
    with session_scope() as session:
        task = Task(kind="import_path", state=TaskState.LEASED, payload={})
        session.add(task)
        session.flush()
        task_id = task.id
    asked: list[int] = []
    original = importing._task_cancelled

    def task_cancelled(tid: int) -> bool:
        asked.append(tid)
        if len(asked) == 5:  # the operator presses Cancel while the fifth pair is next
            with session_scope() as session:
                session.get(Task, tid).state = TaskState.DEAD
        return original(tid)

    monkeypatch.setattr(importing, "_task_cancelled", task_cancelled)

    report = Importer().run(folder, task_id=task_id)

    assert asked == [task_id] * 5
    assert report.cancelled and (report.found, report.imported) == (4, 4)
    assert [item.phone for item in report.items] == phones[:4]
    with session_scope() as session:
        assert sorted(session.scalars(select(Account.phone))) == phones[:4]


def test_a_setting_of_one_takes_the_pairs_one_at_a_time(tmp_path, monkeypatch):
    monkeypatch.setenv("TGSELL_IMPORT_PAIRS_AT_ONCE", "1")
    get_settings.cache_clear()
    folder, phones = a_delivery(tmp_path, 5)
    in_hand = 0
    most = 0
    guard = threading.Lock()
    real = Vault.store_pair

    def store_pair(self, phone, **files):
        nonlocal in_hand, most
        with guard:
            in_hand += 1
            most = max(most, in_hand)
        try:
            return real(self, phone, **files)
        finally:
            with guard:
                in_hand -= 1

    monkeypatch.setattr(Vault, "store_pair", store_pair)

    report = Importer().run(folder)

    assert report.imported == len(phones) and most == 1


# ----------------------------------------------------------------- what nobody read


class Asked:
    """The questions put to the database that name one of these tables."""

    def __init__(self, *tables: str) -> None:
        self.tables = tables
        self.statements: list[str] = []

    def _note(self, _connection, _cursor, statement, _parameters, _context, _many) -> None:
        if statement.lstrip().upper().startswith("SELECT") and any(
            f" {table}" in statement for table in self.tables
        ):
            self.statements.append(statement)

    def __enter__(self) -> Asked:
        event.listen(get_engine(), "before_cursor_execute", self._note)
        return self

    def __exit__(self, *_exc) -> None:
        event.remove(get_engine(), "before_cursor_execute", self._note)


def test_a_number_no_book_names_is_asked_about_once(tmp_path):
    """Seven questions about sales, offers and buyers' messages for every pair — of a fresh
    delivery, forty thousand times seven questions that all say *nothing*."""
    folder, phones = a_delivery(tmp_path, 6)

    with Asked("sales", "offers", "buyer_messages") as asked:
        report = Importer().run(folder)

    assert report.imported == len(phones)
    assert len(asked.statements) <= len(phones), asked.statements[:3]


def test_a_number_a_buyer_has_is_still_set_aside_on_the_way_in(tmp_path):
    """The short question only saves the long ones when its answer is *nothing*."""
    folder, phones = a_delivery(tmp_path, 4)
    sold = phones[2]
    with session_scope() as session:
        lion = Buyer(key="lion", display_name="Lion", bot_handle="@lion_bot", active=True)
        session.add(lion)
        session.flush()
        session.add(
            Sale(buyer_id=lion.id, account_phone=sold, price_cents=90, verified_at=utcnow())
        )

    report = Importer().run(folder)

    assert report.imported == len(phones)
    with session_scope() as session:
        kept = {account.phone: account for account in session.scalars(select(Account))}
        assert kept[sold].availability is Availability.QUARANTINED
        assert "Lion" in (kept[sold].notes or "") and "Handed over before" in kept[sold].notes
        for phone in set(phones) - {sold}:
            assert kept[phone].availability is Availability.UNVERIFIED
            assert not kept[phone].notes
    (said,) = [item.detail for item in report.items if item.phone == sold]
    assert said.startswith("set aside, not dialled")


def test_the_delivery_is_not_read_through_before_its_first_pair(tmp_path, monkeypatch):
    """What a lone session would borrow is worked out when a lone session asks."""
    folder, phones = a_delivery(tmp_path, 5)
    read_through: list[int] = []
    real = importing.delivery_credentials
    monkeypatch.setattr(
        importing,
        "delivery_credentials",
        lambda candidates: read_through.append(len(candidates)) or real(candidates),
    )

    report = Importer().run(folder)

    assert report.imported == len(phones)
    assert read_through == []


def test_a_lone_session_still_borrows_what_its_delivery_agrees_on(tmp_path, monkeypatch):
    folder, phones = a_delivery(tmp_path, 5)
    lone = "19998889999"
    forge_pair(folder, lone, auth=77)
    (folder / f"{lone}.json").unlink()  # the registrator wrote no sidecar for this one
    read_through: list[int] = []
    real = importing.delivery_credentials
    monkeypatch.setattr(
        importing,
        "delivery_credentials",
        lambda candidates: read_through.append(len(candidates)) or real(candidates),
    )

    report = Importer().run(folder)

    assert report.imported == len(phones) + 1
    assert read_through == [len(phones) + 1], "read through once, by the one that needed it"
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == lone))
        assert account is not None and account.api_id == SIDECAR["app_id"]


def test_storing_a_pair_reads_nothing_back(tmp_path, monkeypatch):
    """Both stored files were read again for a hash of each that nothing ever looked at."""
    folder, phones = a_delivery(tmp_path, 1)

    def read_back(path):
        raise AssertionError(f"{path.name} was read back after it was stored")

    monkeypatch.setattr(vault_module, "sha256_file", read_back)

    stored = Vault(get_settings()).store_pair(
        phones[0],
        session_src=folder / f"{phones[0]}.session",
        sidecar_src=folder / f"{phones[0]}.json",
    )

    assert stored.session_path.is_file() and stored.sidecar_path.is_file() and stored.created
