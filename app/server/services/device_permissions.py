"""Device Permissions & System Capabilities service for first-run configuration.

Manages application capability permissions, device hardware/OS introspection,
and persistence to data/device_permissions.json.
"""

from __future__ import annotations

import getpass
import json
import platform
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ..config import get_settings
from ..infra.logging import get_logger

log = get_logger("device_permissions")

# 40 standard desktop capabilities grouped into 6 categories
CAPABILITIES_DATA: list[tuple[str, list[tuple[str, str, str, str, bool]]]] = [
    (
        "System & OS",
        [
            ("admin_privilege", "Administrator Privilege", "Elevated system operations", "♢", True),
            (
                "process_monitoring",
                "Process Monitoring",
                "View process status and usage",
                "▥",
                False,
            ),
            ("process_control", "Process Control", "Start or stop approved processes", "▣", True),
            (
                "windows_service_access",
                "Windows Service Access",
                "Manage Windows services",
                "⚙",
                True,
            ),
            (
                "system_info_access",
                "System Information Access",
                "Read OS and hardware details",
                "ⓘ",
                False,
            ),
            ("command_execution", "Command Execution", "Run approved shell commands", "›_", True),
            ("startup_management", "Startup Management", "Manage startup entries", "↗", True),
            ("scheduled_tasks", "Scheduled Task Management", "Manage scheduled tasks", "◷", True),
            ("registry_read", "Registry Read", "Read approved registry values", "▤", False),
            ("registry_write", "Registry Write", "Modify registry values", "▧", True),
            ("software_install", "Software Installation", "Install or update software", "⬇", True),
            ("power_management", "Power Management", "Sleep, restart or shut down", "⏻", True),
            (
                "env_vars_access",
                "Environment Variables Access",
                "Read or change environment variables",
                "{ }",
                False,
            ),
        ],
    ),
    (
        "Screen & Input",
        [
            ("screen_capture", "Screen Capture Access", "Capture screen or windows", "▣", False),
            ("mouse_control", "Mouse Control", "Move and click mouse", "◉", False),
            ("keyboard_control", "Keyboard Control", "Send keyboard input", "⌨", False),
            ("ui_automation", "UI Automation Access", "Automate UI controls", "✥", False),
            ("clipboard_read", "Clipboard Read", "Read clipboard content", "▤", False),
            ("clipboard_write", "Clipboard Write", "Write clipboard content", "▧", False),
            (
                "notification_access",
                "Notification Access",
                "Access supported notifications",
                "♧",
                False,
            ),
        ],
    ),
    (
        "Files & Data",
        [
            ("file_read", "File Read", "Read approved files", "▤", False),
            ("file_write", "File Write", "Create or edit files", "▧", False),
            ("file_delete", "File Delete", "Delete approved files", "▥", True),
            (
                "folder_management",
                "Folder Management Access",
                "Create, move or rename folders",
                "▱",
                False,
            ),
            ("database_access", "Database Access", "Connect and query databases", "▤", False),
            (
                "app_config_access",
                "Application Configuration Access",
                "Read or edit app settings",
                "⚙",
                False,
            ),
            ("log_access", "Log Access", "Read diagnostic logs", "≡", False),
            (
                "audit_log_access",
                "Audit Log Access",
                "Read permission and action history",
                "▤",
                False,
            ),
        ],
    ),
    (
        "Network & Browser",
        [
            ("network_access", "Network Access", "Connect to network services", "◎", False),
            (
                "network_diagnostics",
                "Network Diagnostics",
                "Check DNS and connectivity",
                "⌁",
                False,
            ),
            ("firewall_management", "Firewall Management", "Manage firewall rules", "⬟", True),
            (
                "browser_automation",
                "Browser Automation",
                "Automate approved browser flows",
                "◎",
                False,
            ),
            (
                "browser_profile_access",
                "Browser Profile Access",
                "Access approved profile metadata",
                "◉",
                True,
            ),
            ("api_access", "API Access", "Call configured API endpoints", "⇄", False),
            ("remote_access", "Remote Access", "Connect to approved remote systems", "⌁", True),
        ],
    ),
    (
        "Devices & Media",
        [
            (
                "device_info_access",
                "Device Information Access",
                "Read device and driver details",
                "▣",
                False,
            ),
            ("audio_access", "Audio Access", "Use microphone or audio input", "♫", True),
            ("camera_access", "Camera Access", "Capture camera images or frames", "▣", True),
        ],
    ),
    (
        "Security & Approval",
        [
            (
                "security_settings_mgmt",
                "Security Settings Management",
                "Manage approved security settings",
                "⬟",
                True,
            ),
            (
                "privileged_approval",
                "Privileged Operation Approval",
                "Require approval for sensitive actions",
                "✓",
                True,
            ),
        ],
    ),
]

