"""TG Lab's tools, downloaded and set up by the first start on a new PC — nobody clicks anything.

Asked on 2026-10-20: *"download TG Lab's tools itself on a new PC, also Chromium and the
emulator — not only download: install and fully set up for our project automatically, so the user
does not click anything."* ``tools\\`` is not in git — over a gigabyte of other people's binaries —
so a fresh clone had none of it: the app window fell back to Edge, and TG Lab could open no
Telegram at all (``docs/OPERATIONS.md`` §11, checked with a real clone).

``run.cmd`` runs this before the server starts. A tool that is there already is skipped in a
moment; one that is not comes from its maker, over HTTPS, and is checked before it is used:

=====================  ===========================================  ================================
tool                   from                                         checked by
=====================  ===========================================  ================================
Chromium (the window)  Google's Chromium build store, the build     the store's own MD5
                       at the current stable release
Telegram Portable      telegram.org                                 Telegram.exe signed by
                                                                    Telegram FZ-LLC
Telegram.apk           telegram.org                                 its manifest names Telegram
ADB (platform-tools)   dl.google.com                                adb.exe signed by Google LLC
scrcpy                 Genymobile's GitHub releases                 the release's SHA-256
LDPlayer 9 (emulator)  LDPlayer's CDN, a pinned version             the installer signed by
                                                                    LDPlayer's publisher
=====================  ===========================================  ================================

**The emulator is the one thing Windows asks about.** It installs a hypervisor driver, and Windows
lets nothing do that without the operator's consent: one User Account Control *Yes* — the same
prompt TG Sell's own *Restart as Administrator* shows. A TG Sell already running as Administrator
installs it with no prompt at all. Nothing here goes around UAC: the app's *Device Permissions* are
its own allow-list of what it will attempt, not Windows rights, and they are honoured here too.

It never stops a start. A tool that cannot be set up is said in one line, and tried again on the
next start. ``TGSELL_TOOLS_AUTOSETUP=false`` skips all of it; ``TGSELL_TOOLS_EMULATOR=false`` the
emulator only.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

REPO_ROOT = Path(__file__).resolve().parents[2]

_UA = {"User-Agent": "TG-Sell-Automations tools setup"}
_TIMEOUT_S = 60
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

#: Who must have signed what. A download whose signature is not valid, or is someone else's, is
#: never unpacked into place and never run.
TELEGRAM = ("Telegram FZ-LLC",)
GOOGLE = ("Google LLC",)
#: LDPlayer's publisher has signed under two names: XUANZHI on the 9.1 builds, JUST OKAY on the
#: downloader of 2026. A third name stops the install and says it, rather than run it.
LDPLAYER = ("JUST OKAY LIMITED", "XUANZHI INTERNATIONAL CO., LIMITED")

#: LDPlayer 9, pinned: 9.5.39.2 (2026-10-09, 809 MB) — the version this stock's own PC ran,
#: signed by JUST OKAY LIMITED. Its own downloader starts this package with ``-silence``: the
#: switch is LDPlayer's, read from the downloader (``XZModel::_threadInsPlayer``), not guessed.
LDPLAYER_URL = "https://static.ldrescdn.com/download/package/LDPlayer_9.5.39.2.exe"
LDPLAYER_FILE = "LDPlayer_9.5.39.2.exe"
LDPLAYER_MB = 809

TELEGRAM_PORTABLE_URL = "https://telegram.org/dl/desktop/win64_portable"
TELEGRAM_APK_URL = "https://telegram.org/dl/android/apk"
PLATFORM_TOOLS_URL = "https://dl.google.com/android/repository/platform-tools-latest-windows.zip"
SCRCPY_RELEASE_API = "https://api.github.com/repos/Genymobile/scrcpy/releases/latest"
CHROMIUM_STABLE_API = (
    "https://chromiumdash.appspot.com/fetch_releases?channel=Stable&platform=Windows&num=1"
)
CHROMIUM_LISTING = (
    "https://www.googleapis.com/storage/v1/b/chromium-browser-snapshots/o"
    "?delimiter=/&prefix=Win_x64/{page}&fields=prefixes"
)
CHROMIUM_OBJECT = (
    "https://www.googleapis.com/storage/v1/b/chromium-browser-snapshots/o/"
    "Win_x64%2F{rev}%2Fchrome-win.zip?fields=size,md5Hash"
)
CHROMIUM_ZIP = (
    "https://storage.googleapis.com/chromium-browser-snapshots/Win_x64/{rev}/chrome-win.zip"
)


class SetupError(Exception):
    """A tool that could not be set up — said in one line; the start goes on."""


@dataclass(frozen=True)
class Layout:
    """Where each tool goes — the folders the app's own finders look in first."""

    tools: Path

    @property
    def browser(self) -> Path:
        return self.tools / "browser"

    @property
    def softwares(self) -> Path:
        return self.tools / "softwares"

    @property
    def portable(self) -> Path:
        return self.softwares / "Telegram-portable"

    @property
    def apk(self) -> Path:
        return self.softwares / "Telegram.apk"

    @property
    def platform_tools(self) -> Path:
        return self.tools / "platform-tools"

    @property
    def scrcpy(self) -> Path:
        return self.tools / "scrcpy"

    @property
    def downloads(self) -> Path:
        return self.tools / ".downloads"


