"""Telegram software directory discovery, client status inspection, and native application launcher.

What TG Lab opens, and only through the account's exit (``tglab_prepare``):

1. Telegram Portable (official Telegram.exe standalone desktop application with multi-instance
   support), always in the account's **own** profile — ``data/telegram_portable/<phone>``.
2. Telegram Android (official Telegram.apk package, in an emulator or on a device over ADB).

Gone on 2026-10-20 (``docs/TODO.md``, the TG Lab review, T2): a Portable launch in the *shared*
profile with no proxy, the operator's own installed Telegram Desktop, Android's *open blank*, and
the Telegram Web panel's mock sign-in. Each was a Telegram dialling from this machine's own IP.
"""

from __future__ import annotations

import contextlib
import csv
import io
import os
import re
import shutil
import signal
import subprocess
import sys
from pathlib import Path
from typing import Any

from ..config import REPO_ROOT, get_settings
from ..infra.logging import get_logger
from . import device_permissions

log = get_logger("softwares")


def _find_adb_path() -> Path | None:
    """Find adb.exe in tools/platform-tools, WinGet packages, or system PATH."""
    candidates: list[Path] = [
        REPO_ROOT / "tools" / "platform-tools" / "adb.exe",
        REPO_ROOT / "tools" / "adb" / "adb.exe",
    ]
    if sys.platform == "win32":
        localappdata = os.environ.get("LOCALAPPDATA", "")
        if localappdata:
            candidates.append(
                Path(localappdata)
                / "Microsoft"
                / "WinGet"
                / "Packages"
                / "Google.PlatformTools_Microsoft.Winget.Source_8wekyb3d8bbwe"
                / "platform-tools"
                / "adb.exe"
            )
            candidates.append(Path(localappdata) / "Android" / "Sdk" / "platform-tools" / "adb.exe")
    for c in candidates:
        if c.is_file():
            return c
    which_adb = shutil.which("adb")
    if which_adb:
        return Path(which_adb)
    return None


def _find_scrcpy_path() -> Path | None:
    """Find scrcpy.exe in tools/scrcpy, WinGet packages, or system PATH."""
    candidates: list[Path] = [
        REPO_ROOT / "tools" / "scrcpy" / "scrcpy.exe",
    ]
    if sys.platform == "win32":
        localappdata = os.environ.get("LOCALAPPDATA", "")
        if localappdata:
            candidates.append(
                Path(localappdata)
                / "Microsoft"
                / "WinGet"
                / "Packages"
                / "Genymobile.scrcpy_Microsoft.Winget.Source_8wekyb3d8bbwe"
                / "scrcpy-win64-v4.1"
                / "scrcpy.exe"
            )
    for c in candidates:
        if c.is_file():
            return c
    which_scrcpy = shutil.which("scrcpy")
    if which_scrcpy:
        return Path(which_scrcpy)
    return None


