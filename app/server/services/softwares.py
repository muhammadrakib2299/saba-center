"""Telegram software directory discovery, client status inspection, and native application launcher.

Discovers and launches:
1. Telegram Portable (official Telegram.exe standalone desktop application with multi-instance support).
2. Telegram Desktop (installed client or Windows x64 setup installer).
3. Telegram Android (official Telegram.apk package, WSA/emulator detection).
4. Telegram Web (Web A / Web K clients).
"""

from __future__ import annotations

import contextlib
import csv
import io
import os
import shutil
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


def get_softwares_status() -> dict[str, Any]:
    """Inspect and return the availability, paths, versions, and running status of all software."""
    root = _find_softwares_root()
    running_pids = _get_running_telegram_pids()

    # 1. Telegram Portable
    portable_exe: Path | None = None
    if root:
        cand = root / "Telegram-portable" / "Telegram.exe"
        if cand.is_file():
            portable_exe = cand
    if not portable_exe:
        # Check direct sibling or tools
        for p in [
            REPO_ROOT / "tools" / "softwares" / "Telegram-portable" / "Telegram.exe",
            Path(
                r"D:\Saba Center\SB Projects\Saba Master TG-Sell\Softwares\Telegram-portable\Telegram.exe"
            ),
        ]:
            if p.is_file():
                portable_exe = p
                break

    portable_info: dict[str, Any] = {
        "available": portable_exe is not None and portable_exe.is_file(),
        "path": str(portable_exe) if portable_exe else None,
        "version": "7.3.1.0" if portable_exe else None,
        "size_mb": round(portable_exe.stat().st_size / (1024 * 1024), 1) if portable_exe else None,
        "is_running": len(running_pids) > 0,
        "running_pids": running_pids,
    }

    # 2. Telegram Desktop (Installed or Installer)
    installed_exe: Path | None = None
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        localappdata = os.environ.get("LOCALAPPDATA")
        progfiles = os.environ.get("PROGRAMFILES")
        for test_path in [
            Path(appdata) / "Telegram Desktop" / "Telegram.exe" if appdata else None,
            Path(localappdata) / "Programs" / "Telegram Desktop" / "Telegram.exe"
            if localappdata
            else None,
            Path(progfiles) / "Telegram Desktop" / "Telegram.exe" if progfiles else None,
        ]:
            if test_path and test_path.is_file():
                installed_exe = test_path
                break

    installer_exe: Path | None = None
    if root:
        cand_installer = root / "td-setup-win-x64-7.3.1.exe"
        if cand_installer.is_file():
            installer_exe = cand_installer
        else:
            matches = list(root.glob("td-setup*.exe"))
            if matches:
                installer_exe = matches[0]

    desktop_info: dict[str, Any] = {
        "installed": installed_exe is not None,
        "installed_path": str(installed_exe) if installed_exe else None,
        "installer_available": installer_exe is not None,
        "installer_path": str(installer_exe) if installer_exe else None,
        "installer_size_mb": round(installer_exe.stat().st_size / (1024 * 1024), 1)
        if installer_exe
        else None,
        "is_running": len(running_pids) > 0,
    }

    # 3. Telegram Android APK & ADB Runtime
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

    # 4. Telegram Web
    web_info: dict[str, Any] = {
        "available": True,
        "web_a_url": "https://web.telegram.org/a/",
        "web_k_url": "https://web.telegram.org/k/",
    }

    return {
        "softwares_root": str(root) if root else None,
        "portable": portable_info,
        "desktop": desktop_info,
        "android": android_info,
        "web": web_info,
    }


