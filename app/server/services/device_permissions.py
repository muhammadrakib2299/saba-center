"""Device permissions: the capabilities this app actually exercises, their real state, and a gate.

Earlier this was a 40-item wish list that read like a RAT's permission sheet — camera, microphone,
host keyboard/mouse control, screen capture, registry writes, security-settings changes — none of
which this app (a Telegram-account inventory tool) touches, and which granting did **nothing**: the
ticks were stored in a JSON and enforced nowhere.

This version is honest:

* **Trimmed** to the capabilities the app genuinely uses — process listing/control for TG Lab,
  subprocess launches, a registry *read* to find Chromium, the files/DB/logs it owns, the network
  it dials, the firewall port `start.bat` opens, and the confirmations it already requires. The
  camera/mic/host-input/security-change items are gone; the app never did them.
* **Detected**, not asserted. Each capability carries its *real* state on this machine
  (`available`), computed from the OS — admin in effect or not, network up or down, Windows or
  not, the tools present or not — so a granted item that cannot actually work says so.
* **Enforced**. :func:`require_capability` is called at the real action sites (``softwares``,
  ``tglab_prepare``); deny a capability and the feature it gates refuses.

An app cannot grant itself OS access, so nothing here elevates, acquires, or changes a system
setting — it reports what Windows already allows this process and gates what the app itself does.
"""

from __future__ import annotations

import getpass
import json
import platform
import socket
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..config import REPO_ROOT, get_settings
from ..domain.errors import AppError
from ..infra.logging import get_logger

log = get_logger("device_permissions")


class CapabilityDenied(AppError):
    """A capability the operator did not grant was required by an action."""

    code = "permission.capability_denied"
    http_status = 403
    title = "That capability is not granted"


class ElevationRequired(AppError):
    """A granted capability needs real Administrator rights the app does not currently hold.

    Distinct from :class:`CapabilityDenied`: the operator *did* grant it, but the process runs as
    a standard user, so Windows will not let the app do it until it is relaunched elevated. The UI
    turns this into a "Restart as Administrator" prompt the operator accepts (a normal UAC dialog).
    """

    code = "permission.elevation_required"
    http_status = 403
    title = "Administrator rights are needed"


# --- detection ------------------------------------------------------------------------------
# Each probe answers: can this process actually do this on this machine, right now? Read-only;
# no probe acquires or changes anything. `detail` is the one line the UI shows.


def _is_admin() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _probe_always() -> tuple[bool, str]:
    return True, "available to this app"


def _probe_admin() -> tuple[bool, str]:
    return (
        (True, "in effect — running elevated")
        if _is_admin()
        else (False, "not in effect — this app runs as a standard user")
    )


def _probe_admin_required() -> tuple[bool, str]:
    return (
        (True, "available (running elevated)")
        if _is_admin()
        else (False, "needs Administrator — Windows will prompt when used")
    )


def _probe_windows() -> tuple[bool, str]:
    return (True, "available on Windows") if sys.platform == "win32" else (False, "not on Windows")


def _probe_network() -> tuple[bool, str]:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(1.5)
        s.connect(("8.8.8.8", 53))
        s.close()
        return True, "online"
    except Exception:
        return False, "no outbound network right now"


_PROBES = {
    "always": _probe_always,
    "admin": _probe_admin,
    "admin_required": _probe_admin_required,
    "windows": _probe_windows,
    "network": _probe_network,
}


# --- the real capability set ----------------------------------------------------------------
# (id, label, description, icon, sensitive, detection-id). The label is the stable key stored in
# `granted_permissions` and shown in the UI; keep it in step with app/web/.../permissionsData.ts.

