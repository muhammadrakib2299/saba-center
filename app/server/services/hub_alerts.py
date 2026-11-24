"""The hub's alerts, brought to the owner's bell (**H-40**).

The hub raises alerts -- a limit that refused a client (H-24), a computer stopped (H-33) -- and
center's *Alerts* tab lists them. Nobody watches a tab, so every five minutes this server copy,
with the hub connected, asks the hub how many are unseen and which is newest, and keeps the
answer here; the bell reads it without asking the hub itself (it is read on every poll).
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session

from ..infra import hub_staff
from ..infra.db import utcnow
from ..infra.models import SettingRow

KEY = "hub.alerts_unseen"
PERSON = "center:alerts"


def check(session: Session) -> dict[str, Any]:
    """One look at the hub's unseen alerts, kept for the bell. What it found."""
    if not hub_staff.connected():
        return {"skipped": "the hub is not connected to this copy"}
    answer = hub_staff.read("alerts", person=PERSON, params={"unseen": "true", "limit": 1})
    unseen = int(answer.get("unseen") or 0)
    items = answer.get("items") or []
    newest = items[0] if items and isinstance(items[0], dict) else {}
    kept = {
        "count": unseen,
        "newest": str(newest.get("message") or "")[:200],
        "at": str(newest.get("created_at") or ""),
        "checked_at": utcnow().isoformat(),
    }
    row = session.get(SettingRow, KEY)
    value = json.dumps(kept)
    if row is None:
        session.add(SettingRow(key=KEY, value=value, updated_by="hub_alerts"))
    else:
        row.value = value
    return {"unseen": unseen}


def last(session: Session) -> dict[str, Any] | None:
    """What the last look found, or None."""
    row = session.get(SettingRow, KEY)
    if row is None or not row.value:
        return None
    try:
        kept = json.loads(str(row.value))
    except ValueError:
        return None
    return kept if isinstance(kept, dict) else None


__all__ = ["check", "last"]
