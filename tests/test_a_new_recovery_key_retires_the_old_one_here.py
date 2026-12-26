"""A new recovery key retires the old one on this PC: its backups and its database too (A3).

The review of the installed app's first run, 2026-11-25 (the vault review's A3). The owner's
recovery key was photographed, and the remedy is *Make a new recovery key* (D127). It wrapped
the vault's key under the new one in place of the old — in the vault's row, and nowhere else.

Every backup writes the row as it stands beside its set (``key-<stamp>.json``), seventy-two sets
are kept, and the data key inside is never changed. So every key file from before the new key
still opened with the photographed one, and the data key it gave opened today's database and
every later backup as well: anyone who could read the data folder, with the photo, still had the
vault, for three days of backups at the least. And older versions of the row stayed in the
database file's free space, where they open the same way.

Now the new key is saved, then every key file in the backup folders is brought under it, keeping
each person's copy as it was; a folder that cannot be reached is named in the answer; and the
database file is rebuilt so the row as it stood is not in it. A copy taken off the PC before is
out of reach, and the dialog says so (``recoveryKey.test.mjs``).
"""

from __future__ import annotations

import base64
import contextlib
import itertools
import json
import os
import shutil
import sqlite3
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.server.config import get_settings
from app.server.domain.errors import LockedError
from app.server.infra import secrets as secrets_mod
from app.server.infra.db import reset_engine, session_scope, utcnow
from app.server.infra.models import AuditEvent, SettingRow
from app.server.infra.secrets import SETTINGS_KEY, secret_box
from app.server.main import create_app
from app.server.schema import ensure_schema, keep_a_copy
from app.server.services import app_settings, auth, backup
from app.server.services import center as center_service

HEADERS = {"X-Requested-With": "tg-sell"}
KEY = "/api/v1/auth/vault/recovery-key"
OWNER = "owner@example.test"
PASSWORD = "the-owner-passw0rd"
SQLITE = b"SQLite format 3\x00"


@pytest.fixture(autouse=True)
def _a_fresh_process():
    _restart()
    secrets_mod._machine_pepper.cache_clear()
    yield
    _restart()
    secrets_mod._machine_pepper.cache_clear()


@pytest.fixture
def fake(center_gateway):
    center_gateway.member(OWNER, PASSWORD, display_name="Pat Owner")
    return center_gateway


@pytest.fixture(autouse=True)
def _a_second_a_backup(monkeypatch):
    """Each backup a second after the last, so every set has a stamp of its own."""
    base = utcnow().replace(microsecond=0)
    ticks = itertools.count()
    monkeypatch.setattr(backup, "utcnow", lambda: base + timedelta(seconds=next(ticks)))


def _restart() -> None:
    secret_box.lock()
    auth.reset_for_tests()
    center_service.reset_for_tests()


def _the_owner(fake) -> tuple[TestClient, str]:
    """The first person on this PC, signed in, and the recovery key their sign-in was shown."""
    ensure_schema()
    browser = TestClient(create_app(), base_url="http://127.0.0.1:8765")
    answer = browser.post(
        "/api/v1/auth/login",
        json={"identifier": OWNER, "password": PASSWORD, "code": fake.code(OWNER)},
        headers=HEADERS,
    )
    assert answer.status_code == 200, answer.text
    return browser, answer.json()["recovery_key"]


def _new_key(browser: TestClient) -> dict:
    answer = browser.post(KEY, json={"password": PASSWORD}, headers=HEADERS)
    assert answer.status_code == 200, answer.text
    return answer.json()


def _opens(key_file: Path, secret: str) -> bool:
    """Whether ``secret`` opens a key file, the way a restore asks — the live vault untouched."""
    try:
        backup._box_from(key_file, secret)
    except LockedError:
        return False
    return True


def _restores(report: dict, secret: str, to: Path) -> bytes:
    """The set's database, restored with its own key file and ``secret``."""
    database = Path(report["database"])
    target = to / f"{database.name}.restored"
    backup.restore_file(database, target, key_file=Path(report["key_file"]), passphrase=secret)
    return target.read_bytes()


