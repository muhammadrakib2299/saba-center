"""Backups.

`VACUUM INTO` rather than a file copy: SQLite in WAL mode is not safe to copy while a
writer is live, and a torn backup is worse than none. The vault is archived alongside.

**An unencrypted backup is a second, less-guarded copy of every credential** (**T6**), and
for a while that is exactly what this wrote: a plain zip holding 31 live `.session` files,
openable with no password. Both artefacts are encrypted with the vault's own data key
before they touch the backup folder, and the plaintext intermediates are shredded.

**A set is three files** (**W1**, **D100**):

```text
key-20261112-031500.json        the vault's data key, wrapped — what opens the other two
app-20261112-031500.db.enc      the database, as `VACUUM INTO` wrote it
vault-20261112-031500.zip.enc   every file under data/vault
```

The key file is why a backup can be restored at all. The two artefacts are sealed with the
data key, and until 2026-11-12 the only stored copy of that key was the wrapped key in a
settings row **inside `app.db`** — the backup of the database was locked with a key kept
only in the database. The disk died, `app.db` went with it, and every `.enc` ever written
was a brick. The wrapped key is now written beside each set. It is still wrapped: it opens
with the vault passphrase and nothing less, exactly as the copy in `app.db` does, so the
folder holds no secret the disk did not hold already. What does change is stated in
`docs/SECURITY.md` rather than hidden — a backup folder carried off the machine is now
enough to *try* passphrases against, where before it was enough for nothing.

Things worth stating rather than hiding:

* **A backup needs the vault unlocked.** The key that encrypts it is the key the passphrase
  unwraps. A scheduled backup while the app is locked is *skipped and reported*, never
  silently downgraded to plaintext — and an old backup is now on the bell
  (`services/notifications`), where a missed one used to be an ageing date on a panel.
* **A file has its name only once it has been opened again.** Each one is written under a
  temporary name, forced to the disk, read back from that file and proved — decrypted under
  the name it is about to take, for an artefact — and renamed last. A power cut, a full
  disk or a short write leaves a `.part` that the next backup sweeps, never a `.enc` that a
  restore would trust. What this proves is that the file the operating system holds opens;
  it is not a scan of the medium, and it says nothing about the disk a year from now.
* **A backup you cannot restore is a hypothesis.** :func:`restore_file` is the other half,
  and `tgsell backup --restore` runs it — from the key file, with no database at all, so
  the door opens on the day the database is the thing that was lost.
* **The data key is never changed**, so any key file of this installation opens any of its
  backups; :func:`key_file_beside` leans on that for sets written before key files existed.
"""

from __future__ import annotations

import contextlib
import errno
import json
import os
import re
import shutil
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ..config import get_settings
from ..domain.errors import BackupError, VaultError
from ..infra.db import get_engine, session_scope, utcnow
from ..infra.logging import get_logger
from ..infra.models import SettingRow
from ..infra.secrets import SETTINGS_KEY, SecretBox, WrappedKey, secret_box, unwrap_with_anything

log = get_logger("backup")

#: What an encrypted artefact is called. The suffix is deliberate: anything in the backup
#: folder that carries it has been opened again after it was written (see `_write_whole`).
SUFFIX = ".enc"

#: What a file is called while it is being written. Nothing reads one: not a restore, not the
#: health panel, not the bell. One that is still here an hour later was left by a dead run.
PART = ".part"

#: Where the plaintext intermediates are made, under the data folder. It was the system's
#: temporary folder (`%TEMP%`): another volume on some machines, swept by other programs on
#: most, and the one place a plain database and a plain zip of every `.session` were ever
#: written outside the folder this app guards. A dead run's leftovers are also findable here.
SCRATCH = "backup-scratch"

#: How long a `.part`, a scratch folder or a key file with no artefact is given before the
#: next backup takes it for abandoned. A backup is seconds; an hour is never a slow one, and
#: `tgsell backup` in a terminal may overlap the scheduled task without either eating the
#: other's files.
ABANDONED_AFTER = timedelta(hours=1)