CAPABILITIES_DATA: list[tuple[str, list[tuple[str, str, str, str, bool, str]]]] = [
    (
        "System & OS",
        [
            (
                "admin_privilege",
                "Administrator Privilege",
                "Whether this app runs elevated",
                "♢",
                True,
                "admin",
            ),
            (
                "process_monitoring",
                "Process Monitoring",
                "List running processes (e.g. Telegram)",
                "▥",
                False,
                "always",
            ),
            (
                "process_control",
                "Process Control",
                "Start or stop the apps TG Lab launches",
                "▣",
                True,
                "always",
            ),
            (
                "command_execution",
                "Command Execution",
                "Run the bundled tools (adb, Chromium, npm)",
                "›_",
                True,
                "always",
            ),
            (
                "system_info_access",
                "System Information Access",
                "Read OS and hardware details",
                "ⓘ",
                False,
                "always",
            ),
            (
                "registry_read",
                "Registry Read",
                "Read the registry to locate an installed browser",
                "▤",
                False,
                "windows",
            ),
            (
                "software_install",
                "Software Installation",
                "Install a tunnel helper via winget (start.bat)",
                "⬇",
                True,
                "admin_required",
            ),
            (
                "env_vars_access",
                "Environment Variables Access",
                "Read this app's own environment settings",
                "{ }",
                False,
                "always",
            ),
        ],
    ),
    (
        "Files & Data",
        [
            (
                "file_read",
                "File Read",
                "Read account files and this app's data",
                "▤",
                False,
                "always",
            ),
            (
                "file_write",
                "File Write",
                "Write to the vault, exports and staging",
                "▧",
                False,
                "always",
            ),
            (
                "file_delete",
                "File Delete",
                "Remove sold-account working files (archived first)",
                "▥",
                True,
                "always",
            ),
            (
                "folder_management",
                "Folder Management Access",
                "Create and organise the data folders",
                "▱",
                False,
                "always",
            ),
            (
                "database_access",
                "Database Access",
                "Read and write the local SQLite database",
                "▤",
                False,
                "always",
            ),
            (
                "app_config_access",
                "Application Configuration Access",
                "Read or edit this app's settings",
                "⚙",
                False,
                "always",
            ),
            ("log_access", "Log Access", "Read this app's diagnostic logs", "≡", False, "always"),
            (
                "audit_log_access",
                "Audit Log Access",
                "Read the permission and action history",
                "▤",
                False,
                "always",
            ),
        ],
    ),
    (
        "Network & Browser",
        [
            (
                "network_access",
                "Network Access",
                "Reach Telegram, proxies and buyer bots",
                "◎",
                False,
                "network",
            ),
            (
                "network_diagnostics",
                "Network Diagnostics",
                "Check connectivity and the tunnel",
                "⌁",
                False,
                "network",
            ),
            (
                "firewall_management",
                "Firewall Management",
                "Open port 8765 for WiFi import (start.bat)",
                "⬟",
                True,
                "admin_required",
            ),
            (
                "api_access",
                "API Access",
                "Call the configured provider and buyer APIs",
                "⇄",
                False,
                "network",
            ),
            (
                "remote_access",
                "Remote Access",
                "Accept account deliveries over a tunnel",
                "⌁",
                True,
                "network",
            ),
            (
                "browser_automation",
                "Browser Automation",
                "Launch Chromium / Telegram for TG Lab",
                "◎",
                False,
                "always",
            ),
            (
                "browser_profile_access",
                "Browser Profile Access",
                "Use isolated per-account profiles",
                "◉",
                True,
                "always",
            ),
        ],
    ),
    (
        "Devices & Approval",
        [
            (
                "device_info_access",
                "Device Information Access",
                "Read this device's OS and hardware",
                "▣",
                False,
                "always",
            ),
            (
                "privileged_approval",
                "Privileged Operation Approval",
                "Require confirmation for destructive actions",
                "✓",
                True,
                "always",
            ),
        ],
    ),
]

ALL_CAPABILITY_NAMES: list[str] = [item[1] for group in CAPABILITIES_DATA for item in group[1]]

SENSITIVE_CAPABILITY_NAMES: set[str] = {
    item[1] for group in CAPABILITIES_DATA for item in group[1] if item[4]
}

