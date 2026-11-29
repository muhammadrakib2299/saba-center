"""A backup that cannot be opened after the failure it exists for is decoration (**W1**).

Both artefacts are encrypted with the vault's data key. The only stored copy of that key was
the wrapped key in a settings row **inside `app.db`** — so the backup of the database was
locked with a key that lived only in the database. The disk dies, `app.db` goes with it, and
every `.enc` file ever written, copied off the machine or not, is a brick. `tgsell backup
--restore` made it worse by unlocking from the live database: on an empty data folder it
asked for a new passphrase, minted a **new** key, and opened nothing.

What is proved here, each a separate failure of the same promise:

* the wrapped key is written **beside** each set, where losing the database cannot take it;
* a key minted before the passphrase-only *recovery* wrap existed gains one when the vault is
  opened — a key file that only this machine's keyring can open is the same brick;
* a restore reads the key **from the file**: nothing is read from `app.db`, no database is
  created, and no key is ever minted by a command that was asked to open one;
* every file is written under a temporary name, **read back and opened again**, and only
  then given the name a restore trusts — so a power cut, a full disk or a short write leaves
  nothing that looks like a backup and is not;
* the plaintext copies stay on the app's own disk and are overwritten whole;
* the folder can be a second disk, and a disk that is not there stops a backup, not the app.

And the ones nobody could see: the bell says when the newest backup is old, when there has
is none, when the folder is not there, and when the disk has no room for the next.
"""

from __future__ import annotations

import errno
import itertools
import json
import logging
import os
import re
import shutil
import tempfile
import zipfile
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.server.config import get_settings
from app.server.domain.errors import BackupError, LockedError, VaultError
from app.server.infra import secrets as secrets_mod
from app.server.infra.db import reset_engine, session_scope, utcnow
from app.server.infra.models import SettingRow
from app.server.infra.secrets import SETTINGS_KEY, WrappedKey, secret_box
from app.server.schema import ensure_schema
from app.server.services import auth, backup, notifications

PASSPHRASE = "a-vault-key-for-the-test"
SQLITE = b"SQLite format 3\x00"
A_SESSION = b"the bytes of one account's session file"


@pytest.fixture(autouse=True)
def _logging_is_left_as_it_was():
    """`cli.main` points the root logger at this test's captured output, which pytest closes."""
    yield
    logging.basicConfig(handlers=[logging.NullHandler()], force=True)


def _vault(passphrase: str = PASSPHRASE) -> None:
    """A schema and an open vault — what every backup needs before it can be taken."""
    ensure_schema()
    with session_scope() as session:
        auth.setup(session, passphrase)


def _wrapped_row() -> dict:
    with session_scope() as session:
        row = session.get(SettingRow, SETTINGS_KEY)
        assert row is not None
        return dict(row.value)


def _forget_the_recovery_wrap() -> None:
    """The key as every installation minted it before the recovery wrap existed (§186)."""
    with session_scope() as session:
        row = session.get(SettingRow, SETTINGS_KEY)
        assert row is not None
        row.value = {k: v for k, v in dict(row.value).items() if k != "recovery"}
    assert "recovery" not in _wrapped_row()


def _another_machine(monkeypatch) -> None:
    """A keyring this installation's pepper was never written to: the replacement PC."""
    monkeypatch.setattr(secrets_mod, "_machine_pepper", lambda: b"a-different-machines-pepper")


def _carry_off(report: dict, to: Path) -> dict[str, Path]:
    """Copy one set off the machine, the way an operator copies a folder to a USB stick."""
    to.mkdir(parents=True, exist_ok=True)
    carried = {}
    for part in ("database", "vault_archive", "key_file"):
        source = Path(report[part])
        carried[part] = Path(shutil.copy2(source, to / source.name))
    return carried


def _lose_the_machine(monkeypatch) -> None:
    """The disk is gone: no database, no vault, no keyring — and a process that just started.

    The engine is closed before the folder goes: Windows will not delete a database that is
    open, and a test that only passes on Linux is a red gate on the operator's desk.
    """
    secret_box.lock()
    auth.reset_for_tests()
    reset_engine()
    shutil.rmtree(get_settings().data_dir)
    _another_machine(monkeypatch)


def _lose_the_vault_only(monkeypatch) -> None:
    """The process restarted on another machine, with the backup folder still in reach."""
    secret_box.lock()
    auth.reset_for_tests()
    _another_machine(monkeypatch)


def _stamp_of(path: str | Path) -> str:
    return Path(path).name.split("-", 1)[1].split(".")[0]


def _in_folder(pattern: str) -> list[str]:
    return sorted(p.name for p in get_settings().backups_dir.glob(pattern))


def _ticking_clock(monkeypatch) -> None:
    """Each backup a second after the last, so every set has a stamp of its own."""
    base = utcnow().replace(microsecond=0)
    ticks = itertools.count()
    monkeypatch.setattr(backup, "utcnow", lambda: base + timedelta(seconds=next(ticks)))


def _never_asked(*_args, **_kwargs):
    raise AssertionError("a command that was asked to open a backup asked for a *new* vault key")


# --------------------------------------------------------------- the key beside the backup


def test_the_wrapped_key_is_written_beside_each_backup_set() -> None:
    _vault()
    report = backup.run_backup()
    assert report["skipped"] is False

    key_file = get_settings().backups_dir / f"key-{_stamp_of(report['database'])}.json"
    assert key_file.is_file(), "the key that opens the set is not beside it"
    written = json.loads(key_file.read_text(encoding="utf-8"))
    # The stored key, and this installation's mark, which only the data key it wraps opens: what
    # a new recovery key reads to tell this installation's key files from another's.
    assert written.pop(backup.KEY_CHECK)
    assert written == _wrapped_row()
    assert report["key_file"] == str(key_file)


