"""Taking delivery: a local path becomes trustworthy inventory.

Rules this implements, from docs/PRODUCT.md and docs/WORKFLOWS.md:

* **B1** — duplicates are detected by phone *before any file is copied*, and are a normal
  outcome, never an error. Re-running an import over the same folder is the intended way
  to work.
* **B2** — a pair is atomic. A half-pair is quarantined, and **auto-resolves** when the
  missing half arrives in a later import.
* **B3** — nothing arrives sellable. Everything lands ``unverified``; only a proved
  sign-in promotes it (P1).
* **B4** — country comes from the number, not the sidecar.
* **B20** — the source tree is never modified. The importer copies.

One pair at a time, each committed on its own, so a failure at pair 24 leaves 23
imported rather than nothing.
"""

from __future__ import annotations

import contextlib
import filecmp
import hashlib
import json
import re
import shutil
import threading
import time
from collections import Counter, deque
from collections.abc import Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

from sqlalchemy import and_, bindparam, case, exists, func, or_, select, update
from sqlalchemy.orm import Session

from ..config import Settings, get_settings
from ..domain import phones
from ..domain.credential import SessionError, read_credential
from ..domain.errors import ConflictError, ImportPathError, LockedError
from ..domain.sidecar import Proxy as ProxyValue
from ..domain.sidecar import Sidecar, SidecarError, parse_sidecar
from ..domain.states import (
    AccountDisposition,
    AccountEventKind,
    Availability,
    ImportItemOutcome,
    Liveness,
    QuarantineReason,
    TaskState,
)
from ..infra.db import in_parts, iso_millis, session_scope, utcnow
from ..infra.logging import get_logger
from ..infra.models import Account, ImportItem, ImportRun, Proxy, QuarantineItem, Task
from ..infra.secrets import secret_box
from ..infra.vault import Vault
from . import audit
from .proxies import EXITS_A_CHECK as _EXITS_A_CHECK

log = get_logger(__name__)

SESSION_EXT = ".session"
SIDECAR_EXT = ".json"

#: Extensions the predecessor used to encode state in the filename. They are evidence,
#: not state, so they are quarantined rather than interpreted (docs/MIGRATION.md §3).
LEGACY_MARKER_EXTS = {".dead_session", ".code_hash"}

#: Files a filesystem writes *about* other files. macOS puts an AppleDouble stub (``._<name>``)
#: beside everything it copies onto a non-Apple volume, so a delivery that passed through a Mac
#: or a phone carries one per file: ``._905376195445.json`` strips to the same phone as the real
#: pair and holds 4 KB of binary where the JSON should be. Left in, they cost twice — the folder
#: reads as twice its true size (564 candidates over 460 real ones on the 2026-09-05 batch), and
#: each stub is then filed in quarantine *under a live account's number* as a bad sidecar — 168
#: rows against 84 numbers that in fact imported cleanly, on that same batch. They
#: describe the transfer, not an account, and are dropped rather than reported file by file
#: (**B20** still holds: dropped from the scan, never from the disk).
_NOISE_NAMES = {".ds_store", "thumbs.db", "desktop.ini"}


def _is_filesystem_noise(name: str) -> bool:
    return name.startswith("._") or name.lower() in _NOISE_NAMES


@dataclass
class ImportItemResult:
    phone: str
    outcome: ImportItemOutcome
    detail: str | None = None
    country_iso: str | None = None


@dataclass
class ImportReport:
    import_id: int
    source_path: str
    found: int = 0
    imported: int = 0
    duplicates_skipped: int = 0
    quarantined: int = 0
    orphans_resolved: int = 0
    duration_ms: int = 0
    by_country: dict[str, int] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    items: list[ImportItemResult] = field(default_factory=list)
    total: int = 0
    """How many candidates the scan found — known before the first pair is copied."""
    legacy: int = 0
    """Predecessor state markers (``.dead_session``, ``.code_hash``) quarantined as evidence.
    Never part of ``found``: a marker is not a pair and can never become an account. Mirrors
    :attr:`ImportPreview.legacy` so the two reports agree."""
    failed: int = 0
    """The subset of quarantined items that failed *unexpectedly* (defensive handler).
    Progress only; the report's reconciliation still counts them under quarantined."""
    cancelled: bool = False
    """The operator stopped it: the loop ended at a pair boundary with ``found`` of ``total``
    done and the rest never read. Everything counted here is on disk and in the database."""

    @property
    def reconciles(self) -> bool:
        return self.found == self.imported + self.duplicates_skipped + self.quarantined


@dataclass
class _Candidate:
    stem: str
    phone: str
    session: Path | None
    sidecar: Path | None
    extras: list[Path] = field(default_factory=list)


#: Directories that hold no accounts and are never worth walking into. `__MACOSX` is the
#: archive-shaped sibling of the `._*` stubs; the rest are tool state.
_SKIP_DIRS = {
    "__macosx",
    ".git",
    ".svn",
    "node_modules",
    "$recycle.bin",
    "system volume information",
}

#: How deep to look. A delivery organised by country is one level; two is room for
#: `Batch/Country/Provider`. Bounded so a folder pointed at a whole drive cannot walk it.
MAX_SCAN_DEPTH = 4

#: The marks a copy of a file is given in its name: Windows' `` (1)`` and `` - Copy (2)``, a
#: Mac's `` copy 2``. Their digits were read as part of the number (``todo.md`` §52, 2).
_COPY_MARK = re.compile(r"(?:\s*\(\d{1,2}\)|\bcopy(?:\s+\d{1,2})?)\s*$", re.IGNORECASE)


def number_in_name(stem: str) -> str:
    """The number a file name holds, without the mark its copy was given."""
    name = stem
    while (shorter := _COPY_MARK.sub("", name).rstrip(" -")) and shorter != name:
        name = shorter
    return phones.normalise_phone(name)


@dataclass
class _LeftOut:
    """The folders a scan did not read, to be said."""

    too_deep: list[Path] = field(default_factory=list)
    shut: list[Path] = field(default_factory=list)


def _walk(root: Path, left_out: _LeftOut, depth: int = 0):
    """Every file under ``root``, subfolders included, deepest-last and stable. A folder that
    is not read is put down in ``left_out``: both reasons used to pass without a word."""
    try:
        entries = sorted(root.iterdir())
    except OSError:
        left_out.shut.append(root)
        return
    for entry in entries:
        if entry.is_dir():
            if entry.name.lower() in _SKIP_DIRS:
                continue
            if depth >= MAX_SCAN_DEPTH:
                left_out.too_deep.append(entry)
                continue
            yield from _walk(entry, left_out, depth + 1)
        else:
            yield entry


#: How many names a warning gives before it says that there are more.
_NAMED = 6


def _some(names: Sequence[str]) -> str:
    return ", ".join(names[:_NAMED]) + (" …" if len(names) > _NAMED else "")


def _number_in_sidecar(path: Path) -> str:
    """The number a sidecar names, for a pair whose file name holds none. ``""`` for none."""
    try:
        said = _read_sidecar(path, fallback_phone="").stated_number or ""
    except (OSError, json.JSONDecodeError, SidecarError):
        return ""  # reported on the pair's own row, like any sidecar that cannot be read
    return said if phones.is_plausible(said) else ""


def _join_halves(candidates: list[_Candidate]) -> list[_Candidate]:
    """One pair of a session in one folder and its only sidecar in another.

    Sessions in one folder and sidecars in the next is a layout people keep. Each half was a
    candidate of its own, and one number was counted as two taken in. They are joined only
    where the delivery has exactly one of each for the number and no whole pair: with two of
    either, which belongs to which is not known, and they stay apart as they always have.
    """
    halves: dict[str, list[_Candidate]] = {}
    for cand in candidates:
        if phones.is_plausible(cand.phone) and (cand.session or cand.sidecar):
            halves.setdefault(cand.phone, []).append(cand)
    gone: set[int] = set()
    for same in halves.values():
        if len(same) != 2:
            continue
        first, second = same
        if first.session and not first.sidecar and second.sidecar and not second.session:
            first.sidecar = second.sidecar
        elif first.sidecar and not first.session and second.session and not second.sidecar:
            first.session = second.session
        else:
            continue
        first.extras.extend(second.extras)
        gone.add(id(second))
    return [cand for cand in candidates if id(cand) not in gone]


def _whole(cand: _Candidate) -> bool:
    return cand.session is not None and cand.sidecar is not None


def scan(root: Path) -> tuple[list[_Candidate], list[str]]:
    """Group a delivery's files into pairs, **subfolders included**.

    This walked one level and skipped every directory, which was right for the flat deliveries
    the predecessor produced and silently wrong for the shape an operator actually keeps:
    `Batch-02-05-Sept-2026` was reorganised into 24 country folders holding 459 pairs, and
    pointing the importer at it found **nothing** — zero candidates, zero warnings, and an
    import that reported success having done nothing at all. A folder of accounts one click
    away from where you looked is the worst possible thing to be silent about.

    Pairs are grouped by **directory and stem**, not stem alone. Two folders may hold the same
    number — a delivery split by country and then re-sorted, the same account filed twice — and
    keying on the stem alone would pair *one folder's session with another folder's sidecar*.
    In a flat folder every entry shares a parent, so this is exactly the old behaviour.

    **What is not read is said** (``todo.md`` §52, 4): a folder too far down, a folder that
    would not open, and the files that are not accounts, one line for each reason.
    """
    grouped: dict[tuple[str, str], _Candidate] = {}
    warnings: list[str] = []
    noise = 0
    folders: set[str] = set()
    unrelated: list[str] = []
    left_out = _LeftOut()

    for entry in _walk(root, left_out):
        if _is_filesystem_noise(entry.name):
            noise += 1
            continue
        stem, ext = entry.stem, entry.suffix.lower()
        phone = number_in_name(stem)
        try:
            where = entry.parent.relative_to(root).as_posix()
        except ValueError:  # pragma: no cover - defensive
            where = ""
        if where and where != ".":
            folders.add(where)
        candidate = grouped.setdefault(
            (where, stem), _Candidate(stem=stem, phone=phone, session=None, sidecar=None)
        )
        if ext == SESSION_EXT:
            candidate.session = entry
        elif ext == SIDECAR_EXT:
            candidate.sidecar = entry
        elif ext in LEGACY_MARKER_EXTS:
            candidate.extras.append(entry)
        else:
            unrelated.append(entry.name)

    for candidate in grouped.values():
        # A name that holds no number (``account_1``): the sidecar may say it.
        if candidate.sidecar is not None and not phones.is_plausible(candidate.phone):
            candidate.phone = _number_in_sidecar(candidate.sidecar) or candidate.phone

    def where_is(path: Path) -> str:
        try:
            return path.relative_to(root).as_posix()
        except ValueError:  # pragma: no cover - defensive
            return str(path)

    if left_out.too_deep:
        warnings.append(
            f"{len(left_out.too_deep)} folder(s) not read, more than four folders down: "
            + _some([where_is(path) for path in left_out.too_deep])
            + ". Give one of them as the folder to import, or move it up."
        )
    if left_out.shut:
        warnings.append(
            f"{len(left_out.shut)} folder(s) could not be opened, so nothing in them was read: "
            + _some([where_is(path) for path in left_out.shut])
        )
    if unrelated:
        warnings.append(f"ignored {len(unrelated)} unrelated file(s): {_some(unrelated)}")
    if noise:
        warnings.append(
            f"ignored {noise} filesystem metadata files (._*, .DS_Store, Thumbs.db) — "
            "these describe how the folder was copied, not accounts"
        )
    if folders:
        # Said out loud, because "found 459" from a folder that looks empty needs a reason.
        warnings.append(
            f"read {len(folders)} subfolder(s) as well as the top level: " + _some(sorted(folders))
        )

    # Every whole pair before every lone file. Of two files for one number the first is the
    # one taken in, and a copied session with no ``.json`` knows neither the password nor
    # the exit: by name, `` (1).session`` comes before ``.session`` and took its pair's place.
    found = _join_halves(list(grouped.values()))
    found.sort(key=lambda cand: not _whole(cand))
    return found, warnings


def two_numbers(cand_phone: str, sidecar: Sidecar) -> str | None:
    """Why a pair is held aside for naming two numbers, or ``None``.

    The number was the file name's alone, and a renamed or copied file made a second account
    of one session: both could be dialled at once, and Telegram revokes a session it sees in
    use from two places. Two spellings of one number are one number (``phones.same_number``).
    """
    said = sidecar.stated_number
    if not said or not phones.is_plausible(said) or phones.same_number(said, cand_phone):
        return None
    return (
        f"the file's name says +{cand_phone} and its .json says +{said}: name both files after "
        "the right number and import them again"
    )


def same_session(vault: Vault, phone: str, incoming: Path) -> bool:
    """Is the session in hand the one already stored for this number?

    By its **key**, not its file. The stored copy is a SQLite database that every dial
    writes to — a change counter, Telethon's own tables — so after the first
    verification its bytes differ from the delivery's, and a hash of the file would call
    the same session new (review I5). A copy that cannot be read is not the same as
    anything: there is nothing to compare with, and the pair in hand is the only session
    there is.
    """
    try:
        return (
            read_credential(incoming).auth_key
            == read_credential(vault.session_path(phone)).auth_key
        )
    except (SessionError, OSError):
        return False


#: A run of digits in a file's name: ``<number>_1`` holds two.
_DIGITS_IN_A_ROW = re.compile(r"\d+")


def _key_mark(path: Path) -> bytes:
    """What tells one session from another: a digest of its key, not the key itself, because
    a delivery's worth of them is kept for the length of an import."""
    return hashlib.sha256(read_credential(path).auth_key).digest()


def delivery_sessions(candidates: list[_Candidate]) -> dict[bytes, Path]:
    """The file each session of this delivery is taken in from, by the session's key.

    A whole pair before a lone file, and then the shorter name: a copy is given a longer one
    than its original. Read through once, when something asks (:func:`copy_of_a_session`);
    most deliveries hold nothing that does.
    """
    first: dict[bytes, Path] = {}
    for cand in sorted(candidates, key=lambda cand: (not _whole(cand), len(cand.stem))):
        if cand.session is None:
            continue
        try:
            first.setdefault(_key_mark(cand.session), cand.session)
        except (SessionError, OSError):
            continue  # said on its own row
    return first


def copy_of_a_session(
    session: Session,
    vault: Vault,
    cand: _Candidate,
    here: Callable[[], dict[bytes, Path]],
    *also: str,
) -> str | None:
    """Of which session this file is a copy, in words for the row, or ``None``.

    Asked where a file's name is all that says whose the session is: one with no ``.json``,
    and a pair whose two files name two numbers. A copy's name holds a digit more, or another
    number altogether, so it was taken in as a second account. That one was given an exit of
    its own and dialled while the first was open, and Telegram revokes a session it sees in
    use from two places. The key is what no name changes. It is looked for in the delivery
    (``here``), and in the stock under every number the name holds, and those in ``also``.
    """
    if cand.session is None:
        return None
    try:
        original = here().get(_key_mark(cand.session))
    except (SessionError, OSError):
        return None  # a session that cannot be read is said where it is opened
    if original is not None and original != cand.session:
        return f"a copy of {original.name}, which is in this folder too: one session is one account"
    for number in dict.fromkeys((*_DIGITS_IN_A_ROW.findall(cand.stem), cand.phone, *also)):
        if not phones.is_plausible(number):
            continue
        account = session.scalar(select(Account).where(Account.phone == number))
        if account is None or not same_session(vault, number, cand.session):
            continue
        # Its own number is answered further on, in the words for where the account is. Only
        # one that waits at the password wall is not: a ``.json`` built here says nothing of
        # a wall, and read as the registrator's new registration of the number.
        if number != cand.phone or _wall_row(account):
            return f"a copy of the session of +{number}, which is already in inventory"
    return None


def refused_before(
    vault: Vault, account: Account | None, phone: str, incoming: Path | None
) -> bool:
    """A dead or banned number, and the very session Telegram refused is what arrived again.

    Asked by the import and by the pre-scan: the pre-scan did not ask, and promised a
    *re-import* that was then *already held* (``todo.md`` §52, 8).
    """
    return (
        account is not None
        and incoming is not None
        and account.disposition in _SESSION_FATES
        and same_session(vault, phone, incoming)
    )


ALREADY_REFUSED = (
    "already held — the same session Telegram refused; a fresh one for this number would be taken"
)
DELETED_BEFORE = "previously deleted — restore it from inventory rather than re-importing"
OWN_SIDECAR_CAME = "the registrator's own sidecar arrived and replaced the one built on import"


def late_sidecar(vault: Vault, account: Account, sidecar_file: Path | None) -> Sidecar | None:
    """The registrator's own sidecar for an account admitted on a built one, or ``None``.

    The import gives it to the account, and the pre-scan counts it as taken: both ask here.
    """
    from .inventory import NEVER_REJECT

    if sidecar_file is None or account.availability in NEVER_REJECT:
        return None
    try:
        stored = json.loads(vault.sidecar_path(account.phone).read_text(encoding="utf-8-sig"))
        if not isinstance(stored, dict) or not stored.get(REBUILT_MARK):
            return None
        sidecar = _read_sidecar(sidecar_file, fallback_phone=account.phone)
    except (OSError, json.JSONDecodeError, SidecarError):
        return None
    if sidecar.missing_required or two_numbers(account.phone, sidecar):
        return None
    return sidecar


@dataclass
class PreviewItem:
    stem: str
    phone: str
    phone_masked: str
    status: str
    """new · duplicate · reimport · resolves_orphan · orphan · two_numbers · unreadable ·
    incomplete · legacy"""
    detail: str
    country_iso: str | None = None
    country_name: str | None = None
    existing_availability: str | None = None
    missing_required: tuple[str, ...] = ()
    """Sidecar fields without which the pair can never be dialled. Non-empty ⇒ ``incomplete``."""
    missing_recommended: tuple[str, ...] = ()
    """Survivable gaps — no proxy, no user id, no fingerprint — shown, never blocking."""
    proxy_label: str | None = None
    """``host:port`` of the exit this pair dials through. Credentials are never shown (**I7**)."""
    proxy_code: str | None = None
    """reachable · no_telegram · auth_failed · refused · unreachable · dns_failed · no_proxy ·
    unsupported"""
    proxy_detail: str | None = None
    proxy_provider: str | None = None
    """``kookeey`` · ``other`` · ``none``. Which provider this pair's exit belongs to.

    An account on another provider imports and dials like any other, so this is not a
    blocker — but it is worth seeing before the import rather than discovering later, because
    the credential templating and the *Fresh exit* recovery path are both composed from
    kookeey's own password grammar and do nothing for anything else."""
    twofa_reset_at: str | None = None
    """The registrator's own date, ISO-8601: when its reset completes (``timer``) or when it
    expects to claim the number again. Shown so a mid-reset number says *when the registrator
    is done with it*, not *new*."""
    twofa_state: str | None = None
    """``held`` · ``protected`` · ``wall`` · ``timer`` · ``reregister`` · ``None`` — the
    sidecar's own word on a cloud password.

    *wall* is a session the registrator saved *at* the cloud-password wall and never signed
    in (§240): it imports for the record, parked in 2FA Waiting undialled, and the row says
    why. *timer* is that wall with the registrator's own reset running from it: parked the
    same way, with the registrator's completion date on the row — on that date the registrator
    wipes the old account and re-registers the number with one SMS, so nothing here ever signs
    it in. *reregister* is the end of that road: the reset completed, the old account is wiped,
    the number is free to register again and this session is deauthorised — it dials dead, and
    the registrator's fresh pair re-imports over it.

    *held* is a sidecar that carries the password (``twoFA``): sellable as it is, the drawer
    reveals it for a buyer that asks. *protected* is a registrator that knows a password
    stands and did not hand it over (``twofa_protected``, §233): the number imports and
    verifies like the rest, then waits in 2FA Waiting while Telegram's seven-day reset runs
    (**D84**). Said here, before the import, because a week is worth knowing about in
    advance rather than reading off a tab afterwards. Never the password itself (**I7** — which
    is also why the field is not *named* `twofa`: the guard on response schemas forbids the
    name whatever it carries)."""


