"""Import endpoints.

The import itself is a task — nothing that walks a thousand files runs inside an HTTP
request. The completion **report** is a first-class resource because the operator asked
for it as a modal, and because counts that reconcile are how you know an import was
faithful.
"""

from __future__ import annotations

import base64
import io
import json
import shutil
import zipfile
from functools import partial
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile as StarletteUploadFile

from ...domain.batches import batch_id
from ...domain.errors import ConflictError, ImportPathError, NotFoundError, ValidationError
from ...domain.phones import mask
from ...domain.states import (
    AccountDisposition,
    ConversationScanStatus,
    ImportItemOutcome,
    TaskState,
)
from ...infra import hub_staff
from ...infra.db import in_parts, session_scope, utcnow
from ...infra.logging import get_logger
from ...infra.models import (
    Account,
    ConversationScan,
    HubUpload,
    ImportItem,
    ImportRun,
    QuarantineItem,
    Task,
)
from ...infra.secrets import secret_box
from ...services import (
    api_keys,
    audit,
    delivery_uploads,
    device_permissions,
    hub_handoff,
    hub_upload,
    importing,
    incoming_deliveries,
    prescans,
)
from ...services.importing import (
    REFUSED_REASONS,
    bounded,
    preview,
    resolve_quarantine,
    scan_status,
    schedule_scan,
    validate_source,
)
from ...services.upload_portal import nothing_here
from ...worker import enqueue
from ..delivery_guard import MULTIPART_SLACK
from ..deps import (
    ForbiddenError,
    Principal,
    db_session,
    is_local,
    pc_only,
    require_any_permission,
    require_operator,
    require_permission,
    require_principal,
)
from ..downloads import attachment
from ..schemas import (
    ActiveImportOut,
    DeadTaskOut,
    DeliveryFolderOut,
    HubUploadOut,
    ImportBatchItemOut,
    ImportBatchOut,
    ImportBatchRequest,
    ImportItemOut,
    ImportPreviewItemOut,
    ImportPreviewOut,
    ImportPreviewRequest,
    ImportReportOut,
    ImportRequest,
    ImportScanOut,
    ImportStopOut,
    ImportSummary,
    PrescanOut,
    QuarantineOut,
    QuarantineResolveIn,
    TaskOut,
)

log = get_logger("imports")

router = APIRouter(tags=["imports"])


