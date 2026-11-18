"""The server's own copy of the vault's key, and the one thing it is for (**D129**).

The vault shuts with the last session, on a server as on a PC, and in the ordinary way only a
person's own password opens it again (**D112**). On a server that leaves the next person — one
with no copy of their own yet, or one who comes from the website with no password at all
(**D128**) — in front of a vault step they cannot pass.

``TGSELL_SERVER_OPENS_VAULT`` (server mode only, off unless set) gives the server a copy of its
own: the vault's key, wrapped under a key derived from the server's pepper and nothing in the
data folder (``secrets.seal_for_the_server``), in a row of its own. With it, a shut vault is
opened for **a person the sign-in server has just vouched for and this installation lets in**
— never for anybody else — and that is written down as the server's doing, for them.

**The trade**, said where it is decided (``docs/DECISIONS.md``, D129): whoever holds both the
data folder and the server's environment file opens the vault without anybody's password.
Hence off unless set; refused on a PC by the settings; and a copy found while it is off is
removed when the app starts, so turning it off takes back what it gave.
"""

from __future__ import annotations

import hashlib

from sqlalchemy.orm import Session

from ..config import get_settings
from ..infra.db import utcnow
from ..infra.logging import get_logger
from ..infra.models import SettingRow
from ..infra.secrets import (
    SERVER_COPY_KEY,
    open_for_the_server,
    seal_for_the_server,
    secret_box,
)
from . import audit

log = get_logger("server_vault")

#: The copy last found to open to the key in memory: its ciphertext and the key's digest. One
#: Argon2id run settles it, and the answer holds until either changes — so the check is made
#: once per process, not at every sign-in.
_known_current: tuple[str, str] | None = None


def wanted() -> bool:
    """Is this the copy on a server, told to open its own vault? (Never on a PC: the settings
    refuse the switch there.)"""
    settings = get_settings()
    return settings.server_mode and settings.server_opens_vault


def _digest(dek: bytes) -> str:
    return hashlib.sha256(dek).hexdigest()


def _remember(value: dict, dek: bytes) -> None:
    global _known_current
    _known_current = (str(value.get("ciphertext") or ""), _digest(dek))


def _is_current(value: dict, dek: bytes) -> bool:
    if _known_current == (str(value.get("ciphertext") or ""), _digest(dek)):
        return True
    if open_for_the_server(value) == dek:
        _remember(value, dek)
        return True
    return False


def keep(session: Session) -> bool:
    """While the vault is open and the switch is on: make sure a current copy is kept.

    *Current* means it opens, under this server's pepper today, to the key in memory. A copy
    made under another pepper — the data folder moved, the pepper changed — or around another
    key is replaced. ``True`` when one was written.
    """
    if not wanted() or not secret_box.unlocked:
        return False
    dek = secret_box.key_to_wrap()
    row = session.get(SettingRow, SERVER_COPY_KEY)
    if row is not None and _is_current(dict(row.value or {}), dek):
        return False
    value = seal_for_the_server(dek) | {"written_at": utcnow().isoformat()}
    replaced = row is not None
    if row is None:
        session.add(SettingRow(key=SERVER_COPY_KEY, value=value, updated_by="server"))
    else:
        row.value = value
        row.updated_by = "server"
    _remember(value, dek)
    audit.record(
        session,
        action="vault.server_copy_written",
        actor="server",
        entity_type="vault",
        entity_id="local",
        after={"replaced": replaced},
        note="a copy of the vault's key under this server's own pepper (D129)",
    )
    log.info("vault.server_copy_written", replaced=replaced)
    return True


def open_for(session: Session, *, whom: str) -> bool:
    """Open a shut vault with the server's copy, for ``whom`` — somebody the sign-in server
    has just vouched for and this installation lets in. The caller has made sure of both;
    nothing here asks who is calling.

    ``True`` when the vault is open afterwards (it may have been already). ``False`` with the
    switch off, no copy, or a copy that does not open under this server's pepper.
    """
    if secret_box.unlocked:
        return True
    if not wanted():
        return False
    row = session.get(SettingRow, SERVER_COPY_KEY)
    if row is None:
        return False
    value = dict(row.value or {})
    dek = open_for_the_server(value)
    if dek is None:
        # Another pepper, or a copy that was damaged: it opens nothing, and the next ordinary
        # opening of the vault writes a current one.
        log.warning("vault.server_copy_does_not_open")
        return False
    secret_box.unlock(dek)
    _remember(value, dek)
    audit.record(
        session,
        action="vault.unlocked",
        actor="server",
        entity_type="vault",
        entity_id="local",
        after={"with": "server_copy", "for": whom[:120]},
    )
    log.info("vault.opened_by_the_server", whom=whom[:120])
    from ..jobs import rearm_vault_jobs

    rearm_vault_jobs(session)
    return True


def forget_unless_wanted(session: Session) -> bool:
    """At start: with the switch off, a copy left from when it was on is removed. ``True``
    when one was."""
    if wanted():
        return False
    row = session.get(SettingRow, SERVER_COPY_KEY)
    if row is None:
        return False
    session.delete(row)
    audit.record(
        session,
        action="vault.server_copy_removed",
        actor="server",
        entity_type="vault",
        entity_id="local",
        note="TGSELL_SERVER_OPENS_VAULT is off, so the server keeps no copy of the vault's key",
    )
    return True


def reset_for_tests() -> None:
    global _known_current
    _known_current = None
