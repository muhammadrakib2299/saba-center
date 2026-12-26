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
* **Verified** on demand. :func:`verify_capabilities` goes past those cheap probes and actually
  exercises each granted capability once — reads the app's own file, opens its database, spawns
  and reaps a child, connects a socket — so the operator sees which granted capabilities really
  work, not just which the OS could back. Every check stays inside the app's own data dir and
  reaps what it starts.

An app cannot grant itself OS access, so nothing here elevates, acquires, or changes a system
setting — it reports what Windows already allows this process and gates what the app itself does.
"""

from __future__ import annotations

import contextlib
import getpass
import json
import os
import platform
import shutil
import socket
import subprocess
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
                "Start or stop the Telegram apps this app launches",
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
                "Install helper tools with winget (start.bat)",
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
                "Check connectivity",
                "⌁",
                False,
                "network",
            ),
            (
                "firewall_management",
                "Firewall Management",
                "Change the Windows firewall with netsh",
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
                "browser_automation",
                "Browser Automation",
                "Launch Chromium or Telegram for an account",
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


def _system() -> tuple[str, str, str]:
    """The system's name, its release and its whole version, as the page shows them.

    On Windows from Windows' own version call. ``platform`` asks the WMI service for the same since
    Python 3.12, and that query once failed with a fatal exception that ended the process
    (``bugs.md``, 2026-12-23): not a price for a line of text. Windows 11 still calls itself 10.0
    and is told by its build.
    """
    if sys.platform != "win32":
        return platform.system(), platform.release(), platform.platform()
    now = sys.getwindowsversion()
    major, minor, build = now.major, now.minor, now.build
    release = "11" if major == 10 and build >= 22000 else str(major)
    return "Windows", release, f"Windows-{release}-{major}.{minor}.{build}"


def _architecture() -> str:
    if sys.platform != "win32":
        return platform.machine()
    return os.environ.get("PROCESSOR_ARCHITEW6432") or os.environ.get("PROCESSOR_ARCHITECTURE", "")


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

    name, _release, version = _system()
    return {
        "os": name,
        "os_version": version,
        "machine": socket.gethostname(),
        "username": getpass.getuser(),
        "platform": sys.platform,
        "architecture": _architecture(),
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
    # Empty in the installed app, which has no elevated restart to offer (D237), as a check there
    # says `unavailable` and never `needs_elevation`.
    installed_app = get_settings().installed_app
    record["needs_elevation"] = sorted(
        c
        for c in ADMIN_CAPABILITY_NAMES
        if not installed_app
        and availability.get(c, {}).get("granted")
        and not availability[c]["available"]
    )
    record["can_elevate"] = can_elevate()
    # The last on-demand verification (POST /system/permissions/verify), if one is stored.
    record.setdefault("last_verification", None)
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
    """Whether a "Restart as Administrator" is possible and would change anything (Windows, not yet admin).

    Never in the installed app (**D237**): the restart is ``start.bat elevated``, and the
    installed app has no ``start.bat``. The screen there offers no restart, and a check that
    fails for want of the rights is *unavailable* rather than asking for one.
    """
    return sys.platform == "win32" and not _is_admin() and not get_settings().installed_app


def launcher_words() -> str:
    """What the elevated ``start.bat`` is told. Its window starts with a new environment, so an
    app that ``start.bat local`` started says so here (**D261**): the word would otherwise be
    lost with the old window, and the new one would ask for the sign-in server again."""
    from . import local_mode

    return "elevated local" if local_mode.asked() == local_mode.ALWAYS else "elevated"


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
                f'/c ""{launcher}" {launcher_words()}"',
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


# --- verification --------------------------------------------------------------------------
# The ``_PROBES`` above answer "could the OS do this?" cheaply (admin held, network up, Windows)
# and run on every GET. The verifiers below go further: once, on demand, they *exercise* each
# granted capability for real — read the app's own file, open its database, spawn and reap a
# child process, connect a socket — and report whether it actually worked. They run only from
# POST /system/permissions/verify (and the "Verify now" button), never on a plain GET, because
# some touch the disk or the network. Every check stays inside the app's own data dir and reaps
# what it starts; none changes a system setting or touches anything outside the app.


def _data_dir() -> Path:
    """The app's data directory (the folder the grant file lives in), created if missing.

    Derived from :func:`_get_storage_path` so a test that isolates the grant file also isolates
    every probe that writes — the throwaway probe file, folder and profile never land in the
    operator's real data dir during a test. In production this is exactly ``settings.data_dir``.
    """
    d = _get_storage_path().parent
    d.mkdir(parents=True, exist_ok=True)
    return d


def _probe_file() -> Path:
    return _data_dir() / ".verify_probe_file"


def _v_admin() -> tuple[bool, str]:
    return (
        (True, "running as Administrator")
        if _is_admin()
        else (False, "this app runs as a standard user")
    )


def _v_process_monitoring() -> tuple[bool, str]:
    # Exercise the same no-psutil OS process query the app uses, against our own pid.
    try:
        from ..cli import _pid_alive

        if _pid_alive(os.getpid()):
            return True, "queried the OS process table"
        return False, "the OS process query returned nothing"
    except Exception as e:
        return False, f"could not query processes: {e}"


def _v_process_control() -> tuple[bool, str]:
    # Start a short-lived child, then stop it before it would exit on its own — proving both.
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        proc = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=flags,
        )
    except Exception as e:
        return False, f"could not start a process: {e}"
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:
        with contextlib.suppress(Exception):
            proc.kill()
        return False, "started a process but could not stop it"
    return True, "started and stopped a child process"


def _v_command_execution() -> tuple[bool, str]:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    cmd = ["cmd", "/c", "ver"] if sys.platform == "win32" else ["uname", "-s"]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=10, creationflags=flags)
    except Exception as e:
        return False, f"could not run a command: {e}"
    if res.returncode != 0:
        return False, f"command exited {res.returncode}"
    lines = (res.stdout or res.stderr or "").strip().splitlines()
    first = lines[0].strip() if lines else ""
    return True, f"ran a command — {first}" if first else "ran a command"


def _v_system_info() -> tuple[bool, str]:
    name, release, _version = _system()
    if not name:
        return False, "no system information available"
    return True, f"read system info — {name} {release}".rstrip()


def _v_registry_read() -> tuple[bool, str]:
    if sys.platform != "win32":
        return False, "not on Windows"
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"
        ) as key:
            build, _ = winreg.QueryValueEx(key, "CurrentBuild")
        return True, f"read the registry — Windows build {build}"
    except Exception as e:
        return False, f"could not read the registry: {e}"


def _v_software_install() -> tuple[bool, str, bool]:
    # Admin-gated and never run here: only confirm the installer is present and the rights held.
    # The third value is whether elevation is the *only* thing in the way: a missing winget is
    # not fixed by restarting as Administrator, and must not be reported as if it were.
    if sys.platform != "win32":
        return False, "not on Windows", False
    if not shutil.which("winget"):
        return False, "winget was not found on PATH", False
    if not _is_admin():
        return False, "winget is present, but installing a tool needs Administrator", True
    return True, "winget is available and this app is elevated", False


def _v_env_vars() -> tuple[bool, str]:
    try:
        count = len(os.environ)
    except Exception as e:
        return False, f"could not read the environment: {e}"
    return (True, f"read {count} environment variables") if count else (False, "no environment")


def _v_file_read() -> tuple[bool, str]:
    path = _get_storage_path()
    try:
        if path.is_file():
            path.read_bytes()
            return True, "read the app's own data file"
        list(_data_dir().iterdir())
        return True, "read the app's data directory"
    except Exception as e:
        return False, f"could not read app data: {e}"


def _v_file_write() -> tuple[bool, str]:
    probe = _probe_file()
    try:
        probe.write_text(datetime.now(UTC).isoformat(), encoding="utf-8")
    except Exception as e:
        return False, f"could not write a file: {e}"
    if not probe.is_file():
        return False, "the write did not take"
    return True, "wrote a file under the app's data dir"


def _v_file_delete() -> tuple[bool, str]:
    probe = _probe_file()
    try:
        if not probe.exists():
            probe.write_text("probe", encoding="utf-8")
        probe.unlink()
    except Exception as e:
        return False, f"could not delete a file: {e}"
    if probe.exists():
        return False, "the delete did not take"
    return True, "deleted a file under the app's data dir"


def _v_folder_management() -> tuple[bool, str]:
    folder = _data_dir() / ".verify_probe_dir"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        ok = folder.is_dir()
        with contextlib.suppress(Exception):
            folder.rmdir()
    except Exception as e:
        return False, f"could not manage folders: {e}"
    return (True, "created and removed a folder") if ok else (False, "could not create a folder")


def _v_database() -> tuple[bool, str]:
    import sqlite3

    db = _data_dir() / "app.db"
    if not db.is_file():
        return False, "the database file does not exist yet"
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=2.0)
        try:
            count = con.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]
        finally:
            con.close()
    except Exception as e:
        return False, f"could not open the database: {e}"
    return True, f"opened the database read-only — {count} objects"


def _v_app_config() -> tuple[bool, str]:
    try:
        settings = get_settings()
        _ = settings.data_dir
    except Exception as e:
        return False, f"could not read the configuration: {e}"
    return True, "read the app configuration"


def _v_log_access() -> tuple[bool, str]:
    logs = _data_dir() / "logs"
    try:
        logs.mkdir(parents=True, exist_ok=True)
        app_log = logs / "app.jsonl"
        if app_log.is_file():
            with open(app_log, "rb") as handle:
                handle.read(1)
            return True, "read the app log"
    except Exception as e:
        return False, f"could not read the logs: {e}"
    return True, "the log directory is readable (no log file written yet)"


def _v_audit_log() -> tuple[bool, str]:
    import sqlite3

    db = _data_dir() / "app.db"
    if not db.is_file():
        return False, "the database file does not exist yet"
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=2.0)
        try:
            count = con.execute("SELECT count(*) FROM audit_events").fetchone()[0]
        finally:
            con.close()
    except Exception as e:
        return False, f"could not read the audit history: {e}"
    return True, f"read the audit history — {count} events"


def _v_network() -> tuple[bool, str]:
    return _probe_network()


def _v_network_diagnostics() -> tuple[bool, str]:
    online, _ = _probe_network()
    if not online:
        return False, "no outbound network right now"
    return True, "connectivity confirmed"


def _v_firewall() -> tuple[bool, str, bool]:
    # Admin-gated and never changed here: only confirm the tool is present and the rights held.
    # The third value is whether elevation is the only thing in the way (see _v_software_install).
    if sys.platform != "win32":
        return False, "not on Windows", False
    if not shutil.which("netsh"):
        return False, "netsh was not found", False
    if not _is_admin():
        return False, "netsh is present, but changing the firewall needs Administrator", True
    return True, "netsh is available and this app is elevated", False


def _v_api_access() -> tuple[bool, str]:
    # Prove an outbound HTTPS path to the provider without sending a request.
    for host in ("api.telegram.org", "8.8.8.8"):
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(1.5)
            sock.connect((host, 443))
            sock.close()
            return True, f"reached {host}:443"
        except Exception:
            continue
    return False, "could not reach an HTTPS endpoint"


def _v_browser_automation() -> tuple[bool, str]:
    try:
        from ..cli import _find_chromium_candidates

        candidates = _find_chromium_candidates()
    except Exception as e:
        return False, f"could not look for a browser: {e}"
    if candidates:
        return True, f"found a Chromium browser — {Path(candidates[0]).name}"
    return False, "no Chromium browser found"


def _v_browser_profile() -> tuple[bool, str]:
    root = _data_dir() / "telegram_portable"
    try:
        root.mkdir(parents=True, exist_ok=True)
        probe = root / ".verify_probe"
        probe.write_text("probe", encoding="utf-8")
        probe.unlink()
    except Exception as e:
        return False, f"per-account profile storage is not writable: {e}"
    return True, "per-account profile storage is writable"


def _v_device_info() -> tuple[bool, str]:
    info = get_real_device_info()
    if not info.get("os"):
        return False, "no device information available"
    return True, f"read device info — {info.get('os')} on {info.get('machine')}"


def _v_privileged_approval() -> tuple[bool, str]:
    # A policy guarantee rather than an OS probe: destructive actions route through confirmation
    # and the delivery guard before they run. The mechanism is always present in this build.
    return True, "destructive actions require confirmation before they run"


_VERIFIERS: dict[str, Any] = {
    "Administrator Privilege": _v_admin,
    "Process Monitoring": _v_process_monitoring,
    "Process Control": _v_process_control,
    "Command Execution": _v_command_execution,
    "System Information Access": _v_system_info,
    "Registry Read": _v_registry_read,
    "Software Installation": _v_software_install,
    "Environment Variables Access": _v_env_vars,
    "File Read": _v_file_read,
    "File Write": _v_file_write,
    "File Delete": _v_file_delete,
    "Folder Management Access": _v_folder_management,
    "Database Access": _v_database,
    "Application Configuration Access": _v_app_config,
    "Log Access": _v_log_access,
    "Audit Log Access": _v_audit_log,
    "Network Access": _v_network,
    "Network Diagnostics": _v_network_diagnostics,
    "Firewall Management": _v_firewall,
    "API Access": _v_api_access,
    "Browser Automation": _v_browser_automation,
    "Browser Profile Access": _v_browser_profile,
    "Device Information Access": _v_device_info,
    "Privileged Operation Approval": _v_privileged_approval,
}


def _store_last_verification(summary: dict[str, Any]) -> None:
    """Persist the latest verification into the grant file — but never create a grant-less file.

    If no grant has been saved yet there is no file to merge into, and writing one here would be
    a file with a verification and no ``all_access`` flag — which :func:`get_device_permissions`
    would read as "everything withheld". So on a fresh machine the summary is returned to the
    caller but not persisted; the moment the operator has saved a grant, it is stored.
    """
    path = _get_storage_path()
    if not path.is_file():
        return
    try:
        with open(path, encoding="utf-8") as handle:
            record = json.load(handle)
    except Exception:
        return
    record["last_verification"] = summary
    try:
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(record, handle, indent=2)
    except Exception as e:
        log.warning("device_permissions.verify_store_failed", error=str(e))


def verify_capabilities(granted: set[str] | None = None) -> dict[str, Any]:
    """Exercise every granted capability once and report whether each really works.

    Per capability name, ``results`` carries ``{granted, ok, detail, needs_elevation, checked_at}``:

    * **ok** — granted *and* the real exercise succeeded.
    * **needs_elevation** — granted, the exercise could not succeed, and a "Restart as
      Administrator" would plausibly fix it (an admin-only capability on a Windows standard-user
      account). This is what the UI turns into the elevation prompt, so a verifier that can tell
      the rights apart from the tool says which: ``_v_firewall`` and ``_v_software_install``
      return a third value, and *netsh was not found* is **not** offered a restart that would
      not help. Without that third value the failure of an admin-gated capability is taken to be
      the missing rights.
    * ungranted capabilities are not exercised (``ok=False``, detail "not granted").

    ``state`` folds those into the one value the UI shows: ``verified``, ``needs_elevation``,
    ``unavailable`` (granted and exercised, but this machine cannot back it yet — the detail
    says why, e.g. no delivery tunnel configured) or ``not_granted``.

    The run is summarised and (when a grant has been saved) stored, so the screen can show the
    last result without re-running the disk and network checks on every page load.
    """
    granted = set(_granted_names() if granted is None else granted) & set(ALL_CAPABILITY_NAMES)
    now_iso = datetime.now(UTC).isoformat()
    elevation_helps = can_elevate()

    results: dict[str, dict[str, Any]] = {}
    for name in ALL_CAPABILITY_NAMES:
        is_granted = name in granted
        needs_elevation = False
        if not is_granted:
            ok, detail = False, "not granted"
        else:
            verifier = _VERIFIERS.get(name)
            # A verifier returns (ok, detail), or (ok, detail, elevation_is_the_only_blocker)
            # when it can tell the difference — the admin-gated ones can: *netsh is present but
            # needs Administrator* is fixed by a restart, *netsh was not found* is not.
            hint: bool | None = None
            try:
                ok, detail, *rest = verifier() if verifier else (True, "no check needed")
                hint = bool(rest[0]) if rest else None
            except Exception as e:  # a probe must never crash the whole run
                ok, detail = False, f"check failed: {e}"
            if not ok and name in ADMIN_CAPABILITY_NAMES and elevation_helps:
                # No hint: the failure of an admin-gated capability is taken to be the missing
                # rights, which is what it almost always is. A hint overrides that, so the
                # screen never offers a restart that would change nothing.
                needs_elevation = True if hint is None else hint
        if not is_granted:
            state = "not_granted"
        elif ok:
            state = "verified"
        elif needs_elevation:
            state = "needs_elevation"
        else:
            state = "unavailable"
        results[name] = {
            "state": state,
            "granted": is_granted,
            "ok": ok,
            "detail": detail,
            "needs_elevation": needs_elevation,
            "checked_at": now_iso,
        }

    granted_names = [n for n in ALL_CAPABILITY_NAMES if n in granted]
    verified_ok = sum(1 for n in granted_names if results[n]["ok"])
    unavailable = sorted(n for n in granted_names if results[n]["state"] == "unavailable")
    needs_elevation = sorted(n for n in granted_names if results[n]["needs_elevation"])
    summary: dict[str, Any] = {
        "checked_at": now_iso,
        "granted_count": len(granted_names),
        "verified_ok": verified_ok,
        "unavailable": unavailable,
        "needs_elevation": needs_elevation,
        "all_verified": verified_ok == len(granted_names),
        # Elevation at the time of the check: an elevated restart since makes this stale.
        "is_admin": _is_admin(),
        "results": results,
    }
    log.info(
        "device_permissions.verified",
        granted=len(granted_names),
        ok=verified_ok,
        unavailable=len(unavailable),
        needs_elevation=len(needs_elevation),
    )
    _store_last_verification(summary)
    return summary