ALL_CAPABILITY_NAMES: list[str] = [item[1] for group in CAPABILITIES_DATA for item in group[1]]

SENSITIVE_CAPABILITY_NAMES: set[str] = {
    item[1] for group in CAPABILITIES_DATA for item in group[1] if item[4]
}


def _get_storage_path() -> Path:
    settings = get_settings()
    data_dir = settings.data_dir
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir / "device_permissions.json"


def get_real_device_info() -> dict[str, Any]:
    """Inspect the host machine for real OS and hardware attributes."""
    is_admin = False
    screen_resolution = "Unknown"

    if sys.platform == "win32":
        try:
            import ctypes

            is_admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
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
        "status": "Granted & Protected" if is_admin else "Standard User Active",
    }


def get_device_permissions() -> dict[str, Any]:
    """Return the saved device permissions status or initial setup state."""
    path = _get_storage_path()
    device_info = get_real_device_info()

    if path.is_file():
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            data["device_info"] = device_info
            return data
        except Exception as e:
            log.warning("device_permissions.read_failed", error=str(e))

    return {
        "completed": False,
        "all_access": False,
        "granted_permissions": [],
        "total_count": len(ALL_CAPABILITY_NAMES),
        "granted_count": 0,
        "sensitive_count": 0,
        "completed_at": None,
        "device_info": device_info,
    }


def save_device_permissions(permissions: list[str], all_access: bool = False) -> dict[str, Any]:
    """Persist granted permissions to disk and mark first-run setup as completed."""
    path = _get_storage_path()
    device_info = get_real_device_info()

    # Deduplicate and validate permissions
    granted = sorted(set(permissions))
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
        "device_info": device_info,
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

    return record


def reset_device_permissions() -> dict[str, Any]:
    """Reset device permissions file (useful for testing or re-running setup)."""
    path = _get_storage_path()
    if path.is_file():
        try:
            path.unlink()
            log.info("device_permissions.reset")
        except Exception as e:
            log.warning("device_permissions.reset_failed", error=str(e))
    return {"ok": True, "completed": False}


def is_capability_granted(capability_name: str) -> bool:
    """Check if a specific host device capability is granted by the operator."""
    perms = get_device_permissions()
    if perms.get("all_access", False):
        return True
    granted = perms.get("granted_permissions", [])
    name_clean = capability_name.strip().lower()
    return any(p.strip().lower() == name_clean for p in granted)


def require_capability(capability_name: str) -> None:
    """Assert that a host device capability is granted, raising PermissionError if denied."""
    if not is_capability_granted(capability_name):
        raise PermissionError(
            f"Device capability '{capability_name}' is not granted in First-Run Permissions. "
            "Please enable it in First-Run Setup or Settings."
        )


def get_granted_capabilities() -> set[str]:
    """Return set of all currently granted capability names."""
    perms = get_device_permissions()
    if perms.get("all_access", False):
        return set(ALL_CAPABILITY_NAMES)
    return set(perms.get("granted_permissions", []))
