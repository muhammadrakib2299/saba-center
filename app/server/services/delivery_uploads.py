"""Deliveries that arrive in pieces: a folder of 100,000 accounts, or a ZIP of gigabytes (D198).

A delivery used to be one request: one ZIP, or every file of a selection in one multipart form,
read whole into memory and zipped again there. That held a few thousand accounts. The owner,
2026-11-20: *"user upload at time 1- 100000 acounts files, so that url capbable to imports and
also it will be must be too much faster"*. Three things stood in the way: a form takes at most
1,000 files (Starlette's ``max_files``), one request of gigabytes is lost whole when a line
drops, and a delivery read whole into memory does not scale.

So a delivery now arrives in pieces:

1. :func:`create` opens it -- ``upl_<32 hex>``, a folder under ``deliveries/receiving/``, bound
   to the key or the person that opened it. Nobody else may add to it, read it or close it, and
   to anybody else it does not exist.
2. Pieces, of one of two kinds:

   * **files** -- a folder's ``.session`` and ``.json`` files, a few hundred per request
     (:func:`add_files`), each written to disk as it arrives under its own relative path. The
     same path sent twice -- a batch retried after a lost answer -- is the same file again, not
     a second one;
   * **zip** -- one archive in chunks at stated offsets (:func:`append_zip`). A chunk at any
     offset but the end is refused with how far the server has got, so a dropped line resumes
     where it stopped instead of starting over.

3. :func:`finish` checks what arrived and makes it an ordinary incoming delivery under
   ``incoming/<del_…>/``, which waits on the Imports page for a person to accept it, as every
   delivery from another device does. A folder's files stay files (``layout: files``): nothing
   is zipped again, and accepting them links them into the import's working folder at once
   (``incoming_deliveries``).

**Limits**, per delivery: 250,000 account files and 8 GB; a session file at most 16 MB and a
sidecar 1 MB; a piece at most 64 MB and 500 files. Nothing is written that would leave the disk
with less than 2 GB free. A delivery left unfinished for a day is removed.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO

from ..domain.errors import ConflictError, NotFoundError, ValidationError
from ..infra.db import utcnow
from ..infra.logging import get_logger
from . import incoming_deliveries

log = get_logger("delivery_uploads")

#: The account-file limits are the large delivery's, kept in one place (`incoming_deliveries`):
#: what may arrive here is what may be staged and accepted there.
MAX_FILES = incoming_deliveries.MAX_ACCOUNT_FILES
MAX_SESSION_BYTES = incoming_deliveries.MAX_SESSION_BYTES
MAX_JSON_BYTES = incoming_deliveries.MAX_JSON_BYTES
MAX_BYTES = 8 * 1024**3
#: One request: a ZIP chunk, or a batch of files. Below Cloudflare's 100 MB request limit, so
#: nothing changes the day the site goes behind it (D195).
MAX_PIECE_BYTES = 64 * 1024**2
MAX_FILES_PER_PIECE = 500
#: What the disk keeps free whatever arrives: the database, the backups and the vault live on it.
FREE_FLOOR_BYTES = 2 * 1024**3
#: Deliveries a key or a person may have open at once.
MAX_OPEN_PER_OWNER = 5
ABANDONED_AFTER_SECONDS = 24 * 3600

KINDS = ("files", "zip")

_UPLOAD_ID = re.compile(r"upl_[0-9a-f]{32}")
_WINDOWS_RESERVED = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{n}" for n in range(1, 10)}
    | {f"LPT{n}" for n in range(1, 10)}
)
_NOISE = frozenset({".ds_store", "thumbs.db", "desktop.ini"})
_MAX_DEPTH = 8
_MAX_PART = 120

#: One lock per open delivery: four batches of one folder arrive at once, and the running
#: totals that hold the limits must not be read and written by two of them together.
_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def receiving_root() -> Path:
    root = incoming_deliveries.staging_root() / "receiving"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _lock_for(upload_id: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(upload_id, threading.Lock())


def safe_relative(name: str) -> PurePosixPath | None:
    """The path a file may be kept under inside a delivery, or None for one that may not.

    Folders are kept -- the importer pairs a session with its sidecar by folder and name, and a
    delivery sorted by country may hold the same number twice. Refused: anything absolute, with
    a drive, climbing out with ``..``, deeper than eight folders, a part longer than 120
    characters, a control character, a name Windows reserves (the same delivery may land on a
    PC), a hidden file, and anything but a ``.session`` or a ``.json``.
    """
    if not name or any(ord(char) < 32 for char in name) or ":" in name:
        return None
    raw = PurePosixPath(name.replace("\\", "/"))
    if raw.is_absolute():
        return None
    parts = [part for part in raw.parts if part not in ("", ".")]
    if not parts or len(parts) > _MAX_DEPTH or ".." in parts:
        return None
    for part in parts:
        if len(part) > _MAX_PART or part.endswith((" ", ".")):
            return None
        if part.split(".")[0].upper() in _WINDOWS_RESERVED:
            return None
    leaf = parts[-1]
    if leaf.startswith(".") or leaf.lower() in _NOISE:
        return None
    if not leaf.lower().endswith((".session", ".json")):
        return None
    return PurePosixPath(*parts)


def _cap_for(rel: PurePosixPath) -> int:
    return MAX_SESSION_BYTES if rel.name.lower().endswith(".session") else MAX_JSON_BYTES


def _free_bytes(path: Path) -> int:
    return shutil.disk_usage(path).free


def _room_for(path: Path, size: int) -> None:
    if _free_bytes(path) - size < FREE_FLOOR_BYTES:
        raise ValidationError(
            "The server is short of disk space for this delivery. Try again later, or send a "
            "smaller one.",
            code="delivery.no_room",
            http_status=507,
        )


@dataclass
class _Upload:
    upload_id: str
    folder: Path
    meta: dict[str, Any]

    @property
    def meta_file(self) -> Path:
        return self.folder / "upload.json"

    def save(self) -> None:
        self.meta["updated_at"] = utcnow().isoformat()
        temporary = self.meta_file.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.meta, indent=2), encoding="utf-8")
        os.replace(temporary, self.meta_file)


def _load(upload_id: str, owner: str) -> _Upload:
    """The open delivery ``upload_id`` of ``owner``. Someone else's, a finished one, a made-up id
    and a shape that is not ours are one answer: there is no such delivery."""
    missing = NotFoundError("There is no open delivery with that id.", code="delivery.not_found")
    if not _UPLOAD_ID.fullmatch(upload_id or ""):
        raise missing
    folder = receiving_root() / upload_id
    meta_file = folder / "upload.json"
    if not meta_file.is_file():
        raise missing
    try:
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise missing from None
    if not secrets.compare_digest(str(meta.get("owner", "")), owner):
        raise missing
    return _Upload(upload_id=upload_id, folder=folder, meta=meta)


def _public(upload: _Upload) -> dict[str, Any]:
    meta = upload.meta
    return {
        "upload_id": upload.upload_id,
        "kind": meta["kind"],
        "note": meta.get("note", ""),
        "files": meta.get("files", 0),
        "bytes": meta.get("bytes", 0),
        "sessions": meta.get("sessions", 0),
        "jsons": meta.get("jsons", 0),
        "created_at": meta.get("created_at"),
        "updated_at": meta.get("updated_at"),
        "limits": {
            "max_files": MAX_FILES,
            "max_bytes": MAX_BYTES,
            "max_piece_bytes": MAX_PIECE_BYTES,
            "max_files_per_piece": MAX_FILES_PER_PIECE,
        },
    }


def sweep_abandoned(now: float | None = None) -> int:
    """Remove deliveries nobody has added to for a day. Returns how many went."""
    current = time.time() if now is None else now
    removed = 0
    for folder in receiving_root().iterdir():
        if not (folder.is_dir() and _UPLOAD_ID.fullmatch(folder.name)):
            continue
        meta_file = folder / "upload.json"
        try:
            touched = meta_file.stat().st_mtime if meta_file.exists() else folder.stat().st_mtime
        except OSError:
            continue
        if current - touched > ABANDONED_AFTER_SECONDS:
            shutil.rmtree(folder, ignore_errors=True)
            with _locks_guard:
                _locks.pop(folder.name, None)
            removed += 1
    if removed:
        log.info("delivery_upload.swept", removed=removed)
    return removed


def _open_count(owner: str) -> int:
    count = 0
    for meta_file in receiving_root().glob("upl_*/upload.json"):
        try:
            if json.loads(meta_file.read_text(encoding="utf-8")).get("owner") == owner:
                count += 1
        except (OSError, ValueError):
            continue
    return count


def create(
    *,
    kind: str,
    note: str | None,
    owner: str,
    sender: str,
    sender_ip: str = "",
    filename: str | None = None,
    hub: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Open a delivery that will arrive in pieces. ``filename`` is the ZIP's own name, shown
    on the Imports page; only its last part is kept."""
    if kind not in KINDS:
        raise ValidationError("A delivery is either 'files' or 'zip'.", code="delivery.kind")
    sweep_abandoned()
    if _open_count(owner) >= MAX_OPEN_PER_OWNER:
        raise ConflictError(
            f"At most {MAX_OPEN_PER_OWNER} deliveries may be open at once. Finish or cancel one.",
            code="delivery.too_many_open",
        )
    _room_for(receiving_root(), 0)
    upload_id = f"upl_{secrets.token_hex(16)}"
    folder = receiving_root() / upload_id
    folder.mkdir(parents=True)
    now = utcnow().isoformat()
    upload = _Upload(
        upload_id=upload_id,
        folder=folder,
        meta={
            "kind": kind,
            "note": (note or "").strip()[:200],
            "owner": owner,
            "sender": sender,
            "sender_ip": sender_ip,
            "created_at": now,
            "files": 0,
            "bytes": 0,
            "sessions": 0,
            "jsons": 0,
            "filename": PurePosixPath((filename or "").replace("\\", "/")).name[:120] or None,
            # Whose it is, when a key tied to a client opened it (D234): settled now, from the
            # key's own row, and carried into the delivery it becomes.
            "hub": hub,
        },
    )
    upload.save()
    log.info("delivery_upload.opened", upload_id=upload_id, kind=kind, sender=sender)
    return _public(upload)


