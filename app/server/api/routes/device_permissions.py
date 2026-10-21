"""System device capabilities & first-run permissions endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ...services import device_permissions, window
from ..deps import require_local

# Asked before sign-in (the first-run screen), so it cannot ask who — only where from.
router = APIRouter(
    prefix="/system/permissions",
    tags=["device_permissions"],
    dependencies=[Depends(require_local)],
)


class SavePermissionsPayload(BaseModel):
    permissions: list[str] = Field(default_factory=list)
    all_access: bool = False


@router.get("")
def get_permissions() -> dict[str, Any]:
    """Retrieve granted device capabilities, real device stats, and setup status."""
    return device_permissions.get_device_permissions()


@router.post("")
def save_permissions(payload: SavePermissionsPayload) -> dict[str, Any]:
    """Save granted device permissions and complete first-run setup."""
    return device_permissions.save_device_permissions(
        permissions=payload.permissions,
        all_access=payload.all_access,
    )


@router.post("/reset")
def reset_permissions() -> dict[str, Any]:
    """Clear device permissions to allow re-running setup."""
    return device_permissions.reset_device_permissions()


@router.post("/elevate")
def elevate() -> dict[str, Any]:
    """Relaunch the app as Administrator (via the Windows UAC prompt) and hand over.

    An app cannot elevate its own running process; it can only ask Windows to start a fresh,
    elevated copy, which the operator approves in the UAC dialog. When that elevated launch
    actually starts, this server steps aside (``_shutdown_later``) so the new one can take the
    port — but only then: a cancelled UAC prompt leaves this server running untouched.
    """
    result = device_permissions.relaunch_as_admin()
    if result.get("launched"):
        window._shutdown_later()
    return result
