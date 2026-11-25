"""Center hands a client's delivery to the hub (**H-28**, D234).

A client sends account files to center.sabamobela.com/upload with a key staff tied to them
(H-26). Those files used to wait here, on center's disk, for a person to accept them into
center's own stock -- a second store of accounts the hub knew nothing of. They go to the hub
now, where every client's files are kept, assigned and leased from.

**What happens to one delivery.** It is staged as it always was, with one thing more in its
manifest: ``hub`` -- whose it is (the tenant, from the key's own row) and where the hand-off
has got to. This module then:

1. pairs the files as the importer does -- a ``.session`` with the ``.json`` of the same folder
   and name -- in an order that is the same every time it is asked;
2. splits them into **parts**, each a batch at the hub;
3. for each part: bundles and **seals** every account to the hub's intake key, here, as a
   client's own program does on the client's PC (D189) -- the hub's door cannot open what it is
   sent, only its worker can; sends the sealed files in pieces; commits;
4. when every part is committed, **removes the files from center** -- the plain ones that
   arrived and the sealed copies -- and leaves the manifest, which says *sent to the hub*;
5. asks the hub afterwards how each batch came out, and keeps the counts beside it.

**Sent again, it is the same batch.** Sealing is random: the same account sealed twice is two
different files. So a part's sealed files and its batch id are written down **before** the hub
is told of the batch, and a hand-off that is cut short -- a restart, a dropped line -- sends
those same bytes again: the hub finds the batch by its id and manifest, says how far each file
got, and nothing is there twice.

**It keeps trying.** The hub out of reach is not an error to show anyone: the hand-off waits,
longer each time, and goes on. What the hub *refuses* -- a suspended client, a limit staff set
-- is a different thing: the delivery is **parked** with the hub's own sentence, for a person
to read on Imports and send again once it is put right.

Only on the server, with the hub connected. A PC neither receives deliveries from other
machines nor has a hub to hand them to.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import threading
import uuid
import zipfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any

from ..infra import hub_staff
from ..infra.db import utcnow
from ..infra.hub_staff import HubNotConnected, HubUnavailable
from ..infra.logging import get_logger
from . import incoming_deliveries

log = get_logger("hub_handoff")

#: The most accounts, and the most bytes of them, in one part: one batch at the hub. Far under
#: the hub's own ceilings (100,000 files and 2 GiB), so that a part is minutes of work and a
#: part sent again is not much sent twice.
PART_ACCOUNTS = 2_000
PART_BYTES = 256 * 1024**2
#: How much of one sealed file goes in one request (the hub takes 8 MiB).
PIECE_BYTES = 4 * 1024**2
#: Deliveries worked on in one pass, oldest first.
PER_PASS = 2
#: How long to wait before trying again, after each failure in a row; the last holds.
WAITS = (
    timedelta(minutes=1),
    timedelta(minutes=5),
    timedelta(minutes=15),
    timedelta(hours=1),
)
#: What the hub refuses that waiting will not change: a person reads why, and sends again.
_PARKS = {403, 404, 413}

WAITING, SENT, DONE, PARKED = "waiting", "sent", "done", "parked"

_one_pass = threading.Lock()


class Parked(Exception):
    """The hub refused the delivery for a reason only a person can put right."""


class _TryLater(Exception):
    """The hub could not be reached, or was busy: nothing is wrong with the delivery."""


def record(tenant: str, key: str) -> dict[str, Any]:
    """What a delivery's manifest says of its hand-off when it is staged: whose it is, by which
    key it came, and that nothing has been sent yet."""
    return {
        "tenant": tenant,
        "key": key,
        "state": WAITING,
        "attempts": 0,
        "next_try_at": None,
        "error": None,
        "batches": [],
    }


def for_the_hub(manifest: dict[str, Any]) -> bool:
    """A delivery that is a client's, and so the hub's to hold -- never imported here."""
    return isinstance(manifest.get("hub"), dict)


# ------------------------------------------------------------------ the manifest, kept whole


def _save(directory: Path, manifest: dict[str, Any]) -> None:
    """Written beside itself and moved into place: a manifest is never half of one."""
    target = directory / "manifest.json"
    scratch = directory / "manifest.json.writing"
    scratch.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    scratch.replace(target)


def _directory(delivery_id: str) -> Path:
    return incoming_deliveries._delivery_dir(delivery_id)


# ------------------------------------------------------------------ the accounts, in one order


@dataclass(frozen=True, slots=True)
class _Account:
    """One account as the importer pairs it: where it lay, and its files, read when asked."""

    where: str
    files: tuple[tuple[str, Callable[[], bytes]], ...]
    size: int


def _paired(entries: list[tuple[PurePosixPath, int, Callable[[], bytes]]]) -> list[_Account]:
    """A ``.session`` with the ``.json`` of the same folder and name. A ``.json`` alone is no
    account and is left; the order is by folder and name, the same every time."""
    found: dict[str, dict[str, tuple[str, int, Callable[[], bytes]]]] = {}
    for rel, size, read in entries:
        suffix = rel.suffix.lower()
        if suffix not in (".session", ".json"):
            continue
        where = (rel.parent / rel.stem).as_posix()
        found.setdefault(where, {})[suffix] = (rel.name, size, read)
    accounts: list[_Account] = []
    for where in sorted(found):
        pair = found[where]
        if ".session" not in pair:
            continue
        files = [pair[".session"]] + ([pair[".json"]] if ".json" in pair else [])
        accounts.append(
            _Account(
                where=where,
                files=tuple((name, read) for name, _size, read in files),
                size=sum(size for _name, size, _read in files),
            )
        )
    return accounts


@contextmanager
def _accounts(directory: Path, manifest: dict[str, Any]) -> Iterator[list[_Account]]:
    """The delivery's accounts, from the folder or the archive it arrived as."""
    if manifest.get("layout") == "files":
        root = directory / "files"
        yield _paired(
            [
                (rel, path.stat().st_size, path.read_bytes)
                for path, rel in incoming_deliveries._folder_files(root)
            ]
        )
        return
    # The archive this app wrote beside the manifest -- never a path read back out of it.
    archive = directory / Path(manifest.get("filename") or "accounts.zip").name
    with zipfile.ZipFile(archive) as zf:
        members = incoming_deliveries.account_members(zf, large=bool(manifest.get("large")))

        def reader(info: zipfile.ZipInfo) -> Callable[[], bytes]:
            return lambda: zf.read(info)

        yield _paired([(rel, info.file_size, reader(info)) for info, rel in members])