@dataclass
class ImportPreview:
    """What an import *would* do, computed without copying a byte (**B1**, **B20**).

    The scan the operator asked for: duplicates found by phone against inventory, orphans
    against open quarantine, unreadable files by actually opening them.
    """

    source_path: str
    found: int = 0
    new: int = 0
    duplicates: int = 0
    resolves_orphans: int = 0
    orphans: int = 0
    unreadable: int = 0
    incomplete: int = 0
    """Pairs whose sidecar is readable but too thin to dial. They would be quarantined."""
    two_numbers: int = 0
    """Pairs whose file name says one number and whose sidecar another. They would be held
    aside: which of the two is right is a person's to say."""
    proxy_failing: int = 0
    """Pairs whose exit did not answer, or rejected our credentials, when probed just now."""
    twofa_held: int = 0
    """New pairs that arrive *with* their cloud password — sellable as they are."""
    twofa_protected: int = 0
    """New pairs the registrator marked as password-protected without handing the password
    over. Each spends about a week in 2FA Waiting after verification (**D84**)."""
    twofa_wall: int = 0
    """New pairs the registrator saved at the cloud-password wall — never signed in. They
    import for the record and Telegram refuses them; the Dead row says why (§240)."""
    twofa_timer: int = 0
    """New pairs the registrator started Telegram's reset on from the wall (``timer_running``):
    parked in 2FA Waiting undialled like the wall, with the registrator's completion date —
    they are the registrator's to re-register on that date, not this app's to sell."""
    twofa_reregister: int = 0
    """New pairs whose reset the registrator has completed (``needs_recreate``): the old
    account is wiped and the number is free to register again. The session dials dead; the
    registrator's fresh pair re-imports over the row."""
    legacy: int = 0
    exits: int = 0
    """How many distinct exits the folder's pairs dial through."""
    exits_tried: int = 0
    """How many of them this pre-scan dialled: all of them, up to
    :data:`PREVIEW_EXITS_TRIED`; a sample spread across the folder beyond that."""
    by_country: dict[str, int] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    items: list[PreviewItem] = field(default_factory=list)
    items_left_out: int = 0
    """Rows :func:`bounded` took out of ``items``. The counts above are still of everything."""


#: How many pairs of a pre-scan are read at once (**D264**). Reading is opening two files a
#: pair, and on a PC each first opening waits for the virus scanner: 12 ms, one after another,
#: for 80,000 files. Waiting is what several threads do side by side.
PREVIEW_READERS = 8

#: The most distinct exits one pre-scan dials (**D264**). A delivery where every account has
#: an exit of its own had every one of them dialled before a byte was copied: eight at a time
#: and up to eight seconds each, hours for 40,000, to learn what the health scan after the
#: import finds out anyway, for every exit, in the background. Up to this many, all are tried
#: as before; beyond it a sample spread across the folder is, and the answer says so.
PREVIEW_EXITS_TRIED = 48

#: The most rows a pre-scan's answer carries (**D264**). The counts are of everything; the
#: rows are for reading, and nobody reads 40,000. Past this the rows that need a person come
#: first — what cannot be read, what is half a pair — and the answer says how many it left out.
PREVIEW_ROWS = 1000

#: The most failing exits a pre-scan names, one line each (**D264**). A provider that is down
#: fails every exit on it, and one line an exit was then every line of the answer.
PREVIEW_EXITS_NAMED = 20

#: The statuses a person has to do something about: the rows an answer leads with.
_NEEDS_ATTENTION = ("two_numbers", "unreadable", "incomplete", "orphan", "legacy")


#: The statuses of a pair that would be taken in.
_WOULD_COME_IN = ("new", "resolves_orphan", "reimport")


def bounded(report: ImportPreview) -> ImportPreview:
    """``report`` with at most :data:`PREVIEW_ROWS` rows, saying how many it left out.

    A folder that fits is answered whole and in its own order, as it always was. Past the
    ceiling the rows that need a person come first, then the others, each in the folder's
    order. Done to the report itself, once: a pre-scan that is kept for the page to collect
    keeps the rows it will answer with, and not the forty thousand it read.
    """
    if len(report.items) <= PREVIEW_ROWS:
        return report
    first = [item for item in report.items if item.status in _NEEDS_ATTENTION]
    rest = (item for item in report.items if item.status not in _NEEDS_ATTENTION)
    shown = first[:PREVIEW_ROWS]
    for item in rest:
        if len(shown) >= PREVIEW_ROWS:
            break
        shown.append(item)
    report.items_left_out += len(report.items) - len(shown)
    report.items = shown
    return report


class _Once:
    """A fact about a whole delivery, worked out when it is first asked for, and once."""

    def __init__(self, work: Callable[[], object]) -> None:
        self._work = work
        self._lock = threading.Lock()
        self._said: object = _NOT_READ

    def __call__(self):
        with self._lock:
            if self._said is _NOT_READ:
                self._said = self._work()
            return self._said


def preview(
    source: Path,
    *,
    check_proxies: bool = True,
    progress: Callable[[int, int, str], None] | None = None,
) -> ImportPreview:
    """What an import would do — now including whether each pair could actually be used.

    Two questions the old preview could not answer, both settled here without copying a byte
    and without dialling Telegram: is the sidecar complete enough to build a client from,
    and does its SOCKS5 exit still accept our credentials? The exits are probed once per
    distinct identity, concurrently, so a folder of 500 pairs on one provider is one probe.

    **For a folder of any size** (D264). The pairs are read :data:`PREVIEW_READERS` at a
    time and counted in the folder's order; what a lone session would borrow is worked out
    when one asks; and of more than :data:`PREVIEW_EXITS_TRIED` exits a sample is dialled.
    ``progress`` is told ``(pairs read, pairs in all, "reading" or "exits")`` as it goes, and
    may raise to give the pre-scan up: nothing has been written that would need undoing.
    """
    candidates, warnings = scan(source)
    # What a lone session would be given: a fact about the whole delivery, read through for
    # when a pair asks. It was read before the first pair, for every delivery — every
    # sidecar opened twice — and most deliveries have no pair that borrows.
    borrowed = _Once(lambda: delivery_credentials(candidates))
    # …and which file each session is taken in from, for a file that may be a copy.
    sessions = _Once(lambda: delivery_sessions(candidates))
    report = ImportPreview(source_path=str(source), warnings=list(warnings))
    counts: Counter[str] = Counter()
    # Each readable sidecar's exit, by the pair's name: ``None`` for a pair that names none.
    # The exit is all that is asked of a sidecar after its verdict, and it was the whole
    # parsed file that was kept, for every pair of the folder, until the pre-scan ended.
    exits: dict[str, ProxyValue | None] = {}
    session_files: dict[str, Path | None] = {}

    def read(cand: _Candidate) -> tuple[PreviewItem, Sidecar | None]:
        with session_scope() as session:  # a reader's own: a session is one thread's
            return _preview_one(session, cand, borrowed, sessions)

    with_files = [c for c in candidates if c.session is not None or c.sidecar is not None]
    #: The numbers this folder has already been counted as bringing. The import takes the
    #: first and finds the next *already held*, so that is what is said here.
    taken: set[str] = set()
    done = 0
    if progress:
        progress(0, len(with_files), "reading")
    readers = ThreadPoolExecutor(max_workers=max(1, PREVIEW_READERS), thread_name_prefix="prescan")
    try:
        # Handed out together and collected in the folder's order, whichever is read first.
        # Each in a copy of *this* thread's context, made here: made inside the reader it
        # was a copy of the reader's own, which is empty, and who is acting and what the log
        # lines are bound to did not reach the reading.
        verdicts = readers.map(
            lambda given: given[0].run(read, given[1]),
            [(copy_context(), cand) for cand in with_files],
        )
        for cand in candidates:
            has_pair = cand.session is not None and cand.sidecar is not None
            for extra in cand.extras:
                # A marker beside a live pair is the registrator's own metadata for this
                # account, dropped as noise at import (Importer._process); only an orphan
                # marker is the migration's evidence and is previewed as such.
                if has_pair:
                    continue
                report.legacy += 1
                report.items.append(
                    PreviewItem(
                        stem=extra.name,
                        phone=cand.phone,
                        phone_masked=phones.mask(cand.phone) if cand.phone else extra.name,
                        status="legacy",
                        detail="a legacy state marker — quarantined as evidence, never read as state",
                    )
                )
            if cand.session is None and cand.sidecar is None:
                continue

            item, sidecar = next(verdicts)
            if item.phone in taken and item.status in (*_WOULD_COME_IN, "orphan"):
                item = PreviewItem(
                    item.stem,
                    item.phone,
                    item.phone_masked,
                    "duplicate",
                    "this folder has the number more than once; the first is taken in",
                    country_iso=item.country_iso,
                    country_name=item.country_name,
                )
                sidecar = None
            elif item.status in _WOULD_COME_IN:
                taken.add(item.phone)
            done += 1
            if progress:
                progress(done, len(with_files), "reading")
            if sidecar is not None:
                exits[item.stem] = sidecar.proxy
                session_files[item.stem] = cand.session
            report.items.append(item)
            report.found += 1
            if item.status in _WOULD_COME_IN:
                if item.twofa_state == "held":
                    report.twofa_held += 1
                elif item.twofa_state == "protected":
                    report.twofa_protected += 1
                elif item.twofa_state == "wall":
                    report.twofa_wall += 1
                elif item.twofa_state == "timer":
                    report.twofa_timer += 1
                elif item.twofa_state == "reregister":
                    report.twofa_reregister += 1
            if item.status == "new":
                report.new += 1
                if item.country_iso:
                    counts[item.country_iso] += 1
            elif item.status == "duplicate":
                report.duplicates += 1
            elif item.status == "resolves_orphan":
                report.new += 1
                report.resolves_orphans += 1
                if item.country_iso:
                    counts[item.country_iso] += 1
            elif item.status == "reimport":
                report.new += 1
                if item.country_iso:
                    counts[item.country_iso] += 1
            elif item.status == "orphan":
                report.orphans += 1
            elif item.status == "incomplete":
                report.incomplete += 1
            elif item.status == "two_numbers":
                report.two_numbers += 1
            else:
                report.unreadable += 1
    finally:
        # A pre-scan given up, or one that failed, reads no further: what is being read is
        # finished and what has not been started is not begun.
        readers.shutdown(wait=True, cancel_futures=True)

    if check_proxies and exits:
        if progress:
            progress(done, len(with_files), "exits")
        _attach_proxy_health(report, exits, session_files)
    if exits:
        _say_proxy_accounts(report, exits)

    report.by_country = dict(counts.most_common())
    return report


def _say_proxy_accounts(report: ImportPreview, exits: dict[str, ProxyValue | None]) -> None:
    """Say, before a byte is copied, when the folder's exits go through a proxy account that
    cannot carry them — no balance left, little left, or not connected here when they need it.

    Asked on 2026-11-09: *"our system must be handle and import properly all proxy accounts files
    if the connected proxy accounts have balance, if don't have balance then also notify"*. Each
    account keeps the provider and port its own file names, whatever the default is (**D97**).
    So this counts the folder by provider, and asks each one what the last balance check found
    (memory only: no provider API is called from a preview). One proxy account per provider is
    the operator's case, so every exit on a provider is counted against the account connected
    for it. "Not connected" is said only for exits that need it: every kookeey exit (its login is
    resolved from the identity connected here), and a NodeMaven exit carrying the password
    *template* rather than a password of its own.
    """
    from . import provider_accounts, proxy_provider
    from . import proxies as proxy_service

    on: dict[str, int] = {}
    needs: dict[str, int] = {}
    for exit_ in exits.values():
        provider = proxy_service.provider_of(exit_.host) if exit_ is not None else None
        if provider not in proxy_provider.PROVIDERS:
            continue
        on[provider] = on.get(provider, 0) + 1
        templated = (exit_.password or "").startswith(proxy_service._NODEMAVEN_PASSWORD_TEMPLATE)
        if provider == proxy_provider.PROVIDER or templated:
            needs[provider] = needs.get(provider, 0) + 1

    for provider in sorted(on):
        name = proxy_provider.PROVIDER_NAMES[provider]
        if not proxy_provider.is_connected(provider):
            count = needs.get(provider, 0)
            if count:
                report.warnings.append(
                    f"{_accounts(count)} through {name}, which is not connected here — connect "
                    "it on Connects → Proxy, or every dial through it is refused."
                )
            continue
        said = provider_accounts.balance_state(provider_accounts.last_read(provider))
        if said is None:
            continue
        state, words = said
        if state == "empty":
            report.warnings.append(
                f"{_accounts(on[provider])} through {name}, which has no balance left ({words}) "
                f"— add balance on {name}'s own site, or every dial through it is refused."
            )
        else:
            report.warnings.append(
                f"{_accounts(on[provider])} through {name}, which is running low ({words}) — "
                "add balance before it runs out."
            )


def _accounts(count: int) -> str:
    """``1 account dials`` · ``3 accounts dial``."""
    return f"{count} account dials" if count == 1 else f"{count} accounts dial"


def _attach_proxy_health(
    report: ImportPreview,
    exits: dict[str, ProxyValue | None],
    session_files: dict[str, Path | None],
) -> None:
    """Probe each distinct exit once and hang the verdict on every pair that uses it. Each is
    asked about the data centre that its account's own session file names.

    A failing exit is reported, never a blocker: an expired proxy subscription is a fact
    about the exit, not about the account, and the pair is still worth taking custody of
    (**R5** — the outage this makes loud is precisely the one that used to be silent).
    """
    from ..domain.errors import LockedError, ProxyAccountMissing
    from . import provider_exits
    from . import proxies as proxy_service

    # Probe with the same password resolution the importer will store, so a preview and
    # the import that follows it see the same exit verdict.
    #
    # A placeholder nothing here can fill in is **not probed** (`bugs.md`, 2026-11-18): it was
    # dialled as it stood, and NodeMaven answered `407` for every pair on the review — a failed
    # login at the provider per pair, before a byte was copied. It is answered in words instead.
    resolved: dict[str, proxy_service.ProxyValue | None] = {}
    refused: dict[str, proxy_service.ProxyProbe] = {}
    for stem, exit_ in exits.items():
        try:
            resolved[stem] = proxy_service.resolved_value(exit_)
        except (ProxyAccountMissing, LockedError) as exc:
            refused[stem] = proxy_service.ProxyProbe(
                False, proxy_service.NOT_CONNECTED, exc.message
            )
    # Every exit, up to :data:`PREVIEW_EXITS_TRIED`; beyond that a sample spread evenly
    # across the folder, first and last included, so one country's subfolder is not all of it.
    distinct = list(
        dict.fromkeys(key for value in resolved.values() if (key := proxy_service.probe_key(value)))
    )
    report.exits = len(distinct)
    if len(distinct) > PREVIEW_EXITS_TRIED:
        step = (len(distinct) - 1) / max(PREVIEW_EXITS_TRIED - 1, 1)
        sample = {distinct[round(index * step)] for index in range(PREVIEW_EXITS_TRIED)}
        tried = {
            stem: value
            for stem, value in resolved.items()
            if proxy_service.probe_key(value) in sample
        }
        report.warnings.append(
            f"tried {len(sample)} of {len(distinct)} exits, a sample spread across the folder "
            "— every exit is checked by the health scan after the import"
        )
    else:
        sample, tried = set(distinct), resolved
    report.exits_tried = len(sample)
    results = proxy_service.probe_many(
        list(tried.values()),
        centres=proxy_service.data_centres(
            (value, session_files.get(stem)) for stem, value in tried.items()
        ),
    )
    # What becomes of a pair whose file names no exit. It is never dialled without one
    # (**D99**), and this said that it would be.
    with session_scope() as session:
        gives_one = next(iter(provider_exits.usable(session)), None)
    none_of_its_own = (
        f"no exit of its own: the import gives it one from {provider_exits.NAMES[gives_one]}, "
        "in the number's country"
        if gives_one
        else "no exit, so nothing dials it: connect a proxy account on Connects → Proxy and the "
        "import gives it one"
    )
    for item in report.items:
        if item.stem not in exits:
            continue  # no sidecar that could be read: nothing is known of its exit
        exit_ = exits[item.stem]
        if exit_ is None:
            item.proxy_provider = proxy_service.NO_PROVIDER
            item.proxy_code = "no_proxy"
            if item.twofa_state in _WAITS_FOR_A_PASSWORD:
                # Not dialled, so none is looked for (`_waits_for_a_password`).
                item.proxy_detail = (
                    "no exit of its own, and none is needed: it waits in 2FA Waiting"
                )
                continue
            no_country = bool(gives_one) and not item.country_iso
            item.proxy_detail = (
                "no exit of its own, and the number's country is not known, so none can be "
                "looked for: nothing dials it until a person gives it one"
                if no_country
                else none_of_its_own
            )
            if no_country or not gives_one:
                report.proxy_failing += 1
            continue
        item.proxy_label = f"{exit_.host}:{exit_.port}"
        item.proxy_provider = proxy_service.provider_of(exit_.host)
        result = refused.get(item.stem) or results.get(
            proxy_service.probe_key(resolved.get(item.stem))
        )
        if result is None:
            continue
        item.proxy_code = result.code
        item.proxy_detail = result.detail
        if not result.ok:
            report.proxy_failing += 1
    failing = {
        (item.proxy_label, item.proxy_detail)
        for item in report.items
        if item.proxy_code and item.proxy_code != "reachable" and item.proxy_label
    }
    named = sorted(failing)
    for label, detail in named[:PREVIEW_EXITS_NAMED]:
        report.warnings.append(f"exit {label}: {detail}")
    if len(named) > PREVIEW_EXITS_NAMED:
        # Not *each row says which*: of a large folder the answer carries a thousand rows.
        report.warnings.append(
            f"… and {len(named) - PREVIEW_EXITS_NAMED} more exits that do not answer. The "
            "health scan after the import tries every exit, and the list of exits shows the "
            "ones that fail first"
        )

    foreign = sorted(
        {
            item.proxy_label
            for item in report.items
            if item.proxy_provider == proxy_service.OTHER_PROVIDER and item.proxy_label
        }
    )
    if foreign:
        report.warnings.append(
            f"{len(foreign)} exit(s) are not on a supported provider ({', '.join(foreign[:3])}"
            + (" …" if len(foreign) > 3 else "")
            + "). They import and dial normally, but automatic credential templating is only available for supported providers (Kookeey, NodeMaven)."
        )


def _read_sidecar(path: Path, *, fallback_phone: str) -> Sidecar:
    """Parse one sidecar so that every way it can fail arrives as an exception the callers
    already handle.

    ``read_text`` raises ``UnicodeDecodeError`` on a file that is not text at all — an
    AppleDouble stub, a truncated copy, an image someone renamed ``.json``. It is a
    ``ValueError`` but *not* a ``JSONDecodeError``, so it escaped the handler at both call
    sites and failed the **whole folder**: one 4 KB stub returned a 500 from
    ``/imports/preview`` and 456 good pairs became unpreviewable. Same shape as the numeric
    ``api_hash`` bug, arriving from a different direction — so the fix is the same one, in
    the one place both callers share.
    """
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise SidecarError(f"not text at all — {exc.reason} at byte {exc.start}") from exc
    return parse_sidecar(json.loads(text), fallback_phone=fallback_phone)


#: The key a rebuilt sidecar carries so it can never be mistaken for the registrator's own.
#:
#: The account page prints every key of this file. A synthesised one that looked original
#: would have somebody debugging a device fingerprint that was never real, or trusting a
#: `twoFA: ""` that means *we do not know* rather than *there is none*.
REBUILT_MARK = "rebuilt_by_tgsell"

#: The key a sidecar carries when the registrator's own file was kept but its API credentials
#: were borrowed from the delivery. Same reason as :data:`REBUILT_MARK`, and a different word
#: because it is a different fact: this file *is* the registrator's, apart from two fields.
COMPLETED_MARK = "api_completed_by_tgsell"

#: The key a sidecar carries when its device fields are ours (:func:`stable_device`): the
#: registrator named no device, and the account page must not show one as though it had.
DEVICE_MARK = "device_assigned_by_tgsell"


def delivery_credentials(candidates: list[_Candidate]) -> tuple[int, str] | None:
    """The ``api_id``/``api_hash`` this delivery's own sidecars agree on, or ``None``.

    A ``.session`` with no ``.json`` beside it holds everything Telegram needs — the auth key,
    the datacentre — and nothing this app needs to *build a client with*. `build_credential`
    refuses an account with no api credentials, so such a number was shelved as
    ``ORPHAN_SESSION`` to wait for a second half that, for a registrator that simply failed to
    write one, is never coming. **297 numbers were in that queue** on the operator's machine.

    Its neighbours are the honest place to look. A registrator writes one application id
    across a delivery: measured across all ten folders on the operator's machine, api_id ``6``
    — Telegram Desktop's published id — is about 90% of every one of them, with ``4``
    (Android) the remainder. So the commonest pair in the delivery is not a guess about *this*
    number so much as a reading of the tool that made it.

    ``None`` when the delivery has nothing readable to learn from, and that is deliberate:
    an invented credential produces a row that reads as inventory and can never be dialled,
    which is a worse answer than the honest wait it would replace.
    """
    counts: Counter[tuple[int, str]] = Counter()
    for cand in candidates:
        if cand.sidecar is None:
            continue
        try:
            side = _read_sidecar(cand.sidecar, fallback_phone=cand.phone)
        except (OSError, json.JSONDecodeError, SidecarError):
            continue  # a broken neighbour teaches nothing; it is reported on its own row
        api_hash = (side.api_hash or "").strip()
        if side.api_id and api_hash:
            counts[(int(side.api_id), api_hash)] += 1
    if not counts:
        return None
    return counts.most_common(1)[0][0]


#: The official Android application ids. A device profile is only ever filled in under one of
#: these: an Android phone reported under Telegram Desktop's id would be the very mismatch the
#: profile exists to remove.
ANDROID_API_IDS = frozenset({4, 6})