@dataclass(frozen=True)
class Tool:
    key: str
    label: str
    approx_mb: int
    present: Callable[[Layout], bool]
    install: Callable[[Layout], str]


# --------------------------------------------------------------------------- talking


def _say(line: str) -> None:
    print(f"  {line}", flush=True)


def _progress(label: str, done: int, total: int) -> None:
    if total:
        text = f"{done / 1e6:,.0f} / {total / 1e6:,.0f} MB ({done * 100 // total}%)"
    else:
        text = f"{done / 1e6:,.0f} MB"
    print(f"\r      {label}: {text}    ", end="", flush=True)


# --------------------------------------------------------------------------- the network


def _get_json(url: str):
    request = urllib.request.Request(url, headers=_UA)
    with urllib.request.urlopen(request, timeout=_TIMEOUT_S) as response:
        return json.loads(response.read().decode("utf-8"))


def _download(
    url: str,
    dest: Path,
    label: str,
    on_progress: Callable[[int, int], None] | None = None,
) -> Path:
    """``url`` to ``dest``, through a ``.part`` file so a cut download never looks finished.
    Three tries; a length the server announced and did not deliver is a failed try.
    ``on_progress(done, total)`` is told what the console is, for a caller with a page to
    update (TG Lab's *Download and install LDPlayer 9*)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    problem: Exception | None = None
    for attempt in range(1, 4):
        try:
            request = urllib.request.Request(url, headers=_UA)
            with urllib.request.urlopen(request, timeout=_TIMEOUT_S) as response:
                total = int(response.headers.get("Content-Length") or 0)
                done, shown = 0, 0.0
                with part.open("wb") as out:
                    while chunk := response.read(1 << 20):
                        out.write(chunk)
                        done += len(chunk)
                        if time.monotonic() - shown > 0.5:
                            _progress(label, done, total)
                            if on_progress:
                                on_progress(done, total)
                            shown = time.monotonic()
            _progress(label, done, total)
            if on_progress:
                on_progress(done, total)
            print(flush=True)
            if total and done != total:
                raise SetupError(f"the download stopped at {done:,} of {total:,} bytes")
            part.replace(dest)
            return dest
        except (OSError, SetupError) as exc:  # URLError and timeouts are OSErrors
            problem = exc
            part.unlink(missing_ok=True)
            print(flush=True)
            if attempt < 3:
                time.sleep(3 * attempt)
    raise SetupError(f"could not download it ({problem})")


def _hash(path: Path, algorithm: str):
    digest = hashlib.new(algorithm)
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest


# --------------------------------------------------------------------------- signatures


def _subject_field(subject: str, field: str) -> str:
    """One field of a certificate subject — ``O="X, LIMITED"`` keeps its comma."""
    match = re.search(rf'(?:^|,\s*){field}=("([^"]*)"|[^,]*)', subject)
    if not match:
        return ""
    return (match.group(2) if match.group(2) is not None else match.group(1)).strip()


def _signed_by(path: Path, publishers: tuple[str, ...]) -> str:
    """Windows' own Authenticode verdict on ``path``: its publisher, when the signature is valid and
    the publisher is one of ``publishers``; otherwise :class:`SetupError`."""
    if sys.platform != "win32":
        raise SetupError("a signature can only be checked on Windows")
    from .infra.shell import powershell_exe

    # Windows gives the Authenticode verdict only through PowerShell. A machine whose Windows
    # PowerShell cannot load (2026-11-09) used to make every signed tool read "not validly
    # signed (Windows did not say)"; PowerShell 7 is tried first now, and no shell at all is
    # said plainly rather than blamed on the download.
    shell = powershell_exe()
    if shell is None:
        raise SetupError(
            "no PowerShell runs on this machine, so the signature cannot be checked "
            "(https://aka.ms/powershell installs PowerShell 7)"
        )
    literal = str(path).replace("'", "''")
    script = (
        f"$s = Get-AuthenticodeSignature -LiteralPath '{literal}'; "
        '"$($s.Status)|$($s.SignerCertificate.Subject)"'
    )
    result = subprocess.run(
        [shell, "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        text=True,
        timeout=180,
        creationflags=_NO_WINDOW,
    )
    status, _bar, subject = (result.stdout or "").strip().partition("|")
    if status != "Valid":
        raise SetupError(f"{path.name} is not validly signed ({status or 'Windows did not say'})")
    publisher = _subject_field(subject, "O") or _subject_field(subject, "CN")
    if not any(publisher.lower() == expected.lower() for expected in publishers):
        raise SetupError(
            f"{path.name} is signed by {publisher!r}, not by {' or '.join(publishers)}"
        )
    return publisher


# --------------------------------------------------------------------------- unpacking


def _unpack(
    archive: Path,
    target: Path,
    *,
    must_have: str,
    check: Callable[[Path], object] | None = None,
) -> None:
    """Unpack ``archive`` into ``target``: its single top folder (``Telegram\\``, ``chrome-win\\``…)
    dropped, every path checked to stay inside, ``check`` run on the unpacked copy **before** it is
    put in place. A new folder arrives in one rename; into an existing one (a Telegram profile may be
    in there) the files are copied over with ``must_have`` last, so a cut copy never looks done."""
    staging = target.with_name(target.name + ".unpacking")
    shutil.rmtree(staging, ignore_errors=True)
    try:
        with zipfile.ZipFile(archive) as zipped:
            members = [m for m in zipped.infolist() if not m.is_dir()]
            paths = [PurePosixPath(m.filename.replace("\\", "/")) for m in members]
            tops = {p.parts[0] for p in paths if p.parts}
            strip = len(tops) == 1 and all(len(p.parts) > 1 for p in paths)
            for member, path in zip(members, paths, strict=True):
                parts = path.parts[1:] if strip else path.parts
                raw = member.filename
                if (
                    not parts
                    or raw.startswith(("/", "\\"))
                    or ":" in parts[0]
                    or any(part in ("", ".", "..") for part in parts)
                ):
                    raise SetupError(f"the archive holds an unsafe path ({raw!r}) — refused")
                out = staging.joinpath(*parts)
                out.parent.mkdir(parents=True, exist_ok=True)
                with zipped.open(member) as source, out.open("wb") as sink:
                    shutil.copyfileobj(source, sink, 1 << 20)
        if not (staging / must_have).is_file():
            raise SetupError(f"{must_have} is not in the download")
        if check is not None:
            check(staging)
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            staging.replace(target)
            return
        last = staging / must_have
        for item in sorted(staging.rglob("*")):
            if item.is_file() and item != last:
                destination = target / item.relative_to(staging)
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item, destination)
        shutil.copy2(last, target / must_have)
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def _put(source: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(source), str(dest))


# --------------------------------------------------------------------------- the tools


def _chromium_present(layout: Layout) -> bool:
    for folder in (layout.tools.parent / "browser", layout.browser):
        if (folder / "chrome.dll").is_file() and any(
            (folder / name).is_file() for name in ("chromium.exe", "chrome.exe")
        ):
            return True
    return False


def _chromium_revision() -> int:
    """The Chromium build at the current stable release's branch point — not the build of the
    hour, which the store also holds and which can be broken."""
    position = int(_get_json(CHROMIUM_STABLE_API)[0]["chromium_main_branch_position"])
    page = position // 100
    for back in range(40):
        listing = _get_json(CHROMIUM_LISTING.format(page=page - back))
        revisions = sorted(
            (int(prefix.split("/")[1]) for prefix in listing.get("prefixes", [])), reverse=True
        )
        # The listing is by prefix, so a page of 7-digit revisions also lists 6-digit ones from
        # years ago that share it. Only this page's own.
        floor = (page - back) * 100
        for revision in revisions:
            if floor <= revision <= position:
                return revision
    raise SetupError("no Chromium build was found near the current stable release")


def _install_chromium(layout: Layout) -> str:
    revision = _chromium_revision()
    expected = _get_json(CHROMIUM_OBJECT.format(rev=revision))
    archive = _download(
        CHROMIUM_ZIP.format(rev=revision), layout.downloads / f"chromium-{revision}.zip", "Chromium"
    )
    md5 = base64.b64encode(_hash(archive, "md5").digest()).decode()
    if md5 != expected.get("md5Hash"):
        archive.unlink(missing_ok=True)
        raise SetupError("the download does not match Google's checksum")
    _unpack(archive, layout.browser, must_have="chrome.exe")
    (layout.browser / ".tgsell-chromium.json").write_text(
        json.dumps({"revision": revision, "source": CHROMIUM_ZIP.format(rev=revision)}), "utf-8"
    )
    archive.unlink(missing_ok=True)
    return f"Chromium (build {revision}, the current stable release's)"


def _install_telegram_portable(layout: Layout) -> str:
    archive = _download(
        TELEGRAM_PORTABLE_URL, layout.downloads / "telegram-portable.zip", "Telegram Portable"
    )
    _unpack(
        archive,
        layout.portable,
        must_have="Telegram.exe",
        check=lambda staged: _signed_by(staged / "Telegram.exe", TELEGRAM),
    )
    archive.unlink(missing_ok=True)
    return "Telegram Portable (signed by Telegram FZ-LLC)"


def _apk_present(layout: Layout) -> bool:
    return layout.apk.is_file() or (
        layout.softwares.is_dir() and any(layout.softwares.glob("*.apk"))
    )


def _install_telegram_apk(layout: Layout) -> str:
    from .services.softwares import apk_manifest

    download = _download(
        TELEGRAM_APK_URL, layout.downloads / "Telegram.apk", "Telegram for Android"
    )
    manifest = apk_manifest(download)
    if not manifest or not manifest[0].startswith("org.telegram.messenger"):
        download.unlink(missing_ok=True)
        raise SetupError("the download is not Telegram's Android app")
    _put(download, layout.apk)
    return f"Telegram for Android {manifest[2]} ({manifest[0]})"


def _install_platform_tools(layout: Layout) -> str:
    archive = _download(PLATFORM_TOOLS_URL, layout.downloads / "platform-tools.zip", "ADB")
    _unpack(
        archive,
        layout.platform_tools,
        must_have="adb.exe",
        check=lambda staged: _signed_by(staged / "adb.exe", GOOGLE),
    )
    archive.unlink(missing_ok=True)
    return "ADB (Android platform-tools, signed by Google LLC)"


def _install_scrcpy(layout: Layout) -> str:
    release = _get_json(SCRCPY_RELEASE_API)
    asset = next(
        (
            a
            for a in release.get("assets", [])
            if re.fullmatch(r"scrcpy-win64-v[\d.]+\.zip", a.get("name", ""))
        ),
        None,
    )
    if asset is None:
        raise SetupError("the latest scrcpy release has no Windows build")
    digest = str(asset.get("digest") or "")
    if not digest.startswith("sha256:"):
        raise SetupError("the release does not say the build's SHA-256")
    archive = _download(asset["browser_download_url"], layout.downloads / asset["name"], "scrcpy")
    if _hash(archive, "sha256").hexdigest() != digest.split(":", 1)[1].lower():
        archive.unlink(missing_ok=True)
        raise SetupError("the download does not match the release's SHA-256")
    _unpack(archive, layout.scrcpy, must_have="scrcpy.exe")
    archive.unlink(missing_ok=True)
    return f"scrcpy {release.get('tag_name', '')} (the screen mirror)".replace("  ", " ")


def _is_admin() -> bool:
    if sys.platform != "win32":
        return False
    with contextlib.suppress(Exception):
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    return False


def _run_elevated(exe: Path, args: list[str], timeout_s: int) -> int:
    """Run an installer with Administrator rights. Already elevated: straight away, no prompt. Not:
    ``ShellExecuteEx`` with ``runas`` — Windows' own consent prompt, once — and wait for it."""
    if _is_admin():
        return subprocess.run([str(exe), *args], timeout=timeout_s).returncode
    import ctypes
    from ctypes import wintypes

    class ShellExecuteInfo(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("fMask", ctypes.c_ulong),
            ("hwnd", wintypes.HWND),
            ("lpVerb", wintypes.LPCWSTR),
            ("lpFile", wintypes.LPCWSTR),
            ("lpParameters", wintypes.LPCWSTR),
            ("lpDirectory", wintypes.LPCWSTR),
            ("nShow", ctypes.c_int),
            ("hInstApp", wintypes.HINSTANCE),
            ("lpIDList", ctypes.c_void_p),
            ("lpClass", wintypes.LPCWSTR),
            ("hkeyClass", wintypes.HKEY),
            ("dwHotKey", wintypes.DWORD),
            ("hIconOrMonitor", wintypes.HANDLE),
            ("hProcess", wintypes.HANDLE),
        ]

    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    info = ShellExecuteInfo()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x00000040  # SEE_MASK_NOCLOSEPROCESS: keep the handle, to wait on it
    info.lpVerb = "runas"
    info.lpFile = str(exe)
    info.lpParameters = subprocess.list2cmdline(args)
    info.lpDirectory = str(exe.parent)
    info.nShow = 1
    if not shell32.ShellExecuteExW(ctypes.byref(info)):
        error = ctypes.get_last_error()
        if error == 1223:  # ERROR_CANCELLED
            raise SetupError(
                "Windows asked for permission and it was declined — it asks again next start"
            )
        raise SetupError(f"the installer could not be started (Windows error {error})")
    try:
        if kernel32.WaitForSingleObject(info.hProcess, timeout_s * 1000) != 0:
            raise SetupError(f"the installer was still running after {timeout_s // 60} minutes")
        code = wintypes.DWORD()
        kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
        return int(code.value)
    finally:
        kernel32.CloseHandle(info.hProcess)


