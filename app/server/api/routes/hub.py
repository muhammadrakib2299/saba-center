"""The hub's pages on center (H-16, **D220**): *Overview*, *Installations*, *Event log*.

Read from the hub's staff process for the person signed in here, who must hold ``hub.read``.
center.sabamobela.com's alone: on a PC these routes answer that the hub's pages are the site's
(the desktop app reads nothing of the fleet, D219), and the pages are not offered there.

The changes made here are few, each needing its own permission and recorded in the audit trail
as well as at the hub: a client's limits (``hub.manage``, H-24), accounts given to a team computer
and taken back, and the review queue settled (``hub.assign``, H-30). *Revoke* stays on the
website's Admin Portal, which owns installations (HB-14); the kill switch is H-33's. Every answer
has its shape in the API document: what the hub says is checked against it on the way through.
"""

from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ...config import get_settings
from ...infra import hub_staff
from ...infra.db import session_scope
from ...services import audit
from ...services.auth import Principal
from ..deps import require_permission

router = APIRouter(prefix="/hub", tags=["hub"])


class HubStatusOut(BaseModel):
    connected: bool


class HubFleetOut(BaseModel):
    total: int
    clients: int
    team: int
    online: int
    revoked: int
    new_7d: int


class HubTypeCountOut(BaseModel):
    type: str
    count: int


class HubDayCountOut(BaseModel):
    day: str
    count: int


class HubLogSummaryOut(BaseModel):
    today: int
    last_7_days: int
    all: int
    last_at: str | None
    types_today: list[HubTypeCountOut]
    by_day: list[HubDayCountOut]


class HubCountryCountOut(BaseModel):
    country: str
    count: int


class HubStockOut(BaseModel):
    today: int
    last_7_days: int
    last_30_days: int
    available: int
    quarantined: int
    total: int
    by_country: list[HubCountryCountOut]


class HubDeliveriesSummaryOut(BaseModel):
    waiting: int
    open: int
    failed_7d: int


class HubOverviewOut(BaseModel):
    installations: HubFleetOut
    tenants: int
    events: HubLogSummaryOut
    online_within_seconds: int
    #: H-25: what clients sent and what the worker kept. None from a hub that does not say yet.
    accounts: HubStockOut | None = None
    deliveries: HubDeliveriesSummaryOut | None = None


class HubDeliveryOut(BaseModel):
    batch_id: str
    tenant_id: str
    #: The computer that sent it. None for a batch center handed over (D234): it names the
    #: key the files came by instead (`sender`).
    installation_id: str | None = None
    #: `client` (the client's own program), `center` (handed over from /upload), `team` (a
    #: team member's desktop, for the house; D235).
    source: str = "client"
    sender: str | None = None
    state: str
    note: str | None
    file_count: int
    total_bytes: int
    created_at: str | None
    committed_at: str | None
    finished_at: str | None
    accepted: int
    duplicate: int
    rejected: int
    quarantined: int
    error: str | None


class HubDeliveriesOut(BaseModel):
    total: int
    items: list[HubDeliveryOut]


class HubDeliveryFilesOut(BaseModel):
    pending: int
    received: int
    accepted: int
    duplicate: int
    rejected: int
    quarantined: int


class HubDeliveryProblemOut(BaseModel):
    position: int
    name: str
    state: str
    reason: str | None


class HubDeliveryDetailOut(HubDeliveryOut):
    files: HubDeliveryFilesOut
    problems: list[HubDeliveryProblemOut]


class HubInstallationOut(BaseModel):
    installation_id: str
    tenant_id: str | None
    kind: str
    version: str | None
    first_seen_at: str | None
    last_seen_at: str | None
    last_address: str | None
    state: str
    revoked_at: str | None
    revoke_reason: str | None
    online: bool


class HubInstallationsOut(BaseModel):
    total: int
    items: list[HubInstallationOut]


class HubEventOut(BaseModel):
    chain_seq: int
    recorded_at: str | None
    occurred_at: str | None
    tenant_id: str | None
    installation_id: str
    account_id: str
    sequence: int
    type: str
    subject: str | None
    data: dict[str, Any]


