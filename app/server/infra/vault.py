"""The credential vault: one immutable directory per account.

**Files never move; state moves in the database.** The predecessor encoded state in
folder names (``active/``, ``2fa/``, ``keep/``, ``Sold/``), which is the root cause of
its orphan, country and status findings, and of a move-with-rollback path in every
transition. Here the path derives from the phone and never changes:

    data/vault/accounts/<phone>/
        account.session      # the live credential
        sidecar.json         # the original, verbatim, never rewritten
        credential.enc       # canonical {dc_id, auth_key, api_id, api_hash}, encrypted

Every write is temp-file + fsync + atomic rename, so a crash leaves a whole file or no
file — never a torn one.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

from ..config import Settings, get_settings
from ..domain.errors import VaultError

SESSION_NAME = "account.session"
SIDECAR_NAME = "sidecar.json"
CREDENTIAL_NAME = "credential.enc"
PHOTO_NAME = "photo.jpg"


@dataclass(frozen=True, slots=True)
class StoredPair:
    directory: Path
    session_path: Path
    sidecar_path: Path
    created: bool = False
    """Whether this copy made the account's folder. A caller that has to undo the copy may
    remove a folder it made, and no other: one that was already there is somebody's — an
    account's row points at it (review I8)."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


#: How long to keep retrying a rename that Windows refuses because something else has the
#: file open for a moment. See :func:`_replace`.
REPLACE_RETRIES = 5
REPLACE_BACKOFF_S = 0.05


def _replace(tmp: Path, target: Path) -> None:
    """``os.replace`` with a short retry, because Windows is not POSIX here.

    On POSIX a rename over an open file always succeeds. On Windows it raises
    ``PermissionError`` (``WinError 32``) if *anything* holds a handle to the target — an
    antivirus scanner, the search indexer, or a handle the OS has not finished releasing.
    The operation is still atomic; it just occasionally has to be asked twice. Retrying a
    handful of times over a quarter of a second turns a spurious failure into a pause, and
    a genuine one still raises with the original error.
    """
    for attempt in range(REPLACE_RETRIES):
        try:
            os.replace(tmp, target)
            return
        except PermissionError:
            if attempt == REPLACE_RETRIES - 1:
                raise
            time.sleep(REPLACE_BACKOFF_S * (attempt + 1))


def atomic_write_bytes(target: Path, data: bytes) -> None:
    """Temp + fsync + rename, with the directory fsynced too."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".tmp")
    with tmp.open("wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    _replace(tmp, target)
    _fsync_dir(target.parent)


def atomic_copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".tmp")
    shutil.copy2(source, tmp)
    with tmp.open("rb+") as handle:
        os.fsync(handle.fileno())
    _replace(tmp, target)
    _fsync_dir(target.parent)


def _fsync_dir(path: Path) -> None:
    """Directory entries need their own fsync to survive a power loss."""
    try:
        fd = os.open(path, os.O_RDONLY)
    except (OSError, AttributeError):  # pragma: no cover - Windows often refuses
        return
    try:
        os.fsync(fd)
    except OSError:  # pragma: no cover - not supported on all filesystems
        pass
    finally:
        os.close(fd)


class Vault:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    # --- layout ------------------------------------------------------------
    def account_dir(self, phone: str) -> Path:
        return self.settings.accounts_dir / phone

    def session_path(self, phone: str) -> Path:
        return self.account_dir(phone) / SESSION_NAME

    def sidecar_path(self, phone: str) -> Path:
        return self.account_dir(phone) / SIDECAR_NAME

    def credential_path(self, phone: str) -> Path:
        return self.account_dir(phone) / CREDENTIAL_NAME

    def photo_path(self, phone: str) -> Path:
        """The account's own profile photo, cached beside its session.

        A picture belongs in a file, not in a column that every list query reads. It is
        also derived data: deleting it costs a re-verification, nothing more.
        """
        return self.account_dir(phone) / PHOTO_NAME

    def exists(self, phone: str) -> bool:
        return self.session_path(phone).is_file() and self.sidecar_path(phone).is_file()

    # --- writes ------------------------------------------------------------
    def store_pair(self, phone: str, *, session_src: Path, sidecar_src: Path) -> StoredPair:
        """Copy a pair in. Rolls the whole directory back if either half fails (I1)."""
        directory = self.account_dir(phone)
        created = not directory.exists()
        try:
            atomic_copy(session_src, self.session_path(phone))
            atomic_copy(sidecar_src, self.sidecar_path(phone))
        except OSError as exc:
            if created:
                shutil.rmtree(directory, ignore_errors=True)
            raise VaultError(f"Could not store the pair for {phone}: {exc}") from exc

        # Nothing is read back. Both stored files were opened again here for a hash of each
        # that no caller looked at: two more reads for every pair of an import (D264). Who
        # needs a file's hash asks for it (:func:`sha256_file`), as the archive does.
        return StoredPair(
            directory=directory,
            session_path=self.session_path(phone),
            sidecar_path=self.sidecar_path(phone),
            created=created,
        )

    def store_credential(self, phone: str, blob: bytes) -> Path:
        path = self.credential_path(phone)
        atomic_write_bytes(path, blob)
        return path

    def quarantine(self, reason: str, source: Path, *, label: str | None = None) -> Path:
        """Copy a broken artefact somewhere visible. Nothing is ever deleted here."""
        target_dir = self.settings.quarantine_dir / reason
        target = target_dir / (label or source.name)
        counter = 1
        while target.exists():
            target = target_dir / f"{target.stem}.{counter}{target.suffix}"
            counter += 1
        atomic_copy(source, target)
        return target

    def remove_account_dir(self, phone: str) -> None:
        """Used only to undo a failed import. Never part of normal operation."""
        shutil.rmtree(self.account_dir(phone), ignore_errors=True)

    # --- checks ------------------------------------------------------------
    def is_inside_vault(self, path: Path) -> bool:
        try:
            path.resolve().relative_to(self.settings.data_dir)
            return True
        except ValueError:
            return False