def get_adb_devices() -> list[dict[str, str]]:
    """List connected Android devices and emulators via ADB."""
    device_permissions.require_capability("Process Monitoring")
    adb = _find_adb_path()
    if not adb:
        return []
    try:
        res = subprocess.run(
            [str(adb), "devices", "-l"],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
        devices: list[dict[str, str]] = []
        for line in res.stdout.splitlines():
            line = line.strip()
            if not line or line.startswith("List of devices") or line.startswith("*"):
                continue
            parts = line.split()
            if len(parts) >= 2:
                serial = parts[0]
                state = parts[1]
                extra = " ".join(parts[2:])
                model = ""
                product = ""
                for p in parts[2:]:
                    if p.startswith("model:"):
                        model = p.split(":", 1)[1]
                    elif p.startswith("product:"):
                        product = p.split(":", 1)[1]
                devices.append(
                    {
                        "serial": serial,
                        "state": state,
                        "model": model or serial,
                        "product": product,
                        "raw": extra,
                    }
                )
        return devices
    except Exception as exc:
        log.warning("tglab.adb_devices_failed", error=str(exc))
        return []


def connect_adb(address: str) -> dict[str, Any]:
    """Connect to a wireless ADB or emulator address (e.g. 127.0.0.1:5555)."""
    device_permissions.require_capability("Process Control")
    adb = _find_adb_path()
    if not adb:
        raise RuntimeError("ADB executable is not available.")
    clean_addr = address.strip()
    if not clean_addr:
        raise ValueError("Address is required.")
    res = subprocess.run(
        [str(adb), "connect", clean_addr],
        capture_output=True,
        text=True,
        check=False,
        timeout=10,
    )
    return {
        "ok": res.returncode == 0,
        "address": clean_addr,
        "output": res.stdout.strip() or res.stderr.strip(),
        "devices": get_adb_devices(),
    }


def _find_softwares_root() -> Path | None:
    """Locate the Softwares directory containing Telegram binaries and packages."""
    settings = get_settings()
    candidates: list[Path] = []

    if settings.softwares_dir:
        candidates.append(Path(settings.softwares_dir))

    # Project tools junction or local directory
    candidates.append(REPO_ROOT / "tools" / "softwares")
    candidates.append(REPO_ROOT / "softwares")

    # Canonical project sibling directory
    candidates.append(Path(r"D:\Saba Center\SB Projects\Saba Master TG-Sell\Softwares"))

    for path in candidates:
        if path.is_dir():
            return path
    return None


def _get_running_telegram_pids() -> list[int]:
    """Return list of running process IDs for Telegram.exe."""
    if sys.platform != "win32":
        return []
    try:
        out = subprocess.check_output(
            ["tasklist", "/FI", "IMAGENAME eq Telegram.exe", "/FO", "CSV"],
            text=True,
            stderr=subprocess.DEVNULL,
        )
        pids: list[int] = []
        reader = csv.reader(io.StringIO(out))
        for row in reader:
            if len(row) >= 2 and row[0].lower() == "telegram.exe":
                try:
                    pids.append(int(row[1]))
                except ValueError:
                    continue
        return pids
    except Exception:
        return []


def _read_pe_file_version(path: Path) -> str | None:
    """Read Windows PE Product/File Version string via PowerShell if on Windows."""
    if sys.platform != "win32" or not path.is_file():
        return None
    try:
        cmd = f"(Get-Item '{path}').VersionInfo.ProductVersion"
        res = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", cmd],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=2,
        ).strip()
        return res or None
    except Exception:
        return None


def portable_exe() -> Path | None:
    """Telegram Portable's ``Telegram.exe``, found without asking the system anything else."""
    root = _find_softwares_root()
    candidates = [root / "Telegram-portable" / "Telegram.exe"] if root else []
    candidates += [
        REPO_ROOT / "tools" / "softwares" / "Telegram-portable" / "Telegram.exe",
        Path(
            r"D:\Saba Center\SB Projects\Saba Master TG-Sell\Softwares\Telegram-portable\Telegram.exe"
        ),
    ]
    return next((path for path in candidates if path.is_file()), None)


def portable_profile(phone: str) -> Path:
    """The account's own Telegram Portable profile — the one ``-workdir`` it is ever given."""
    return get_settings().data_dir / "telegram_portable" / phone.strip().lstrip("+")


def get_softwares_status() -> dict[str, Any]:
    """Inspect and return the availability, paths, versions, and running status of all software."""
    root = _find_softwares_root()
    running_pids = _get_running_telegram_pids()

    # 1. Telegram Portable
    exe = portable_exe()
    portable_info: dict[str, Any] = {
        "available": exe is not None,
        "path": str(exe) if exe else None,
        "version": "7.3.1.0" if exe else None,
        "size_mb": round(exe.stat().st_size / (1024 * 1024), 1) if exe else None,
        "is_running": len(running_pids) > 0,
        "running_pids": running_pids,
    }

    # 2. Telegram Android APK & ADB Runtime
    apk_file: Path | None = None
    if root:
        cand_apk = root / "Telegram.apk"
        if cand_apk.is_file():
            apk_file = cand_apk
        else:
            matches_apk = list(root.glob("*.apk"))
            if matches_apk:
                apk_file = matches_apk[0]

    adb_path = _find_adb_path()
    scrcpy_path = _find_scrcpy_path()
    adb_devices = get_adb_devices() if adb_path else []
    ldplayer_setup = root / "ldplayer9_setup.exe" if root else None

    android_info: dict[str, Any] = {
        "apk_available": apk_file is not None,
        "apk_path": str(apk_file) if apk_file else None,
        "apk_size_mb": round(apk_file.stat().st_size / (1024 * 1024), 1) if apk_file else None,
        "adb_available": adb_path is not None,
        "adb_path": str(adb_path) if adb_path else None,
        "scrcpy_available": scrcpy_path is not None,
        "scrcpy_path": str(scrcpy_path) if scrcpy_path else None,
        "devices": adb_devices,
        "devices_count": len(adb_devices),
        "emulator_detected": len(adb_devices) > 0,
        "emulator_installer_available": ldplayer_setup is not None and ldplayer_setup.is_file(),
    }

    return {
        "softwares_root": str(root) if root else None,
        "portable": portable_info,
        "android": android_info,
    }