#: Phones the registrator itself has reported for this stock, with the Android level it gave
#: each. Read off the operator's own inventory on 2026-11-18 — the commonest pairs of 214
#: distinct devices — so a number given one of these is indistinguishable, by its device, from
#: its neighbours. **Append only.** The pick is an index into this tuple (:func:`stable_device`),
#: so removing or reordering an entry would hand a different phone to a number that already has
#: one on another PC.
STABLE_DEVICES: tuple[tuple[str, str], ...] = (
    ("Vivo X90", "SDK 33"),
    ("Xiaomi 22041216C", "SDK 31"),
    ("Motorola Moto G50 5G", "SDK 34"),
    ("Samsung Galaxy M13 5G", "SDK 33"),
    ("Samsung SM-A245FDSN", "SDK 34"),
    ("Samsung Galaxy M23", "SDK 34"),
    ("Motorola XT2201-2", "SDK 31"),
    ("Xiaomi M2103K19PY", "SDK 31"),
    ("Realme 10", "SDK 34"),
    ("Xiaomi 12 Lite NE", "SDK 31"),
    ("Realme 9 Pro", "SDK 33"),
    ("Xiaomi Black Shark 5 Pro", "SDK 31"),
)

#: The rest of the profile, the same for every number given one: the app build most of the
#: stock was registered on, and the locale the stock carries most often after its own
#: countries'. Constants rather than a neighbour's, because a neighbour is a fact about the
#: delivery and the delivery differs from PC to PC.
STABLE_APP = {
    "app_version": "13.0.0 (70129)",
    "lang_code": "en",
    "system_lang_code": "en-us",
    "lang_pack": "android",
}


def stable_device(phone: str, api_id: int | None) -> dict:
    """The device a number whose file names none is dialled as — **the same on every PC**.

    The operator, 2026-11-18: *"ensure same parameter use during access from every pc"*.

    **Why such a file gets a device at all.** Telethon cannot dial without one, so a file that
    names none was never sent *no* device: it was sent the code's own default, ``Desktop`` ·
    ``Windows`` · ``1.0`` — under the official Android ``api_id``, a Windows desktop on an app
    version that does not exist, a shape no real client has. One of the registrator's own
    phones on its own app is the closest thing to the truth that is known.

    **Why it does not come from the delivery.** A neighbour's profile was the first idea, and it
    is the same on two PCs only while both import the same folder — which grew from 58 pairs to
    71 in an afternoon. This reads nothing but the number: a SHA-256 of it (Python's own
    ``hash()`` is salted per process, and would pick differently on every start) indexes
    :data:`STABLE_DEVICES`. Any PC, any delivery, any day: the same number, the same phone. The
    importer then writes it into the stored sidecar, so it also travels with the pair.

    ``{}`` for an ``api_id`` that is not Android's — the file is then left as it is.
    """
    if api_id not in ANDROID_API_IDS:
        return {}
    digest = hashlib.sha256(phone.encode("utf-8")).digest()
    device, sdk = STABLE_DEVICES[int.from_bytes(digest[:8], "big") % len(STABLE_DEVICES)]
    return {"device": device, "sdk": sdk, **STABLE_APP}


def rebuilt_sidecar(phone: str, credentials: tuple[int, str]) -> dict:
    """The sidecar the registrator did not write, from what is actually known.

    Two facts and one borrowing. The **number** is the filename, which this importer already
    treats as evidence — it is what `is_plausible` was checked against. The **country** comes
    from the number itself (**B4**: E.164 is the only trustworthy source, and `reg_country` is
    the sidecar's own guess even when there is one). The **api credentials** are borrowed from
    the delivery, and :func:`delivery_credentials` says why that is a reading rather than a
    guess.

    What is *not* written is as deliberate as what is. No proxy, so the account is dialled
    through an exit assigned here rather than over the operator's own IP (**R5**); no device
    fingerprint, because inventing one would be a lie told to Telegram; and no ``twoFA``,
    which is the one real loss — an account that has a cloud password reads as though it has
    none until verification asks Telegram and corrects `twofa_present` from the answer. The
    password itself is gone, so such a number parks as `locked_2fa` and the drawer's
    seven-day reset (**D59**) is the way out.
    """
    api_id, api_hash = credentials
    country = phones.resolve_country(phone, None)
    return {
        "phone": phone,
        "session_file": phone,
        "api_id": api_id,
        "api_hash": api_hash,
        # Both spellings, because `parse_sidecar` reads either and the account page prints
        # what it finds — a file carrying one of them reads as half-written.
        "app_id": api_id,
        "app_hash": api_hash,
        "twoFA": "",
        "reg_country": country.iso or "",
        REBUILT_MARK: True,
        "rebuilt_at": f"{utcnow():%Y-%m-%dT%H:%M:%SZ}",
        "rebuilt_note": (
            "The registrator wrote no .json for this number. This file was built by Saba Center "
            "Automations from the session's own filename and the API credentials the rest of "
            "this delivery uses. It carries no proxy, no device fingerprint and no cloud "
            "password."
        ),
    }


#: What the row, the import item and the pre-scan all say about a session saved at the
#: cloud-password wall. One sentence in three places, so a count and a note agree by
#: construction (§240).
WALL_NOTE = "saved at the cloud-password wall — the registrator never signed in"

#: What the row says about a pair whose registrator marked a password and did not hand it over:
#: where it went, and that nothing dialled it to put it there (todo.md §3).
PROTECTED_NOTE = (
    "a cloud password is set and the registrator did not hand it over — in 2FA Waiting, not dialled"
)


def timer_note(when: datetime | None) -> str:
    """The row's first line for a wall pair the registrator started its reset from, so the
    operator reads *when the registrator is done with it* — and that nothing here is owed.

    The registrator's own source (``twofa_recovery.complete_reset``) says what the date
    means: the old account is wiped and the number registered again with one SMS. Until
    then, and after, this session is at the password wall and cannot be signed in from here.
    """
    date = f"around {when:%Y-%m-%d %H:%M}Z" if when is not None else "on its own date"
    return (
        f"{WALL_NOTE}, with its reset running — it completes {date}, then the registrator "
        "wipes the old account and re-registers the number with one SMS; in 2FA Waiting, "
        "not dialled"
    )


#: What the row says about a pair whose reset the registrator has completed: no password
#: stands, no session does either, and the way back into stock is the registrator's.
REREGISTER_NOTE = (
    "the registrator's reset is complete — the old account is wiped and the number is free to "
    "register again (one SMS, the registrator's job); this session is deauthorised and dials "
    "dead, and the re-registered pair re-imports over this row"
)


def _note_reimport(notes: str | None, *, was_wall: bool = False) -> str:
    """The note line a re-imported row carries, replacing the previous re-import line.

    The same shape as the other machine notes: prepended, never appended, and the older
    machine line is replaced rather than stacked when the number is re-imported again.
    Anything the operator typed stays.
    """
    previous = (
        "the previous session was saved at the password wall and the registrator has "
        "registered the number again"
        if was_wall
        else "the previous session was dead"
    )
    note = f"Re-imported on {utcnow():%Y-%m-%d}: {previous}; Telegram decides again."
    kept = (notes or "").strip()
    if kept.startswith("Re-imported on"):
        rest = kept.split("\n", 1)
        kept = rest[1].strip() if len(rest) > 1 else ""
    return f"{note}\n{kept}".strip() if kept else note


#: The fates that are Telegram's verdict on a *session* (`inventory.SESSION_FATES`): dead and
#: banned. Named here once for the importer, which reads them before `inventory` is imported.
_SESSION_FATES = frozenset({AccountDisposition.DEAD, AccountDisposition.BANNED})


def _wall_row(account: Account) -> bool:
    """A row parked at the cloud-password wall with no password held — nothing here can ever
    sign it in, and only the registrator's fresh pair can replace it (§240, 2026-11-09)."""
    return (
        account.availability is Availability.LOCKED_2FA
        and bool(account.twofa_wall)
        and account.twofa_password_enc is None
    )


def _reimportable(account: Account, incoming: Sidecar | None = None) -> bool:
    """A row the importer may take custody of again: Telegram's own session verdict — or the
    registrator's, for a number it has registered again.

    *Dead* and *banned* are what Telegram answered the last time this number was asked
    (**D69**), and a fresh pair for the same phone is the registrator's answer back — the
    session has been re-made, so the number goes through the ordinary workflow again:
    copied over the dead pair, verified, its exit dialled, its conversations scanned.

    **A wall row is the same case with the registrator's word instead of Telegram's**
    (2026-11-09). A session saved at the password wall — plain, or with the registrator's
    reset running from it — is parked in 2FA Waiting and nothing here can finish it; the
    registrator's own path ends in wiping the old account and registering the number again,
    and the pair it then ships is the only way that number returns to stock. So a fresh pair
    that is *not itself at the wall* replaces a wall row. One that is — the same delivery
    pre-scanned or imported again, the normal way to work (**B1**) — is *already held*, as
    every other duplicate is.

    Every other state outranks a re-import: a sold or offered number is the ledger's, a
    *frozen* one is a buyer's refusal (**D62**), a *held* one is the operator's hand.
    """
    from .inventory import SESSION_FATES

    if account.availability is Availability.QUARANTINED and account.disposition in SESSION_FATES:
        return True
    return _wall_row(account) and incoming is not None and not incoming.twofa_wall


def _peek_sidecar(sidecar_file: Path | None, phone: str) -> Sidecar | None:
    """The incoming pair's sidecar, parsed early for the one decision that needs it — whether
    it replaces a wall row — or ``None``; an unreadable file is refused where it always was."""
    if sidecar_file is None:
        return None
    try:
        return _read_sidecar(sidecar_file, fallback_phone=phone)
    except (OSError, json.JSONDecodeError, SidecarError):
        return None


def _sidecar_twofa(sidecar: Sidecar) -> str | None:
    """The sidecar's word on a cloud password, in the preview's vocabulary: ``held`` ·
    ``timer`` · ``wall`` · ``protected`` · ``reregister`` · ``None``.

    **The password we hold is asked about first.** ``twofa_state`` records where the
    registrator left the session and is multi-valued — nine distinct values in this vault —
    so a file carrying a real ``twoFA`` beside ``twofa_state: session_dead`` is a plain
    ``held`` pair with a note about its session. Testing the wall first made ``held``
    unreachable for it, previewed it with the bad-tone *password wall* pill and told the
    operator nothing could recover a number that needs no recovering.

    **Then the timer, before the wall it is a case of.** A ``timer_running`` pair *is* a wall
    (``WALL_STATES``); the finer word is kept because it carries the registrator's date, and
    the pre-scan counts the two apart so the operator sees the split (830 / 412 / 84 on the
    operator's own 2FA batch) before a byte is copied.
    """
    if (sidecar.twofa or "").strip():
        return "held"
    if sidecar.twofa_timer:
        return "timer"
    if sidecar.twofa_wall:
        return "wall"
    if sidecar.twofa_protected:
        return "protected"
    if sidecar.twofa_reregister:
        return "reregister"
    return None


#: The sidecar's words for a password that stands and is not here (:func:`_sidecar_twofa`).
_WAITS_FOR_A_PASSWORD = ("wall", "timer", "protected")


def _waits_for_a_password(sidecar: Sidecar) -> bool:
    """Does this pair go straight to 2FA Waiting — a password stands, and it is not here?

    The registrator's own word, read at import: a password it did not hand over
    (``twofa_protected``), or a session it saved at the password wall and never signed in
    (``twofa_wall`` — with or without the registrator's own reset running from it, ``timer``).
    The operator's rule (2026-10-07, todo.md §3): such a number waits in 2FA Waiting from the
    moment it lands, **with no health check** — the dial could only spend a connection on it,
    and until §2a it filed every wall session *dead*. The hourly 2FA sweep starts Telegram's
    reset for the password that stands, as it always has; a wall is never asked for one, since
    a reset needs a signed-in session.

    A pair that **carries** its password is not this: it is verified and sold as before. Nor
    is a ``reregister`` pair: no password stands on it any more, only a dead session, and
    Telegram is left to say so (**D41**).
    """
    return _sidecar_twofa(sidecar) in _WAITS_FOR_A_PASSWORD


def _preview_one(
    session: Session,
    cand: _Candidate,
    borrowed: tuple[int, str] | Callable[[], tuple[int, str] | None] | None = None,
    sessions: Callable[[], dict[bytes, Path]] = dict,
) -> tuple[PreviewItem, Sidecar | None]:
    """One candidate's verdict, plus its parsed sidecar so the caller can probe exits.

    The sidecar is handed back rather than re-read: a folder of 500 pairs should be parsed
    once, not once for the verdict and again for the proxy.

    ``borrowed`` is what the delivery agrees on, or how to find that out: asked only by a
    pair that borrows (D264).
    """

    def lent() -> tuple[int, str] | None:
        return borrowed() if callable(borrowed) else borrowed

    masked = phones.mask(cand.phone) if cand.phone else cand.stem
    if not phones.is_plausible(cand.phone):
        return (
            PreviewItem(cand.stem, cand.phone, cand.stem, "unreadable", "not a phone number"),
            None,
        )

    session_file, sidecar_file = cand.session, cand.sidecar
    completes = False
    if session_file is None or sidecar_file is None:
        wanted = (
            QuarantineReason.ORPHAN_SESSION
            if session_file is None
            else QuarantineReason.ORPHAN_SIDECAR
        )
        held = session.scalar(
            select(QuarantineItem).where(
                QuarantineItem.phone == cand.phone,
                QuarantineItem.reason == wanted,
                QuarantineItem.resolved_at.is_(None),
            )
        )
        if held is not None and Path(held.stored_path).is_file():
            completes = True
            if session_file is None:
                session_file = Path(held.stored_path)
            else:
                sidecar_file = Path(held.stored_path)

    vault = Vault()

    def a_copy(*also: str) -> PreviewItem | None:
        why = copy_of_a_session(session, vault, cand, sessions, *also)
        return why and PreviewItem(cand.stem, cand.phone, masked, "duplicate", why)

    lone = session_file is not None and sidecar_file is None
    if lone and (copied := a_copy()) is not None:
        return copied, None

    # A deleted row is found too, as the import finds it: the number is still ours, and the
    # import answers *already held* and says to restore it.
    existing = session.scalar(select(Account).where(Account.phone == cand.phone))
    deleted = existing is not None and existing.deleted_at is not None
    # Parsed early only for a wall row, whose fate turns on what the *incoming* file says.
    incoming = (
        _peek_sidecar(sidecar_file, cand.phone)
        if existing is not None and not deleted and _wall_row(existing)
        else None
    )
    whole = session_file is not None and sidecar_file is not None
    reimport = (
        existing is not None
        and not deleted
        # A lone session that is no copy has a key of its own, and the import takes it for a
        # number that waits at the password wall: the ``.json`` it is given names no wall.
        and (_reimportable(existing, incoming) or (lone and _wall_row(existing) and lent()))
    )
    again = (
        reimport
        and (whole or lent() is not None)
        and refused_before(vault, existing, cand.phone, session_file)
    )
    was_wall = reimport and existing is not None and _wall_row(existing)
    # Half a pair for a deleted number waits for its other half, as the import has it wait.
    half = not whole and (session_file is None or lent() is None)
    if existing is not None and (again or not reimport) and not (deleted and half):
        late = None if deleted or session_file else late_sidecar(vault, existing, sidecar_file)
        return (
            PreviewItem(
                cand.stem,
                cand.phone,
                masked,
                "duplicate" if late is None else "resolves_orphan",
                OWN_SIDECAR_CAME.replace("arrived and replaced", "would replace")
                if late is not None
                else DELETED_BEFORE
                if deleted
                else ALREADY_REFUSED
                if again
                else f"already in inventory as {existing.availability.value}",
                country_iso=existing.country_iso,
                country_name=phones.country_name(existing.country_iso),
                existing_availability=existing.availability.value,
            ),
            None,
        )

    # A session with no sidecar is rebuilt on import, so the gate must say so. It read
    # "would wait in quarantine for it", which is the one thing that will not happen — and a
    # pre-scan describing the old behaviour is worse than no pre-scan.
    if session_file is not None and sidecar_file is None and (pair := lent()) is not None:
        try:
            read_credential(session_file)
        except SessionError as exc:
            return (
                PreviewItem(cand.stem, cand.phone, masked, "unreadable", f"bad session: {exc}"),
                None,
            )
        country = phones.resolve_country(cand.phone, None)
        return (
            PreviewItem(
                cand.stem,
                cand.phone,
                masked,
                "reimport" if reimport else "new",
                (
                    "re-import — the previous session is dead; a sidecar will be rebuilt and "
                    "Telegram decides again"
                    if reimport
                    else "no sidecar — one will be rebuilt from the number and this delivery's own "
                    f"API credentials (api_id {pair[0]}), then Telegram decides"
                ),
                country_iso=country.iso,
                country_name=phones.country_name(country.iso),
                existing_availability=existing.availability.value if existing is not None else None,
            ),
            None,
        )

    if session_file is None or sidecar_file is None:
        missing = "session" if session_file is None else "sidecar"
        waiting = f"{missing} file is missing — would wait in quarantine for it"
        if missing == "sidecar":
            waiting += "; nothing in this folder to rebuild one from"
        return (
            PreviewItem(cand.stem, cand.phone, masked, "orphan", waiting),
            None,
        )

    try:
        sidecar = incoming or _read_sidecar(sidecar_file, fallback_phone=cand.phone)
    except (OSError, json.JSONDecodeError, SidecarError) as exc:
        return (
            PreviewItem(cand.stem, cand.phone, masked, "unreadable", f"bad sidecar: {exc}"),
            None,
        )
    if (why := two_numbers(cand.phone, sidecar)) is not None:
        copied = a_copy(sidecar.stated_number)
        return copied or PreviewItem(cand.stem, cand.phone, masked, "two_numbers", why), None
    try:
        read_credential(session_file)
    except SessionError as exc:
        return (
            PreviewItem(cand.stem, cand.phone, masked, "unreadable", f"bad session: {exc}"),
            None,
        )

    country = phones.resolve_country(cand.phone, sidecar.reg_country)
    missing = sidecar.missing_required
    if missing and (pair := lent()) is not None:
        # The import borrows the delivery's own pair for this file rather than shelving it,
        # so the gate says so. A pre-scan describing the old behaviour is worse than none.
        #
        # ``missing_required`` is then empty, and that is the honest reading rather than a
        # tidy-up: the field means *without which the pair can never be dialled*, and this
        # one will be. What was absent is in the sentence, where the operator reads it.
        status, detail = (
            "reimport" if reimport else "new",
            f"sidecar has no {', '.join(missing)} — api_id {pair[0]} will be borrowed from "
            "this delivery, the rest of the file is kept, then Telegram decides",
        )
        missing = ()
    elif missing:
        # Readable, but `build_credential` would refuse it: no api_id/api_hash means no
        # Telegram client can ever be built for this pair, and this delivery has no pair to
        # lend it, so it is not inventory.
        status, detail = (
            "incomplete",
            f"sidecar has no {', '.join(missing)} — cannot be dialled, and nothing in this "
            "folder to borrow them from",
        )
    elif completes:
        status, detail = "resolves_orphan", "completes an orphan already in quarantine"
    elif reimport:
        status, detail = (
            "reimport",
            (
                "re-import — the previous session was saved at the password wall and the "
                "registrator has registered the number again; the new pair is taken in and "
                "Telegram decides"
                if was_wall
                else "re-import — the previous session is dead; the new pair is taken in and "
                "Telegram decides again"
            ),
        )
    elif sidecar.twofa_timer:
        # The wall with the registrator's own reset running from it: parked the same way, and
        # the date is the one thing worth adding — it is when the registrator, not this app,
        # is done with the number.
        status, detail = "new", timer_note(sidecar.twofa_reset_at)
    elif sidecar.twofa_wall:
        # Imported all the same — the delivery is taken into custody whole (**B1**) — and said
        # here, before the copy. It used to be dialled and filed *dead* an hour later (23 rows in
        # one import); since todo.md §3 it lands in 2FA Waiting without a dial.
        status, detail = (
            "new",
            f"{WALL_NOTE}; it goes straight to 2FA Waiting, not dialled — only its password "
            "can open it",
        )
    elif sidecar.twofa_reregister:
        status, detail = "new", REREGISTER_NOTE
    else:
        status, detail = "new", "ready to import"
    return (
        PreviewItem(
            cand.stem,
            cand.phone,
            masked,
            status,
            detail,
            country_iso=country.iso,
            country_name=phones.country_name(country.iso),
            existing_availability=existing.availability.value if reimport and existing else None,
            missing_required=missing,
            missing_recommended=sidecar.missing_recommended,
            twofa_state=_sidecar_twofa(sidecar),
            twofa_reset_at=(iso_millis(sidecar.twofa_reset_at) if sidecar.twofa_reset_at else None),
        ),
        sidecar,
    )


# ------------------------------------------------------------ the health scan


