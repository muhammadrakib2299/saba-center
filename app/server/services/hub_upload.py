"""A team member's desktop sends what it imports to the hub (**H-36**, D235).

The owner, 25 Nov 2026: when a team member imports account files with the desktop program,
"the imports record and imports account files must be upload in the database". Until now an
import on a desk existed on that desk alone.

**What happens after an import.** Its new accounts -- the ones this import put into the vault,
never a duplicate, never one that came *from* the hub under a lease -- are written down as an
**upload** that waits. Each minute, while the vault is open and somebody is signed in with this
computer's key, this module:

1. cuts the upload's accounts into **parts**, each a batch at the hub;
2. for each part, bundles every account's session and sidecar under the names the hub's worker
   expects (``<number>.session``, ``<number>.json``), **seals** them here to the hub's intake
   key, and sends them (`hub_sending`: written down first, so a part sent again after a dropped
   line is the same batch);
3. writes down which batch and place each account went to;
4. asks afterwards how the hub's worker made of each batch, and keeps the counts;
5. puts the import's record in the hub's log (`import.sent_to_hub`: the import, how many, which
   batches -- never a number in full, D229).

**Whose they are at the hub.** The house's (the team's one tenant), assigned to this computer:
it imported them and holds their sessions, so the hub gives nobody a second copy. This computer
never fetches its own imports back (`hub_mode._take` passes them by).

**What became of them.** An account sold here, or set aside as banned, dead, deleted or frozen,
is reported: this computer takes a lease on its own account and completes it at once, *done* or
*gone*, so the hub's list says what the desk's does.

**It keeps trying.** The hub out of reach, or a sign-in that does not yet carry the right to
send, is waited for, longer each time. What the hub *refuses* parks the upload with the hub's
own sentence, for a person to read on Imports and send again.

**Always, on a desk** (D257, 2026-12-09, the owner: "the all accounts files must be save in
server database, don't keep them locally only"). It was a Site Settings switch; that switch is
gone, and only the environment can still stop it, for development
(``TGSELL_SEND_IMPORTS_TO_THE_HUB=false``). And what was imported **before** -- while the switch
was off, before D235, or when writing an upload down failed -- is caught up: every few minutes
an import with no upload is looked at, and its accounts still here are sent (:func:`catch_up`).

A session file is copied through SQLite's own backup, so one that Telethon has open is copied
whole. Never on the server copy: center manages, the desktop works (D219).
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
import time
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..domain.batches import batch_id as this_pcs_batch_id
from ..domain.states import AccountDisposition, Availability, ImportItemOutcome
from ..infra import hub_client as hub
from ..infra.db import in_parts, utcnow
from ..infra.logging import get_logger
from ..infra.models import (
    Account,
    HubLease,
    HubUpload,
    HubUploadedAccount,
    ImportItem,
    ImportRun,
)
from ..infra.vault import Vault
from . import hub_sending
from .hub_sending import DONE, PARKED, SENT, WAITING, Ask, Item, Parked, TryLater

log = get_logger("hub_upload")

#: Accounts in one part. Fixed by count alone: a session file grows while it is used, and the
#: parts of an upload must be the same parts every time it is tried. Small, so that a part is
#: about a minute of sending and a pass can stop between two of them.
PART_ACCOUNTS = 200
#: Uploads worked on in one pass, oldest first; and results reported.
PER_PASS = 2
REPORTS_A_PASS = 20
#: How long one pass sends for before it leaves the rest to the next turn. The hub turn is
#: one task: while it sends, the leases this computer holds are not renewed, and they last
#: ten minutes. A pass is this long and one part more, at the very most.
PASS_SECONDS = 180.0
#: How long before the hub is asked again about an account it could not take a result for
#: (in review there, or not in its list yet).
REPORT_AGAIN = timedelta(hours=1)
#: An account set aside with one of these fates is *gone* to the hub (as `hub_mode.GONE`).
GONE = (
    AccountDisposition.BANNED,
    AccountDisposition.DEAD,
    AccountDisposition.DELETED,
    AccountDisposition.FROZEN,
)
#: What was reported of an uploaded account, when it is neither *done* nor *gone*.
NOT_KEPT, REFUSED = "not_kept", "refused"


#: How often the imports never sent are looked for (:func:`catch_up`), at most.
CATCH_UP_SECONDS = 600.0
_caught_up_at: float | None = None


def enabled() -> bool:
    """On every desk (D257): no switch a person can leave off. The environment's
    ``TGSELL_SEND_IMPORTS_TO_THE_HUB`` alone can stop it -- a developer's PC, a test."""
    settings = get_settings()
    return not settings.server_mode and bool(settings.send_imports_to_the_hub)


