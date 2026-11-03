"""Prepare a real Telegram client for one account, routed through that account's exit.

The operator picks an account in TG Lab and opens it in a **real** Telegram — Portable on the
desktop, or the Android app in an emulator — to register or sign in by hand. "Prepare" means:
start the account's loopback exit bridge (``exit_bridge``), point the client at it so every
connection leaves through the account's own exit, and hand the operator the account's own
details (phone, country, the device the sidecar recorded) so the sign-in matches the number.

It never loads an existing session into the GUI and never dials direct: the bridge refuses to
exist without an exit, so a prepared client is always behind one. The sign-in itself is the
operator's. For an account already in stock the code arrives in the account's own service chat,
which TG Lab's *Live OTP* reads through the same exit; a fresh number's comes by SMS.

**One click, not ten** (2026-10-20, ``docs/TODO.md``, the TG Lab review, T5). The bridge's port is
the account's for good, so a Portable profile that has used it has the proxy saved — it is opened
without the deep link, and Telegram asks nothing. The profile says whether the account is signed
in there already. Android gets the APK only when it is missing or older than the bundle's.
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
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

#: The device each account's Android bridge was reversed onto, so *Close* can take the port back.
_android_serials: dict[str, str] = {}
_serials_lock = threading.Lock()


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


def _where(ctx: dict[str, Any]) -> str:
    return ctx["country_name"] or ctx["country_iso"] or "international"


def signed_in_here(phone: str) -> bool:
    """Is the account signed in in its own Portable profile?

    Telegram Desktop writes ``tdata/D877F783D5D3EF8C/maps`` for a signed-in account — the folder
    is the first account's, the file the map of what it stores — and not before. Read from the
    profile on disk, so it holds across restarts and needs no running Telegram.
    """
    return (sw.portable_profile(phone) / "tdata" / "D877F783D5D3EF8C" / "maps").is_file()


def _proxy_saved_in_profile(phone: str, packet: dict[str, object]) -> bool:
    """The proxy on this port is saved in the account's profile: its Telegram has carried a
    connection through the bridge on it (``proxy_confirmed``), and the profile it was saved in is
    still there. A profile deleted since would start with no proxy at all — direct — so it is
    handed the proxy again."""
    settings = sw.portable_profile(phone) / "tdata" / "settingss"
    return bool(packet.get("proxy_confirmed")) and settings.is_file()


def prepare_portable(phone: str, *, resend_proxy: bool = False) -> dict[str, Any]:
    """Open Telegram Portable in the account's own profile, behind the account's exit.

    The exit is delivered as a credential-free ``tg://socks`` deep link pointing at the loopback
    bridge, so the operator enables it with one click and never sees — or types — the exit's
    password. Once the profile has the proxy (its Telegram has used it on this port, which no
    longer moves) it is opened without the link: Telegram connects through the saved proxy from
    its first packet and asks nothing. ``resend_proxy`` hands it again whatever the record says —
    *Send the proxy again*, for a Telegram whose proxy was switched off by hand.
    """
    ctx = _account_context(phone)
    packet = exit_bridge.start_bridge(phone, "portable")  # refuses, loudly, without an exit
    hand = resend_proxy or not _proxy_saved_in_profile(phone, packet)
    launched = sw.launch_portable(phone, deep_link=str(packet["socks_url"]) if hand else None)
    signed_in = signed_in_here(phone)
    relaunched = int(launched.get("relaunched") or 0)
    log.info(
        "tglab.prepared_portable",
        phone=phone,
        bridge_port=packet["port"],
        proxy_handed=hand,
        signed_in_here=signed_in,
        relaunched=relaunched,
    )
    steps = [
        "This account's Telegram was already open: it was closed and reopened in its own "
        "profile, so there is one — not two on the same data."
        if relaunched
        else "Telegram Portable opened in this account's own profile."
    ]
    if hand:
        steps.append(
            "When it asks, enable the proxy it was handed — every connection then leaves "
            "through this account's exit."
        )
    else:
        steps.append(
            "It already has this account's proxy saved, so it connects through the exit "
            "without asking."
        )
    steps.append(
        "It is signed in here already — nothing to sign in."
        if signed_in
        else f"Sign in with {ctx['phone']} ({_where(ctx)}). The code arrives in Live OTP below."
    )
    return {
        "ok": True,
        "client": "portable",
        "account": ctx,
        "bridge": packet,
        "launch": launched,
        "proxy_handed": hand,
        "signed_in_here": signed_in,
        "relaunched": relaunched,
        "steps": steps,
    }


def prepare_android(phone: str, serial: str | None = None) -> dict[str, Any]:
    """Prepare the Android Telegram in an emulator/device for this account, behind its exit.

    ``adb reverse`` maps the device's ``127.0.0.1:<port>`` back to the host's bridge, so the
    deep link routes the emulator through the account's exit with nothing exposed on the LAN.
    The link is sent every time: Android's Telegram keeps **one** proxy for every account in it,
    so each open has to switch it to this account's.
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
    if not target and sw.find_emulator() is not None:
        # Nothing attached, and the emulator is installed: start it and wait for it, rather than
        # send the operator off to start it by hand — Open is the one click.
        sw.start_emulator()
        target = _wait_for_device(adb, EMULATOR_BOOT_S)
    if not target:
        raise ConflictError(
            "No Android device or emulator is connected"
            + (
                f" — the emulator was started and did not come up within {EMULATOR_BOOT_S} s. "
                "Open again once it has booted."
                if sw.find_emulator() is not None
                else ". Use *Download and install LDPlayer 9* on this page (or set "
                "TGSELL_TOOLS_EMULATOR=true so the next start sets it up), or connect a device."
            ),
            code="tglab.no_device",
        )

    ctx = _account_context(phone)
    packet = exit_bridge.start_bridge(phone, "android")  # loopback; refuses without an exit
    port = int(packet["port"])

    # The device's own localhost:<port> now reaches the host bridge — no LAN exposure.
    _adb(adb, target, "reverse", f"tcp:{port}", f"tcp:{port}")
    with _serials_lock:
        _android_serials[phone] = target
    apk = _ensure_apk(adb, target)
    # Add + offer to enable the proxy (credential-free: the bridge needs none). Quoted for the
    # device's shell: `adb shell` hands the line to `sh` as is, so an unquoted `&` backgrounded
    # `am start` and `port=NNNN` became a shell assignment — Telegram got a link with no port,
    # offered no proxy, and this still reported the proxy handed.
    _adb(
        adb,
        target,
        "shell",
        "am",
        "start",
        "-a",
        "android.intent.action.VIEW",
        "-d",
        sw.shell_quote(f"tg://socks?server=127.0.0.1&port={port}"),
    )
    log.info(
        "tglab.prepared_android", phone=phone, serial=target, bridge_port=port, apk=apk["action"]
    )
    return {
        "ok": True,
        "client": "android",
        "serial": target,
        "account": ctx,
        "bridge": {**packet, "host": "127.0.0.1 (via adb reverse)"},
        "apk": apk,
        "proxy_handed": True,
        "signed_in_here": False,
        "steps": [
            f"Telegram is set up on {target}, routed through this account's exit.",
            f"Enable the proxy Telegram offers, then sign in with {ctx['phone']} "
            f"({_where(ctx)}). The code arrives in Live OTP below.",
        ],
    }