def status(upload_id: str, *, owner: str) -> dict[str, Any]:
    return _public(_load(upload_id, owner))


def cancel(upload_id: str, *, owner: str) -> None:
    upload = _load(upload_id, owner)
    with _lock_for(upload_id):
        shutil.rmtree(upload.folder, ignore_errors=True)
    with _locks_guard:
        _locks.pop(upload_id, None)
    log.info("delivery_upload.cancelled", upload_id=upload_id)


@dataclass(frozen=True)
class IncomingFile:
    """One file of a batch: where the sender says it belongs, and its bytes."""

    name: str
    stream: BinaryIO


def add_files(upload_id: str, files: Iterable[IncomingFile], *, owner: str) -> dict[str, Any]:
    """Keep a batch of a folder's files. Returns what was kept, what was set aside and why, and
    the delivery's totals so far."""
    upload = _load(upload_id, owner)
    if upload.meta["kind"] != "files":
        raise ConflictError("This delivery takes a ZIP, not files.", code="delivery.kind")
    batch = list(files)
    if len(batch) > MAX_FILES_PER_PIECE:
        raise ValidationError(
            f"Send at most {MAX_FILES_PER_PIECE} files in one request.", code="delivery.piece"
        )
    kept = repeated = 0
    skipped: list[dict[str, str]] = []
    root = upload.folder / "files"
    # One look at the disk for the whole batch, which the request's size already bounds.
    _room_for(upload.folder, MAX_PIECE_BYTES)
    with _lock_for(upload_id):
        upload = _load(upload_id, owner)  # the totals as the last batch left them
        for item in batch:
            rel = safe_relative(item.name)
            if rel is None:
                skipped.append({"name": item.name[:200], "reason": "not an account file"})
                continue
            target = root.joinpath(*rel.parts)
            existed = target.exists()
            previous = target.stat().st_size if existed else 0
            if not existed and upload.meta["files"] >= MAX_FILES:
                raise ValidationError(
                    f"A delivery holds at most {MAX_FILES:,} files. Finish this one and send the "
                    "rest as another.",
                    code="delivery.too_many_files",
                    http_status=413,
                )
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name(f".{target.name}.{secrets.token_hex(4)}.part")
            written = _copy_capped(item.stream, temporary, cap=_cap_for(rel))
            if written is None:
                temporary.unlink(missing_ok=True)
                skipped.append({"name": item.name[:200], "reason": "too large for an account file"})
                continue
            if written == 0:
                temporary.unlink(missing_ok=True)
                skipped.append({"name": item.name[:200], "reason": "empty"})
                continue
            if upload.meta["bytes"] - previous + written > MAX_BYTES:
                temporary.unlink(missing_ok=True)
                raise ValidationError(
                    f"A delivery holds at most {MAX_BYTES // 1024**3} GB. Finish this one and "
                    "send the rest as another.",
                    code="delivery.too_large",
                    http_status=413,
                )
            os.replace(temporary, target)
            upload.meta["bytes"] += written - previous
            if existed:
                repeated += 1
            else:
                kept += 1
                upload.meta["files"] += 1
                if rel.name.lower().endswith(".session"):
                    upload.meta["sessions"] += 1
                else:
                    upload.meta["jsons"] += 1
        upload.save()
    return {"kept": kept, "repeated": repeated, "skipped": skipped, **_public(upload)}