def launch_portable(phone: str, *, deep_link: str | None = None) -> dict[str, Any]:
    """Launch the real official Telegram Portable in **this account's own profile**.

    There is no shared-profile launch any more: the folder beside ``Telegram.exe`` is nobody's,
    and a Telegram started in it had no proxy at all (T2). ``deep_link`` is a ``tg://`` URL
    handed to this instance — TG Lab uses it to deliver the account's exit as a credential-free
    ``tg://socks`` proxy, so the operator enables it with one click (``tglab_prepare``).
    """
    device_permissions.require_capability("Browser Automation")
    exe = portable_exe()
    if exe is None:
        raise RuntimeError(
            "Telegram Portable executable (Telegram.exe) was not found in the softwares directory."
        )

    # The account's own folder, so accounts never overwrite each other and no two share one.
    workdir = portable_profile(phone)
    workdir.mkdir(parents=True, exist_ok=True)
    args: list[str] = [str(exe), "-many", "-workdir", str(workdir)]
    workdir_desc = f"isolated ({workdir.name})"

    # A `--` separator, then the URL: Telegram Desktop reads the trailing `tg://` argument and
    # opens it in this instance (here, the add-proxy prompt for the account's exit).
    if deep_link:
        args.extend(["--", deep_link])

    creationflags = 0
    if sys.platform == "win32":
        creationflags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP

    proc = subprocess.Popen(
        args,
        creationflags=creationflags,
        close_fds=True,
    )
    log.info("tglab.portable_launched", pid=proc.pid, exe=str(exe), mode=workdir_desc)
    return {
        "ok": True,
        "pid": proc.pid,
        "mode": workdir_desc,
        "path": str(exe),
        "message": f"Telegram Portable launched successfully (PID: {proc.pid}, mode: {workdir_desc}).",
    }


def reveal_softwares_folder() -> dict[str, Any]:
    """Open the Softwares directory in Windows File Explorer."""
    root = _find_softwares_root()
    if not root:
        raise RuntimeError("Softwares directory not found.")

    if sys.platform == "win32":
        subprocess.Popen(["explorer.exe", str(root)])
        return {
            "ok": True,
            "path": str(root),
            "message": "Opened Softwares folder in File Explorer.",
        }

    return {"ok": True, "path": str(root)}


def reveal_apk() -> dict[str, Any]:
    """Highlight Telegram.apk in Windows File Explorer."""
    status = get_softwares_status()
    apk_path = status["android"]["apk_path"]
    if not apk_path or not Path(apk_path).is_file():
        raise RuntimeError("Telegram.apk was not found in the softwares directory.")

    if sys.platform == "win32":
        subprocess.Popen(["explorer.exe", f"/select,{apk_path}"])
        return {
            "ok": True,
            "path": apk_path,
            "message": "Highlighted Telegram.apk in File Explorer.",
        }

    return {"ok": True, "path": apk_path}


#: Where the Android emulators this stock is worked on install themselves.
_EMULATORS = (
    Path(r"C:\LDPlayer\LDPlayer9\dnplayer.exe"),
    Path(r"D:\LDPlayer\LDPlayer9\dnplayer.exe"),
    Path(r"C:\Program Files\BlueStacks_nxt\HD-Player.exe"),
    Path(r"C:\Program Files\Nox\bin\Nox.exe"),
    Path(r"C:\Program Files\Microvirt\MEmu\MEmu.exe"),
)