def known_account(phone: str) -> str:
    """The number as the account's row has it — or a refusal, for a string that is not an
    account's. ``close`` and *Open profile folder* took any string and handed it to the profile
    path (``..`` reached the data folder); now they look the account up as ``prepare_*`` does."""
    with session_scope() as session:
        return get_account(session, phone.strip().lstrip("+")).phone


def open_profile_folder(phone: str) -> dict[str, Any]:
    """Open the account's own Portable profile folder in Explorer — for an account that exists."""
    return sw.open_isolated_folder(known_account(phone))


def close(phone: str) -> dict[str, Any]:
    """Done with this account: end the Telegram running its own profile, close its bridges, and
    take the Android port back from the device it was reversed onto.

    A Telegram still running on the account's proxy after its bridge closes cannot connect at
    all — it never falls back to a direct dial — so closing the bridge alone was safe, but left
    the window behind. This ends both, and touches no other Telegram (T3).
    """
    phone = known_account(phone)
    closed = sw.close_portable(phone)
    android = exit_bridge.status(phone)["android"]
    with _serials_lock:
        serial = _android_serials.pop(phone, None)
    adb = sw._find_adb_path()
    if serial and adb and android.get("port"):
        _adb(adb, serial, "reverse", "--remove", f"tcp:{android['port']}", check=False)
    stopped = exit_bridge.stop_bridge(phone)
    return {
        "ok": True,
        "closed": closed["closed"],
        "bridge_stopped": stopped,
        "message": closed["message"],
    }