def _emulator_present(_layout: Layout) -> bool:
    from .services.softwares import find_emulator

    return find_emulator() is not None


def _install_emulator(layout: Layout, *, report: Callable[[str, str], None] | None = None) -> str:
    """Download LDPlayer's installer, check its signature, run it silently, wait for it.

    ``report(state, detail)`` — ``downloading`` with the megabytes so far, then ``installing`` —
    is for TG Lab's *Download and install LDPlayer 9* button, which runs this on a thread and
    shows the page where it stands; the console lines are for ``run.cmd``.
    """
    from .services import device_permissions
    from .services.softwares import find_emulator

    for capability in ("Command Execution", "Administrator Privilege"):
        if not device_permissions.is_capability_granted(capability):
            raise SetupError(f"'{capability}' is turned off in Device Permissions")
    installer = layout.downloads / LDPLAYER_FILE
    if not installer.is_file():
        if report:
            report("downloading", f"LDPlayer 9, about {LDPLAYER_MB} MB")
            _download(
                LDPLAYER_URL,
                installer,
                "LDPlayer 9",
                on_progress=lambda done, total: report(
                    "downloading",
                    f"{done / 1e6:,.0f} of {total / 1e6:,.0f} MB ({done * 100 // total}%)"
                    if total
                    else f"{done / 1e6:,.0f} MB so far",
                ),
            )
        else:
            _download(LDPLAYER_URL, installer, "LDPlayer 9")
    try:
        publisher = _signed_by(installer, LDPLAYER)
    except SetupError:
        installer.unlink(missing_ok=True)
        raise
    if _is_admin():
        _say("      Installing it (TG Sell runs as Administrator: no prompt).")
    else:
        _say("      Installing it. Windows asks once to let it install its driver — Windows' own")
        _say("      prompt, the one TG Sell's Restart as Administrator shows: say Yes.")
    if report:
        report(
            "installing",
            f"signed by {publisher}; installing silently"
            + ("" if _is_admin() else " — say Yes to Windows' prompt for its driver"),
        )
    _run_elevated(installer, ["-silence"], timeout_s=40 * 60)
    deadline = time.monotonic() + 10 * 60
    while find_emulator() is None:
        if time.monotonic() > deadline:
            raise SetupError(
                f"the installer finished and LDPlayer was not found — it is kept at {installer}"
            )
        time.sleep(5)
    installer.unlink(missing_ok=True)
    return f"LDPlayer 9 (signed by {publisher}), at {find_emulator().parent}"