def test_the_key_file_holds_no_usable_key_without_the_passphrase() -> None:
    """It is the *wrapped* key — what `app.db` on the same disk already held."""
    _vault()
    report = backup.run_backup()
    text = Path(report["key_file"]).read_text(encoding="utf-8")
    written = json.loads(text)

    assert set(written) >= {"kdf", "salt", "nonce", "ciphertext", "recovery"}
    assert PASSPHRASE not in text
    with pytest.raises(LockedError):
        secrets_mod.unwrap_key(WrappedKey.from_dict(written), "not the passphrase")


def test_an_old_key_gains_its_recovery_wrap_when_the_vault_is_opened(monkeypatch) -> None:
    """A key minted before the recovery wrap existed opens at home and nowhere else.

    The passphrase is in hand exactly once — at the moment the vault is opened — so that is
    where the missing half is written.
    """
    _vault()
    _forget_the_recovery_wrap()
    secret_box.lock()
    auth.reset_for_tests()

    with session_scope() as session:
        auth.unlock(session, PASSPHRASE)
    healed = _wrapped_row()
    assert "recovery" in healed, "the key still opens on this machine alone"

    # And it is a wrap that opens, with the passphrase and nothing of this machine's.
    _another_machine(monkeypatch)
    assert secrets_mod.unwrap_key(WrappedKey.from_dict(healed), PASSPHRASE)


def test_a_recovery_wrap_that_does_not_open_is_not_stored(monkeypatch) -> None:
    """It would be found out on the replacement PC — the one place it cannot be mended from.

    And it never stands between the operator and the vault: the unlock goes through.
    """
    _vault()
    _forget_the_recovery_wrap()
    secret_box.lock()
    auth.reset_for_tests()
    real = secrets_mod._wrap
    monkeypatch.setattr(
        secrets_mod,
        "_wrap",
        lambda _dek, passphrase, *, pepper: real(b"k" * 32, passphrase, pepper=pepper),
    )

    with session_scope() as session:
        auth.unlock(session, PASSPHRASE)

    assert secret_box.unlocked is True
    assert "recovery" not in _wrapped_row(), "a wrap of some other key was stored as this one's"


def test_the_development_unlock_heals_an_old_key_too(monkeypatch) -> None:
    _vault()
    _forget_the_recovery_wrap()
    secret_box.lock()
    monkeypatch.setenv("TGSELL_PASSPHRASE", PASSPHRASE)
    get_settings.cache_clear()

    with session_scope() as session:
        assert auth.autounlock_from_settings(session) is True
    assert "recovery" in _wrapped_row()


def test_a_key_that_already_opens_elsewhere_is_left_as_it_is() -> None:
    """Opening the vault is not a reason to rewrite its key."""
    _vault()
    before = _wrapped_row()
    secret_box.lock()
    auth.reset_for_tests()

    with session_scope() as session:
        auth.unlock(session, PASSPHRASE)
    assert _wrapped_row() == before


# ------------------------------------------------------------- the machine that is not there


def test_a_backup_opens_on_a_machine_that_never_held_the_database(tmp_path, monkeypatch) -> None:
    """The failure the backups exist for: the disk is gone, and so is `app.db`."""
    _vault()
    carried = _carry_off(backup.run_backup(), tmp_path / "rescued")
    _lose_the_machine(monkeypatch)

    restored = backup.restore_file(
        carried["database"],
        tmp_path / "app.db",
        key_file=carried["key_file"],
        passphrase=PASSPHRASE,
    )

    assert restored.read_bytes()[:16] == SQLITE
    assert secret_box.unlocked is False, "opening a backup is not opening the live vault"
    assert not get_settings().db_path.exists()


def test_the_vault_archive_opens_the_same_way(tmp_path, monkeypatch) -> None:
    _vault()
    (get_settings().accounts_dir / "447911123456.session").write_bytes(A_SESSION)
    carried = _carry_off(backup.run_backup(), tmp_path / "rescued")
    _lose_the_machine(monkeypatch)

    archive = backup.restore_file(
        carried["vault_archive"],
        tmp_path / "vault.zip",
        key_file=carried["key_file"],
        passphrase=f"  {PASSPHRASE}\n",  # pasted, with what a paste brings along
    )
    with zipfile.ZipFile(archive) as bundle:
        assert bundle.read("accounts/447911123456.session") == A_SESSION


def test_an_empty_file_is_said_to_be_empty(tmp_path, monkeypatch) -> None:
    _vault()
    carried = _carry_off(backup.run_backup(), tmp_path / "rescued")
    carried["database"].write_bytes(b"")
    _lose_the_machine(monkeypatch)

    with pytest.raises(VaultError) as refused:
        backup.restore_file(
            carried["database"],
            tmp_path / "app.db",
            key_file=carried["key_file"],
            passphrase=PASSPHRASE,
        )
    assert "empty" in refused.value.message
    assert not (tmp_path / "app.db").exists()


def test_a_vault_with_no_stored_key_is_not_backed_up_without_one() -> None:
    """A set that this database alone could open is the thing this module stopped writing."""
    ensure_schema()
    secret_box.unlock(os.urandom(32))

    with pytest.raises(BackupError):
        backup.run_backup()
    assert _in_folder("*") == []


def test_the_whole_installation_comes_back_on_a_replacement_machine(tmp_path, monkeypatch) -> None:
    """The steps OPERATIONS §5 gives, in order, on a machine that has nothing of the old one."""
    _vault()
    (get_settings().accounts_dir / "447911123456.session").write_bytes(A_SESSION)
    sealed = secret_box.encrypt("a cloud password", table="accounts", column="twofa", row=7)
    carried = _carry_off(backup.run_backup(), tmp_path / "usb-stick")
    _lose_the_machine(monkeypatch)

    settings = get_settings()
    for part, target in (("database", settings.db_path), ("vault_archive", tmp_path / "v.zip")):
        backup.restore_file(
            carried[part], target, key_file=carried["key_file"], passphrase=PASSPHRASE
        )
    shutil.unpack_archive(tmp_path / "v.zip", settings.vault_dir, "zip")

    ensure_schema()  # the app starting on what was restored
    with session_scope() as session:
        auth.unlock(session, PASSPHRASE)

    assert (
        secret_box.decrypt(sealed, table="accounts", column="twofa", row=7) == b"a cloud password"
    )
    assert (settings.accounts_dir / "447911123456.session").read_bytes() == A_SESSION