def launch_portable(
    phone: str | None = None, isolated: bool = False, deep_link: str | None = None
) -> dict[str, Any]:
    """Launch the real official Telegram Portable application in a detached desktop window.

    ``deep_link`` is a ``tg://`` URL handed to this instance — TG Lab uses it to deliver the
    account's exit as a credential-free ``tg://socks`` proxy, so the operator enables it with
    one click (``tglab_prepare``).
    """
    device_permissions.require_capability("Browser Automation")
    status = get_softwares_status()
    exe_path_str = status["portable"]["path"]
    if not exe_path_str or not Path(exe_path_str).is_file():
        raise RuntimeError(
            "Telegram Portable executable (Telegram.exe) was not found in the softwares directory."
        )

    exe = Path(exe_path_str)
    args: list[str] = [str(exe), "-many"]

    settings = get_settings()
    workdir_desc = "shared"
    if isolated and phone:
        # Create an isolated per-account profile session folder so accounts never overwrite each other
        workdir = settings.data_dir / "telegram_portable" / phone.strip().lstrip("+")
        workdir.mkdir(parents=True, exist_ok=True)
        args.extend(["-workdir", str(workdir)])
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


def launch_desktop_installer() -> dict[str, Any]:
    """Launch the Telegram Desktop Windows x64 setup installer."""
    device_permissions.require_capability("Command Execution")
    status = get_softwares_status()
    installer_path_str = status["desktop"]["installer_path"]
    if not installer_path_str or not Path(installer_path_str).is_file():
        raise RuntimeError("Telegram Desktop installer was not found in the softwares directory.")

    installer = Path(installer_path_str)
    creationflags = 0
    if sys.platform == "win32":
        creationflags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP

    proc = subprocess.Popen(
        [str(installer)],
        creationflags=creationflags,
        close_fds=True,
    )
    log.info("tglab.desktop_installer_launched", pid=proc.pid, installer=str(installer))
    return {
        "ok": True,
        "pid": proc.pid,
        "path": str(installer),
        "message": f"Telegram Desktop installer started (PID: {proc.pid}).",
    }


def launch_desktop_app(phone: str | None = None) -> dict[str, Any]:
    """Launch installed Telegram Desktop or trigger the tg:// protocol."""
    device_permissions.require_capability("Browser Automation")
    status = get_softwares_status()
    installed_exe = status["desktop"]["installed_path"]

    if installed_exe and Path(installed_exe).is_file():
        args = [str(installed_exe), "-many"]
        creationflags = 0
        if sys.platform == "win32":
            creationflags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        proc = subprocess.Popen(args, creationflags=creationflags, close_fds=True)
        return {
            "ok": True,
            "pid": proc.pid,
            "path": installed_exe,
            "message": f"Installed Telegram Desktop launched (PID: {proc.pid}).",
        }

    # Fallback to deep link protocol
    protocol = (
        f"tg://msg?to=+{phone.strip().lstrip('+')}" if phone else "tg://resolve?domain=telegram"
    )
    if sys.platform == "win32":
        os.startfile(protocol)
        return {"ok": True, "protocol": protocol, "message": f"Triggered protocol: {protocol}"}

    raise RuntimeError(
        "Telegram Desktop is not installed and protocol handler could not be triggered."
    )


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


