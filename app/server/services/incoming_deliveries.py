"""Incoming account deliveries service for WiFi and API uploads.

Deliveries sent by remote partners or friends over the local network via API key
are staged into `deliveries/incoming/{delivery_id}/` with their note and metadata.
They do NOT import automatically; they wait on the Imports page until the operator
accepts them. When accepted, files are extracted and passed to the atomic import pipeline.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
import uuid
import zipfile
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..domain.errors import NotFoundError, ValidationError
from ..domain.states import TaskState
from ..infra.db import utcnow
from ..infra.logging import get_logger
from ..infra.models import Task

log = get_logger("incoming_deliveries")

#: The largest delivery accepted **in one request**, as uploaded and as extracted. A session file
#: is tens of kilobytes and a sidecar one; 256 MB is several thousand accounts. Without a ceiling
#: one request — from a key handed to a friend, through a public tunnel — could fill the memory
#: (the upload is read whole) or the disk (a zip of zeros expands a thousandfold). A larger
#: delivery arrives in pieces instead (`delivery_uploads`, D198) and is held to the limits below.
MAX_DELIVERY_BYTES = 256 * 1024 * 1024
MAX_EXTRACTED_BYTES = 1024 * 1024 * 1024

#: A delivery that arrived in pieces (D198): up to 250,000 account files — 100,000 accounts and
#: room to spare —, each no larger than an account file can be, expanding to at most 16 GB, and
#: none compressed more than a thousandfold (a file of zeros, not an account).
MAX_ACCOUNT_FILES = 250_000
MAX_SESSION_BYTES = 16 * 1024**2
MAX_JSON_BYTES = 1024**2
LARGE_EXTRACTED_BYTES = 16 * 1024**3
MAX_COMPRESSION_RATIO = 1000

#: Exactly what :func:`stage_incoming_delivery` mints. The id arrives in a URL and is joined
#: to a path that is then deleted with ``rmtree``: on Windows ``..%5C..%5Cdata`` decodes to a
#: backslash path that walked out of ``incoming/`` and took the data folder with it.
_DELIVERY_ID = re.compile(r"del_\d{8}_\d{6}_[0-9a-f]{6}")

#: The folder an accepted delivery is extracted into, under :func:`staging_root`.
_UPLOAD_DIR = re.compile(r"upload_(del_\d{8}_\d{6}_[0-9a-f]{6})")

#: Accepting twice — a double click, two tabs — would extract twice and queue two imports.
_accept_lock = threading.Lock()

_NOISE = {".ds_store", "thumbs.db", "desktop.ini"}


def staging_root() -> Path:
    """Where this app keeps the plaintext it is about to import: ``deliveries/`` beside the
    data folder. An accepted upload is extracted to ``upload_<id>/`` under it, a ``.zip`` the
    operator imports directly to ``extracted_zips/<name>/``, and the archives still waiting to
    be accepted sit in ``incoming/<id>/``."""
    return get_settings().data_dir.parent / "deliveries"


def get_incoming_dir() -> Path:
    d = staging_root() / "incoming"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _delivery_dir(delivery_id: str) -> Path:
    if not _DELIVERY_ID.fullmatch(delivery_id or ""):
        raise NotFoundError(f"Incoming delivery '{delivery_id}' not found.")
    return get_incoming_dir() / delivery_id


def account_members(
    zf: zipfile.ZipFile, *, large: bool = False
) -> list[tuple[zipfile.ZipInfo, PurePosixPath]]:
    """The archive's ``.session`` and ``.json`` files, each with a relative path safe to write.

    Folders are kept: the importer pairs by *folder and stem*, so a delivery sorted by country
    may hold the same number twice, and flattening it wrote one folder's session over the
    other's. Anything absolute, with a drive, or climbing out with ``..`` is dropped.

    ``large`` is a delivery that arrived in pieces (D198): it may expand to
    :data:`LARGE_EXTRACTED_BYTES` and hold :data:`MAX_ACCOUNT_FILES`, and then every member is
    held to an account file's size and to :data:`MAX_COMPRESSION_RATIO`, so that what the higher
    ceilings let in is still accounts and not a bomb.
    """
    ceiling = LARGE_EXTRACTED_BYTES if large else MAX_EXTRACTED_BYTES
    members: list[tuple[zipfile.ZipInfo, PurePosixPath]] = []
    total = 0
    for member in zf.infolist():
        if member.is_dir():
            continue
        rel = PurePosixPath(member.filename.replace("\\", "/"))
        if rel.is_absolute() or ".." in rel.parts or ":" in member.filename:
            continue
        if rel.name.startswith("._") or rel.name.lower() in _NOISE:
            continue
        if not rel.name.lower().endswith((".session", ".json")):
            continue
        if large:
            cap = MAX_SESSION_BYTES if rel.name.lower().endswith(".session") else MAX_JSON_BYTES
            squeezed = member.compress_size and member.file_size / member.compress_size
            if member.file_size > cap or (squeezed and squeezed > MAX_COMPRESSION_RATIO):
                raise ValidationError(
                    f"{rel.name} is not an account file: it is larger, or compressed further, "
                    "than an account file can be.",
                    code="delivery.not_an_account_file",
                    http_status=413,
                )
            if len(members) >= MAX_ACCOUNT_FILES:
                raise ValidationError(
                    f"This archive holds more than {MAX_ACCOUNT_FILES:,} account files. Split it "
                    "into smaller deliveries.",
                    code="delivery.too_many_files",
                    http_status=413,
                )
        total += member.file_size
        if total > ceiling:
            raise ValidationError(
                f"This archive expands to more than {ceiling // 2**20} MB of account "
                "files. Split it into smaller deliveries.",
                http_status=413,
            )
        members.append((member, rel))
    return members


def _mint_delivery_dir() -> tuple[str, Path]:
    stamp = utcnow().strftime("%Y%m%d_%H%M%S")
    delivery_id = f"del_{stamp}_{uuid.uuid4().hex[:6]}"
    delivery_dir = get_incoming_dir() / delivery_id
    delivery_dir.mkdir(parents=True, exist_ok=True)
    return delivery_id, delivery_dir


def _count(rels: list[PurePosixPath]) -> dict[str, Any]:
    """What a delivery holds, from its account files' paths: how many of each, how many pairs
    (a session and its sidecar share a folder and a name), and a few names to show."""
    sessions = sum(1 for rel in rels if rel.name.lower().endswith(".session"))
    preview: list[str] = []
    for rel in rels:
        if len(preview) >= 6:
            break
        if rel.name not in preview:
            preview.append(rel.name)
    return {
        "file_count": len(rels),
        "sessions_count": sessions,
        "json_count": len(rels) - sessions,
        "pairs_count": len({(rel.parent / rel.stem).as_posix() for rel in rels}),
        "preview_items": preview,
    }


def _write_manifest(
    delivery_dir: Path,
    *,
    delivery_id: str,
    filename: str,
    note: str | None,
    sender: str,
    sender_ip: str,
    size_bytes: int,
    counts: dict[str, Any],
    layout: str,
    zip_path: Path | None,
    large: bool = False,
    hub: dict[str, Any] | None = None,
) -> dict[str, Any]:
    manifest: dict[str, Any] = {
        "id": delivery_id,
        "filename": filename,
        "note": (note or "").strip() or "Delivery from another device",
        "sender": sender,
        "sender_ip": sender_ip,
        "size_bytes": size_bytes,
        **counts,
        "received_at": utcnow().isoformat(),
        "status": "pending",
        "task_id": None,
        "accepted_at": None,
        "accepted_by": None,
        # `zip` (one archive beside this manifest) or `files` (a folder's files kept as they
        # arrived, under `files/`, D198).
        "layout": layout,
        "zip_path": str(zip_path) if zip_path is not None else "",
        # Checked with the limits of a delivery that arrived in pieces (`account_members`).
        "large": large,
    }
    if hub is not None:
        # A client's delivery (D234): whose it is, and where its hand-off to the hub has got
        # to (`services/hub_handoff`). It is the hub's to hold, and is never imported here.
        manifest["hub"] = hub
    (delivery_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    log.info(
        "incoming_delivery.staged",
        delivery_id=delivery_id,
        sender=sender,
        file_count=counts["file_count"],
        layout=layout,
        note=manifest["note"],
    )
    return manifest


def _zip_filename(filename: str | None) -> str:
    safe = Path(filename or "accounts.zip").name or "accounts.zip"
    return safe if safe.lower().endswith(".zip") else f"{safe}.zip"


def _inspect_zip(path: Path, *, large: bool) -> dict[str, Any]:
    try:
        with zipfile.ZipFile(path) as zf:
            members = account_members(zf, large=large)
    except zipfile.BadZipFile as exc:
        raise ValidationError("Uploaded file is not a valid ZIP archive.") from exc
    if not members:
        raise ValidationError("The ZIP archive does not contain any .session or .json files.")
    return _count([rel for _member, rel in members])


def stage_incoming_delivery(
    *,
    content: bytes,
    filename: str,
    note: str | None = None,
    sender: str = "operator",
    sender_ip: str = "",
    hub: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Stage an uploaded ZIP or archive, sent in one request, as an incoming pending delivery."""
    if not content:
        raise ValidationError("Uploaded file is empty.")
    if len(content) > MAX_DELIVERY_BYTES:
        raise ValidationError(
            f"A delivery may be at most {MAX_DELIVERY_BYTES // 2**20} MB. Split it into smaller "
            "ones.",
            http_status=413,
        )
    delivery_id, delivery_dir = _mint_delivery_dir()
    safe_filename = _zip_filename(filename)
    zip_path = delivery_dir / safe_filename
    zip_path.write_bytes(content)
    try:
        counts = _inspect_zip(zip_path, large=False)
    except ValidationError:
        shutil.rmtree(delivery_dir, ignore_errors=True)
        raise
    return _write_manifest(
        delivery_dir,
        delivery_id=delivery_id,
        filename=safe_filename,
        note=note,
        sender=sender,
        sender_ip=sender_ip,
        size_bytes=len(content),
        counts=counts,
        layout="zip",
        zip_path=zip_path,
        hub=hub,
    )