def _copy_capped(source: BinaryIO, target: Path, *, cap: int) -> int | None:
    """Copy ``source`` to ``target``; the bytes written, or None once more than ``cap`` came."""
    written = 0
    with open(target, "wb") as out:
        while True:
            chunk = source.read(1024 * 1024)
            if not chunk:
                return written
            written += len(chunk)
            if written > cap:
                return None
            out.write(chunk)


def zip_path(upload: _Upload) -> Path:
    return upload.folder / "delivery.zip"


def append_zip(upload_id: str, *, offset: int, chunk: bytes, owner: str) -> dict[str, Any]:
    """Add ``chunk`` at ``offset`` of the delivery's ZIP. Any offset but the end of what has
    arrived is refused with that end (``received``), which is where a sender resumes."""
    upload = _load(upload_id, owner)
    if upload.meta["kind"] != "zip":
        raise ConflictError("This delivery takes files, not a ZIP.", code="delivery.kind")
    if len(chunk) > MAX_PIECE_BYTES:
        raise ValidationError(
            f"Send at most {MAX_PIECE_BYTES // 1024**2} MB in one request.", code="delivery.piece"
        )
    with _lock_for(upload_id):
        path = zip_path(upload)
        received = path.stat().st_size if path.exists() else 0
        if offset != received:
            raise ConflictError(
                "That piece does not start where the delivery has got to.",
                code="delivery.offset",
                details={"received": received},
            )
        if received + len(chunk) > MAX_BYTES:
            raise ValidationError(
                f"A delivery holds at most {MAX_BYTES // 1024**3} GB.",
                code="delivery.too_large",
                http_status=413,
            )
        _room_for(upload.folder, len(chunk))
        with open(path, "ab") as out:
            out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
        upload = _load(upload_id, owner)
        upload.meta["bytes"] = received + len(chunk)
        upload.save()
    return {"received": received + len(chunk), **_public(upload)}


