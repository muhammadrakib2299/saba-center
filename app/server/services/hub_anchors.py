"""The hub's daily anchors, copied away from the hub (**H-41**, D192).

The hub's worker anchors each finished day of its event log -- the last entry's place and hash.
An anchor kept only at the hub proves little against somebody who can rewrite the hub's database
whole, so this copy of center (on the server, with the hub connected) reads them every hour and
keeps each one here, in its own database, **once**: what the hub says later for the same day is
written beside it, never over it, and the bell says the hub's log was rewritten. When the owner
has set ``TGSELL_HUB_ANCHOR_WEBHOOK`` -- a place off the server -- each anchor is also sent
there, once.
"""

from __future__ import annotations

import ipaddress
import re
from typing import Any
from urllib.parse import urlsplit

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..infra import hub_staff
from ..infra.db import utcnow
from ..infra.logging import get_logger
from ..infra.models import HubAnchor
from . import audit

log = get_logger("hub_anchors")

PERSON = "center:anchors"
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_HASH = re.compile(r"^[0-9a-f]{64}$")

_transport: httpx.BaseTransport | None = None


def use_transport_for_tests(transport: httpx.BaseTransport | None) -> None:
    global _transport
    _transport = transport


def _webhook() -> str | None:
    url = (get_settings().hub_anchor_webhook or "").strip()
    if not url:
        return None
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        return None
    try:
        if ipaddress.ip_address(parts.hostname).is_private:
            return None
    except ValueError:
        pass
    return url


def copy(session: Session) -> dict[str, Any]:
    """One turn: the hub's anchors read, the new ones kept, any changed one noted, the unsent
    ones sent. What came of it."""
    if not hub_staff.connected():
        return {"skipped": "the hub is not connected to this copy"}
    answer = hub_staff.read("anchors", person=PERSON, params={"limit": 60})
    report = {"kept": 0, "changed": 0, "sent": 0}
    for item in answer.get("items") or []:
        day, seq, digest = str(item.get("day")), item.get("chain_seq"), str(item.get("chain_hash"))
        if not _DAY.match(day) or not isinstance(seq, int) or not _HASH.match(digest):
            continue
        kept = session.get(HubAnchor, day)
        if kept is None:
            session.add(HubAnchor(day=day, chain_seq=seq, chain_hash=digest))
            report["kept"] += 1
        elif (kept.chain_seq, kept.chain_hash) != (seq, digest) and kept.changed_hash is None:
            kept.changed_seq, kept.changed_hash, kept.changed_at = seq, digest, utcnow()
            report["changed"] += 1
            audit.record(
                session,
                action="hub.anchor_changed",
                actor="hub_anchors",
                entity_type="hub_anchor",
                entity_id=day,
                before={"chain_seq": kept.chain_seq, "chain_hash": kept.chain_hash},
                after={"chain_seq": seq, "chain_hash": digest},
            )
            log.error("hub_anchors.changed", day=day)
    session.flush()
    report["sent"] = _send(session)
    return report


def _send(session: Session) -> int:
    url = _webhook()
    if url is None:
        return 0
    sent = 0
    waiting = list(
        session.scalars(
            select(HubAnchor).where(HubAnchor.sent_at.is_(None)).order_by(HubAnchor.day)
        )
    )
    for anchor in waiting[:60]:
        body = {
            "hub": "hub.sabamobela.com",
            "day": anchor.day,
            "chain_seq": anchor.chain_seq,
            "chain_hash": anchor.chain_hash,
        }
        try:
            with httpx.Client(transport=_transport, timeout=10.0, follow_redirects=False) as client:
                response = client.post(url, json=body)
        except httpx.HTTPError:
            break
        if not response.is_success:
            break
        anchor.sent_at = utcnow()
        sent += 1
    return sent


def changed(session: Session) -> list[HubAnchor]:
    return list(
        session.scalars(
            select(HubAnchor).where(HubAnchor.changed_hash.is_not(None)).order_by(HubAnchor.day)
        )
    )


def kept(session: Session, limit: int = 30) -> list[HubAnchor]:
    return list(session.scalars(select(HubAnchor).order_by(HubAnchor.day.desc()).limit(limit)))


__all__ = ["changed", "copy", "kept", "use_transport_for_tests"]