def stage_incoming_file(
    path: Path,
    *,
    filename: str | None,
    note: str | None,
    sender: str,
    sender_ip: str = "",
    hub: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Stage a ZIP that arrived in pieces (D198). Checked where it lies, with the limits of a
    large delivery, then **moved** beside its manifest: never read into memory, never copied."""
    counts = _inspect_zip(path, large=True)
    size = path.stat().st_size
    delivery_id, delivery_dir = _mint_delivery_dir()
    safe_filename = _zip_filename(filename)
    zip_path = delivery_dir / safe_filename
    shutil.move(str(path), str(zip_path))
    return _write_manifest(
        delivery_dir,
        delivery_id=delivery_id,
        filename=safe_filename,
        note=note,
        sender=sender,
        sender_ip=sender_ip,
        size_bytes=size,
        counts=counts,
        layout="zip",
        zip_path=zip_path,
        large=True,
        hub=hub,
    )


def _folder_files(root: Path) -> list[tuple[Path, PurePosixPath]]:
    """The account files under ``root``, each with its path relative to it. Anything else -- a
    piece half-written when its request was cut, a stray file -- is not counted or kept."""
    found: list[tuple[Path, PurePosixPath]] = []
    for path in root.rglob("*"):
        if not path.is_file() or path.name.startswith("."):
            continue
        if not path.name.lower().endswith((".session", ".json")):
            continue
        found.append((path, PurePosixPath(path.relative_to(root).as_posix())))
    return found


def stage_incoming_folder(
    root: Path,
    *,
    note: str | None,
    sender: str,
    sender_ip: str = "",
    hub: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Stage a folder's files that arrived in pieces (D198). They stay files: the folder is
    moved under the delivery as ``files/``, and accepting the delivery links them into the
    import's working folder (:func:`extract_and_accept_delivery`)."""
    files = _folder_files(root)
    if not files:
        raise ValidationError("No .session or .json files have arrived for this delivery.")
    counts = _count([rel for _path, rel in files])
    size = sum(path.stat().st_size for path, _rel in files)
    delivery_id, delivery_dir = _mint_delivery_dir()
    shutil.move(str(root), str(delivery_dir / "files"))
    return _write_manifest(
        delivery_dir,
        delivery_id=delivery_id,
        filename=f"Folder · {counts['file_count']:,} files",
        note=note,
        sender=sender,
        sender_ip=sender_ip,
        size_bytes=size,
        counts=counts,
        layout="files",
        zip_path=None,
        large=True,
        hub=hub,
    )


def list_incoming_deliveries(*, status: str | None = None) -> list[dict[str, Any]]:
    """List all staged incoming deliveries, newest first."""
    incoming_dir = get_incoming_dir()
    results: list[dict[str, Any]] = []

    for entry in incoming_dir.iterdir():
        if not entry.is_dir():
            continue
        manifest_file = entry / "manifest.json"
        if not manifest_file.exists():
            continue
        try:
            data = json.loads(manifest_file.read_text(encoding="utf-8"))
            if status is None or data.get("status") == status:
                results.append(data)
        except Exception as exc:
            log.warning(
                "incoming_delivery.corrupt_manifest", path=str(manifest_file), error=str(exc)
            )

    results.sort(key=lambda d: d.get("received_at", ""), reverse=True)
    return results


def get_incoming_delivery(delivery_id: str) -> dict[str, Any]:
    """Retrieve manifest for a specific delivery."""
    manifest_file = _delivery_dir(delivery_id) / "manifest.json"
    if not manifest_file.exists():
        raise NotFoundError(f"Incoming delivery '{delivery_id}' not found.")
    return json.loads(manifest_file.read_text(encoding="utf-8"))


def extract_and_accept_delivery(
    delivery_id: str,
    *,
    actor: str = "operator",
) -> tuple[dict[str, Any], Path]:
    """Extract the staged archive into ``deliveries/upload_<id>/`` and mark it accepted.

    Returns the manifest and the extracted tree as the importer's own ``validate_source``
    resolved it — the path to queue the import over. A tree the importer refuses is removed
    again and the delivery stays *pending*, so the refusal is something the operator can act
    on rather than a card that reads "accepted" over nothing.
    """
    with _accept_lock:
        return _extract_and_accept(delivery_id, actor=actor)


def _extract_and_accept(delivery_id: str, *, actor: str) -> tuple[dict[str, Any], Path]:
    manifest = get_incoming_delivery(delivery_id)
    if isinstance(manifest.get("hub"), dict):
        # A client's (D234): it goes to the hub, where clients' files are kept and leased from.
        # Importing it here as well would make a second copy of the same accounts.
        raise ValidationError(
            "This delivery is a client's: it is sent to the hub, not imported here. "
            "Assign its accounts from the Hub page.",
            code="delivery.for_the_hub",
        )
    if manifest.get("status") == "accepted":
        raise ValidationError(f"Delivery '{delivery_id}' has already been accepted.")

    delivery_dir = _delivery_dir(delivery_id)
    dest_dir = staging_root() / f"upload_{delivery_id}"

    if manifest.get("layout") == "files":
        extracted_count = _link_folder(delivery_dir / "files", dest_dir)
    else:
        # The archive this module wrote, beside its manifest — never a path read back out of the
        # manifest, which is a file on disk like any other.
        zip_path = delivery_dir / Path(manifest.get("filename") or "accounts.zip").name
        if not zip_path.exists():
            raise NotFoundError(f"Delivery archive file not found at {zip_path}")
        extracted_count = _extract_zip(zip_path, dest_dir, large=bool(manifest.get("large")))

    if extracted_count == 0:
        shutil.rmtree(dest_dir, ignore_errors=True)
        raise ValidationError(
            "No valid account files could be extracted from this delivery archive."
        )

    # Judged *before* it is accepted. ``validate_source`` is the importer's own check — not
    # the vault, inside the allowed roots — and the route used to run it only after this
    # manifest had been flipped, so a refusal left a delivery that read "accepted" with no
    # task behind it and no way to accept it again. The tree goes; the archive and its
    # manifest stay pending for the operator to try once the cause is fixed. Imported here
    # rather than at the top: ``importing`` is the heavier module and does not need this one.
    from .importing import validate_source

    try:
        source = validate_source(str(dest_dir))
    except Exception:
        shutil.rmtree(dest_dir, ignore_errors=True)
        raise

    manifest["status"] = "accepted"
    manifest["accepted_at"] = utcnow().isoformat()
    manifest["accepted_by"] = actor
    manifest["extracted_path"] = str(dest_dir)

    manifest_file = delivery_dir / "manifest.json"
    manifest_file.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    log.info(
        "incoming_delivery.accepted",
        delivery_id=delivery_id,
        actor=actor,
        extracted=extracted_count,
    )
    return manifest, source


def _fresh(dest_dir: Path) -> Path:
    if dest_dir.exists():
        # Left by an accept that failed half-way; start from nothing rather than mixing.
        shutil.rmtree(dest_dir, ignore_errors=True)
    dest_dir.mkdir(parents=True, exist_ok=True)
    return dest_dir.resolve()


def _extract_zip(zip_path: Path, dest_dir: Path, *, large: bool) -> int:
    """Extract an archive's account files. ``large`` is what the manifest says the delivery was
    checked with when it was staged: reading it now with smaller limits would refuse what was
    accepted then."""
    root = _fresh(dest_dir)
    extracted = 0
    with zipfile.ZipFile(zip_path) as zf:
        for member, rel in account_members(zf, large=large):
            target_file = dest_dir.joinpath(*rel.parts)
            if not target_file.resolve().is_relative_to(root):
                continue
            target_file.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member) as src, open(target_file, "wb") as dst:
                shutil.copyfileobj(src, dst)
            extracted += 1
    return extracted


