"""Sending account files to the hub's intake, from whoever sends (**H-28**, **H-36**).

Two things in this app send account files to the hub: center's server, handing on what a client
sent to /upload (`hub_handoff`, D234), and a team member's desktop, sending what it imported
(`hub_upload`, D235). They differ in who they are to the hub and in where the files lie. What
they do with one **part** -- a batch at the hub -- is the same, and is here:

- each account's files are bundled and **sealed** to the hub's intake key, on this machine, as
  a client's own program seals on the client's PC (D189): the hub's door cannot open what it is
  sent, only its worker can;
- the sealed files and the batch's id are **written down before the hub is told**, because
  sealing is random: the same account sealed twice is two different files. A part cut short --
  a restart, a dropped line -- is sent again as those same bytes, the hub finds the batch by
  its id and manifest and says how far each file got, and nothing is there twice;
- a file goes in pieces, from wherever the hub got to.

The caller gives an ``ask``: one request to the hub's intake as itself, answering the hub's
reply whatever its status, and raising :class:`TryLater` when the hub cannot be reached.
"""

from __future__ import annotations

import base64
import hashlib
import json
import shutil
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

#: The most accounts, and the most bytes of them, in one part: one batch at the hub. Far under
#: the hub's own ceilings (100,000 files and 2 GiB), so that a part is minutes of work and a
#: part sent again is not much sent twice.
PART_ACCOUNTS = 2_000
PART_BYTES = 256 * 1024**2
#: How much of one sealed file goes in one request (the hub takes 8 MiB).
PIECE_BYTES = 4 * 1024**2
#: How long to wait before trying again, after each failure in a row; the last holds.
WAITS = (
    timedelta(minutes=1),
    timedelta(minutes=5),
    timedelta(minutes=15),
    timedelta(hours=1),
)
#: What the hub refuses that waiting will not change: a person reads why, and sends again.
#: 422 is a manifest the hub will never take (a file over its size, a name it does not allow).
PARKS = frozenset({403, 404, 413, 422})
#: A batch in one of these states is the hub's: every file arrived and was committed.
COMMITTED = frozenset({"received", "processing", "done"})

WAITING, SENT, DONE, PARKED = "waiting", "sent", "done", "parked"

#: One request to the hub's intake: method, path under the intake, and what goes with it.
Ask = Callable[..., Any]


class Parked(Exception):
    """The hub refused for a reason only a person can put right."""


class TryLater(Exception):
    """The hub could not be reached, or was busy: nothing is wrong with what is being sent."""


@dataclass(frozen=True, slots=True)
class Item:
    """One account as the importer pairs it: what it is called here, and its files, read when
    asked."""

    where: str
    files: tuple[tuple[str, Callable[[], bytes]], ...]
    size: int


def wait_after(attempts: int) -> timedelta:
    """How long to wait after this many failures in a row."""
    return WAITS[min(max(attempts, 1), len(WAITS)) - 1]


def parts(
    items: list[Item], *, most: int = PART_ACCOUNTS, most_bytes: int = PART_BYTES
) -> list[list[Item]]:
    """The accounts in the order given, cut into parts no larger than a batch should be."""
    cut: list[list[Item]] = []
    current: list[Item] = []
    size = 0
    for item in items:
        if current and (len(current) >= most or size + item.size > most_bytes):
            cut.append(current)
            current, size = [], 0
        current.append(item)
        size += item.size
    if current:
        cut.append(current)
    return cut


# ------------------------------------------------------------------ one part, sealed once


def public_key(value: str) -> Any:
    """The intake key's public half, from the base64url the hub gives it as."""
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PublicKey

    raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    return X25519PublicKey.from_public_bytes(raw)


def sealed(folder: Path, part: list[Item], key: tuple[str, str]) -> dict[str, Any]:
    """The part's sealed files and its batch id, made once and kept until the hub has them.

    Found whole from an earlier try, they are used as they are -- the same bytes, so the same
    batch. Otherwise they are made: each account bundled and sealed to the intake key.
    """
    from app.hub.sealing import bundle, seal  # the hub's own seal, and nothing else of it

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
    recipient = public_key(public)
    files: list[dict[str, Any]] = []
    for place, item in enumerate(part):
        blob = seal(bundle([(name, read()) for name, read in item.files]), recipient, kid)
        (folder / f"{place:06d}.sealed").write_bytes(blob)
        files.append(
            {"name": f"{place:06d}", "size": len(blob), "sha256": hashlib.sha256(blob).hexdigest()}
        )
    kept = {"batch_id": str(uuid.uuid4()), "files": files}
    scratch = folder / "part.json.writing"
    scratch.write_text(json.dumps(kept), encoding="utf-8")
    scratch.replace(listing)
    return kept