_DETECT_BY_NAME: dict[str, str] = {
    item[1]: item[5] for group in CAPABILITIES_DATA for item in group[1]
}

# Capabilities that need real Administrator rights: granting them is not enough, the process must
# run elevated. These are the ones the UI offers "Restart as Administrator" for.
ADMIN_CAPABILITY_NAMES: set[str] = {
    item[1]
    for group in CAPABILITIES_DATA
    for item in group[1]
    if item[5] in ("admin", "admin_required")
}

# Load-bearing capabilities: the app cannot read its own data, database or settings without them,
# so withholding one breaks the app at the root rather than disabling one feature. Checked once at
# startup (:func:`verify_core_capabilities`) and at their user-facing entry points.
CORE_CAPABILITY_NAMES: set[str] = {
    "File Read",
    "File Write",
    "Folder Management Access",
    "Database Access",
    "Application Configuration Access",
    "System Information Access",
    "Device Information Access",
    "Environment Variables Access",
}


def capability_availability(granted: set[str]) -> dict[str, dict[str, Any]]:
    """For every capability: is it actually available on this machine, and is it in effect?

    ``in_effect`` = granted by the operator **and** actually available. This is what makes the
    screen honest: a granted capability the OS will not back (admin on a standard account, the
    network down) reads as granted-but-not-in-effect, not a green tick that means nothing.
    """
    out: dict[str, dict[str, Any]] = {}
    for name, detect_id in _DETECT_BY_NAME.items():
        available, detail = _PROBES.get(detect_id, _probe_always)()
        is_granted = name in granted
        out[name] = {
            "available": available,
            "granted": is_granted,
            "in_effect": available and is_granted,
            "detail": detail,
        }
    return out


def _get_storage_path() -> Path:
    settings = get_settings()
    data_dir = settings.data_dir
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir / "device_permissions.json"


def get_real_device_info() -> dict[str, Any]:
    """Inspect the host for its real OS and hardware attributes (read-only)."""
    is_admin = _is_admin()
    screen_resolution = "Unknown"

    if sys.platform == "win32":
        try:
            import ctypes

            w = ctypes.windll.user32.GetSystemMetrics(0)
            h = ctypes.windll.user32.GetSystemMetrics(1)
            screen_resolution = f"{w}x{h}"
        except Exception:
            pass

    return {
        "os": platform.system(),
        "os_version": platform.platform(),
        "machine": platform.node(),
        "username": getpass.getuser(),
        "platform": sys.platform,
        "architecture": platform.machine(),
        "is_admin": is_admin,
        "python_version": platform.python_version(),
        "screen_resolution": screen_resolution,
        "status": "Administrator" if is_admin else "Standard User",
    }