def test_the_wrong_passphrase_opens_nothing(tmp_path, monkeypatch) -> None:
    _vault()
    carried = _carry_off(backup.run_backup(), tmp_path / "rescued")
    _lose_the_machine(monkeypatch)

    with pytest.raises(LockedError):
        backup.restore_file(
            carried["database"],
            tmp_path / "app.db",
            key_file=carried["key_file"],
            passphrase="not the passphrase",
        )
    assert not (tmp_path / "app.db").exists()


def test_any_key_file_of_this_installation_opens_an_older_backup(tmp_path, monkeypatch) -> None:
    """The data key is never changed, so the newest key file is a key to every set."""
    _vault()
    _ticking_clock(monkeypatch)
    older = _carry_off(backup.run_backup(), tmp_path / "rescued")
    newer = _carry_off(backup.run_backup(), tmp_path / "rescued")
    assert older["key_file"].name != newer["key_file"].name
    _lose_the_machine(monkeypatch)

    restored = backup.restore_file(
        older["database"],
        tmp_path / "app.db",
        key_file=newer["key_file"],
        passphrase=PASSPHRASE,
    )
    assert restored.read_bytes()[:16] == SQLITE


def test_a_renamed_backup_is_refused_in_words_that_say_the_name_matters(
    tmp_path, monkeypatch
) -> None:
    """Each file is sealed to its own name, so a renamed one does not open — and says why."""
    _vault()
    carried = _carry_off(backup.run_backup(), tmp_path / "rescued")
    renamed = carried["database"].rename(carried["database"].with_name("app-backup.db.enc"))
    _lose_the_machine(monkeypatch)

    with pytest.raises(VaultError) as refused:
        backup.restore_file(
            renamed, tmp_path / "app.db", key_file=carried["key_file"], passphrase=PASSPHRASE
        )
    assert "name" in refused.value.message
    assert not (tmp_path / "app.db").exists()


def test_a_file_that_is_not_a_key_file_is_refused_in_words(tmp_path, monkeypatch) -> None:
    _vault()
    carried = _carry_off(backup.run_backup(), tmp_path / "rescued")
    not_a_key = tmp_path / "rescued" / "notes.json"
    not_a_key.write_text('{"hello": "there"}', encoding="utf-8")
    _lose_the_machine(monkeypatch)

    with pytest.raises(BackupError) as refused:
        backup.restore_file(
            carried["database"], tmp_path / "app.db", key_file=not_a_key, passphrase=PASSPHRASE
        )
    assert "notes.json" in refused.value.message


def test_a_restored_file_is_written_whole_or_not_at_all(tmp_path, monkeypatch) -> None:
    _vault()
    report = backup.run_backup()

    def never(*_args, **_kwargs):
        raise OSError("the disk went away mid-rename")

    monkeypatch.setattr(backup.os, "replace", never)
    with pytest.raises(BackupError):
        backup.restore_file(Path(report["database"]), tmp_path / "copy.db")
    assert list(tmp_path.glob("copy.db*")) == []


# -------------------------------------------------------- the command, on an empty machine


def test_restoring_from_a_key_file_never_touches_the_database(tmp_path, monkeypatch) -> None:
    """`tgsell backup --restore X --key-file K` must not read, create or re-key `app.db`."""
    from app.server import cli

    _vault()
    carried = _carry_off(backup.run_backup(), tmp_path / "rescued")
    _lose_the_machine(monkeypatch)
    monkeypatch.setattr("getpass.getpass", lambda *_a, **_k: PASSPHRASE)
    monkeypatch.setattr("builtins.input", _never_asked)

    code = cli.main(
        [
            "backup",
            "--restore",
            str(carried["database"]),
            "--key-file",
            str(carried["key_file"]),
            "--to",
            str(tmp_path / "out.db"),
        ]
    )

    assert code == 0
    assert (tmp_path / "out.db").read_bytes()[:16] == SQLITE
    assert not get_settings().db_path.exists(), "a restore made a new, empty database"


def test_the_passphrase_the_machine_is_started_with_is_not_asked_for_again(
    tmp_path, monkeypatch
) -> None:
    """`TGSELL_PASSPHRASE` unlocks a development machine at start; a restore reads it too."""
    from app.server import cli

    _vault()
    carried = _carry_off(backup.run_backup(), tmp_path / "rescued")
    _lose_the_machine(monkeypatch)
    monkeypatch.setenv("TGSELL_PASSPHRASE", PASSPHRASE)
    get_settings.cache_clear()
    monkeypatch.setattr("getpass.getpass", _never_asked)

    code = cli.main(
        ["backup", "--restore", str(carried["database"]), "--to", str(tmp_path / "out.db")]
    )
    assert code == 0
    assert (tmp_path / "out.db").read_bytes()[:16] == SQLITE


def test_a_restore_finds_the_key_beside_the_backup_by_itself(tmp_path, monkeypatch, capsys) -> None:
    """The operator in a disaster names one file. The key is the file beside it."""
    from app.server import cli

    _vault()
    carried = _carry_off(backup.run_backup(), tmp_path / "rescued")
    _lose_the_machine(monkeypatch)
    monkeypatch.setattr("getpass.getpass", lambda *_a, **_k: PASSPHRASE)
    monkeypatch.setattr("builtins.input", _never_asked)

    code = cli.main(
        ["backup", "--restore", str(carried["database"]), "--to", str(tmp_path / "out.db")]
    )

    assert code == 0
    assert (tmp_path / "out.db").read_bytes()[:16] == SQLITE
    assert carried["key_file"].name in capsys.readouterr().out, "it did not say which key it used"
    assert not get_settings().db_path.exists()


