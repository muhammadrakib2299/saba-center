"""Saba Center updates itself (the owner, 2026-11-29: "who's user are installed the saba center
exe also they get update new versions workflows").

The installed app asks the website which version is offered (`center.latest_version`) when the
vault opens and every six hours (the ``check_for_update`` job). When that version is newer than
this one and has been out for `GRACE` -- the team's time to withdraw a version that should not
have gone out, which the website then stops offering -- its installer is downloaded through this
installation's own session (`center.download_installer`), kept only if its size and SHA-256 are
the ones the website named, and noted here (`KEY`). The bell says it is ready; *Restart to
update* asks for it (`ask_to_install`), refused while a selling run is live.

The window does the installing (`desktop/update.cjs`): it reads `state` through `GET
/api/v1/system/update`, checks the file's SHA-256 again, runs it as a silent update -- the
installer keeps the data and a copy of the database (D241) -- and closes; it also installs a
ready update when the app is closed. Nothing here runs an installer.

On the copy on a server and in a start.bat install nothing is asked: only the installed app
updates itself (`applies`).
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from .. import __version__
from ..config import get_settings
from ..domain.errors import ConflictError, NotFoundError
from ..infra import center
from ..infra.db import utcnow
from ..infra.models import SettingRow, User

#: Where the update ready to install is noted, as JSON.
KEY = "update.ready"
#: How long a version is out before PCs take it: the team's time to withdraw it.
GRACE = timedelta(hours=1)
#: The folder in the data folder the installer is kept in until it is installed.
FOLDER = "updates"

_VERSION = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$")


def applies() -> bool:
    """Whether this copy updates itself: the installed app on a PC, not the copy on a server and
    not a start.bat install, whose code is its folder's."""
    settings = get_settings()
    return settings.installed_app and not settings.server_mode


def folder() -> Path:
    return get_settings().data_dir / FOLDER


def precedence(version: str) -> tuple[Any, ...] | None:
    """A version's rank by SemVer: a pre-release below its release; build metadata ignored.
    None for text that is not a version."""
    match = _VERSION.match(version.strip())
    if match is None:
        return None
    major, minor, patch, pre = match.groups()
    if pre is None:
        return (int(major), int(minor), int(patch), 1)
    parts = tuple((0, int(part), "") if part.isdigit() else (1, 0, part) for part in pre.split("."))
    return (int(major), int(minor), int(patch), 0, parts)


def newer(candidate: str, current: str = __version__) -> bool:
    ours, theirs = precedence(current), precedence(candidate)
    return ours is not None and theirs is not None and theirs > ours


def check(session: Session) -> dict[str, Any]:
    """One look at the website for a newer version, and its installer fetched when it is due.
    What it found, for the job's record."""
    if not applies():
        return {"skipped": "only the installed app updates itself"}
    token = _token(session)
    if token is None:
        return {"skipped": "nobody is signed in here with this PC's key"}
    offered = center.latest_version(token)
    version = offered.get("version")
    if not isinstance(version, str) or not newer(version):
        _forget(session)
        return {"current": __version__}
    released = _when(offered.get("released_at"))
    if released is not None and utcnow() < released + GRACE:
        return {"waiting": version, "until": (released + GRACE).isoformat()}
    kept = state(session)
    if kept is not None and kept["version"] == version:
        return {"ready": version}
    size, sha256 = int(offered.get("size_bytes") or 0), str(offered.get("checksum_sha256") or "")
    target = folder() / f"Saba-Center-Setup-{version}.exe"
    center.download_installer(token, version=version, size=size, sha256=sha256, target=target)
    _clean(keep=target)
    _write(
        session,
        {
            "version": version,
            "path": str(target),
            "sha256": sha256.lower(),
            "size": size,
            "downloaded_at": utcnow().isoformat(),
            "install": False,
        },
    )
    return {"downloaded": version}


def state(session: Session) -> dict[str, Any] | None:
    """The update ready to install, or None: what was noted, while its file is still there and
    it is still newer than this app. Once it is installed, this app is that version, and the note
    and the file are cleared."""
    row = session.get(SettingRow, KEY)
    if row is None or not row.value:
        return None
    try:
        kept = json.loads(str(row.value))
    except ValueError:
        return None
    if not isinstance(kept, dict):
        return None
    version, path = kept.get("version"), kept.get("path")
    if not isinstance(version, str) or not isinstance(path, str) or not newer(version):
        _forget(session)
        return None
    if not Path(path).is_file():
        return None
    return kept


def ask_to_install(session: Session) -> dict[str, Any]:
    """*Restart to update*: the window, which reads `state`, installs it and closes. Refused while
    a selling run is live -- a restart ends it, and a buyer may be waiting on its code."""
    from . import code_freshness

    kept = state(session)
    if kept is None:
        raise NotFoundError("No update is ready to install.")
    if code_freshness.live_runs(session):
        raise ConflictError(
            "A selling run is live. Restart to update once it has finished: a restart ends it."
        )
    kept["install"] = True
    _write(session, kept)
    return kept


def _token(session: Session) -> str | None:
    """A bound access token of somebody signed in here, refreshed if it ran out: the updater
    downloads only through this installation's own session."""
    from . import auth, center_keepalive

    for user_id in sorted(auth.signed_in_people()):
        user = session.get(User, user_id)
        if user is None or user.center_linked_at is None:
            continue
        try:
            token = center_keepalive.token_for(user)
        except Exception:
            continue
        if token and center.is_bound(token):
            return token
    return None


def _when(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo is not None else None


def _write(session: Session, kept: dict[str, Any]) -> None:
    row = session.get(SettingRow, KEY)
    value = json.dumps(kept)
    if row is None:
        session.add(SettingRow(key=KEY, value=value, updated_by="updates"))
    else:
        row.value = value
    session.flush()


def _forget(session: Session) -> None:
    row = session.get(SettingRow, KEY)
    if row is not None:
        session.delete(row)
        session.flush()
    _clean(keep=None)


def _clean(keep: Path | None) -> None:
    """Every installer and part kept here but ``keep``: an update installed, or passed by a
    newer one, is not left to fill the data folder at 144 MB a version."""
    here = folder()
    if not here.is_dir():
        return
    for file in here.iterdir():
        if file.is_file() and file != keep and file.suffix in {".exe", ".part"}:
            try:
                file.unlink()
            except OSError:
                continue