def name_wall_sessions(
    session: Session, import_id: int, *, accounts: list[Account] | None = None
) -> int:
    """Say on the row what the registrator said in the file, for an import taken in before §240.

    A re-scan re-dials every account of the import. Before it does, each account's own
    sidecar in the vault is read once more, and a session the registrator saved at the
    cloud-password wall gets what today's import writes: the note line, first, above whatever
    Telegram answered; the item's own detail; and ``twofa_wall``, which is the row's own word
    for it. Idempotent in every write — a row that already says it is left alone — and total:
    an unreadable sidecar is skipped, never a reason to stop the scan. Returns how many were
    named.

    **What it must not write is `twofa_present`.** That flag is Telegram's answer
    (`verification` calls itself the authority *in both directions*, and `cloud_password`
    clears it after a reset); §240 set it here unconditionally on every re-scan, so one click
    of *Scan again* silently overruled both and could not be undone by either. A sellable
    number that had verified alive with no cloud password was flipped, parked in **2FA
    Waiting** by the hourly sweep, and given a seven-day reset for a password that does not
    exist. The wall is a fact about the *file*, and it has a column of its own.

    **Sold rows are left alone**, the same exclusion `schedule_scan` makes a hundred lines
    below: a sold number is not this import's to re-annotate, and rewriting its note only
    moved its `updated_at`.

    The vault copies a sidecar as it came, so this needs no passphrase; it is the same read
    the account drawer does.

    ``accounts`` is the set `schedule_scan` is about to queue against, handed in so the same
    rows are not selected twice in one pass; it is the same query when nothing is handed in.
    """
    vault = Vault(get_settings())
    if accounts is None:
        accounts = list(
            session.scalars(
                select(Account).where(
                    Account.import_id == import_id,
                    Account.deleted_at.is_(None),
                    Account.availability != Availability.SOLD,
                )
            )
        )
    if not accounts:
        return 0
    # One query for the items, and only the phones this pass can actually touch: the largest
    # import here is 276 accounts and every one of them was being materialised whichever way
    # its sidecar read.
    phones = [account.phone for account in accounts]
    items = {
        item.phone: item
        for part in in_parts(phones)
        for item in session.scalars(
            select(ImportItem).where(ImportItem.import_id == import_id, ImportItem.phone.in_(part))
        )
    }
    named = 0
    for account in accounts:
        try:
            sidecar = _read_sidecar(vault.sidecar_path(account.phone), fallback_phone=account.phone)
        except (OSError, json.JSONDecodeError, SidecarError):
            continue
        if not sidecar.twofa_wall:
            continue
        if WALL_NOTE not in (account.notes or ""):
            line = f"{utcnow():%Y-%m-%d %H:%M}Z — Import: {WALL_NOTE}"
            account.notes = f"{line}\n{account.notes.strip()}" if account.notes else line
            account.updated_at = utcnow()
        if not account.twofa_wall:
            account.twofa_wall = True
            account.updated_at = utcnow()
        item = items.get(account.phone)
        if item is not None and item.detail != WALL_NOTE:
            item.detail = WALL_NOTE
        named += 1
    if named:
        log.info("import.wall_sessions_named", import_id=import_id, named=named)
    return named


def schedule_scan(
    session: Session,
    import_id: int,
    *,
    verify: bool = True,
    proxies: bool = True,
    rerun: bool = False,
    scan_conversations: bool = False,
) -> dict[str, int]:
    """Queue a proof-of-sign-in for every account this import created, and one exit check.

    This is step 8 of Workflow A: an import is not finished when the files are copied, it
    is finished when every account has been asked whether it still signs in. One task per
    account, so one flood-wait or one dead exit costs one account, not the batch.

    ``scan_conversations`` piggybacks on the proof: the verify task carries the flag, and
    only an account that then proves it signs in queues a classification scan — so a dead
    account is never dialled twice.
    """
    from ..worker import Queued, enqueue, enqueue_many

    # A deliberate re-scan is also the repair path for an import taken in before §240: the
    # registrator's own word on a session is read from the vault and written on the row,
    # so the re-dial that follows lands under a note that says why.
    wall_named = name_wall_sessions(session, import_id) if rerun else 0
    # What the scan needs of each account, and no more: forty thousand accounts built whole
    # to read five facts of each was seconds of work and hundreds of megabytes (D264).
    accounts = session.execute(
        select(
            Account.id,
            Account.phone,
            Account.availability,
            Account.proxy_id,
            Account.dialable.label("dialable"),
            Account.twofa_password_enc.is_not(None).label("holds_password"),
        ).where(
            Account.import_id == import_id,
            Account.deleted_at.is_(None),
            Account.availability != Availability.SOLD,
        )
    ).all()
    # A row nothing can dial is left out and counted (§258). *Scan again* re-queued every
    # unsold row of an import, and the numbers **D69** gave back have no credentials: on the
    # operator's other machine that was 27 rows and 81 failed attempts, three each, nothing filed.
    undialable = sum(1 for account in accounts if not account.dialable)
    queued = 0
    #: In 2FA Waiting for a password nobody here holds — not dialled (todo.md §3). The health
    #: check could only spend a connection on them; the 2FA sweep's reset dials when there is
    #: something to ask, and a wall is never asked.
    twofa_waiting = 0
    #: Set aside because a buyer has the number (**D140**) — never dialled, on the first scan or
    #: on *Scan again*: the number is the buyer's. Released by a person, it is dialled as usual.
    held_back = held_back_by_a_sale(session, accounts)
    #: Waiting for a check already, or in one. *Scan again* makes tasks with no name of their
    #: own, so three presses were three checks of every account (``todo.md`` §52, 9).
    in_the_queue: set[int] = set()
    exits_in_the_queue: set[int] = set()
    if rerun:
        unfinished = Task.state.in_([TaskState.PENDING, TaskState.LEASED])
        in_the_queue = set(
            session.scalars(
                select(Task.account_id)
                .join(Account, Account.id == Task.account_id)
                .where(Task.kind.in_(SCAN_KINDS), unfinished, Account.import_id == import_id)
            )
        )
        for payload in session.scalars(
            select(Task.payload).where(Task.kind == "check_proxies", unfinished)
        ):
            exits_in_the_queue.update((payload or {}).get("proxy_ids") or ())
    already = 0
    if verify:
        proofs: list[Queued] = []
        for account in accounts:
            if not account.dialable:
                continue
            if account.phone in held_back:
                continue
            if account.availability is Availability.LOCKED_2FA and not account.holds_password:
                twofa_waiting += 1
                continue
            if account.id in in_the_queue:
                already += 1
                continue
            proofs.append(
                Queued(
                    {
                        "phone": account.phone,
                        "import_id": import_id,
                        "scan_conversations": scan_conversations,
                        # An import finishes the job: an account left `unreachable` had its
                        # exit fail, not its session, so it is given a fresh exit and asked
                        # again (**D43**) rather than being left as an unexplained "awaiting
                        # proof". One retry, bounded by the handler's idempotency key.
                        "retry_unreachable": True,
                    },
                    # The first scan is idempotent per account, so a retried import task
                    # cannot queue the same proof twice. A deliberate re-scan gets fresh tasks.
                    None if rerun else f"verify:import:{import_id}:{account.phone}",
                    account.id,
                )
            )
        # All of them at once, each by the rule for one (`worker.enqueue_many`, D264).
        enqueue_many(session, "verify_account", proofs)
        queued = len(proofs)
    exits = 0
    proxy_ids: list[int] = []
    if proxies:
        # The exit check follows the import context: only the exits these accounts use.
        # "Check every exit" is the `check_proxies` job with no list (proxies.check_all),
        # which is switched off as a schedule (D175) and run by hand, and *Check exits*.
        proxy_ids = sorted(
            {account.proxy_id for account in accounts if account.proxy_id} - exits_in_the_queue
        )
        # No exits in this import's context means there is nothing to check — *not* "check
        # them all". The worker reads a missing `proxy_ids` as the hourly job's "every
        # exit", and an empty list is falsy, so queuing one here used to dial every exit in
        # the system. Re-running an import over a folder already held (B1 calls that the
        # intended way to work) creates no accounts, so it hit this every time. 2026-08-31.
        #
        # In parts (D264). One task for forty thousand exits named them all in one question,
        # which the database refuses past 32,766; it wrote no verdict until the last exit
        # had been dialled, hours later; and it held its lane for all of that time.
        for part in in_parts(proxy_ids, EXITS_A_CHECK):
            # `import_id` rides along so *Stop importing* can withdraw this one too — the
            # handler reads only `proxy_ids`.
            enqueue(session, "check_proxies", {"proxy_ids": part, "import_id": import_id})
            exits += 1
    audit.record(
        session,
        action="import.scan_scheduled",
        entity_type="import",
        entity_id=import_id,
        after={
            "verify_queued": queued,
            "already_queued": already,
            "proxy_check": bool(exits),
            # How many, and the first of them: the list itself is on the tasks, and an import
            # of forty thousand exits wrote forty thousand numbers into this one line.
            "exits": len(proxy_ids),
            "proxy_ids": proxy_ids[:AUDIT_EXITS_NAMED],
            "scan_conversations": scan_conversations,
            "wall_named": wall_named,
            "undialable": undialable,
            "twofa_waiting": twofa_waiting,
            "held_back": len(held_back),
        },
    )
    return {
        "verify_queued": queued,
        "already_queued": already,
        "proxy_check": exits,
        "wall_named": wall_named,
        "undialable": undialable,
        "twofa_waiting": twofa_waiting,
        "held_back": len(held_back),
    }


#: How many exits one `check_proxies` task of an import is given: the same part *Check exits*
#: queues (``proxies.EXITS_A_CHECK``), under the name this module's callers and tests use.
EXITS_A_CHECK = _EXITS_A_CHECK

#: How many exit ids the audit line of a scan names; ``exits`` beside them says how many
#: there were.
AUDIT_EXITS_NAMED = 20


def held_back_by_a_sale(session: Session, accounts: Sequence) -> set[str]:
    """Which of these are set aside because a buyer has the number (**D140**).

    Asked of the books each time (`ledger.sold_before`), not of a mark on the row: a sale the
    person marks refused lets the number go at the next ask, with nothing to clear.

    ``accounts`` are accounts, or rows that carry a ``phone`` and an ``availability``.
    """
    from . import ledger

    aside = [
        account.phone for account in accounts if account.availability is Availability.QUARANTINED
    ]
    held: set[str] = set()
    for part in in_parts(aside, 400):  # each question names its numbers (`db.IN_LIST`)
        held |= set(ledger.sold_before(session, part))
    return held


#: What a withdrawn dial's task row says, and what :func:`scan_status` reads it back by. One
#: sentence, so a count and a reason agree by construction — the same rule as `WALL_NOTE`.
STOPPED_BY_OPERATOR = "stopped by the operator"

#: The task kinds a health scan runs on, all in the verify lane and all keyed by account:
#: the first proof, the fresh-exit retry (**D43**), and the provider-exit retry.
SCAN_KINDS = ("verify_account", "reproxy_and_verify", "provider_exit_and_verify")

#: Those that look for another exit first and check through it.
NEW_EXIT_KINDS = SCAN_KINDS[1:]


def stop_scan(session: Session, import_id: int, *, actor: str) -> dict:
    """*Stop importing*, the second half: withdraw every dial this import's health scan has
    not started yet, and the exit check queued with it.

    A stop that leaves four hundred dials running is not a stop (2026-11-09: the operator
    pressed *Cancel* on a 1,326-pair folder; the copy stopped at the next pair and the scan
    it had already queued kept dialling for the rest of the hour, with nothing on the page to
    press). So every ``PENDING`` task of :data:`SCAN_KINDS` on this import's accounts goes
    ``DEAD`` with :data:`STOPPED_BY_OPERATOR` on it — the worker never starts a dead task —
    and :func:`scan_status` counts those accounts as *stopped*, neither checked nor waiting,
    so the scan can finish. A dial already **leased** is in a thread that cannot be
    interrupted (**B23**: two clients on one session corrupt it) — it finishes and records
    its verdict, and the answer says how many are finishing. *Scan again* asks for the rest.

    Nothing dials here and nothing is undone: every pair copied stays in the vault, every
    verdict already written stands.
    """
    # The import's accounts are named by a question of their own, never listed: a list of
    # them is more names than the database takes past 32,766 accounts, and the one button
    # that stops a large import was the one that could not (D264).
    its_accounts = select(Account.id).where(
        Account.import_id == import_id, Account.deleted_at.is_(None)
    )
    its_dials = (Task.kind.in_(SCAN_KINDS), Task.account_id.in_(its_accounts))
    finishing = (
        session.scalar(
            select(func.count(Task.id)).where(*its_dials, Task.state == TaskState.LEASED)
        )
        or 0
    )
    # Every waiting one in one statement that writes what `Task.withdraw` writes. Forty
    # thousand of them were built one by one to be changed, with the write lock held (D264).
    stopped = session.execute(
        update(Task)
        .where(*its_dials, Task.state == TaskState.PENDING)
        .values(**Task.withdrawn(STOPPED_BY_OPERATOR))
        .execution_options(synchronize_session=False)
    ).rowcount
    exit_checks = 0
    for task in session.scalars(
        select(Task).where(Task.kind == "check_proxies", Task.state == TaskState.PENDING)
    ):
        if (task.payload or {}).get("import_id") == import_id:
            task.withdraw(STOPPED_BY_OPERATOR)
            exit_checks += 1
    audit.record(
        session,
        action="import.scan_stopped",
        actor=actor,
        entity_type="import",
        entity_id=import_id,
        after={"stopped": stopped, "finishing": finishing, "exit_checks": exit_checks},
    )
    log.info(
        "import.scan_stopped",
        import_id=import_id,
        stopped=stopped,
        finishing=finishing,
        exit_checks=exit_checks,
    )
    return {"stopped": stopped, "finishing": finishing, "exit_checks": exit_checks}


#: The two quarantine reasons that are about a **number** rather than a file. The rest —
#: an orphan, an unreadable sidecar, a collision — are artefacts that never became an
#: account, and belong to the import that could not read them.
#:
#: Nothing writes these two any more (**D69**: a refused account keeps its row and its pair stays
#: in the vault). They are the historical record of every number refused before that, and the
#: import report's ``files_only`` still uses this tuple to leave them out of *what could not be
#: read* — which they never were.
REFUSED_REASONS = (QuarantineReason.DEAD_SESSION, QuarantineReason.BANNED_ACCOUNT)


def _scan_bucket(account: Account) -> str:
    """The Health scan's word for where a verified account ended up.

    The scan used to bucket by ``verify_result`` alone, and for a cloud password that is the
    wrong column: the dial that finds one answers ``alive`` (**D84** — the ``needs_2fa``
    outcome is the sign-in shape, and an imported session never produces it), so a number
    parked in 2FA Waiting read *alive · sellable* on this report and the *cloud password*
    bucket had never once been non-zero. The report's question is *what can I sell*, and for
    that the availability outranks the dial's own word: a ``locked_2fa`` row, or one already
    waiting on its reset, is *cloud password* — however the dial went.
    """
    if account.availability is Availability.LOCKED_2FA or (
        account.waiting_kind == "twofa_reset" and account.availability is Availability.QUARANTINED
    ):
        return "needs_2fa"
    return str(account.verify_result)


#: How many rows of exits a scan's answer carries at most. They come back by endpoint and
#: health (:func:`_scan_exits`), so a real import has a handful; the ceiling is for a provider
#: whose every refusal reads differently.
SCAN_EXIT_ROWS = 200


def _scan_exits(session: Session, import_id: int) -> list[dict]:
    """This import's exits, **by endpoint and health** — one row for all the credentials alike.

    The page has always drawn them that way (`Exits.tsx` groups by ``host:port``): a provider
    that varies only the credential gives every account a row of its own with the same
    ``host:port``, and the answer carried each one — 40,000 rows for the owner's import of
    2026-12-23, every second and a half, built by fetching each exit by itself and then walking
    every account once per exit (**D264**). The database groups them now. ``credentials`` says
    how many exits a row stands for; ``id`` is the first of them.
    """
    mine = (Account.import_id == import_id, Account.deleted_at.is_(None))
    detail = func.substr(func.coalesce(Proxy.last_detail, ""), 1, 200)
    key = (Proxy.host, Proxy.port, Proxy.kind, Proxy.health, Proxy.last_code, detail)
    rows = session.execute(
        select(
            *key,
            func.min(Proxy.id),
            func.count(func.distinct(Proxy.id)),
            func.count(Account.id),
            func.max(Proxy.last_check_at),
        )
        .join(Account, Account.proxy_id == Proxy.id)
        .where(*mine)
        .group_by(*key)
        # The ones to look at first, should the ceiling ever cut the list: what is failing,
        # then what carries the most accounts.
        .order_by((Proxy.health == "ok"), func.count(Account.id).desc(), func.min(Proxy.id))
        .limit(SCAN_EXIT_ROWS)
    ).all()
    # What tells one exit from another on screen. A provider that puts the country in the
    # *password* — kookeey does — gives every row the same `host:port` and the same username,
    # so the report showed seven identical chips reading "gate.kookeey.info:1000 · dead · 1
    # account". The credential can never be displayed (**I7**); the countries it dials for can.
    countries: dict[tuple, set[str]] = {}
    for *group, iso in session.execute(
        select(*key, Account.country_iso)
        .join(Account, Account.proxy_id == Proxy.id)
        .where(*mine, Account.country_iso.is_not(None))
        .distinct()
    ):
        countries.setdefault(tuple(group), set()).add(iso)
    out = []
    for host, port, kind, health, code, text, first, credentials, accounts, checked_at in rows:
        out.append(
            {
                "id": first,
                "host": host,
                "port": port,
                "kind": kind,
                "health": health,
                "last_check_at": checked_at,
                "accounts": accounts,
                "credentials": credentials,
                "countries": sorted(countries.get((host, port, kind, health, code, text), ())),
                "code": code,
                "detail": text,
            }
        )
    return out


