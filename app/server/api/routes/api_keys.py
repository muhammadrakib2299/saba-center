"""API keys: the door another program on this machine comes in through (**D75**).

Three routes, and the shape of them is the whole security argument.

**Minting is a person's action.** ``require_claimed`` refuses a key here, so a key can never
mint another key — the one escalation that would turn a leaked read-only credential into a
permanent foothold. It also refuses the passphrase-only session, for the same reason the
people routes do: a credential handed to a program should have an owner's name against it.

**The secret is returned exactly once.** ``POST`` is the only response in this application
that carries one, and it is not stored — losing it means minting another. That is deliberate:
a key you can read back out of a screen is a key that leaks through a screenshot, and "can
this be recovered?" and "has this leaked?" are the same question asked twice.

**Revoking, not deleting.** The audit log names the key that acted, so the row stays and gets
a date. A revoked key is refused at the door and the attempt is logged, which is the only way
"something is still calling with the old key" is ever visible.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ...domain.errors import AppError, ValidationError
from ...infra import hub_staff
from ...services import api_keys, permissions
from ...services.auth import Principal
from ..deps import ForbiddenError, db_session, require_claimed, require_permission
from ..schemas import (
    ApiKeyCreate,
    ApiKeyMintedOut,
    ApiKeyOut,
    ApiKeyRotate,
    ApiKeyUpdate,
    KeyClientOut,
    KeyClientsOut,
    ScopeOut,
)

router = APIRouter(prefix="/api-keys", tags=["api-keys"])


def _out(row, *, hub_connected: bool | None = None) -> ApiKeyOut:
    connected = hub_staff.connected() if hub_connected is None else hub_connected
    problem = api_keys.delivery_problem(row, hub_connected=connected)
    return ApiKeyOut(
        id=row.id,
        name=row.name,
        prefix=row.prefix,
        scopes=list(row.scopes or []),
        state=api_keys.state_of(row),
        created_at=row.created_at,
        expires_at=row.expires_at,
        revoked_at=row.revoked_at,
        last_used_at=row.last_used_at,
        last_used_ip=row.last_used_ip or "",
        calls=int(row.calls or 0),
        client=row.hub_tenant_id,
        client_label=row.hub_tenant_label or "",
        needs_client=problem is not None and problem[0] == "key.no_client",
    )


def _person(principal: Principal) -> str:
    """Who the hub records as asking: this copy's own id for the person, never their address."""
    return f"user:{principal.user_id}" if principal.user_id is not None else "user:session"


def _make_known(principal: Principal, client: str | None) -> None:
    """Before a key is tied to a client (**D234**): the person may change the hub, and the hub
    knows the client -- one who never ran the program has no row there until now. Refused
    here, nothing is made: no key for a client the hub would not take files for."""
    tenant = api_keys.clean_client(client)
    if tenant is None:
        return
    if not principal.allows("hub.manage"):
        raise ForbiddenError(
            "Tying a key to a client needs the permission to manage the hub. Ask an owner."
        )
    hub_staff.change(
        "PUT",
        f"tenants/{tenant}",
        person=_person(principal),
        may=("hub.manage",),
    )


@router.get("", response_model=list[ApiKeyOut])
def list_keys(
    include_revoked: bool = False,
    session: Session = Depends(db_session),
    _: Principal = Depends(require_permission("settings.manage")),
) -> list[ApiKeyOut]:
    """Every key, newest first. No secret is here because none is stored."""
    connected = hub_staff.connected()
    return [
        _out(row, hub_connected=connected)
        for row in api_keys.listing(session, include_revoked=include_revoked)
    ]


@router.get("/clients", response_model=KeyClientsOut)
def list_clients(
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_permission("settings.manage")),
) -> KeyClientsOut:
    """The clients a key that delivers may be tied to (**D252**), for the key dialog to offer.

    Tying a key to a client meant opening the client's page on the website's Admin Portal,
    copying 36 characters off the end of its address, and pasting them here -- the step that
    was skipped, which is how a delivery key came to be refused at ``/upload`` with 618
    accounts already chosen. The hub already knows every client it has met, and the keys here
    know what the team calls them; together they are a list to pick from. Pasting an id stays
    possible for a client the hub has not met yet.

    The house (**D235**) is never offered: the hub takes no client's files there. Read for
    the person asking, who must be able to tie a key at all (``hub.manage``); without it the
    list is empty and says so. The hub not answering still leaves the clients keys name.
    """
    connected = hub_staff.connected()
    may_tie = principal.allows("hub.manage")
    if not connected or not may_tie:
        return KeyClientsOut(connected=connected, may_tie=may_tie, items=[])

    in_use = api_keys.clients_in_use(session)
    items: dict[str, KeyClientOut] = {}
    error: str | None = None
    try:
        body: dict[str, Any] = hub_staff.read(
            "tenants", person=_person(principal), params={"limit": 200, "offset": 0}
        )
        for tenant in body.get("items") or []:
            if not isinstance(tenant, dict) or tenant.get("kind", "client") != "client":
                continue
            tenant_id = str(tenant.get("tenant_id") or "").lower()
            if not tenant_id:
                continue
            known = in_use.get(tenant_id)
            items[tenant_id] = KeyClientOut(
                tenant_id=tenant_id,
                label=known.label if known else "",
                status=str(tenant.get("status") or "active"),
                accounts=int(tenant.get("accounts") or 0),
                batches_30d=int(tenant.get("batches_30d") or 0),
                last_batch_at=tenant.get("last_batch_at"),
                live_keys=known.live_keys if known else 0,
            )
    except AppError as problem:
        error = problem.message or "The hub's list of clients could not be read."
    for tenant_id, known in in_use.items():
        if tenant_id not in items:
            # Named by a key and not in the hub's list: the list could not be read, or it is
            # longer than one page. Offered either way -- the hub said yes when it was tied.
            items[tenant_id] = KeyClientOut(
                tenant_id=tenant_id,
                label=known.label,
                status="unknown",
                live_keys=known.live_keys,
            )
    ordered = sorted(
        items.values(),
        key=lambda c: (c.label == "", c.label.lower(), -(c.accounts or 0), c.tenant_id),
    )
    return KeyClientsOut(connected=True, may_tie=True, items=ordered, error=error)