def get_device_permissions() -> dict[str, Any]:
    """The saved grant (or the initial state), plus real device info and live availability."""
    path = _get_storage_path()
    device_info = get_real_device_info()

    # Before a first-run record exists nothing is withheld (`_granted_names`), and the answer
    # says so. It used to report an empty grant for the same state, which the first-run
    # screen adopted as its selection: *Continue* then saved `[]`, and the server flipped from
    # "nothing withheld" to "everything withheld" — Site Settings, imports and network info
    # all 403 on a fresh install whose operator pressed the one button.
    record: dict[str, Any] = {
        "completed": False,
        "all_access": True,
        "granted_permissions": sorted(ALL_CAPABILITY_NAMES),
        "total_count": len(ALL_CAPABILITY_NAMES),
        "granted_count": len(ALL_CAPABILITY_NAMES),
        "sensitive_count": len(SENSITIVE_CAPABILITY_NAMES),
        "completed_at": None,
    }
    if path.is_file():
        try:
            with open(path, encoding="utf-8") as f:
                record = json.load(f)
        except Exception as e:
            log.warning("device_permissions.read_failed", error=str(e))

    granted = (
        set(ALL_CAPABILITY_NAMES)
        if record.get("all_access")
        else set(record.get("granted_permissions") or [])
    )
    # Normalise to the current (trimmed) capability set, so a record saved under the old 40-item
    # list reports consistent counts — names that no longer exist are simply dropped.
    granted &= set(ALL_CAPABILITY_NAMES)
    record["granted_permissions"] = sorted(granted)
    record["granted_count"] = len(granted)
    record["sensitive_count"] = len(granted & SENSITIVE_CAPABILITY_NAMES)
    record["total_count"] = len(ALL_CAPABILITY_NAMES)
    availability = capability_availability(granted)
    record["device_info"] = device_info
    record["availability"] = availability
    # How many granted capabilities are actually in effect vs. granted but not backed by the OS.
    record["in_effect_count"] = sum(1 for v in availability.values() if v["in_effect"])
    record["not_available_count"] = sum(
        1 for v in availability.values() if v["granted"] and not v["available"]
    )
    # The admin-only capabilities that are granted but need elevation the app does not hold, plus
    # whether a "Restart as Administrator" would actually change anything (Windows, not already admin).
    record["admin_capabilities"] = sorted(ADMIN_CAPABILITY_NAMES)
    record["needs_elevation"] = sorted(
        c
        for c in ADMIN_CAPABILITY_NAMES
        if availability.get(c, {}).get("granted") and not availability[c]["available"]
    )
    record["can_elevate"] = can_elevate()
    return record


def save_device_permissions(permissions: list[str], all_access: bool = False) -> dict[str, Any]:
    """Persist granted permissions and mark first-run setup complete. Unknown names are dropped."""
    path = _get_storage_path()
    known = set(ALL_CAPABILITY_NAMES)
    granted = sorted({p for p in permissions if p in known})
    sensitive_count = sum(1 for p in granted if p in SENSITIVE_CAPABILITY_NAMES)
    now_iso = datetime.now(UTC).isoformat()

    record = {
        "completed": True,
        "all_access": all_access or len(granted) == len(ALL_CAPABILITY_NAMES),
        "granted_permissions": granted,
        "total_count": len(ALL_CAPABILITY_NAMES),
        "granted_count": len(granted),
        "sensitive_count": sensitive_count,
        "completed_at": now_iso,
    }
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(record, f, indent=2)
        log.info(
            "device_permissions.saved",
            count=len(granted),
            sensitive=sensitive_count,
            all_access=record["all_access"],
        )
    except Exception as e:
        log.error("device_permissions.save_failed", error=str(e))
        raise

    # Return the full view (with device info + availability), as the UI expects.
    return get_device_permissions()


def reset_device_permissions() -> dict[str, Any]:
    """Delete the saved grant so first-run setup runs again."""
    path = _get_storage_path()
    if path.is_file():
        try:
            path.unlink()
            log.info("device_permissions.reset")
        except Exception as e:
            log.warning("device_permissions.reset_failed", error=str(e))
    return {"ok": True, "completed": False}


def _granted_names() -> set[str]:
    path = _get_storage_path()
    if not path.is_file():
        # No first-run record yet: nothing is withheld, so the app behaves as before setup.
        return set(ALL_CAPABILITY_NAMES)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return set(ALL_CAPABILITY_NAMES)
    if data.get("all_access"):
        return set(ALL_CAPABILITY_NAMES)
    return set(data.get("granted_permissions") or [])


def is_capability_granted(capability_name: str) -> bool:
    """Did the operator grant this capability? (Membership by label, case-insensitive.)"""
    name = capability_name.strip().lower()
    return any(g.strip().lower() == name for g in _granted_names())


def require_capability(capability_name: str) -> None:
    """Refuse an action whose capability the operator did not grant.

    Called at the real action sites. It does **not** check OS availability — that is the device's
    job and is reported separately; this enforces the operator's own allow-list over what the app
    will attempt.
    """
    if not is_capability_granted(capability_name):
        raise CapabilityDenied(
            f"'{capability_name}' is turned off in Device Permissions. Enable it in "
            "My Account → Device permissions to use this."
        )