def finish(upload_id: str, *, owner: str) -> dict[str, Any]:
    """Close the delivery and stage it for a person to accept: the manifest of the incoming
    delivery it became."""
    upload = _load(upload_id, owner)
    with _lock_for(upload_id):
        upload = _load(upload_id, owner)
        if upload.meta["kind"] == "zip":
            path = zip_path(upload)
            if not path.is_file() or path.stat().st_size == 0:
                raise ValidationError("Nothing has arrived for this delivery yet.")
            manifest = incoming_deliveries.stage_incoming_file(
                path,
                filename=upload.meta.get("filename") or "delivery.zip",
                note=upload.meta.get("note"),
                sender=upload.meta.get("sender", "operator"),
                sender_ip=upload.meta.get("sender_ip", ""),
                hub=upload.meta.get("hub"),
            )
        else:
            root = upload.folder / "files"
            if upload.meta.get("files", 0) == 0 or not root.is_dir():
                raise ValidationError("No account files have arrived for this delivery yet.")
            manifest = incoming_deliveries.stage_incoming_folder(
                root,
                note=upload.meta.get("note"),
                sender=upload.meta.get("sender", "operator"),
                sender_ip=upload.meta.get("sender_ip", ""),
                hub=upload.meta.get("hub"),
            )
        shutil.rmtree(upload.folder, ignore_errors=True)
    with _locks_guard:
        _locks.pop(upload_id, None)
    log.info(
        "delivery_upload.finished",
        upload_id=upload_id,
        delivery_id=manifest["id"],
        files=manifest["file_count"],
    )
    return manifest