def _link_folder(source: Path, dest_dir: Path) -> int:
    """A folder delivery's files, made the import's working copy by **hard links** (D198): a
    100,000-account folder in seconds, and no second copy on the disk. The delivery keeps its own
    names for them, so an import that does not finish removes the working copy and leaves the
    delivery whole to accept again. Copied instead where the two cannot share a disk."""
    if not source.is_dir():
        raise NotFoundError("This delivery's files are no longer on the server.")
    root = _fresh(dest_dir)
    linked = 0
    for path, rel in _folder_files(source):
        target = dest_dir.joinpath(*rel.parts)
        if not target.resolve().is_relative_to(root):
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(path, target)
        except OSError:
            shutil.copy2(path, target)
        linked += 1
    return linked


def _staged_tree(path: Path) -> tuple[Path, str | None] | None:
    """The staging tree ``path`` lives in, and the delivery id when it is an accepted upload.

    Two layouts, and only these two: ``upload_<id>/…`` for an accepted upload, and
    ``extracted_zips/<name>/…`` for a ``.zip`` the operator imported directly. The archives
    still waiting under ``incoming/`` are not an import source and are never touched here.
    """
    root = staging_root().resolve()
    try:
        parts = Path(path).resolve().relative_to(root).parts
    except (OSError, ValueError):
        return None
    if not parts:
        return None
    if parts[0] == "extracted_zips":
        return (root / parts[0] / parts[1], None) if len(parts) > 1 else None
    match = _UPLOAD_DIR.fullmatch(parts[0])
    if match is None:
        return None
    return root / parts[0], match.group(1)