def _parts(accounts: list[_Account]) -> list[list[_Account]]:
    parts: list[list[_Account]] = []
    current: list[_Account] = []
    size = 0
    for account in accounts:
        if current and (len(current) >= PART_ACCOUNTS or size + account.size > PART_BYTES):
            parts.append(current)
            current, size = [], 0
        current.append(account)
        size += account.size
    if current:
        parts.append(current)
    return parts


# ------------------------------------------------------------------ one part, sealed once


def _sealed(folder: Path, part: list[_Account], key: tuple[str, str]) -> dict[str, Any]:
    """The part's sealed files and its batch id, made once and kept until the hub has them.

    Found whole from an earlier try, they are used as they are -- the same bytes, so the same
    batch. Otherwise they are made: each account bundled and sealed to the intake key.
    """
    from app.hub.sealing import bundle, seal, x25519_public_raw  # noqa: F401 - the hub's own seal

    listing = folder / "part.json"
    if listing.is_file():
        try:
            kept = json.loads(listing.read_text(encoding="utf-8"))
            if len(kept["files"]) == len(part) and all(
                (folder / f"{place:06d}.sealed").stat().st_size == entry["size"]
                for place, entry in enumerate(kept["files"])
            ):
                return kept
        except (OSError, ValueError, KeyError, TypeError):
            pass
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    kid, public = key
    recipient = _public_key(public)
    files: list[dict[str, Any]] = []
    for place, account in enumerate(part):
        blob = seal(bundle([(name, read()) for name, read in account.files]), recipient, kid)
        (folder / f"{place:06d}.sealed").write_bytes(blob)
        files.append(
            {"name": f"{place:06d}", "size": len(blob), "sha256": hashlib.sha256(blob).hexdigest()}
        )
    kept = {"batch_id": str(uuid.uuid4()), "files": files}
    scratch = folder / "part.json.writing"
    scratch.write_text(json.dumps(kept), encoding="utf-8")
    scratch.replace(listing)
    return kept


def _public_key(value: str) -> Any:
    """The intake key's public half, from the base64url the hub gives it as."""
    import base64

    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PublicKey

    raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    return X25519PublicKey.from_public_bytes(raw)


# ------------------------------------------------------------------ the hub's door, step by step


def _ask(method: str, path: str, *, person: str, **more: Any) -> Any:
    try:
        return hub_staff.deliver(method, path, person=person, **more)
    except (HubUnavailable, HubNotConnected) as away:
        raise _TryLater(away.message) from None


