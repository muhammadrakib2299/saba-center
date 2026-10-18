"""Incoming account deliveries service for WiFi and API uploads.

Deliveries sent by remote partners or friends over the local network via API key
are staged into `deliveries/incoming/{delivery_id}/` with their note and metadata.
They do NOT import automatically; they wait on the Imports page until the operator
accepts them. When accepted, files are extracted and passed to the atomic import pipeline.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import uuid
import zipfile
from pathlib import Path
from typing import Any

from ..config import get_settings
from ..domain.errors import NotFoundError, ValidationError
from ..infra.db import utcnow
from ..infra.logging import get_logger

log = get_logger("incoming_deliveries")


def get_incoming_dir() -> Path:
    settings = get_settings()
    d = settings.data_dir.parent / "deliveries" / "incoming"
    d.mkdir(parents=True, exist_ok=True)
    return d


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
    file_count = 0
    sessions_count = 0
    json_count = 0
    stems: set[str] = set()
    preview_items: list[str] = []

    try:
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            for member in zf.infolist():
                if member.is_dir():
                    continue
                name = Path(member.filename).name
                if name.startswith("._") or name.lower() in {
                    ".ds_store",
                    "thumbs.db",
                    "desktop.ini",
                }:
                    continue
                lower = name.lower()
                if lower.endswith(".session"):
                    sessions_count += 1
                    stem = Path(name).stem
                    stems.add(stem)
                    if len(preview_items) < 6:
                        preview_items.append(name)
                elif lower.endswith(".json"):
                    json_count += 1
                    stem = Path(name).stem
                    stems.add(stem)
                    if len(preview_items) < 6 and name not in preview_items:
                        preview_items.append(name)

        file_count = sessions_count + json_count
    except zipfile.BadZipFile as exc:
        shutil.rmtree(delivery_dir, ignore_errors=True)
        raise ValidationError("Uploaded file is not a valid ZIP archive.") from exc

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
    incoming_dir = get_incoming_dir()
    delivery_dir = incoming_dir / delivery_id
    manifest_file = delivery_dir / "manifest.json"
    if not manifest_file.exists():
        raise NotFoundError(f"Incoming delivery '{delivery_id}' not found.")
    return json.loads(manifest_file.read_text(encoding="utf-8"))


def extract_and_accept_delivery(
    delivery_id: str,
    *,
    actor: str = "operator",
) -> tuple[dict[str, Any], Path]:
    """Extract staged zip archive into deliveries/upload_{delivery_id} for importing."""
    manifest = get_incoming_delivery(delivery_id)
    if manifest.get("status") == "accepted":
        raise ValidationError(f"Delivery '{delivery_id}' has already been accepted.")

    incoming_dir = get_incoming_dir()
    delivery_dir = incoming_dir / delivery_id
    zip_path = Path(
        manifest.get("zip_path", delivery_dir / manifest.get("filename", "accounts.zip"))
    )

    if not zip_path.exists():
        raise NotFoundError(f"Delivery archive file not found at {zip_path}")

    settings = get_settings()
    dest_dir = settings.data_dir.parent / "deliveries" / f"upload_{delivery_id}"
    dest_dir.mkdir(parents=True, exist_ok=True)

    extracted_count = 0
    with zipfile.ZipFile(zip_path) as zf:
        for member in zf.infolist():
            if member.is_dir():
                continue
            name = Path(member.filename).name
            if name.startswith("._") or name.lower() in {
                ".ds_store",
                "thumbs.db",
                "desktop.ini",
            }:
                continue
            if name.lower().endswith((".session", ".json")):
                target_file = dest_dir / name
                # Zip-slip prevention
                if not os.path.abspath(target_file).startswith(os.path.abspath(dest_dir)):
                    continue
                with zf.open(member) as src, open(target_file, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                extracted_count += 1

    if extracted_count == 0:
        shutil.rmtree(dest_dir, ignore_errors=True)
        raise ValidationError(
            "No valid account files could be extracted from this delivery archive."
        )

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
    return manifest, dest_dir


def mark_delivery_task(delivery_id: str, task_id: int) -> None:
    """Record worker task ID on the delivery manifest."""
    incoming_dir = get_incoming_dir()
    delivery_dir = incoming_dir / delivery_id
    manifest_file = delivery_dir / "manifest.json"
    if manifest_file.exists():
        try:
            data = json.loads(manifest_file.read_text(encoding="utf-8"))
            data["task_id"] = task_id
            manifest_file.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception:
            pass


def delete_incoming_delivery(delivery_id: str) -> None:
    """Delete or dismiss an incoming delivery."""
    incoming_dir = get_incoming_dir()
    delivery_dir = incoming_dir / delivery_id
    if delivery_dir.exists():
        shutil.rmtree(delivery_dir, ignore_errors=True)
        log.info("incoming_delivery.deleted", delivery_id=delivery_id)