def scan_status(session: Session, import_id: int) -> dict:
    """How far the health scan of one import has got, from facts already recorded.

    **Read by groups** (D264). This is asked every second and a half while a scan runs, and
    it built every account of the import to count them: at 40,000 accounts that is seconds of
    work per poll and, past 32,766, a question that names more accounts than the database
    takes. One grouped statement now says how many accounts stand where — by their newest
    dial, their state and their verdict — and the places are decided once for each group, by
    the same ladder as before.
    """
    from ..domain.states import TaskState
    from ..infra.models import Task
    from . import cloud_password, inventory
    from . import readiness as readiness_service

    run = session.get(ImportRun, import_id)
    mine = (Account.import_id == import_id, Account.deleted_at.is_(None))
    open_states = [TaskState.PENDING, TaskState.LEASED]

    #: Where an account's most recent ``verify_account`` task stands. *This* is the current
    #: scan, however it was queued: a fresh import, one "Scan again", or several. ``NULL`` is
    #: an account nobody has asked about.
    newest_dial = (
        select(
            case(
                (Task.state.in_(open_states), "open"),
                (
                    and_(Task.state == TaskState.DEAD, Task.last_error == STOPPED_BY_OPERATOR),
                    "stopped",
                ),
                else_="closed",
            )
        )
        .where(Task.kind == "verify_account", Task.account_id == Account.id)
        .order_by(Task.id.desc())
        .limit(1)
        .scalar_subquery()
    )
    # Accounts being given a fresh exit right now (**D43**). Their last verdict is
    # `unreachable`, and it is *already being superseded* — reporting that as a settled result
    # would show the operator a number the app is in the middle of correcting, and make the
    # scan look finished while a second pass is still running.
    fresh_exit = exists().where(
        Task.kind.in_(NEW_EXIT_KINDS),
        Task.account_id == Account.id,
        Task.state.in_(open_states),
    )
    kind = (
        newest_dial.label("dial"),
        fresh_exit.label("retrying"),
        Account.availability.label("availability"),
        (func.coalesce(Account.waiting_kind, "") == "twofa_reset").label("reset"),
        Account.verify_result.label("verdict"),
        Account.disposition.label("fate"),
        func.coalesce(Account.twofa_wall, False).label("wall"),
        func.coalesce(cloud_password.a_reset_is_coming(), False).label("to_reset"),
    )
    inner = select(Account.id.label("id"), *kind).where(*mine).subquery()
    keys = [inner.c[column.name] for column in kind]
    groups: Counter[tuple] = Counter()
    for *key, count in session.execute(select(*keys, func.count()).group_by(*keys)):
        groups[tuple(key)] += count

    # Set aside because a buyer has the number, and never dialled (**D140**): asked of the
    # books each time (`ledger.sold_before`), so these are named one by one — the accounts
    # set aside that nobody has dialled, and no others. Each keeps its row in every count
    # below but one: its place is *a buyer has it*, whatever else its group says.
    held_back: Counter[tuple] = Counter()
    aside = session.execute(
        select(Account.phone, *kind).where(
            *mine, Account.availability == Availability.QUARANTINED, newest_dial.is_(None)
        )
    ).all()
    if aside:
        from . import ledger

        held: set[str] = set()
        for part in in_parts([row[0] for row in aside], 400):
            held |= set(ledger.sold_before(session, part))
        held_back.update(tuple(key) for phone, *key in aside if phone in held)

    # Progress is about *this* scan, so it is read from the tasks rather than from
    # `verify_result` — which is the last verdict an account ever got, however old.
    #
    # Reading it from the accounts made "Scan again" nonsense: every account still carried
    # the previous run's verdict, so the bar jumped straight to 100% and the outcome row
    # showed yesterday's "6 alive · sellable" while nothing had been re-dialled and every
    # exit was rejecting. A verdict that has been superseded by a queued proof is not a
    # result yet — it is waiting. Found on the operator's own screen, 2026-08-31.
    outcomes: Counter[str] = Counter()
    availability: Counter[str] = Counter()
    total = checked = pending = retrying = rejected = sellable = twofa_wall = 0
    twofa_waiting = twofa_reset = 0
    dialled = False
    for key, members in groups.items():
        dial, is_retrying, state, reset, verdict, fate, wall, to_reset = key
        dialled = dialled or dial is not None
        total += members
        availability[state.value] += members
        if fate in inventory.SESSION_FATES:
            rejected += members
        if state is Availability.SELLABLE:
            sellable += members
        # Inventory's *2FA Waiting* tab, by the tab's own rule (**D81**), so that the figure and
        # the list it opens are one question.
        if state is Availability.LOCKED_2FA or fate == AccountDisposition.WAITING:
            twofa_waiting += members
        if wall:
            twofa_wall += members
        if to_reset:
            twofa_reset += members
        if is_retrying:
            retrying += members
        # Set aside for a buyer: its place is decided, like a 2FA Waiting row's below, so it
        # is counted where it is and the scan can finish rather than reading *waiting* for a
        # dial that will not come.
        with_a_buyer = held_back[key]
        checked += with_a_buyer
        outcomes["sold_before"] += with_a_buyer
        count = members - with_a_buyer
        if not count:
            continue
        # `_scan_bucket`, for a group: a `locked_2fa` row, or one already waiting on its
        # reset, is *cloud password* — however the dial went.
        cloud_password = state is Availability.LOCKED_2FA or (
            bool(reset) and state is Availability.QUARANTINED
        )
        if is_retrying:
            # Being re-dialled through a fresh exit. Not a result, and not "waiting" either.
            pending += count
            outcomes["retrying"] += count
        elif dial == "open":
            pending += count
            outcomes["pending"] += count
        elif verdict:
            checked += count
            outcomes["needs_2fa" if cloud_password else str(verdict)] += count
        elif cloud_password:
            # In 2FA Waiting since the import, on the registrator's word, and never dialled
            # (todo.md §3). Not waiting for a dial: its place is decided, so it is counted
            # where it is — *cloud password* — and the scan can finish.
            checked += count
            outcomes["needs_2fa"] += count
        elif dial == "stopped":
            # Withdrawn by *Stop importing* before it was dialled (`stop_scan`): not a verdict
            # and not waiting for one — *Scan again* is the way to ask. Counted apart so the
            # bar can finish and the panel can say what happened.
            outcomes["stopped"] += count
        else:
            # Finished without a verdict (a task that went DEAD), or never asked.
            outcomes["pending"] += count
    if not outcomes["sold_before"]:
        del outcomes["sold_before"]

    # Another device is signed in to it as well. Said by the report because nothing else on
    # this page does, and a refused number's devices are nobody's concern.
    shared = (
        session.scalar(
            select(func.count(Account.id)).where(
                *mine,
                Account.other_sessions > 0,
                func.coalesce(Account.disposition, "").not_in(
                    [fate.value for fate in inventory.SESSION_FATES]
                ),
            )
        )
        or 0
    )

    # Verification is "skipped" only when the operator asked to skip it *and* no one has
    # since queued a proof for these accounts ("Scan again" on a skipped import queues
    # real tasks, and the scan then reports on them instead of pretending they are absent).
    verification_skipped = run is not None and not run.verify_after and not dialled

    items = dict(
        session.execute(
            select(ImportItem.outcome, func.count(ImportItem.id))
            .where(ImportItem.import_id == import_id)
            .group_by(ImportItem.outcome)
        ).all()
    )
    # Accounts this import brought in that were refused are counted off the **accounts**
    # (`rejected` above), by the History row's own rule, so the report and the row one click
    # apart say the same thing (§262). This counted `QuarantineItem` rows, which is where a
    # refusal went while a refusal deleted the account (**D41**); **D69** keeps the row, sets it
    # aside as `dead` or `banned` and writes nothing to quarantine, so from then on the count
    # was always 0 and the refused rows were counted as *admitted*: "All 43 admitted · Refused
    # 0" beside 36 dead. Sessions the registrator saved at the cloud-password wall (§240) are
    # counted the same way, on the column that holds the fact (`twofa_wall`) — not by matching
    # a 61-character prose sentence against `ImportItem.detail`.
    #
    # `availability` is the verdict, not the raw verify outcomes: where the accounts this
    # import created have actually ended up. "31 imported" says nothing an operator can act
    # on; "3 sellable, 24 dead, 2 banned" is the answer they came for.
    summary = readiness_service.summarise(session, scope=lambda stmt: stmt.where(*mine))

    return {
        "import_id": import_id,
        # Custody: every number this import took in. Since D69 a refused one keeps its row, so
        # the rows *are* the custody and the progress bar cannot run backwards as Telegram
        # refuses them — `admitted + rejected` is this.
        "total": total,
        "checked": checked,
        "pending": pending,
        # How many are being re-dialled through a fresh exit right now (**D43**).
        "retrying": retrying,
        "admitted": total - rejected,
        "rejected": rejected,
        "sellable": sellable,
        "shared": shared,
        "outcomes": dict(outcomes),
        "proxies": _scan_exits(session, import_id),
        "duplicates": items.get(ImportItemOutcome.DUPLICATE, 0),
        "quarantined": items.get(ImportItemOutcome.QUARANTINED, 0),
        "twofa_wall": twofa_wall,
        "twofa_waiting": twofa_waiting,
        "twofa_reset": twofa_reset,
        # Dials withdrawn by *Stop importing* before they ran — neither checked nor waiting.
        "stopped": outcomes.get("stopped", 0),
        "availability": dict(availability),
        "readiness": {
            "total": summary.total,
            "ready": summary.ready,
            "in_flight": summary.in_flight,
            "set_aside": summary.set_aside,
            "blockers": summary.blockers,
            "revenue_cents": summary.revenue_cents,
        },
        "verification_skipped": verification_skipped,
        # The scan is done when nothing is left queued. Requiring `checked == total` too
        # would hang forever on a verification task that went DEAD without a verdict — the
        # account then legitimately stays "waiting", and the operator can scan again.
        #
        # **And never while the copy is still running**: then nothing is queued *yet*, which
        # is not nothing left (`_still_being_copied`).
        "done": not _still_being_copied(session, run)
        and (verification_skipped or not total or pending == 0),
    }


def _still_being_copied(session: Session, run: ImportRun | None) -> bool:
    """Whether the copy a health scan follows has not ended yet.

    The dials are queued by the import's own task once its copy is over
    (``worker._import_path``): until then no dial is queued, and ``scan_status`` read that as
    none left. It answered ``done: true`` for the whole length of a copy, and the Imports page
    reads ``done`` as the end of the run. Found on the owner's installed app (2026-11-29): a
    page following an import still copying handed its panel back, saw the import still listed
    as running, followed it again, read the same answer, and went round until React ended the
    page — *This page could not be drawn*.

    Two moments are the copy's. Its run row is still open. Or the row is closed and the task
    that wrote it has not ended: the row is closed inside the copy and the dials are queued by
    the task after it, and the task's progress names the run it is writing (``import_id``,
    which is how a second attempt finds its own run — review I3).
    """
    if run is None:
        return False
    if run.finished_at is None:
        return True
    from ..domain.states import TaskState
    from ..infra.models import Task

    for task in session.scalars(
        select(Task).where(
            Task.kind == "import_path",
            Task.state.in_([TaskState.PENDING, TaskState.LEASED]),
        )
    ):
        progress = task.result.get("progress") if isinstance(task.result, dict) else None
        if isinstance(progress, dict) and progress.get("import_id") == run.id:
            return True
    return False


def open_quarantine_count(session: Session) -> int:
    """How many *numbers* are sitting in quarantine, not how many files.

    A refused pair puts two rows here — the session and its sidecar — so the eleven accounts
    Telegram rejected out of Batch08 were counted, badged and reported as **22** while the
    Imports history column beside them said 11. One of those had to be wrong, and it was the
    one an operator reads as "how much of my stock is no good".

    A file with no number of its own — a legacy marker, a sidecar too broken to name — has no
    number to group by, so it counts as itself rather than vanishing.
    """
    numbered = (
        session.scalar(
            select(func.count(func.distinct(QuarantineItem.phone))).where(
                QuarantineItem.resolved_at.is_(None), QuarantineItem.phone.is_not(None)
            )
        )
        or 0
    )
    nameless = (
        session.scalar(
            select(func.count(QuarantineItem.id)).where(
                QuarantineItem.resolved_at.is_(None), QuarantineItem.phone.is_(None)
            )
        )
        or 0
    )
    return int(numbered) + int(nameless)


def resolve_quarantine(
    session: Session,
    *,
    ids: list[int] | None = None,
    reason: str | None = None,
) -> list[QuarantineItem]:
    """Mark open quarantine items as dealt with. Returns the rows that changed.

    ``resolved_at`` has always meant *no longer open*, and until now exactly one thing wrote
    it: a later import supplying an orphan's missing half. That leaves no exit for the case
    that actually fills a quarantine — a session Telegram refused (**D41**). Those files are
    correct, kept on purpose, and there is nothing to fix about them; but *"144 number(s)
    could not become accounts"* counted them for ever, and a notice nobody can act on is one
    the operator learns to ignore (`services/notifications`).

    **Nothing is deleted.** The files stay in ``data/quarantine/`` with their verdict, which
    is the whole reason quarantine exists rather than a silent skip (**F1**, **F2**). This
    only records that a person has seen them. Re-importing a resolved pair still works: the
    import path looks for an *open* item to close, finds none, and quarantines afresh if
    Telegram refuses it again.

    ``ids`` names exact rows; ``reason`` takes every open row of one kind; neither takes all
    of them, because "clear everything" is not a thing to do by accident.
    """
    if not ids and not reason:
        raise ImportPathError("Say which quarantine items to resolve: ids, or a reason.")

    stmt = select(QuarantineItem).where(QuarantineItem.resolved_at.is_(None))
    if reason:
        stmt = stmt.where(QuarantineItem.reason == reason)
    asked = [stmt.where(QuarantineItem.id.in_(part)) for part in in_parts(ids)] if ids else [stmt]

    now = utcnow()
    changed = [item for one in asked for item in session.scalars(one)]
    for item in changed:
        item.resolved_at = now
    return changed


def validate_source(path_str: str, settings: Settings | None = None) -> Path:
    settings = settings or get_settings()
    if not path_str or not path_str.strip():
        raise ImportPathError("Give a folder to import from.")

    path = Path(path_str.strip()).expanduser()
    try:
        path = path.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        if settings.server_mode:
            # The copy on a server (D125) cannot see the operator's PC: a folder typed from it —
            # `D:\SABA MoBeLa V0.1\sessions\active`, twice on 2026-11-18 — can never open here,
            # and "could not be opened" sent the operator nowhere. Say where the way in is.
            raise ImportPathError(
                f"This copy of Saba Center runs on the server, so it cannot open a folder on "
                f"your PC ({path_str.strip()}). Upload it instead: Choose folder (or Choose "
                "ZIP/files) under 'Drop a ZIP or account folder here' on this page."
            ) from exc
        raise ImportPathError(f"That path could not be opened: {path_str}") from exc
    #: What the operator actually named — the archive itself, when it is one. The allowed
    #: roots are judged on this below, not on the folder it is extracted into.
    origin = path

    if path.is_file():
        if path.suffix.lower() == ".zip":
            import zipfile

            # Preview and start both validate the source. Re-extracting a large archive here
            # doubled the work, and using only ``path.stem`` let two same-named archives from
            # different folders overwrite each other's staging tree. The source fingerprint is
            # deliberately metadata-only: a changed archive is re-extracted, while an unchanged
            # one reuses the already validated tree from preview. The marker lives beside the
            # extracted tree so it can never become an import candidate.
            source_key = hashlib.sha256(str(path).encode("utf-8")).hexdigest()[:16]
            dest_dir = (
                settings.data_dir.parent
                / "deliveries"
                / "extracted_zips"
                / f"{path.stem}-{source_key}"
            )
            marker = dest_dir.with_name(dest_dir.name + ".source.json")
            fingerprint = {
                "source": str(path),
                "size": path.stat().st_size,
                "mtime_ns": path.stat().st_mtime_ns,
            }
            if dest_dir.is_dir() and marker.is_file():
                try:
                    if json.loads(marker.read_text(encoding="utf-8")) == fingerprint:
                        path = dest_dir
                        # Its time starts again: `incoming_deliveries.tidy_unpacked` goes by it.
                        marker.touch()
                    else:
                        raise ValueError("archive changed")
                except (OSError, ValueError, json.JSONDecodeError):
                    shutil.rmtree(dest_dir, ignore_errors=True)
                    marker.unlink(missing_ok=True)
            if path.is_file():
                shutil.rmtree(dest_dir, ignore_errors=True)
                marker.unlink(missing_ok=True)
                dest_dir.mkdir(parents=True, exist_ok=True)
                root = dest_dir.resolve()
                try:
                    with zipfile.ZipFile(path, "r") as zf:
                        for member in zf.infolist():
                            member_path = (dest_dir / member.filename).resolve()
                            # `startswith` let `../<stem>x/…` into a sibling folder.
                            if not member_path.is_relative_to(root):
                                continue
                            if member.is_dir():
                                member_path.mkdir(parents=True, exist_ok=True)
                            else:
                                member_path.parent.mkdir(parents=True, exist_ok=True)
                                with zf.open(member) as src, open(member_path, "wb") as dst:
                                    shutil.copyfileobj(src, dst)
                    marker.write_text(json.dumps(fingerprint), encoding="utf-8")
                    path = dest_dir
                except Exception as exc:
                    shutil.rmtree(dest_dir, ignore_errors=True)
                    marker.unlink(missing_ok=True)
                    raise ImportPathError(f"Could not extract zip archive: {exc}") from exc
        else:
            raise ImportPathError("The import source must be a folder or a .zip archive.")

    if Vault(settings).is_inside_vault(path):
        raise ImportPathError("Refusing to import the vault into itself.")

    # The allowed roots say where on the operator's disk the importer may *read*. They are
    # judged on what was named — an archive's own location, not the folder it is unpacked
    # into — and never on the app's own staging area: every accepted delivery is extracted
    # to ``deliveries/upload_<id>/`` and every ``.zip`` to ``deliveries/extracted_zips/``,
    # and with roots configured both were refused as "outside the allowed import roots",
    # which stranded every delivery and every archive import on an installation that had
    # taken the trouble to set roots at all.
    allowed = [Path(p).expanduser().resolve() for p in settings.import_allowed_roots if p]
    staging = (settings.data_dir.parent / "deliveries").resolve()
    staged = origin == staging or staging in origin.parents
    if (
        allowed
        and not staged
        and not any(origin == root or root in origin.parents for root in allowed)
    ):
        raise ImportPathError("That folder is outside the allowed import roots.")

    return path


def _task_cancelled(task_id: int) -> bool:
    """Has the operator pulled the task this import runs under?

    ``cancel_task`` marks a running import's task DEAD; the thread cannot be stopped from
    outside, so the importer asks between pairs — one read by primary key against the
    per-pair transaction that just committed. A task that is anything but LEASED is no longer
    this import's to run: dead is the cancel, and pending or done means the lease was lost.
    """
    with session_scope() as session:
        task = session.get(Task, task_id)
        return task is None or task.state is not TaskState.LEASED


#: The numbers an import is taking right now, each with its lock and how many are asking.
_taking: dict[str, tuple[threading.Lock, list[int]]] = {}
_taking_guard = threading.Lock()


@contextlib.contextmanager
def one_import_at_a_time(number: str):
    """Hold one number — a phone, or a file's stem — for one import (review **I8**).

    With the *Imports* lane wider than one, two folders are taken delivery of at once, and a
    number in both was processed by both: each asked *do we already hold this?* before the
    other had answered, each copied its pair into the same vault folder, and whichever
    stumbled — on the phone's uniqueness, or on the other's half-written file — undid "its"
    copy, which was the other import's. The account was left with a row and no files.

    Held from the question to the commit, so the second import asks when there is an answer
    and files the pair as *already held* — what a folder imported twice has always got
    (**B1**). Per number, not one lock for all: two imports of different numbers still run
    side by side, which is what the wider lane is for. In this process only, which is where
    the worker's lanes are; a second process is kept out by the lock on ``serve.lock``.
    """
    with _taking_guard:
        lock, asking = _taking.setdefault(number, (threading.Lock(), [0]))
        asking[0] += 1
    try:
        with lock:
            yield
    finally:
        with _taking_guard:
            asking[0] -= 1
            if not asking[0]:
                _taking.pop(number, None)


@lru_cache(maxsize=1)
def _named_by_the_books():
    """:meth:`Importer._the_books_name` as one statement, built once: it is put for every
    pair of every delivery."""
    from ..infra.models import BuyerMessage, Offer, Sale

    phone = bindparam("phone")
    return select(
        or_(
            exists().where(Sale.account_phone == phone),
            exists().where(Offer.account_phone == phone),
            exists().where(BuyerMessage.event_phone == phone),
        )
    )


#: One pair writes its rows at a time, in this process (**D264**).
#:
#: Several pairs of a delivery are in hand at once, and what takes a pair's time — three files
#: written and waited for — they do side by side. What a pair that is taken in then writes to
#: the database (its exit, its account, its rows) it writes alone, from the first of them to
#: its commit. *Found, or made* is why: the exit a whole delivery shares was looked for by two
#: pairs at once, found by neither and made by both, and the second was refused for it
#: (``uq_proxy_identity_v2``) and filed as a broken pair. SQLite takes one writer at a time
#: whatever is asked of it, so nothing is given up by saying so here. Taken after the number's
#: own lock, never before it.
#:
#: A candidate that is not taken in — already held, refused, set aside, failed — writes its one
#: row without waiting here. None of those looks for a row before it makes one, and SQLite
#: puts them in turn by itself.
_one_writer = threading.Lock()

#: Asked for before a lone session's delivery has been read through.
_NOT_READ = object()


