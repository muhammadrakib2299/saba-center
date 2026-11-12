"""What a program asked for, and a person's answer to it (review §7 item 6).

Five routes, and who may call each is the whole design:

* ``POST /approvals/live-run`` — **ask**. A key holding ``sell.run`` (or a person, who has no
  need to). Starts nothing.
* ``GET /approvals`` · ``GET /approvals/{id}`` — **look**. Anyone signed in: the panel reads
  the list, and the program that asked reads its own to learn what became of it.
* ``POST /approvals/{id}/approve`` · ``/refuse`` — **answer**. A signed-in person holding
  ``sell.run``, and never a key (``require_claimed``): a program that could answer its own
  ask would have asked nobody.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ...domain.phones import mask
from ...infra.models import Approval
from ...services import approvals
from ...services.auth import Principal
from ..deps import (
    db_session,
    require_claimed,
    require_operator,
    require_permission,
    require_principal,
)
from ..schemas import ApprovalOut, ApprovalRefuse, LiveRunAsk

router = APIRouter(prefix="/approvals", tags=["approvals"])


def _out(row: Approval) -> ApprovalOut:
    payload = row.payload or {}
    phones = [str(phone) for phone in payload.get("phones") or []]
    return ApprovalOut(
        id=row.id,
        action=row.action,
        state=row.state,
        requested_by=row.requested_by,
        summary=row.summary,
        buyer=str(payload.get("buyer") or ""),
        buyer_name=str(payload.get("buyer_name") or payload.get("buyer") or ""),
        count=len(phones),
        # Masked: this answer is shown on the bell's own screen and returned to the program
        # that asked, which already knows the numbers it named.
        phones_masked=[mask(phone) for phone in phones],
        sign_out_at_end=bool(payload.get("sign_out_at_end")),
        created_at=row.created_at,
        expires_at=row.expires_at,
        decided_by=row.decided_by,
        decided_at=row.decided_at,
        note=row.note,
        task_id=(row.result or {}).get("task_id"),
    )


@router.post(
    "/live-run",
    response_model=ApprovalOut,
    status_code=201,
    dependencies=[Depends(require_permission("sell.run"))],
)
def ask_for_live_run(
    payload: LiveRunAsk,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_principal),
) -> ApprovalOut:
    """Ask a person to start a live run. Nothing is started.

    The answer names the request; ``GET /approvals/{id}`` says what became of it —
    ``pending``, then ``approved`` (with the run's ``task_id``), ``refused``, ``failed`` (a
    person said yes and the stock had changed) or ``expired`` (nobody answered in half an
    hour). Asking again for the same numbers while one is waiting returns the one waiting.
    """
    row = approvals.ask_for_live_run(
        session,
        requested_by=principal.username,
        buyer_key=payload.buyer,
        phones=payload.phones,
        limit=payload.limit,
        seller_phone=payload.seller_phone,
        retry_tried=payload.retry_tried,
        sign_out_at_end=payload.sign_out_at_end,
        note=payload.note,
    )
    return _out(row)


@router.get("", response_model=list[ApprovalOut])
def list_requests(
    limit: int = Query(50, ge=1, le=200),
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> list[ApprovalOut]:
    """What is waiting for a person, then what was last decided."""
    return [_out(row) for row in approvals.recent(session, limit)]


@router.get("/{approval_id}", response_model=ApprovalOut)
def get_request(
    approval_id: int,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> ApprovalOut:
    """One request, and what became of it. What the program that asked polls."""
    return _out(approvals.get(session, approval_id))


@router.post(
    "/{approval_id}/approve",
    response_model=ApprovalOut,
    dependencies=[Depends(require_permission("sell.run"))],
)
def approve_request(
    approval_id: int,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_claimed),
) -> ApprovalOut:
    """Say yes: the run that was asked for is queued, as this person's.

    Answers 200 with ``state: approved`` and the run's ``task_id`` — or ``state: failed``
    with the reason in ``note`` when the stock changed since it was asked, another run is
    queued over the same numbers, or live runs were switched off for the buyer meanwhile.
    """
    return _out(approvals.approve(session, approval_id, person=principal.username))


@router.post(
    "/{approval_id}/refuse",
    response_model=ApprovalOut,
    dependencies=[Depends(require_permission("sell.run"))],
)
def refuse_request(
    approval_id: int,
    payload: ApprovalRefuse,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_claimed),
) -> ApprovalOut:
    """Say no, and — if it helps whoever reads the program's log — why."""
    return _out(
        approvals.refuse(session, approval_id, person=principal.username, reason=payload.reason)
    )