def _work_dir() -> Path:
    """Where a part's sealed files wait until the hub has them. Ciphertext only: sealed to the
    hub's key, readable by nobody here."""
    return get_settings().data_dir / "hub-upload"


def _from_the_hub(source_path: str) -> bool:
    """An import of files the hub delivered under a lease: never sent back."""
    from .hub_mode import _inbox

    try:
        return Path(source_path).resolve().is_relative_to(_inbox().resolve())
    except (OSError, ValueError):
        return False


# ------------------------------------------------------------------ after an import


def queue(session: Session, import_id: int, *, still_here: bool = False) -> HubUpload | None:
    """The import's new accounts, written down to go to the hub. None when there is nothing to
    send: sending is off here, the files came from the hub, or the import added no account.

    ``still_here`` is the catch-up's (:func:`catch_up`): an import from before, of which only
    the accounts still in this inventory go -- never one sold since, or set aside, or deleted."""
    if not enabled():
        return None
    run = session.get(ImportRun, import_id)
    if run is None or _from_the_hub(run.source_path):
        return None
    existing = session.scalar(select(HubUpload).where(HubUpload.import_id == import_id))
    if existing is not None:
        return existing
    added = set(
        session.scalars(
            select(ImportItem.phone).where(
                ImportItem.import_id == import_id,
                ImportItem.outcome.in_((ImportItemOutcome.IMPORTED, ImportItemOutcome.RESOLVED)),
            )
        )
    )
    held = set(session.scalars(select(HubLease.phone).where(HubLease.phone.is_not(None))))
    sent = set(session.scalars(select(HubUploadedAccount.phone)))
    waiting = {
        phone
        for row in session.scalars(select(HubUpload).where(HubUpload.state == WAITING))
        for phone in row.phones or []
    }
    phones = sorted(added - held - sent - waiting)
    if still_here and phones:
        kept: set[str] = set()
        for part in in_parts(phones):  # an import's numbers are not one question (D264)
            kept.update(
                session.scalars(
                    select(Account.phone).where(
                        Account.phone.in_(part),
                        Account.availability != Availability.SOLD,
                        Account.disposition.is_(None),
                    )
                )
            )
        phones = [phone for phone in phones if phone in kept]
    if not phones:
        return None
    row = HubUpload(import_id=import_id, state=WAITING, phones=phones, batches=[])
    session.add(row)
    session.flush()
    log.info("hub_upload.queued", import_id=import_id, accounts=len(phones))
    return row


def catch_up(session: Session, *, force: bool = False) -> list[int]:
    """Every import here with no upload, written down to go now: its accounts still in this
    inventory, never sent (D257). The ids of the imports queued.

    An import from before sending was always on -- while the switch was off, before D235 -- or
    one whose upload could not be written down when it finished, was on this desk alone. At most
    every :data:`CATCH_UP_SECONDS` (``force`` says now): an import with nothing left to send is
    looked at again then, which is a few small queries."""
    global _caught_up_at
    if not enabled():
        return []
    now = time.monotonic()
    if not force and _caught_up_at is not None and now - _caught_up_at < CATCH_UP_SECONDS:
        return []
    _caught_up_at = now
    queued = select(HubUpload.import_id)
    runs = session.scalars(
        select(ImportRun.id)
        .where(
            ImportRun.id.not_in(queued),
            or_(ImportRun.imported > 0, ImportRun.orphans_resolved > 0),
        )
        .order_by(ImportRun.id)
    ).all()
    made = [int(run) for run in runs if queue(session, int(run), still_here=True) is not None]
    if made:
        log.info("hub_upload.caught_up", imports=len(made))
    return made


# ------------------------------------------------------------------ an account's files, whole


