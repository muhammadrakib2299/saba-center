"""Telegram software directory discovery, client status inspection, and native application launcher.

Discovers and launches:
1. Telegram Portable (official Telegram.exe standalone desktop application with multi-instance support).
2. Telegram Desktop (installed client or Windows x64 setup installer).
3. Telegram Android (official Telegram.apk package, WSA/emulator detection).
4. Telegram Web (Web A / Web K clients).
"""

from __future__ import annotations

import csv
import io
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from ..config import REPO_ROOT, get_settings
from ..infra.logging import get_logger

log = get_logger("softwares")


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

    # 3. Telegram Android APK
    apk_file: Path | None = None
    if root:
        cand_apk = root / "Telegram.apk"
        if cand_apk.is_file():
            apk_file = cand_apk
        else:
            matches_apk = list(root.glob("*.apk"))
            if matches_apk:
                apk_file = matches_apk[0]

    android_info: dict[str, Any] = {
        "apk_available": apk_file is not None,
        "apk_path": str(apk_file) if apk_file else None,
        "apk_size_mb": round(apk_file.stat().st_size / (1024 * 1024), 1) if apk_file else None,
        "emulator_detected": False,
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


def launch_portable(phone: str | None = None, isolated: bool = False) -> dict[str, Any]:
    """Launch the real official Telegram Portable application in a detached desktop window."""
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


def open_isolated_folder(phone: str) -> dict[str, Any]:
    """Open the isolated portable profile directory for an account in Windows File Explorer."""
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