def _said(answer: Any) -> tuple[str, str, dict[str, Any]]:
    """The hub's code and sentence in a refusal, and the rest of what it said."""
    try:
        error = answer.json().get("error") or {}
    except (ValueError, AttributeError):
        error = {}
    if not isinstance(error, dict):
        error = {}
    return (
        str(error.get("code") or ""),
        str(error.get("message") or f"The hub answered {answer.status_code}."),
        error,
    )


def _refused(answer: Any) -> Exception:
    code, message, _ = _said(answer)
    if answer.status_code in _PARKS:
        return Parked(message)
    if answer.status_code == 429:
        return _TryLater(message)
    return _TryLater(f"{message} ({code or answer.status_code})")


def _intake_key(person: str) -> tuple[str, str]:
    answer = _ask("GET", "intake/key", person=person)
    if answer.status_code != 200:
        raise _refused(answer)
    body = answer.json()
    return str(body["kid"]), str(body["public_key"])


def _send_file(base: str, folder: Path, place: int, size: int, *, person: str) -> None:
    """One sealed file, in pieces, from wherever the hub got to."""
    if size == 0:
        return
    data = (folder / f"{place:06d}.sealed").read_bytes()
    start, resets = 0, 0
    while start < size:
        end = min(start + PIECE_BYTES, size) - 1
        answer = _ask(
            "PUT",
            f"{base}/files/{place}",
            person=person,
            content=data[start : end + 1],
            headers={"Content-Range": f"bytes {start}-{end}/{size}"},
        )
        if answer.status_code == 200:
            got = answer.json()
            if got.get("state") != "pending":
                return  # every byte is there
            start = max(int(got.get("received", end + 1)), start + 1)
            continue
        code, _message, error = _said(answer)
        if answer.status_code == 409 and code == "OUT_OF_ORDER":
            start = int(error.get("received", 0))  # the hub has this much: go on from there
            continue
        if answer.status_code == 422 and code == "CHECKSUM" and resets < 1:
            start, resets = 0, resets + 1  # it threw the file away: once more, from nothing
            continue
        raise _refused(answer)


def _send_part(
    tenant: str, kept: dict[str, Any], folder: Path, note: str, *, person: str
) -> dict[str, Any]:
    """Open the batch (or find it), send what is missing, commit. The hub's last word on it."""
    base = f"intake/{tenant}/batches/{kept['batch_id']}"
    opened = _ask(
        "POST",
        f"intake/{tenant}/batches",
        person=person,
        json_body={"batch_id": kept["batch_id"], "files": kept["files"], "note": note[:200]},
    )
    if opened.status_code not in (200, 201):
        raise _refused(opened)
    if opened.json().get("state") != "open":
        return opened.json()  # committed on an earlier try, whose answer was lost
    for place, entry in enumerate(kept["files"]):
        _send_file(base, folder, place, int(entry["size"]), person=person)
    committed = _ask("POST", f"{base}/commit", person=person)
    if committed.status_code == 409 and _said(committed)[0] == "INCOMPLETE":
        for place in _said(committed)[2].get("missing") or []:
            _send_file(
                base, folder, int(place), int(kept["files"][int(place)]["size"]), person=person
            )
        committed = _ask("POST", f"{base}/commit", person=person)
    if committed.status_code != 200:
        raise _refused(committed)
    return committed.json()


# ------------------------------------------------------------------ one delivery


def _hand_over(delivery_id: str) -> None:
    directory = _directory(delivery_id)
    manifest = incoming_deliveries.get_incoming_delivery(delivery_id)
    hub = manifest["hub"]
    tenant, person = str(hub["tenant"]), f"key:{hub['key']}"
    note = f"{manifest.get('note') or 'Delivery'} · center {delivery_id}"
    key = _intake_key(person)
    work = directory / "hub"
    with _accounts(directory, manifest) as accounts:
        if not accounts:
            raise Parked("This delivery holds no account the hub can take: no .session file.")
        parts = _parts(accounts)
        done = {entry["part"] for entry in hub["batches"]}
        for number, part in enumerate(parts):
            if number in done:
                continue
            folder = work / f"{number:04d}"
            kept = _sealed(folder, part, key)
            answer = _send_part(tenant, kept, folder, note, person=person)
            hub["batches"].append(
                {
                    "part": number,
                    "batch_id": kept["batch_id"],
                    "files": len(kept["files"]),
                    "state": answer.get("state", "received"),
                }
            )
            _save(directory, manifest)  # this part is the hub's now, whatever comes next
            shutil.rmtree(folder, ignore_errors=True)
    # Every part is committed: the hub has the files, and center keeps none of them.
    if manifest.get("layout") == "files":
        shutil.rmtree(directory / "files", ignore_errors=True)
    else:
        (directory / Path(manifest.get("filename") or "accounts.zip").name).unlink(missing_ok=True)
    shutil.rmtree(work, ignore_errors=True)
    manifest["status"] = "sent_to_hub"
    manifest["zip_path"] = ""
    hub.update(state=SENT, error=None, next_try_at=None, sent_at=utcnow().isoformat())
    _save(directory, manifest)
    log.info("hub_handoff.sent", delivery_id=delivery_id, batches=len(hub["batches"]))