def _session_bytes(path: Path) -> bytes:
    """A session file, whole. It is an SQLite database that Telethon may have open and be
    writing: SQLite's own backup reads it as one consistent copy. A file SQLite cannot read is
    sent as it lies -- the hub's worker judges it, as it judges every file."""
    try:
        with tempfile.TemporaryDirectory(prefix="saba-hub-upload-") as scratch:
            copy = Path(scratch) / "copy.session"
            source = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=5.0)
            try:
                target = sqlite3.connect(copy)
                try:
                    source.backup(target)
                finally:
                    target.close()
            finally:
                source.close()
            return copy.read_bytes()
    except sqlite3.Error:
        return path.read_bytes()


def _item(vault: Vault, phone: str) -> Item | None:
    """The account as the hub's worker expects it: ``<number>.session`` and ``<number>.json``.
    None when its session is no longer here."""
    session_file, sidecar = vault.session_path(phone), vault.sidecar_path(phone)
    if not session_file.is_file():
        return None
    files = [(f"{phone}.session", lambda: _session_bytes(session_file))]
    if sidecar.is_file():
        files.append((f"{phone}.json", sidecar.read_bytes))
    return Item(where=phone, files=tuple(files), size=session_file.stat().st_size)


# ------------------------------------------------------------------ this computer, at the hub's door


class _Door:
    """This computer at the hub, under somebody's sign-in. An access token lasts ten minutes
    and a large import takes longer to send: when the hub says the token has run out, a newer
    one is asked for once (``fresh``), and the request goes again."""

    def __init__(self, token: str, fresh: Callable[[], str | None] | None) -> None:
        self.token, self.fresh = token, fresh

    def _newer(self) -> bool:
        newer = self.fresh() if self.fresh is not None else None
        if not newer or newer == self.token:
            return False
        self.token = newer
        return True

    def raw(self, method: str, path: str, **more: Any) -> Any:
        """One request, answered whatever its status."""
        answer = hub.raw(method, path, token=self.token, **more)
        if answer.status_code == 401 and self._newer():
            answer = hub.raw(method, path, token=self.token, **more)
        return answer

    def do(self, call: Callable[[str], Any]) -> Any:
        """One of the hub client's own calls, which raises a refusal."""
        try:
            return call(self.token)
        except hub.HubRefused as refused:
            if refused.status != 401 or not self._newer():
                raise
            return call(self.token)


def _asking(door: _Door) -> Ask:
    """One request to the hub's intake as this computer. The hub out of reach is waited for;
    so is a sign-in that does not carry the right to send yet -- the website gives it, and the
    next token has it."""

    def ask(method: str, path: str, **more: Any) -> Any:
        try:
            answer = door.raw(
                method,
                f"/intake/{path}",
                json=more.get("json_body"),
                content=more.get("content"),
                headers=more.get("headers"),
                timeout=60.0,
            )
        except hub.HubUnreachable as away:
            raise TryLater(str(away)) from None
        if answer.status_code == 401:
            raise TryLater("This computer's sign-in ran out while it was sending: it goes on.")
        if answer.status_code == 403 and hub_sending.said(answer)[0] != "SUSPENDED":
            raise TryLater("This computer's sign-in does not let it send files to the hub yet.")
        return answer

    return ask


# ------------------------------------------------------------------ one upload


def _abandon(ask: Ask, folder: Path) -> None:
    """A part sealed for other accounts than are here now: its batch at the hub is let go, so
    that it does not stay open there. Best effort."""
    try:
        kept = json.loads((folder / "part.json").read_text(encoding="utf-8"))
        ask("POST", f"batches/{kept['batch_id']}/abandon")
    except (OSError, ValueError, KeyError, TypeError, TryLater):
        pass
    shutil.rmtree(folder, ignore_errors=True)


def _part_size(batches: list[dict[str, Any]]) -> int:
    """The size this upload's parts were cut at: its first part's, so that a part sent under
    one version of the app is the same part under the next."""
    return int(next((entry["of"] for entry in batches if entry.get("of")), PART_ACCOUNTS))


