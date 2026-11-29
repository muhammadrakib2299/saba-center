"""Two imports that both hold a number: one takes it, the other finds it held.

Found by the 2026-11-11 review (`docs/REVIEW-2026-11-11.md`, **I8**). With the *Imports*
lane set wider than one, two folders can be taken delivery of at once, and a number that is
in both is processed by both. Each asks *do we already hold this?* before the other has
answered, each copies its pair into the same vault folder, and one of them stumbles — on the
phone's uniqueness when it writes its row, or sooner, on the other's half-written credential
file (which is what these tests meet). The clean-up for that is *undo the copy* — and the
copy is the other import's: the session, the sidecar and the credential of an account that
imported perfectly well, deleted from under its row.

So one number is one import's at a time. The second waits, asks the question when there is
an answer to it, and files the pair as *already held* — the outcome a folder imported again
has always had (**B1**).
"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

import pytest
from sqlalchemy import select

from app.server.domain.states import ImportItemOutcome
from app.server.infra.db import session_scope
from app.server.infra.models import Account, ImportItem, QuarantineItem
from app.server.infra.secrets import secret_box
from app.server.infra.vault import Vault
from app.server.schema import ensure_schema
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
IN_BOTH = "19998887770"
ONLY_IN_THE_FIRST, ONLY_IN_THE_SECOND = "19998887771", "19998887772"

#: How long the first import is held between its copy and its row, for the second to catch up.
#: With the fix the second cannot, and the first goes on after this.
A_MOMENT = 1.0


def _forge_pair(folder: Path, phone: str) -> None:
    path = folder / f"{phone}.session"
    con = sqlite3.connect(path)
    con.execute(
        "CREATE TABLE sessions (dc_id INTEGER, server_address TEXT, port INTEGER, "
        "auth_key BLOB, takeout_id INTEGER)"
    )
    con.execute("CREATE TABLE version (version INTEGER)")
    con.execute("INSERT INTO version VALUES (7)")
    con.execute(
        "INSERT INTO sessions VALUES (2, '149.154.167.51', 443, ?, NULL)", (bytes(range(256)),)
    )
    con.commit()
    con.close()
    (folder / f"{phone}.json").write_text(json.dumps({"phone": phone, **SIDECAR}))


@pytest.fixture
def folders(tmp_path):
    ensure_schema()
    secret_box.unlock(b"12345678901234567890123456789012")
    first, second = tmp_path / "first", tmp_path / "second"
    for folder, own in ((first, ONLY_IN_THE_FIRST), (second, ONLY_IN_THE_SECOND)):
        folder.mkdir()
        _forge_pair(folder, IN_BOTH)
        _forge_pair(folder, own)
    yield first, second
    secret_box.lock()


def _both_at_once(first: Path, second: Path, monkeypatch) -> dict[str, object]:
    """Run the two imports so that they meet on the number that is in both.

    The meeting is arranged, not hoped for: the first import is held between copying the pair
    and writing its row until the second has copied the same pair — which is the order the
    review describes, and the only window there is.
    """
    first_has_copied, second_has_copied = threading.Event(), threading.Event()
    names = {}
    the_copy = Vault.store_pair

    def copy(self, phone, **paths):
        stored = the_copy(self, phone, **paths)
        if phone == IN_BOTH:
            if names.get(threading.get_ident()) == "first":
                first_has_copied.set()
                second_has_copied.wait(A_MOMENT)
            else:
                second_has_copied.set()
        return stored

    monkeypatch.setattr(Vault, "store_pair", copy)
    outcome: dict[str, object] = {}

    def run(name: str, folder: Path) -> None:
        names[threading.get_ident()] = name
        try:
            if name == "second":
                # Not before the first is inside the window.
                first_has_copied.wait(10)
            outcome[name] = Importer().run(folder, verify_after=False, check_proxies=False)
        except BaseException as exc:  # a test must see it, not lose it with the thread
            outcome[name] = exc

    threads = [
        threading.Thread(target=run, args=("first", first), daemon=True),
        threading.Thread(target=run, args=("second", second), daemon=True),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
        assert not thread.is_alive(), "an import did not finish"
    for name, result in outcome.items():
        assert not isinstance(result, BaseException), f"the {name} import failed: {result!r}"
    return outcome


def _items(phone: str) -> list[tuple[ImportItemOutcome, str]]:
    with session_scope() as session:
        return [
            (item.outcome, item.detail or "")
            for item in session.scalars(
                select(ImportItem).where(ImportItem.phone == phone).order_by(ImportItem.id)
            )
        ]


def test_the_account_still_has_its_files(folders, monkeypatch):
    """The row one import wrote points at a folder; the other must not have emptied it."""
    _both_at_once(*folders, monkeypatch)

    vault = Vault()
    with session_scope() as session:
        account = session.scalar(select(Account).where(Account.phone == IN_BOTH))
        assert account is not None, "neither import took the number"
        folder = Path(account.vault_path)
    assert folder.is_dir(), "the account's vault folder is gone"
    assert vault.session_path(IN_BOTH).is_file(), "its session is gone"
    assert vault.sidecar_path(IN_BOTH).is_file(), "its sidecar is gone"
    assert vault.credential_path(IN_BOTH).is_file(), "its credential is gone"


def test_one_import_takes_it_and_the_other_finds_it_held(folders, monkeypatch):
    _both_at_once(*folders, monkeypatch)

    outcomes = sorted(outcome.value for outcome, _detail in _items(IN_BOTH))

    assert outcomes == sorted(
        [ImportItemOutcome.IMPORTED.value, ImportItemOutcome.DUPLICATE.value]
    ), _items(IN_BOTH)


def test_nothing_is_filed_as_broken(folders, monkeypatch):
    """Not `unexpected failure: …` on a pair that is in stock, whichever way it stumbled."""
    reports = _both_at_once(*folders, monkeypatch)

    assert [detail for _outcome, detail in _items(IN_BOTH) if "unexpected" in detail] == []
    assert [report.failed for report in reports.values()] == [0, 0]
    with session_scope() as session:
        assert session.scalars(select(QuarantineItem)).all() == []


def test_each_import_still_takes_what_only_it_holds(folders, monkeypatch):
    _both_at_once(*folders, monkeypatch)

    for phone in (ONLY_IN_THE_FIRST, ONLY_IN_THE_SECOND):
        assert [outcome for outcome, _detail in _items(phone)] == [ImportItemOutcome.IMPORTED]
        assert Vault().session_path(phone).is_file()
    assert importing._taking == {}, "a number is still held after both imports ended"


def test_a_pair_that_fails_lets_its_number_go(folders, monkeypatch):
    """Or the next import of that number would wait for ever."""
    first, _second = folders

    def refuse(self, *args, **kwargs):
        raise RuntimeError("the row could not be written")

    monkeypatch.setattr(Importer, "_create_account", refuse)
    Importer().run(first, verify_after=False, check_proxies=False)

    assert importing._taking == {}
    with importing.one_import_at_a_time(IN_BOTH):
        pass  # not held: this would never return if it were


def test_a_failed_copy_undoes_only_what_it_made(folders, monkeypatch):
    """The undo itself, without the race: a pair whose row cannot be written, for a number
    whose vault folder was already there, leaves that folder as it found it."""
    first, _second = folders
    vault = Vault()
    already = vault.account_dir(IN_BOTH)
    already.mkdir(parents=True)
    (already / "somebody-elses.txt").write_text("not this import's to remove")

    def refuse(self, *args, **kwargs):
        raise RuntimeError("the row could not be written")

    monkeypatch.setattr(Importer, "_create_account", refuse)
    Importer().run(first, verify_after=False, check_proxies=False)

    assert (already / "somebody-elses.txt").is_file(), "the undo removed a folder it did not make"
    # …and one it did make is still undone, as it always was.
    assert not vault.account_dir(ONLY_IN_THE_FIRST).exists()
