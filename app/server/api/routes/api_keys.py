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

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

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
    ScopeOut,
)

router = APIRouter(prefix="/api-keys", tags=["api-keys"])


def _out(row) -> ApiKeyOut:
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
    )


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
        person=f"user:{principal.user_id}" if principal.user_id is not None else "user:session",
        may=("hub.manage",),
    )


@router.get("", response_model=list[ApiKeyOut])
def list_keys(
    include_revoked: bool = False,
    session: Session = Depends(db_session),
    _: Principal = Depends(require_permission("settings.manage")),
) -> list[ApiKeyOut]:
    """Every key, newest first. No secret is here because none is stored."""
    return [_out(row) for row in api_keys.listing(session, include_revoked=include_revoked)]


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
    """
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
