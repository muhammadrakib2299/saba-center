"""Incoming account deliveries service for WiFi and API uploads.

Deliveries sent by remote partners or friends over the local network via API key
are staged into `deliveries/incoming/{delivery_id}/` with their note and metadata.
They do NOT import automatically; they wait on the Imports page until the operator
accepts them. When accepted, files are extracted and passed to the atomic import pipeline.
"""

from __future__ import annotations

import io
import json
import re
import shutil
import threading
import uuid
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

from ..config import get_settings
from ..domain.errors import NotFoundError, ValidationError
from ..infra.db import utcnow
from ..infra.logging import get_logger

log = get_logger("incoming_deliveries")

#: The largest delivery accepted, as uploaded and as extracted. A session file is tens of
#: kilobytes and a sidecar one; 256 MB is several thousand accounts. Without a ceiling one
#: request — from a key handed to a friend, through a public tunnel — could fill the memory
#: (the upload is read whole) or the disk (a zip of zeros expands a thousandfold).
MAX_DELIVERY_BYTES = 256 * 1024 * 1024
MAX_EXTRACTED_BYTES = 1024 * 1024 * 1024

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


def account_members(zf: zipfile.ZipFile) -> list[tuple[zipfile.ZipInfo, PurePosixPath]]:
    """The archive's ``.session`` and ``.json`` files, each with a relative path safe to write.

    Folders are kept: the importer pairs by *folder and stem*, so a delivery sorted by country
    may hold the same number twice, and flattening it wrote one folder's session over the
    other's. Anything absolute, with a drive, or climbing out with ``..`` is dropped.
    """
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
        total += member.file_size
        if total > MAX_EXTRACTED_BYTES:
            raise ValidationError(
                f"This archive expands to more than {MAX_EXTRACTED_BYTES // 2**20} MB of account "
                "files. Split it into smaller deliveries.",
                http_status=413,
            )
        members.append((member, rel))
    return members


def stage_incoming_delivery(
    *,
    content: bytes,
    filename: str,
    note: str | None = None,
    sender: str = "operator",
    sender_ip: str = "",
) -> dict[str, Any]:
    """Stage an uploaded ZIP or archive as an incoming pending delivery."""
    if not content:
        raise ValidationError("Uploaded file is empty.")
    if len(content) > MAX_DELIVERY_BYTES:
        raise ValidationError(
            f"A delivery may be at most {MAX_DELIVERY_BYTES // 2**20} MB. Split it into smaller "
            "ones.",
            http_status=413,
        )

    incoming_dir = get_incoming_dir()
    stamp = utcnow().strftime("%Y%m%d_%H%M%S")
    delivery_id = f"del_{stamp}_{uuid.uuid4().hex[:6]}"
    delivery_dir = incoming_dir / delivery_id
    delivery_dir.mkdir(parents=True, exist_ok=True)

    safe_filename = Path(filename or "accounts.zip").name or "accounts.zip"
    if not safe_filename.lower().endswith(".zip"):
        safe_filename = f"{safe_filename}.zip"

    zip_path = delivery_dir / safe_filename
    zip_path.write_bytes(content)

    # Inspect zip contents
    sessions_count = 0
    json_count = 0
    stems: set[str] = set()
    preview_items: list[str] = []

    try:
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            members = account_members(zf)
    except zipfile.BadZipFile as exc:
        shutil.rmtree(delivery_dir, ignore_errors=True)
        raise ValidationError("Uploaded file is not a valid ZIP archive.") from exc
    except ValidationError:
        shutil.rmtree(delivery_dir, ignore_errors=True)
        raise

    for _member, rel in members:
        stems.add((rel.parent / rel.stem).as_posix())
        if rel.name.lower().endswith(".session"):
            sessions_count += 1
        else:
            json_count += 1
        if len(preview_items) < 6 and rel.name not in preview_items:
            preview_items.append(rel.name)
    file_count = sessions_count + json_count

    if file_count == 0:
        shutil.rmtree(delivery_dir, ignore_errors=True)
        raise ValidationError("The ZIP archive does not contain any .session or .json files.")

    manifest: dict[str, Any] = {
        "id": delivery_id,
        "filename": safe_filename,
        "note": (note or "").strip() or "WiFi delivery from friend",
        "sender": sender,
        "sender_ip": sender_ip,
        "size_bytes": len(content),
        "file_count": file_count,
        "sessions_count": sessions_count,
        "json_count": json_count,
        "pairs_count": len(stems),
        "preview_items": preview_items,
        "received_at": utcnow().isoformat(),
        "status": "pending",
        "task_id": None,
        "accepted_at": None,
        "accepted_by": None,
        "zip_path": str(zip_path),
    }

    manifest_file = delivery_dir / "manifest.json"
    manifest_file.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    log.info(
        "incoming_delivery.staged",
        delivery_id=delivery_id,
        sender=sender,
        file_count=file_count,
        note=manifest["note"],
    )
    return manifest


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
    if manifest.get("status") == "accepted":
        raise ValidationError(f"Delivery '{delivery_id}' has already been accepted.")

    delivery_dir = _delivery_dir(delivery_id)
    # The archive this module wrote, beside its manifest — never a path read back out of the
    # manifest, which is a file on disk like any other.
    zip_path = delivery_dir / Path(manifest.get("filename") or "accounts.zip").name

    if not zip_path.exists():
        raise NotFoundError(f"Delivery archive file not found at {zip_path}")

    dest_dir = staging_root() / f"upload_{delivery_id}"
    if dest_dir.exists():
        # Left by an accept that failed half-way; start from nothing rather than mixing.
        shutil.rmtree(dest_dir, ignore_errors=True)
    dest_dir.mkdir(parents=True, exist_ok=True)
    root = dest_dir.resolve()

    extracted_count = 0
    with zipfile.ZipFile(zip_path) as zf:
        for member, rel in account_members(zf):
            target_file = dest_dir.joinpath(*rel.parts)
            if not target_file.resolve().is_relative_to(root):
                continue
            target_file.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member) as src, open(target_file, "wb") as dst:
                shutil.copyfileobj(src, dst)
            extracted_count += 1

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
                archive = delivery_dir / Path(manifest.get("filename") or "accounts.zip").name
                if finished:
                    if archive.is_file():
                        archive.unlink()
                        removed = True
                    manifest["tidied_at"] = utcnow().isoformat()
                elif archive.is_file():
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