def test_a_restore_with_no_key_anywhere_mints_nothing(tmp_path, monkeypatch, capsys) -> None:
    """The old trap: an empty data folder, *"Choose a passphrase"*, a new key, and no backup."""
    from app.server import cli

    _vault()
    carried = _carry_off(backup.run_backup(), tmp_path / "rescued")
    carried["key_file"].unlink()
    _lose_the_machine(monkeypatch)
    monkeypatch.setattr("getpass.getpass", lambda *_a, **_k: PASSPHRASE)
    monkeypatch.setattr("builtins.input", lambda *_a, **_k: "a-brand-new-passphrase")

    code = cli.main(
        ["backup", "--restore", str(carried["database"]), "--to", str(tmp_path / "out.db")]
    )

    assert code == 2
    assert "--key-file" in capsys.readouterr().err
    assert not (tmp_path / "out.db").exists()
    assert not get_settings().db_path.exists(), "a refused restore still made a database"


def test_a_database_with_no_vault_key_is_not_given_one_by_a_restore(
    tmp_path, monkeypatch, capsys
) -> None:
    """An empty `app.db` is what the old command left behind. The second try met it."""
    from app.server import cli

    _vault()
    carried = _carry_off(backup.run_backup(), tmp_path / "rescued")
    carried["key_file"].unlink()
    _lose_the_machine(monkeypatch)
    get_settings().ensure_dirs()
    ensure_schema()
    monkeypatch.setattr("getpass.getpass", lambda *_a, **_k: PASSPHRASE)
    monkeypatch.setattr("builtins.input", lambda *_a, **_k: "a-brand-new-passphrase")

    code = cli.main(
        ["backup", "--restore", str(carried["database"]), "--to", str(tmp_path / "out.db")]
    )

    assert code == 2
    assert "--key-file" in capsys.readouterr().err
    with session_scope() as session:
        assert auth.is_initialised(session) is False, "a restore minted a vault key"


def test_the_command_still_restores_from_the_open_vault_when_no_key_file_is_about(
    tmp_path, monkeypatch
) -> None:
    """A set from before key files existed, on the machine that wrote it."""
    from app.server import cli

    _vault()
    report = backup.run_backup()
    Path(report["key_file"]).unlink()
    secret_box.lock()
    auth.reset_for_tests()
    monkeypatch.setattr("getpass.getpass", lambda *_a, **_k: PASSPHRASE)

    code = cli.main(["backup", "--restore", report["database"], "--to", str(tmp_path / "out.db")])

    assert code == 0
    assert (tmp_path / "out.db").read_bytes()[:16] == SQLITE


def test_a_restore_does_not_overwrite_a_file_unless_told_to(tmp_path, monkeypatch, capsys) -> None:
    from app.server import cli

    _vault()
    report = backup.run_backup()
    monkeypatch.setattr("getpass.getpass", lambda *_a, **_k: PASSPHRASE)
    already = tmp_path / "out.db"
    already.write_bytes(b"something the operator restored a minute ago")
    asked = ["backup", "--restore", report["database"], "--to", str(already)]

    assert cli.main(asked) == 2
    assert "--force" in capsys.readouterr().err
    assert already.read_bytes() == b"something the operator restored a minute ago"

    assert cli.main([*asked, "--force"]) == 0
    assert already.read_bytes()[:16] == SQLITE


@pytest.mark.parametrize("leftover", ["-wal", "-shm", "-journal"])
def test_a_restore_is_not_laid_under_another_databases_log(
    leftover, tmp_path, monkeypatch, capsys
) -> None:
    """`--to data\\app.db` after the app was started once: the empty database's write-ahead
    log is still beside it, and SQLite would replay it into the restored ledger."""
    from app.server import cli

    _vault()
    report = backup.run_backup()
    monkeypatch.setattr("getpass.getpass", _never_asked)
    target = tmp_path / "the-new-pc" / "app.db"
    target.parent.mkdir()
    (target.parent / f"app.db{leftover}").write_bytes(b"pages of the database that was here")

    code = cli.main(["backup", "--restore", report["database"], "--to", str(target), "--force"])

    assert code == 2
    assert f"app.db{leftover}" in capsys.readouterr().err
    assert not target.exists()


def test_a_backup_that_is_not_there_is_said(tmp_path, capsys) -> None:
    from app.server import cli

    assert cli.main(["backup", "--restore", str(tmp_path / "app-20261112-010101.db.enc")]) == 2
    assert "no such backup" in capsys.readouterr().err
    assert not get_settings().db_path.exists()


def test_a_key_file_that_is_not_there_is_said_before_anything_is_opened(
    tmp_path, monkeypatch, capsys
) -> None:
    from app.server import cli

    _vault()
    carried = _carry_off(backup.run_backup(), tmp_path / "rescued")
    _lose_the_machine(monkeypatch)
    monkeypatch.setattr("getpass.getpass", _never_asked)

    code = cli.main(
        [
            "backup",
            "--restore",
            str(carried["database"]),
            "--key-file",
            str(tmp_path / "rescued" / "key-mistyped.json"),
        ]
    )

    assert code == 2
    assert "key-mistyped.json" in capsys.readouterr().err
    assert not get_settings().db_path.exists()


def test_the_backup_command_says_where_the_key_went(monkeypatch, capsys) -> None:
    from app.server import cli

    monkeypatch.setenv("TGSELL_PASSPHRASE", PASSPHRASE)
    get_settings.cache_clear()

    assert cli.main(["backup"]) == 0
    lines = capsys.readouterr().out.splitlines()
    named = [line for line in lines if re.match(r"key file : .*key-\d{8}-\d{6}\.json", line)]
    assert len(named) == 1, "the command did not say where the key that opens the set is"
    assert Path(named[0].split(" : ", 1)[1].split("  (")[0]).is_file()