def start_emulator() -> dict[str, Any]:
    """Start an Android emulator installed on this machine, for *Open through exit* to use.

    The emulator only — never Telegram in it. The app is opened by ``tglab_prepare``, behind the
    account's bridge. Android's *open blank* used to install and launch it here with no exit at
    all (``docs/TODO.md``, the TG Lab review, T2).
    """
    device_permissions.require_capability("Browser Automation")
    found = [path for path in _EMULATORS if path.is_file()] if sys.platform == "win32" else []
    if not found:
        return {
            "ok": False,
            "mode": "no_emulator",
            "message": "No Android emulator is installed here. Install LDPlayer 9, or connect a "
            "device over USB or Wi-Fi.",
        }
    emulator = found[0]
    creationflags = (
        subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        if sys.platform == "win32"
        else 0
    )
    proc = subprocess.Popen([str(emulator)], creationflags=creationflags, close_fds=True)
    log.info("tglab.emulator_started", pid=proc.pid, path=str(emulator))
    return {
        "ok": True,
        "mode": "emulator_started",
        "path": str(emulator),
        "pid": proc.pid,
        "message": f"Started {emulator.name}. When it has booted, use Open through exit.",
    }


def launch_scrcpy(serial: str | None = None, phone: str | None = None) -> dict[str, Any]:
    """Launch scrcpy screen mirroring for connected Android device/emulator."""
    device_permissions.require_capability("Command Execution")
    scrcpy = _find_scrcpy_path()
    if not scrcpy:
        raise RuntimeError("scrcpy is not available in tools/scrcpy or system PATH.")

    devices = get_adb_devices()
    target_serial = serial
    if not target_serial and devices:
        target_serial = devices[0]["serial"]

    args = [str(scrcpy)]
    if target_serial:
        args.extend(["-s", target_serial])
    clean_phone = phone.strip().lstrip("+") if phone else "Real App"
    args.extend(["--window-title", f"Telegram Android (+{clean_phone})"])

    creationflags = (
        subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        if sys.platform == "win32"
        else 0
    )
    proc = subprocess.Popen(args, creationflags=creationflags, close_fds=True)
    return {
        "ok": True,
        "pid": proc.pid,
        "serial": target_serial,
        "message": f"scrcpy live mirror started (PID: {proc.pid}, target: {target_serial or 'default'}).",
    }


def install_telegram_apk(serial: str | None = None) -> dict[str, Any]:
    """Sideload and install tools/softwares/Telegram.apk via ADB."""
    device_permissions.require_capability("Command Execution")
    status = get_softwares_status()
    apk_path_str = status["android"]["apk_path"]
    if not apk_path_str or not Path(apk_path_str).is_file():
        raise RuntimeError("Telegram.apk was not found in the softwares directory.")

    adb = _find_adb_path()
    if not adb:
        raise RuntimeError("ADB is not available.")

    devices = get_adb_devices()
    target_serial = serial
    if not target_serial and devices:
        target_serial = devices[0]["serial"]
    if not target_serial:
        raise RuntimeError("No connected Android device or emulator detected in ADB.")

    cmd = [str(adb), "-s", target_serial, "install", "-r", str(apk_path_str)]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=90)
    return {
        "ok": "Success" in res.stdout,
        "serial": target_serial,
        "output": res.stdout.strip() or res.stderr.strip(),
        "message": f"APK installation {'completed successfully' if 'Success' in res.stdout else 'failed'}.",
    }


def inject_adb_text(text: str, serial: str | None = None) -> dict[str, Any]:
    """Type text directly into the focused field on the Android device via ADB."""
    device_permissions.require_capability("Process Control")
    adb = _find_adb_path()
    if not adb:
        raise RuntimeError("ADB is not available.")

    devices = get_adb_devices()
    target_serial = serial
    if not target_serial and devices:
        target_serial = devices[0]["serial"]
    if not target_serial:
        raise RuntimeError("No Android device connected to ADB.")

    clean_text = (
        text.replace(" ", "%s")
        .replace("&", "\\&")
        .replace("<", "\\<")
        .replace(">", "\\>")
        .replace('"', '\\"')
        .replace("'", "\\'")
    )
    cmd = [str(adb), "-s", target_serial, "shell", "input", "text", clean_text]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=5)
    return {
        "ok": res.returncode == 0,
        "text": text,
        "serial": target_serial,
        "message": f"Sent input text to device '{target_serial}'.",
    }


