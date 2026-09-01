"""Site settings: the values an operator may change without editing ``.env``.

Three endpoints over ``services/app_settings``, which is the only place that knows what is
changeable. This module deliberately holds no list of its own — a key that has no
:class:`~app.server.services.app_settings.Definition` cannot be read or written here, so
the kookeey pair, the seller api hash and the development passphrase are not merely
filtered out of the response, they have no route to it at all.

Reads need an unlocked session like everything else; writes additionally carry the CSRF
header, because ``require_operator`` enforces it on any non-GET (T5).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ...services import app_settings
from ..deps import db_session, require_operator
from ..schemas import SiteSettingOut, SiteSettingUpdate

router = APIRouter(tags=["settings"])


@router.get("/settings", response_model=list[SiteSettingOut])
def list_settings(
    session: Session = Depends(db_session), _: str = Depends(require_operator)
) -> list[SiteSettingOut]:
    """Every changeable setting, its current value, and where that value came from."""
    return [SiteSettingOut(**row) for row in app_settings.describe(session)]


@router.put("/settings/{key}", response_model=SiteSettingOut)
def update_setting(
    key: str,
    payload: SiteSettingUpdate,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> SiteSettingOut:
    """Change one setting.

    Validation, persistence and the audit row all happen in ``app_settings.set_value`` and
    in this request's transaction, so a rejected value leaves nothing behind and an accepted
    one is recorded next to the change it describes.
    """
    return SiteSettingOut(**app_settings.set_value(session, key, payload.value))


@router.delete("/settings/{key}", response_model=SiteSettingOut)
def reset_setting(
    key: str,
    session: Session = Depends(db_session),
    _: str = Depends(require_operator),
) -> SiteSettingOut:
    """Drop the override and let ``.env`` decide again."""
    return SiteSettingOut(**app_settings.clear(session, key))