def is_staged_source(path: Path) -> bool:
    """Was this import read from the app's own staging area rather than the operator's disk?"""
    return _staged_tree(path) is not None


#: How long an archive somebody looked at stays unpacked: as long as its pre-scan is kept for
#: the page (``prescans.KEPT_FOR``). Importing it later unpacks it again.
UNPACKED_KEPT_FOR = timedelta(minutes=30)


def tidy_unpacked(session: Session, *, now: datetime | None = None) -> int:
    """Remove what a pre-scan unpacked and no import came for → how many trees went.

    Every one holds plaintext ``.session`` files. An import's own task clears its tree
    (:func:`tidy_staged_source`); an archive that was only looked at stayed in
    ``extracted_zips/`` for good (``todo.md`` §52, 5). One is kept while it is younger than
    :data:`UNPACKED_KEPT_FOR`, while an import of it waits or runs, and while a pre-scan is
    reading it. The archive itself is the operator's and is never touched.
    """
    from . import prescans

    root = staging_root() / "extracted_zips"
    if not root.is_dir():
        return 0
    oldest = ((now or utcnow()) - UNPACKED_KEPT_FOR).timestamp()
    wanted = {
        str((payload or {}).get("source_path") or "")
        for payload in session.scalars(
            select(Task.payload).where(
                Task.kind == "import_path",
                Task.state.in_([TaskState.PENDING, TaskState.LEASED]),
            )
        )
    } | prescans.being_read()
    in_use = {staged[0] for path in wanted if path and (staged := _staged_tree(Path(path)))}
    # An import may be queued under the archive's own name, and unpacks to the tree beside it.
    names = {str(path) for path in wanted}
    gone = 0
    for tree in root.resolve().iterdir():
        marker = tree.with_name(tree.name + ".source.json")
        if not tree.is_dir():
            # The note of a tree that is no longer there.
            of = tree.with_name(tree.name.removesuffix(".source.json"))
            if tree.name.endswith(".source.json") and not of.exists():
                tree.unlink(missing_ok=True)
            continue
        try:
            says = json.loads(marker.read_text(encoding="utf-8"))
            touched = marker.stat().st_mtime
        except (OSError, ValueError):
            # Written last, so a tree without it was being unpacked when the app was closed.
            says, touched = {}, tree.stat().st_mtime
        if tree in in_use or str(says.get("source") or "") in names or touched > oldest:
            continue
        gone += bool(tidy_staged_source(tree))
    if gone:
        log.info("deliveries.unpacked_tidied", trees=gone)
    return gone