def _send(session: Session, row: HubUpload, ask: Ask, deadline: float) -> bool:
    """The upload's parts, sent in order from where it got to. True when every part is the
    hub's; False when the pass's time ran out first, with the rest left for the next turn."""
    vault = Vault()
    key = hub_sending.intake_key(ask)
    work = _work_dir() / str(row.import_id)
    run = session.get(ImportRun, row.import_id)
    note = f"{(run.operator_note if run else None) or 'Import'} · desktop batch {this_pcs_batch_id(row.import_id)}"
    phones = list(row.phones or [])
    size = _part_size(list(row.batches or []))
    for number, start in enumerate(range(0, len(phones), size)):
        batches = list(row.batches or [])
        if any(int(e["part"]) == number and e.get("state") != "failed" for e in batches):
            continue
        if time.monotonic() >= deadline:
            return False
        found = [(phone, _item(vault, phone)) for phone in phones[start : start + size]]
        present = [(phone, item) for phone, item in found if item is not None]
        folder = work / f"{number:04d}"
        names = [phone for phone, _ in present]
        listing = folder / "phones.json"
        if folder.exists() and _read_list(listing) != names:
            _abandon(ask, folder)
        # A part the hub's worker gave up on is replaced by the one sent now. Its batch is
        # remembered: what the worker had already kept of it is still under that batch.
        gave_up = [e for e in batches if int(e["part"]) == number and e.get("state") == "failed"]
        earlier = [b for e in gave_up for b in [e.get("batch_id"), *e.get("earlier", [])] if b]
        others = [e for e in batches if int(e["part"]) != number]
        if not present:
            row.batches = [*others, {"part": number, "of": size, "files": 0, "state": "done"}]
            session.commit()
            continue
        kept = hub_sending.sealed(folder, [item for _, item in present], key)
        listing.write_text(json.dumps(names), encoding="utf-8")
        hub_sending.send_part(ask, kept, folder, note)
        for place, phone in enumerate(names):
            mine = session.get(HubUploadedAccount, phone)
            if mine is None:
                session.add(
                    HubUploadedAccount(
                        phone=phone, upload_id=row.id, batch_id=kept["batch_id"], position=place
                    )
                )
            else:  # sent again, as a new batch: where it is now
                mine.upload_id, mine.batch_id, mine.position = row.id, kept["batch_id"], place
        entry: dict[str, Any] = {
            "part": number,
            "of": size,
            "batch_id": kept["batch_id"],
            "files": len(names),
            # *received*, whatever the hub said just now: how the part came out is asked for
            # afterwards, with its counts, and never taken from this answer.
            "state": "received",
        }
        if earlier:
            entry["earlier"] = earlier
        row.batches = [*others, entry]
        # A part got through: whatever failed before is behind it, and the waits start over.
        row.attempts, row.error, row.next_try_at = 0, None, None
        session.commit()  # this part is the hub's now, whatever comes next
        shutil.rmtree(folder, ignore_errors=True)
    shutil.rmtree(work, ignore_errors=True)
    row.state, row.error, row.next_try_at, row.sent_at = SENT, None, None, utcnow()
    sent = [entry for entry in row.batches or [] if entry.get("batch_id")]
    from .hub_mode import emit

    emit(
        session,
        "import.sent_to_hub",
        subject=str(row.import_id),
        import_id=row.import_id,
        accounts=sum(int(entry["files"]) for entry in sent),
        batches=[entry["batch_id"] for entry in sent],
        found_pairs=run.found_pairs if run else None,
        duplicates=run.duplicates_skipped if run else None,
        quarantined=run.quarantined if run else None,
    )
    session.commit()
    log.info("hub_upload.sent", import_id=row.import_id, batches=len(sent))
    return True


def _read_list(path: Path) -> list[str] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, list) else None


def _outcome(session: Session, row: HubUpload, ask: Ask) -> None:
    batches = [dict(entry) for entry in row.batches or []]
    asked = [entry for entry in batches if entry.get("batch_id")]
    totals, finished = hub_sending.outcome(ask, asked)
    row.batches, row.accounts = batches, totals
    row.attempts, row.next_try_at = 0, None
    gave_up = hub_sending.failed(asked)
    if finished and gave_up:
        # The hub's worker gave up on a part: nothing of it is known to be kept. Not *done*,
        # and not for the app to send again by itself, in case it fails the same way: a
        # person sends it again, and the files are on this computer as they always were.
        why = str(gave_up[0].get("error") or "The hub could not finish a part of this import.")
        row.state, row.next_try_at = PARKED, None
        row.error = f"{why} The files are still on this computer: send it again."[:300]
    elif finished:
        row.state, row.done_at, row.error = DONE, utcnow(), None
    session.commit()