def launch_emulator_installer() -> dict[str, Any]:
    """Launch the Android emulator setup installer from tools/softwares."""
    device_permissions.require_capability("Command Execution")
    root = _find_softwares_root()
    setup_exe = (root / "ldplayer9_setup.exe") if root else None
    if not setup_exe or not setup_exe.is_file():
        raise RuntimeError("Emulator setup installer was not found in tools/softwares.")

    if sys.platform == "win32":
        import ctypes

        ret = ctypes.windll.shell32.ShellExecuteW(None, "runas", str(setup_exe), None, None, 1)
        if ret <= 32:
            with contextlib.suppress(Exception):
                subprocess.Popen([str(setup_exe)], shell=True)
    return {
        "ok": True,
        "path": str(setup_exe),
        "message": "LDPlayer 9 setup installer started. Follow on-screen prompts.",
    }


def open_isolated_folder(phone: str) -> dict[str, Any]:
    """Open the isolated portable profile directory for an account in Windows File Explorer."""
    device_permissions.require_capability("Browser Profile Access")
    clean_phone = phone.strip().lstrip("+")
    workdir = portable_profile(clean_phone)
    workdir.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        subprocess.Popen(["explorer.exe", str(workdir)])
        return {
            "ok": True,
            "path": str(workdir),
            "message": f"Opened profile directory for +{clean_phone} in File Explorer.",
        }
    return {"ok": True, "path": str(workdir)}


#: ``-workdir <folder>`` in a Telegram command line — quoted when the folder has a space in it.
_WORKDIR = re.compile(r'-workdir\s+(?:"([^"]+)"|(\S+))', re.IGNORECASE)


def _telegram_processes() -> list[tuple[int, str]]:
    """Every running ``Telegram.exe`` with its command line. Asked on demand — not on a poll.

    ``tasklist`` gives no command line, and the command line is the only thing that says which
    profile — so which account — a Telegram is running.
    """
    if sys.platform != "win32":
        return []
    script = (
        "Get-CimInstance Win32_Process -Filter \"Name='Telegram.exe'\" | "
        'ForEach-Object { "$($_.ProcessId)`t$($_.CommandLine)" }'
    )
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
    except Exception as exc:
        log.warning("tglab.process_list_failed", error=str(exc)[:120])
        return []
    found: list[tuple[int, str]] = []
    for line in out.splitlines():
        pid, _tab, command = line.partition("\t")
        if pid.strip().isdigit():
            found.append((int(pid), command))
    return found


def _same_folder(a: str, b: str) -> bool:
    def norm(path: str) -> str:
        return os.path.normcase(os.path.normpath(os.path.abspath(path)))

    return norm(a) == norm(b)


def _terminate(pid: int) -> None:
    with contextlib.suppress(OSError):
        os.kill(pid, signal.SIGTERM)  # TerminateProcess on Windows


def close_portable(phone: str) -> dict[str, Any]:
    """End the Telegram Portable running **this account's** profile — and nothing else.

    *Kill Telegram* ran ``taskkill /F /IM Telegram.exe``: the operator's own Telegram and every
    other account's window went with the one it meant to close (``docs/TODO.md``, the TG Lab
    review, T3). A Telegram belongs to an account by its ``-workdir``; only that one is ended.
    """
    device_permissions.require_capability("Process Control")
    mine = str(portable_profile(phone))
    pids = [
        pid
        for pid, command in _telegram_processes()
        if (match := _WORKDIR.search(command))
        and _same_folder(match.group(1) or match.group(2), mine)
    ]
    for pid in pids:
        _terminate(pid)
    log.info("tglab.portable_closed", phone=phone, closed=len(pids))
    return {
        "ok": True,
        "closed": len(pids),
        "message": f"Closed this account's Telegram ({len(pids)} process(es))."
        if pids
        else "This account's Telegram is not running.",
    }