def test_the_backups_written_before_open_with_the_new_key_and_not_the_old(fake, tmp_path):
    browser, old = _the_owner(fake)
    sets = [backup.run_backup(), backup.run_backup()]

    made = _new_key(browser)

    new = made["recovery_key"]
    assert (made["backups_rewrapped"], made["backups_left"]) == (2, [])
    for report in sets:
        key_file = Path(report["key_file"])
        assert not _opens(key_file, old), key_file.name
        assert _opens(key_file, new), key_file.name
        assert _restores(report, new, tmp_path).startswith(SQLITE)


def test_each_set_still_opens_with_the_owners_password_of_its_day(fake, tmp_path):
    """Only the halves the recovery key wraps are replaced. Each person's copy in a key file is
    left as it was, so a set opens with the password an owner had when it was written."""
    browser, _ = _the_owner(fake)
    report = backup.run_backup()
    people_before = json.loads(Path(report["key_file"]).read_text(encoding="utf-8"))["people"]

    _new_key(browser)

    kept = json.loads(Path(report["key_file"]).read_text(encoding="utf-8"))
    assert kept["people"] == people_before
    assert _restores(report, PASSWORD, tmp_path).startswith(SQLITE)


def test_a_key_file_is_brought_up_to_date_whole_or_not_at_all(fake, monkeypatch):
    """Written as a backup writes one: a file that could not be written keeps what it had, and is
    named, and the key just made is handed over all the same."""
    browser, old = _the_owner(fake)
    report = backup.run_backup()
    key_file = Path(report["key_file"])
    before = key_file.read_bytes()

    def a_full_disk(target, data, proof):
        raise OSError(28, "No space left on device", str(target))

    monkeypatch.setattr(backup, "_write_whole", a_full_disk)
    made = _new_key(browser)

    assert made["recovery_key"]
    assert (made["backups_rewrapped"], made["backups_left"]) == (0, [str(key_file)])
    assert key_file.read_bytes() == before
    assert _opens(key_file, old)
    assert not list(key_file.parent.glob("*.part"))


def test_a_backup_folder_that_cannot_be_reached_is_named_and_left_as_it_was(
    fake, monkeypatch, tmp_path
):
    """A second disk, unplugged: what is on it is out of reach, and the answer says where."""
    elsewhere = tmp_path / "second-disk" / "backups"
    monkeypatch.setenv("TGSELL_BACKUPS_DIR", str(elsewhere))
    get_settings.cache_clear()
    browser, old = _the_owner(fake)
    report = backup.run_backup()
    assert Path(report["key_file"]).parent == elsewhere
    unplugged = tmp_path / "unplugged"
    shutil.move(str(elsewhere), str(unplugged))

    made = _new_key(browser)

    assert (made["backups_rewrapped"], made["backups_left"]) == (0, [str(elsewhere)])
    shutil.move(str(unplugged), str(elsewhere))
    assert _opens(Path(report["key_file"]), old), "left exactly as it was"


def test_the_older_sets_in_the_default_folder_are_found_after_another_was_chosen(
    fake, monkeypatch, tmp_path
):
    """Sets written before a folder was chosen stay where they were written."""
    browser, old = _the_owner(fake)
    before_the_choice = backup.run_backup()
    monkeypatch.setenv("TGSELL_BACKUPS_DIR", str(tmp_path / "chosen"))
    get_settings.cache_clear()
    after_the_choice = backup.run_backup()
    assert Path(after_the_choice["key_file"]).parent == tmp_path / "chosen"

    made = _new_key(browser)

    assert made["backups_rewrapped"] == 2
    for report in (before_the_choice, after_the_choice):
        assert not _opens(Path(report["key_file"]), old)
        assert _opens(Path(report["key_file"]), made["recovery_key"])


def test_a_file_named_like_a_key_file_that_holds_none_is_not_touched(fake):
    """Somebody's own file with a key file's name opens with no key, so the old one is no risk
    in it: it is left exactly as it is, and not counted."""
    browser, _ = _the_owner(fake)
    backup.run_backup()
    stranger = get_settings().backups_dir / "key-20200101-000000.json"
    stranger.write_text("somebody's own notes", encoding="utf-8")

    made = _new_key(browser)

    assert (made["backups_rewrapped"], made["backups_left"]) == (1, [])
    assert stranger.read_text(encoding="utf-8") == "somebody's own notes"


