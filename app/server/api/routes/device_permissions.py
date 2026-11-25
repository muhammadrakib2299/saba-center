"""System device capabilities: what the app may use on this PC, and what this PC has.

Called from *My account → Device access*. Until 2026-11-12 a first-run wizard called them
before anybody had signed in; the wizard is gone (**D111**) — `start.bat`'s Administrator prompt
is the consent, and nothing is withheld until somebody changes it here.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from ...services import device_permissions, setup_status, window
from ..deps import launcher_only, pc_only, require_local

# Made for the first-run wizard, which asked before sign-in and so could not say who — only
# where from. The wizard is gone (D111); these still answer this machine only, without a
# person (docs/TODO.md). On the copy on a server there is no Windows to ask, and it says so
# first, to whoever asks (V2b).
router = APIRouter(
    prefix="/system/permissions",
    tags=["device_permissions"],
    dependencies=[Depends(pc_only("Device access")), Depends(require_local)],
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


@router.get("/workstation")
def workstation() -> dict[str, Any]:
    """What this machine already has for the app, for *This PC* under Device access: the interface
    build, the Node that builds it, the browser the window opens in, TG Lab's tools (present,
    still to fetch, or downloading), the Python and the device. Read-only; nothing is fetched,
    installed or started here (``services/setup_status``)."""
    return setup_status.workstation_status()


@router.post("/reset")
def reset_permissions() -> dict[str, Any]:
    """Clear device permissions to allow re-running setup."""
    return device_permissions.reset_device_permissions()


@router.post("/verify")
def verify_permissions() -> dict[str, Any]:
    """Exercise every granted capability once and report whether each really works.

    Goes past the cheap availability shown on every GET: it reads the app's own files, opens its
    database, spawns and reaps a child process and connects a socket, then returns the full view
    with ``last_verification`` filled in — fresh, even on a machine where no grant has been saved
    yet and so nothing could be stored.
    """
    summary = device_permissions.verify_capabilities()
    view = device_permissions.get_device_permissions()
    view["last_verification"] = summary
    return view


@router.post(
    "/elevate",
    dependencies=[
        Depends(
            launcher_only(
                "Restart as Administrator",
                "the installed app runs with the rights Windows started it with",
            )
        )
    ],
)
def elevate() -> dict[str, Any]:
    """Relaunch the app as Administrator (via the Windows UAC prompt) and hand over.

    An app cannot elevate its own running process; it can only ask Windows to start a fresh,
    elevated copy, which the operator approves in the UAC dialog. When that elevated launch
    actually starts, this server steps aside (``_shutdown_later``) so the new one can take the
    port — but only then: a cancelled UAC prompt leaves this server running untouched.

    The fresh copy is ``start.bat elevated``, so the installed app, which has no ``start.bat``,
    refuses it first (D237): there it could only fail, naming a file the person never had.
    """
    result = device_permissions.relaunch_as_admin()
    if result.get("launched"):
        window._shutdown_later()
    return result
