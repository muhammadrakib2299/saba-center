"""Site settings: the values an operator changes, kept in the database (**D101**).

Three endpoints over ``services/app_settings``, which is the only place that knows what is
changeable. This module deliberately holds no list of its own — a key that has no
:class:`~app.server.services.app_settings.Definition` cannot be read or written here, so
the kookeey pair, the seller api hash and the development passphrase are not merely
filtered out of the response, they have no route to it at all.

Reads need a signed-in person like everything else; writes need ``settings.manage``, and
turning a protection **off** — a setting flagged ``danger_off`` — additionally needs the
owner-only ``safety.override``. That is the one-way door's last lock, and it belongs to the
person who owns the installation. A setting flagged ``owner_only`` needs it for any change
at all: the backup folder is where a copy of every credential is written, and moving it is
not something a browser session with ``settings.manage`` should be able to do alone.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ...services import app_settings, device_permissions
from ...services.auth import Principal
from ..deps import (
    ApprovalRequired,
    ForbiddenError,
    db_session,
    require_permission,
    require_principal,
)
from ..schemas import SiteSettingOut, SiteSettingUpdate

router = APIRouter(tags=["settings"])


@router.get("/settings", response_model=list[SiteSettingOut])
def list_settings(
    session: Session = Depends(db_session), _: Principal = Depends(require_principal)
) -> list[SiteSettingOut]:
    """Every changeable setting, its current value, and where that value came from."""
    return [SiteSettingOut(**row) for row in app_settings.describe(session)]


def _guard_danger(principal: Principal, key: str, value: object) -> None:
    definition = app_settings.BY_KEY.get(key)
    if definition is None or not definition.danger_off:
        return
    if value is False and not principal.allows("safety.override"):
        raise ForbiddenError(
            f"Turning off {definition.label} removes a protection. Only an owner can do that."
        )


def _guard_owner(principal: Principal, key: str) -> None:
    definition = app_settings.BY_KEY.get(key)
    if definition is None or not definition.owner_only:
        return
    if not principal.allows("safety.override"):
        raise ForbiddenError(f"Only an owner can change {definition.label}.")


def _guard_person(principal: Principal, key: str, value: object) -> None:
    """A switch whose *on* starts what only a person may start is a person's to turn on.

    *Auto-sell* queues live runs — real accounts, signed out on the buyer's receipt — with
    nobody at the Sell dialog; the switch is the yes those runs stand on. A program holding
    ``settings.manage`` could otherwise give that yes to itself, which is the thing **D109**
    refuses it one run at a time. Turning it off is anybody's who may change settings.
    """
    definition = app_settings.BY_KEY.get(key)
    if definition is None or not definition.person_on:
        return
    if value is True and principal.kind == "key":
        raise ApprovalRequired(
            f"Turning on {definition.label} starts live runs by itself, so a person has to "
            "turn it on — App settings, signed in."
        )


@router.put("/settings/{key}", response_model=SiteSettingOut)
def update_setting(
    key: str,
    payload: SiteSettingUpdate,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_permission("settings.manage")),
) -> SiteSettingOut:
    """Change one setting.

    Validation, persistence and the audit row all happen in ``app_settings.set_value`` and
    in this request's transaction, so a rejected value leaves nothing behind and an accepted
    one is recorded next to the change it describes.
    """
    device_permissions.require_capability("Application Configuration Access")
    _guard_danger(principal, key, payload.value)
    _guard_owner(principal, key)
    _guard_person(principal, key, payload.value)
    return SiteSettingOut(
        **app_settings.set_value(session, key, payload.value, actor=principal.username)
    )


@router.delete("/settings/{key}", response_model=SiteSettingOut)
def reset_setting(
    key: str,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_permission("settings.manage")),
) -> SiteSettingOut:
    """Drop the override and let the default decide again."""
    _guard_owner(principal, key)
    definition = app_settings.BY_KEY.get(key)
    if (
        definition is not None
        and definition.danger_off
        and app_settings.default_for(key) is False
        and app_settings.value(key) is True
    ):
        _guard_danger(principal, key, False)
    return SiteSettingOut(**app_settings.clear(session, key, actor=principal.username))
