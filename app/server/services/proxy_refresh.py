"""Refresh account→proxy associations from the source sidecars.

The database is the state authority; the source folder is where renewed credentials
arrive. This compares the two without copying files or creating accounts, and repairs
only the proxy association.

Safe by design: a dry-run prints the plan first; ``apply`` never touches accounts,
sessions, history or availability — it only sets ``Account.proxy_id`` to the row whose
identity (protocol + endpoint + username + credential fingerprint) exactly matches the
source sidecar, creating that row if it does not exist yet.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..domain.sidecar import Sidecar, parse_sidecar
from ..infra.models import Account, Proxy
from . import audit
from . import proxies as proxy_service
from .importing import scan

UNCHANGED = "unchanged"
ATTACH = "attach"  # the account has no stored proxy; attach the source's
REASSOCIATE = "reassociate"  # the stored proxy differs; create/attach the correct one
NO_PROXY = "no_proxy"  # the source sidecar carries no proxy
UNMATCHED = "unmatched"  # source account not in inventory
UNREADABLE = "unreadable"  # sidecar exists but cannot be parsed


@dataclass(frozen=True, slots=True)
class RefreshItem:
    phone: str
    phone_masked: str
    action: str
    current_fingerprint: str | None
    source_fingerprint: str | None
    detail: str

    @property
    def changes_something(self) -> bool:
        return self.action in (ATTACH, REASSOCIATE)


def _read_sidecar(path: Path | None, fallback_phone: str) -> tuple[Sidecar | None, str]:
    if path is None:
        return None, "no sidecar file"
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
        return parse_sidecar(raw, fallback_phone=fallback_phone), ""
    except (OSError, ValueError, TypeError) as exc:
        return None, f"sidecar could not be read: {type(exc).__name__}"


def _short(fingerprint: str | None) -> str:
    return fingerprint[:10] + "…" if fingerprint else "—"


def plan(session: Session, source: Path) -> list[RefreshItem]:
    """Compare every inventory account with its source sidecar, without writing."""
    from ..domain import phones

    candidates, _warnings = scan(source)
    items: list[RefreshItem] = []
    for cand in candidates:
        phone = cand.phone
        account = session.scalar(
            select(Account).where(Account.phone == phone, Account.deleted_at.is_(None))
        )
        masked = phones.mask(phone)
        sidecar, error = _read_sidecar(cand.sidecar, phone)
        if error:
            items.append(RefreshItem(phone, masked, UNREADABLE, None, None, error))
            continue
        if account is None:
            items.append(RefreshItem(phone, masked, UNMATCHED, None, None, "not in inventory"))
            continue

        # What the importer would keep for this sidecar (`proxies.storable_value`): a
        # placeholder nothing here can fill in is compared as it stands, never dialled.
        resolved = proxy_service.storable_value(sidecar.proxy if sidecar else None)
        source_fingerprint = resolved.fingerprint if resolved else None

        current_proxy = session.get(Proxy, account.proxy_id) if account.proxy_id else None
        current_fingerprint = current_proxy.credential_fingerprint if current_proxy else None

        if resolved is None:
            if current_proxy is None:
                action, detail = UNCHANGED, "no proxy in either place"
            else:
                action, detail = UNCHANGED, "source has no proxy; stored association left alone"
        elif current_proxy is None:
            action, detail = ATTACH, "account has no stored proxy"
        elif current_fingerprint == source_fingerprint:
            action, detail = UNCHANGED, "stored proxy already matches the source"
        else:
            action = REASSOCIATE
            detail = (
                f"stored fingerprint {_short(current_fingerprint)} differs from "
                f"source {_short(source_fingerprint)}"
            )

        items.append(
            RefreshItem(phone, masked, action, current_fingerprint, source_fingerprint, detail)
        )
    return items


def apply(session: Session, source: Path, items: list[RefreshItem] | None = None) -> int:
    """Execute a plan: attach/reassociate each account to the proxy its sidecar names.

    Returns how many accounts changed. History is preserved (availability, verification,
    events are untouched); only the proxy association moves, and only to a row with the
    exact source identity.
    """
    items = items if items is not None else plan(session, source)
    changed = 0
    for item in items:
        if not item.changes_something:
            continue
        account = session.scalar(
            select(Account).where(Account.phone == item.phone, Account.deleted_at.is_(None))
        )
        if account is None:
            continue
        candidates, _warnings = scan(source)
        # The first for a number, as the import takes it: a whole pair before a lone copy.
        cand = next((c for c in candidates if c.phone == item.phone), None)
        if cand is None:
            continue
        sidecar, error = _read_sidecar(cand.sidecar, item.phone)
        if error or sidecar is None:
            continue
        resolved = proxy_service.storable_value(sidecar.proxy)
        if resolved is None:
            continue
        row = proxy_service.get_or_create(session, resolved)
        if account.proxy_id == row.id:
            continue
        previous = account.proxy_id
        account.proxy_id = row.id
        audit.record(
            session,
            action="account.proxy_reassociated",
            actor="proxy-refresh",
            entity_type="account",
            entity_id=account.phone,
            before={"proxy_id": previous},
            after={"proxy_id": row.id, "fingerprint": resolved.fingerprint[:10] + "…"},
        )
        changed += 1
    return changed