class Importer:
    def __init__(self, settings: Settings | None = None, vault: Vault | None = None) -> None:
        self.settings = settings or get_settings()
        self.vault = vault or Vault(self.settings)
        #: The delivery in hand, for :attr:`_borrowed` to read through if a pair asks.
        self._delivery: list[_Candidate] = []
        self._agreed: object = _NOT_READ
        self._reading_through = threading.Lock()
        #: Which file each session of it is taken in from, for a file that may be a copy.
        self._sessions: Callable[[], dict[bytes, Path]] = dict
        #: What the pair this thread has in hand is holding until its commit.
        self._pair = threading.local()

    @property
    def _borrowed(self) -> tuple[int, str] | None:
        """The api credentials this delivery's own sidecars agree on, used to rebuild a
        sidecar the registrator did not write. ``None`` for a delivery with nothing readable
        to learn from — in which case a lone session waits in quarantine exactly as it used to.

        **Read when a pair asks, once** (D264). Every sidecar of the delivery was opened
        before the first pair was copied, to be ready for a lone session or a thin sidecar
        that most deliveries do not have: 40,000 files read to answer a question nobody
        went on to put. The answer is a fact about the whole delivery and the delivery does
        not change under an import, so it is the same whenever it is worked out.
        """
        with self._reading_through:
            if self._agreed is _NOT_READ:
                self._agreed = delivery_credentials(self._delivery)
            return self._agreed  # type: ignore[return-value]

    def _rows_in_turn(self) -> None:
        """From here to its commit, the pair in hand is the only one writing rows.

        See :data:`_one_writer`. A pair taken outside :meth:`_take` holds nothing and is
        not made to wait.
        """
        held = getattr(self._pair, "until_committed", None)
        if held is not None and not self._pair.writing:
            held.enter_context(_one_writer)
            self._pair.writing = True

    def _take(self, import_id: int, candidate: _Candidate) -> ImportItemResult | None:
        """One candidate, from *do we already hold this?* to its commit, on whichever
        thread it was given to.

        One number is one import's at a time (review I8): the lock is let go after the
        commit, so the next to ask sees the row. The rows are written in turn — for a whole
        pair from the moment its files are stored, so that the copying of several overlaps;
        for anything else (half a pair, a marker) from the start, because such a candidate
        may write a row before it has copied anything.
        """
        whole = candidate.session is not None and candidate.sidecar is not None
        with contextlib.ExitStack() as until_committed:
            self._pair.until_committed, self._pair.writing = until_committed, False
            try:
                with one_import_at_a_time(candidate.phone or candidate.stem):
                    if not whole:
                        self._rows_in_turn()
                    with session_scope() as session:
                        return self._process(session, import_id, candidate)
            finally:
                self._pair.until_committed = None

    # -- public ------------------------------------------------------------
    def run(
        self,
        source: Path,
        *,
        note: str | None = None,
        progress: Callable[[ImportReport], None] | None = None,
        verify_after: bool = True,
        check_proxies: bool = True,
        task_id: int | None = None,
        resume_import_id: int | None = None,
    ) -> ImportReport:
        """Take delivery of one folder.

        ``resume_import_id`` is the run an earlier attempt of the same task was writing
        (review **I3**). **One task, one run**: an attempt that is handed one carries on with
        it, and does not read again a pair that run already has an answer for. Every attempt
        used to open a run of its own, so after a power cut — or a vault locked mid-copy —
        the pairs the first attempt had taken were *duplicates* to the second; the first run
        read *running* for ever; and the health scan, queued per run, never reached the
        accounts the first attempt had created. Importing a folder a second time, as a
        second task, is still a second run (**B1**).

        ``verify_after`` / ``check_proxies`` are recorded on the run row so the operator's
        intent outlives the task payload — the health scan reads them back to say whether
        verification was skipped rather than inferring it.

        ``task_id`` is the worker task this runs under, when there is one. **Cancel used to
        stop nothing**: it marked the task dead and the thread copied every remaining pair
        regardless, then the run read *failed · cancelled by operator* over a folder that had
        in fact been imported whole. With the id, the loop asks the task row between pairs
        and stops at the next boundary — what is copied stays, the rest is never read, and
        the run row says exactly that: ``cancelled by the operator after N of M pairs``.

        **A locked vault is refused here, before a run row exists**, and raised rather than
        recorded. Every pair is encrypted into the vault, so a locked one fails every pair —
        and the per-pair catch-all below then filed each as *quarantined · unexpected failure:
        The vault is locked*, and the run *completed*: import #28 on 2026-09-15, fifteen good
        pairs reported broken and re-imported by hand. The worker has answered a locked vault
        with a deferral since it cost 31 verifications the same way (`worker.py`,
        ``LockedError``); it never saw this one because the importer caught it first. Raised,
        the task waits for the vault and starts on its own within a minute of it opening.
        """
        if not secret_box.unlocked:
            raise LockedError(
                "The vault is locked, so nothing can be encrypted into it. The import starts on "
                "its own once it is unlocked."
            )

        started = time.perf_counter()
        #: What the run being carried on has already answered, by the name each answer was
        #: recorded under. Empty for a first attempt.
        answered: dict[str, ImportItemResult] = {}
        with session_scope() as session:
            import_run = (
                session.get(ImportRun, resume_import_id) if resume_import_id is not None else None
            )
            if import_run is not None and import_run.source_path != str(source):
                import_run = None  # another folder's run: never this task's to carry on
            if import_run is not None:
                import_id = import_run.id
                # Open again. A power cut left neither an ending nor an error; a locked vault
                # left *failed* and its sentence, which is no longer true of this run.
                import_run.finished_at = None
                import_run.error = None
                import_run.verify_after = verify_after
                import_run.check_proxies = check_proxies
                for item in session.scalars(
                    select(ImportItem).where(ImportItem.import_id == import_id)
                ):
                    answered[item.phone] = ImportItemResult(
                        item.phone, item.outcome, item.detail, item.country_iso
                    )
                audit.record(
                    session,
                    action="import.resumed",
                    entity_type="import",
                    entity_id=import_id,
                    after={"source_path": str(source), "already_answered": len(answered)},
                )
                log.info("import.resumed", import_id=import_id, already=len(answered))
            else:
                import_run = ImportRun(
                    source_path=str(source),
                    source_kind="folder",
                    operator_note=note,
                    verify_after=verify_after,
                    check_proxies=check_proxies,
                )
                session.add(import_run)
                session.flush()
                import_id = import_run.id
                audit.record(
                    session,
                    action="import.started",
                    entity_type="import",
                    entity_id=import_id,
                    after={
                        "source_path": str(source),
                        "verify_after": verify_after,
                        "check_proxies": check_proxies,
                    },
                )

        try:
            candidates, warnings = scan(source)
            if not candidates:
                # A folder waits its turn for hours behind a large one (D264). One that has gone
                # meanwhile *completed* with nothing found, and nobody was told.
                if not source.exists():
                    raise ConflictError(
                        f"The folder is not there any more: {source}. Put it back, or plug its "
                        "disk in, and import it again.",
                        code="import.folder_missing",
                        details={"path": str(source)},
                    )
                warnings = [*warnings, "There is no account file in this folder."]
        except Exception as exc:
            self._mark_failed(import_id, exc)
            raise

        # What a session with no sidecar of its own will be given is a fact about the whole
        # delivery. It is read through for when a pair asks (:attr:`_borrowed`).
        self._delivery, self._agreed = candidates, _NOT_READ
        self._sessions = _Once(lambda: delivery_sessions(candidates))

        report = ImportReport(import_id=import_id, source_path=str(source), warnings=list(warnings))
        # What the progress bar counts down: candidates that could become an account. A
        # stem carrying only legacy markers is evidence, never a pair, and preview has
        # always left it out of `found` — so the import agrees rather than reporting a
        # total one higher than the preview the operator just read.
        report.total = sum(1 for c in candidates if c.session is not None or c.sidecar is not None)
        counts: Counter[str] = Counter()

        # The answer to "how big is this?" exists before the first pair is copied.
        if progress:
            progress(report)

        def take(candidate: _Candidate) -> tuple[ImportItemResult | None, bool]:
            """One candidate's answer, and whether it failed in a way nothing foresaw."""
            # Every stem is its own transaction: a failure at 24 leaves 23 imported.
            try:
                return self._take(import_id, candidate), False
            except LockedError:
                # The vault closed under a running import — somebody locked it mid-copy.
                # Not a broken pair, and not something the next pair will survive either:
                # the run is closed as failed, saying so, and the error goes up to the
                # worker, which waits for the vault and runs the folder again — the pairs
                # already in are then duplicates, which is the normal outcome (B1).
                raise
            except Exception as exc:  # pragma: no cover - defensive, must never abort a run
                log.error("import.item_failed", stem=candidate.stem, error=str(exc))
                failed = ImportItemResult(
                    phone=candidate.phone or candidate.stem,
                    outcome=ImportItemOutcome.QUARANTINED,
                    detail=f"unexpected failure: {exc}",
                )
                with session_scope() as session:
                    self._record_item(session, import_id, failed)
                return failed, True

        def count(candidate: _Candidate, result: ImportItemResult | None, failed: bool) -> None:
            if failed:
                report.failed += 1
            # Markers beside a live pair are dropped as noise (Importer._process), so they
            # are not counted as legacy here either; an orphan marker still is.
            if candidate.session is None or candidate.sidecar is None:
                report.legacy += len(candidate.extras)
            if result is None:
                # Legacy markers only — quarantined as evidence, counted as legacy, and
                # deliberately absent from `found` so the report reconciles.
                if progress:
                    progress(report)
                return

            report.items.append(result)
            report.found += 1
            if result.outcome is ImportItemOutcome.IMPORTED:
                report.imported += 1
                if result.country_iso:
                    counts[result.country_iso] += 1
            elif result.outcome is ImportItemOutcome.DUPLICATE:
                report.duplicates_skipped += 1
            elif result.outcome is ImportItemOutcome.QUARANTINED:
                report.quarantined += 1
            elif result.outcome is ImportItemOutcome.RESOLVED:
                report.imported += 1
                report.orphans_resolved += 1
                if result.country_iso:
                    counts[result.country_iso] += 1

            if progress:
                progress(report)

        # Several pairs in hand at once (**D264**). A pair is mostly the disk confirming
        # three files, and that is waited for side by side; one after another, 40,000 pairs
        # were close to an hour. What each pair is owed is unchanged — its own lock, its own
        # transaction, its own commit (:meth:`_take`) — and so is what the operator reads:
        #
        # * they are **counted in the folder's order**, oldest in hand first, whatever order
        #   they finished in, so the report and the bar read as they always did;
        # * the cancel is **asked before each pair** is handed out: pairs in hand finish,
        #   none is started after the answer;
        # * **one number is never in hand twice**: the first file read is the one taken.
        width = max(1, int(self.settings.import_pairs_at_once))
        pool = (
            ThreadPoolExecutor(max_workers=width, thread_name_prefix="import-pair")
            if width > 1
            else None
        )
        #: Handed out and not yet counted, oldest first: the candidate, its answer to come,
        #: and the number it holds while a thread has it.
        in_hand: deque[tuple[_Candidate, Future, str | None]] = deque()
        numbers_in_hand: set[str] = set()

        def count_the_oldest() -> None:
            candidate, answer, number = in_hand.popleft()
            try:
                result, failed = answer.result()  # waits for it; a locked vault comes up here
            finally:
                numbers_in_hand.discard(number)  # type: ignore[arg-type]
            count(candidate, result, failed)

        try:
            for candidate in candidates:
                # What has finished is counted first, so that the bar has moved before the
                # next question is put — the order these two have always come in.
                while in_hand and in_hand[0][1].done():
                    count_the_oldest()
                # Between pairs, never inside one: a pair is copied, encrypted and inserted in
                # one transaction, and the operator's cancel takes effect after it.
                if task_id is not None and _task_cancelled(task_id):
                    report.cancelled = True
                    break
                # …and an attempt carrying a run on takes what it has as answered. The pair
                # and its answer were written together, so an answer on record is a pair
                # that is in — or was set aside — and is not read a second time.
                known = answered.get(candidate.phone) or answered.get(candidate.stem)
                answer: Future = Future()
                if known is not None:
                    answer.set_result((known, False))
                    in_hand.append((candidate, answer, None))
                    continue
                number = candidate.phone or candidate.stem
                while number in numbers_in_hand or len(in_hand) >= width:
                    count_the_oldest()
                if pool is None:
                    answer.set_result(take(candidate))
                    in_hand.append((candidate, answer, None))
                    continue
                numbers_in_hand.add(number)
                # In a copy of this thread's context: who is acting, and what the log lines
                # of this task are bound to, are the same for a pair as for its import.
                in_hand.append(
                    (candidate, pool.submit(copy_context().run, take, candidate), number)
                )
            while in_hand:
                count_the_oldest()
            if report.cancelled:
                log.info(
                    "import.cancelled", import_id=import_id, done=report.found, of=report.total
                )
        except Exception as exc:
            self._mark_failed(import_id, exc)
            raise
        finally:
            # Before anything is swept: a pair still in hand when the run is ending early
            # (a locked vault) is finished first, and none that has not started is begun.
            if pool is not None:
                pool.shutdown(wait=True, cancel_futures=True)
            # Scratch, not a store. A rebuilt sidecar exists only long enough to be copied
            # into the vault by `store_pair`, and a delivery of 297 lone sessions that mostly
            # fail to read must not leave 297 synthesised files under `data/`. Its own
            # directory per run, so two imports at once cannot sweep each other's.
            shutil.rmtree(self._staging_dir(import_id), ignore_errors=True)

        report.by_country = dict(counts.most_common())
        report.duration_ms = int((time.perf_counter() - started) * 1000)

        with session_scope() as session:
            import_run = session.get(ImportRun, import_id)
            assert import_run is not None
            import_run.found_pairs = report.found
            import_run.imported = report.imported
            import_run.duplicates_skipped = report.duplicates_skipped
            import_run.quarantined = report.quarantined
            import_run.orphans_resolved = report.orphans_resolved
            import_run.finished_at = utcnow()
            counted = {
                "found": report.found,
                "imported": report.imported,
                "duplicates": report.duplicates_skipped,
                "quarantined": report.quarantined,
                "orphans_resolved": report.orphans_resolved,
            }
            if report.cancelled:
                # `cancel_task` closed this row the moment the operator pressed the button,
                # with the only sentence it could write. This is the honest one: how far it
                # got, over counts that are now final.
                import_run.error = (
                    f"cancelled by the operator after {report.found} of {report.total} pairs"
                )
                audit.record(
                    session,
                    action="import.cancelled",
                    entity_type="import",
                    entity_id=import_id,
                    after={**counted, "total": report.total},
                )
            else:
                audit.record(
                    session,
                    action="import.finished",
                    entity_type="import",
                    entity_id=import_id,
                    after=counted,
                )

        if progress and report.cancelled:
            # The last snapshot the task row will carry: the worker writes it unthrottled,
            # so the panel reads the final count rather than the one from 0.8 s before.
            progress(report)

        if not report.reconciles:  # pragma: no cover - guarded by tests
            report.warnings.append(
                "Counts do not reconcile — this is a bug, not a data problem. Please report it."
            )

        log.info(
            "import.done",
            import_id=import_id,
            found=report.found,
            imported=report.imported,
            duplicates=report.duplicates_skipped,
            quarantined=report.quarantined,
            resolved=report.orphans_resolved,
            ms=report.duration_ms,
        )
        return report

    # -- failure ------------------------------------------------------------
    @staticmethod
    def _safe_error(exc: Exception) -> str:
        """One line, length-capped, no traceback — what a person needs, nothing more.

        The audit layer redacts dict payloads; a plain string column needs the same care,
        so this never stores the exception's repr, args tuple or traceback.
        """
        text = str(exc).strip().replace("\n", " ") or type(exc).__name__
        return text[:500] if len(text) > 500 else text

    def _mark_failed(self, import_id: int, exc: Exception) -> None:
        """Persist a fatal import failure on its run row, then leave the task to retry.

        Already-committed per-item results are preserved: each pair lives in its own
        transaction, so this only records the failure of the attempt as a whole.
        """
        message = self._safe_error(exc)
        with session_scope() as session:
            run = session.get(ImportRun, import_id)
            if run is None:  # pragma: no cover - the run row is created before any work
                return
            run.error = message
            run.finished_at = run.finished_at or utcnow()
            audit.record(
                session,
                action="import.failed",
                entity_type="import",
                entity_id=import_id,
                after={"error": message},
            )
        log.error("import.failed", import_id=import_id, error=message)

    # -- one artefact ------------------------------------------------------
    def _process(
        self, session: Session, import_id: int, cand: _Candidate
    ) -> ImportItemResult | None:
        # A .code_hash / .dead_session beside a live .session + .json pair is the
        # registrator's own working metadata for *this* account, not predecessor state —
        # dropped like a ._* stub rather than filed as a quarantine row. The 2FA batch ships
        # one .code_hash per pair, which was 1027 rows of pure noise. A marker with no live
        # pair beside it is still the migration's evidence (docs/MIGRATION.md §3) and is kept.
        has_pair = cand.session is not None and cand.sidecar is not None
        for extra in cand.extras:
            if has_pair:
                continue
            self._quarantine(
                session,
                import_id,
                QuarantineReason.LEGACY_MARKER,
                extra,
                cand.phone,
                note="state encoded in a file extension is evidence, not state",
            )

        # Only legacy markers, no pair. There is nothing to import and nothing to hold as a
        # half-pair — the files are already quarantined above as evidence. ``None`` says
        # "not a candidate for inventory", and the caller leaves it out of ``found``.
        #
        # This used to fall through to the orphan branch below with *neither* half present,
        # where `assert present is not None` raised a bare AssertionError. It surfaced as
        # "unexpected failure: " — an empty message, counted under `failed` — for the most
        # ordinary input there is: a folder from the predecessor, whose dead accounts are
        # named `<phone>.dead_session` with no `.session` beside them (docs/MIGRATION.md §3).
        # Found 2026-08-31.
        if cand.session is None and cand.sidecar is None:
            return None

        if not phones.is_plausible(cand.phone):
            # Both files: only the session was kept, and the sidecar beside it is what
            # would say whose it is.
            for path in filter(None, (cand.session, cand.sidecar)):
                self._quarantine(
                    session,
                    import_id,
                    QuarantineReason.BAD_SIDECAR,
                    path,
                    None,
                    note=f"filename is not a phone number: {cand.stem}",
                )
            return self._record_item(
                session,
                import_id,
                ImportItemResult(cand.stem, ImportItemOutcome.QUARANTINED, "not a phone number"),
            )

        session_file, sidecar_file = cand.session, cand.sidecar
        resolved_quarantine: QuarantineItem | None = None

        # B2 — auto-resolution: does an earlier import hold the missing half?
        if session_file is None or sidecar_file is None:
            wanted = (
                QuarantineReason.ORPHAN_SESSION
                if session_file is None
                else QuarantineReason.ORPHAN_SIDECAR
            )
            held = session.scalar(
                select(QuarantineItem).where(
                    QuarantineItem.phone == cand.phone,
                    QuarantineItem.reason == wanted,
                    QuarantineItem.resolved_at.is_(None),
                )
            )
            if held is not None and Path(held.stored_path).is_file():
                resolved_quarantine = held
                if session_file is None:
                    session_file = Path(held.stored_path)
                else:
                    sidecar_file = Path(held.stored_path)

        def a_copy(*also: str) -> ImportItemResult | None:
            why = copy_of_a_session(session, self.vault, cand, self._sessions, *also)
            if why is None:
                return None
            return self._record_item(
                session,
                import_id,
                ImportItemResult(cand.phone, ImportItemOutcome.DUPLICATE, why),
            )

        lone = session_file is not None and sidecar_file is None
        if lone and (copied := a_copy()) is not None:
            return copied

        # The registrator wrote no sidecar. Build one rather than shelve the number.
        #
        # Asked for by the operator on 2026-09-10, looking at import #11: twelve admitted and
        # `+584149155064` shelved as *broken · sidecar missing*, its 28 KB session perfectly
        # good. It is not one number — 297 were waiting in `ORPHAN_SESSION` on that machine.
        #
        # **This admits nothing.** Everything the rebuilt file carries is read off the number
        # or borrowed from the delivery, and then the ordinary path runs: the session is read,
        # the account is created *unverified*, and Telegram decides whether it is stock
        # (**D41**, **D69**). A rebuilt sidecar cannot talk a dead session into inventory; all
        # it does is get the number as far as being asked.
        rebuilt_from: tuple[int, str] | None = None
        #: Set when the registrator's own sidecar was kept but its API credentials were
        #: borrowed from the delivery — the thin-sidecar branch further down.
        completed_from: tuple[int, str] | None = None
        if session_file is not None and sidecar_file is None and self._borrowed is not None:
            rebuilt_from = self._borrowed
            sidecar_file = self._write_rebuilt_sidecar(import_id, cand.phone, self._borrowed)

        if session_file is None or sidecar_file is None:
            # **Do we already hold this number?** Asked here, before half a pair is shelved
            # to wait for its other half (review I6). It was asked only further down, of whole
            # pairs — so half a pair for a number in stock waited in quarantine for a half
            # that was already in the vault, and a registrator's own sidecar arriving late
            # for an account admitted on a built one never reached it.
            answered = self._half_for_a_number_in_stock(
                session, import_id, cand, session_file=session_file, sidecar_file=sidecar_file
            )
            if answered is not None:
                return answered

            present = sidecar_file or session_file
            assert present is not None
            reason = (
                QuarantineReason.ORPHAN_SIDECAR
                if session_file is None
                else QuarantineReason.ORPHAN_SESSION
            )
            missing = "session" if session_file is None else "sidecar"
            self._quarantine(
                session,
                import_id,
                reason,
                present,
                cand.phone,
                note=f"waiting for the missing {missing}",
            )
            return self._record_item(
                session,
                import_id,
                ImportItemResult(cand.phone, ImportItemOutcome.QUARANTINED, f"{missing} missing"),
            )

        # B1 — duplicate check happens before a single byte is copied.
        #
        # Deliberately *not* filtered by ``deleted_at``: the phone is UNIQUE across every row,
        # live or soft-deleted, and it owns a vault directory keyed by that phone. Skipping a
        # soft-deleted row here would let the code fall through to ``store_pair`` (overwriting
        # that directory) and then to an INSERT that trips the unique constraint — whose
        # cleanup, ``remove_account_dir(phone)``, would delete the directory it just overwrote.
        # A number we already hold in any form is a duplicate, reported as one, not a crash.
        #
        # The one exception: a row filed **dead or banned** — Telegram's own session verdict
        # (**D69**) — or parked at the password wall with a fresh, signed-in pair arriving for
        # it (2026-11-09). A fresh pair for that phone is the registrator's answer back, so it
        # is re-imported: the pair is copied over the old one, the row is reset to
        # `unverified`, and the ordinary workflow (verify, exit check, conversation scan)
        # decides it again.
        existing = session.scalar(select(Account).where(Account.phone == cand.phone))
        incoming = (
            _peek_sidecar(sidecar_file, cand.phone)
            if existing is not None and existing.deleted_at is None and _wall_row(existing)
            else None
        )
        reimport = (
            existing is not None
            and existing.deleted_at is None
            and _reimportable(existing, incoming)
        )
        # …a **fresh** pair. That was the rule's own word and nothing asked it (review I5):
        # a folder imported a second time — the documented way to work (**B1**) — carries the
        # very file Telegram refused, and every dead number in it was copied over itself, its
        # verdict wiped, and dialled again. The same session is told by its key.
        again = reimport and refused_before(self.vault, existing, cand.phone, session_file)
        if again:
            reimport = False
        if existing is not None and not reimport:
            detail = (
                ALREADY_REFUSED
                if again
                else "already in inventory"
                if existing.deleted_at is None
                else DELETED_BEFORE
            )
            return self._record_item(
                session,
                import_id,
                ImportItemResult(
                    cand.phone,
                    ImportItemOutcome.DUPLICATE,
                    detail,
                    country_iso=existing.country_iso,
                ),
            )

        try:
            sidecar = incoming or _read_sidecar(sidecar_file, fallback_phone=cand.phone)
        except (OSError, json.JSONDecodeError, SidecarError) as exc:
            if rebuilt_from is None:
                self._quarantine(
                    session,
                    import_id,
                    QuarantineReason.BAD_SIDECAR,
                    sidecar_file,
                    cand.phone,
                    note=str(exc),
                )
            self._quarantine(
                session,
                import_id,
                QuarantineReason.BAD_SIDECAR,
                session_file,
                cand.phone,
                note="its sidecar could not be parsed",
            )
            return self._record_item(
                session,
                import_id,
                ImportItemResult(cand.phone, ImportItemOutcome.QUARANTINED, f"bad sidecar: {exc}"),
            )

        if (why := two_numbers(cand.phone, sidecar)) is not None:
            if (copied := a_copy(sidecar.stated_number)) is not None:
                return copied
            # Held under the number the ``.json`` names: a name is what a copy changes. Once
            # both files carry the right one, the pair that comes in closes these.
            for path in (session_file, sidecar_file):
                self._quarantine(
                    session,
                    import_id,
                    QuarantineReason.COLLISION,
                    path,
                    sidecar.stated_number,
                    note=why,
                )
            return self._record_item(
                session,
                import_id,
                ImportItemResult(cand.phone, ImportItemOutcome.QUARANTINED, why),
            )

        # A sidecar can parse and still be thin: `build_credential` refuses an account with
        # no api_id/api_hash, so such a pair could never be dialled, never verified, and
        # never sold.
        #
        # **Where the delivery agrees on a pair, borrow it** (operator, 2026-11-18: two of
        # 58 shelved here, their 28 KB sessions good, their own kookeey exit written on the
        # file, while the other 56 sidecars all said api_id 6). It is the same reading
        # :func:`delivery_credentials` already justifies for a session that arrived with no
        # sidecar at all — and a better one here, because only the credentials are borrowed:
        # the exit, the country and the cloud password on this file are the registrator's
        # own. This admits nothing. The ordinary path runs and Telegram decides (**D41**).
        #
        # With nothing in the delivery to learn from there is still nothing to dial with,
        # and the pair is quarantined exactly as before.
        missing = sidecar.missing_required
        if missing and self._borrowed is not None:
            completed_from = self._borrowed
            sidecar_file = self._write_completed_sidecar(
                import_id, cand.phone, sidecar_file, self._borrowed
            )
            sidecar = _read_sidecar(sidecar_file, fallback_phone=cand.phone)
            missing = sidecar.missing_required
        if missing:
            note = f"sidecar has no {', '.join(missing)}; the account could never be dialled"
            if rebuilt_from is None:
                self._quarantine(
                    session,
                    import_id,
                    QuarantineReason.BAD_SIDECAR,
                    sidecar_file,
                    cand.phone,
                    note=note,
                )
            self._quarantine(
                session,
                import_id,
                QuarantineReason.BAD_SIDECAR,
                session_file,
                cand.phone,
                note="its sidecar is missing the API credentials",
            )
            return self._record_item(
                session,
                import_id,
                ImportItemResult(cand.phone, ImportItemOutcome.QUARANTINED, note),
            )

        try:
            credential = read_credential(session_file)
        except SessionError as exc:
            self._quarantine(
                session,
                import_id,
                QuarantineReason.BAD_SESSION,
                session_file,
                cand.phone,
                note=str(exc),
            )
            # Not `sidecar_file` unconditionally: when the session arrived alone, that file
            # is one *this app* wrote a moment ago. Holding it would put an artefact the
            # operator never supplied on the Quarantine page, sourced from a staging path
            # that is swept at the end of the run, for a number whose registrator wrote no
            # `.json` at all. Only the session is theirs, so only the session is held.
            if rebuilt_from is None:
                self._quarantine(
                    session,
                    import_id,
                    QuarantineReason.BAD_SESSION,
                    sidecar_file,
                    cand.phone,
                    note="its session could not be read",
                )
            return self._record_item(
                session,
                import_id,
                ImportItemResult(cand.phone, ImportItemOutcome.QUARANTINED, f"bad session: {exc}"),
            )

        stored = self.vault.store_pair(
            cand.phone, session_src=session_file, sidecar_src=sidecar_file
        )
        try:
            self.vault.store_credential(
                cand.phone,
                secret_box.encrypt_json(
                    credential.to_canonical(api_id=sidecar.api_id, api_hash=sidecar.api_hash),
                    table="vault",
                    column="credential",
                    row=cand.phone,
                ),
            )
            # The files are stored, side by side with other pairs'. One more thing is done
            # beside them — the short question to the books, which writes nothing — and
            # then the rows are written in turn, from here to the commit
            # (:data:`_one_writer`).
            named = self._the_books_name(session, cand.phone)
            self._rows_in_turn()
            if reimport:
                account = self._update_account(
                    session, import_id, existing, sidecar, stored.directory, named=named
                )
            else:
                account = self._create_account(
                    session, import_id, cand.phone, sidecar, stored.directory, named=named
                )
            if rebuilt_from is not None:
                self._note_rebuilt_sidecar(session, account, rebuilt_from)
            if completed_from is not None:
                self._note_completed_sidecar(session, account, completed_from)
        except Exception:
            # Undo the copy — but only when this run created the directory. On a
            # **re-import** it belongs to a row that survives this rollback: the
            # transaction puts the account back exactly as it was (dead, in the Dead tab)
            # and `remove_account_dir` is a `rmtree`, so the session, the sidecar and the
            # credential of a number we still hold would go with it and the row would point
            # at nothing. The fresh pair stays where `store_pair` put it; re-running the
            # delivery is then an ordinary re-import, which is the recoverable outcome.
            #
            # …and only when **this copy** made it (review I8). A folder that was already
            # there with no row of ours is still somebody's: another import's, a moment
            # before its own row is written. Undoing "the copy" there removed that account's
            # session, sidecar and credential from under it.
            if not reimport and stored.created:
                self.vault.remove_account_dir(cand.phone)
            raise
        finally:
            # The temp file has been copied into the vault by `store_pair`, or the whole
            # directory has just been removed. Either way this is litter now. Both staged
            # files live under the data directory; the delivery's own file is never touched.
            staged = rebuilt_from is not None or completed_from is not None
            if staged and sidecar_file is not None:
                sidecar_file.unlink(missing_ok=True)

        outcome = ImportItemOutcome.RESOLVED if resolved_quarantine else ImportItemOutcome.IMPORTED
        if resolved_quarantine is not None:
            resolved_quarantine.resolved_at = utcnow()
            resolved_quarantine.resolved_by_import_id = import_id

        # A pair supersedes any other open orphan for the same phone.
        for open_item in session.scalars(
            select(QuarantineItem).where(
                QuarantineItem.phone == cand.phone,
                QuarantineItem.resolved_at.is_(None),
                QuarantineItem.reason.in_(
                    [
                        QuarantineReason.ORPHAN_SESSION,
                        QuarantineReason.ORPHAN_SIDECAR,
                        # …and a pair shelved as broken, now that one for the number is in
                        # stock. The two halves of a thin sidecar were held under this reason
                        # and nothing cleared them: borrowing the delivery's credentials would
                        # otherwise admit the number and leave the Quarantine page still saying
                        # *the account could never be dialled* about an account that now is.
                        QuarantineReason.BAD_SIDECAR,
                        # …and a session that could not be read: the good one for this
                        # number is in (``todo.md`` §52, 7).
                        QuarantineReason.BAD_SESSION,
                    ]
                ),
            )
        ):
            open_item.resolved_at = utcnow()
            open_item.resolved_by_import_id = import_id
        for open_item in self._this_pair_held_aside(session, cand.phone, credential.auth_key):
            open_item.resolved_at = utcnow()
            open_item.resolved_by_import_id = import_id

        detail = (
            WALL_NOTE
            if sidecar.twofa_wall
            else "re-imported — Telegram decides again"
            if reimport
            else "imported"
        )
        if account.availability is Availability.QUARANTINED:
            # Set aside on the way in because a buyer has the number (**D140**): the report says
            # so and to whom, rather than *imported* over a number that will not be dialled.
            from . import ledger

            if (held := ledger.sold_before(session, [cand.phone]).get(cand.phone)) is not None:
                detail = f"set aside, not dialled — {held.words}"
        return self._record_item(
            session,
            import_id,
            ImportItemResult(
                cand.phone,
                outcome,
                detail,
                country_iso=account.country_iso,
            ),
        )

    # -- helpers -----------------------------------------------------------
    def _create_account(
        self,
        session: Session,
        import_id: int,
        phone: str,
        sidecar: Sidecar,
        directory: Path,
        *,
        named: bool | None = None,
    ) -> Account:
        country = phones.resolve_country(phone, sidecar.reg_country)
        proxy_id = self._upsert_proxy(session, sidecar.proxy)

        register_time = None
        if sidecar.register_time:
            try:
                register_time = datetime.fromtimestamp(sidecar.register_time, tz=UTC)
            except (OverflowError, OSError, ValueError):
                register_time = None

        account = Account(
            phone=phone,
            telegram_user_id=sidecar.telegram_user_id,
            first_name=sidecar.first_name,
            last_name=sidecar.last_name,
            username=sidecar.username,
            liveness=Liveness.UNKNOWN,
            # Straight to 2FA Waiting when the file says a password stands that is not here
            # (todo.md §3); `schedule_scan` then leaves it undialled.
            availability=(
                Availability.LOCKED_2FA
                if _waits_for_a_password(sidecar)
                else Availability.UNVERIFIED
            ),
            country_iso=country.iso,
            country_source=country.source,
            dial_code=country.dial_code,
            sidecar_country=(sidecar.reg_country or None),
            import_id=import_id,
            proxy_id=proxy_id,
            vault_path=str(directory),
            api_id=sidecar.api_id,
            api_hash_enc=secret_box.encrypt(
                sidecar.api_hash, table="accounts", column="api_hash", row=phone
            ),
            device_fingerprint=sidecar.device_fingerprint,
            twofa_present=sidecar.twofa_present,
            # Its own fact, in its own column: a password stands, and this session can never
            # ask for it to be removed because it was never signed in (§240, corrected).
            twofa_wall=sidecar.twofa_wall,
            twofa_password_enc=secret_box.encrypt(
                sidecar.twofa, table="accounts", column="twofa", row=phone
            ),
            reg_outcome=(sidecar.reg_outcome or None),
            reg_provider=(sidecar.reg_provider or None),
            register_time=register_time,
        )
        # The first line on the row, in the shape every later line uses, so that when
        # Telegram's refusal is appended under it the operator reads *why* before *what*. The
        # timer before the wall it is a case of: its line carries the registrator's date.
        if sidecar.twofa_timer:
            account.notes = (
                f"{utcnow():%Y-%m-%d %H:%M}Z — Import: {timer_note(sidecar.twofa_reset_at)}"
            )
        elif sidecar.twofa_wall:
            account.notes = f"{utcnow():%Y-%m-%d %H:%M}Z — Import: {WALL_NOTE}"
        elif _waits_for_a_password(sidecar):
            account.notes = f"{utcnow():%Y-%m-%d %H:%M}Z — Import: {PROTECTED_NOTE}"
        elif sidecar.twofa_reregister:
            account.notes = f"{utcnow():%Y-%m-%d %H:%M}Z — Import: {REREGISTER_NOTE}"
        session.add(account)
        session.flush()

        audit.account_event(
            session,
            account_id=account.id,
            kind=AccountEventKind.IMPORTED,
            to_state=account.availability.value,
            actor="importer",
            detail={
                "import_id": import_id,
                "country_iso": country.iso,
                "country_source": country.source.value,
                "sidecar_country": sidecar.reg_country,
                "twofa_present": sidecar.twofa_present,
                "twofa_wall": sidecar.twofa_wall,
            },
        )
        # ``named`` is the caller's answer to :meth:`_the_books_name`, asked a moment ago.
        if self._the_books_name(session, account.phone) if named is None else named:
            self._note_prior_handover(session, account)
            self._hold_back_if_sold(session, account)
        return account

    def _update_account(
        self,
        session: Session,
        import_id: int,
        account: Account,
        sidecar: Sidecar,
        directory: Path,
        *,
        named: bool | None = None,
    ) -> Account:
        """Take an existing dead/banned row back through the ordinary workflow.

        The pair has already been copied over the dead one by `store_pair`. What is left is
        the row: everything the sidecar says about the fresh session is written again, and
        everything the *old* session's verification decided is cleared — the number is back
        to `unverified`, with no fate, no streak and no device list, exactly where a first
        import leaves it. Verification then decides it again (**D41**, **D69**).
        """
        country = phones.resolve_country(account.phone, sidecar.reg_country)
        proxy_id = self._upsert_proxy(session, sidecar.proxy)

        register_time = None
        if sidecar.register_time:
            try:
                register_time = datetime.fromtimestamp(sidecar.register_time, tz=UTC)
            except (OverflowError, OSError, ValueError):
                register_time = None

        previous_availability = account.availability
        # Read before the reset below clears it. `_reimportable` admits exactly two
        # dispositions, so *which* session verdict this import reversed is the one fact the
        # audit line carries that the row itself no longer will.
        previous_disposition = account.disposition
        # …and whether this replaces a wall row (the registrator registered the number again)
        # rather than a dead one, for the note's own words.
        was_wall = _wall_row(account)
        account.import_id = import_id
        account.vault_path = str(directory)
        account.telegram_user_id = sidecar.telegram_user_id
        account.first_name = sidecar.first_name
        account.last_name = sidecar.last_name
        account.username = sidecar.username
        account.country_iso = country.iso
        account.country_source = country.source
        account.dial_code = country.dial_code
        account.sidecar_country = sidecar.reg_country or None
        account.proxy_id = proxy_id
        account.api_id = sidecar.api_id
        account.api_hash_enc = secret_box.encrypt(
            sidecar.api_hash, table="accounts", column="api_hash", row=account.phone
        )
        account.device_fingerprint = sidecar.device_fingerprint
        account.twofa_present = sidecar.twofa_present
        account.twofa_wall = sidecar.twofa_wall
        account.twofa_password_enc = secret_box.encrypt(
            sidecar.twofa, table="accounts", column="twofa", row=account.phone
        )
        account.reg_outcome = sidecar.reg_outcome or None
        account.reg_provider = sidecar.reg_provider or None
        account.register_time = register_time

        # A fresh session: nothing the old one proved is known any more — and a password this
        # pair's file says stands, without carrying it, puts it straight in 2FA Waiting (§3).
        account.liveness = Liveness.UNKNOWN
        account.availability = (
            Availability.LOCKED_2FA if _waits_for_a_password(sidecar) else Availability.UNVERIFIED
        )
        account.last_verified_at = None
        account.verify_result = None
        account.unreachable_since = None
        account.unreachable_attempts = 0
        account.unreachable_last_at = None
        account.other_sessions = None
        account.other_sessions_at = None
        account.other_sessions_detail = None
        account.disposition = None
        account.held_reason = None
        account.waiting_until = None
        account.waiting_kind = None
        account.scrubbed_at = None
        account.notes = _note_reimport(account.notes, was_wall=was_wall)
        session.flush()

        audit.account_event(
            session,
            account_id=account.id,
            kind=AccountEventKind.IMPORTED,
            from_state=previous_availability.value,
            to_state=account.availability.value,
            actor="importer",
            detail={
                "import_id": import_id,
                "reimport": True,
                "reversed_verdict": (
                    previous_disposition.value if previous_disposition is not None else None
                ),
                "country_iso": country.iso,
                "country_source": country.source.value,
                "sidecar_country": sidecar.reg_country,
                "twofa_present": sidecar.twofa_present,
                "twofa_wall": sidecar.twofa_wall,
            },
        )
        audit.record(
            session,
            action="account.reimported",
            actor="importer",
            entity_type="account",
            entity_id=account.phone,
            after={
                "import_id": import_id,
                "from_availability": previous_availability.value,
                "from_disposition": (
                    previous_disposition.value if previous_disposition is not None else None
                ),
            },
        )
        # ``named`` is the caller's answer to :meth:`_the_books_name`, asked a moment ago.
        if self._the_books_name(session, account.phone) if named is None else named:
            self._note_prior_handover(session, account)
            self._hold_back_if_sold(session, account)
        log.info(
            "import.reimported",
            phone=f"{account.phone[:5]}…{account.phone[-3:]}",
            import_id=import_id,
        )
        return account

    def _half_for_a_number_in_stock(
        self,
        session: Session,
        import_id: int,
        cand: _Candidate,
        *,
        session_file: Path | None,
        sidecar_file: Path | None,
    ) -> ImportItemResult | None:
        """Answer half a pair whose number is already an account, or ``None`` to let it wait.

        Three answers (review **I6**):

        * **The registrator's own sidecar, for an account admitted on a built one** — the
          case that loses something. It is written onto the account and replaces the built
          file (:meth:`_complete_with_own_sidecar`), and the item reads *completed a pair*.
        * **Any other half for a number in stock** is *already held*, as a whole pair is.
        * **``None``** for a number nobody holds, a deleted one, and a dead or banned one:
          a fresh pair may replace that last (**D69**), so its fresh half is kept to be
          completed, exactly as before.
        """
        existing = session.scalar(select(Account).where(Account.phone == cand.phone))
        if existing is None or existing.deleted_at is not None or _reimportable(existing):
            return None

        sidecar = late_sidecar(self.vault, existing, sidecar_file)
        if sidecar is not None and sidecar_file is not None:
            self._complete_with_own_sidecar(session, import_id, existing, sidecar, sidecar_file)
            return self._record_item(
                session,
                import_id,
                ImportItemResult(
                    cand.phone,
                    ImportItemOutcome.RESOLVED,
                    OWN_SIDECAR_CAME,
                    country_iso=existing.country_iso,
                ),
            )

        return self._record_item(
            session,
            import_id,
            ImportItemResult(
                cand.phone,
                ImportItemOutcome.DUPLICATE,
                "already in inventory",
                country_iso=existing.country_iso,
            ),
        )

    def _complete_with_own_sidecar(
        self,
        session: Session,
        import_id: int,
        account: Account,
        sidecar: Sidecar,
        sidecar_file: Path,
    ) -> None:
        """Give an account admitted on a built sidecar the one its registrator wrote.

        What a built file could not know is what is written: the **cloud password**, the
        device the session was made on, the registrator's own api credentials and its record
        of the registration. Three things are left as they are, each on purpose:

        * **the exit**, when the account already has one — it was assigned here because the
          built file carried none, the session has been dialled through it, and moving a
          session that is working to another IP is how sessions are lost (`lessons.md` §28);
        * **the names**, when Telegram has already said them — verification's are the newer
          and the truer;
        * **where the account is**, with one exception: a number parked in 2FA Waiting for a
          password this file brings goes back to *unverified*, and this run asks Telegram
          about it again — the same road a completed reset takes.
        """
        from ..infra.vault import atomic_copy

        atomic_copy(sidecar_file, self.vault.sidecar_path(account.phone))

        account.api_id = sidecar.api_id
        account.api_hash_enc = secret_box.encrypt(
            sidecar.api_hash, table="accounts", column="api_hash", row=account.phone
        )
        if sidecar.device_fingerprint:
            account.device_fingerprint = sidecar.device_fingerprint
        password = (sidecar.twofa or "").strip()
        if password:
            account.twofa_password_enc = secret_box.encrypt(
                password, table="accounts", column="twofa", row=account.phone
            )
            account.twofa_present = True
        if account.proxy_id is None:
            account.proxy_id = self._upsert_proxy(session, sidecar.proxy)
        account.first_name = account.first_name or sidecar.first_name
        account.last_name = account.last_name or sidecar.last_name
        account.username = account.username or sidecar.username
        account.telegram_user_id = account.telegram_user_id or sidecar.telegram_user_id
        account.sidecar_country = sidecar.reg_country or account.sidecar_country
        account.reg_outcome = sidecar.reg_outcome or account.reg_outcome
        account.reg_provider = sidecar.reg_provider or account.reg_provider
        if sidecar.register_time and account.register_time is None:
            with contextlib.suppress(OverflowError, OSError, ValueError):
                account.register_time = datetime.fromtimestamp(sidecar.register_time, tz=UTC)

        # This run's, so its health scan asks Telegram about it with the password in hand.
        account.import_id = import_id
        previous = account.availability
        if password and previous is Availability.LOCKED_2FA and not account.twofa_wall:
            account.availability = Availability.UNVERIFIED
            account.waiting_until = None
            account.waiting_kind = None

        line = (
            f"The registrator's own sidecar arrived on {utcnow():%Y-%m-%d} and replaced the "
            "one built on import" + ("; it carries the cloud password." if password else ".")
        )
        kept = (account.notes or "").strip()
        if kept.startswith("Sidecar rebuilt on import"):
            rest = kept.split("\n", 1)
            kept = rest[1].strip() if len(rest) > 1 else ""
        account.notes = f"{line}\n{kept}".strip() if kept else line
        account.updated_at = utcnow()
        audit.record(
            session,
            action="account.sidecar_completed",
            actor="importer",
            entity_type="account",
            entity_id=account.phone,
            after={
                "import_id": import_id,
                "password": bool(password),
                "from_availability": previous.value,
                "to_availability": account.availability.value,
            },
        )
        log.info(
            "import.sidecar_completed",
            phone=f"{account.phone[:5]}…{account.phone[-3:]}",
            import_id=import_id,
            password=bool(password),
        )

    def _staging_dir(self, import_id: int) -> Path:
        """Where this run stages the sidecars it rebuilds. Swept when the run ends."""
        return self.settings.data_dir / "inbox" / "rebuilt" / str(import_id)

    def _write_rebuilt_sidecar(
        self, import_id: int, phone: str, credentials: tuple[int, str]
    ) -> Path:
        """Put the rebuilt sidecar somewhere `store_pair` can copy it from.

        A real file rather than a `Sidecar` threaded through the flow, for two reasons. The
        vault stores a *pair* and the account page reads the stored `.json` back — so a
        rebuilt account with no file there would be the one row whose sidecar tab is empty.
        And every step between here and `store_pair` — parsing, the required-field check, the
        credential read — then runs on exactly what a real delivery would have produced,
        rather than on a second path that has to be kept in step with the first.

        Written under the data directory, never beside the operator's own files: the importer
        copies and never writes into a delivery (**B20**).
        """
        staging = self._staging_dir(import_id)
        staging.mkdir(parents=True, exist_ok=True)
        path = staging / f"{phone}.json"
        rebuilt = rebuilt_sidecar(phone, credentials)
        if self._fill_device(rebuilt, phone):
            rebuilt["rebuilt_note"] = (
                "The registrator wrote no .json for this number. This file was built by Saba "
                "Center Automations from the session's own filename and the API credentials the "
                "rest of this delivery uses. It is dialled as the phone its number always gets "
                "here, the same on every PC. It carries no proxy and no cloud password."
            )
        path.write_text(json.dumps(rebuilt, ensure_ascii=False, indent=1), encoding="utf-8")
        return path

    def _fill_device(self, sidecar: dict, phone: str) -> bool:
        """Give a file that names no device the one its number always gets, in place.

        Only a file with **no** ``device``: one that names its own keeps every field the
        registrator wrote, since mixing another phone's into it would describe no device at
        all. ``True`` when it was filled (:func:`stable_device` says when it is not).
        """
        if str(sidecar.get("device") or "").strip():
            return False
        try:
            api_id = int(sidecar.get("api_id") or sidecar.get("app_id") or 0)
        except (TypeError, ValueError):
            api_id = 0
        profile = stable_device(phone, api_id)
        if not profile:
            return False
        sidecar.update(profile)
        sidecar[DEVICE_MARK] = True
        return True

    def _write_completed_sidecar(
        self, import_id: int, phone: str, source: Path, credentials: tuple[int, str]
    ) -> Path:
        """The registrator's own sidecar with the delivery's API credentials filled in.

        A staged copy, for the same two reasons :meth:`_write_rebuilt_sidecar` gives: the
        vault stores a *pair* and the account page reads the stored ``.json`` back, and every
        step from here to ``store_pair`` then runs on one path rather than two.

        **Both halves move together.** An ``api_hash`` only means something against the
        ``api_id`` it was issued for, so a file missing either one gets the borrowed pair
        whole — never this delivery's hash under a number's own id. Everything else the
        registrator wrote is left exactly as it is: its exit above all, which is what makes
        this better than rebuilding the file from scratch.
        """
        api_id, api_hash = credentials
        raw = json.loads(source.read_text(encoding="utf-8-sig"))
        completed = dict(raw) if isinstance(raw, dict) else {}
        completed["api_id"] = api_id
        completed["api_hash"] = api_hash
        # Both spellings, as `rebuilt_sidecar` writes them: `parse_sidecar` reads either and
        # the account page prints what it finds, so a file carrying one reads as half-written.
        completed["app_id"] = api_id
        completed["app_hash"] = api_hash
        completed[COMPLETED_MARK] = True
        completed["completed_at"] = f"{utcnow():%Y-%m-%dT%H:%M:%SZ}"
        completed["completed_note"] = (
            "The registrator wrote this file without API credentials. Saba Center Automations "
            "filled in the api_id/api_hash the rest of this delivery uses so the session could "
            "be dialled. Every other field is the registrator's own."
        )
        if self._fill_device(completed, phone):
            completed["completed_note"] += (
                " It named no device either, so it is dialled as the phone its number always "
                "gets here — the same on every PC."
            )
        staging = self._staging_dir(import_id)
        staging.mkdir(parents=True, exist_ok=True)
        path = staging / f"{phone}.json"
        path.write_text(json.dumps(completed, ensure_ascii=False, indent=1), encoding="utf-8")
        return path

    def _note_completed_sidecar(
        self, session: Session, account: Account, credentials: tuple[int, str]
    ) -> None:
        """Say on the row which part of its sidecar is ours. Same shape as
        :meth:`_note_rebuilt_sidecar`: appended, and the machine's own line replaced rather
        than stacked when the number is imported again."""
        api_id, _ = credentials
        note = (
            f"API credentials borrowed on import ({utcnow():%Y-%m-%d}): the registrator wrote "
            f"this sidecar without them, so api_id {api_id} was taken from the rest of this "
            "delivery to make the session dialable. Everything else on the file — its exit, "
            "its country, its cloud password — is the registrator's own."
        )
        kept = (account.notes or "").strip()
        if kept.startswith("API credentials borrowed on import"):
            rest = kept.split("\n", 1)
            kept = rest[1].strip() if len(rest) > 1 else ""
        account.notes = f"{note}\n{kept}".strip() if kept else note
        audit.record(
            session,
            action="account.sidecar_completed",
            actor="importer",
            entity_type="account",
            entity_id=account.phone,
            after={"api_id": api_id, "note": note},
        )
        log.info(
            "import.sidecar_completed",
            phone=f"{account.phone[:5]}…{account.phone[-3:]}",
            api_id=api_id,
        )

    def _note_rebuilt_sidecar(
        self, session: Session, account: Account, credentials: tuple[int, str]
    ) -> None:
        """Say on the row that this account's sidecar is ours, not the registrator's.

        The same shape as :meth:`_note_prior_handover` and for the same reason: appended,
        never assigned, and the machine's own line replaced rather than stacked when the
        number is imported again.
        """
        api_id, _ = credentials
        note = (
            f"Sidecar rebuilt on import ({utcnow():%Y-%m-%d}): the registrator wrote none. "
            f"Number and country read from the file name, api_id {api_id} borrowed from this "
            "delivery. No cloud password — if this account has one, it will show as 2FA once "
            "Telegram is asked."
        )
        kept = (account.notes or "").strip()
        if kept.startswith("Sidecar rebuilt on import"):
            rest = kept.split("\n", 1)
            kept = rest[1].strip() if len(rest) > 1 else ""
        account.notes = f"{note}\n{kept}".strip() if kept else note
        audit.record(
            session,
            action="account.sidecar_rebuilt",
            actor="importer",
            entity_type="account",
            entity_id=account.phone,
            after={"api_id": api_id, "note": note},
        )
        log.info(
            "import.sidecar_rebuilt",
            phone=f"{account.phone[:5]}…{account.phone[-3:]}",
            api_id=api_id,
        )

    def _the_books_name(self, session: Session, phone: str) -> bool:
        """Has a sale, an offer or a buyer's message ever named this number?

        One short question, answered by three indexes. The note about an earlier hand-over
        (:meth:`_note_prior_handover`) and the check that a buyer has the number
        (:meth:`_hold_back_if_sold`, `ledger.sold_before`) read these three tables **by
        this number** and nothing else, so for a number none of them names both find
        nothing. They were put all the same: seven questions for every pair, 15 ms of the
        85 a pair took, and for a delivery fresh from the registrator forty thousand times
        seven answers of *nothing* (**D264**). A *yes* changes nothing — the same checks
        then run as they always did, and decide.
        """
        return bool(session.scalar(_named_by_the_books(), {"phone": phone}))

    def _note_prior_handover(self, session: Session, account: Account) -> None:
        """A number the record already knows was handed over arrives with that on its note.

        Batch 8 (2026-09-06): a folder of seventeen old files, thirteen dead, and the one that
        still answered had been handed to TG GET nine days earlier and refused as spam — the
        buyer's device was still on it, and it terminated our session four minutes after we
        verified it. The import had no idea, because nothing in it looked at the record, and
        the number sat in *Sellable* as fresh stock. The record — the buyers' own messages,
        and the sales — is asked now, and what it knows goes on the row's note and into the
        audit trail. The row is still imported: whether such a number is sellable again is
        the operator's call, and the note is what lets them make it.
        """
        from ..infra.models import Buyer, BuyerMessage, Sale

        last = session.execute(
            select(BuyerMessage, Buyer)
            .join(Buyer, Buyer.id == BuyerMessage.buyer_id)
            .where(
                BuyerMessage.event_phone == account.phone,
                BuyerMessage.outgoing.is_(False),
                BuyerMessage.event_kind.in_(["received", "sold", "rejected", "blocked", "frozen"]),
            )
            .order_by(BuyerMessage.sent_at.desc())
            .limit(1)
        ).first()
        sale = session.scalar(
            select(Sale).where(Sale.account_phone == account.phone).order_by(Sale.sold_at.desc())
        )
        if last is None and sale is None:
            return
        parts: list[str] = []
        if last is not None:
            message, buyer = last
            when = f"{message.sent_at:%Y-%m-%d %H:%M}Z" if message.sent_at else "an unknown date"
            meaning = {
                "received": "took it",
                "sold": "credited it",
                "rejected": "refused it",
                "blocked": "would not verify it",
                "frozen": "refused it as frozen",
            }.get(str(message.event_kind), str(message.event_kind))
            tail = ""
            if message.event_kind == "rejected" and message.text:
                lines = [line.strip() for line in message.text.splitlines() if line.strip()]
                tail = f" ({lines[-1][:60]})" if lines else ""
            parts.append(f"{buyer.display_name} {meaning} on {when}{tail}")
        if sale is not None:
            parts.append(
                f"a sale of ${sale.price_cents / 100:.2f} is on the books from {sale.sold_at:%Y-%m-%d}"
            )
        note = "Handed over before: " + "; ".join(parts) + f". Imported again {utcnow():%Y-%m-%d}."
        # Appended, never assigned.
        #
        # `account.notes = note` threw away whatever the operator had written. The note column
        # is a place for *"hold for the Dhaka client"*, and a number that comes back after a
        # sale is exactly the kind of number somebody had already written something about —
        # so the one warning worth keeping arrived by destroying the one memo worth keeping,
        # and only the audit log held the replaced text (§198).
        #
        # Re-importing the same number twice must not stack the same sentence twice either,
        # which is what the `startswith` test is for: the newer reading replaces the older
        # machine line and leaves everything the operator typed alone.
        kept = (account.notes or "").strip()
        if kept.startswith("Handed over before:"):
            rest = kept.split("\n", 1)
            kept = rest[1].strip() if len(rest) > 1 else ""
        account.notes = f"{note}\n{kept}".strip() if kept else note
        audit.record(
            session,
            action="account.sold_before",
            actor="importer",
            entity_type="account",
            entity_id=account.phone,
            after={"note": note},
        )
        log.warning("import.sold_before", phone=f"{account.phone[:5]}…{account.phone[-3:]}")

    def _hold_back_if_sold(self, session: Session, account: Account) -> None:
        """A number a buyer already has is taken in, set aside, and not dialled (**D140**).

        The note above was all this did: the number was then dialled for verification and
        became sellable, and the preview asked only about the same buyer — so a number buyer A
        had paid for was offered to buyer B (the owner, 2026-11-18). *Has* is a sale that buyer
        has not refused, or a receipt still open (`ledger.sold_before`). The account is set
        aside with no fate and a dated line naming the buyer, and :func:`schedule_scan` leaves
        it undialled: the number is the buyer's, and a dial can end the buyer's own session.
        A person releases it by hand, as any set-aside number.
        """
        from . import inventory, ledger

        held = ledger.sold_before(session, [account.phone]).get(account.phone)
        if held is None:
            return
        reason = f"{held.words} — a number already sold is not offered again (D140)"
        line = (
            f"{utcnow():%Y-%m-%d %H:%M}Z — Import: set aside, {reason}. Release it by hand only "
            "if that buyer gave it back."
        )
        account.notes = f"{account.notes.rstrip()}\n{line}" if account.notes else line
        inventory.set_availability(
            session, account, Availability.QUARANTINED, reason=reason, actor="importer"
        )
        log.warning("import.held_back", phone=f"{account.phone[:5]}…{account.phone[-3:]}")

    def _upsert_proxy(self, session: Session, proxy: ProxyValue | None) -> int | None:
        if proxy is None:
            return None
        from . import proxies as proxy_service

        # Resolved when it can be, the placeholder kept when it cannot: keeping is not dialling,
        # and the pair is taken in either way (`proxies.storable_value`, bugs.md 2026-11-18).
        kept = proxy_service.storable_value(proxy)
        assert kept is not None
        return proxy_service.get_or_create(session, kept).id

    def _quarantine(
        self,
        session: Session,
        import_id: int,
        reason: QuarantineReason,
        source: Path,
        phone: str | None,
        *,
        note: str | None = None,
    ) -> QuarantineItem:
        """Hold one file, once. A folder is imported again as a matter of course (**B1**), and
        each time the same half pair was one more row and one more copy (``todo.md`` §52, 7).
        A row that is still open for the very same file is given to this import instead. A
        file that differs, or one somebody has dealt with, is a row of its own."""
        for item in session.scalars(
            select(QuarantineItem).where(
                QuarantineItem.reason == reason,
                QuarantineItem.filename == source.name,
                QuarantineItem.phone == phone if phone else QuarantineItem.phone.is_(None),
                QuarantineItem.resolved_at.is_(None),
            )
        ):
            copy = Path(item.stored_path)
            if not copy.is_file():
                item.stored_path = str(self.vault.quarantine(reason.value, source))
            elif not filecmp.cmp(copy, source, shallow=False):
                continue
            item.import_id, item.source_path, item.note = import_id, str(source), note
            return item
        stored = self.vault.quarantine(reason.value, source)
        item = QuarantineItem(
            import_id=import_id,
            reason=reason,
            phone=phone,
            filename=source.name,
            stored_path=str(stored),
            source_path=str(source),
            note=note,
        )
        session.add(item)
        return item

    def _this_pair_held_aside(
        self, session: Session, phone: str, auth_key: bytes
    ) -> list[QuarantineItem]:
        """The open rows of a pair that named two numbers, when it is this pair put right.

        Told by its session. One of the two numbers belongs to another account, and that
        account's own good pair closed the row of a session that was nowhere in stock (review
        of 2026-12-26). It is looked for under both numbers: the row is held under the one in
        the ``.json``, and the file's name holds the other.
        """
        held = session.scalars(
            select(QuarantineItem).where(
                QuarantineItem.reason == QuarantineReason.COLLISION,
                QuarantineItem.resolved_at.is_(None),
                or_(QuarantineItem.phone == phone, QuarantineItem.filename.contains(phone)),
            )
        ).all()

        def is_this_one(item: QuarantineItem) -> bool:
            try:
                return read_credential(Path(item.stored_path)).auth_key == auth_key
            except (SessionError, OSError):
                return False

        ours = {
            (item.phone, Path(item.filename).stem)
            for item in held
            if Path(item.filename).suffix.lower() == SESSION_EXT and is_this_one(item)
        }
        return [item for item in held if (item.phone, Path(item.filename).stem) in ours]

    def _record_item(
        self, session: Session, import_id: int, result: ImportItemResult
    ) -> ImportItemResult:
        session.add(
            ImportItem(
                import_id=import_id,
                phone=result.phone,
                outcome=result.outcome,
                detail=result.detail,
                country_iso=result.country_iso,
            )
        )
        return result


