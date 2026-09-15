"""What the account's two files actually say — read from the vault, on demand.

The importer maps a sidecar onto columns and keeps the file. Those are not the same thing:
a real sidecar from this stock carries **46 distinct keys** and the `accounts` row has a
home for about a third of them. The rest — a registrator's activation id, the SMS service
that produced the number, the hand-written note saying *"ResetPassword timer ends
2026-08-17 14:50. Must wait."* — survive only in the file, which nothing has ever read back.

So this reads the pair the vault holds and hands it over as it is:

* **the sidecar**, every key, with the ones the app understood marked as such, so the
  operator can see both what was used and what was ignored;
* **the session**, which is a SQLite database and therefore answerable: which datacentre
  this credential belongs to, what Telethon schema wrote it, how long the auth key is.

**No secret crosses this wire** (**I7**). `api_hash`, `app_hash`, `twoFA` and the proxy
password are replaced with their length and nothing else — the value has one door,
``POST /accounts/{phone}/reveal/{field}``, and that door writes an audit line. The auth key
is never sent in any form at all: its length is a fact about the file, its bytes are the
account.

Read-only throughout. The session is opened `immutable=1` like every other reader here, so
this can run while a verification is in flight and leaves no journal behind.
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..domain.sidecar import FINGERPRINT_KEYS
from ..infra.vault import Vault, sha256_file

#: Keys whose value is a credential. Replaced by their length, never sent.
SECRET_KEYS = frozenset({"api_hash", "app_hash", "twoFA", "twofa", "twofa_password"})

#: Sidecar keys the importer reads into a column. Everything else is carried but unused —
#: which is exactly the distinction the drawer draws, so it is stated once, here.
MAPPED_KEYS = frozenset(
    {
        "phone",
        "session_file",
        "user_id",
        "first_name",
        "last_name",
        "username",
        "api_id",
        "app_id",
        "api_hash",
        "app_hash",
        "twoFA",
        "twofa",
        "register_time",
        "status",
        "reg_country",
        "reg_outcome",
        "reg_provider",
        "proxy",
        *FINGERPRINT_KEYS,
    }
)

#: Sidecar keys that answer "what is still owed on this account?". They are pulled out of
#: the tail and shown first because each one is a thing the operator has to *wait for* or
#: *act on*, and they were written by hand for exactly that purpose.
PENDING_KEYS = (
    "twofa_state",
    "twofa_state_note",
    "twofa_protected",
    "twofa_removed",
    "twofa_note",
    "twofa_wait_until",
    "twofa_flood_until",
    "sessions_reset_due",
)


@dataclass
class SidecarView:
    present: bool = False
    path: str | None = None
    size: int | None = None
    sha256: str | None = None
    modified_at: datetime | None = None
    error: str | None = None
    keys: int = 0
    mapped: dict[str, Any] = field(default_factory=dict)
    """Keys the importer read into a column."""
    extra: dict[str, Any] = field(default_factory=dict)
    """Keys the file carries that the app has never looked at."""
    pending: dict[str, Any] = field(default_factory=dict)
    """The subset of ``extra`` that describes unfinished business — see ``PENDING_KEYS``."""


@dataclass
class SessionView:
    present: bool = False
    path: str | None = None
    size: int | None = None
    sha256: str | None = None
    modified_at: datetime | None = None
    error: str | None = None
    dc_id: int | None = None
    server_address: str | None = None
    port: int | None = None
    auth_key_bytes: int | None = None
    schema_version: int | None = None
    tables: dict[str, int] = field(default_factory=dict)
    """Row counts per table — `entities` is how much the session remembers about peers."""


@dataclass
class AccountFiles:
    phone: str
    directory: str
    sidecar: SidecarView
    session: SessionView


def _redact(value: Any) -> Any:
    """A secret becomes its own shape: present, this long, and nothing else."""
    text = "" if value is None else str(value)
    return {"__secret__": True, "length": len(text)} if text else ""


def _clean_proxy(value: Any) -> Any:
    """The exit, minus the password. Host, port and username are already on the detail
    model (`ProxyOut`); the password is the one element that is a credential."""
    if isinstance(value, (list, tuple)):
        out = list(value)
        if len(out) > 5:
            out[5] = _redact(out[5])
        return out
    if isinstance(value, dict):
        out = dict(value)
        for key in ("password", "pass"):
            if key in out:
                out[key] = _redact(out[key])
        return out
    return value


def _stat(path: Path) -> tuple[int | None, datetime | None]:
    try:
        info = path.stat()
    except OSError:  # pragma: no cover - defensive
        return None, None
    return info.st_size, datetime.fromtimestamp(info.st_mtime, tz=UTC)


def read_sidecar(path: Path) -> SidecarView:
    view = SidecarView(path=str(path))
    if not path.is_file():
        return view
    view.present = True
    view.size, view.modified_at = _stat(path)
    with contextlib.suppress(OSError):  # a file we cannot hash is still a file we can describe
        view.sha256 = sha256_file(path)

    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except UnicodeDecodeError as exc:
        # The same failure §139 fixed in the importer. A file that is not text is a fact
        # about the file, reported here rather than raised out of a drawer open.
        view.error = f"not text at all — {exc.reason} at byte {exc.start}"
        return view
    except (OSError, json.JSONDecodeError) as exc:
        view.error = str(exc)
        return view
    if not isinstance(raw, dict):
        view.error = f"sidecar is {type(raw).__name__}, expected an object"
        return view

    view.keys = len(raw)
    for key, value in raw.items():
        if key in SECRET_KEYS:
            value = _redact(value)
        elif key == "proxy":
            value = _clean_proxy(value)
        if key in MAPPED_KEYS:
            view.mapped[key] = value
        else:
            view.extra[key] = value
    # A value that says *nothing is owed* is not owed. `sessions_reset_due: 0` is on 481
    # sidecars in this vault and every one of them raised *Still owed on this account* on the
    # drawer's first tab — a warning that is always there is furniture, and the operator asked
    # why a clean number was flagged (§238). Zero, false and empty are the registrator's way of
    # writing "done" or "never"; only a value with something in it is unfinished business.
    view.pending = {
        key: view.extra[key]
        for key in PENDING_KEYS
        if key in view.extra and view.extra[key] not in (None, "", 0, False, "0", "false", "none")
    }
    return view


def read_session(path: Path) -> SessionView:
    """What the `.session` file is, without ever handing over what it holds.

    A Telethon session is a SQLite database whose one interesting row is the credential. The
    auth key is the account itself, so its **length** is reported and its bytes never leave
    this function — 256 is the number that means the file is whole (**V2**).
    """
    view = SessionView(path=str(path))
    if not path.is_file():
        return view
    view.present = True
    view.size, view.modified_at = _stat(path)
    with contextlib.suppress(OSError):  # a file we cannot hash is still a file we can describe
        view.sha256 = sha256_file(path)

    uri = f"file:{path.as_posix()}?mode=ro&immutable=1"
    try:
        con = sqlite3.connect(uri, uri=True)
    except sqlite3.Error as exc:
        view.error = f"cannot open session database: {exc}"
        return view
    try:
        con.row_factory = sqlite3.Row
        try:
            row = con.execute(
                "SELECT dc_id, server_address, port, auth_key FROM sessions LIMIT 1"
            ).fetchone()
        except sqlite3.Error as exc:
            view.error = f"not a Telethon session database: {exc}"
            return view
        if row is not None:
            view.dc_id = row["dc_id"]
            view.server_address = row["server_address"]
            view.port = row["port"]
            key = row["auth_key"]
            if isinstance(key, str):  # pragma: no cover - defensive
                key = key.encode("latin-1")
            view.auth_key_bytes = len(key) if key else 0

        try:
            version = con.execute("SELECT version FROM version LIMIT 1").fetchone()
            view.schema_version = version["version"] if version else None
        except sqlite3.Error:
            view.schema_version = None

        names = [
            name
            for (name,) in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
            )
        ]
        for name in names:
            try:
                # The table names come from `sqlite_master` in this same file, so there is
                # nothing here an operator could steer; quoted anyway, because a count over
                # an interpolated identifier should never be the reason to think about it.
                view.tables[name] = con.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0]
            except sqlite3.Error:  # pragma: no cover - defensive
                continue
    finally:
        con.close()
    return view


def read_files(phone: str) -> AccountFiles:
    """Both halves of the pair, as the vault holds them right now."""
    vault = Vault()
    return AccountFiles(
        phone=phone,
        directory=str(vault.account_dir(phone)),
        sidecar=read_sidecar(vault.sidecar_path(phone)),
        session=read_session(vault.session_path(phone)),
    )