def test_a_backup_made_after_the_new_key_carries_it(fake):
    browser, old = _the_owner(fake)

    new = _new_key(browser)["recovery_key"]
    report = backup.run_backup()

    assert _opens(Path(report["key_file"]), new)
    assert not _opens(Path(report["key_file"]), old)


def test_the_database_file_no_longer_holds_the_rows_old_halves(fake):
    """SQLite leaves a rewritten row in the file's free space, and the vault's row is rewritten at
    every copy a sign-in makes: its old halves were still in ``app.db`` to be read out."""
    browser, _ = _the_owner(fake)
    with session_scope() as session:
        row = session.get(SettingRow, SETTINGS_KEY)
        assert row is not None
        old_halves = [row.value["ciphertext"], row.value["recovery"]["ciphertext"]]
        # One more write of the row, as the next person's copy would make: the version before
        # it is freed, not wiped.
        row.value = {**row.value, "people": {**row.value["people"], "0": None}}
    with session_scope() as session:
        row = session.get(SettingRow, SETTINGS_KEY)
        people = dict(row.value["people"])
        people.pop("0")
        row.value = {**row.value, "people": people}

    _new_key(browser)

    database = get_settings().db_path
    held = b"".join(
        path.read_bytes()
        for path in (database, database.with_name(database.name + "-wal"))
        if path.exists()
    )
    for half in old_halves:
        assert half.encode() not in held
        assert base64.b64decode(half) not in held


def _the_row_in(copy: Path) -> dict:
    with contextlib.closing(sqlite3.connect(copy)) as database:
        (value,) = database.execute(
            "SELECT value FROM settings WHERE key = ?", (SETTINGS_KEY,)
        ).fetchone()
    return json.loads(value)


def test_the_copy_an_update_kept_opens_with_the_new_key_and_not_the_old(fake, tmp_path):
    """An update keeps a copy of the database first (D241), the vault's row in it: wrapped under
    the recovery key of that day, around the data key that never changes. Left as it was, the
    copy kept opening with the photographed key, and the screen said the old key opened nothing
    here. It is brought under the new key, and rebuilt so the old row is not in its free pages."""
    browser, old = _the_owner(fake)
    copy = keep_a_copy("before-the-update")
    assert copy is not None and copy.exists()
    old_halves = [_the_row_in(copy)["ciphertext"], _the_row_in(copy)["recovery"]["ciphertext"]]

    made = _new_key(browser)
    new = made["recovery_key"]

    key_file = tmp_path / "key-from-the-copy.json"
    key_file.write_bytes(backup._key_file_bytes(_the_row_in(copy)))
    assert _opens(key_file, new)
    assert not _opens(key_file, old)
    # Each person's copy of the key is as it was: the owner's password still opens it.
    assert _opens(key_file, PASSWORD)
    held = copy.read_bytes()
    for half in old_halves:
        assert half.encode() not in held
    assert made["backups_left"] == []


def test_the_copy_brought_under_the_new_key_is_as_old_as_it_was(fake):
    """Its age is how long it has left (``schema.COPY_KEPT_FOR``), and rebuilding it under the new
    key makes the file new: a new key must not keep the plain copy of the database longer."""
    browser, _ = _the_owner(fake)
    copy = keep_a_copy("before-the-update")
    assert copy is not None
    ten_days_ago = copy.stat().st_mtime - 10 * 86400
    os.utime(copy, (ten_days_ago, ten_days_ago))

    _new_key(browser)

    with session_scope() as session:
        live = session.get(SettingRow, SETTINGS_KEY)
        assert live is not None
        assert _the_row_in(copy)["recovery"] == live.value["recovery"], "brought under it"
    assert copy.stat().st_mtime == ten_days_ago


def test_a_copy_that_cannot_be_brought_under_the_new_key_is_named(fake):
    """Named with the backup folders not reached, and said apart by the dialog: a copy that cannot
    be read never comes back, and the dialog asks for it to be deleted (``recoveryKey.test.mjs``,
    ``isAnUpdateCopy``; the review of 7e4d52a8)."""
    browser, _ = _the_owner(fake)
    broken = get_settings().data_dir / "app.pre-unreadable.db"
    broken.write_bytes(b"not a database")

    made = _new_key(browser)

    assert made["backups_left"] == [str(broken)]


