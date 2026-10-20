"""Prepare a real Telegram client for one account, routed through that account's exit.

The operator picks an account in TG Lab and opens it in a **real** Telegram — Portable on the
desktop, or the Android app in an emulator — to register or sign in by hand. "Prepare" means:
start the account's loopback exit bridge (``exit_bridge``), point the client at it so every
connection leaves through the account's own exit, and hand the operator the account's own
details (phone, country, the device the sidecar recorded) so the sign-in matches the number.

It never loads an existing session into the GUI and never dials direct: the bridge refuses to
exist without an exit, so a prepared client is always behind one. The sign-in itself is the
operator's — the code for a fresh number arrives by SMS, which this app does not read.
"""

from __future__ import annotations

import json
import subprocess
import sys
from typing import Any

from ..domain.errors import ConflictError
from ..domain.phones import country_name
from ..infra.db import session_scope
from ..infra.logging import get_logger
from ..infra.vault import Vault
from . import device_permissions, exit_bridge
from . import softwares as sw
from .inventory import get_account

log = get_logger("tglab_prepare")


def _account_context(phone: str) -> dict[str, Any]:
    """The account's own details the operator needs for a hand sign-in, from the DB and sidecar.

    Read-only and best-effort on the sidecar: a rebuilt sidecar may lack a device, and that is
    not a reason to refuse preparing the client.
    """
    with session_scope() as session:
        account = get_account(session, phone)
        ctx = {
            "phone": account.phone,
            "country_iso": account.country_iso,
            "country_name": country_name(account.country_iso),
        }
    device: dict[str, Any] = {}
    try:
        raw = json.loads(Vault().sidecar_path(phone).read_text(encoding="utf-8-sig"))
        device = {
            "device": raw.get("device"),
            "app_version": raw.get("app_version"),
            "sdk": raw.get("sdk"),
        }
    except Exception:
        pass
    ctx["device"] = device
    return ctx


def prepare_portable(phone: str) -> dict[str, Any]:
    """Open Telegram Portable in an isolated per-account profile, behind the account's exit.

    The exit is delivered as a credential-free ``tg://socks`` deep link pointing at the loopback
    bridge, so the operator enables it with one click and never sees — or types — the exit's
    password. The profile is empty, so no account is exposed before the proxy is on.
    """
    ctx = _account_context(phone)
    packet = exit_bridge.start_bridge(phone)  # refuses, loudly, if the account has no exit
    launched = sw.launch_portable(phone, deep_link=str(packet["socks_url"]))
    log.info("tglab.prepared_portable", phone=phone, bridge_port=packet["port"])
    return {
        "ok": True,
        "client": "portable",
        "account": ctx,
        "bridge": packet,
        "launch": launched,
        "steps": [
            "Telegram Portable opened in this account's own profile.",
            "When it asks, enable the proxy it was handed — every connection then leaves "
            "through this account's exit.",
            f"Sign in or register with {ctx['phone']} "
            f"({ctx['country_name'] or ctx['country_iso'] or 'international'}). "
            "The SMS code goes to the number itself.",
        ],
    }


def prepare_android(phone: str, serial: str | None = None) -> dict[str, Any]:
    """Prepare the Android Telegram in an emulator/device for this account, behind its exit.

    ``adb reverse`` maps the device's ``127.0.0.1:<port>`` back to the host's bridge, so the
    deep link routes the emulator through the account's exit with nothing exposed on the LAN.
    """
    device_permissions.require_capability("Browser Automation")
    adb = sw._find_adb_path()
    if not adb:
        raise ConflictError(
            "ADB is not available, so no Android device can be prepared. Install the "
            "platform-tools first.",
            code="tglab.no_adb",
        )
    target = serial or _pick_device(adb)
    if not target:
        raise ConflictError(
            "No Android device or emulator is connected. Start the emulator (or connect a "
            "device) first.",
            code="tglab.no_device",
        )

    ctx = _account_context(phone)
    packet = exit_bridge.start_bridge(phone)  # loopback; refuses without an exit
    port = int(packet["port"])

    # The device's own localhost:<port> now reaches the host bridge — no LAN exposure.
    _adb(adb, target, "reverse", f"tcp:{port}", f"tcp:{port}")
    _ensure_apk(adb, target)
    # Add + offer to enable the proxy (credential-free: the bridge needs none).
    _adb(
        adb,
        target,
        "shell",
        "am",
        "start",
        "-a",
        "android.intent.action.VIEW",
        "-d",
        f"tg://socks?server=127.0.0.1&port={port}",
    )
    log.info("tglab.prepared_android", phone=phone, serial=target, bridge_port=port)
    return {
        "ok": True,
        "client": "android",
        "serial": target,
        "account": ctx,
        "bridge": {**packet, "host": "127.0.0.1 (via adb reverse)"},
        "steps": [
            f"Telegram is set up on {target}, routed through this account's exit.",
            "Enable the proxy Telegram offers, then sign in or register with "
            f"{ctx['phone']} ({ctx['country_name'] or ctx['country_iso'] or 'international'}).",
            "The SMS code goes to the number itself.",
        ],
    }


def close(phone: str) -> dict[str, Any]:
    """Done with this account: end the Telegram running its own profile, close its bridge.

    A Telegram still running on the account's proxy after its bridge closes cannot connect at
    all — it never falls back to a direct dial — so closing the bridge alone was safe, but left
    the window behind. This ends both, and touches no other Telegram (T3).
    """
    closed = sw.close_portable(phone)
    stopped = exit_bridge.stop_bridge(phone)
    return {
        "ok": True,
        "closed": closed["closed"],
        "bridge_stopped": stopped,
        "message": closed["message"],
    }


def _pick_device(adb) -> str | None:
    devices = sw.get_adb_devices()
    online = [d for d in devices if d.get("state") == "device"]
    if online:
        return online[0]["serial"]
    for port in ("127.0.0.1:5555", "127.0.0.1:5556", "127.0.0.1:62001", "127.0.0.1:58526"):
        res = _adb(adb, None, "connect", port, check=False)
        if "connected to" in (res.stdout or "").lower():
            return port
    return None


def _ensure_apk(adb, serial: str) -> None:
    status = sw.get_softwares_status()
    apk = status["android"]["apk_path"]
    if apk:
        _adb(adb, serial, "install", "-r", apk, check=False, timeout=120)


def _adb(adb, serial: str | None, *args: str, check: bool = True, timeout: int = 15):
    cmd = [str(adb)]
    if serial:
        cmd += ["-s", serial]
    cmd += list(args)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, creationflags=flags)
    if check and res.returncode != 0:
        raise ConflictError(
            f"adb {' '.join(args[:2])} failed: {(res.stderr or res.stdout).strip()[:160]}",
            code="tglab.adb_failed",
        )
    return res
