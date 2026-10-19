"""Site settings: the values an operator may change without editing ``.env``.

Three endpoints over ``services/app_settings``, which is the only place that knows what is
changeable. This module deliberately holds no list of its own — a key that has no
:class:`~app.server.services.app_settings.Definition` cannot be read or written here, so
the kookeey pair, the seller api hash and the development passphrase are not merely
filtered out of the response, they have no route to it at all.

Reads need a signed-in person like everything else; writes need ``settings.manage``, and
turning a protection **off** — a setting flagged ``danger_off`` — additionally needs the
owner-only ``safety.override``. That is the one-way door's last lock, and it belongs to the
person who owns the installation.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ...services import app_settings, device_permissions
from ...services.auth import Principal
from ..deps import ForbiddenError, db_session, require_permission, require_principal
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
    return SiteSettingOut(
        **app_settings.set_value(session, key, payload.value, actor=principal.username)
    )


@router.delete("/settings/{key}", response_model=SiteSettingOut)
def reset_setting(
    key: str,
    session: Session = Depends(db_session),
    principal: Principal = Depends(require_permission("settings.manage")),
) -> SiteSettingOut:
    """Drop the override and let ``.env`` decide again."""
    definition = app_settings.BY_KEY.get(key)
    if (
        definition is not None
        and definition.danger_off
        and app_settings.default_for(key) is False
        and app_settings.value(key) is True
    ):
        _guard_danger(principal, key, False)
    return SiteSettingOut(**app_settings.clear(session, key, actor=principal.username))