def test_copies_that_could_not_be_looked_at_are_named_in_the_servers_words(fake, monkeypatch):
    def fails(*_args, **_kwargs):
        raise OSError("the data folder could not be read")

    browser, _ = _the_owner(fake)
    monkeypatch.setattr(auth.schema, "rewrap_the_copies", fails)

    made = _new_key(browser)

    assert made["backups_left"] == ["the copy kept before the last update"]


def test_what_it_did_is_written_down(fake):
    browser, _ = _the_owner(fake)
    backup.run_backup()

    _new_key(browser)

    with session_scope() as session:
        (event,) = session.scalars(
            select(AuditEvent).where(AuditEvent.action == "vault.backup_keys_rewrapped")
        ).all()
    assert event.after == {"rewrapped": 1, "left": []}


# ------------------------------------------------------ another installation's key files are not ours


def _set_the_row_in(copy: Path, key: str, value: str) -> None:
    with contextlib.closing(sqlite3.connect(copy)) as database:
        database.execute("UPDATE settings SET value = ? WHERE key = ?", (value, key))
        database.commit()
        database.execute("VACUUM")


def _unsaved_in(path: Path) -> dict | None:
    with contextlib.closing(sqlite3.connect(path)) as database:
        found = database.execute(
            "SELECT value FROM settings WHERE key = ?", (auth.UNSAVED_KEY,)
        ).fetchone()
    return None if found is None else json.loads(found[0])


def test_the_copys_old_row_is_not_left_in_its_free_pages(fake):
    """Rewritten at another length, SQLite frees the old cell without clearing it: only the
    rebuild takes the old half out of the copy. A row from before it had a recovery half
    (todo.md §186) grows by one, and is this vault's all the same."""
    browser, _ = _the_owner(fake)
    copy = keep_a_copy("older")
    assert copy is not None
    row = _the_row_in(copy)
    row.pop("recovery")
    _set_the_row_in(copy, SETTINGS_KEY, json.dumps(row))
    old = [row["ciphertext"].encode()]
    assert all(half in copy.read_bytes() for half in old)

    _new_key(browser)

    held = copy.read_bytes()
    assert not any(half in held for half in old)


def test_the_copy_asks_about_the_new_key_as_the_database_does(fake):
    """The copy also holds whether its key was said saved. Put back after the new key, it must ask
    about the key that opens it, not one that opens nothing."""
    browser, _ = _the_owner(fake)
    copy = keep_a_copy("asks")
    assert copy is not None

    _new_key(browser)

    assert _unsaved_in(copy) == _unsaved_in(get_settings().db_path)
    assert _unsaved_in(copy) is not None


def test_a_copy_of_another_vault_is_left_byte_for_byte_and_named(fake):
    """A data folder whose database came from elsewhere may hold a copy of another vault's: this
    one's halves would lock it for good, so it is never written over. Nothing here proves it is
    another's rather than this vault's, so it is named, and the dialog says to delete it."""
    from app.server.infra.secrets import create_wrapped_key

    browser, _ = _the_owner(fake)
    copy = keep_a_copy("theirs")
    assert copy is not None
    theirs, _dek = create_wrapped_key("theirs-ABCDE-FGHJK-LMNPQ-RSTUV-WXYZ2")
    _set_the_row_in(copy, SETTINGS_KEY, json.dumps(theirs.to_dict()))
    before = copy.read_bytes()

    made = _new_key(browser)

    assert copy.read_bytes() == before
    assert made["backups_left"] == [str(copy)]


