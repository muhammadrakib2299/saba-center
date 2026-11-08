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
import os
import re
import shutil
import signal
import struct
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path
from typing import Any

from ..config import REPO_ROOT, get_settings
from ..domain.errors import ValidationError
from ..infra.logging import get_logger
from ..infra.shell import powershell_exe
from . import device_permissions

log = get_logger("softwares")


def shell_quote(text: str) -> str:
    """``text`` as one word for the device's ``sh`` — what every ``adb shell`` argument that
    carries operator- or account-shaped data goes through.

    ``adb shell`` joins its arguments with spaces and hands the line to the device's shell
    unescaped, so a ``&`` in a deep link backgrounded the command and ``port=NNNN`` became a
    shell assignment, and a 2FA password with ``$``, ``;`` or ``(`` was mangled or run. POSIX
    single quotes keep everything literal; an embedded ``'`` closes, escapes and reopens them.
    """
    return "'" + text.replace("'", "'\\''") + "'"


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


def _read_pe_file_version(path: Path) -> str | None:
    """Read Windows PE Product/File Version string via PowerShell if on Windows."""
    if sys.platform != "win32" or not path.is_file():
        return None
    shell = powershell_exe()
    if shell is None:
        return None
    try:
        cmd = f"(Get-Item '{path}').VersionInfo.ProductVersion"
        res = subprocess.check_output(
            [shell, "-NoProfile", "-Command", cmd],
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
    """The account's own Telegram Portable profile — the one ``-workdir`` it is ever given.

    A phone number and nothing else: the folder is pruned and, for a sold account, removed, so
    the name under ``telegram_portable`` must never be able to point anywhere else (``..``).
    """
    digits = phone.strip().lstrip("+")
    if not digits.isdigit():
        raise ValidationError(f"{phone!r} is not a phone number.")
    return get_settings().data_dir / "telegram_portable" / digits


def apk_path() -> Path | None:
    """The Telegram APK in the softwares folder — ``Telegram.apk``, else the first ``*.apk``."""
    root = _find_softwares_root()
    if root is None:
        return None
    named = root / "Telegram.apk"
    if named.is_file():
        return named
    return next(iter(sorted(root.glob("*.apk"))), None)


#: ``(path, size, mtime) → (package, versionCode, versionName)`` — an APK is read once.
_manifests: dict[tuple[str, int, float], tuple[str, int, str] | None] = {}


def apk_manifest(path: Path) -> tuple[str, int, str] | None:
    """The APK's own package name, ``versionCode`` and ``versionName``, from its manifest.

    What lets *Open through exit* leave a Telegram that is already installed alone: it compares
    this with what the device has, and installs only when the app is missing or older. ``None``
    when the manifest cannot be read — the caller then installs, as it always did.
    """
    try:
        stat = path.stat()
    except OSError:
        return None
    key = (str(path), stat.st_size, stat.st_mtime)
    if key not in _manifests:
        try:
            with zipfile.ZipFile(path) as apk:
                _manifests[key] = _read_axml_manifest(apk.read("AndroidManifest.xml"))
        except (OSError, KeyError, ValueError, struct.error, zipfile.BadZipFile, IndexError):
            _manifests[key] = None
    return _manifests[key]


def _read_axml_manifest(data: bytes) -> tuple[str, int, str] | None:
    """The three attributes of ``<manifest>`` in Android's binary XML. Just enough of the format
    to read them: the string pool, then the first start tag."""

    def u16(offset: int) -> int:
        return struct.unpack_from("<H", data, offset)[0]

    def u32(offset: int) -> int:
        return struct.unpack_from("<I", data, offset)[0]

    strings: list[str] = []
    pos = 8  # past the file header
    while pos < len(data):
        kind, header_size, size = u16(pos), u16(pos + 2), u32(pos + 4)
        if kind == 0x0001:  # the string pool
            count, flags, start = u32(pos + 8), u32(pos + 16), u32(pos + 20)
            utf8 = bool(flags & 0x100)
            for index in range(count):
                at = pos + start + u32(pos + header_size + 4 * index)
                if utf8:
                    at += 2 if data[at] & 0x80 else 1  # the length in characters
                    length = data[at]
                    if length & 0x80:
                        length = ((length & 0x7F) << 8) | data[at + 1]
                        at += 1
                    strings.append(data[at + 1 : at + 1 + length].decode("utf-8", "replace"))
                else:
                    length = u16(at)
                    if length & 0x8000:
                        length = ((length & 0x7FFF) << 16) | u16(at + 2)
                        at += 2
                    strings.append(
                        data[at + 2 : at + 2 + 2 * length].decode("utf-16-le", "replace")
                    )
        elif kind == 0x0102 and strings[u32(pos + 20)] == "manifest":  # its start tag
            first, step, count = u16(pos + 24), u16(pos + 26), u16(pos + 28)
            found: dict[str, Any] = {}
            for index in range(count):
                at = pos + 16 + first + index * step
                raw = u32(at + 8)
                found[strings[u32(at + 4)]] = strings[raw] if raw != 0xFFFFFFFF else u32(at + 16)
            package, code = found.get("package"), found.get("versionCode")
            if isinstance(package, str) and isinstance(code, int):
                return package, code, str(found.get("versionName") or code)
            return None
        pos += size
    return None


def get_softwares_status() -> dict[str, Any]:
    """What is in the softwares folder and what is attached — no process list.

    It ran ``tasklist`` for "is Telegram running" on every poll, every four seconds for as long
    as TG Lab was open. Whether *an account's* Telegram runs is its bridge's to say
    (``GET /tglab/clients/{phone}``); this says what is installed.
    """
    root = _find_softwares_root()

    # 1. Telegram Portable
    exe = portable_exe()
    portable_info: dict[str, Any] = {
        "available": exe is not None,
        "path": str(exe) if exe else None,
        "version": "7.3.1.0" if exe else None,
        "size_mb": round(exe.stat().st_size / (1024 * 1024), 1) if exe else None,
    }

    # 2. Telegram Android APK & ADB Runtime
    apk_file = apk_path()
    manifest = apk_manifest(apk_file) if apk_file else None

    adb_path = _find_adb_path()
    scrcpy_path = _find_scrcpy_path()
    adb_devices = get_adb_devices() if adb_path else []
    ldplayer_setup = _local_emulator_installer()

    android_info: dict[str, Any] = {
        "apk_available": apk_file is not None,
        "apk_path": str(apk_file) if apk_file else None,
        "apk_size_mb": round(apk_file.stat().st_size / (1024 * 1024), 1) if apk_file else None,
        "apk_package": manifest[0] if manifest else None,
        "apk_version": manifest[2] if manifest else None,
        "adb_available": adb_path is not None,
        "adb_path": str(adb_path) if adb_path else None,
        "scrcpy_available": scrcpy_path is not None,
        "scrcpy_path": str(scrcpy_path) if scrcpy_path else None,
        "devices": adb_devices,
        "devices_count": len(adb_devices),
        "emulator_detected": len(adb_devices) > 0,
        "emulator_installer_available": ldplayer_setup is not None,
        # The emulator itself: installed, missing, or on its way (*Download and install*).
        "emulator": emulator_state(),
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

    # `-many` turns Telegram's own single-instance guard off, so a second Open — or *Send the
    # proxy again* — used to start a second full Telegram on the same tdata. One Telegram per
    # profile: the one running it is ended first, and this launch takes its place. A profile
    # with no `tdata` has never been opened, so nothing can be running it — no process list.
    running = portable_pids(phone) if (workdir / "tdata").is_dir() else []
    for pid in running:
        _terminate(pid)
    if running:
        _wait_until_gone(running)
        log.info("tglab.portable_relaunched", phone=phone, ended=len(running))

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
    relaunched = (
        f" Its Telegram was already open on this profile ({len(running)} process(es)): it was "
        "closed and reopened, so there is one."
        if running
        else ""
    )
    return {
        "ok": True,
        "pid": proc.pid,
        "mode": workdir_desc,
        "path": str(exe),
        "relaunched": len(running),
        "message": (
            f"Telegram Portable launched successfully (PID: {proc.pid}, mode: {workdir_desc})."
            + relaunched
        ),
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

#: The keys LDPlayer's own installer writes its folder under (read from its downloader).
_LDPLAYER_KEYS = (
    r"SOFTWARE\XuanZhi\LDPlayer9",
    r"SOFTWARE\XuanZhi9",
    r"SOFTWARE\ChangZhi\LDPlayer9",
    r"SOFTWARE\ChangZhi\LDPlayer",
    r"SOFTWARE\leidian\ldplayer9",
)

#: Every installer that registers itself is listed here — LDPlayer's included.
_UNINSTALL_KEYS = (
    r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
    r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
)


def _ldplayer_folders() -> list[Path]:
    """Where Windows says LDPlayer 9 was installed — wherever its installer chose."""
    if sys.platform != "win32":
        return []
    import winreg

    folders: list[Path] = []

    def add(raw: object, *, is_file: bool) -> None:
        text = str(raw or "").strip().strip('"').split(",")[0].strip('"')
        if text:
            folders.append(Path(text).parent if is_file else Path(text))

    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for key_path in _LDPLAYER_KEYS:
            with contextlib.suppress(OSError), winreg.OpenKey(hive, key_path) as key:
                add(winreg.QueryValueEx(key, "InstallDir")[0], is_file=False)
        for key_path in _UNINSTALL_KEYS:
            with contextlib.suppress(OSError), winreg.OpenKey(hive, key_path) as root:
                for index in range(winreg.QueryInfoKey(root)[0]):
                    with (
                        contextlib.suppress(OSError),
                        winreg.OpenKey(root, winreg.EnumKey(root, index)) as app,
                    ):
                        name = str(winreg.QueryValueEx(app, "DisplayName")[0])
                        if "ldplayer" not in name.lower():
                            continue
                        for value, is_file in (
                            ("InstallLocation", False),
                            ("DisplayIcon", True),
                            ("UninstallString", True),
                        ):
                            with contextlib.suppress(OSError):
                                add(winreg.QueryValueEx(app, value)[0], is_file=is_file)
    return folders


def find_emulator() -> Path | None:
    """The Android emulator installed here: LDPlayer 9 wherever Windows says it went, else the
    usual places of LDPlayer, BlueStacks, Nox and MEmu."""
    if sys.platform != "win32":
        return None
    for folder in _ldplayer_folders():
        for name in ("dnplayer.exe", "LDPlayer.exe"):
            if (folder / name).is_file():
                return folder / name
    return next((path for path in _EMULATORS if path.is_file()), None)


def start_emulator() -> dict[str, Any]:
    """Start an Android emulator installed on this machine, for *Open through exit* to use.

    The emulator only — never Telegram in it. The app is opened by ``tglab_prepare``, behind the
    account's bridge. Android's *open blank* used to install and launch it here with no exit at
    all (``docs/TODO.md``, the TG Lab review, T2). LDPlayer is started through its own console,
    ``ldconsole launch --index 0`` — its first instance, the one ADB sees as ``emulator-5554`` —
    rather than its multi-instance window.
    """
    device_permissions.require_capability("Browser Automation")
    emulator = find_emulator()
    if emulator is None:
        return {
            "ok": False,
            "mode": "no_emulator",
            "message": "No Android emulator is installed here. Use *Download and install "
            "LDPlayer 9* on this page (or set TGSELL_TOOLS_EMULATOR=true so the next start "
            "sets it up), or connect a device over USB or Wi-Fi.",
        }
    creationflags = (
        subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        if sys.platform == "win32"
        else 0
    )
    console = next(
        (
            emulator.parent / name
            for name in ("ldconsole.exe", "dnconsole.exe")
            if (emulator.parent / name).is_file()
        ),
        None,
    )
    command = [str(console), "launch", "--index", "0"] if console else [str(emulator)]
    proc = subprocess.Popen(command, creationflags=creationflags, close_fds=True)
    log.info("tglab.emulator_started", pid=proc.pid, path=str(command[0]))
    return {
        "ok": True,
        "mode": "emulator_started",
        "path": str(emulator),
        "pid": proc.pid,
        "message": f"Started {emulator.parent.name or emulator.name}. Open on Android waits for it.",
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

    # `input text` wants a space as `%s`; everything else stays exactly as typed, which only a
    # single-quoted word survives on the device's shell (`shell_quote`). It escaped six
    # characters and left `$`, backtick, `;`, `|`, `(`… to the shell, so a 2FA password such as
    # `Ab$9;x(1` was mangled — or run — and the page still said "Typed".
    clean_text = shell_quote(text.replace(" ", "%s"))
    cmd = [str(adb), "-s", target_serial, "shell", "input", "text", clean_text]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=5)
    ok = res.returncode == 0
    return {
        "ok": ok,
        "text": text,
        "serial": target_serial,
        "message": f"Sent input text to device '{target_serial}'."
        if ok
        else f"The device '{target_serial}' did not take the text: "
        f"{(res.stderr or res.stdout).strip()[:160] or 'adb gave no reason'}.",
    }


#: What the *Download and install LDPlayer 9* button started, for the page to poll through
#: ``GET /tglab/softwares``: ``state`` is ``downloading`` → ``installing`` → ``installed`` or
#: ``failed``; ``detail`` is the one line to show under the button.
_emulator_job: dict[str, Any] = {"state": None, "detail": "", "thread": None}
_emulator_lock = threading.Lock()


def _emulator_mb() -> int:
    """LDPlayer 9's download, about — the size the button names before it is clicked."""
    from .. import tools_setup

    return tools_setup.LDPLAYER_MB


def _local_emulator_installer() -> Path | None:
    """An LDPlayer installer the operator dropped into the softwares folder, if any — the one
    thing the old button could run."""
    root = _find_softwares_root()
    setup_exe = (root / "ldplayer9_setup.exe") if root else None
    return setup_exe if setup_exe is not None and setup_exe.is_file() else None


def emulator_state() -> dict[str, Any]:
    """Where the emulator stands: ``installed`` (and where), ``downloading`` / ``installing``
    (the button's job, with its progress), ``failed`` (with why), or ``missing``."""
    with _emulator_lock:
        job_state, detail = _emulator_job["state"], _emulator_job["detail"]
    if job_state in ("downloading", "installing"):
        state = job_state
    else:
        emulator = find_emulator()
        if emulator is not None:
            state, detail = "installed", str(emulator.parent)
        elif job_state == "failed":
            state = "failed"
        else:
            state, detail = "missing", ""
    return {"state": state, "detail": detail, "download_mb": _emulator_mb()}


def _set_emulator_job(state: str, detail: str) -> None:
    with _emulator_lock:
        _emulator_job["state"], _emulator_job["detail"] = state, detail


def _run_emulator_install() -> None:
    """The button's job, on its own thread: ``tools_setup``'s download + silent install — the
    same path ``run.cmd`` takes with ``TGSELL_TOOLS_EMULATOR=true`` — reporting as it goes."""
    from .. import tools_setup

    try:
        where = tools_setup._install_emulator(
            tools_setup.Layout(REPO_ROOT / "tools"), report=_set_emulator_job
        )
    except Exception as exc:
        _set_emulator_job("failed", str(exc)[:300])
        log.warning("tglab.emulator_install_failed", error=str(exc)[:200])
        return
    _set_emulator_job("installed", where)
    log.info("tglab.emulator_installed", where=where)


def _run_local_installer(setup_exe: Path) -> None:
    """Run an installer the operator dropped into the softwares folder, elevated (UAC asks)."""
    if sys.platform != "win32":
        return
    import ctypes

    ret = ctypes.windll.shell32.ShellExecuteW(None, "runas", str(setup_exe), None, None, 1)
    if ret <= 32:  # the shell refused (UAC declined, say): plainly, then — argv, no shell
        with contextlib.suppress(Exception):
            subprocess.Popen([str(setup_exe)])


def install_emulator() -> dict[str, Any]:
    """*Download and install LDPlayer 9*: do the real thing, and answer at once.

    The button ran ``tools/softwares/ldplayer9_setup.exe`` — a file nothing in the project
    produces (``tools_setup`` downloads LDPlayer's own installer into ``tools/.downloads`` and
    deletes it after the install, and the emulator is off by default in that setup), so it
    always failed with "installer was not found". Now: an installer the operator dropped there
    is still run; otherwise ``tools_setup``'s download + silent install runs in the background,
    and the page polls ``GET /tglab/softwares`` (``android.emulator``) for its progress.
    """
    device_permissions.require_capability("Command Execution")
    emulator = find_emulator()
    if emulator is not None:
        return {
            "ok": True,
            "state": "installed",
            "path": str(emulator),
            "message": f"LDPlayer is installed already, at {emulator.parent}. Start it instead.",
        }
    setup_exe = _local_emulator_installer()
    if setup_exe is not None:
        _run_local_installer(setup_exe)
        return {
            "ok": True,
            "state": "installing",
            "path": str(setup_exe),
            "message": "LDPlayer 9 setup installer started. Follow on-screen prompts.",
        }
    # The installer needs Administrator rights for its driver: refuse now, not minutes into a
    # download, when the operator withheld that.
    device_permissions.require_capability("Administrator Privilege")
    with _emulator_lock:
        thread = _emulator_job["thread"]
        if _emulator_job["state"] in ("downloading", "installing") and thread and thread.is_alive():
            return {
                "ok": True,
                "state": _emulator_job["state"],
                "path": None,
                "message": f"Already {_emulator_job['state']}: {_emulator_job['detail']}",
            }
        _emulator_job["state"] = "downloading"
        _emulator_job["detail"] = f"LDPlayer 9, about {_emulator_mb()} MB, from LDPlayer's CDN"
        thread = threading.Thread(
            target=_run_emulator_install, name="tglab-emulator-install", daemon=True
        )
        _emulator_job["thread"] = thread
        thread.start()
    log.info("tglab.emulator_install_started")
    return {
        "ok": True,
        "state": "downloading",
        "path": None,
        "message": f"Downloading LDPlayer 9 ({_emulator_mb()} MB) and installing it. "
        "Windows asks once to let it install its driver — say Yes. This page shows the progress.",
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
    shell = powershell_exe()
    if shell is None:
        log.warning("tglab.process_list_failed", error="no PowerShell runs on this machine")
        return []
    script = (
        "Get-CimInstance Win32_Process -Filter \"Name='Telegram.exe'\" | "
        'ForEach-Object { "$($_.ProcessId)`t$($_.CommandLine)" }'
    )
    try:
        out = subprocess.run(
            [shell, "-NoProfile", "-NonInteractive", "-Command", script],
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


def _wait_until_gone(pids: list[int], timeout_s: float = 5.0) -> None:
    """Wait for ended processes to actually exit, so a relaunch finds the profile's lock free."""
    if sys.platform != "win32" or not pids:
        return
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    deadline = time.monotonic() + timeout_s
    for pid in pids:
        handle = kernel32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            continue  # gone already
        try:
            kernel32.WaitForSingleObject(handle, int(max(0.0, deadline - time.monotonic()) * 1000))
        finally:
            kernel32.CloseHandle(handle)


def portable_pids(phone: str) -> list[int]:
    """The Telegram processes running **this account's** profile — matched by ``-workdir``."""
    mine = str(portable_profile(phone))
    return [
        pid
        for pid, command in _telegram_processes()
        if (match := _WORKDIR.search(command))
        and _same_folder(match.group(1) or match.group(2), mine)
    ]


def prune_portable_cache(phone: str) -> int:
    """Remove transient caches, dumps, and media from a portable profile to save disk space.

    Preserves authentication keys (tdata/D877F783D5D3EF8C, settingss, key_datas)
    while reclaiming space from media caches, dumps, and temp files.
    Returns the number of bytes reclaimed.
    """
    profile = portable_profile(phone)
    if not profile.is_dir():
        return 0
    reclaimed = 0
    targets = [
        profile / "dumps",
        profile / "tdata" / "user_data" / "cache",
        profile / "tdata" / "user_data" / "media_cache",
        profile / "tdata" / "temp",
        profile / "tdata" / "emoji",
    ]
    for target in targets:
        if target.is_dir():
            for f in target.rglob("*"):
                if f.is_file():
                    with contextlib.suppress(OSError):
                        reclaimed += f.stat().st_size
            shutil.rmtree(target, ignore_errors=True)

    for f_name in ("log.txt", "log_start.txt"):
        log_f = profile / f_name
        if log_f.is_file():
            with contextlib.suppress(OSError):
                reclaimed += log_f.stat().st_size
                log_f.unlink(missing_ok=True)
    return reclaimed


def close_portable(phone: str) -> dict[str, Any]:
    """End the Telegram Portable running **this account's** profile — and nothing else.

    *Kill Telegram* ran ``taskkill /F /IM Telegram.exe``: the operator's own Telegram and every
    other account's window went with the one it meant to close (``docs/TODO.md``, the TG Lab
    review, T3). A Telegram belongs to an account by its ``-workdir``; only that one is ended.
    """
    device_permissions.require_capability("Process Control")
    pids = portable_pids(phone)
    for pid in pids:
        _terminate(pid)
    reclaimed = prune_portable_cache(phone)
    log.info("tglab.portable_closed", phone=phone, closed=len(pids), reclaimed_bytes=reclaimed)
    return {
        "ok": True,
        "closed": len(pids),
        "reclaimed_bytes": reclaimed,
        "message": f"Closed this account's Telegram ({len(pids)} process(es))."
        if pids
        else "This account's Telegram is not running.",
    }


def set_clipboard(text: str) -> bool:
    """Put ``text`` on this machine's clipboard. ``False`` when it cannot (not Windows, or another
    program holds the clipboard past a short wait).

    For TG Lab's login code: it arrives while the operator is in the Telegram window, and a page
    in the background cannot write the clipboard (the browser refuses an unfocused document). The
    server is on the operator's own machine, so it does it. What is written is never logged.
    """
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE

    data = text.encode("utf-16-le") + b"\x00\x00"
    for _attempt in range(10):  # another program can hold the clipboard for a moment
        if user32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        return False
    try:
        user32.EmptyClipboard()
        handle = kernel32.GlobalAlloc(0x0002, len(data))  # GMEM_MOVEABLE
        if not handle:
            return False
        target = kernel32.GlobalLock(handle)
        ctypes.memmove(target, data, len(data))
        kernel32.GlobalUnlock(handle)
        if not user32.SetClipboardData(13, handle):  # CF_UNICODETEXT; the clipboard owns it now
            kernel32.GlobalFree(handle)
            return False
        return True
    finally:
        user32.CloseClipboard()