@router.get("/scopes", response_model=list[ScopeOut])
def list_scopes(
    _: Principal = Depends(require_permission("settings.manage")),
) -> list[ScopeOut]:
    """What a key may be given — the same permissions a person holds, minus the owner's own.

    Its own endpoint rather than a constant in the frontend, so a permission added to
    ``services/permissions`` appears in the key dialog without a second edit, and cannot be
    offered by a stale browser bundle after it is removed.
    """
    return [
        ScopeOut(key=item.key, label=item.label, description=item.description)
        for item in permissions.PERMISSIONS
        # …and minus what no key may carry: the dialog does not offer what minting refuses.
        if not item.owner_only and item.key not in api_keys.NEVER_A_KEYS
    ]


@router.post("", response_model=ApiKeyMintedOut, status_code=201)
def create_key(
    payload: ApiKeyCreate,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_claimed),
    _: Principal = Depends(require_permission("settings.manage")),
) -> ApiKeyMintedOut:
    """Mint a key and return it **once**.

    ``require_claimed`` before the permission check is not an ordering accident: a key
    carrying ``settings.manage`` would otherwise be able to mint a key carrying anything, and
    a read-only credential that can promote itself is not a read-only credential.

    Where deliveries go on to the hub, a key that delivers is made with its client or not at
    all (**D252**): one made without was a key every upload refused, found out by whoever it
    was handed to, after they had chosen their files.
    """
    if (
        hub_staff.connected()
        and api_keys.DELIVERS in (payload.scopes or [])
        and api_keys.clean_client(payload.client) is None
    ):
        raise ValidationError(
            "A key that delivers accounts needs the client its files belong to: choose one "
            "under Whose files will it send. Untick account delivery for a key that only reads.",
            code="key.no_client",
        )
    _make_known(principal, payload.client)
    minted = api_keys.mint(
        session,
        name=payload.name,
        scopes=payload.scopes,
        expires_in_days=payload.expires_in_days,
        created_by=principal.user_id,
        actor=principal.username,
        client=payload.client,
        client_label=payload.client_label,
    )
    return ApiKeyMintedOut(
        key=_out(minted.row),
        token=minted.token,
        note=(
            "This is the only time the key is shown. Store it where the other program reads "
            "its configuration from; if it is lost, revoke this one and mint another."
        ),
    )


@router.patch("/{key_id}", response_model=ApiKeyOut)
def update_key(
    key_id: int,
    payload: ApiKeyUpdate,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_claimed),
    _: Principal = Depends(require_permission("settings.manage")),
) -> ApiKeyOut:
    """Rename a live key, take permissions off it, or bring its end closer (**D213**).

    Never more permissions and never more time: a key's secret is in somebody else's file, so
    that is a new key, handed over on purpose (``/rotate``, or ``POST``). A key with no client
    may be given one, once (**D234**)."""
    _make_known(principal, payload.client)
    return _out(
        api_keys.update(
            session,
            key_id,
            name=payload.name,
            scopes=payload.scopes,
            expires_in_days=payload.expires_in_days,
            actor=principal.username,
            client=payload.client,
            client_label=payload.client_label,
        )
    )


@router.post("/{key_id}/rotate", response_model=ApiKeyMintedOut, status_code=201)
def rotate_key(
    key_id: int,
    payload: ApiKeyRotate,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_claimed),
    _: Principal = Depends(require_permission("settings.manage")),
) -> ApiKeyMintedOut:
    """A new secret with the same name and permissions, returned **once**; the old key stops
    now or after ``grace_minutes`` (**D213**). ``require_claimed`` for the reason minting has
    it: a key must not be able to give itself a fresh secret."""
    minted = api_keys.rotate(
        session,
        key_id,
        grace_minutes=payload.grace_minutes,
        created_by=principal.user_id,
        actor=principal.username,
    )
    return ApiKeyMintedOut(
        key=_out(minted.row),
        token=minted.token,
        note=(
            "This is the only time the new key is shown. Put it where the program reads its "
            "configuration from"
            + (
                " before the old one stops."
                if payload.grace_minutes
                else "; the old key no longer works."
            )
        ),
    )


@router.post("/{key_id}/revoke", response_model=ApiKeyOut)
def revoke_key_explicit(
    key_id: int,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_claimed),
    _: Principal = Depends(require_permission("settings.manage")),
) -> ApiKeyOut:
    """Turn a key off. Immediate — the next request it makes is refused and written down."""
    return _out(api_keys.revoke(session, key_id, actor=principal.username))


@router.delete("/{key_id}")
def delete_or_revoke_key(
    key_id: int,
    purge: bool = False,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_claimed),
    _: Principal = Depends(require_permission("settings.manage")),
):
    """Turn a key off or permanently delete it.

    If purge=True, the key is permanently removed from the database — only once it is revoked
    or expired; a live key answers 409 (revoke it first).
    If purge=False, the key is revoked (marked revoked_at) so its history remains.
    """
    if purge:
        api_keys.delete_key(session, key_id, actor=principal.username)
        return {"ok": True, "id": key_id, "deleted": True}
    return _out(api_keys.revoke(session, key_id, actor=principal.username))