def _put_off(session: Session, row: HubUpload, reason: str, *, parked: bool) -> None:
    session.rollback()
    row = session.get(HubUpload, row.id)
    if row is None:
        return
    row.error = reason[:300]
    if parked:
        row.state, row.next_try_at = PARKED, None
    else:
        row.attempts = int(row.attempts or 0) + 1
        row.next_try_at = utcnow() + hub_sending.wait_after(row.attempts)
    session.commit()


def send_again(session: Session, import_id: int) -> HubUpload | None:
    """A parked upload, or one that is waiting its turn, put back at the front by a person. A
    part the hub's worker gave up on is then sent afresh, as a new batch (`_send`)."""
    row = session.scalar(select(HubUpload).where(HubUpload.import_id == import_id))
    if row is None or row.state not in (PARKED, WAITING):
        return row
    row.state, row.attempts, row.next_try_at, row.error = WAITING, 0, None, None
    session.flush()
    return row


# ------------------------------------------------------------------ what became of them


def _settled() -> Any:
    """An account this desk has finished with: sold, or set aside for good."""
    return or_(
        Account.availability == Availability.SOLD,
        and_(Account.availability == Availability.QUARANTINED, Account.disposition.in_(GONE)),
    )


def _to_report(session: Session) -> list[tuple[HubUploadedAccount, Account, HubUpload]]:
    """Accounts sold or gone here that the hub has not been told of -- leaving out, for an
    hour, one it could not take a result for when it was last asked."""
    asked_lately = utcnow() - REPORT_AGAIN
    rows = session.execute(
        select(HubUploadedAccount, Account, HubUpload)
        .join(Account, Account.phone == HubUploadedAccount.phone)
        .join(HubUpload, HubUpload.id == HubUploadedAccount.upload_id)
        .where(
            HubUploadedAccount.reported.is_(None),
            or_(
                HubUploadedAccount.reported_at.is_(None),
                HubUploadedAccount.reported_at <= asked_lately,
            ),
            _settled(),
        )
        .order_by(HubUploadedAccount.phone)
        .limit(REPORTS_A_PASS)
    ).all()
    return [(mine, account, upload) for mine, account, upload in rows]


def _batches_of(upload: HubUpload, batch_id: str) -> list[str]:
    """The batch an account was last sent in, and any earlier one of the same part that the
    hub's worker gave up on: what it had kept by then is still under that one."""
    for entry in upload.batches or []:
        if entry.get("batch_id") == batch_id:
            return [batch_id, *entry.get("earlier", [])]
    return [batch_id]


def _report(session: Session, door: _Door) -> int:
    """Sold here, or gone: said to the hub with a lease taken and completed at once.

    The hub is asked for this computer's accounts a batch at a time -- never for all of them,
    a list it cuts at 5,000 -- and each account's result is written down and committed before
    the next is asked about, so the database is never held locked across the network."""
    waiting = _to_report(session)
    if not waiting:
        return 0
    from .hub_mode import emit

    listed: dict[str, dict[int, dict[str, Any]]] = {}
    reported = 0
    for mine, account, upload in waiting:
        item = None
        for batch_id in _batches_of(upload, mine.batch_id):
            if batch_id not in listed:
                rows = door.do(lambda token, b=batch_id: hub.assignments(token, batch_id=b))
                listed[batch_id] = {
                    int(row["position"]): row
                    for row in rows
                    if str(row.get("batch_id")) == batch_id and row.get("position") is not None
                }
            item = listed[batch_id].get(mine.position)
            if item is not None:
                break
        mine.reported_at = utcnow()
        if item is None:
            # The hub kept no account of it -- a number it already had, or a file its worker
            # refused. Known for certain only once the hub has finished the batch.
            if upload.state == DONE:
                mine.reported = NOT_KEPT
            session.commit()
            continue
        outcome = "done" if account.availability is Availability.SOLD else "gone"
        try:
            lease = item.get("lease") or door.do(
                lambda token, a=str(item["account_id"]): hub.lease(token, a)
            )
            door.do(
                lambda token, held=lease, said=outcome: hub.complete(
                    token, str(held["lease_id"]), int(held["fencing"]), said
                )
            )
        except hub.HubRefused as refused:
            if refused.status == 404:
                # Not this computer's any more: nothing this desk says will change it.
                mine.reported = REFUSED
            # Otherwise it is in review at the hub, or not to be leased just now: asked again
            # in an hour, once staff have settled it.
            session.commit()
            log.info("hub_upload.report_refused", code=refused.code)
            continue
        mine.reported = outcome
        emit(
            session,
            "hub.own_account_settled",
            subject=str(item["account_id"]),
            outcome=outcome,
            tail=mine.phone[-4:],
        )
        session.commit()
        reported += 1
    return reported