def staged_kind(path: Path) -> str:
    """Whose files an import was read from: ``delivery`` (an archive sent to the app, which
    the app keeps), ``archive`` (a ``.zip`` of the operator's that the app unpacked) or
    ``folder`` (the operator's own, which the app never touches)."""
    staged = _staged_tree(path)
    if staged is None:
        return "folder"
    return "archive" if staged[1] is None else "delivery"


def tidy_staged_source(path: Path, *, finished: bool = True) -> bool:
    """Remove what the app staged for an import that is over: the extracted tree, and — when
    the import **finished** — the archive an accepted upload came from. The manifest stays,
    so the card's history does.

    Every one of these trees holds plaintext ``.session`` files, and until now they were kept
    for ever: a year of deliveries was a year of live credentials in ``deliveries/``. The
    operator's own folders are never touched — this answers only for paths under
    :func:`staging_root`, and says so by returning ``False`` for anything else.

    **An import that did not finish keeps its delivery** (review **I4**). *Over* used to
    include stopped, cancelled before it started, and given up after three attempts — and
    each of them removed the archive with the tree: *Stop importing* at pair 40 of 500 was
    460 pairs nobody had imported, gone. With ``finished=False`` the tree still goes — it is
    the plaintext working copy — and the archive stays, with the delivery put back as it was
    before it was accepted: pending, on its card, where accepting it again imports the rest
    (what was taken is skipped as already held, **B1**) and *Dismiss* removes it.
    """
    staged = _staged_tree(path)
    if staged is None:
        return False
    tree, delivery_id = staged
    removed = False
    if tree.exists():
        shutil.rmtree(tree, ignore_errors=True)
        removed = True
    if delivery_id is None:
        # The marker `validate_source` wrote beside the tree, naming the archive it came from.
        tree.with_name(tree.name + ".source.json").unlink(missing_ok=True)
    else:
        delivery_dir = get_incoming_dir() / delivery_id
        manifest_file = delivery_dir / "manifest.json"
        if manifest_file.is_file():
            try:
                manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
                if manifest.get("layout") == "files":
                    archive = delivery_dir / "files"
                else:
                    archive = delivery_dir / Path(manifest.get("filename") or "accounts.zip").name
                if finished:
                    if archive.is_dir():
                        shutil.rmtree(archive, ignore_errors=True)
                        removed = True
                    elif archive.is_file():
                        archive.unlink()
                        removed = True
                    manifest["tidied_at"] = utcnow().isoformat()
                elif archive.exists():
                    manifest["status"] = "pending"
                    manifest["stopped_at"] = utcnow().isoformat()
                    manifest.pop("extracted_path", None)
                manifest_file.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
            except (OSError, ValueError) as exc:
                log.warning(
                    "incoming_delivery.tidy_failed", delivery_id=delivery_id, error=str(exc)
                )
    if removed:
        log.info("incoming_delivery.tidied", path=str(tree), delivery_id=delivery_id)
    return removed


