"""This installation's copy of the vault's key (**D210**) — the PC's twin of the server's own
copy (``server_vault``, D129).

The first sign-in on a PC uses the password, and that opens the vault. After it the app keeps a
copy of the vault's key sealed to this installation (``secrets.seal_for_the_installation``: a
key derived from the device secret Windows seals in ``installation.key``), in a row of its own.
With it, a later sign-in through the browser — one the website has accepted — opens a shut vault
without the password.

**The trade**, said where it is decided (``docs/DECISIONS.md``, D210): whoever controls this
Windows user and the data folder opens the vault through a browser sign-in the website
accepted, without the password. A server keeps no such copy: there the website vouches for a
person and the server's own copy (D129) is the only way in.

**What drops it.** The copy carries a marker of the vault it was made for — a digest of the
``vault.key`` record at that moment. A password change, a reset or a restored vault changes the
record, so an older copy opens nothing and is removed when it is found. *Lock the vault* removes
it (``forget``); signing out does not, because the browser path signs in at the website each
time.
"""

from __future__ import annotations

import hashlib
import json

from sqlalchemy.orm import Session

from ..config import get_settings
from ..infra.db import utcnow
from ..infra.logging import get_logger
from ..infra.models import SettingRow
from ..infra.secrets import (
    INSTALLATION_COPY_KEY,
    SETTINGS_KEY,
    open_for_the_installation,
    seal_for_the_installation,
    secret_box,
)
from . import audit

log = get_logger("installation_vault")


def wanted() -> bool:
    """Is this a PC? (A server keeps no installation copy.)"""
    return not get_settings().server_mode


def vault_marker(session: Session) -> str | None:
    """A digest of the vault's own record, ``None`` with no vault. It changes whenever the
    record does, which is what makes a copy made before older than the vault."""
    row = session.get(SettingRow, SETTINGS_KEY)
    if row is None:
        return None
    text = json.dumps(row.value, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _is_current(value: dict, dek: bytes, marker: str | None) -> bool:
    return (
        marker is not None
        and value.get("vault_marker") == marker
        and (open_for_the_installation(value) == dek)
    )


def keep(session: Session) -> bool:
    """While the vault is open on a PC: make sure a current copy is kept.

    *Current* means it opens, under this installation's secret, to the key in memory **and**
    carries today's marker. ``True`` when one was written.
    """
    if not wanted() or not secret_box.unlocked:
        return False
    marker = vault_marker(session)
    if marker is None:
        return False
    dek = secret_box.key_to_wrap()
    row = session.get(SettingRow, INSTALLATION_COPY_KEY)
    if row is not None and _is_current(dict(row.value or {}), dek, marker):
        return False
    value = seal_for_the_installation(dek) | {
        "vault_marker": marker,
        "written_at": utcnow().isoformat(),
    }
    replaced = row is not None
    if row is None:
        session.add(SettingRow(key=INSTALLATION_COPY_KEY, value=value, updated_by="server"))
    else:
        row.value = value
        row.updated_by = "server"
    audit.record(
        session,
        action="vault.installation_copy_written",
        actor="server",
        entity_type="vault",
        entity_id="local",
        after={"replaced": replaced},
        note="a copy of the vault's key sealed to this installation (D210)",
    )
    log.info("vault.installation_copy_written", replaced=replaced)
    return True


def ready(session: Session) -> bool:
    """Is there a copy that would open the vault now: wanted, present, today's marker, and it
    opens?"""
    if not wanted():
        return False
    row = session.get(SettingRow, INSTALLATION_COPY_KEY)
    if row is None:
        return False
    value = dict(row.value or {})
    marker = vault_marker(session)
    return (
        marker is not None
        and value.get("vault_marker") == marker
        and open_for_the_installation(value) is not None
    )


def _remove(session: Session, row: SettingRow, *, reason: str) -> None:
    session.delete(row)
    session.flush()
    audit.record(
        session,
        action="vault.installation_copy_removed",
        actor="server",
        entity_type="vault",
        entity_id="local",
        after={"reason": reason},
    )
    log.info("vault.installation_copy_removed", reason=reason)


def open_for(session: Session, *, whom: str) -> bool:
    """Open a shut vault with this installation's copy, for ``whom`` — somebody the website has
    just vouched for through the browser. The caller has made sure of that; nothing here asks
    who is calling.

    ``True`` when the vault is open afterwards (it may have been already). ``False`` on a
    server, with no copy, or with one that is removed here: made for another vault
    (``stale``) or one this installation's secret does not open (``unreadable``).
    """
    if secret_box.unlocked:
        return True
    if not wanted():
        return False
    row = session.get(SettingRow, INSTALLATION_COPY_KEY)
    if row is None:
        return False
    value = dict(row.value or {})
    if value.get("vault_marker") != vault_marker(session):
        _remove(session, row, reason="stale")
        return False
    dek = open_for_the_installation(value)
    if dek is None:
        _remove(session, row, reason="unreadable")
        return False
    secret_box.unlock(dek)
    audit.record(
        session,
        action="vault.unlocked",
        actor="server",
        entity_type="vault",
        entity_id="local",
        after={"with": "installation_copy", "for": whom[:120]},
    )
    log.info("vault.opened_by_the_installation_copy", whom=whom[:120])
    from ..jobs import rearm_vault_jobs

    rearm_vault_jobs(session)
    return True


def forget(session: Session, *, reason: str) -> bool:
    """Remove the copy (*Lock the vault*). ``True`` when one was there."""
    row = session.get(SettingRow, INSTALLATION_COPY_KEY)
    if row is None:
        return False
    _remove(session, row, reason=reason)
    return True


def reset_for_tests() -> None:
    """Nothing is held in memory here — the copy is checked against the database each time —
    so there is nothing to reset; kept so the tests' fixture treats this as it does
    ``server_vault``."""