#: `app-`, `vault-` or `key-`, then the stamp. The stamp is what makes three files one set.
_MEMBER = re.compile(r"^(app|vault|key)-(\d{8}-\d{6})\.")

_SHRED_CHUNK = 1 << 20


def folder() -> Path:
    """Where backup sets are written right now.

    The operator's choice — *Backup folder* on Site Settings, a row in the database — and,
    where nobody has chosen, ``TGSELL_BACKUPS_DIR`` or ``data/backups``. Asked at every use
    rather than once: the choice is made in the running app, and the next backup follows it.
    """
    from . import app_settings

    return Path(app_settings.value("backups_dir"))


def _stamp(now: datetime) -> str:
    return now.strftime("%Y%m%d-%H%M%S")


def _stamp_of(path: Path) -> str | None:
    """The stamp in a set member's name, or ``None`` for a file that is not one."""
    member = _MEMBER.match(path.name)
    return None if member is None else member.group(2)


def _declined(reason: str) -> dict:
    """An answer rather than a failure: nothing a retry in the next ten seconds would change."""
    return {"skipped": True, "reason": reason}


# ----------------------------------------------------------------------------- the plaintext


def _shred(path: Path) -> None:
    """Overwrite a plaintext intermediate — all of it — before unlinking it.

    It overwrote the first mebibyte and unlinked the rest as it stood, which for a database
    of any size left most of the ledger readable in the freed blocks.
    """
    try:
        remaining = path.stat().st_size
        with path.open("r+b") as handle:
            while remaining > 0:
                step = min(remaining, _SHRED_CHUNK)
                handle.write(os.urandom(step))
                remaining -= step
            handle.flush()
            os.fsync(handle.fileno())
    except OSError:  # pragma: no cover - best effort
        pass
    path.unlink(missing_ok=True)


def _shred_tree(folder: Path) -> None:
    for path in sorted(folder.rglob("*")):
        if path.is_file():
            _shred(path)
    shutil.rmtree(folder, ignore_errors=True)


def _abandoned(path: Path) -> bool:
    try:
        age = time.time() - path.stat().st_mtime
    except OSError:  # pragma: no cover - it went away while we looked
        return False
    return age > ABANDONED_AFTER.total_seconds()


def _sweep_scratch(root: Path) -> None:
    """Destroy what a backup that died mid-way left: a plain database, a plain vault archive.

    The run that made them cleans up after itself in a ``finally`` — which a power cut does
    not run. They were left in `%TEMP%` for ever; here the next backup finds them.
    """
    if not root.is_dir():
        return
    for leftover in root.iterdir():
        if leftover.is_dir() and _abandoned(leftover):
            log.warning("backup.scratch_swept", folder=leftover.name)
            _shred_tree(leftover)


# ------------------------------------------------------------------------ whole, or not at all