class HubEventsOut(BaseModel):
    items: list[HubEventOut]
    #: The cursor for the page before this one, or None at the log's start.
    before: int | None


class HubChainOut(BaseModel):
    ok: bool
    broken_at: int | None
    entries: int
    #: H-41: the daily anchors checked against the log, and the first day one no longer holds.
    anchors: int = 0
    anchor_broken: str | None = None


def _shaped[M: BaseModel](model: type[M], body: dict[str, Any]) -> M:
    """The hub's answer, held to the shape the API document gives it."""
    try:
        return model.model_validate(body)
    except ValidationError:
        raise hub_staff.HubUnavailable("The hub's answer could not be read.") from None


def _the_sites_only() -> None:
    if not get_settings().server_mode:
        raise hub_staff.HubNotConnected(
            "The hub's pages are center.sabamobela.com's, not the desktop app's."
        )


def _person(principal: Principal) -> str:
    """Who the hub records as asking: this copy's own id for the person, never their address."""
    return f"user:{principal.user_id}" if principal.user_id is not None else "user:session"


@router.get("/status", dependencies=[Depends(_the_sites_only)], response_model=HubStatusOut)
def hub_status(_: Principal = Depends(require_permission("hub.read"))) -> HubStatusOut:
    """Whether this site can read the hub: the pages ask first, and say so when it cannot."""
    return HubStatusOut(connected=hub_staff.connected())


@router.get("/overview", dependencies=[Depends(_the_sites_only)], response_model=HubOverviewOut)
def hub_overview(principal: Principal = Depends(require_permission("hub.read"))) -> HubOverviewOut:
    return _shaped(HubOverviewOut, hub_staff.read("overview", person=_person(principal)))


@router.get(
    "/installations", dependencies=[Depends(_the_sites_only)], response_model=HubInstallationsOut
)
def hub_installations(
    kind: str | None = Query(default=None, pattern="^(client|team)$"),
    state: str | None = Query(default=None, pattern="^(active|revoked|online)$"),
    q: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=100_000),
    principal: Principal = Depends(require_permission("hub.read")),
) -> HubInstallationsOut:
    return _shaped(
        HubInstallationsOut,
        hub_staff.read(
            "installations",
            person=_person(principal),
            params={"kind": kind, "state": state, "q": q, "limit": limit, "offset": offset},
        ),
    )


@router.get("/events", dependencies=[Depends(_the_sites_only)], response_model=HubEventsOut)
def hub_events(
    type: str | None = Query(default=None, max_length=64),
    installation: str | None = Query(default=None, max_length=64),
    tenant: str | None = Query(default=None, max_length=36),
    before: int | None = Query(default=None, ge=1),
    limit: int = Query(default=50, ge=1, le=200),
    principal: Principal = Depends(require_permission("hub.read")),
) -> HubEventsOut:
    return _shaped(
        HubEventsOut,
        hub_staff.read(
            "events",
            person=_person(principal),
            params={
                "type": type,
                "installation": installation,
                "tenant": tenant,
                "before": before,
                "limit": limit,
            },
        ),
    )


@router.get("/events/verify", dependencies=[Depends(_the_sites_only)], response_model=HubChainOut)
def hub_verify(principal: Principal = Depends(require_permission("hub.read"))) -> HubChainOut:
    return _shaped(HubChainOut, hub_staff.read("events/verify", person=_person(principal)))


@router.get("/deliveries", dependencies=[Depends(_the_sites_only)], response_model=HubDeliveriesOut)
def hub_deliveries(
    state: str | None = Query(default=None, pattern="^(open|received|processing|done|failed)$"),
    tenant: str | None = Query(default=None, max_length=36),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=100_000),
    principal: Principal = Depends(require_permission("hub.read")),
) -> HubDeliveriesOut:
    """Every client's batches, newest first (H-25)."""
    return _shaped(
        HubDeliveriesOut,
        hub_staff.read(
            "deliveries",
            person=_person(principal),
            params={"state": state, "tenant": tenant, "limit": limit, "offset": offset},
        ),
    )


