"""Signing in through Saba Center, on this PC's side (**D115**).

The gateway decides who may use Saba Center; this module keeps what that decision leaves here:

* **this PC's name for itself** — a reference made once and kept in ``settings``, the host
  name, the platform — sent with every sign-in so the member can see where they are signed in;
* **the tokens** — the refresh token sealed with the vault key on the person's row (it can be
  read only while the vault is open, which is exactly while somebody is signed in), the access
  token in memory only, gone with the process;
* **the last contact** — the moment the gateway last answered for this person. A sign-in
  without the gateway is allowed for seven days after it, on the password this PC last saw
  the gateway accept, and never for somebody who has not signed in here through it before.
"""

from __future__ import annotations

import platform
import re
import secrets as pysecrets
import socket
import sys
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from ..infra import center
from ..infra.db import utcnow
from ..infra.models import SettingRow, User
from ..infra.secrets import secret_box
from . import local_mode

#: The settings row holding this PC's reference at the gateway.
DEVICE_KEY = "center_device"

_REFERENCE = re.compile(r"^[A-Z0-9][A-Z0-9-]{6,31}$")
_KEY = re.compile(r"^[a-z][a-z0-9_]{1,31}$")

#: Access tokens, in memory only: ``user id -> (token, renew after)``.
_access: dict[int, tuple[str, datetime]] = {}


def _as_key(raw: str, fallback: str) -> str:
    value = re.sub(r"[^a-z0-9_]", "_", (raw or "").strip().lower())[:32]
    return value if _KEY.match(value) else fallback


def device(session: Session) -> center.Device:
    """This PC as the gateway is told about it. The reference is random, made once, and says
    nothing about the hardware."""
    row = session.get(SettingRow, DEVICE_KEY)
    reference = (row.value or {}).get("reference") if row is not None else None
    if not isinstance(reference, str) or not _REFERENCE.match(reference):
        reference = f"TGS-{pysecrets.token_hex(6).upper()}"
        if row is None:
            session.add(
                SettingRow(key=DEVICE_KEY, value={"reference": reference}, updated_by="operator")
            )
        else:
            row.value = {"reference": reference}
    name = " ".join((socket.gethostname() or "").split())[:120] or None
    system = {"win32": "windows", "darwin": "macos"}.get(sys.platform, sys.platform)
    return center.Device(
        reference=reference,
        name=name,
        platform=_as_key(system, "unknown"),
        architecture=_as_key(platform.machine(), "unknown"),
    )


def keep(user: User, tokens: center.Tokens, *, given_at: datetime | None = None) -> None:
    """The gateway answered: seal its refresh token, hold its access token, note the contact.
    The vault must be open. ``given_at`` is when it answered, where that was not just now: an
    access token's life runs from then."""
    user.center_refresh_enc = secret_box.encrypt(
        tokens.refresh_token, table="users", column="center_refresh", row=user.id
    )
    renew = (given_at or utcnow()) + timedelta(seconds=max(0, tokens.expires_in - 60))
    _access[user.id] = (tokens.access_token, renew)
    contacted(user)


def contacted(user: User) -> None:
    """The gateway answered *may they still?* with yes. Local mode's yes is not the gateway's: the
    seven offline days are counted from the server's own last word (**D261**)."""
    if not local_mode.active():
        user.center_contact_at = utcnow()


def refresh_token(user: User) -> str | None:
    """The sealed refresh token, opened — or ``None`` with none kept or the vault shut."""
    if user.center_refresh_enc is None or not secret_box.unlocked:
        return None
    data = secret_box.decrypt(
        user.center_refresh_enc, table="users", column="center_refresh", row=user.id
    )
    return data.decode("utf-8") if data else None


def access_token(user_id: int) -> str | None:
    """The access token, while it has some life left."""
    held = _access.get(user_id)
    if held is None or held[1] <= utcnow():
        return None
    return held[0]


def forget(user: User) -> None:
    """Signed out, or refused: nothing of the gateway's is kept for this person."""
    user.center_refresh_enc = None
    _access.pop(user.id, None)


def offline_until(user: User) -> datetime | None:
    """The end of this person's offline days, or ``None`` if they have none."""
    if user.center_linked_at is None or user.center_contact_at is None:
        return None
    return user.center_contact_at + timedelta(days=center.OFFLINE_DAYS)


def reset_for_tests() -> None:
    _access.clear()