#: How each desktop is asked to show a path. The value is the argv the path is appended to.
#:
#: `explorer /select,` and `open -R` both **reveal** rather than open: given a folder they show
#: it selected in its parent, and given a file they show the file. That is what the operator
#: means either way — *show me where this lives* — and it avoids the one genuinely wrong
#: outcome, which is a file manager handing a `.session` to whatever application claims the
#: extension. Linux has no reveal verb in the freedesktop standard, so `xdg-open` gets the
#: directory: opening the folder is the closest honest equivalent.
_REVEAL: dict[str, list[str]] = {
    "win32": ["explorer", "/select,"],
    "darwin": ["open", "-R"],
}


@dataclass(frozen=True, slots=True)
class DeliveryFolder:
    path: str
    name: str
    parent: str
    modified_at: datetime
    pairs: int
    imported_as: int | None = None
    imported_at: datetime | None = None


#: How many folders the picker offers. Newest first, so the delivery that arrived today is at
#: the top; anything older than the fortieth is a folder the operator types, as before.
DELIVERY_FOLDERS = 40


def recent_deliveries(session: Session, settings: Settings | None = None) -> list[DeliveryFolder]:
    """The folders an operator can *pick* instead of typing — the deliveries' own neighbours.

    Every import on this laptop came from `…\\TG-ACC-Files\\<batch>`, typed by hand into the
    folder box each time, and a typed path is the one mistake that step still had. The roots
    searched are the parents of every folder a recorded import came from, plus the configured
    import roots; their immediate subfolders are the candidates. **Nothing here is operator
    input** — the same argument as `reveal_in_file_manager`: the paths are ones this
    application wrote, or was configured with, so the endpoint cannot be pointed anywhere.

    A folder already imported is marked, not hidden: re-running a delivery after files were
    added to it is the documented way to work (**B1**). A root that has since been unplugged
    is skipped — these deliveries arrive on removable drives.
    """
    settings = settings or get_settings()
    runs = session.execute(
        select(ImportRun.source_path, ImportRun.id, ImportRun.started_at).order_by(ImportRun.id)
    ).all()
    imported: dict[str, tuple[int, datetime]] = {}
    roots: dict[str, Path] = {}
    for source_path, run_id, started_at in runs:
        if not source_path:
            continue
        folder = Path(source_path)
        imported[_folder_key(folder)] = (int(run_id), started_at)  # ordered by id: newest wins
        roots.setdefault(_folder_key(folder.parent), folder.parent)
    for root in settings.import_allowed_roots:
        if root:
            expanded = Path(root).expanduser()
            roots.setdefault(_folder_key(expanded), expanded)

    found: dict[str, DeliveryFolder] = {}
    for root in roots.values():
        try:
            entries = [entry for entry in root.iterdir() if entry.is_dir()]
        except OSError:
            continue  # unplugged, moved, or never this machine's
        for entry in entries:
            if entry.name.lower() in _SKIP_DIRS or _is_filesystem_noise(entry.name):
                continue
            try:
                modified = datetime.fromtimestamp(entry.stat().st_mtime, tz=UTC)
                pairs = sum(1 for f in entry.iterdir() if f.suffix.lower() == SESSION_EXT)
            except OSError:
                continue
            key = _folder_key(entry)
            run = imported.get(key)
            found[key] = DeliveryFolder(
                path=str(entry),
                name=entry.name,
                parent=str(root),
                modified_at=modified,
                pairs=pairs,
                imported_as=run[0] if run else None,
                imported_at=run[1] if run else None,
            )
    ordered = sorted(found.values(), key=lambda f: f.modified_at, reverse=True)
    return ordered[:DELIVERY_FOLDERS]