def _write_whole(target: Path, data: bytes, proof: Callable[[bytes], None]) -> None:
    """Write ``data`` so that ``target`` holds all of it, proved — or does not exist.

    The order is the point. The bytes go to a temporary name and are forced to the disk. They
    are then read back **from that file** and handed to ``proof``, so what is trusted is what
    the file holds rather than what was handed to ``write``. Only then does the file take its
    name, in one rename. Anything that goes wrong on the way leaves no file under either name.
    """
    part = target.with_name(target.name + PART)
    try:
        with part.open("wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        proof(part.read_bytes())
        os.replace(part, target)
    except BaseException:
        with contextlib.suppress(OSError):
            part.unlink(missing_ok=True)
        raise


def _same_as(data: bytes, target: Path) -> Callable[[bytes], None]:
    """The proof for a file that is not encrypted: it holds exactly what was written."""

    def proof(kept: bytes) -> None:
        if kept != data:
            raise BackupError(
                f"{target.name} was written, but the file holds {len(kept)} of its "
                f"{len(data)} bytes, so it was not kept. Check the disk it is on."
            )

    return proof


def _opens_as(label: str, target: Path) -> Callable[[bytes], None]:
    """The proof for an artefact: it decrypts under the name a restore will know it by."""

    def proof(kept: bytes) -> None:
        try:
            secret_box.decrypt(kept, table="backup", column=label, row=target.name)
        except VaultError as exc:
            raise BackupError(
                f"{target.name} was written and then could not be opened again, so it was "
                "not kept. Nothing took its name; the next backup starts from the beginning."
            ) from exc

    return proof


def _seal(source: Path, target: Path, *, label: str) -> int:
    """Encrypt ``source`` to ``target`` with the vault key, then shred ``source``."""
    blob = secret_box.encrypt(source.read_bytes(), table="backup", column=label, row=target.name)
    assert blob is not None
    _shred(source)
    _write_whole(target, blob, _opens_as(label, target))
    return len(blob)


def kind_of(path: Path) -> str | None:
    """What the list of copies shows a file as, by its name alone — or ``None``, not at all.

    A file still being written ends in ``.part``, so it is neither of the things below and
    is not shown; neither is anybody's own file that happens to live in the folder.
    """
    if path.name.endswith(SUFFIX):
        return "database" if path.name.startswith("app-") else "vault"
    if path.name.startswith("key-") and path.suffix == ".json" and _stamp_of(path) is not None:
        return "key"
    return None


# ------------------------------------------------------------------------------------ the key


def _wrapped_key() -> dict:
    """The vault key as it is stored: wrapped by the passphrase, never the key itself."""
    with session_scope() as session:
        row = session.get(SettingRow, SETTINGS_KEY)
        if row is None or not row.value:
            raise BackupError(
                "The vault has no stored key to write beside the backup, and a backup that "
                "cannot be opened without this database is not one. Nothing was written."
            )
        return dict(row.value)


def key_file_beside(source: Path) -> Path | None:
    """The key file that opens ``source``: its own, or else the newest one in its folder.

    Its own is the one with the same stamp. A set written before key files existed has none,
    and neither does one whose key was not copied with it; the data key has never been
    changed, so the newest key file of the installation opens those too. ``None`` when the
    folder holds no key file at all — the caller then has only the live vault to ask.
    """
    stamp = _stamp_of(source)
    if stamp is not None:
        own = source.with_name(f"key-{stamp}.json")
        if own.is_file():
            return own
    keys = sorted(
        path
        for path in source.parent.glob("key-*.json")
        if path.is_file() and _stamp_of(path) is not None
    )
    return keys[-1] if keys else None


def _box_from(key_file: Path, passphrase: str) -> SecretBox:
    """A box of its own, opened from a key file — the live vault is neither read nor opened."""
    try:
        wrapped = WrappedKey.from_dict(json.loads(key_file.read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise BackupError(
            f"{key_file.name} is not a key file this app wrote. The one that opens a backup "
            "is the key-YYYYMMDD-HHMMSS.json written beside it."
        ) from exc
    box = SecretBox()
    # The recovery key — the vault key an older installation chose — or an owner's password
    # (D112): the key file carries the owners' copies of the vault's key with it.
    box.unlock(unwrap_with_anything(wrapped, passphrase or ""))
    return box


# ----------------------------------------------------------------------------------- writing


def run_backup(*, keep: int = 14) -> dict:
    settings = get_settings()
    settings.ensure_dirs()

    if not secret_box.unlocked:
        # Never downgrade to plaintext to keep a schedule. Say so instead.
        log.warning("backup.skipped_locked")
        return _declined(
            "The vault is locked, so a backup could only have been written in plaintext. "
            "Unlock the app and run it again."
        )

    directory = folder()
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        # The second disk, unplugged. A fact about the machine, not about this task.
        log.error("backup.folder_unreachable", folder=str(directory), error=str(exc)[:200])
        return _declined(
            f"The backup folder {directory} is not there and could not be made "
            f"({exc.strerror or exc}). If it is on another disk, connect it; the next backup "
            "is tried on schedule."
        )

    wrapped = _wrapped_key()
    stamp = _stamp(utcnow())
    key_target = directory / f"key-{stamp}.json"
    db_target = directory / f"app-{stamp}.db{SUFFIX}"
    vault_target = directory / f"vault-{stamp}.zip{SUFFIX}"

    scratch_root = settings.data_dir / SCRATCH
    _sweep_scratch(scratch_root)
    scratch_root.mkdir(parents=True, exist_ok=True)
    scratch = Path(tempfile.mkdtemp(prefix=f"{stamp}-", dir=scratch_root))
    sealed: list[Path] = []
    try:
        # The key first, so that no artefact ever has its name before the key that opens it
        # is beside it.
        key_bytes = json.dumps(wrapped, indent=2, sort_keys=True).encode("utf-8")
        _write_whole(key_target, key_bytes, _same_as(key_bytes, key_target))

        raw_db = scratch / f"app-{stamp}.db"
        with get_engine().connect() as connection:
            quoted = raw_db.as_posix().replace("'", "''")
            connection.exec_driver_sql(f"VACUUM INTO '{quoted}'")
        db_bytes = _seal(raw_db, db_target, label="database")
        sealed.append(db_target)

        raw_vault = Path(
            shutil.make_archive(str(scratch / f"vault-{stamp}"), "zip", root_dir=settings.vault_dir)
        )
        vault_bytes = _seal(raw_vault, vault_target, label="vault")
        sealed.append(vault_target)
    except OSError as exc:
        _forget_a_key_with_nothing_to_open(key_target, sealed)
        if exc.errno == errno.ENOSPC:
            log.error("backup.no_room", folder=str(directory), error=str(exc)[:200])
            return _declined(
                f"There is no room to write a backup: the disk holding "
                f"{exc.filename or directory} is full. Free some space; the next backup is "
                "tried on schedule."
            )
        raise BackupError(f"The backup could not be written to {directory}: {exc}") from exc
    except BaseException:
        _forget_a_key_with_nothing_to_open(key_target, sealed)
        raise
    finally:
        _shred_tree(scratch)

    removed = _prune(directory, keep)
    log.info(
        "backup.done",
        db=db_target.name,
        vault=vault_target.name,
        key=key_target.name,
        pruned=removed,
    )
    return {
        "skipped": False,
        "database": str(db_target),
        "database_bytes": db_bytes,
        "vault_archive": str(vault_target),
        "vault_bytes": vault_bytes,
        "key_file": str(key_target),
        "pruned": removed,
        "encrypted": True,
        "note": (
            "Both files are encrypted with the vault key, and the key file beside them is "
            "that key, wrapped: the three open with your vault passphrase, on this machine "
            "or another, with or without this database. Copy the folder to another disk. "
            "Restore with: tgsell backup --restore <file>"
        ),
    }


def _forget_a_key_with_nothing_to_open(key_target: Path, sealed: list[Path]) -> None:
    """A run that sealed nothing takes its key file with it.

    An artefact that was sealed and proved stays, with its key — half a set is still the
    ledger. A key file alone opens nothing, and one an hour would be left by a disk that
    stays full.
    """
    if not sealed:
        with contextlib.suppress(OSError):
            key_target.unlink(missing_ok=True)


# --------------------------------------------------------------------------------- restoring


def restore_file(
    source: Path,
    target: Path,
    *,
    key_file: Path | None = None,
    passphrase: str | None = None,
) -> Path:
    """Decrypt one backup artefact. The other half of the door.

    With ``key_file``, the key comes from that file and the passphrase, in a box of its own:
    no database is read and the live vault is neither needed nor opened. That is the path for
    the day the database is what was lost (**W1**). Without one, the open vault is used, as
    it always was.

    Deliberately writes to a path the caller names rather than back over the live data: a
    restore should be inspected before it replaces anything (OPERATIONS §5).
    """
    # With no key file the open vault is the key; locked, it says so itself when asked.
    box = secret_box if key_file is None else _box_from(key_file, passphrase or "")

    label = "database" if source.name.startswith("app-") else "vault"
    try:
        plain = box.decrypt(source.read_bytes(), table="backup", column=label, row=source.name)
    except VaultError as exc:
        # Each artefact is sealed to its own file name, so one that was renamed does not open.
        # "Wrong key" is the other reading, and on a disaster day it sends people the wrong way.
        raise VaultError(
            f"{source.name} did not open. A backup opens only under the name it was written "
            "with — app-YYYYMMDD-HHMMSS.db.enc or vault-YYYYMMDD-HHMMSS.zip.enc — and with a "
            "key file of the same installation. If it was renamed, give it its name back."
        ) from exc
    if plain is None:
        raise VaultError(f"{source.name} is empty, so there is nothing in it to restore.")

    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        _write_whole(target, plain, _same_as(plain, target))
    except OSError as exc:
        raise BackupError(f"The restored file could not be written to {target}: {exc}") from exc
    log.info("backup.restored", source=source.name, target=str(target))
    return target


# ----------------------------------------------------------------------------------- pruning


def _remove(path: Path) -> int:
    try:
        path.unlink()
    except OSError:  # pragma: no cover
        return 0
    return 1


def _prune(directory: Path, keep: int) -> int:
    """Keep the newest ``keep`` sets, each of them whole, and sweep what dead runs left.

    By stamp, not by kind: the database, the vault archive and the key file of one backup go
    together or stay together. It counted each kind on its own, by file time, which keeps the
    same sets only for as long as every backup wrote all its files — and a database kept
    without the key that opens it is not kept. A plain file left from before backups were
    encrypted carries a stamp too, so it is pruned on the same schedule as it always was.

    Anything else in the folder is somebody's own file and is left alone.
    """
    removed = 0
    members: dict[str, list[Path]] = {}
    for path in directory.iterdir():
        if not path.is_file():
            continue
        if path.name.endswith(PART):
            if _abandoned(path):
                removed += _remove(path)
            continue
        stamp = _stamp_of(path)
        if stamp is not None:
            members.setdefault(stamp, []).append(path)

    def opens_something(files: list[Path]) -> bool:
        return any(not path.name.startswith("key-") for path in files)

    sets = sorted((stamp for stamp, files in members.items() if opens_something(files)))
    # At least one, whatever was asked: a prune must never delete the backup just written.
    kept = set(sets[-max(1, keep) :])
    for stamp, files in members.items():
        if stamp in kept:
            continue
        for path in files:
            # A key file with nothing beside it is either a dead run's, or a backup that is
            # being written by another process this very second. Only the first is ours.
            if not opens_something(files) and not _abandoned(path):
                continue
            removed += _remove(path)
    return removed


# ----------------------------------------------------------------------------------- reading


@dataclass(frozen=True, slots=True)
class Folder:
    """The backup folder as it stands, read and never written (the bell's source)."""

    path: Path
    reachable: bool
    problem: str = ""
    newest_at: datetime | None = None
    newest_set_bytes: int = 0


def look(directory: Path | None = None) -> Folder:
    """When the newest encrypted artefact was written, and how big its set is.

    Asked of the folder rather than of anything this app remembers, so that every way a
    backup can fail to arrive — a locked vault, a full disk, an unplugged one, a task that
    died, a switch left off — reads the same: the newest file is old, or there is none.
    """
    directory = folder() if directory is None else directory
    try:
        members = [
            (path, path.stat())
            for path in directory.iterdir()
            if path.is_file() and _stamp_of(path) is not None
        ]
    except OSError as exc:
        # Not there, not a folder, not readable: one answer, in the system's own words.
        return Folder(path=directory, reachable=False, problem=exc.strerror or str(exc))
    artefacts = [(path, stat) for path, stat in members if path.name.endswith(SUFFIX)]
    if not artefacts:
        return Folder(path=directory, reachable=True)
    newest, written = max(artefacts, key=lambda item: item[1].st_mtime)
    stamp = _stamp_of(newest)
    return Folder(
        path=directory,
        reachable=True,
        newest_at=datetime.fromtimestamp(written.st_mtime, tz=UTC),
        newest_set_bytes=sum(stat.st_size for path, stat in members if _stamp_of(path) == stamp),
    )