def test_a_copy_that_missed_one_new_key_is_brought_under_the_next(fake, tmp_path):
    """Away (or unreadable) the day of one new key, the copy keeps the halves from before it. At
    the next, its halves are not the ones being retired, but its owners' wraps are this vault's:
    it is brought under the newest key, not passed over in silence."""
    browser, first = _the_owner(fake)
    copy = keep_a_copy("missed-one")
    assert copy is not None
    away = tmp_path / copy.name
    shutil.move(copy, away)
    second = _new_key(browser)["recovery_key"]
    shutil.move(away, copy)

    newest = _new_key(browser)["recovery_key"]

    key_file = tmp_path / "key-from-the-copy.json"
    key_file.write_bytes(backup._key_file_bytes(_the_row_in(copy)))
    assert _opens(key_file, newest)
    assert not _opens(key_file, first)
    assert not _opens(key_file, second)


def test_another_installations_key_file_is_still_named_when_a_copy_is_left(fake):
    browser, _ = _the_owner(fake)
    theirs, _ = _another_installations_set(
        get_settings().backups_dir, "20200101-000000", marked=True
    )
    broken = get_settings().data_dir / "app.pre-unreadable.db"
    broken.write_bytes(b"not a database")

    _new_key(browser)

    with session_scope() as session:
        (event,) = session.scalars(
            select(AuditEvent).where(AuditEvent.action == "vault.backup_keys_rewrapped")
        ).all()
    assert event.after["not_ours"] == [str(theirs)]
    assert event.after["left"] == [str(broken)]


def _another_installations_set(directory: Path, stamp: str, *, marked: bool) -> tuple[Path, Path]:
    """A key file and its set, written by another installation under a data key of its own: a
    backup folder on a disk two PCs share, or the old PC's folder a new one was pointed at."""
    from app.server.infra.secrets import SecretBox, create_wrapped_key

    wrapped, dek = create_wrapped_key("theirs-ABCDE-FGHJK-LMNPQ-RSTUV-WXYZ2")
    box = SecretBox()
    box.unlock(dek)
    written = wrapped.to_dict()
    if marked:
        blob = box.encrypt(backup._KEY_CHECK_TEXT, table="backup", column="key-check")
        written[backup.KEY_CHECK] = base64.b64encode(blob).decode("ascii")
    directory.mkdir(parents=True, exist_ok=True)
    key_file = directory / f"key-{stamp}.json"
    key_file.write_bytes(backup._key_file_bytes(written))
    database = directory / f"app-{stamp}.db{backup.SUFFIX}"
    database.write_bytes(
        box.encrypt(SQLITE + b"theirs", table="backup", column="database", row=database.name)
    )
    return key_file, database


@pytest.mark.parametrize("marked", [False, True], ids=["older, proved by its set", "marked"])
def test_another_installations_key_file_is_left_byte_for_byte(fake, marked):
    """Given this installation's halves, it would no longer open with its own recovery key, only
    with an owner's password of its day: the recovery-key path of backups this app cannot open
    or check, destroyed in silence."""
    browser, _ = _the_owner(fake)
    ours = backup.run_backup()
    theirs, _ = _another_installations_set(
        get_settings().backups_dir, "20200101-000000", marked=marked
    )
    before = theirs.read_bytes()

    made = _new_key(browser)

    assert theirs.read_bytes() == before, "another installation's key file was rewritten"
    assert (made["backups_rewrapped"], made["backups_left"]) == (1, [])
    assert _opens(Path(ours["key_file"]), made["recovery_key"])
    with session_scope() as session:
        (event,) = session.scalars(
            select(AuditEvent).where(AuditEvent.action == "vault.backup_keys_rewrapped")
        ).all()
    assert event.after["not_ours"] == [str(theirs)]


def test_one_of_ours_from_before_the_mark_is_proved_by_its_set_and_marked(fake):
    browser, old = _the_owner(fake)
    report = backup.run_backup()
    key_file = Path(report["key_file"])
    unmarked = json.loads(key_file.read_text(encoding="utf-8"))
    unmarked.pop(backup.KEY_CHECK)
    key_file.write_bytes(backup._key_file_bytes(unmarked))

    made = _new_key(browser)

    assert made["backups_rewrapped"] == 1
    assert not _opens(key_file, old) and _opens(key_file, made["recovery_key"])
    assert backup.KEY_CHECK in json.loads(key_file.read_text(encoding="utf-8"))


