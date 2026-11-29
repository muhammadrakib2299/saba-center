"""Cross-computer offer marks at the hub (todo §29).

When one team computer offers or sells a number to a buyer, it reports that fact here under an
HMAC of the digits (never the full number at rest or in logs). Another team computer asks
``POST /hub/v1/offers/lookup`` before offering so it does not spend a live offer learning
*Number already exists* from the buyer.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.hub.auth.tokens import ProgramClaims
from app.hub.db import as_team
from app.hub.leases import _team
from app.hub.models import OfferMark
from app.hub.sealing import blind_index

#: Outcomes only move forward: once sold or confirmed duplicate, a retry never downgrades it.
OUTCOME_RANK: dict[str, int] = {
    "refused": 1,
    "offered": 2,
    "duplicate": 3,
    "sold": 4,
}


def _digits(phone: str) -> str:
    return "".join(ch for ch in phone if ch.isdigit())


def _parse_iso(raw: str | datetime | None) -> datetime:
    if isinstance(raw, datetime):
        return raw if raw.tzinfo is not None else raw.replace(tzinfo=UTC)
    if isinstance(raw, str) and raw.strip():
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
        except ValueError:
            pass
    return datetime.now(UTC)


def record_offers(
    db: Session,
    claims: ProgramClaims,
    offers: Sequence[dict[str, Any]],
    *,
    key: bytes,
) -> dict[str, int]:
    """Record offers made by this team computer. Idempotent; outcomes only move forward."""
    _team(claims)
    as_team(db)
    now = datetime.now(UTC)
    kept = 0
    for item in offers:
        digits = _digits(str(item.get("phone") or ""))
        if len(digits) < 6:
            continue
        outcome = str(item.get("outcome") or "").strip().lower()
        if outcome not in OUTCOME_RANK:
            continue
        try:
            buyer_peer = int(item["buyer_peer"])
        except (KeyError, TypeError, ValueError):
            continue
        if buyer_peer <= 0:
            continue
        buyer_key = str(item.get("buyer_key") or "").strip()[:64] or str(buyer_peer)
        buyer_name = str(item.get("buyer_name") or buyer_key).strip()[:128] or buyer_key
        at = _parse_iso(item.get("at"))
        idx = blind_index(digits, key)
        tail = digits[-4:]
        existing = db.get(OfferMark, (idx, buyer_peer, claims.installation_id))
        if existing is None:
            db.add(
                OfferMark(
                    number_index=idx,
                    buyer_peer=buyer_peer,
                    installation_id=claims.installation_id,
                    buyer_key=buyer_key,
                    buyer_name=buyer_name,
                    member_id=str(claims.account_id),
                    outcome=outcome,
                    phone_tail=tail,
                    first_at=at,
                    last_at=at,
                )
            )
        else:
            if OUTCOME_RANK[outcome] >= OUTCOME_RANK.get(existing.outcome, 0):
                existing.outcome = outcome
            if at > existing.last_at:
                existing.last_at = at
            if buyer_name:
                existing.buyer_name = buyer_name
            if buyer_key:
                existing.buyer_key = buyer_key
        kept += 1
    db.flush()
    return {"kept": kept, "at": int(now.timestamp())}


def lookup_offers(
    db: Session,
    claims: ProgramClaims,
    phones: Sequence[str],
    *,
    key: bytes,
) -> dict[str, Any]:
    """Return every offer mark recorded for these phones across the team."""
    _team(claims)
    as_team(db)
    pairs: list[tuple[str, str]] = []
    seen_digits: set[str] = set()
    for raw in phones:
        digits = _digits(str(raw or ""))
        if len(digits) < 6 or digits in seen_digits:
            continue
        seen_digits.add(digits)
        pairs.append((raw, blind_index(digits, key)))

    if not pairs:
        return {"items": []}

    indices = [idx for _, idx in pairs]
    rows = db.scalars(select(OfferMark).where(OfferMark.number_index.in_(indices))).all()
    by_index: dict[str, list[OfferMark]] = {}
    for row in rows:
        by_index.setdefault(row.number_index, []).append(row)

    items: list[dict[str, Any]] = []
    for raw_phone, idx in pairs:
        marks = by_index.get(idx)
        if not marks:
            continue
        items.append(
            {
                "phone": raw_phone,
                "marks": [
                    {
                        "buyer_peer": m.buyer_peer,
                        "buyer_key": m.buyer_key,
                        "buyer_name": m.buyer_name,
                        "outcome": m.outcome,
                        "at": m.last_at.astimezone(UTC).isoformat(),
                        "installation_id": m.installation_id,
                        "mine": m.installation_id == claims.installation_id,
                    }
                    for m in sorted(marks, key=lambda r: r.last_at, reverse=True)
                ],
            }
        )
    return {"items": items}


__all__ = ["OUTCOME_RANK", "lookup_offers", "record_offers"]