# ------------------------------------------------------------------ a pass


def _due(now: Any) -> Any:
    return or_(HubUpload.next_try_at.is_(None), HubUpload.next_try_at <= now)


def has_work(session: Session) -> bool:
    """Whether a pass would do anything: an upload due or to ask about, or a result to report.
    Asked before a token is fetched, so a quiet desk asks the website for nothing."""
    due = session.scalar(
        select(HubUpload.id).where(HubUpload.state.in_((WAITING, SENT)), _due(utcnow())).limit(1)
    )
    return due is not None or bool(_to_report(session))


def sweep(
    session: Session, token: str, *, fresh: Callable[[], str | None] | None = None
) -> dict[str, Any]:
    """One pass: send the uploads that wait and are due, oldest first, for as long as a pass
    may; ask how the ones already sent came out; report what was sold or is gone. Answers
    what it did. ``fresh`` gives a newer sign-in when the one the pass began with runs out."""
    door = _Door(token, fresh)
    ask = _asking(door)
    deadline = time.monotonic() + PASS_SECONDS
    sent: list[int] = []
    waiting: list[int] = []
    parked: list[int] = []
    asked: list[int] = []
    going: list[int] = []
    rows = list(
        session.scalars(
            select(HubUpload)
            .where(HubUpload.state.in_((WAITING, SENT)), _due(utcnow()))
            .order_by(HubUpload.id)
        )
    )
    for row in rows:
        import_id, sending = row.import_id, row.state == WAITING
        if sending and (len(sent) + len(going) >= PER_PASS or time.monotonic() >= deadline):
            continue
        try:
            if not sending:
                _outcome(session, row, ask)
                asked.append(import_id)
            elif _send(session, row, ask, deadline):
                sent.append(import_id)
            else:
                going.append(import_id)  # the pass's time ran out: it goes on next turn
        except Parked as refusal:
            # Refused while being sent: a person reads why and sends it again. Refused while
            # only being asked about -- it is all at the hub already -- there is nothing for a
            # person to do: it is asked again later, longer apart each time.
            _put_off(session, row, str(refusal), parked=sending)
            (parked if sending else waiting).append(import_id)
            log.warning("hub_upload.parked", import_id=import_id, reason=str(refusal))
        except TryLater as later:
            _put_off(session, row, str(later), parked=False)
            waiting.append(import_id)
            log.info("hub_upload.waiting", import_id=import_id, reason=str(later))
        except Exception as error:
            # A file that could not be read, a full disk, an answer from the hub that is not
            # what it should be: nothing a person need read yet. It waits, longer each time,
            # like the hub being out of reach -- and never stops the pass.
            _put_off(
                session,
                row,
                f"This computer could not send it ({type(error).__name__}).",
                parked=False,
            )
            waiting.append(import_id)
            log.exception("hub_upload.failed", import_id=import_id)
    report: dict[str, Any] = {"sent": sent, "waiting": waiting, "parked": parked, "asked": asked}
    if going:
        report["going"] = going
    try:
        report["reported"] = _report(session, door)
    except (hub.HubUnreachable, hub.HubRefused) as away:
        session.rollback()
        report["reported"] = 0
        log.info("hub_upload.report_later", reason=str(away)[:200])
    except Exception:
        session.rollback()
        report["reported"] = 0
        log.exception("hub_upload.report_failed")
    return report


def view(row: HubUpload | None) -> dict[str, Any] | None:
    """An upload as Imports shows it: where it is, and how the hub's check came out."""
    if row is None:
        return None
    return {
        "state": row.state,
        "attempts": int(row.attempts or 0),
        "next_try_at": row.next_try_at.isoformat() if row.next_try_at else None,
        "error": row.error,
        "to_send": len(row.phones or []),
        "accounts": row.accounts,
        "sent_at": row.sent_at.isoformat() if row.sent_at else None,
    }