def test_the_key_beside_a_backup_is_its_own_or_else_the_newest(tmp_path) -> None:
    folder = tmp_path / "copied-backups"
    folder.mkdir()
    old_set = folder / "app-20260101-000000.db.enc"
    old_set.write_bytes(b"-")
    assert backup.key_file_beside(old_set) is None

    for stamp in ("20261111-010101", "20261112-010101"):
        (folder / f"key-{stamp}.json").write_text("{}", encoding="utf-8")
    assert backup.key_file_beside(old_set) == folder / "key-20261112-010101.json"

    own = folder / "key-20260101-000000.json"
    own.write_text("{}", encoding="utf-8")
    assert backup.key_file_beside(old_set) == own


# ------------------------------------------------------------- written whole, or not at all


def test_a_half_written_file_never_takes_the_name_a_restore_trusts(monkeypatch) -> None:
    _vault()

    def never(*_args, **_kwargs):
        raise OSError("the disk went away mid-rename")

    monkeypatch.setattr(backup.os, "replace", never)
    with pytest.raises(BackupError):
        backup.run_backup()

    assert _in_folder(f"*{backup.SUFFIX}") == []
    assert _in_folder("key-*.json") == []
    assert _in_folder("*.part") == [], "the temporary file was left behind"


def test_a_backup_is_opened_again_before_it_is_called_done(monkeypatch) -> None:
    """Bytes that cannot be decrypted are not a backup, however quietly they were written."""
    _vault()

    class Unreadable:
        unlocked = True

        def encrypt(self, *_args, **_kwargs) -> bytes:
            return b"these bytes are not a ciphertext of anything"

        def decrypt(self, *args, **kwargs):
            return secret_box.decrypt(*args, **kwargs)

    monkeypatch.setattr(backup, "secret_box", Unreadable())
    with pytest.raises(BackupError):
        backup.run_backup()

    assert _in_folder(f"*{backup.SUFFIX}") == [], "an unreadable file kept a trusted name"
    assert _in_folder("*.part") == []


def _a_disk_that_keeps_seven_bytes(monkeypatch, *, of_write: int) -> None:
    """The write returned, the flush returned — and the disk kept seven bytes of it.

    ``of_write`` counts the files forced to the disk, from one: the key file is the first.
    """
    real = os.fsync
    forced = itertools.count(1)

    def lossy(descriptor: int) -> None:
        if next(forced) == of_write:
            os.ftruncate(descriptor, 7)
        real(descriptor)

    monkeypatch.setattr(backup.os, "fsync", lossy)


def test_a_key_file_the_disk_did_not_keep_whole_is_not_a_key_file(monkeypatch) -> None:
    """Nothing else is wrong with this backup, so nothing else can be what refuses it."""
    _vault()
    _a_disk_that_keeps_seven_bytes(monkeypatch, of_write=1)

    with pytest.raises(BackupError):
        backup.run_backup()
    assert _in_folder("*") == [], "a key file of seven bytes kept its name"


def test_a_database_the_disk_did_not_keep_whole_is_not_a_backup(monkeypatch) -> None:
    _vault()
    # 1 the key file · 2 the plain copy being shredded · 3 the encrypted database
    _a_disk_that_keeps_seven_bytes(monkeypatch, of_write=3)

    with pytest.raises(BackupError):
        backup.run_backup()
    assert _in_folder("*") == []


def test_while_a_file_is_being_written_it_does_not_have_its_name(monkeypatch) -> None:
    """What a power cut finds. No ``finally`` runs then, so what matters is the folder as it
    stands at the moment each file is forced to the disk: under ``.part``, never its name."""
    _vault()
    seen: list[list[str]] = []
    real = os.fsync

    def watch(descriptor: int) -> None:
        seen.append(_in_folder("*"))
        real(descriptor)

    monkeypatch.setattr(backup.os, "fsync", watch)
    report = backup.run_backup()

    for part in ("key_file", "database", "vault_archive"):
        name = Path(report[part]).name
        first = next(names for names in seen if name in names or name + backup.PART in names)
        assert name + backup.PART in first and name not in first, (
            f"{name} had its name while it was still being written"
        )


def test_a_full_disk_is_an_answer_and_leaves_nothing_behind(monkeypatch) -> None:
    """No retry in the next ten seconds finds room, so it is said once, in words (§258)."""
    _vault()

    def no_room(_descriptor: int) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(backup.os, "fsync", no_room)
    report = backup.run_backup()

    assert report["skipped"] is True
    assert "room" in report["reason"]
    assert _in_folder("*") == []


def test_a_disk_that_fills_after_the_key_leaves_no_key_with_nothing_to_open(monkeypatch) -> None:
    """The key file is a few hundred bytes and fits; the database is what does not."""
    _vault()
    real = os.fsync
    calls = itertools.count()

    def room_for_the_first_file_only(descriptor: int) -> None:
        if next(calls):
            raise OSError(errno.ENOSPC, "No space left on device")
        real(descriptor)

    monkeypatch.setattr(backup.os, "fsync", room_for_the_first_file_only)
    report = backup.run_backup()

    assert report["skipped"] is True
    assert _in_folder("*") == [], "an hourly key file would be left by a disk that stays full"


def test_a_database_that_was_sealed_stays_when_the_vault_archive_fails(
    tmp_path, monkeypatch
) -> None:
    """Half a set is still the ledger. It keeps its key, and the failure is still a failure."""
    _vault()

    def in_use(*_args, **_kwargs):
        raise OSError("a file in the vault is in use")

    monkeypatch.setattr(backup.shutil, "make_archive", in_use)
    with pytest.raises(BackupError):
        backup.run_backup()

    kept = _in_folder("*")
    assert [name.split("-")[0] for name in kept] == ["app", "key"]
    folder = get_settings().backups_dir
    _lose_the_vault_only(monkeypatch)
    restored = backup.restore_file(
        folder / kept[0], tmp_path / "app.db", key_file=folder / kept[1], passphrase=PASSPHRASE
    )
    assert restored.read_bytes()[:16] == SQLITE