@router.get(
    "/deliveries/{batch_id}",
    dependencies=[Depends(_the_sites_only)],
    response_model=HubDeliveryDetailOut,
)
def hub_delivery(
    batch_id: str, principal: Principal = Depends(require_permission("hub.read"))
) -> HubDeliveryDetailOut:
    """One batch: its files by state, and those that did not go well, with the reason."""
    if not all(ch in "0123456789abcdefABCDEF-" for ch in batch_id) or not 32 <= len(batch_id) <= 36:
        raise hub_staff.HubUnavailable("That is not a delivery's id.")
    return _shaped(
        HubDeliveryDetailOut, hub_staff.read(f"deliveries/{batch_id}", person=_person(principal))
    )


# ------------------------------------------------------------------ clients and their limits (H-24)


class HubLimitsOut(BaseModel):
    files_per_batch: int
    bytes_per_batch: int
    batches_per_day: int
    batches_per_day_per_computer: int
    open_batches_per_computer: int


class HubClientOut(BaseModel):
    tenant_id: str
    status: str
    #: `house` for the team's own tenant (D235), which holds what the desktops import: no
    #: client, and no account on the website. `client` for every other.
    kind: str = "client"
    created_at: str | None
    computers: int
    batches_30d: int
    accounts: int
    last_batch_at: str | None
    own_limits: dict[str, int]
    limits: HubLimitsOut


class HubClientsOut(BaseModel):
    total: int
    defaults: HubLimitsOut
    items: list[HubClientOut]


class HubLimitsIn(BaseModel):
    """A client's own limits; a name left out goes back to the hub's default."""

    model_config = ConfigDict(extra="forbid")

    files_per_batch: int | None = Field(default=None, ge=1, le=100_000)
    bytes_per_batch: int | None = Field(default=None, ge=1, le=8 * 1024**3)
    batches_per_day: int | None = Field(default=None, ge=1, le=10_000)
    batches_per_day_per_computer: int | None = Field(default=None, ge=1, le=10_000)
    open_batches_per_computer: int | None = Field(default=None, ge=1, le=50)


class HubLimitsSetOut(BaseModel):
    tenant_id: str
    own_limits: dict[str, int]
    limits: HubLimitsOut


class HubAlertOut(BaseModel):
    alert_id: int
    kind: str
    tenant_id: str | None
    installation_id: str | None
    message: str
    created_at: str | None
    seen_at: str | None
    seen_by: str | None


class HubAlertsOut(BaseModel):
    unseen: int
    items: list[HubAlertOut]


class HubSeenOut(BaseModel):
    alert_id: int
    seen: bool


@router.get("/clients", dependencies=[Depends(_the_sites_only)], response_model=HubClientsOut)
def hub_clients(
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=100_000),
    principal: Principal = Depends(require_permission("hub.read")),
) -> HubClientsOut:
    """Every client the hub has met, with its computers, batches, accounts and limits."""
    return _shaped(
        HubClientsOut,
        hub_staff.read(
            "tenants", person=_person(principal), params={"limit": limit, "offset": offset}
        ),
    )


@router.put(
    "/clients/{tenant}/limits",
    dependencies=[Depends(_the_sites_only)],
    response_model=HubLimitsSetOut,
)
def hub_set_limits(
    tenant: str,
    body: HubLimitsIn,
    principal: Principal = Depends(require_permission("hub.read", "hub.manage")),
) -> HubLimitsSetOut:
    """A client's own limits (H-24): changed at the hub for the person who may, and recorded."""
    if not all(ch in "0123456789abcdefABCDEF-" for ch in tenant) or not 32 <= len(tenant) <= 36:
        raise hub_staff.HubUnavailable("That is not a client's id.", http_status=404)
    limits = body.model_dump(exclude_none=True)
    answer = _shaped(
        HubLimitsSetOut,
        hub_staff.change(
            "PUT",
            f"tenants/{tenant}/limits",
            person=_person(principal),
            may=("hub.manage",),
            body={"limits": limits},
        ),
    )
    with session_scope() as session:
        audit.record(
            session,
            action="hub.limits_changed",
            actor=principal.username,
            entity_type="hub_client",
            entity_id=tenant.lower(),
            after=limits,
        )
    return answer