TOOLS: tuple[Tool, ...] = (
    Tool(
        "adb",
        "ADB",
        8,
        lambda lay: (lay.platform_tools / "adb.exe").is_file(),
        _install_platform_tools,
    ),
    Tool(
        "scrcpy", "scrcpy", 11, lambda lay: (lay.scrcpy / "scrcpy.exe").is_file(), _install_scrcpy
    ),
    Tool(
        "telegram_portable",
        "Telegram Portable",
        77,
        lambda lay: (lay.portable / "Telegram.exe").is_file(),
        _install_telegram_portable,
    ),
    Tool("telegram_apk", "Telegram for Android", 71, _apk_present, _install_telegram_apk),
    Tool("chromium", "Chromium", 356, _chromium_present, _install_chromium),
    Tool(
        "emulator",
        "LDPlayer 9 (Android emulator)",
        LDPLAYER_MB,
        _emulator_present,
        _install_emulator,
    ),
)


def _elsewhere(tool: Tool) -> bool:
    """Already on the machine in a place the app also looks — ADB from winget or ``PATH``."""
    from .services import softwares

    if tool.key == "adb":
        return softwares._find_adb_path() is not None
    if tool.key == "scrcpy":
        return softwares._find_scrcpy_path() is not None
    if tool.key == "telegram_portable":
        return softwares.portable_exe() is not None
    if tool.key == "chromium":
        from .cli import _find_chromium_candidates

        return any(
            Path(c).is_file() and not Path(c).is_relative_to(REPO_ROOT)
            for c in _find_chromium_candidates()
        )
    return False