def _outcome(delivery_id: str) -> None:
    """How the hub's worker made of each batch, copied beside it; *done* when all are."""
    directory = _directory(delivery_id)
    manifest = incoming_deliveries.get_incoming_delivery(delivery_id)
    hub = manifest["hub"]
    person = f"key:{hub['key']}"
    for entry in hub["batches"]:
        if entry.get("state") in ("done", "failed"):
            continue
        answer = _ask("GET", f"intake/{hub['tenant']}/batches/{entry['batch_id']}", person=person)
        if answer.status_code != 200:
            raise _refused(answer)
        said = answer.json()
        entry.update(
            state=said.get("state"), accounts=said.get("accounts"), error=said.get("error")
        )
    totals = {"accepted": 0, "duplicate": 0, "rejected": 0, "quarantined": 0}
    for entry in hub["batches"]:
        for name in totals:
            totals[name] += int((entry.get("accounts") or {}).get(name, 0))
    hub["accounts"] = totals
    if all(entry.get("state") in ("done", "failed") for entry in hub["batches"]):
        hub["state"] = DONE
        hub["done_at"] = utcnow().isoformat()
    _save(directory, manifest)


def _due(hub: dict[str, Any], now: datetime) -> bool:
    again = hub.get("next_try_at")
    return not again or datetime.fromisoformat(again) <= now


def _put_off(delivery_id: str, reason: str, *, parked: bool) -> None:
    directory = _directory(delivery_id)
    manifest = incoming_deliveries.get_incoming_delivery(delivery_id)
    hub = manifest["hub"]
    hub["error"] = reason[:300]
    if parked:
        hub.update(state=PARKED, next_try_at=None)
    else:
        hub["attempts"] = int(hub.get("attempts", 0)) + 1
        wait = WAITS[min(hub["attempts"], len(WAITS)) - 1]
        hub["next_try_at"] = (utcnow() + wait).isoformat()
    _save(directory, manifest)


def send_again(delivery_id: str) -> dict[str, Any]:
    """A parked delivery, put back in line by a person who has put right what the hub refused."""
    directory = _directory(delivery_id)
    manifest = incoming_deliveries.get_incoming_delivery(delivery_id)
    hub = manifest.get("hub")
    if not isinstance(hub, dict) or hub.get("state") not in (PARKED, WAITING):
        return manifest
    hub.update(state=WAITING, attempts=0, next_try_at=None, error=None)
    _save(directory, manifest)
    return manifest


def sweep(*, limit: int = PER_PASS) -> dict[str, Any]:
    """One pass: hand over the deliveries that wait and are due, oldest first, and ask how the
    ones already sent came out. Answers what it did."""
    if not hub_staff.connected():
        return {"skipped": "no hub connected"}
    if not _one_pass.acquire(blocking=False):
        return {"skipped": "a pass is still running"}
    try:
        now = utcnow()
        sent: list[str] = []
        waiting: list[str] = []
        parked: list[str] = []
        asked: list[str] = []
        manifests = [
            manifest
            for manifest in reversed(incoming_deliveries.list_incoming_deliveries())
            if for_the_hub(manifest)
        ]
        for manifest in manifests:
            delivery_id, hub = manifest["id"], manifest["hub"]
            if hub.get("state") == WAITING and _due(hub, now) and len(sent) < limit:
                try:
                    _hand_over(delivery_id)
                    sent.append(delivery_id)
                except Parked as refusal:
                    _put_off(delivery_id, str(refusal), parked=True)
                    parked.append(delivery_id)
                    log.warning("hub_handoff.parked", delivery_id=delivery_id, reason=str(refusal))
                except _TryLater as later:
                    _put_off(delivery_id, str(later), parked=False)
                    waiting.append(delivery_id)
                    log.info("hub_handoff.waiting", delivery_id=delivery_id, reason=str(later))
            elif hub.get("state") == SENT:
                try:
                    _outcome(delivery_id)
                    asked.append(delivery_id)
                except (Parked, _TryLater) as later:
                    log.info(
                        "hub_handoff.outcome_later", delivery_id=delivery_id, reason=str(later)
                    )
        return {"sent": sent, "waiting": waiting, "parked": parked, "asked": asked}
    finally:
        _one_pass.release()