def test_a_data_folder_with_an_apostrophe_in_its_name_is_still_backed_up(
    tmp_path, monkeypatch
) -> None:
    """The plain copy is made under the data folder now, and its path goes into a statement."""
    monkeypatch.setenv("TGSELL_DATA_DIR", str(tmp_path / "o'brien" / "data"))
    get_settings.cache_clear()
    reset_engine()

    _vault()
    assert backup.run_backup()["skipped"] is False


def test_the_plaintext_copy_never_leaves_the_apps_own_disk(monkeypatch) -> None:
    """A plain database and a plain zip of every `.session` — not in the system's `%TEMP%`."""
    _vault()
    made: list[str] = []
    real = tempfile.mkdtemp

    def record(*args, **kwargs) -> str:
        made.append(real(*args, **kwargs))
        return made[-1]

    monkeypatch.setattr(backup.tempfile, "mkdtemp", record)
    backup.run_backup()

    data_dir = get_settings().data_dir.resolve()
    assert made, "no scratch folder was made at all"
    for scratch in made:
        assert Path(scratch).resolve().is_relative_to(data_dir), f"{scratch} is outside {data_dir}"
        assert not Path(scratch).exists(), "the plaintext scratch outlived the backup"


def test_the_scratch_is_gone_when_the_backup_fails_too(monkeypatch) -> None:
    _vault()
    made: list[str] = []
    real = tempfile.mkdtemp

    def record(*args, **kwargs) -> str:
        made.append(real(*args, **kwargs))
        return made[-1]

    class Refusing:
        unlocked = True

        def encrypt(self, *_args, **_kwargs):
            raise VaultError("the key went away mid-backup")

    monkeypatch.setattr(backup.tempfile, "mkdtemp", record)
    monkeypatch.setattr(backup, "secret_box", Refusing())
    with pytest.raises(VaultError):
        backup.run_backup()

    assert made
    assert [scratch for scratch in made if Path(scratch).exists()] == []


def _scratch_left_behind(hours: float) -> Path:
    """What a power cut in the middle of a backup leaves: a plain copy of the database."""
    scratch = get_settings().data_dir / "backup-scratch" / "20261111-010101-dead"
    scratch.mkdir(parents=True)
    (scratch / "app-20261111-010101.db").write_bytes(SQLITE + b"every row of the ledger")
    _aged(scratch, hours)
    return scratch


def test_a_scratch_folder_left_by_a_dead_run_is_swept() -> None:
    _vault()
    scratch = _scratch_left_behind(hours=2)
    backup.run_backup()
    assert not scratch.exists(), "a plaintext database from a dead backup is still on the disk"


def test_the_scratch_of_a_backup_that_is_running_is_left_alone() -> None:
    """`tgsell backup` in a terminal and the hourly task can overlap; neither eats the other."""
    _vault()
    scratch = _scratch_left_behind(hours=0)
    backup.run_backup()
    assert scratch.is_dir()


def test_the_plaintext_is_overwritten_whole_before_it_is_removed(tmp_path, monkeypatch) -> None:
    size = 3 * (1 << 20) + 123
    plain = tmp_path / "app-plain.db"
    plain.write_bytes(b"\x00" * size)
    monkeypatch.setattr(Path, "unlink", lambda self, missing_ok=False: None)

    backup._shred(plain)

    after = plain.read_bytes()
    assert len(after) == size
    assert b"\x00" * 65536 not in after, "part of the plaintext was left as it was"


# ------------------------------------------------------------------------- a second disk


def test_the_backup_folder_can_be_a_second_disk(tmp_path, monkeypatch) -> None:
    """One disk holding both the original and its only copy is one failure, not two."""
    elsewhere = tmp_path / "second-disk" / "tgsell"
    monkeypatch.setenv("TGSELL_BACKUPS_DIR", str(elsewhere))
    get_settings.cache_clear()

    _vault()
    report = backup.run_backup()

    assert get_settings().backups_dir == elsewhere.resolve()
    for part in ("database", "vault_archive", "key_file"):
        assert Path(report[part]).parent == elsewhere.resolve()
    assert list((get_settings().data_dir / "backups").glob("*")) == []


def test_the_backup_folder_defaults_to_the_data_folder() -> None:
    assert get_settings().backups_dir == get_settings().data_dir / "backups"


def test_an_empty_backup_folder_setting_means_the_default(monkeypatch) -> None:
    """`TGSELL_BACKUPS_DIR=` must not come to mean *wherever the app was started from*."""
    monkeypatch.setenv("TGSELL_BACKUPS_DIR", "  ")
    get_settings.cache_clear()
    assert get_settings().backups_dir == get_settings().data_dir / "backups"


def _a_folder_that_cannot_exist(tmp_path, monkeypatch) -> Path:
    """The second disk, unplugged: nothing can be made at that path."""
    in_the_way = tmp_path / "unplugged"
    in_the_way.write_text("a file where the drive would be", encoding="utf-8")
    monkeypatch.setenv("TGSELL_BACKUPS_DIR", str(in_the_way / "tgsell-backups"))
    get_settings.cache_clear()
    return get_settings().backups_dir


def test_a_backup_folder_that_is_not_there_stops_the_backup_not_the_app(
    tmp_path, monkeypatch
) -> None:
    folder = _a_folder_that_cannot_exist(tmp_path, monkeypatch)

    get_settings().ensure_dirs()  # what every start does first
    _vault()
    report = backup.run_backup()

    assert report["skipped"] is True
    assert str(folder) in report["reason"]


def test_a_backup_folder_that_is_not_there_lists_nothing(tmp_path, monkeypatch) -> None:
    from app.server.api.routes.health import list_backups

    _a_folder_that_cannot_exist(tmp_path, monkeypatch)
    assert list_backups() == []


# ------------------------------------------------------------------------------- the prune


