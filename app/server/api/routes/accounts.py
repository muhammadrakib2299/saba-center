"""Inventory endpoints.

Every filter is a named parameter — therefore indexed, therefore reviewable. There is no
generic filter DSL and no ``DELETE``: accounts are quarantined or purged by policy, never
deleted by a request.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ...domain.states import Availability
from ...services import inventory
from ...services.inventory import AccountFilter
from ...worker import enqueue
from ..deps import db_session, require_operator, stale_before
from ..schemas import (
    AccountDetail,
    AccountEventOut,
    AccountPatch,
    AccountStats,
    AccountSummary,
    BulkAction,
    Page,
    ProxyOut,
    TaskOut,
)

router = APIRouter(prefix="/accounts", tags=["inventory"])


@router.get("", response_model=Page[AccountSummary])
def list_accounts(
    availability: Annotated[list[str] | None, Query()] = None,
    liveness: Annotated[list[str] | None, Query()] = None,
    country: Annotated[list[str] | None, Query()] = None,
    q: str | None = None,
    stale: bool | None = None,
    has_2fa: bool | None = None,
    import_id: int | None = None,
    country_ambiguous: bool | None = None,
    page: int = 1,
    page_size: int = 50,
    sort: str = "-imported_at",
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> Page[AccountSummary]:
    flt = AccountFilter(
        availability=availability or (),
        liveness=liveness or (),
        country=country or (),
        q=q,
        stale=stale,
        has_2fa=has_2fa,
        import_id=import_id,
        country_ambiguous=country_ambiguous,
    )
    rows, total = inventory.list_accounts(session, flt, page=page, page_size=page_size, sort=sort)
    cutoff: datetime = stale_before()  # type: ignore[assignment]
    return Page[AccountSummary](
        items=[AccountSummary.from_account(a, stale_before=cutoff) for a in rows],
        page=page,
        page_size=page_size,
        total=total,
    )


@router.get("/stats", response_model=AccountStats)
def account_stats(
    session: Session = Depends(db_session), _: str = Depends(require_operator)
) -> AccountStats:
    return AccountStats(**inventory.stats(session))


@router.get("/{phone}", response_model=AccountDetail)
def get_account(
    phone: str,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> AccountDetail:
    account = inventory.get_account(session, phone)
    cutoff: datetime = stale_before()  # type: ignore[assignment]
    base = AccountSummary.from_account(account, stale_before=cutoff)

    proxy = None
    if account.proxy_id:
        from ...infra.models import Proxy  # local import keeps the module graph flat

        row = session.get(Proxy, account.proxy_id)
        if row is not None:
            proxy = ProxyOut(
                id=row.id,
                kind=row.kind,
                host=row.host,
                port=row.port,
                has_credentials=bool(row.username or row.password_enc),
                health=row.health,
            )

    return AccountDetail(
        **base.model_dump(),
        telegram_user_id=account.telegram_user_id,
        api_id=account.api_id,
        device_fingerprint=account.device_fingerprint or {},
        reg_outcome=account.reg_outcome,
        reg_provider=account.reg_provider,
        sidecar_country=account.sidecar_country,
        register_time=account.register_time,
        cost_cents=account.cost_cents,
        notes=account.notes,
        vault_path=account.vault_path,
        proxy=proxy,
        events=[AccountEventOut.model_validate(e) for e in account.events[:20]],
    )


@router.patch("/{phone}", response_model=AccountDetail)
def patch_account(
    phone: str,
    payload: AccountPatch,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> AccountDetail:
    account = inventory.get_account(session, phone)
    if payload.notes is not None:
        account.notes = payload.notes
    if payload.held_reason is not None:
        account.held_reason = payload.held_reason
    if payload.cost_cents is not None:
        account.cost_cents = payload.cost_cents
    session.flush()
    return get_account(phone, session=session, _="operator")


@router.post("/{phone}/verify", response_model=TaskOut, status_code=202)
def verify(
    phone: str,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> TaskOut:
    """Queue a proof-of-sign-in. Never runs inside the request — it dials Telegram."""
    account = inventory.get_account(session, phone)
    task = enqueue(
        session,
        "verify_account",
        {"phone": account.phone},
        account_id=account.id,
        idempotency_key=None,
    )
    return TaskOut.model_validate(task)


@router.post("/bulk", response_model=dict)
def bulk(
    payload: BulkAction,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> dict:
    if payload.action == "verify":
        queued = []
        for phone in payload.phones:
            account = inventory.get_account(session, phone)
            enqueue(session, "verify_account", {"phone": account.phone}, account_id=account.id)
            queued.append(phone)
        return {"action": "verify", "changed": len(queued), "skipped": []}

    target = {
        "hold": Availability.HELD,
        "release": Availability.SELLABLE,
        "quarantine": Availability.QUARANTINED,
    }[payload.action]

    changed, skipped = 0, []
    for phone in payload.phones:
        try:
            account = inventory.get_account(session, phone)
            inventory.set_availability(session, account, target, reason=payload.reason)
            changed += 1
        except Exception as exc:  # a bad row must not abort the batch
            skipped.append({"phone": phone, "reason": str(exc)})
    return {"action": payload.action, "changed": changed, "skipped": skipped}