@router.get("/alerts", dependencies=[Depends(_the_sites_only)], response_model=HubAlertsOut)
def hub_alerts(
    unseen: bool = Query(default=True),
    limit: int = Query(default=50, ge=1, le=200),
    principal: Principal = Depends(require_permission("hub.read")),
) -> HubAlertsOut:
    """What staff should know, newest first (H-24, H-34)."""
    return _shaped(
        HubAlertsOut,
        hub_staff.read(
            "alerts",
            person=_person(principal),
            params={"unseen": "true" if unseen else "false", "limit": limit},
        ),
    )


@router.post(
    "/alerts/{alert_id}/seen", dependencies=[Depends(_the_sites_only)], response_model=HubSeenOut
)
def hub_alert_seen(
    alert_id: int, principal: Principal = Depends(require_permission("hub.read"))
) -> HubSeenOut:
    return _shaped(
        HubSeenOut,
        hub_staff.change("POST", f"alerts/{alert_id}/seen", person=_person(principal), may=()),
    )


# ------------------------------------------------------------------ accounts and leases (H-30, H-34)


class HubAccountLeaseOut(BaseModel):
    lease_id: str
    fencing: int
    installation_id: str
    expires_at: str | None


class HubAccountOut(BaseModel):
    account_id: str
    tenant_id: str
    country: str | None
    phone_tail: str
    state: str
    review_reason: str | None
    assigned_installation: str | None
    assigned_at: str | None
    assigned_by: str | None
    created_at: str | None
    batch_id: str
    lease: HubAccountLeaseOut | None


class HubAccountsOut(BaseModel):
    total: int
    by_state: dict[str, int]
    items: list[HubAccountOut]


class HubLeaseOut(BaseModel):
    lease_id: str
    account_id: str
    tenant_id: str
    installation_id: str
    member_id: str
    fencing: int
    state: str
    granted_at: str | None
    expires_at: str | None
    renewed_at: str | None
    ended_at: str | None
    end_reason: str | None
    outcome: str | None
    country: str | None
    phone_tail: str


class HubLeasesOut(BaseModel):
    live: int
    in_review: int
    items: list[HubLeaseOut]


_INSTALLATION = r"^[A-Za-z0-9_-]{1,64}$"
_ACCOUNT_ID = r"^[0-9a-fA-F-]{36}$"


class HubAssignIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_ids: list[str] = Field(min_length=1, max_length=500)
    installation_id: str = Field(pattern=_INSTALLATION)


class HubUnassignIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_ids: list[str] = Field(min_length=1, max_length=500)


class HubAssignOut(BaseModel):
    assigned: int
    skipped: int


class HubUnassignOut(BaseModel):
    unassigned: int
    skipped: int


class HubSettleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    to: str = Field(pattern="^(available|gone)$")


class HubSettleOut(BaseModel):
    account_id: str
    state: str


def _account_ids(values: list[str]) -> list[str]:
    if not all(re.fullmatch(_ACCOUNT_ID, value) for value in values):
        raise hub_staff.HubUnavailable("That is not an account's id.", http_status=422)
    return [value.lower() for value in values]


@router.get("/accounts", dependencies=[Depends(_the_sites_only)], response_model=HubAccountsOut)
def hub_accounts(
    state: str | None = Query(default=None, pattern="^[a-z]{1,16}$"),
    tenant: str | None = Query(default=None, pattern=_ACCOUNT_ID),
    installation: str | None = Query(default=None, pattern=_INSTALLATION),
    country: str | None = Query(default=None, pattern="^[A-Z]{2}$"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=1_000_000),
    principal: Principal = Depends(require_permission("hub.read")),
) -> HubAccountsOut:
    """The accounts at the hub (H-34): state, client, holder, country -- never a file or a whole
    number."""
    return _shaped(
        HubAccountsOut,
        hub_staff.read(
            "accounts",
            person=_person(principal),
            params={
                "state": state,
                "tenant": tenant,
                "installation": installation,
                "country": country,
                "limit": limit,
                "offset": offset,
            },
        ),
    )