def test_a_prune_keeps_each_set_whole(monkeypatch) -> None:
    """A database kept without the key that opens it is not kept."""
    _vault()
    _ticking_clock(monkeypatch)
    stamps = [_stamp_of(backup.run_backup(keep=2)["database"]) for _ in range(3)]

    assert len(set(stamps)) == 3
    kept = sorted(stamps)[1:]
    assert _in_folder("*") == sorted(
        name
        for stamp in kept
        for name in (
            f"app-{stamp}.db{backup.SUFFIX}",
            f"key-{stamp}.json",
            f"vault-{stamp}.zip{backup.SUFFIX}",
        )
    )


def test_a_prune_never_deletes_the_backup_that_was_just_written() -> None:
    _vault()
    report = backup.run_backup(keep=0)
    for part in ("database", "vault_archive", "key_file"):
        assert Path(report[part]).is_file()


def test_key_files_with_nothing_to_open_never_push_a_real_set_out(monkeypatch) -> None:
    """Counted as sets, five stray key files would be the newest five — and the ledger's
    backups would be what the prune deleted to keep them."""
    _vault()
    _ticking_clock(monkeypatch)
    real = [_stamp_of(backup.run_backup(keep=3)["database"]) for _ in range(2)]
    folder = get_settings().backups_dir
    dead = [folder / f"key-20991231-23590{n}.json" for n in range(5)]
    being_written = folder / "key-20991231-235959.json"
    for stray in (*dead, being_written):
        stray.write_text("{}", encoding="utf-8")
    for stray in dead:
        _aged(stray, hours=2)

    real.append(_stamp_of(backup.run_backup(keep=3)["database"]))

    for stamp in real:
        assert (folder / f"app-{stamp}.db{backup.SUFFIX}").is_file()
        assert (folder / f"key-{stamp}.json").is_file()
    assert [stray.name for stray in dead if stray.exists()] == []
    assert being_written.exists(), "another backup's key was taken from under it"


def test_an_abandoned_part_file_is_swept_and_one_being_written_is_left() -> None:
    _vault()
    folder = get_settings().backups_dir
    dead = folder / f"app-20261111-010101.db{backup.SUFFIX}.part"
    live = folder / f"vault-20261112-020202.zip{backup.SUFFIX}.part"
    for part in (dead, live):
        part.write_bytes(b"half of something")
    _aged(dead, hours=2)

    backup.run_backup()

    assert not dead.exists(), "what a power cut left is still taking up the disk"
    assert live.exists(), "another backup's file was taken from under it"


def test_a_file_that_is_not_a_backup_is_left_alone(monkeypatch) -> None:
    _vault()
    _ticking_clock(monkeypatch)
    mine = get_settings().backups_dir / "notes about the backups.txt"
    mine.write_text("the stick is in the top drawer", encoding="utf-8")
    _aged(mine, hours=9000)

    for _ in range(3):
        backup.run_backup(keep=1)
    assert mine.is_file()


# ----------------------------------------------------------------------------- what is shown


def test_the_key_file_is_listed_with_its_set() -> None:
    from app.server.api.routes.health import list_backups

    _vault()
    report = backup.run_backup()
    folder = get_settings().backups_dir
    (folder / f"app-20991231-235959.db{backup.SUFFIX}.part").write_bytes(b"half of something")
    (folder / "notes about the backups.txt").write_text("top drawer", encoding="utf-8")
    (folder / "key-to-the-top-drawer.json").write_text("{}", encoding="utf-8")

    listed = {row.name: row.kind for row in list_backups()}
    assert listed == {
        Path(report["database"]).name: "database",
        Path(report["vault_archive"]).name: "vault",
        Path(report["key_file"]).name: "key",
    }


def test_the_health_panel_names_the_folder_and_counts_the_encrypted_files(
    tmp_path, monkeypatch
) -> None:
    from app.server.main import create_app

    elsewhere = tmp_path / "second-disk"
    monkeypatch.setenv("TGSELL_BACKUPS_DIR", str(elsewhere))
    get_settings.cache_clear()
    _vault()
    backup.run_backup()

    body = TestClient(create_app(), base_url="http://127.0.0.1:8765").get("/api/v1/health").json()
    assert body["backups_dir"] == str(elsewhere.resolve())
    assert body["backups_count"] == 2, "the key file was counted as a backup"
    assert body["last_backup_at"] is not None


# ------------------------------------------------------------------------------ the bell


def _aged(path: Path, hours: float) -> None:
    when = (utcnow() - timedelta(hours=hours)).timestamp()
    os.utime(path, (when, when))


def _later(monkeypatch, hours: float) -> None:
    """Read the bell this many hours from now."""
    real = utcnow
    monkeypatch.setattr(notifications, "utcnow", lambda: real() + timedelta(hours=hours))


def _notice(key: str) -> dict | None:
    with session_scope() as session:
        for row in notifications.collect(session):
            if row["key"] == key:
                return row
    return None


BACKUP_NOTICES = ("backup_stale", "backup_missing", "backup_folder_unreachable", "backup_disk_low")


def test_a_fresh_backup_is_not_news() -> None:
    _vault()
    backup.run_backup()
    assert [key for key in BACKUP_NOTICES if _notice(key)] == []


def test_the_bell_says_when_the_newest_backup_is_old(monkeypatch) -> None:
    _vault()
    backup.run_backup()
    _later(monkeypatch, hours=9)

    notice = _notice("backup_stale")
    assert notice is not None, "a backup nine hours old on an hourly schedule said nothing"
    assert notice["severity"] == "warning"
    assert "9 hours ago" in notice["detail"]
    assert "every hour." in notice["detail"]
    assert "switched off" not in notice["detail"], "the switch is on, and was blamed"
    assert notice["to"].startswith("/settings")
    assert _notice("backup_missing") is None


def test_a_backup_three_days_old_is_said_in_days(monkeypatch) -> None:
    _vault()
    backup.run_backup()
    _later(monkeypatch, hours=72.5)

    notice = _notice("backup_stale")
    assert notice is not None
    assert "3 days ago" in notice["detail"]