def _folder_key(path: Path) -> str:
    """One spelling per folder: `D:\\x\\` and `d:/X` are the same delivery."""
    try:
        return str(path.resolve()).lower()
    except OSError:  # pragma: no cover - a path that cannot be resolved is still a key
        return str(path).lower()


def reveal_in_file_manager(path: Path) -> None:
    """Show ``path`` in this machine's file manager. Never called with operator input.

    The only caller reads a path out of `imports.source_path`, a column this application
    wrote itself when it read the folder. Nothing here takes a path from a request, and that
    is deliberate: the shape where a caller names the path would be a file-manager-as-a-service
    on a machine holding a credential vault.

    `shell=False` with an argv list, so a folder called ``& del`` is a folder called ``& del``
    and not two commands. Windows' `explorer` is the one program that wants its switch and its
    path in one argument (``/select,`` immediately followed by the path), which is why the
    separator is part of the table rather than a space.

    Fire and forget. `explorer.exe` returns 1 on success often enough that its exit code is
    worthless, and the operator's answer is the window appearing, not a status we could report.
    """
    import subprocess
    import sys

    argv = _REVEAL.get(sys.platform)
    if argv is None:  # pragma: no cover - neither CI nor this installation
        subprocess.Popen(["xdg-open", str(path if path.is_dir() else path.parent)])
        return
    command, switch = argv
    subprocess.Popen(
        [command, f"{switch}{path}"] if command == "explorer" else [command, switch, str(path)]
    )