def mark_auto_refused(delivery_id: str, reason: str) -> None:
    """Note on a pending delivery that the automatic import refused it, and why (D216): it stays
    for a person, and the sweep does not try it again."""
    manifest_file = _delivery_dir(delivery_id) / "manifest.json"
    if manifest_file.exists():
        try:
            data = json.loads(manifest_file.read_text(encoding="utf-8"))
            data["auto_refused"] = {"at": utcnow().isoformat(), "reason": reason[:500]}
            manifest_file.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception:
            log.warning("incoming_delivery.auto_refused_not_written", delivery_id=delivery_id)


def mark_delivery_task(delivery_id: str, task_id: int) -> None:
    """Record worker task ID on the delivery manifest."""
    manifest_file = _delivery_dir(delivery_id) / "manifest.json"
    if manifest_file.exists():
        try:
            data = json.loads(manifest_file.read_text(encoding="utf-8"))
            data["task_id"] = task_id
            manifest_file.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception:
            pass


def delete_incoming_delivery(delivery_id: str) -> None:
    """Delete or dismiss an incoming delivery."""
    delivery_dir = _delivery_dir(delivery_id)
    if delivery_dir.exists():
        shutil.rmtree(delivery_dir, ignore_errors=True)
        log.info("incoming_delivery.deleted", delivery_id=delivery_id)