# ------------------------------------------------------------------ the hub's door, step by step


def said(answer: Any) -> tuple[str, str, dict[str, Any]]:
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


def refused(answer: Any) -> Exception:
    """What a refusal means for the sender: park it, or try again later."""
    code, message, _ = said(answer)
    if answer.status_code in PARKS:
        return Parked(message)
    if answer.status_code == 429:
        return TryLater(message)
    return TryLater(f"{message} ({code or answer.status_code})")


def intake_key(ask: Ask) -> tuple[str, str]:
    """The key to seal to: its id and its public half."""
    answer = ask("GET", "key")
    if answer.status_code != 200:
        raise refused(answer)
    body = answer.json()
    return str(body["kid"]), str(body["public_key"])


def send_file(ask: Ask, base: str, folder: Path, place: int, size: int) -> None:
    """One sealed file, in pieces, from wherever the hub got to."""
    if size == 0:
        return
    data = (folder / f"{place:06d}.sealed").read_bytes()
    start, resets = 0, 0
    while start < size:
        end = min(start + PIECE_BYTES, size) - 1
        answer = ask(
            "PUT",
            f"{base}/files/{place}",
            content=data[start : end + 1],
            headers={"Content-Range": f"bytes {start}-{end}/{size}"},
        )
        if answer.status_code == 200:
            got = answer.json()
            if got.get("state") != "pending":
                return  # every byte is there
            start = max(int(got.get("received", end + 1)), start + 1)
            continue
        code, _message, error = said(answer)
        if answer.status_code == 409 and code == "OUT_OF_ORDER":
            start = int(error.get("received", 0))  # the hub has this much: go on from there
            continue
        if answer.status_code == 422 and code == "CHECKSUM" and resets < 1:
            start, resets = 0, resets + 1  # it threw the file away: once more, from nothing
            continue
        raise refused(answer)


def send_part(ask: Ask, kept: dict[str, Any], folder: Path, note: str) -> dict[str, Any]:
    """Open the batch (or find it), send what is missing, commit. The hub's last word on it."""
    base = f"batches/{kept['batch_id']}"
    opened = ask(
        "POST",
        "batches",
        json_body={"batch_id": kept["batch_id"], "files": kept["files"], "note": note[:200]},
    )
    if opened.status_code == 409 and said(opened)[0] == "CONFLICT":
        # The id is taken by something that is not this part. Sealed again under a new id.
        shutil.rmtree(folder, ignore_errors=True)
        raise TryLater("The hub holds another batch under this part's id: it is sealed again.")
    if opened.status_code not in (200, 201):
        raise refused(opened)
    state = opened.json().get("state")
    if state in COMMITTED:
        return opened.json()  # committed on an earlier try, whose answer was lost
    if state != "open":
        # Let go, or failed before it was committed: the hub has thrown its pieces away. To
        # count it as sent would be to delete the only copy of what it never kept.
        shutil.rmtree(folder, ignore_errors=True)
        raise TryLater("The hub let this part go before it was whole: it is sealed and sent again.")
    for place, entry in enumerate(kept["files"]):
        send_file(ask, base, folder, place, int(entry["size"]))
    committed = ask("POST", f"{base}/commit")
    if committed.status_code == 409 and said(committed)[0] == "INCOMPLETE":
        for place in said(committed)[2].get("missing") or []:
            send_file(ask, base, folder, int(place), int(kept["files"][int(place)]["size"]))
        committed = ask("POST", f"{base}/commit")
    if committed.status_code != 200:
        raise refused(committed)
    return committed.json()


def failed(batches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The batches the hub's worker gave up on: nothing of them is known to be kept."""
    return [entry for entry in batches if entry.get("state") == "failed"]


def outcome(ask: Ask, batches: list[dict[str, Any]]) -> tuple[dict[str, int], bool]:
    """How the hub's worker made of each batch, written beside it; the totals, and whether
    every batch is finished -- which is not to say it went well: see `failed`."""
    for entry in batches:
        # Asked until the hub has said how it came out -- not until the entry merely says
        # *done*: a part found already finished when it was sent again carries no counts yet,
        # and to take its refusals for none is to delete the only copy of what was refused.
        if entry.get("state") in ("done", "failed") and "accounts" in entry:
            continue
        answer = ask("GET", f"batches/{entry['batch_id']}")
        if answer.status_code != 200:
            raise refused(answer)
        told = answer.json()
        entry.update(
            state=told.get("state"), accounts=told.get("accounts"), error=told.get("error")
        )
    totals = {"accepted": 0, "duplicate": 0, "rejected": 0, "quarantined": 0}
    for entry in batches:
        for name in totals:
            totals[name] += int((entry.get("accounts") or {}).get(name, 0))
    return totals, all(entry.get("state") in ("done", "failed") for entry in batches)