def test_a_key_file_nothing_proves_is_left_and_named(fake):
    """No mark and no set beside it: it may be ours and open with the old key, so it is named;
    it may be another's, so it is not rewritten."""
    browser, old = _the_owner(fake)
    report = backup.run_backup()
    key_file = Path(report["key_file"])
    unmarked = json.loads(key_file.read_text(encoding="utf-8"))
    unmarked.pop(backup.KEY_CHECK)
    key_file.write_bytes(backup._key_file_bytes(unmarked))
    for member in (report["database"], report["vault_archive"]):
        Path(member).unlink()

    made = _new_key(browser)

    assert (made["backups_rewrapped"], made["backups_left"]) == (0, [str(key_file)])
    assert _opens(key_file, old)


# ------------------------------------------------- a backup folder chosen before, and replaced


def _choose(folder: Path) -> None:
    from app.server.services import app_settings

    with session_scope() as session:
        app_settings.set_value(session, "backups_dir", str(folder), actor="owner")
    app_settings.reset_cache()


def test_the_sets_in_a_folder_chosen_and_then_replaced_are_brought_under_the_new_key(
    fake, tmp_path
):
    """E:\\Backups was the choice, now F:\\Backups is: E:\\Backups still held its sets on this
    PC, opening with the photographed key, while the dialog said the old key opened none here."""
    browser, old = _the_owner(fake)
    _choose(tmp_path / "E" / "Backups")
    first = backup.run_backup()
    _choose(tmp_path / "F" / "Backups")
    second = backup.run_backup()

    made = _new_key(browser)

    assert (made["backups_rewrapped"], made["backups_left"]) == (2, [])
    for report in (first, second):
        assert not _opens(Path(report["key_file"]), old)
        assert _opens(Path(report["key_file"]), made["recovery_key"])


def test_a_folder_chosen_before_the_record_was_kept_is_found_by_the_settings_audit(fake, tmp_path):
    browser, old = _the_owner(fake)
    _choose(tmp_path / "E" / "Backups")
    first = backup.run_backup()
    _choose(tmp_path / "F" / "Backups")
    with session_scope() as session:
        session.delete(session.get(SettingRow, backup.FOLDERS_WRITTEN))

    made = _new_key(browser)

    assert made["backups_rewrapped"] == 1
    assert not _opens(Path(first["key_file"]), old)


def test_a_folder_chosen_before_on_a_disk_that_is_not_there_is_named(fake, tmp_path):
    browser, old = _the_owner(fake)
    _choose(tmp_path / "E" / "Backups")
    first = backup.run_backup()
    _choose(tmp_path / "F" / "Backups")
    shutil.move(str(tmp_path / "E"), str(tmp_path / "unplugged"))

    made = _new_key(browser)

    assert made["backups_left"] == [str(tmp_path / "E" / "Backups")]
    shutil.move(str(tmp_path / "unplugged"), str(tmp_path / "E"))
    assert _opens(Path(first["key_file"]), old), "left exactly as it was"


def test_a_folder_chosen_before_and_deleted_from_a_disk_that_is_there_is_not_named(fake, tmp_path):
    """Nothing is left in it to open: naming it would ask for a new key again, for ever."""
    browser, _ = _the_owner(fake)
    _choose(tmp_path / "E" / "Backups")
    backup.run_backup()
    _choose(tmp_path / "F" / "Backups")
    shutil.rmtree(tmp_path / "E" / "Backups")

    made = _new_key(browser)

    assert made["backups_left"] == []


# ------------------------------------------- the data folder renamed, the backups with it (D253)


def _the_installed_app_in(folder: Path, monkeypatch) -> None:
    """This process as the installed app's server, started by its window with its data in
    ``folder`` (``desktop/main.cjs``, ``startBackend``), and nothing kept from a start before."""
    monkeypatch.setenv("TGSELL_DATA_DIR", str(folder / "data"))
    monkeypatch.setenv("TGSELL_WINDOW_SHELL", "electron")
    monkeypatch.setenv("TGSELL_WORKER_ENABLED", "false")
    get_settings.cache_clear()
    reset_engine()
    app_settings.reset_cache()
    _restart()


