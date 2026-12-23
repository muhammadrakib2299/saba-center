"""Cross-computer offer sharing with the hub (todo §29).

A number another team computer already offered or sold to a buyer used to be discovered only by
spending a live offer (*Number already exists*). This module closes the gap:

1. **Report:** spent live offers on this desk are posted to ``POST /hub/v1/offers`` during hub
   turns (idempotent, stamped via ``offers.hub_reported_at``).
2. **Lookup & cache:** before a selling run (and periodically for sellable stock), the desk
   asks ``POST /hub/v1/offers/lookup`` and keeps other computers' marks in ``hub_offer_marks``.
3. **Offline-safe:** if the hub is unconfigured, unsigned-in, or unreachable, lookups return
   gracefully and selling proceeds using whatever marks are already cached.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, exists, select
from sqlalchemy.orm import Session

from ..domain.states import Availability, OfferState, Verdict
from ..infra import hub_client as hub
from ..infra.db import in_parts, session_scope, utcnow
from ..infra.logging import get_logger
from ..infra.models import Account, Buyer, HubOfferMark, Offer, Sale, SettingRow

log = get_logger("hub_offers")

#: How often the background hub turn refreshes offer marks for sellable stock.
REFRESH_EVERY = timedelta(minutes=15)
#: Setting key remembering the last stock-wide lookup.
LAST_CHECKED_KEY = "hub.offers_checked_at"
#: Verdicts that never reached the buyer (not spent under B6) and must not be reported.
_NOT_SPENT_VERDICTS = (
    Verdict.COUNTRY_FULL,
    Verdict.STOPPED,
    Verdict.SKIPPED_ALREADY_TRIED,
    Verdict.REHEARSED,
)
#: Outcomes from another computer that mean this buyer already saw the number.
_BLOCKING_OUTCOMES = ("offered", "duplicate", "sold")
#: Preference order when multiple other computers touched the same (phone, buyer).
_OUTCOME_RANK = {"refused": 1, "offered": 2, "duplicate": 3, "sold": 4}


def _hub_outcome(offer: Offer, has_sale: bool) -> str:
    if has_sale or offer.verdict is Verdict.SOLD:
        return "sold"
    if offer.verdict is Verdict.DUPLICATE:
        return "duplicate"
    if offer.verdict is Verdict.REJECTED:
        return "refused"
    return "offered"


def _pending_query(limit: int | None = None):
    stmt = (
        select(Offer, Buyer)
        .join(Buyer, Buyer.id == Offer.buyer_id)
        .where(
            Offer.hub_reported_at.is_(None),
            Offer.dry_run.is_(False),
            Offer.state != OfferState.ABORTED,
            Offer.verdict.is_not(None),
            Offer.verdict.notin_(list(_NOT_SPENT_VERDICTS)),
            Buyer.peer_id.is_not(None),
        )
        .order_by(Offer.id.asc())
    )
    if limit is not None:
        stmt = stmt.limit(limit)
    return stmt


def has_pending_reports(session: Session) -> bool:
    """Whether any spent offer on this desk has not yet been reported to the hub."""
    return session.execute(_pending_query(limit=1)).first() is not None


def report_pending(session: Session, token: str, *, limit: int = 500) -> int:
    """Post unreported spent offers to the hub and stamp ``hub_reported_at``."""
    rows = session.execute(_pending_query(limit=limit)).all()
    if not rows:
        return 0
    offer_ids = [offer.id for offer, _ in rows]
    sold_offer_ids = set(session.scalars(select(Sale.offer_id).where(Sale.offer_id.in_(offer_ids))))
    payload: list[dict[str, Any]] = []
    sent_offers: list[Offer] = []
    for offer, buyer in rows:
        if buyer.peer_id is None:
            continue
        when = offer.settled_at or offer.replied_at or offer.sent_at or offer.queued_at or utcnow()
        payload.append(
            {
                "phone": offer.account_phone,
                "buyer_peer": int(buyer.peer_id),
                "buyer_key": buyer.key,
                "buyer_name": buyer.display_name,
                "outcome": _hub_outcome(offer, offer.id in sold_offer_ids),
                "at": when.astimezone(UTC).isoformat(),
            }
        )
        sent_offers.append(offer)
    if not payload:
        return 0
    hub.record_offers(token, payload)
    now = utcnow()
    for offer in sent_offers:
        offer.hub_reported_at = now
    session.flush()
    log.info("hub_offers.reported", count=len(sent_offers))
    return len(sent_offers)


def _parse_iso(raw: str | None) -> datetime:
    if raw:
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
        except ValueError:
            pass
    return utcnow()


def _upsert_marks(
    session: Session, queried_phones: Sequence[str], items: list[dict[str, Any]]
) -> int:
    """Replace cached marks for ``queried_phones`` with what the hub returned (other PCs only)."""
    now = utcnow()
    phones = sorted({p for p in queried_phones if p})
    if not phones:
        return 0
    session.execute(delete(HubOfferMark).where(HubOfferMark.phone.in_(phones)))
    stored = 0
    seen_keys: set[tuple[str, int, str]] = set()
    for item in items:
        phone = str(item.get("phone") or "")
        if not phone:
            continue
        for mark in item.get("marks") or []:
            if mark.get("mine"):
                continue
            try:
                buyer_peer = int(mark["buyer_peer"])
            except (KeyError, TypeError, ValueError):
                continue
            installation_id = str(mark.get("installation_id") or "other")[:64]
            uniq = (phone, buyer_peer, installation_id)
            if uniq in seen_keys:
                continue
            seen_keys.add(uniq)
            session.add(
                HubOfferMark(
                    phone=phone,
                    buyer_peer=buyer_peer,
                    buyer_key=str(mark.get("buyer_key") or buyer_peer)[:64],
                    buyer_name=str(mark.get("buyer_name") or mark.get("buyer_key") or buyer_peer)[
                        :128
                    ],
                    installation_id=installation_id,
                    outcome=str(mark.get("outcome") or "offered")[:16],
                    at=_parse_iso(mark.get("at")),
                    checked_at=now,
                )
            )
            stored += 1
    session.flush()
    return stored


def refresh_for_phones(
    session: Session,
    phones: Sequence[str],
    *,
    token: str | None = None,
    timeout: float = 5.0,
) -> tuple[bool, int]:
    """Query the hub for ``phones`` and update the local cache.

    Returns ``(reached, marks_stored)``. Never raises on network/auth failure — selling must keep
    working when offline or unsigned-in.
    """
    unique = sorted({p for p in phones if p})
    if not unique:
        return True, 0
    if not hub.base_url():
        return False, 0
    if token is None:
        from . import hub_mode

        token = hub_mode._token(session)
        if token is None:
            return False, 0
    stored = 0
    try:
        for start in range(0, len(unique), 1000):
            chunk = unique[start : start + 1000]
            items = hub.lookup_offers(token, chunk, timeout=timeout)
            stored += _upsert_marks(session, chunk, items)
    except (hub.HubUnreachable, hub.HubRefused) as exc:
        log.info("hub_offers.lookup_failed", error=str(exc)[:180])
        return False, stored
    return True, stored


def refresh_for_phones_standalone(
    phones: Sequence[str], *, timeout: float = 5.0
) -> tuple[bool, int]:
    """Run :func:`refresh_for_phones` outside an open session (for ``run_offers`` start)."""
    unique = sorted({p for p in phones if p})
    if not unique or not hub.base_url():
        return False, 0
    with session_scope() as session:
        from . import hub_mode

        token = hub_mode._token(session)
        if token is None:
            return False, 0
        # Commit any refreshed auth token before network I/O.
        session.commit()
    try:
        all_items: list[tuple[list[str], list[dict[str, Any]]]] = []
        for start in range(0, len(unique), 1000):
            chunk = unique[start : start + 1000]
            all_items.append((chunk, hub.lookup_offers(token, chunk, timeout=timeout)))
    except (hub.HubUnreachable, hub.HubRefused) as exc:
        log.info("hub_offers.lookup_failed", error=str(exc)[:180])
        return False, 0
    stored = 0
    with session_scope() as session:
        for chunk, items in all_items:
            stored += _upsert_marks(session, chunk, items)
    return True, stored


def refresh_stock_if_due(session: Session, token: str) -> int:
    """Every 15 minutes during hub turns, refresh offer marks for sellable/unverified stock."""
    now = utcnow()
    row = session.get(SettingRow, LAST_CHECKED_KEY)
    if row is not None and row.value:
        try:
            last = datetime.fromisoformat(row.value)
            if last.tzinfo is None:
                last = last.replace(tzinfo=UTC)
            if now - last < REFRESH_EVERY:
                return 0
        except ValueError:
            pass
    phones = list(
        session.scalars(
            select(Account.phone).where(
                Account.deleted_at.is_(None),
                Account.availability.in_([Availability.SELLABLE, Availability.UNVERIFIED]),
            )
        )
    )
    if not phones:
        return 0
    reached, stored = refresh_for_phones(session, phones, token=token, timeout=10.0)
    if reached:
        if row is None:
            session.add(SettingRow(key=LAST_CHECKED_KEY, value=now.isoformat()))
        else:
            row.value = now.isoformat()
            row.updated_at = now
        session.flush()
    return stored


def marks_for_buyer(
    session: Session, buyer_peer: int | None, phones: Sequence[str]
) -> dict[str, HubOfferMark]:
    """Strongest blocking mark from another computer for ``buyer_peer``, by phone."""
    if not buyer_peer or not phones:
        return {}
    rows = session.scalars(
        select(HubOfferMark).where(
            HubOfferMark.phone.in_(list(phones)),
            HubOfferMark.buyer_peer == buyer_peer,
            HubOfferMark.outcome.in_(list(_BLOCKING_OUTCOMES)),
        )
    ).all()
    best: dict[str, HubOfferMark] = {}
    for row in rows:
        prev = best.get(row.phone)
        if prev is None or _OUTCOME_RANK.get(row.outcome, 0) > _OUTCOME_RANK.get(prev.outcome, 0):
            best[row.phone] = row
    return best


def sold_elsewhere_for(
    session: Session, phones: Sequence[str], *, besides_peer: int | None = None
) -> dict[str, HubOfferMark]:
    """Any ``sold`` mark from another computer (D140 cross-computer)."""
    if not phones:
        return {}
    stmt = select(HubOfferMark).where(
        HubOfferMark.phone.in_(list(phones)),
        HubOfferMark.outcome == "sold",
    )
    if besides_peer is not None:
        stmt = stmt.where(HubOfferMark.buyer_peer != besides_peer)
    out: dict[str, HubOfferMark] = {}
    for row in session.scalars(stmt):
        prev = out.get(row.phone)
        if prev is None or row.at > prev.at:
            out[row.phone] = row
    return out


def other_computer_buyers(session: Session, phones: Sequence[str]) -> dict[str, set[int]]:
    """Map ``phone -> set of local buyer_ids`` another computer already offered/sold it to.

    Used by readiness (best buyer / Ready column) and Duplicate notes so buyers another computer
    already tried are skipped automatically.
    """
    if not phones:
        return {}
    # In parts: a list of every number in a large inventory is more names than the database
    # takes in one statement (`db.IN_LIST`, D264).
    marks = [
        mark
        for part in in_parts(phones)
        for mark in session.scalars(
            select(HubOfferMark).where(
                HubOfferMark.phone.in_(part),
                HubOfferMark.outcome.in_(list(_BLOCKING_OUTCOMES)),
            )
        )
    ]
    if not marks:
        return {}
    peer_to_buyer_ids: dict[int, list[int]] = {}
    for buyer_id, peer_id in session.execute(
        select(Buyer.id, Buyer.peer_id).where(Buyer.peer_id.is_not(None))
    ):
        peer_to_buyer_ids.setdefault(int(peer_id), []).append(int(buyer_id))
    out: dict[str, set[int]] = {}
    for mark in marks:
        for buyer_id in peer_to_buyer_ids.get(int(mark.buyer_peer), ()):
            out.setdefault(mark.phone, set()).add(buyer_id)
    return out


def offered_on_another_computer(phone):
    """:func:`other_computer_buyers` as a condition on a column of numbers.

    *Another computer has offered or sold this one* — for a count over a whole inventory, where
    the numbers cannot be listed in the statement (**D264**). Wider than the map by a hair: a
    mark for a buyer this computer does not know still answers yes here, and the caller then
    asks the map about that number by itself and finds nobody.
    """
    return exists().where(
        HubOfferMark.phone == phone, HubOfferMark.outcome.in_(list(_BLOCKING_OUTCOMES))
    )


__all__ = [
    "has_pending_reports",
    "marks_for_buyer",
    "other_computer_buyers",
    "refresh_for_phones",
    "refresh_for_phones_standalone",
    "refresh_stock_if_due",
    "report_pending",
    "sold_elsewhere_for",
]