@router.get("/leases", dependencies=[Depends(_the_sites_only)], response_model=HubLeasesOut)
def hub_leases(
    state: str = Query(default="active", pattern="^[a-z]{1,16}$"),
    installation: str | None = Query(default=None, pattern=_INSTALLATION),
    limit: int = Query(default=50, ge=1, le=200),
    principal: Principal = Depends(require_permission("hub.read")),
) -> HubLeasesOut:
    """Who holds what (H-30, H-34): the live leases by expiry, or the ended ones."""
    return _shaped(
        HubLeasesOut,
        hub_staff.read(
            "leases",
            person=_person(principal),
            params={"state": state, "installation": installation, "limit": limit},
        ),
    )


def _record(principal: Principal, action: str, entity_id: str, after: dict[str, Any]) -> None:
    with session_scope() as session:
        audit.record(
            session,
            action=action,
            actor=principal.username,
            entity_type="hub_account",
            entity_id=entity_id,
            after=after,
        )


@router.post("/assignments", dependencies=[Depends(_the_sites_only)], response_model=HubAssignOut)
def hub_assign(
    body: HubAssignIn,
    principal: Principal = Depends(require_permission("hub.read", "hub.assign")),
) -> HubAssignOut:
    """Accounts given to a team computer (H-30): those that are free; the rest are skipped."""
    ids = _account_ids(body.account_ids)
    answer = _shaped(
        HubAssignOut,
        hub_staff.change(
            "POST",
            "assignments",
            person=_person(principal),
            may=("hub.assign",),
            body={"account_ids": ids, "installation_id": body.installation_id},
        ),
    )
    _record(
        principal,
        "hub.assigned",
        body.installation_id,
        {"accounts": ids[:50], "asked": len(ids), "assigned": answer.assigned},
    )
    return answer


@router.post(
    "/assignments/release", dependencies=[Depends(_the_sites_only)], response_model=HubUnassignOut
)
def hub_unassign(
    body: HubUnassignIn,
    principal: Principal = Depends(require_permission("hub.read", "hub.assign")),
) -> HubUnassignOut:
    """Assignments taken back, except where a lease is live (H-30)."""
    ids = _account_ids(body.account_ids)
    answer = _shaped(
        HubUnassignOut,
        hub_staff.change(
            "POST",
            "assignments/release",
            person=_person(principal),
            may=("hub.assign",),
            body={"account_ids": ids},
        ),
    )
    _record(
        principal,
        "hub.unassigned",
        "many" if len(ids) > 1 else ids[0],
        {"accounts": ids[:50], "asked": len(ids), "unassigned": answer.unassigned},
    )
    return answer


@router.post(
    "/review/{account_id}", dependencies=[Depends(_the_sites_only)], response_model=HubSettleOut
)
def hub_settle_review(
    account_id: str,
    body: HubSettleIn,
    principal: Principal = Depends(require_permission("hub.read", "hub.assign")),
) -> HubSettleOut:
    """An account in review settled (H-30): back to available, or gone."""
    (account,) = _account_ids([account_id])
    answer = _shaped(
        HubSettleOut,
        hub_staff.change(
            "POST",
            f"review/{account}",
            person=_person(principal),
            may=("hub.assign",),
            body={"to": body.to},
        ),
    )
    _record(principal, "hub.review_settled", account, {"to": answer.state})
    return answer


# ------------------------------------------------------------------ the kill switch (H-33)


class HubFleetStateOut(BaseModel):
    stopped: bool
    reason: str | None
    set_by: str | None
    set_at: str | None


class HubStoppedOut(BaseModel):
    stopped: int


class HubStopInstallationsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    installation_ids: list[str] = Field(min_length=1, max_length=500)
    reason: str = Field(min_length=3, max_length=300)


class HubStopIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=3, max_length=300)


class HubFleetIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    on: bool
    reason: str = Field(min_length=3, max_length=300)


@router.get("/stop", dependencies=[Depends(_the_sites_only)], response_model=HubFleetStateOut)
def hub_stop_state(
    principal: Principal = Depends(require_permission("hub.read")),
) -> HubFleetStateOut:
    """Whether every computer is stopped at the hub, by whom, when and why."""
    return _shaped(HubFleetStateOut, hub_staff.read("stop", person=_person(principal)))