def test_late_follows_the_pace_the_operator_set(monkeypatch) -> None:
    """Every five minutes: a quarter of an hour without one is three missed, not one slow."""
    monkeypatch.setenv("TGSELL_BACKUP_INTERVAL_SECONDS", "300")
    get_settings.cache_clear()
    _vault()
    backup.run_backup()

    _later(monkeypatch, hours=10 / 60)
    assert _notice("backup_stale") is None
    _later(monkeypatch, hours=0.5)
    notice = _notice("backup_stale")
    assert notice is not None
    assert "30 minutes ago" in notice["detail"]
    assert "every 5 minutes." in notice["detail"]


def test_three_missed_backups_are_late_and_two_are_not(monkeypatch) -> None:
    """Hourly by default: one slow backup is not news, three in a row not written is."""
    _vault()
    backup.run_backup()

    _later(monkeypatch, hours=2.5)
    assert _notice("backup_stale") is None
    _later(monkeypatch, hours=3.5)
    assert _notice("backup_stale") is not None


def test_the_bell_says_when_there_is_no_backup(monkeypatch) -> None:
    _vault()
    _later(monkeypatch, hours=9)

    notice = _notice("backup_missing")
    assert notice is not None, "nine hours in, with no backup at all, the bell said nothing"
    assert notice["severity"] == "critical"
    assert _notice("backup_stale") is None


def test_a_key_file_alone_does_not_make_a_backup_look_fresh() -> None:
    """A run that died after its key file wrote a file a second ago, and no backup."""
    _vault()
    report = backup.run_backup()
    for part in ("database", "vault_archive"):
        _aged(Path(report[part]), hours=9)

    assert _notice("backup_stale") is not None, "a fresh key file passed for a fresh backup"


def test_a_folder_holding_only_a_key_file_holds_no_backup(monkeypatch) -> None:
    _vault()
    stray = get_settings().backups_dir / "key-20261112-010101.json"
    stray.write_text("{}", encoding="utf-8")
    _later(monkeypatch, hours=9)

    assert _notice("backup_missing") is not None
    assert _notice("backup_stale") is None


def test_an_installation_whose_first_day_is_not_on_record_is_given_no_grace() -> None:
    """A vault older than the line that records its making: nobody can say it is new."""
    from sqlalchemy import delete

    from app.server.infra.models import AuditEvent

    _vault()
    with session_scope() as session:
        session.execute(delete(AuditEvent).where(AuditEvent.action == "vault.initialised"))

    assert _notice("backup_missing") is not None


def test_a_new_installation_is_not_yet_late() -> None:
    """The first backup follows the first unlock by a tick; the minute between is not a fault."""
    _vault()
    assert [key for key in BACKUP_NOTICES if _notice(key)] == []


def test_an_old_backup_is_said_when_backups_are_switched_off_and_says_so(monkeypatch) -> None:
    """A switch someone forgot is exactly how a month goes by without a copy."""
    _vault()
    backup.run_backup()
    monkeypatch.setenv("TGSELL_BACKUP_DAILY_ENABLED", "false")
    get_settings.cache_clear()
    _later(monkeypatch, hours=9)

    notice = _notice("backup_stale")
    assert notice is not None
    assert "switched off" in notice["detail"]


def test_the_bell_says_when_the_backup_folder_is_not_there(tmp_path, monkeypatch) -> None:
    folder = _a_folder_that_cannot_exist(tmp_path, monkeypatch)
    _vault()
    _later(monkeypatch, hours=9)

    notice = _notice("backup_folder_unreachable")
    assert notice is not None, "an unplugged backup disk said nothing"
    assert notice["severity"] == "critical"
    assert str(folder) in notice["detail"]
    assert _notice("backup_missing") is None, "one cause, said twice"


def test_the_bell_says_when_the_disk_has_no_room_for_the_next_backup(monkeypatch) -> None:
    _vault()
    backup.run_backup()
    real = shutil.disk_usage(get_settings().backups_dir)
    monkeypatch.setattr(
        shutil, "disk_usage", lambda _path: type(real)(real.total, real.total - 4096, 4096)
    )

    notice = _notice("backup_disk_low")
    assert notice is not None, "a disk with no room for the next backup said nothing"
    assert notice["severity"] == "warning"


def test_room_for_three_more_sets_is_room_enough(monkeypatch) -> None:
    _vault()
    backup.run_backup()
    one_set = backup.look().newest_set_bytes
    real = shutil.disk_usage(get_settings().backups_dir)

    def with_room_for(sets: float) -> None:
        free = int(one_set * sets)
        monkeypatch.setattr(
            shutil, "disk_usage", lambda _path: type(real)(real.total, real.total - free, free)
        )

    with_room_for(2.5)
    assert _notice("backup_disk_low") is not None
    with_room_for(3.5)
    assert _notice("backup_disk_low") is None


# ------------------------------------------------------------------------------- the guards


def test_a_locked_vault_is_still_never_written_in_plaintext() -> None:
    _vault()
    secret_box.lock()
    report = backup.run_backup()

    assert report["skipped"] is True
    assert "locked" in report["reason"]
    assert _in_folder("*") == []


def test_the_in_app_restore_still_works_from_the_live_vault(tmp_path) -> None:
    """The ordinary path — the vault is open, so no key file is needed."""
    _vault()
    report = backup.run_backup()

    restored = backup.restore_file(Path(report["database"]), tmp_path / "copy.db")
    assert restored.read_bytes()[:16] == SQLITE


def test_a_restore_without_a_key_file_still_needs_the_vault_open(tmp_path) -> None:
    _vault()
    report = backup.run_backup()
    secret_box.lock()

    with pytest.raises(LockedError):
        backup.restore_file(Path(report["database"]), tmp_path / "copy.db")
    assert not (tmp_path / "copy.db").exists()