def client_status(phone: str) -> dict[str, Any]:
    """What TG Lab shows for one account, cheaply — the page asks every couple of seconds.

    The bridges' own counts (``exit_bridge.status``) are the *connected through the exit* light;
    the profile on disk says whether it is signed in there. No process list, no adb.
    """
    profile = sw.portable_profile(phone)
    bridges = exit_bridge.status(phone)
    with _serials_lock:
        serial = _android_serials.get(phone)
    return {
        "phone": phone,
        "portable": {
            **bridges["portable"],
            "profile": (profile / "tdata").is_dir(),
            "signed_in_here": signed_in_here(phone),
        },
        "android": {**bridges["android"], "serial": serial},
    }


#: How long Open on Android waits for an emulator it started to show up on ADB. LDPlayer boots in
#: 20–60 s on an ordinary PC; the first boot after an install takes longer.
EMULATOR_BOOT_S = 150


def _wait_for_device(adb, seconds: int) -> str | None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        found = _pick_device(adb)
        if found:
            return found
        time.sleep(3)
    return None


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


def _installed_version(adb, serial: str, package: str) -> int | None:
    """The ``versionCode`` of ``package`` on the device, or ``None`` when it is not installed."""
    res = _adb(
        adb,
        serial,
        "shell",
        "pm",
        "list",
        "packages",
        "--show-versioncode",
        sw.shell_quote(package),  # read from an APK's manifest: data, for the device's shell
        check=False,
    )
    for line in (res.stdout or "").splitlines():
        fields = dict(
            part.split(":", 1) for part in line.strip().split() if ":" in part
        )  # package:<name> versionCode:<n>
        if fields.get("package") == package:
            code = fields.get("versionCode", "")
            return int(code) if code.isdigit() else 0
    return None


def _ensure_apk(adb, serial: str) -> dict[str, Any]:
    """Install the bundle's Telegram only when the device lacks it or has an older one.

    It was ``adb install -r`` on every open: 79 MB pushed and reinstalled, 20–60 s, to open an app
    that was already there. The APK's own manifest says which package and version it is; the
    device says what it has. An APK whose manifest cannot be read is installed, as before.
    """
    apk = sw.apk_path()
    if apk is None:
        return {"action": "none", "detail": "no Telegram APK in the softwares folder"}
    manifest = sw.apk_manifest(apk)
    if manifest is None:
        _adb(adb, serial, "install", "-r", str(apk), check=False, timeout=120)
        return {"action": "installed", "version": None}
    package, code, name = manifest
    have = _installed_version(adb, serial, package)
    if have is not None and have >= code:
        return {"action": "kept", "version": name, "package": package}
    _adb(adb, serial, "install", "-r", str(apk), check=False, timeout=120)
    return {
        "action": "installed" if have is None else "updated",
        "version": name,
        "package": package,
    }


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