@router.post(
    "/stop/installations", dependencies=[Depends(_the_sites_only)], response_model=HubStoppedOut
)
def hub_stop_installations(
    body: HubStopInstallationsIn,
    principal: Principal = Depends(require_permission("hub.read", "hub.stop")),
) -> HubStoppedOut:
    """Named computers stopped for good at the hub (H-33)."""
    if not all(re.fullmatch(_INSTALLATION, value) for value in body.installation_ids):
        raise hub_staff.HubUnavailable("That is not a computer's id.", http_status=422)
    answer = _shaped(
        HubStoppedOut,
        hub_staff.change(
            "POST",
            "stop/installations",
            person=_person(principal),
            may=("hub.stop",),
            body={"installation_ids": body.installation_ids, "reason": body.reason},
        ),
    )
    _record(
        principal,
        "hub.stopped",
        body.installation_ids[0] if len(body.installation_ids) == 1 else "many",
        {
            "installations": body.installation_ids[:50],
            "reason": body.reason,
            "stopped": answer.stopped,
        },
    )
    return answer


@router.post(
    "/stop/clients/{tenant}", dependencies=[Depends(_the_sites_only)], response_model=HubStoppedOut
)
def hub_stop_client(
    tenant: str,
    body: HubStopIn,
    principal: Principal = Depends(require_permission("hub.read", "hub.stop")),
) -> HubStoppedOut:
    """Every computer of one client stopped for good at the hub (H-33)."""
    (client,) = _account_ids([tenant])
    answer = _shaped(
        HubStoppedOut,
        hub_staff.change(
            "POST",
            f"stop/tenant/{client}",
            person=_person(principal),
            may=("hub.stop",),
            body={"reason": body.reason},
        ),
    )
    _record(
        principal, "hub.client_stopped", client, {"reason": body.reason, "stopped": answer.stopped}
    )
    return answer


@router.put("/stop/fleet", dependencies=[Depends(_the_sites_only)], response_model=HubFleetStateOut)
def hub_stop_fleet(
    body: HubFleetIn,
    principal: Principal = Depends(require_permission("hub.read", "hub.stop")),
) -> HubFleetStateOut:
    """Every computer stopped at the hub, or started again (H-33)."""
    answer = _shaped(
        HubFleetStateOut,
        hub_staff.change(
            "PUT",
            "stop/fleet",
            person=_person(principal),
            may=("hub.stop",),
            body={"on": body.on, "reason": body.reason},
        ),
    )
    _record(
        principal,
        "hub.fleet_stopped" if body.on else "hub.fleet_started",
        "fleet",
        {"reason": body.reason},
    )
    return answer


# ------------------------------------------------------------------ the log's anchors (H-41)


class HubAnchorOut(BaseModel):
    day: str
    chain_seq: int
    chain_hash: str
    copied_at: str | None
    sent_at: str | None
    changed_hash: str | None
    changed_seq: int | None


class HubAnchorsOut(BaseModel):
    items: list[HubAnchorOut]
    off_server: bool


@router.get("/anchors", dependencies=[Depends(_the_sites_only)], response_model=HubAnchorsOut)
def hub_anchors(
    limit: int = Query(default=30, ge=1, le=120),
    _: Principal = Depends(require_permission("hub.read")),
) -> HubAnchorsOut:
    """The hub's daily anchors as this copy keeps them (H-41): copied once, a later change
    written beside the first, and whether each reached the owner's place off the server."""
    from ...services import hub_anchors as anchors

    def iso(value: Any) -> str | None:
        return value.isoformat() if value is not None else None

    with session_scope() as session:
        rows = anchors.kept(session, limit)
        items = [
            HubAnchorOut(
                day=row.day,
                chain_seq=row.chain_seq,
                chain_hash=row.chain_hash,
                copied_at=iso(row.copied_at),
                sent_at=iso(row.sent_at),
                changed_hash=row.changed_hash,
                changed_seq=row.changed_seq,
            )
            for row in rows
        ]
    return HubAnchorsOut(items=items, off_server=bool(get_settings().hub_anchor_webhook))