def _a_pc_whose_data_folder_was_renamed(fake, tmp_path, monkeypatch) -> dict:
    """A PC that made backups under the folder's old name, and then started a copy that knows
    the new one: the owner's first recovery key, the sets it wrote, and the two folders."""
    local = tmp_path / "Local"
    before, now = local / "TG Sell Automations", local / "Saba Center"
    _the_installed_app_in(before, monkeypatch)
    browser, old = _the_owner(fake)
    in_the_default = backup.run_backup()
    # A folder beside ``data``, chosen and then left for another: only the records name it.
    _choose(before / "backups")
    beside_the_data = backup.run_backup()
    _choose(tmp_path / "second-disk" / "Backups")
    on_the_other_disk = backup.run_backup()
    assert Path(in_the_default["key_file"]).parent == before / "data" / "backups"
    assert Path(beside_the_data["key_file"]).parent == before / "backups"
    browser.close()

    # The first start of a copy that knows the new name: its window renames the folder, whole,
    # and starts its server in it (``desktop/datafolder.cjs``).
    _restart()
    reset_engine()
    before.rename(now)
    _the_installed_app_in(now, monkeypatch)
    return {
        "old": old,
        "before": before,
        "now": now,
        "key_files": [
            now / "data" / "backups" / Path(in_the_default["key_file"]).name,
            now / "backups" / Path(beside_the_data["key_file"]).name,
            Path(on_the_other_disk["key_file"]),
        ],
    }


def _a_new_key_after_the_start(fake) -> dict:
    """The app started for real, the start's follow with it, the owner signed in again with the
    password they had, and a new recovery key made."""
    with TestClient(create_app(), base_url="http://127.0.0.1:8765") as browser:
        again = browser.post(
            "/api/v1/auth/login",
            json={"identifier": OWNER, "password": PASSWORD, "code": fake.code(OWNER)},
            headers=HEADERS,
        )
        assert again.status_code == 200, again.text
        return _new_key(browser)


def test_after_the_data_folder_was_renamed_the_backups_are_found_where_it_took_them(
    fake, tmp_path, monkeypatch
):
    """0.2.4 moves the installed app's data folder to its new name, whole, the backups in it
    (D251). The record of where sets were written, and the audit of the folders chosen, still
    named the old folder. It is not there, and neither is the folder above it, which is how a
    second disk unplugged looks: so a new key said the old one still opened backups in a folder
    that will never come back, and to make a new key again once it had. The sets are where the
    folder took them, and are brought under the new key there."""
    pc = _a_pc_whose_data_folder_was_renamed(fake, tmp_path, monkeypatch)

    made = _a_new_key_after_the_start(fake)

    assert made["backups_left"] == [], "no folder is named that the move took away"
    assert made["backups_rewrapped"] == 3
    for key_file in pc["key_files"]:
        assert not _opens(key_file, pc["old"]), key_file
        assert _opens(key_file, made["recovery_key"]), key_file
    assert not pc["before"].exists(), "and nothing made the old-named folder again"


def test_sets_put_back_under_the_old_name_are_still_brought_under_the_new_key(
    fake, tmp_path, monkeypatch
):
    """Both folders there: a person copied the backups back to where they had been. They wrap
    this installation's key as the others do, and a new key reaches them, as it did while the
    record was read as it was written."""
    pc = _a_pc_whose_data_folder_was_renamed(fake, tmp_path, monkeypatch)
    put_back = pc["before"] / "data" / "backups"
    shutil.copytree(pc["now"] / "data" / "backups", put_back)
    (copy,) = put_back.glob("key-*.json")
    assert _opens(copy, pc["old"])

    made = _a_new_key_after_the_start(fake)

    assert made["backups_left"] == []
    assert made["backups_rewrapped"] == 4
    assert not _opens(copy, pc["old"])
    assert _opens(copy, made["recovery_key"])


def test_the_new_key_is_shown_whatever_fails_after_it_was_saved(fake, monkeypatch):
    """It is in the row and in every key file by then, and this answer is the only place it is
    ever shown: a *database is locked* on the audit row after it was a 500, and the key was gone."""
    browser, old = _the_owner(fake)
    report = backup.run_backup()
    record = auth.audit.record

    def locked(session, *, action, **more):
        if action == "vault.backup_keys_rewrapped":
            raise RuntimeError("database is locked")
        return record(session, action=action, **more)

    monkeypatch.setattr(auth.audit, "record", locked)

    made = _new_key(browser)

    assert made["backups_rewrapped"] == 1
    assert _opens(Path(report["key_file"]), made["recovery_key"])
    assert not _opens(Path(report["key_file"]), old)