@router.post(
    "/imports/preview",
    response_model=ImportPreviewOut,
    dependencies=[Depends(require_permission("imports.run"))],
)
def preview_import(
    payload: ImportPreviewRequest,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> ImportPreviewOut:
    """Scan a folder without copying anything: what is new, what is already held, what
    is half a pair, what cannot be read. The answer to "what will this import do?"."""
    device_permissions.require_capability("File Read")
    source = validate_source(payload.source_path)
    return _preview_out(bounded(preview(source, check_proxies=payload.check_proxies)))


def _preview_out(report) -> ImportPreviewOut:
    """A pre-scan's answer as it is sent: counts of everything, rows up to the ceiling
    (``importing.bounded``, which the caller has put it through)."""
    return ImportPreviewOut(
        source_path=report.source_path,
        found=report.found,
        new=report.new,
        duplicates=report.duplicates,
        resolves_orphans=report.resolves_orphans,
        orphans=report.orphans,
        unreadable=report.unreadable,
        incomplete=report.incomplete,
        two_numbers=report.two_numbers,
        proxy_failing=report.proxy_failing,
        twofa_held=report.twofa_held,
        twofa_protected=report.twofa_protected,
        twofa_wall=report.twofa_wall,
        twofa_timer=report.twofa_timer,
        twofa_reregister=report.twofa_reregister,
        legacy=report.legacy,
        exits=report.exits,
        exits_tried=report.exits_tried,
        by_country=report.by_country,
        warnings=report.warnings,
        items_left_out=report.items_left_out,
        items=[
            ImportPreviewItemOut(
                stem=item.stem,
                phone_masked=item.phone_masked,
                status=item.status,
                detail=item.detail,
                country_iso=item.country_iso,
                country_name=item.country_name,
                existing_availability=item.existing_availability,
                missing_required=list(item.missing_required),
                missing_recommended=list(item.missing_recommended),
                proxy_label=item.proxy_label,
                proxy_code=item.proxy_code,
                proxy_detail=item.proxy_detail,
                proxy_provider=item.proxy_provider,
                twofa_state=item.twofa_state,
                twofa_reset_at=item.twofa_reset_at,
            )
            for item in report.items
        ],
    )


def _prescan_out(prescan: prescans.Prescan) -> PrescanOut:
    return PrescanOut(
        id=prescan.id,
        source_path=prescan.source_path,
        stage=prescan.stage,
        done=prescan.done,
        total=prescan.total,
        error=prescan.error,
        preview=_preview_out(prescan.report) if prescan.report is not None else None,
    )


@router.post(
    "/imports/prescans",
    response_model=PrescanOut,
    status_code=202,
    dependencies=[Depends(require_permission("imports.run"))],
)
def start_prescan(
    payload: ImportPreviewRequest,
    _: str = Depends(require_operator),
) -> PrescanOut:
    """Begin a pre-scan and answer at once (**D264**): the page follows it with
    ``GET /imports/prescans/{id}`` and collects the answer there. What ``/imports/preview``
    says in one request that lasts as long as the folder is large, said in pieces. Asked for
    again while the same folder is being read, it names the pre-scan already under way."""
    device_permissions.require_capability("File Read")
    source = validate_source(payload.source_path)  # refused here, before anything starts
    try:
        return _prescan_out(prescans.start(source, check_proxies=payload.check_proxies))
    except prescans.TooMany:
        raise ConflictError(
            f"{prescans.AT_MOST} folders are being read already. Wait for one to finish, or "
            "stop some, then pre-scan this one.",
            code="import.too_many_prescans",
        ) from None


@router.get(
    "/imports/prescans/{prescan_id}",
    response_model=PrescanOut,
    dependencies=[Depends(require_permission("imports.run"))],
)
def read_prescan(prescan_id: str, _: str = Depends(require_operator)) -> PrescanOut:
    """How far a pre-scan is, and its answer once ``stage`` is ``done``. ``404`` for one this
    process does not know — it is kept in memory, so after a restart it is asked for again."""
    # The answer is what the files say: withheld with *File Read*, as a new pre-scan is.
    device_permissions.require_capability("File Read")
    prescan = prescans.get(prescan_id)
    if prescan is None:
        raise NotFoundError("That pre-scan is not known here. Pre-scan the folder again.")
    return _prescan_out(prescan)


@router.delete(
    "/imports/prescans/{prescan_id}",
    response_model=PrescanOut,
    dependencies=[Depends(require_permission("imports.run"))],
)
def give_up_prescan(prescan_id: str, _: str = Depends(require_operator)) -> PrescanOut:
    """Stop reading: nobody is waiting for the answer. Nothing was written, so there is
    nothing to undo. *File Read* is not asked for here: this is the request to read no
    further, and it is never refused for want of the permission to read."""
    prescan = prescans.give_up(prescan_id)
    if prescan is None:
        raise NotFoundError("That pre-scan is not known here.")
    return _prescan_out(prescan)


@router.post(
    "/imports",
    response_model=TaskOut,
    status_code=202,
    dependencies=[Depends(require_permission("imports.run"))],
)
def start_import(
    payload: ImportRequest,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> TaskOut:
    device_permissions.require_capability("File Read")
    device_permissions.require_capability("File Write")
    source = validate_source(payload.source_path)  # fails fast, before a task exists

    # And the vault has to be open, for the same reason: every pair is encrypted into it, so
    # an import queued against a locked one can only wait. A browser that reaches this page
    # has normally passed the vault step at sign-in; this is for a program with a key, and
    # for the honest answer over a queued task that would sit reading *waiting for the vault*.
    if not secret_box.unlocked:
        raise ConflictError(
            "The vault is locked, so an import cannot copy anything into it. Unlock it, then "
            "import.",
            code="import.vault_locked",
        )

    task, _already = _queue_import(session, source, payload.note)
    return TaskOut.model_validate(task)


def _queue_import(session: Session, source: Path, note: str | None) -> tuple[Task, bool]:
    """Queue an import of ``source`` — or name the one already queued or running for it.

    Returns the task, and whether it was already there. One door, for a folder typed alone
    and for each of several typed together (``POST /imports/batch``).
    """
    # One import of a folder at a time.
    #
    # The page disables its own button while a run is live and recovers the task id from
    # `/imports/active` after a refresh — but that is React state and a courtesy, not a
    # guarantee. A second browser tab, a click in the moment before that query resolves, or
    # a direct POST all reached this line and got a second worker task over the same folder.
    #
    # Nothing was corrupted by that: `accounts.phone` is unique and each pair commits on its
    # own, so the loser of the race is caught per-pair. What it produced was noise dressed as
    # failure — a second `ImportRun` in the history and a column of items quarantined as
    # "unexpected failure: UNIQUE constraint failed" for accounts that had in fact imported
    # perfectly well a second earlier. (*Nothing was corrupted* was wrong, with the lane wider
    # than one: the loser's clean-up removed the winner's files. Review I8 — one number is
    # one import's at a time now, in `importing.one_import_at_a_time`. This door is still
    # what keeps a second run of the same folder out of the history.)
    #
    # A static idempotency key cannot express this: `enqueue` would return that first task
    # for ever, and re-running a folder later is the documented way to work (**B1**). The
    # constraint is only "while one is in flight", so it is asked as such — and the caller
    # gets the running task back rather than an error, which is what the page is already
    # built to poll.
    #
    # Every in-flight import, not the newest one: with two folders queued, a repeat of the
    # first was compared against the second alone and queued a third time.
    in_flight = session.scalars(
        select(Task)
        .where(
            Task.kind == "import_path",
            Task.state.in_([TaskState.PENDING, TaskState.LEASED]),
        )
        .order_by(Task.id.desc())
    ).all()
    running = next(
        (t for t in in_flight if (t.payload or {}).get("source_path") == str(source)), None
    )
    if running is not None:
        log.info("import.already_running", task_id=running.id, source_path=str(source))
        return running, True

    # Every import runs the full pipeline. Verification, the exit check and the conversation
    # scan are no longer operator choices — a half-checked import is a half-trusted account,
    # and the three switches only ever invited someone to skip the checks that catch a dead
    # exit or a revoked session. The request fields are accepted for compatibility and ignored.
    task = enqueue(
        session,
        "import_path",
        {
            "source_path": str(source),
            "note": note,
            "verify_after": True,
            "check_proxies": True,
            "scan_conversations": True,
        },
    )
    audit.record(
        session,
        action="import.requested",
        entity_type="task",
        entity_id=task.id,
        after={
            "source_path": str(source),
            "note": note,
            "verify_after": True,
            "check_proxies": True,
            "scan_conversations": True,
        },
    )
    return task, False


@router.post(
    "/imports/batch",
    response_model=ImportBatchOut,
    status_code=202,
    dependencies=[Depends(require_permission("imports.run"))],
)
def start_imports(
    payload: ImportBatchRequest,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> ImportBatchOut:
    """Queue an import of each of several folders, in the order given (**D264**).

    A delivery day is ten or twelve folders, and they were typed, pre-scanned, imported and
    waited for one at a time. Each folder here is still its own import — its own run, its
    own report, its own health scan — exactly as if it had been typed alone, and the import
    lane takes them in this order. A folder that cannot be read is answered in its place
    with the reason and does not hold up the others; one already queued or running is named
    rather than queued a second time, in this list as at ``POST /imports``.
    """
    device_permissions.require_capability("File Read")
    device_permissions.require_capability("File Write")
    if not secret_box.unlocked:
        raise ConflictError(
            "The vault is locked, so an import cannot copy anything into it. Unlock it, then "
            "import.",
            code="import.vault_locked",
        )

    # Every folder is looked at before anything is written. Looking at one is work on a
    # disk — a .zip is unpacked whole, a share that does not answer is waited for — and the
    # first folder queued begins this request's write. In one loop, each later folder was
    # looked at with the database's one writer held, and the import in flight, the claim and
    # every verdict waited behind it (review, 2026-12-23).
    looked: list[tuple[str, Path | None, str]] = []
    for typed in payload.source_paths:
        try:
            looked.append((typed, validate_source(typed.strip()), ""))
        except ImportPathError as exc:
            looked.append((typed, None, exc.message))

    items: list[ImportBatchItemOut] = []
    queued = refused = 0
    for typed, source, why_not in looked:
        if source is None:
            refused += 1
            items.append(ImportBatchItemOut(source_path=typed, error=why_not))
            continue
        task, already = _queue_import(session, source, payload.note)
        # Written before the next folder is looked at: the door above finds what is queued
        # by asking the database, so a folder typed twice in one list is one import.
        session.flush()
        queued += 0 if already else 1
        items.append(
            ImportBatchItemOut(
                source_path=typed, task=TaskOut.model_validate(task), already_queued=already
            )
        )
    return ImportBatchOut(queued=queued, refused=refused, items=items)


class AccountPushItem(BaseModel):
    phone: str | None = None
    stem: str | None = None
    session_base64: str
    json_data: dict[str, Any] | str = Field(default_factory=dict)


class ImportPushRequest(BaseModel):
    note: str | None = None
    accounts: list[AccountPushItem] = Field(default_factory=list)


def _too_large() -> ValidationError:
    limit = incoming_deliveries.MAX_DELIVERY_BYTES // 2**20
    return ValidationError(
        f"A delivery may be at most {limit} MB. Split it into smaller ones.", http_status=413
    )


async def _read_capped(upload: UploadFile, spent: int = 0) -> bytes:
    """The upload's bytes, refusing once the delivery as a whole passes the ceiling.

    Read in pieces rather than whole: ``await file.read()`` holds whatever was sent, and the
    sender may be anyone holding a key the operator handed out.
    """
    chunks: list[bytes] = []
    while chunk := await upload.read(1024 * 1024):
        spent += len(chunk)
        if spent > incoming_deliveries.MAX_DELIVERY_BYTES:
            raise _too_large()
        chunks.append(chunk)
    return b"".join(chunks)


_NOISE_FILES = {".ds_store", "thumbs.db", "desktop.ini"}


def _unique_folder(stem: str, used: set[str]) -> str:
    """A folder name for one archive's members that no earlier archive in the same upload
    took — two ``accounts.zip`` picked from two folders arrive with the same name."""
    base = "".join(c for c in stem if c.isalnum() or c in "+-_. ").strip() or "archive"
    name, n = base, 1
    while name.lower() in used:
        n += 1
        name = f"{base}-{n}"
    used.add(name.lower())
    return name


async def _bundle_files(files: list[UploadFile]) -> bytes:
    """Everything the browser sent through the repeated ``files`` field, as the one archive
    a delivery is.

    The Imports page lets the operator pick several ZIPs, or ZIPs and loose files together,
    and sends them all here. This used to handle exactly one ZIP: a second was dropped on the
    floor, and two together answered *"No valid .session or .json files found"* over a
    perfectly good delivery. Each archive's account files go in under a folder named after
    it — the importer pairs by folder and stem, so the same number in two archives stays two
    pairs — and loose files sit at the top, as they did.
    """
    buf = io.BytesIO()
    spent = 0
    valid = False
    folders: set[str] = set()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in files:
            if not f.filename:
                continue
            name = Path(f.filename).name
            lower = name.lower()
            if name.startswith("._") or lower in _NOISE_FILES:
                continue
            if lower.endswith(".zip"):
                data = await _read_capped(f, spent)
                spent += len(data)
                folder = _unique_folder(Path(name).stem, folders)
                try:
                    with zipfile.ZipFile(io.BytesIO(data)) as inner:
                        for member, rel in incoming_deliveries.account_members(inner):
                            with (
                                inner.open(member) as src,
                                zf.open(f"{folder}/{rel.as_posix()}", "w") as dst,
                            ):
                                shutil.copyfileobj(src, dst)
                            valid = True
                except zipfile.BadZipFile:
                    raise ValidationError(f"{name} is not a valid ZIP archive.") from None
            elif lower.endswith((".session", ".json")):
                data = await _read_capped(f, spent)
                spent += len(data)
                zf.writestr(name, data)
                valid = True
    if not valid:
        raise ValidationError(
            "No .session or .json files were found in the upload. Send .session and .json "
            "files, or ZIP archives containing them."
        )
    return buf.getvalue()


def _refuse_remote_auto_start(request: Request, auto_start: bool) -> None:
    """A delivery from another device waits for the operator — that is the promise the portal
    and the key's own page make. ``auto_start`` stays for programs on this machine."""
    if auto_start and not is_local(request):
        raise ForbiddenError(
            "A delivery from another device waits on the Imports page for the operator to "
            "accept it; it cannot start itself."
        )


@router.get("/imports/upload", include_in_schema=False)
async def upload_import_portal() -> Response:
    """Nothing (D255). This address drew the delivery page for anybody; the page is
    ``/upload/<key>`` now, drawn only for a key that opens it. Delivering here is ``POST``, with
    the key in a header, as it always was."""
    return nothing_here()


def a_keys_client(request: Request, principal: Principal = Depends(require_principal)) -> None:
    """Whose files a key sends (**D234**), settled before a byte of them is read.

    A key for /upload is tied to one client, chosen by staff when it was made. The client is
    read from the key's own row -- never from the request -- and kept on the request for the
    delivery to carry. Where this site hands deliveries to the hub, a key that has no client
    is refused: there would be nobody for its files to belong to. A person signed in is not a
    key and is not asked."""
    request.state.hub_tenant = None
    if principal.kind != "key":
        return
    with session_scope() as session:
        tenant = api_keys.client_of(session, str(principal.session_id).removeprefix("key-"))
    if tenant is None and hub_staff.connected():
        raise ForbiddenError(api_keys.NO_CLIENT, code="key.no_client")
    request.state.hub_tenant = tenant


class DeliveryKeyOut(BaseModel):
    """Whether the key presented can deliver account files here (**D252**)."""

    ready: bool
    #: Why not, as a code (`key.no_scope`, `key.no_client`, `key.not_live`), or null.
    code: str | None = None
    #: One sentence for the sender: what the key may do, or what to ask the team for.
    detail: str
    #: What the team called the key (or the person signed in).
    name: str
    #: The delivery goes on to the hub for the key's client, rather than waiting on Imports.
    to_the_hub: bool = False
    expires_at: str | None = None


@router.get("/imports/key", response_model=DeliveryKeyOut)
def delivery_key(principal: Principal = Depends(require_principal)) -> dict[str, Any]:
    """Can this key deliver? Asked by the upload page as soon as a key is typed (**D252**).

    The same questions the three doors ask -- is the key on, may it deliver, and where
    deliveries go on to the hub, whose files are they -- answered before a file is chosen.
    The doors asked them only when *Deliver* was pressed, so a key made without its client
    was found out by the sender with every account already picked. A key that does not
    work at all is refused here as everywhere (401). Nothing is changed, nothing is read but
    the key's own row.
    """
    connected = hub_staff.connected()
    if principal.kind != "key":
        may = principal.allows(api_keys.DELIVERS)
        return {
            "ready": may,
            "code": None if may else "key.no_scope",
            "detail": "Signed in: you may deliver accounts."
            if may
            else "Your role may not deliver accounts.",
            "name": principal.username,
        }
    with session_scope() as session:
        row = api_keys.find(session, str(principal.session_id).removeprefix("key-"))
        if row is None:
            raise NotFoundError("No such key.")
        problem = api_keys.delivery_problem(row, hub_connected=connected)
        to_the_hub = connected and row.hub_tenant_id is not None
        for_team = api_keys.for_team(row.hub_tenant_id)
        answer: dict[str, Any] = {
            "ready": problem is None,
            "code": problem[0] if problem else None,
            "name": row.name,
            "to_the_hub": to_the_hub,
            "expires_at": row.expires_at.isoformat() if row.expires_at else None,
        }
    if problem is not None:
        answer["detail"] = problem[1]
    elif to_the_hub and for_team:
        # A key made for the team's own stock (D254): it goes where a team desktop's imports go.
        answer["detail"] = "Key ready. What you send goes to the team's own stock at the hub."
    elif to_the_hub:
        answer["detail"] = (
            "Key ready. What you send is checked and added to your Saba Center account."
        )
    else:
        answer["detail"] = "Key ready. What you send waits for the team to accept it."
    return answer


@router.post(
    "/imports/upload",
    status_code=202,
    dependencies=[Depends(require_permission("imports.run")), Depends(a_keys_client)],
)
async def upload_import(
    request: Request,
    file: UploadFile | None = File(None),
    files: list[UploadFile] | None = File(None),
    note: str | None = Form(None),
    auto_start: bool = Query(False),
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
):
    """Upload a ZIP archive or multipart .session and .json files over HTTP via API key or WiFi.

    By default (auto_start=False), incoming uploads are staged as pending deliveries for the operator
    to review and accept on the Imports page.
    When accepted (or when auto_start=True), files are extracted into data/deliveries/upload_<id>
    and enqueued for atomic background verification.
    """
    client_ip = request.client.host if request.client else ""
    _refuse_remote_auto_start(request, auto_start)
    # For a remote sender `DeliveryGuard` has already asked this of the headers, before the
    # body was read; this is the same question for a program on this machine.
    declared = request.headers.get("content-length", "")
    if (
        declared.isdigit()
        and int(declared) > incoming_deliveries.MAX_DELIVERY_BYTES + MULTIPART_SLACK
    ):
        raise _too_large()

    # 1. Read files and assemble ZIP buffer if multipart
    content: bytes | None = None
    filename: str = "accounts.zip"

    if file is not None and file.filename:
        filename = file.filename
        content = await _read_capped(file)
        if not (
            filename.lower().endswith(".zip")
            or (len(content) >= 4 and content[:4] == b"PK\x03\x04")
        ):
            # Single session/json wrapped into zip
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr(Path(filename).name, content)
            content = buf.getvalue()
            filename = f"{Path(filename).stem}.zip"
    elif (
        files
        and len(files) == 1
        and files[0].filename
        and files[0].filename.lower().endswith(".zip")
    ):
        # Browser directory/file pickers commonly submit every selection through
        # the repeated `files` field. Treat a single ZIP there exactly like the
        # dedicated `file` field instead of trying to wrap the archive in another
        # archive. It remains staged for operator acceptance below.
        filename = files[0].filename
        content = await _read_capped(files[0])
    elif files:
        content = await _bundle_files(files)
        filename = "multipart_accounts.zip"
    else:
        raise ValidationError(
            "No file provided in request. Send 'file' with a .zip archive or multipart files."
        )

    # 2. Stage pending delivery
    manifest = incoming_deliveries.stage_incoming_delivery(
        content=content,
        filename=filename,
        note=note,
        sender=actor,
        sender_ip=client_ip,
        hub=_for_the_hub(request),
    )
    audit.record(
        session,
        action="import.delivery_received",
        entity_type="delivery",
        entity_id=0,
        after={
            "delivery_id": manifest["id"],
            "filename": manifest["filename"],
            "note": manifest["note"],
            "file_count": manifest["file_count"],
            "pairs_count": manifest["pairs_count"],
            "sender": actor,
        },
    )

    # 3. If auto_start requested, extract and enqueue immediately
    if auto_start:
        if not secret_box.unlocked:
            raise ConflictError(
                "The vault is locked, so an import cannot copy anything into it. Unlock it, then import.",
                code="import.vault_locked",
            )
        # Extracted and judged by `validate_source` in one step, so a refusal leaves the
        # delivery pending rather than accepted-with-no-task.
        manifest, source = incoming_deliveries.extract_and_accept_delivery(
            manifest["id"], actor=actor
        )
        delivery_note = manifest["note"] or f"Uploaded via WiFi/API by {actor}"
        task = enqueue(
            session,
            "import_path",
            {
                "source_path": str(source),
                "note": delivery_note,
                "verify_after": True,
                "check_proxies": True,
                "scan_conversations": True,
            },
        )
        incoming_deliveries.mark_delivery_task(manifest["id"], task.id)
        audit.record(
            session,
            action="import.requested",
            entity_type="task",
            entity_id=task.id,
            after={
                "source_path": str(source),
                "note": delivery_note,
                "verify_after": True,
                "check_proxies": True,
                "scan_conversations": True,
            },
        )
        return TaskOut.model_validate(task)

    return {
        "ok": True,
        "status": "pending_acceptance",
        "delivery_id": manifest["id"],
        "filename": manifest["filename"],
        "note": manifest["note"],
        "file_count": manifest["file_count"],
        "pairs_count": manifest["pairs_count"],
        "preview_items": manifest.get("preview_items", []),
        "message": "Delivery received and staged on Imports page. Waiting for operator acceptance.",
    }


@router.get(
    "/imports/incoming",
    response_model=list[dict[str, Any]],
    dependencies=[Depends(require_permission("imports.run"))],
)
def list_incoming(status: str | None = None) -> list[dict[str, Any]]:
    """List incoming deliveries received via WiFi or API."""
    return incoming_deliveries.list_incoming_deliveries(status=status)


class DeliverySentAgainOut(BaseModel):
    """A delivery after it was put back in line for the hub: which, and where it stands."""

    id: str
    status: str
    hub_state: str | None = None


@router.post(
    "/imports/incoming/{delivery_id}/send-again",
    response_model=DeliverySentAgainOut,
    dependencies=[Depends(require_permission("imports.run"))],
)
def send_incoming_again(
    delivery_id: str,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> DeliverySentAgainOut:
    """A client's delivery the hub refused (D234), put back in line by a person who has put
    right what was wrong: the next pass sends it. A delivery that is not the hub's, or is not
    waiting on anybody, is answered as it is."""
    manifest = hub_handoff.send_again(delivery_id)
    audit.record(
        session,
        action="import.delivery_sent_again",
        actor=actor,
        entity_type="delivery",
        entity_id=0,
        after={"delivery_id": delivery_id},
    )
    hub = manifest.get("hub")
    return DeliverySentAgainOut(
        id=str(manifest["id"]),
        status=str(manifest.get("status") or ""),
        hub_state=hub.get("state") if isinstance(hub, dict) else None,
    )


@router.post(
    "/imports/incoming/{delivery_id}/accept",
    dependencies=[Depends(require_permission("imports.run"))],
)
def accept_incoming(
    delivery_id: str,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> dict[str, Any]:
    """Accept an incoming delivery staged on the Imports page: extract and enqueue verification."""
    if not secret_box.unlocked:
        raise ConflictError(
            "The vault is locked, so an import cannot copy anything into it. Unlock it, then import.",
            code="import.vault_locked",
        )

    # Extracted and judged by `validate_source` in one step — a tree the importer refuses
    # (inside the vault, outside the allowed roots) leaves the delivery pending, with the
    # reason, rather than flipped to "accepted" with no task behind it.
    manifest, source = incoming_deliveries.extract_and_accept_delivery(delivery_id, actor=actor)
    delivery_note = manifest.get("note") or f"Accepted incoming delivery {delivery_id}"

    task = enqueue(
        session,
        "import_path",
        {
            "source_path": str(source),
            "note": delivery_note,
            "verify_after": True,
            "check_proxies": True,
            "scan_conversations": True,
        },
    )
    incoming_deliveries.mark_delivery_task(delivery_id, task.id)
    audit.record(
        session,
        action="import.delivery_accepted",
        entity_type="task",
        entity_id=task.id,
        after={
            "delivery_id": delivery_id,
            "source_path": str(source),
            "note": delivery_note,
        },
    )
    return {
        "ok": True,
        "delivery_id": delivery_id,
        "task_id": task.id,
        "status": "accepted",
        "source_path": str(source),
        "note": delivery_note,
    }


@router.delete(
    "/imports/incoming/{delivery_id}",
    dependencies=[Depends(require_permission("imports.run"))],
)
def delete_incoming(
    delivery_id: str,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> dict[str, Any]:
    """Dismiss or delete a pending incoming delivery."""
    try:
        manifest = incoming_deliveries.get_incoming_delivery(delivery_id)
    except NotFoundError:
        manifest = {}
    if hub_handoff.in_the_hubs_hands(manifest):
        # Part-way to the hub, or there and not yet checked (D234): center's copy is the only
        # one that can be sent again, and removing the folder would not stop what is sent.
        raise ConflictError(
            "This delivery is on its way to the hub. It can be dismissed once the hub has "
            "checked it."
        )
    incoming_deliveries.delete_incoming_delivery(delivery_id)
    audit.record(
        session,
        action="import.delivery_deleted",
        entity_type="delivery",
        entity_id=0,
        after={"delivery_id": delivery_id, "deleted_by": actor},
    )
    return {"ok": True, "delivery_id": delivery_id, "deleted": True}


# ---------------------------------------------------------------- deliveries in pieces (D198)


class UploadOpenRequest(BaseModel):
    """Open a delivery that will arrive in pieces: a folder's files, or one ZIP in chunks."""

    kind: Literal["files", "zip"]
    note: str | None = Field(default=None, max_length=200)
    filename: str | None = Field(default=None, max_length=255)


class UploadLimitsOut(BaseModel):
    max_files: int
    max_bytes: int
    max_piece_bytes: int
    max_files_per_piece: int


class UploadOut(BaseModel):
    """An open delivery, and how far it has got."""

    upload_id: str
    kind: Literal["files", "zip"]
    note: str
    files: int
    bytes: int
    sessions: int
    jsons: int
    created_at: str | None = None
    updated_at: str | None = None
    limits: UploadLimitsOut


class UploadZipPieceOut(UploadOut):
    #: The end of what has arrived: where the next chunk starts.
    received: int


class SkippedFileOut(BaseModel):
    name: str
    reason: str


class UploadFilesPieceOut(UploadOut):
    kept: int
    repeated: int
    skipped: list[SkippedFileOut]


class UploadFinishedOut(BaseModel):
    ok: bool
    status: Literal["pending_acceptance"]
    delivery_id: str
    filename: str
    note: str
    file_count: int
    sessions_count: int
    pairs_count: int
    size_bytes: int
    preview_items: list[str]
    message: str
    #: The delivery is a client's and goes on to the hub (D234), rather than waiting on Imports.
    to_the_hub: bool = False


class UploadCancelledOut(BaseModel):
    ok: bool
    upload_id: str
    cancelled: bool


def _for_the_hub(request: Request) -> dict[str, Any] | None:
    """What a delivery's manifest says of its hand-off, when the key that sent it is tied to a
    client (`a_keys_client`, D234); None for everybody else, whose delivery waits here."""
    tenant = getattr(request.state, "hub_tenant", None)
    if not tenant:
        return None
    prefix = str(request.state.principal.session_id).removeprefix("key-")
    return hub_handoff.record(tenant, prefix)


def _upload_owner(request: Request) -> str:
    """Whose an open delivery is: the key that opened it (its prefix, unique where names are
    not), or the person. Nobody else may add to it, read it or close it."""
    principal = request.state.principal
    if principal.kind == "key":
        return str(principal.session_id)
    return f"user-{principal.user_id or principal.username}"


async def _read_body_capped(request: Request, cap: int) -> bytes:
    pieces: list[bytes] = []
    size = 0
    async for piece in request.stream():
        size += len(piece)
        if size > cap:
            raise ValidationError(
                f"Send at most {cap // 2**20} MB in one request.",
                code="delivery.piece",
                http_status=413,
            )
        pieces.append(piece)
    return b"".join(pieces)


@router.post(
    "/imports/uploads",
    status_code=201,
    response_model=UploadOut,
    dependencies=[Depends(require_permission("imports.run")), Depends(a_keys_client)],
)
def open_upload(
    payload: UploadOpenRequest,
    request: Request,
    actor: str = Depends(require_operator),
) -> dict[str, Any]:
    """Open a delivery of up to 250,000 account files, sent a few hundred at a time — or one
    ZIP of up to 8 GB, sent in chunks that resume after a dropped line. Nothing is imported:
    once it is finished it waits on the Imports page for a person to accept it."""
    return delivery_uploads.create(
        kind=payload.kind,
        note=payload.note,
        filename=payload.filename,
        owner=_upload_owner(request),
        sender=actor,
        sender_ip=request.client.host if request.client else "",
        hub=_for_the_hub(request),
    )


@router.get(
    "/imports/uploads/{upload_id}",
    response_model=UploadOut,
    dependencies=[Depends(require_permission("imports.run"))],
)
def upload_status(
    upload_id: str, request: Request, _: str = Depends(require_operator)
) -> dict[str, Any]:
    """How far an open delivery has got: files and bytes so far — for a ZIP, where to resume."""
    return delivery_uploads.status(upload_id, owner=_upload_owner(request))


@router.put(
    "/imports/uploads/{upload_id}/zip",
    response_model=UploadZipPieceOut,
    dependencies=[Depends(require_permission("imports.run"))],
)
async def upload_zip_piece(
    upload_id: str,
    request: Request,
    offset: int = Query(..., ge=0, description="Where this chunk starts in the ZIP"),
    _: str = Depends(require_operator),
) -> dict[str, Any]:
    """One chunk of the delivery's ZIP, the body as it is (at most 64 MB). A chunk that does
    not start at the end of what has arrived is refused with that end (409, ``received``)."""
    chunk = await _read_body_capped(request, delivery_uploads.MAX_PIECE_BYTES)
    return await run_in_threadpool(
        partial(
            delivery_uploads.append_zip,
            upload_id,
            offset=offset,
            chunk=chunk,
            owner=_upload_owner(request),
        )
    )


@router.post(
    "/imports/uploads/{upload_id}/files",
    response_model=UploadFilesPieceOut,
    dependencies=[Depends(require_permission("imports.run"))],
)
async def upload_files_piece(
    upload_id: str, request: Request, _: str = Depends(require_operator)
) -> dict[str, Any]:
    """A batch of a folder's files: up to 500 parts named ``files``, each with its path inside
    the folder as its file name. Read here, after the key has been checked, not before."""
    form = await request.form(
        max_files=delivery_uploads.MAX_FILES_PER_PIECE,
        max_fields=delivery_uploads.MAX_FILES_PER_PIECE + 10,
    )
    try:
        items = [
            delivery_uploads.IncomingFile(name=value.filename or "", stream=value.file)
            for key, value in form.multi_items()
            if key == "files" and isinstance(value, StarletteUploadFile)
        ]
        if not items:
            raise ValidationError("Send the files as parts named 'files'.", code="delivery.piece")
        return await run_in_threadpool(
            partial(delivery_uploads.add_files, upload_id, items, owner=_upload_owner(request))
        )
    finally:
        await form.close()


@router.post(
    "/imports/uploads/{upload_id}/finish",
    status_code=202,
    response_model=UploadFinishedOut,
    dependencies=[Depends(require_permission("imports.run"))],
)
def finish_upload(
    upload_id: str,
    request: Request,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> dict[str, Any]:
    """Close the delivery. It becomes an incoming delivery on the Imports page and waits there
    for a person to accept it, as every delivery from another device does."""
    manifest = delivery_uploads.finish(upload_id, owner=_upload_owner(request))
    audit.record(
        session,
        action="import.delivery_received",
        entity_type="delivery",
        entity_id=0,
        after={
            "delivery_id": manifest["id"],
            "filename": manifest["filename"],
            "note": manifest["note"],
            "file_count": manifest["file_count"],
            "pairs_count": manifest["pairs_count"],
            "layout": manifest["layout"],
            "sender": actor,
        },
    )
    to_the_hub = hub_handoff.for_the_hub(manifest)
    return {
        "ok": True,
        "status": "pending_acceptance",
        "delivery_id": manifest["id"],
        "filename": manifest["filename"],
        "note": manifest["note"],
        "file_count": manifest["file_count"],
        "sessions_count": manifest["sessions_count"],
        "pairs_count": manifest["pairs_count"],
        "size_bytes": manifest["size_bytes"],
        "preview_items": manifest.get("preview_items", []),
        "message": (
            "Delivery received. It goes on to the hub for the client this key is tied to, "
            "where every account is checked."
            if to_the_hub
            else "Delivery received. It waits on the Imports page for the team to accept it."
        ),
        "to_the_hub": to_the_hub,
    }


@router.delete(
    "/imports/uploads/{upload_id}",
    response_model=UploadCancelledOut,
    dependencies=[Depends(require_permission("imports.run"))],
)
def cancel_upload(
    upload_id: str, request: Request, _: str = Depends(require_operator)
) -> dict[str, Any]:
    """Throw away an open delivery and everything that arrived for it."""
    delivery_uploads.cancel(upload_id, owner=_upload_owner(request))
    return {"ok": True, "upload_id": upload_id, "cancelled": True}


@router.post(
    "/imports/push",
    status_code=202,
    dependencies=[Depends(require_permission("imports.run")), Depends(a_keys_client)],
)
def push_import(
    request: Request,
    payload: ImportPushRequest,
    auto_start: bool = Query(False),
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
):
    """Push account pairs in JSON format (base64-encoded .session binary and JSON sidecar)."""
    _refuse_remote_auto_start(request, auto_start)
    if not payload.accounts:
        raise ValidationError("No accounts provided in the request payload.")

    buf = io.BytesIO()
    written = 0
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for idx, acc in enumerate(payload.accounts):
            stem = (acc.stem or acc.phone or f"account_{idx}").strip()
            stem = "".join(c for c in stem if c.isalnum() or c in "+-_.")
            if not stem:
                stem = f"account_{idx}"
            try:
                raw_session = base64.b64decode(acc.session_base64, validate=True)
            except ValueError:
                continue
            zf.writestr(f"{stem}.session", raw_session)
            sidecar_str = (
                acc.json_data if isinstance(acc.json_data, str) else json.dumps(acc.json_data)
            )
            zf.writestr(f"{stem}.json", sidecar_str)
            written += 1

    if written == 0:
        raise ValidationError("Could not decode any valid account pairs from the payload.")

    manifest = incoming_deliveries.stage_incoming_delivery(
        content=buf.getvalue(),
        filename="pushed_accounts.zip",
        note=payload.note,
        sender=actor,
        sender_ip=request.client.host if request.client else "",
        hub=_for_the_hub(request),
    )
    audit.record(
        session,
        action="import.delivery_received",
        entity_type="delivery",
        entity_id=0,
        after={
            "delivery_id": manifest["id"],
            "filename": manifest["filename"],
            "note": manifest["note"],
            "file_count": manifest["file_count"],
            "pairs_count": manifest["pairs_count"],
            "sender": actor,
        },
    )

    if auto_start:
        if not secret_box.unlocked:
            raise ConflictError(
                "The vault is locked, so an import cannot copy anything into it. Unlock it, then import.",
                code="import.vault_locked",
            )
        manifest, source = incoming_deliveries.extract_and_accept_delivery(
            manifest["id"], actor=actor
        )
        delivery_note = manifest["note"] or f"Pushed via WiFi/API by {actor}"
        task = enqueue(
            session,
            "import_path",
            {
                "source_path": str(source),
                "note": delivery_note,
                "verify_after": True,
                "check_proxies": True,
                "scan_conversations": True,
            },
        )
        incoming_deliveries.mark_delivery_task(manifest["id"], task.id)
        audit.record(
            session,
            action="import.requested",
            entity_type="task",
            entity_id=task.id,
            after={
                "source_path": str(source),
                "note": delivery_note,
                "verify_after": True,
                "check_proxies": True,
                "scan_conversations": True,
            },
        )
        return TaskOut.model_validate(task)

    return {
        "ok": True,
        "status": "pending_acceptance",
        "delivery_id": manifest["id"],
        "filename": manifest["filename"],
        "note": manifest["note"],
        "file_count": manifest["file_count"],
        "pairs_count": manifest["pairs_count"],
        "preview_items": manifest.get("preview_items", []),
        "message": "Delivery received and staged on Imports page. Waiting for operator acceptance.",
    }


@router.get("/imports/{import_id}/scan", response_model=ImportScanOut)
def import_scan(
    import_id: int,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> ImportScanOut:
    """How far the post-import health scan has got: verified, dead, 2FA, unreachable,
    and whether the exits answered."""
    if session.get(ImportRun, import_id) is None:
        raise NotFoundError(f"No import with id {import_id}.")
    return ImportScanOut(**scan_status(session, import_id))


@router.post(
    "/imports/{import_id}/rescan",
    response_model=dict,
    status_code=202,
    dependencies=[Depends(require_permission("imports.run"))],
)
def import_rescan(
    import_id: int,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> dict:
    """Re-prove every account from this import and dial the exits again."""
    if session.get(ImportRun, import_id) is None:
        raise NotFoundError(f"No import with id {import_id}.")
    return schedule_scan(session, import_id, verify=True, proxies=True, rerun=True)


@router.post(
    "/imports/{import_id}/open-folder",
    response_model=dict,
    # Explorer is a PC's; on the copy on a server there is no desktop to show it on (V2b).
    dependencies=[Depends(pc_only("Showing a folder"))],
)
def open_import_folder(
    import_id: int,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> dict:
    """Show the delivery this import read, in this machine's own file manager.

    **The path is never taken from the request.** The caller names an import by id and the
    server reads that row's own ``source_path`` — a column this application wrote when it read
    the folder. That is the whole security argument for the endpoint: it cannot be pointed at
    anything, because there is nothing to point. A path in the body would be a
    file-manager-as-a-service on a machine holding a credential vault, which is not a trade
    worth one click.

    Safe to expose to the browser for the ordinary reason this app is safe at all: it binds to
    loopback, the guard refuses any other origin, and there is one operator. It is still behind
    ``require_operator`` so it is attributable, and it is a ``POST`` because it does something.

    **A missing folder is the common answer, not a fault.** These deliveries live on the
    operator's own removable drives and get tidied up after importing; the row is history and
    outlives the files. So it is a named refusal the row can render rather than a 500 —
    ``import.folder_missing``, with the path it looked for, because *which* path is gone is the
    thing the operator needs in order to plug the right drive in.
    """
    run = session.get(ImportRun, import_id)
    if run is None:
        raise NotFoundError(f"No import with id {import_id}.")
    path = Path(run.source_path) if run.source_path else None
    if path is None or not path.exists():
        raise ConflictError(
            "That delivery folder is not on this machine any more."
            + (f" It was at {run.source_path}." if run.source_path else ""),
            code="import.folder_missing",
            details={"path": run.source_path or ""},
        )
    try:
        importing.reveal_in_file_manager(path)
    except OSError as exc:
        # As the log folder's button says it (`open_log_folder`): why, and where it is.
        raise ConflictError(
            f"The delivery folder could not be shown ({exc.strerror or exc}). It is at {path}.",
            code="import.folder_not_shown",
            details={"path": str(path)},
        ) from exc
    log.info("import.folder_opened", import_id=import_id, actor=actor)
    return {"import_id": import_id, "path": str(path)}


@router.get("/imports/folders", response_model=list[DeliveryFolderOut])
def delivery_folders(
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> list[DeliveryFolderOut]:
    """The folders beside the deliveries already imported, newest first — a list to pick from
    instead of a path to type (§237). Read-only, and never from a path the browser sent."""
    return [
        DeliveryFolderOut(
            path=folder.path,
            name=folder.name,
            parent=folder.parent,
            modified_at=folder.modified_at,
            pairs=folder.pairs,
            imported_as=folder.imported_as,
            imported_at=folder.imported_at,
        )
        for folder in importing.recent_deliveries(session)
    ]


class ActiveImportEntry(ActiveImportOut):
    """One line of ``/imports/active``: a run row with its task — or a task with no run row.

    The run row is created when the worker *starts* the task, so an import queued behind
    forty verifications, waiting for the vault, or sitting there with the worker down had no
    row and was invisible to a refreshed page, which re-attaches only from here: the wizard
    came back empty while a task it could have been watching sat in the queue. Those come
    through with ``import_id`` null, ``started_at`` as the moment they were queued, and
    ``status`` ``queued`` (pending) or ``starting`` (leased, no row written yet).
    """

    import_id: int | None = None
    processed: int | None = None
    total: int | None = None
    """How far the copy is, where a task is running it: pairs counted, and pairs in the
    folder. The queue of several folders is drawn from this one answer (**D264**)."""


#: The most unfinished runs ``/imports/active`` names. Five, when one folder was imported at
#: a time; a dozen folders are queued together now, and a run a crashed process left open
#: must not push a live one off the list.
ACTIVE_RUNS_NAMED = 30


def _copied_so_far(task: Task | None) -> tuple[int | None, int | None]:
    """``(pairs counted, pairs in the folder)`` from the task's own progress, where it has
    written any."""
    result = task.result if task is not None else None
    progress = result.get("progress") if isinstance(result, dict) else None
    if not isinstance(progress, dict):
        return None, None
    processed, total = progress.get("processed"), progress.get("total")
    return (
        processed if isinstance(processed, int) else None,
        total if isinstance(total, int) else None,
    )


@router.get("/imports/active", response_model=list[ActiveImportEntry])
def active_imports(
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> list[ActiveImportEntry]:
    """Unfinished import runs, newest first, with their live worker task when one exists —
    then every queued import that has no run row yet.

    This is the refresh-recovery hook: the Imports page reads it on mount and resumes
    polling the task it names instead of depending on transient React state.
    """
    rows = session.scalars(
        select(ImportRun)
        .where(ImportRun.finished_at.is_(None))
        .order_by(ImportRun.started_at.desc())
        .limit(ACTIVE_RUNS_NAMED)
    ).all()
    tasks = session.scalars(
        select(Task)
        .where(
            Task.kind == "import_path",
            Task.state.in_([TaskState.PENDING, TaskState.LEASED]),
        )
        .order_by(Task.id.desc())
    ).all()
    out: list[ActiveImportEntry] = []
    attached: set[int] = set()
    for run in rows:
        task = next(
            (t for t in tasks if (t.payload or {}).get("source_path") == run.source_path),
            None,
        )
        if task is not None:
            attached.add(task.id)
        processed, total = _copied_so_far(task)
        out.append(
            ActiveImportEntry(
                import_id=run.id,
                source_path=run.source_path,
                started_at=run.started_at,
                status=run.status,
                task_id=task.id if task is not None else None,
                task_state=task.state.value if task is not None else None,
                processed=processed,
                total=total,
            )
        )
    for task in tasks:
        if task.id in attached:
            continue
        out.append(
            ActiveImportEntry(
                import_id=None,
                source_path=str((task.payload or {}).get("source_path") or ""),
                started_at=task.created_at,
                status="queued" if task.state is TaskState.PENDING else "starting",
                task_id=task.id,
                task_state=task.state.value,
            )
        )
    return out


def _lifecycle(run: ImportRun) -> str:
    """``running · completed · failed · cancelled``.

    The run row's own ``status`` knows three of these. A cancellation is recorded in
    ``error`` — *cancelled by operator* the moment the button is pressed, then *cancelled by
    the operator after N of M pairs* once the importer has stopped — and reading that as
    ``failed`` told operators their own decision had gone wrong.
    """
    if run.error and run.error.startswith("cancelled by"):
        return "cancelled"
    return run.status


@router.get("/imports", response_model=list[ImportSummary])
def list_imports(
    limit: int = Query(50, ge=1, le=200),
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> list[ImportSummary]:
    rows = session.scalars(
        select(ImportRun).order_by(ImportRun.started_at.desc()).limit(limit)
    ).all()

    # What the import *did* and what Telegram then *allowed* are different facts, and the
    # row used to carry only the first. Batch08 on 2026-09-01 imported 11 and was admitted
    # 0 — every session had been revoked — and the history read "Imported 11", which is the
    # number an operator counts as stock gained. The report modal has always told the truth
    # (Taken in 11 · Admitted 0 · Refused by Telegram 11); it was one click away and the row
    # contradicted it.
    #
    # Two grouped queries rather than `scan_status` per row: that walks every account and
    # every verify task for one import, which is right for a modal and N+1 for a list.
    ids = [r.id for r in rows] or [0]
    #: The two fates Telegram itself hands down. Named once because ``admitted`` and
    #: ``refused`` below have to stay each other's complement: they are printed side by side
    #: under a total, and a row where they do not add up is worse than a row with neither.
    telegram_refused = (AccountDisposition.DEAD, AccountDisposition.BANNED)
    # What Telegram *allowed*, which is not the same as what is on disk.
    #
    # This counted every undeleted row, and that was right while a refusal deleted one
    # (**D41**). **D69** keeps the row and sets it aside — so a delivery Telegram rejected
    # entirely came out as "Imported 11 · Admitted 11 · Refused 11", which is arithmetic
    # nobody can read and the exact contradiction the comment below was written to stop.
    #
    # Only the two fates Telegram hands down are excluded. An account the *operator* parked —
    # Waiting, Duplicate, Set aside — was admitted and is still stock; it is parked, not
    # rejected, and counting it out here would answer a different question than the column asks.
    admitted = dict(
        session.execute(
            select(Account.import_id, func.count(Account.id))
            .where(
                Account.import_id.in_(ids),
                Account.deleted_at.is_(None),
                or_(
                    Account.disposition.is_(None),
                    Account.disposition.not_in(telegram_refused),
                ),
            )
            .group_by(Account.import_id)
        ).all()  # type: ignore[arg-type]
    )
    # What this delivery brought in that cannot be sold. Counted off the **accounts** since
    # **D69**: a number Telegram refuses keeps its row and is set aside under its fate, so the
    # quarantine table no longer learns about it. Every refusal before that is still counted,
    # because the migration that came with D69 gave those numbers their rows back.
    refused = dict(
        session.execute(
            select(Account.import_id, func.count(Account.id))
            .where(
                Account.import_id.in_(ids),
                Account.deleted_at.is_(None),
                Account.disposition.in_(telegram_refused),
            )
            .group_by(Account.import_id)
        ).all()  # type: ignore[arg-type]
    )
    # Sessions the delivery brought in already unable to sign in: the registrator saved them at
    # the cloud-password wall (§240). **Its own count, over the same rows `admitted` and
    # `refused` are counted over** — not a subset of `refused`, which is what it used to claim
    # and could not be: it was counted off `import_items` at *admission*, and `refused` off
    # `accounts` at *dial time*, so `walled > refused` fell out of three ordinary situations —
    # the scan has not dialled yet, the operator deleted the dead rows, or a wall session
    # verified alive after all. Two populations cannot assert containment.
    walled = dict(
        session.execute(
            select(Account.import_id, func.count(Account.id))
            .where(
                Account.import_id.in_(ids),
                Account.deleted_at.is_(None),
                Account.twofa_wall.is_(True),
            )
            .group_by(Account.import_id)
        ).all()  # type: ignore[arg-type]
    )
    uploads = {
        row.import_id: row
        for row in session.scalars(select(HubUpload).where(HubUpload.import_id.in_(ids)))
    }
    out: list[ImportSummary] = []
    for run in rows:
        summary = ImportSummary.model_validate(run)
        summary.status = _lifecycle(run)
        summary.admitted = int(admitted.get(run.id, 0))
        summary.refused = int(refused.get(run.id, 0))
        summary.twofa_wall = int(walled.get(run.id, 0))
        sending = hub_upload.view(uploads.get(run.id))
        summary.hub = HubUploadOut(**sending) if sending else None
        out.append(summary)
    return out


@router.post(
    "/imports/{import_id}/hub/send-again",
    response_model=HubUploadOut,
    dependencies=[Depends(require_permission("imports.run"))],
)
def send_import_to_the_hub_again(
    import_id: int,
    session: Session = Depends(db_session),
    actor: str = Depends(require_operator),
) -> HubUploadOut:
    """An import's upload the hub refused (H-36, D235), put back in line by a person who has
    put right what was wrong: the next turn sends it."""
    row = hub_upload.send_again(session, import_id)
    if row is None:
        raise NotFoundError(f"Import {import_id} has nothing going to the hub.")
    audit.record(
        session,
        action="import.hub_upload_sent_again",
        actor=actor,
        entity_type="import",
        entity_id=import_id,
        after={"state": row.state},
    )
    return HubUploadOut(**(hub_upload.view(row) or {}))


REPORT_ROWS = 1000
"""How many of an import's rows its report answers with (D264).

The page asks for the report the moment an import ends, and every page that opens while its
health scan runs asks again. A line for each file of a 40,000-pair folder was three and a half
megabytes, built from forty thousand objects, and a dialog that drew a table row for each. The
counts are of the whole import; the rows are for reading, those that need a person first, and
the answer says how many it left out. ``report.csv`` has every row."""


def _report_rows(session: Session, import_id: int) -> tuple[list, int]:
    """The rows an import's report answers with, and how many it leaves out.

    An import that fits is answered whole, in the order its files were met. Past
    ``REPORT_ROWS``, the files that need a person come first — a broken pair among forty
    thousand good ones is what the list is opened for — and the rest follow in their order
    until the answer is full. Columns, not rows: nothing here is changed, and building an
    object for each line was most of what this request cost.
    """
    of_this_import = ImportItem.import_id == import_id
    columns = (ImportItem.phone, ImportItem.outcome, ImportItem.detail, ImportItem.country_iso)
    total = session.scalar(select(func.count(ImportItem.id)).where(of_this_import)) or 0
    if total <= REPORT_ROWS:
        rows = session.execute(select(*columns).where(of_this_import).order_by(ImportItem.id)).all()
        return list(rows), 0

    needs_a_person = ImportItem.outcome == ImportItemOutcome.QUARANTINED
    rows = list(
        session.execute(
            select(*columns)
            .where(of_this_import, needs_a_person)
            .order_by(ImportItem.id)
            .limit(REPORT_ROWS)
        ).all()
    )
    if len(rows) < REPORT_ROWS:
        rows += session.execute(
            select(*columns)
            .where(of_this_import, ~needs_a_person)
            .order_by(ImportItem.id)
            .limit(REPORT_ROWS - len(rows))
        ).all()
    return rows, total - len(rows)


@router.get("/imports/{import_id}/report", response_model=ImportReportOut)
def import_report(
    import_id: int,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> ImportReportOut:
    run = session.get(ImportRun, import_id)
    if run is None:
        raise NotFoundError(f"No import with id {import_id}.")

    # What arrived, by country, the largest first — counted by the database, of every row
    # (D264). Countries that tie keep the order the import met them in, as they always did.
    arrived = (ImportItemOutcome.IMPORTED, ImportItemOutcome.RESOLVED)
    counted = session.execute(
        select(ImportItem.country_iso, func.count(ImportItem.id))
        .where(
            ImportItem.import_id == import_id,
            ImportItem.outcome.in_(arrived),
            ImportItem.country_iso.is_not(None),
            ImportItem.country_iso != "",
        )
        .group_by(ImportItem.country_iso)
        .order_by(func.count(ImportItem.id).desc(), func.min(ImportItem.id))
    )
    by_country = dict(counted.all())
    rows, left_out = _report_rows(session, import_id)

    warnings: list[str] = []
    if run.finished_at and not run.reconciles:
        warnings.append("Counts do not reconcile — please report this.")
    if run.imported == 0 and run.found_pairs > 0:
        warnings.append("Nothing new arrived: every item was already held or quarantined.")

    duration_ms = (
        int((run.finished_at - run.started_at).total_seconds() * 1000) if run.finished_at else 0
    )

    return ImportReportOut(
        import_id=run.id,
        source_path=run.source_path,
        found=run.found_pairs,
        imported=run.imported,
        duplicates_skipped=run.duplicates_skipped,
        quarantined=run.quarantined,
        orphans_resolved=run.orphans_resolved,
        duration_ms=duration_ms,
        by_country=by_country,
        warnings=warnings,
        items=[
            ImportItemOut(
                phone_masked=mask(phone),
                outcome=outcome.value,
                detail=detail,
                country_iso=country_iso,
            )
            for phone, outcome, detail, country_iso in rows
        ],
        items_left_out=left_out,
        reconciles=run.reconciles,
        status=_lifecycle(run),
        error=run.error,
    )


@router.get("/imports/{import_id}/report.csv")
def import_report_csv(
    import_id: int,
    errors_only: bool = False,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
):
    """The import report as a spreadsheet — one row per artefact, phone masked.

    ``errors_only=true`` narrows it to the rows that need a person: quarantined artefacts
    (broken pairs, orphans, undialable sidecars). Like every other export here, cells that
    could be read as a formula by a spreadsheet are prefixed so pasted data cannot execute.
    """
    import csv
    import io

    from fastapi.responses import StreamingResponse

    run = session.get(ImportRun, import_id)
    if run is None:
        raise NotFoundError(f"No import with id {import_id}.")

    stmt = select(ImportItem).where(ImportItem.import_id == import_id).order_by(ImportItem.id)
    if errors_only:
        stmt = stmt.where(ImportItem.outcome == ImportItemOutcome.QUARANTINED)
    items = session.scalars(stmt).all()

    def safe(value: object) -> str:
        text = "" if value is None else str(value)
        return "'" + text if text[:1] in ("=", "+", "-", "@") else text

    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["phone_masked", "outcome", "detail", "country_iso"])
    for item in items:
        writer.writerow(
            [
                safe(mask(item.phone)),
                item.outcome.value,
                safe(item.detail),
                item.country_iso or "",
            ]
        )
    buffer.seek(0)
    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": attachment(f"batch-{batch_id(import_id)}-report.csv")},
    )


@router.get("/quarantine", response_model=list[QuarantineOut])
def list_quarantine(
    reason: str | None = None,
    include_resolved: bool = False,
    import_id: int | None = None,
    files_only: bool = False,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> list[QuarantineOut]:
    """Quarantined artefacts.

    ``import_id`` narrows to one delivery, and ``files_only`` drops the two reasons that are
    about a *number* rather than a file — a refused session and a banned account, which are
    the historical record of every number refused before **D69** — a refusal keeps the row now,
    and Inventory's *Dead* tab is where those numbers live. Together they answer the one question
    an import report asks: what arrived in this folder that could not be read.
    """
    stmt = select(QuarantineItem).order_by(QuarantineItem.created_at.desc())
    if reason:
        stmt = stmt.where(QuarantineItem.reason == reason)
    if import_id is not None:
        stmt = stmt.where(QuarantineItem.import_id == import_id)
    if files_only:
        stmt = stmt.where(QuarantineItem.reason.not_in(list(REFUSED_REASONS)))
    if not include_resolved:
        stmt = stmt.where(QuarantineItem.resolved_at.is_(None))

    return [
        QuarantineOut(
            id=row.id,
            reason=row.reason.value,
            phone_masked=mask(row.phone) if row.phone else None,
            filename=row.filename,
            note=row.note,
            created_at=row.created_at,
            resolved_at=row.resolved_at,
            import_id=row.import_id,
        )
        for row in session.scalars(stmt).all()
    ]


@router.post(
    "/quarantine/resolve",
    response_model=list[QuarantineOut],
    dependencies=[Depends(require_permission("inventory.write"))],
)
def resolve_quarantine_items(
    body: QuarantineResolveIn,
    session: Session = Depends(db_session),
    operator: str = Depends(require_operator),
) -> list[QuarantineOut]:
    """Mark open quarantine items as seen. **Nothing is deleted.**

    The files stay in ``data/quarantine/`` with the verdict Telegram gave — that is what
    separates quarantine from a silent skip (**F1**, **F2**). This records only that a person
    has looked, so a heap of correctly-refused sessions stops being reported as work.

    Either name the ``ids`` or name a ``reason``; asking for neither is refused, because
    "resolve everything" is not something to do by accident.
    """
    changed = resolve_quarantine(session, ids=body.ids, reason=body.reason)
    if changed:
        audit.record(
            session,
            action="quarantine.resolved",
            entity_type="quarantine",
            entity_id=None,
            actor=operator,
            after={
                "count": len(changed),
                "reason": body.reason,
                "numbers": len({row.phone for row in changed if row.phone}),
            },
        )
        log.info("quarantine.resolved", count=len(changed), reason=body.reason, actor=operator)
    return [
        QuarantineOut(
            id=row.id,
            reason=row.reason.value,
            phone_masked=mask(row.phone) if row.phone else None,
            filename=row.filename,
            note=row.note,
            created_at=row.created_at,
            resolved_at=row.resolved_at,
            import_id=row.import_id,
        )
        for row in changed
    ]


@router.get("/tasks:dead", response_model=list[DeadTaskOut])
def list_dead_tasks(
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> list[DeadTaskOut]:
    """Background work that gave up and nobody has looked at, newest first.

    The bell's *"background work gave up"* counts exactly these, and sends the operator to the
    Lanes tab, which lists them with *Retry* where this server will retry and *Dismiss*. Until
    then the notice opened Site Settings, where no task was listed, and ``dismiss`` had no
    caller.
    """
    rows = session.scalars(
        select(Task)
        .where(Task.state == TaskState.DEAD, Task.acknowledged_at.is_(None))
        .order_by(Task.updated_at.desc(), Task.id.desc())
    ).all()
    phones_by_account: dict[int, str] = {}
    for part in in_parts({task.account_id for task in rows if task.account_id}):
        phones_by_account |= dict(
            session.execute(select(Account.id, Account.phone).where(Account.id.in_(part))).all()
        )
    out: list[DeadTaskOut] = []
    for task in rows:
        payload = task.payload or {}
        phone = str(payload.get("phone") or "") or phones_by_account.get(task.account_id) or None
        source = str(payload.get("source_path") or "")
        about = Path(source).name or source if source else (f"+{phone}" if phone else None)
        out.append(
            DeadTaskOut(
                id=task.id,
                kind=task.kind,
                phone=phone,
                about=about,
                last_error=task.last_error,
                attempts=task.attempts,
                gave_up_at=task.updated_at,
                retryable=task.kind in _CANCELLABLE_KINDS,
            )
        )
    return out


@router.get("/tasks/{task_id}", response_model=TaskOut)
def get_task(
    task_id: int,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> TaskOut:
    task = session.get(Task, task_id)
    if task is None:
        raise NotFoundError(f"No task with id {task_id}.")
    return TaskOut.model_validate(task)


_CANCELLABLE_KINDS = ("import_path", "conversation_scan")

#: Work that may be withdrawn **only while it waits** — never once the worker has taken it, and
#: never retried from here (it is not in ``_CANCELLABLE_KINDS``, which ``retry`` reads too).
#:
#: A sale run held back because every connected account is mid-run waits for the first to be
#: free, which is what *whichever is free* promises; until 2026-11-18 nothing could take it back,
#: so a run the operator no longer wanted started by itself when an account came free (the
#: audit's F6). Once leased, ``run_offers`` may already have opened its run row and be talking to
#: a buyer, and marking the task dead would stop nothing and say it had: that run is stopped from
#: its console (``POST /sell/runs/{id}/stop``), which finishes the account it is on.
_CANCELLABLE_WHILE_PENDING = ("sell_run",)


def _require_task_permission(principal: Principal, task: Task) -> None:
    """``inventory.write`` acts on any background task, as it always has. An import is the
    importer's own: whoever may start one (``imports.run``) may stop or re-queue it too —
    the wizard offers *Cancel* and *Retry* in the same breath as *Import*, and used to answer
    the person who had just started the run with *"It needs: Change stock"*. A sale run waiting
    in the queue is its starter's in the same way: ``sell.run`` starts it, and withdraws it."""
    if principal.allows("inventory.write"):
        return
    if task.kind == "import_path" and principal.allows("imports.run"):
        return
    if task.kind == "sell_run" and principal.allows("sell.run"):
        return
    needed = (
        "Import or Change stock"
        if task.kind == "import_path"
        else "Sell or Change stock"
        if task.kind == "sell_run"
        else "Change stock"
    )
    raise ForbiddenError(
        f"Your role cannot do this. It needs: {needed}. Ask an owner for the permission."
    )


@router.post(
    "/tasks/{task_id}/cancel",
    response_model=TaskOut,
    # Which of them it needs depends on the task (`_require_task_permission`); the door names
    # the choices, so a key holding one of them is let as far as that question.
    dependencies=[Depends(require_any_permission("inventory.write", "imports.run", "sell.run"))],
)
def cancel_task(
    task_id: int,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_principal),
) -> TaskOut:
    """Cancel a queued or running import or conversation-scan task, or a sale run still
    waiting in the queue.

    Only PENDING/LEASED tasks can be cancelled; a task already done cannot be undone from
    here. The worker never starts a DEAD task. A running import stops at the next pair — the
    importer reads its task row between pairs — and closes its own run row with how far it
    got; any unfinished run/scan row is closed here as well, so a run whose process is gone
    never reads "running" forever. A sale run only while it is PENDING
    (:data:`_CANCELLABLE_WHILE_PENDING`): nothing has been sent and no run row exists.
    """
    task = session.get(Task, task_id)
    if task is None:
        raise NotFoundError(f"No task with id {task_id}.")
    if task.kind in _CANCELLABLE_WHILE_PENDING:
        _require_task_permission(principal, task)
        _withdraw_while_it_waits(session, task, actor=principal.username)
        return TaskOut.model_validate(task)
    if task.kind not in _CANCELLABLE_KINDS:
        raise ConflictError(f"A {task.kind} task cannot be cancelled.")
    _require_task_permission(principal, task)
    if task.state not in (TaskState.PENDING, TaskState.LEASED):
        raise ConflictError(f"A {task.state.value} task cannot be cancelled.")
    _cancel(session, task, actor=principal.username)
    return TaskOut.model_validate(task)


def _withdraw_while_it_waits(session: Session, task: Task, *, actor: str) -> None:
    """Withdraw a queued sale run — if, and only if, the worker has not taken it.

    Compare-and-set, the way the worker's own claim is (``worker.claim_one``). Read-then-write
    would lose to a claim landing between the two, and mark dead a run that had already begun.
    So the first write is conditional on the row still being ``pending``; it changes nothing a
    reader acts on, and it is this transaction's claim on the database's one write lock until
    it commits. The worker's claim — conditional on ``pending`` too — then waits for that
    commit and finds the task withdrawn. The withdrawal itself is ``Task.withdraw``, the one
    place that takes work out of the queue on purpose and marks it seen.
    """
    still_waiting = session.execute(
        update(Task)
        .where(Task.id == task.id, Task.state == TaskState.PENDING)
        .values(last_error="cancelled by operator")
    ).rowcount
    session.refresh(task)
    if still_waiting != 1:
        if task.state is TaskState.LEASED:
            raise ConflictError(
                "This run has started. Stop it from its console instead: it finishes the "
                "account it is on, and nothing more is offered.",
                code="run.already_started",
            )
        raise ConflictError(f"A {task.state.value} run cannot be cancelled.")
    task.withdraw("cancelled by operator")
    audit.record(
        session,
        action="task.cancelled",
        entity_type="task",
        entity_id=task.id,
        actor=actor,
        after={"kind": task.kind, "state": "dead", "was": "pending"},
    )


def _cancel(session: Session, task: Task, *, actor: str) -> None:
    """Mark a queued or running task DEAD and close what it owns — the body of
    :func:`cancel_task`, shared with :func:`stop_import` so the two doors agree."""
    never_started = task.state is TaskState.PENDING
    task.withdraw("cancelled by operator")

    if task.kind == "import_path":
        source = str((task.payload or {}).get("source_path") or "")
        if source:
            for run in session.scalars(
                select(ImportRun).where(
                    ImportRun.source_path == source, ImportRun.finished_at.is_(None)
                )
            ):
                run.finished_at = utcnow()
                run.error = "cancelled by operator"
            if never_started:
                # Nothing is reading the tree and nothing will: a delivery staged for this
                # task has no run coming. A running one is tidied by the importer as it stops.
                # The tree only — nothing of the delivery has been imported, so the archive
                # stays and its card can be accepted again (review I4).
                incoming_deliveries.tidy_staged_source(Path(source), finished=False)
    else:  # conversation_scan
        scan_id = (task.payload or {}).get("scan_id")
        if scan_id is not None:
            scan = session.get(ConversationScan, int(scan_id))
            if scan is not None and scan.status in (
                ConversationScanStatus.PENDING,
                ConversationScanStatus.RUNNING,
            ):
                scan.status = ConversationScanStatus.CANCELLED
                scan.finished_at = utcnow()
                scan.error = "cancelled by operator"

    audit.record(
        session,
        action="task.cancelled",
        entity_type="task",
        entity_id=task.id,
        actor=actor,
        after={"kind": task.kind, "state": "dead"},
    )


@router.post(
    "/imports/{import_id}/stop",
    response_model=ImportStopOut,
    dependencies=[Depends(require_permission("imports.run"))],
)
def stop_import(
    import_id: int,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_principal),
) -> ImportStopOut:
    """*Stop importing*: everything this import still has running, from one button.

    Two halves, and the page shows one button over both. The **copy** — a live
    ``import_path`` task for this run — is cancelled exactly as ``POST /tasks/{id}/cancel``
    does it: the importer stops at the next pair, what was copied stays, the folder is
    untouched, and no scan is scheduled for what it copied. The **health scan** — every
    ``verify_account`` (and fresh-exit retry) not yet started for this import's accounts, and
    the exit check queued with them — is withdrawn (``importing.stop_scan``); a dial already in
    flight finishes and records its verdict. Idempotent: pressed again, or on a run with
    nothing left running, it answers with zeros rather than a conflict.

    Whoever may start an import may stop it (``imports.run``), the rule *Cancel* already
    follows.
    """
    run = session.get(ImportRun, import_id)
    if run is None:
        raise NotFoundError(f"No import with id {import_id}.")
    copy_stopped = False
    for task in session.scalars(
        select(Task)
        .where(Task.kind == "import_path", Task.state.in_([TaskState.PENDING, TaskState.LEASED]))
        .order_by(Task.id.desc())
    ):
        if str((task.payload or {}).get("source_path") or "") != run.source_path:
            continue
        _require_task_permission(principal, task)
        _cancel(session, task, actor=principal.username)
        copy_stopped = True
    scan = importing.stop_scan(session, import_id, actor=principal.username)
    return ImportStopOut(
        import_id=import_id,
        copy_stopped=copy_stopped,
        source=stop_source_kind(run.source_path),
        **scan,
    )


def stop_source_kind(source_path: str) -> str:
    """Whose files a stopped import was reading, for the sentence the page says about them
    (review I4): the operator's own ``folder`` is untouched; a ``delivery`` sent to the app
    is kept on its card; an ``archive`` of the operator's that the app unpacked is still
    where it was."""
    return incoming_deliveries.staged_kind(Path(source_path))


@router.post(
    "/tasks/{task_id}/retry",
    response_model=TaskOut,
    dependencies=[Depends(require_any_permission("inventory.write", "imports.run"))],
)
def retry_task(
    task_id: int,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_principal),
) -> TaskOut:
    """Re-queue a failed or dead import/scan task with a clean slate.

    For an import, the worker starts a fresh run row (a cancelled run's row is already
    closed). For a scan, the same ``scan_id`` is reused, so a retry replaces that scan's
    rows instead of duplicating them.
    """
    task = session.get(Task, task_id)
    if task is None:
        raise NotFoundError(f"No task with id {task_id}.")
    if task.kind not in _CANCELLABLE_KINDS:
        raise ConflictError(f"A {task.kind} task cannot be retried.")
    _require_task_permission(principal, task)
    if task.state not in (TaskState.FAILED, TaskState.DEAD):
        raise ConflictError(f"A {task.state.value} task cannot be retried; it is not failed.")
    if task.kind == "import_path":
        source = str((task.payload or {}).get("source_path") or "")
        if (
            source
            and incoming_deliveries.is_staged_source(Path(source))
            and not Path(source).exists()
        ):
            # The staged plaintext went with the run it was unpacked for; a retry over the
            # empty path would only fail again, three times, with a less useful sentence.
            raise ConflictError(
                "The files this delivery was unpacked into were removed when the import "
                "ended. If it did not finish, the delivery is back on the Imports page: "
                "accept it again there, and what was already imported is skipped. "
                "Otherwise send it again.",
                code="import.folder_missing",
                details={"path": source},
            )

    task.state = TaskState.PENDING
    task.attempts = 0
    task.next_run_at = utcnow()
    task.lease_owner = None
    task.lease_until = None
    task.last_error = None
    # A task queued again is not a task anybody has accepted the failure of. If it dies a
    # second time it is news again, and must be reported again.
    task.acknowledged_at = None

    audit.record(
        session,
        action="task.retried",
        entity_type="task",
        entity_id=task.id,
        actor=principal.username,
        after={"kind": task.kind, "state": "pending"},
    )
    return TaskOut.model_validate(task)


@router.post(
    "/tasks/{task_id}/dismiss",
    response_model=TaskOut,
    dependencies=[Depends(require_permission("inventory.write"))],
)
def dismiss_task(
    task_id: int,
    session: Session = Depends(db_session),
    operator: str = Depends(require_operator),
) -> TaskOut:
    """Accept that a dead task is not going to succeed, and stop being told about it.

    ``dead`` is terminal, so *"background work gave up"* counted the row for ever and the only
    exit offered was **retry** — which is no exit at all for work that fails the same way every
    time. A conversation scan against an account Telegram will not finish signing in to is dead
    on attempt one, two and three alike.

    This changes nothing about the task. The state stays ``dead``, the error stays readable and
    the attempt count stays as it was; the row simply carries the fact that a person has seen
    it. Retry still works afterwards, and clears the acknowledgement with it.
    """
    task = session.get(Task, task_id)
    if task is None:
        raise NotFoundError(f"No task with id {task_id}.")
    if task.state is not TaskState.DEAD:
        raise ConflictError(
            f"A {task.state.value} task cannot be dismissed; only a dead one can, and this "
            "one may still run."
        )
    if task.acknowledged_at is not None:
        return TaskOut.model_validate(task)

    task.acknowledged_at = utcnow()
    audit.record(
        session,
        action="task.dismissed",
        entity_type="task",
        entity_id=task.id,
        actor=operator,
        after={"kind": task.kind, "last_error": task.last_error},
    )
    return TaskOut.model_validate(task)