def setup(
    layout: Layout | None = None,
    *,
    only: set[str] | None = None,
    emulator: bool = True,
    look_elsewhere: bool = True,
) -> dict[str, str]:
    """Set up every missing tool. ``{key: "present" | "installed: …" | "failed: …" | "skipped: …"}``.
    Never raises: a tool that fails says why, and the next one is tried."""
    layout = layout or Layout(REPO_ROOT / "tools")
    wanted = [t for t in TOOLS if only is None or t.key in only]
    missing = []
    results: dict[str, str] = {}
    for tool in wanted:
        if tool.key == "emulator" and not emulator:
            results[tool.key] = "skipped: TGSELL_TOOLS_EMULATOR is off"
            continue
        try:
            here = tool.present(layout) or (look_elsewhere and _elsewhere(tool))
        except Exception:
            here = False
        if here:
            results[tool.key] = "present"
        else:
            missing.append(tool)
    if not missing:
        return results
    total = sum(t.approx_mb for t in missing)
    _say(
        f"[●] Setting up TG Lab's tools — {len(missing)} to fetch, about {total:,} MB, first time only"
    )
    with contextlib.suppress(OSError):
        layout.tools.mkdir(parents=True, exist_ok=True)
        free_mb = shutil.disk_usage(layout.tools).free // 1_000_000
        if free_mb < total * 3:
            _say(f"[!] Only {free_mb:,} MB free where the tools go — some may not fit.")
    for tool in missing:
        _say(f"[↓] {tool.label} (about {tool.approx_mb} MB)")
        try:
            results[tool.key] = "installed: " + tool.install(layout)
            _say(f"[✓] {results[tool.key][len('installed: ') :]}")
        except Exception as exc:  # one tool's failure is not the start's
            results[tool.key] = f"failed: {exc}"
            _say(f"[!] {tool.label} was not set up: {exc}. The next start tries again.")
    with contextlib.suppress(OSError):
        if layout.downloads.is_dir() and not any(layout.downloads.iterdir()):
            layout.downloads.rmdir()
    return results


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(Exception):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Download and set up TG Lab's tools.")
    parser.add_argument("--tools-dir", type=Path, help="where to put them (default: tools\\)")
    parser.add_argument("--only", help="comma-separated: " + ", ".join(t.key for t in TOOLS))
    args = parser.parse_args(argv)
    try:
        from .config import get_settings

        settings = get_settings()
        if not settings.tools_autosetup:
            return 0
        emulator = settings.tools_emulator
    except Exception:
        emulator = True
    layout = Layout(args.tools_dir) if args.tools_dir else None
    only = {key.strip() for key in args.only.split(",")} if args.only else None
    try:
        setup(layout, only=only, emulator=emulator, look_elsewhere=args.tools_dir is None)
    except Exception as exc:  # never the reason a start fails
        _say(f"[!] TG Lab's tools could not be checked: {exc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