def launch_android_app(phone: str | None = None, serial: str | None = None) -> dict[str, Any]:
    """Launch the real official Telegram Android application via ADB or interactive emulator."""
    device_permissions.require_capability("Browser Automation")
    status = get_softwares_status()
    apk_path_str = status["android"]["apk_path"]
    if not apk_path_str or not Path(apk_path_str).is_file():
        raise RuntimeError("Telegram.apk was not found in the softwares directory.")

    apk = Path(apk_path_str)
    adb = _find_adb_path()
    scrcpy = _find_scrcpy_path()
    devices = get_adb_devices() if adb else []

    target_serial = serial
    if not target_serial and devices:
        online = [d for d in devices if d["state"] == "device"]
        target_serial = online[0]["serial"] if online else devices[0]["serial"]

    # If no devices attached, attempt quick connect to local emulator ports
    if not target_serial and adb:
        for port in ["127.0.0.1:5555", "127.0.0.1:58526", "127.0.0.1:62001"]:
            try:
                connect_res = subprocess.run(
                    [str(adb), "connect", port],
                    capture_output=True,
                    text=True,
                    timeout=2,
                )
                if "connected to" in connect_res.stdout.lower():
                    devices = get_adb_devices()
                    if devices:
                        online = [d for d in devices if d["state"] == "device"]
                        target_serial = online[0]["serial"] if online else devices[0]["serial"]
                        break
            except Exception:
                pass

    # 1. Connected Device/Emulator Flow
    if target_serial and adb:
        log.info("tglab.adb_installing_apk", serial=target_serial, apk=str(apk))
        install_res = subprocess.run(
            [str(adb), "-s", target_serial, "install", "-r", str(apk)],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )

        cmd_launch = [
            str(adb),
            "-s",
            target_serial,
            "shell",
            "monkey",
            "-p",
            "org.telegram.messenger",
            "-c",
            "android.intent.category.LAUNCHER",
            "1",
        ]
        subprocess.run(cmd_launch, capture_output=True, text=True, check=False, timeout=10)

        # Launch scrcpy interactive mirroring
        scrcpy_launched = False
        if scrcpy:
            creationflags = (
                subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
                if sys.platform == "win32"
                else 0
            )
            clean_phone = phone.strip().lstrip("+") if phone else "Studio"
            title = f"Telegram Android (+{clean_phone})"
            scrcpy_proc = subprocess.Popen(
                [str(scrcpy), "-s", target_serial, "--window-title", title],
                creationflags=creationflags,
                close_fds=True,
            )
            scrcpy_launched = True
            log.info("tglab.scrcpy_launched", pid=scrcpy_proc.pid, serial=target_serial)

        return {
            "ok": True,
            "mode": "device",
            "serial": target_serial,
            "installed": "Success" in install_res.stdout,
            "scrcpy_active": scrcpy_launched,
            "message": f"Telegram Android APK installed and launched on '{target_serial}'"
            + (" with real-time screen mirror." if scrcpy_launched else "."),
        }

    # 2. Check for installed Emulators on machine
    emulator_found = None
    if sys.platform == "win32":
        for cand in [
            Path(r"C:\LDPlayer\LDPlayer9\dnplayer.exe"),
            Path(r"D:\LDPlayer\LDPlayer9\dnplayer.exe"),
            Path(r"C:\Program Files\BlueStacks_nxt\HD-Player.exe"),
            Path(r"C:\Program Files\Nox\bin\Nox.exe"),
            Path(r"C:\Program Files\Microvirt\MEmu\MEmu.exe"),
        ]:
            if cand.is_file():
                emulator_found = cand
                break

    if emulator_found:
        creationflags = (
            subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
            if sys.platform == "win32"
            else 0
        )
        proc = subprocess.Popen([str(emulator_found)], creationflags=creationflags, close_fds=True)
        return {
            "ok": True,
            "mode": "emulator_launched",
            "path": str(emulator_found),
            "pid": proc.pid,
            "message": f"Launched Android Emulator ({emulator_found.name}). Once ready, click 'Launch Android App' to stream.",
        }

    # 3. If no active device or emulator, return clear instructions
    return {
        "ok": False,
        "mode": "awaiting_device",
        "message": "No active Android device or emulator detected. Connect your device via USB/Wi-Fi or click 'Install / Launch LDPlayer 9 Emulator' below.",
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
    settings = get_settings()
    clean_phone = phone.strip().lstrip("+")
    workdir = settings.data_dir / "telegram_portable" / clean_phone
    workdir.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        subprocess.Popen(["explorer.exe", str(workdir)])
        return {
            "ok": True,
            "path": str(workdir),
            "message": f"Opened profile directory for +{clean_phone} in File Explorer.",
        }
    return {"ok": True, "path": str(workdir)}


def kill_telegram_processes() -> dict[str, Any]:
    """Terminate running Telegram.exe processes."""
    device_permissions.require_capability("Process Control")
    pids = _get_running_telegram_pids()
    killed = 0
    if sys.platform == "win32" and pids:
        try:
            subprocess.run(
                ["taskkill", "/F", "/IM", "Telegram.exe"],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            killed = len(pids)
        except Exception:
            pass
    return {
        "ok": True,
        "killed_count": killed,
        "message": f"Terminated {killed} running Telegram process(es)."
        if killed
        else "No running Telegram processes found.",
    }
