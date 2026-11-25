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
   sent, only its worker can; sends the sealed files in pieces; commits (`hub_sending`, which
   a team member's desktop sends by too);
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

import json
import shutil
import threading
import zipfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any

from ..infra import hub_staff
from ..infra.db import utcnow
from ..infra.hub_staff import HubNotConnected, HubUnavailable
from ..infra.logging import get_logger
from . import hub_sending, incoming_deliveries
from .hub_sending import DONE, PARKED, SENT, WAITING, Ask, Item, Parked, TryLater

log = get_logger("hub_handoff")

#: The most accounts, and the most bytes of them, in one part (`hub_sending`): here so that a
#: test, or a setting one day, can make a part smaller for center alone.
PART_ACCOUNTS = hub_sending.PART_ACCOUNTS
PART_BYTES = hub_sending.PART_BYTES
#: Deliveries worked on in one pass, oldest first.
PER_PASS = 2

_one_pass = threading.Lock()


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


def _paired(entries: list[tuple[PurePosixPath, int, Callable[[], bytes]]]) -> list[Item]:
    """A ``.session`` with the ``.json`` of the same folder and name. A ``.json`` alone is no
    account and is left; the order is by folder and name, the same every time."""
    found: dict[str, dict[str, tuple[str, int, Callable[[], bytes]]]] = {}
    for rel, size, read in entries:
        suffix = rel.suffix.lower()
        if suffix not in (".session", ".json"):
            continue
        where = (rel.parent / rel.stem).as_posix()
        found.setdefault(where, {})[suffix] = (rel.name, size, read)
    accounts: list[Item] = []
    for where in sorted(found):
        pair = found[where]
        if ".session" not in pair:
            continue
        files = [pair[".session"]] + ([pair[".json"]] if ".json" in pair else [])
        accounts.append(
            Item(
                where=where,
                files=tuple((name, read) for name, _size, read in files),
                size=sum(size for _name, size, _read in files),
            )
        )
    return accounts


@contextmanager
def _accounts(directory: Path, manifest: dict[str, Any]) -> Iterator[list[Item]]:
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


# ------------------------------------------------------------------ center, at the hub's door


def _asking(tenant: str, person: str) -> Ask:
    """One request to the hub's intake for this client, as center, for the key the files came
    by. The hub out of reach is no failure of the delivery: it is tried again."""

    def ask(method: str, path: str, **more: Any) -> Any:
        where = "intake/key" if path == "key" else f"intake/{tenant}/{path}"
        try:
            return hub_staff.deliver(method, where, person=person, **more)
        except (HubUnavailable, HubNotConnected) as away:
            raise TryLater(away.message) from None

    return ask


# ------------------------------------------------------------------ one delivery


def _hand_over(delivery_id: str) -> None:
    directory = _directory(delivery_id)
    manifest = incoming_deliveries.get_incoming_delivery(delivery_id)
    hub = manifest["hub"]
    ask = _asking(str(hub["tenant"]), f"key:{hub['key']}")
    note = f"{manifest.get('note') or 'Delivery'} · center {delivery_id}"
    key = hub_sending.intake_key(ask)
    work = directory / "hub"
    with _accounts(directory, manifest) as accounts:
        if not accounts:
            raise Parked("This delivery holds no account the hub can take: no .session file.")
        parts = hub_sending.parts(accounts, most=PART_ACCOUNTS, most_bytes=PART_BYTES)
        done = {entry["part"] for entry in hub["batches"]}
        for number, part in enumerate(parts):
            if number in done:
                continue
            folder = work / f"{number:04d}"
            kept = hub_sending.sealed(folder, part, key)
            answer = hub_sending.send_part(ask, kept, folder, note)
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
    ask = _asking(str(hub["tenant"]), f"key:{hub['key']}")
    hub["accounts"], finished = hub_sending.outcome(ask, hub["batches"])
    if finished:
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
        hub["next_try_at"] = (utcnow() + hub_sending.wait_after(hub["attempts"])).isoformat()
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
                except TryLater as later:
                    _put_off(delivery_id, str(later), parked=False)
                    waiting.append(delivery_id)
                    log.info("hub_handoff.waiting", delivery_id=delivery_id, reason=str(later))
            elif hub.get("state") == SENT:
                try:
                    _outcome(delivery_id)
                    asked.append(delivery_id)
                except (Parked, TryLater) as later:
                    log.info(
                        "hub_handoff.outcome_later", delivery_id=delivery_id, reason=str(later)
                    )
        return {"sent": sent, "waiting": waiting, "parked": parked, "asked": asked}
    finally:
        _one_pass.release()