def capability_in_effect(capability_name: str) -> bool:
    """True only when the capability is granted **and** the OS currently backs it.

    Unlike :func:`is_capability_granted`, this also runs the capability's probe, so an admin-only
    capability granted on a standard-user account reports ``False`` — the honest "not in effect".
    """
    detect_id = _DETECT_BY_NAME.get(capability_name, "always")
    available, _ = _PROBES.get(detect_id, _probe_always)()
    return available and is_capability_granted(capability_name)


def require_admin_capability(capability_name: str) -> None:
    """Gate an action that needs both the grant and real Administrator rights.

    Not granted at all -> :class:`CapabilityDenied` (same as any other withheld capability).
    Granted but running as a standard user -> :class:`ElevationRequired`, which the UI turns into
    a "Restart as Administrator" prompt. An app cannot elevate itself silently; only the operator,
    through Windows' own UAC dialog, can — so this refuses and points there rather than pretending.
    """
    require_capability(capability_name)
    if not _is_admin():
        raise ElevationRequired(
            f"'{capability_name}' needs Administrator rights, which this app does not currently "
            "hold. Use 'Restart as Administrator' and accept the Windows prompt, then try again."
        )


def verify_core_capabilities() -> list[str]:
    """Confirm the load-bearing capabilities are granted; return the names of any that are not.

    Called once at startup. When no first-run record exists nothing is withheld (a fresh machine
    passes). When the operator explicitly withheld a core capability the caller logs it loudly —
    the app depends on these to read its own data, so the operator should re-run first-run setup.
    """
    missing = sorted(c for c in CORE_CAPABILITY_NAMES if not is_capability_granted(c))
    if missing:
        log.error("device_permissions.core_capabilities_withheld", missing=", ".join(missing))
    return missing


def can_elevate() -> bool:
    """Whether a "Restart as Administrator" is possible and would change anything (Windows, not yet admin)."""
    return sys.platform == "win32" and not _is_admin()


def relaunch_as_admin() -> dict[str, Any]:
    """Ask Windows (via UAC) to start a fresh, elevated copy of the app, and report what happened.

    This triggers the standard User Account Control prompt the operator accepts; it does **not**
    bypass UAC and it does **not** elevate the current process (Windows cannot). It launches the
    normal launcher (``start.bat elevated``) with the ``runas`` verb; that elevated instance waits
    for this one to free the port before taking over. The caller stops this server only when the
    elevated launch actually started (so a cancelled UAC prompt leaves the app running untouched).
    """
    if sys.platform != "win32":
        raise CapabilityDenied("Running as Administrator is only available on Windows.")
    if _is_admin():
        return {"already_admin": True, "launched": False}

    launcher = REPO_ROOT / "start.bat"
    if not launcher.is_file():
        raise CapabilityDenied("Launcher start.bat was not found; cannot restart elevated.")

    try:
        import ctypes

        # ShellExecuteW(hwnd, verb, file, params, dir, nShowCmd). runas -> UAC prompt.
        # Return value <= 32 means the shell refused (including the operator cancelling UAC).
        rc = int(
            ctypes.windll.shell32.ShellExecuteW(
                None,
                "runas",
                "cmd.exe",
                f'/c ""{launcher}" elevated"',
                str(REPO_ROOT),
                1,  # SW_SHOWNORMAL
            )
        )
    except Exception as e:
        log.error("device_permissions.elevate_failed", error=str(e))
        raise CapabilityDenied("Could not start the elevated process.") from e

    launched = rc > 32
    log.info("device_permissions.elevate", launched=launched, rc=rc)
    # rc == 1223 is ERROR_CANCELLED (operator dismissed UAC); surface it so the UI can say so.
    return {"already_admin": False, "launched": launched, "cancelled": rc == 1223, "rc": rc}


def get_granted_capabilities() -> set[str]:
    """Every capability currently granted (all of them when *all access* is set)."""
    return _granted_names()
