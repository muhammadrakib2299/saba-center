"""The kill switch (H-33; the spec's 6.7): one computer, one client, or everything.

The website revokes installations it owns (HB-14, HB-15); this is the hub's own switch, for staff
on center, for an emergency:

* **One computer, or one client's computers** -- recorded as the website's revocations are: a
  `revocations` row and the installation revoked (reason ``stopped_at_the_hub``). The door then
  refuses it from its next request; a live WebSocket hears ``device.revoked`` at its next frame
  -- sign out and wipe -- and its leases end, their accounts to review. It is for good, at the
  hub: the website's own revoke is still how its session family ends there.
* **Everything** -- the ``fleet_stopped`` flag: while it is on, the door refuses every program,
  client and team alike (503 ``STOPPED``), until staff turn it off. Nothing is revoked by it;
  leases that cannot be renewed run out to review on their own.

Every stop is said in an alert, already seen, by whom and why.
"""

from __future__ import annotations

import threading
import time
import uuid
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.hub.db import as_staff
from app.hub.leases import LeaseRefused, end_for_revoked
from app.hub.models import HubFlag, Installation

FLEET = "fleet_stopped"
#: How long the door trusts what it last read of the flag, in seconds.
FLAG_SECONDS = 3.0
_REASON_MAX = 300

_cache_lock = threading.Lock()
_cache: tuple[float, bool] | None = None


class FleetStopped(Exception):
    """The fleet's stop is on: the door answers every program 503."""


def _alert(
    db: Session,
    by: str,
    message: str,
    *,
    tenant: uuid.UUID | None = None,
    installation: str | None = None,
) -> None:
    db.execute(
        text(
            "insert into alerts (kind, tenant_id, installation_id, message, seen_at, seen_by) "
            "values ('hub.stopped', :tenant, :installation, :message, now(), :who)"
        ),
        {"tenant": tenant, "installation": installation, "message": message[:300], "who": by[:64]},
    )


def stop_installations(db: Session, installation_ids: list[str], *, by: str, reason: str) -> int:
    """Each named installation stopped for good at the hub; how many were live."""
    as_staff(db)
    stopped = 0
    for installation_id in installation_ids[:500]:
        row = db.get(Installation, installation_id)
        if row is None:
            continue
        db.execute(
            text(
                "insert into revocations (kind, subject_id, revoked_at) "
                "values ('installation', :id, now()) on conflict do nothing"
            ),
            {"id": installation_id},
        )
        if row.state == "active":
            row.state, row.revoked_at, row.revoke_reason = (
                "revoked",
                db.scalar(select(text("now()"))),
                "stopped_at_the_hub",
            )
            stopped += 1
        end_for_revoked(db, installation_id=installation_id)
        _alert(
            db,
            by,
            f"Stopped by {by}: {reason}",
            tenant=row.tenant_id,
            installation=installation_id,
        )
    db.flush()
    return stopped


def stop_tenant(db: Session, tenant: uuid.UUID, *, by: str, reason: str) -> int:
    """Every computer of one client stopped; how many were live."""
    as_staff(db)
    ids = list(
        db.scalars(select(Installation.installation_id).where(Installation.tenant_id == tenant))
    )
    if not ids:
        raise LeaseRefused(404, "NOT_FOUND", "The hub has met no computer of this client.")
    return stop_installations(db, ids, by=by, reason=reason)


def set_fleet(db: Session, on: bool, *, by: str, reason: str) -> dict[str, Any]:
    """The fleet's stop turned on or off; what it is now."""
    as_staff(db)
    flag = db.get(HubFlag, FLEET)
    now = db.scalar(select(text("now()")))
    if flag is None:
        flag = HubFlag(name=FLEET)
        db.add(flag)
    flag.is_on, flag.reason, flag.set_by, flag.set_at = on, reason[:_REASON_MAX], by[:64], now
    _alert(
        db, by, f"{'Every computer stopped' if on else 'Computers started again'} by {by}: {reason}"
    )
    db.flush()
    forget()
    return fleet(db)


def fleet(db: Session) -> dict[str, Any]:
    as_staff(db)
    flag = db.get(HubFlag, FLEET)
    if flag is None:
        return {"stopped": False, "reason": None, "set_by": None, "set_at": None}
    return {
        "stopped": bool(flag.is_on),
        "reason": flag.reason,
        "set_by": flag.set_by,
        "set_at": flag.set_at.isoformat() if flag.set_at else None,
    }


def fleet_stopped(database: Any) -> bool:
    """What the door asks before every program: the flag, read at most every few seconds."""
    global _cache
    if database is None:
        return False
    now = time.monotonic()
    with _cache_lock:
        if _cache is not None and now - _cache[0] < FLAG_SECONDS:
            return _cache[1]
    try:
        with database.session() as db:
            flag = db.scalar(select(HubFlag.is_on).where(HubFlag.name == FLEET))
            db.rollback()
    except Exception:
        return False  # the database's own refusals answer the request soon enough
    stopped = bool(flag)
    with _cache_lock:
        _cache = (now, stopped)
    return stopped


def forget() -> None:
    """The door reads the flag afresh at its next request (a test, or the staff process)."""
    global _cache
    with _cache_lock:
        _cache = None


__all__ = [
    "FLEET",
    "FleetStopped",
    "fleet",
    "fleet_stopped",
    "forget",
    "set_fleet",
    "stop_installations",
    "stop_tenant",
]
