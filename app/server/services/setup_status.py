"""What this workstation has, for the first-run screen — read, never changed.

The first-run screen used to be one switch on a card. It now reads like the installer it
follows: before anything is granted it shows what ``start.bat`` and ``run.cmd`` have already put
on this machine — the interface build, the Node that builds it, the browser the app's window
opens in, TG Lab's tools — and what is still to come, with sizes. Everything here is a file stat
or a cached probe; nothing is downloaded, installed or started from this module. The one
process it may run is ``node --version``, once a minute at most.

Served by ``GET /system/permissions/workstation``, which carries the same local-only guard as the
rest of the first-run routes: it answers before anyone has signed in, so it can only ask *where
from*, never *who*.
"""

from __future__ import annotations

import platform
import shutil
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .. import __version__, preflight, tools_setup
from ..config import REPO_ROOT, get_settings
from . import device_permissions

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

#: ``node --version`` is a process; the answer only changes when a Node is installed or unpacked,
#: so it is kept for a minute and the screen's five-second poll costs nothing.
NODE_CACHE_SECONDS = 60.0
_node_cache: dict[str, Any] = {"at": 0.0, "value": None}


def reset_cache() -> None:
    """Forget the Node probe — for a test that fakes the machine."""
    _node_cache["at"], _node_cache["value"] = 0.0, None


def _iso(timestamp: float) -> str | None:
    return datetime.fromtimestamp(timestamp, UTC).isoformat() if timestamp else None


def _node() -> dict[str, Any]:
    """The Node the interface build uses: the portable copy ``start.bat`` unpacked into
    ``.tools\\node`` first, else whatever ``node`` is on PATH; with its version when it runs."""
    now = time.monotonic()
    cached = _node_cache["value"]
    if cached is not None and now - _node_cache["at"] < NODE_CACHE_SECONDS:
        return cached
    portable = REPO_ROOT / ".tools" / "node" / ("node.exe" if sys.platform == "win32" else "node")
    if portable.is_file():
        exe: str | None = str(portable)
        source: str | None = "portable"
    else:
        exe = shutil.which("node")
        source = "path" if exe else None
    version: str | None = None
    if exe:
        try:
            out = subprocess.run(
                [exe, "--version"],
                capture_output=True,
                text=True,
                timeout=10,
                creationflags=_NO_WINDOW,
            ).stdout.strip()
            version = out if out.startswith("v") else None
        except (OSError, subprocess.SubprocessError):
            version = None
    value = {
        "present": exe is not None and version is not None,
        "version": version,
        "source": source,
        "path": exe,
    }
    _node_cache["at"], _node_cache["value"] = now, value
    return value


def _browser() -> dict[str, Any]:
    """The browser the app's window opens in, in the launcher's own order of preference."""
    from ..cli import _find_chromium_candidates  # late: cli imports the services

    try:
        candidates = _find_chromium_candidates()
    except Exception:
        candidates = []
    for candidate in candidates:
        path = Path(candidate)
        if path.is_file():
            kind = "portable" if path.is_relative_to(REPO_ROOT) else "installed"
            return {"path": str(path), "name": path.name, "kind": kind}
    return {"path": None, "name": None, "kind": None}


def _tools() -> list[dict[str, Any]]:
    """TG Lab's tools as ``tools_setup`` sees them: in ``tools\\``, elsewhere on the machine, or
    still to fetch."""
    layout = tools_setup.Layout(REPO_ROOT / "tools")
    rows: list[dict[str, Any]] = []
    for tool in tools_setup.TOOLS:
        present, where = False, None
        try:
            if tool.present(layout):
                present, where = True, "tools"
            elif tools_setup._elsewhere(tool):
                present, where = True, "machine"
        except Exception:
            present, where = False, None
        state = "present" if present else "missing"
        rows.append(
            {
                "key": tool.key,
                "label": tool.label,
                "approx_mb": tool.approx_mb,
                "present": present,
                "where": where,
                "state": state,
            }
        )
    return rows


def workstation_status() -> dict[str, Any]:
    """Everything the first-run screen shows about this machine, in one answer."""
    settings = get_settings()
    ui_state, built_at, _newest = preflight.ui_state()
    return {
        "checked_at": datetime.now(UTC).isoformat(),
        "app": {
            "version": __version__,
            "data_dir": str(settings.data_dir),
            "python": platform.python_version(),
            "executable": sys.executable,
        },
        "device": device_permissions.get_real_device_info(),
        "interface": {"state": ui_state, "built_at": _iso(built_at)},
        "node": _node(),
        "browser": _browser(),
        "tools": _tools(),
    }