def test_a_database_file_that_could_not_be_rebuilt_is_said(fake, monkeypatch):
    """Rebuilding waits two seconds for a writer and then leaves it. The dialog said the old key
    opens nothing here, and the log alone knew that the old row was still in the file."""
    browser, _ = _the_owner(fake)
    assert _new_key(browser)["old_row_wiped"] is True

    def busy():
        raise RuntimeError("database is locked")

    monkeypatch.setattr(auth, "get_engine", busy)
    assert _new_key(browser)["old_row_wiped"] is False


def test_a_long_read_that_keeps_the_old_pages_is_said_too(fake):
    """The file is rebuilt in the write-ahead log and copied into place after. A read that began
    before holds that copy up, so the old row was still in ``app.db``, and the answer said that it
    was gone (the security audit of 2026-12-26)."""
    browser, _ = _the_owner(fake)
    database = Path(get_settings().db_path)
    with session_scope() as session:
        old_half = session.get(SettingRow, SETTINGS_KEY).value["recovery"]["ciphertext"].encode()
    with contextlib.closing(sqlite3.connect(database)) as plain:
        plain.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
    assert old_half in database.read_bytes(), "or there is nothing to leave behind"

    with contextlib.closing(sqlite3.connect(database, isolation_level=None)) as reader:
        reader.execute("BEGIN")
        reader.execute("SELECT count(*) FROM settings").fetchone()
        made = _new_key(browser)
        still_there = old_half in database.read_bytes()
        reader.execute("ROLLBACK")
    assert still_there and made["old_row_wiped"] is False

    assert _new_key(browser)["old_row_wiped"] is True
    assert old_half not in database.read_bytes()


def test_a_copy_that_a_stopped_start_left_half_done_is_brought_under_the_new_key_too(
    fake, tmp_path
):
    """The earlier copy is moved aside under a ``.part`` name while a new one takes its place. A
    start stopped in between leaves a whole database under that name, and a new key passed it
    over without a word (the security audit of 2026-12-26)."""
    browser, old = _the_owner(fake)
    copy = keep_a_copy("e0")
    assert copy is not None
    aside = copy.with_name("app.pre-e0.before.db.part")
    os.replace(copy, aside)

    made = _new_key(browser)

    key_file = tmp_path / "key-from-the-copy.json"
    key_file.write_bytes(backup._key_file_bytes(_the_row_in(aside)))
    assert _opens(key_file, made["recovery_key"]) and not _opens(key_file, old)
    assert made["backups_left"] == []


def test_a_half_written_copy_is_named(fake):
    browser, _ = _the_owner(fake)
    half = get_settings().data_dir / "app.pre-e0.db.part"
    half.write_bytes(b"not a database yet")
    assert _new_key(browser)["backups_left"] == [str(half)]


def test_a_copy_that_was_changed_and_then_failed_is_as_old_as_it_was(fake, monkeypatch):
    """Its row is written before the file is rebuilt: a rebuild that failed left it changed, and
    new, so the plain copy of the database stayed two weeks more."""
    browser, _ = _the_owner(fake)
    copy = keep_a_copy("before-the-update")
    assert copy is not None
    ten_days_ago = copy.stat().st_mtime - 10 * 86400
    os.utime(copy, (ten_days_ago, ten_days_ago))
    connect = sqlite3.connect

    class Refusing(sqlite3.Connection):
        def execute(self, sql, *args):
            if sql == "VACUUM":
                raise sqlite3.OperationalError("database or disk is full")
            return super().execute(sql, *args)

    def connecting(path, *args, **more):
        if Path(path) == copy:
            more["factory"] = Refusing
        return connect(path, *args, **more)

    monkeypatch.setattr(sqlite3, "connect", connecting)

    assert str(copy) in _new_key(browser)["backups_left"]
    assert copy.stat().st_mtime == ten_days_ago
