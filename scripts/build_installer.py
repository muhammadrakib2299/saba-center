"""Build Saba Center's Windows installer on this PC.

    python scripts/build_installer.py                  release/Saba-Center-Setup-<version>.exe
    python scripts/build_installer.py --version 0.2.2  the same, and stops unless it is 0.2.2
    python scripts/build_installer.py --keep-modules   leave node_modules that are there alone
    python scripts/build_installer.py --prove-only     only start dist/tgsell-backend and ask it
    python scripts/build_installer.py --prove-window   only read the packed app's fuses, start it
                                                       and ask its server
    python scripts/build_installer.py --check-only     only print the version both files say
    python scripts/build_installer.py --check-only --tag v0.2.2
                                                       the same, and stops unless v0.2.2 names it
                                                       and the commit checked out is on main

GitHub Actions builds the installer too (``.github/workflows/windows-desktop.yml``), and until
2026-11-19 that was the only written way. An account whose Actions cannot run then has no
installer at all, so the same steps are here, in the same order, for a Windows PC:

1. the interface is built (``app/web/dist``);
2. the server, its Python and that interface are made one folder by PyInstaller
   (``dist/tgsell-backend``);
3. **that folder is started and asked whether it is healthy**, and which version it is, in a
   data folder of its own that is thrown away. A bundle that cannot start is found here, by this
   script, and not by the person who installs it. The workflow runs this step with
   ``--prove-only`` (D242);
4. the window's own tests run (``DESKTOP_TESTS``, the workflow's too), and Electron and NSIS
   wrap it (``release/Saba-Center-Setup-<version>.exe``);
5. **the program electron-builder packed is read and started**, ``release/win-unpacked/Saba
   Center.exe``: its fuses are read back from it and must be as ``desktop/scripts/after-pack.cjs``
   flips them; then it is started as a person starts it, with a ``%LOCALAPPDATA%`` of its own,
   and the server it starts is asked whether it is healthy, which version it is and whether it
   serves the app's page, and then all of it is ended. The workflow runs this step with
   ``--prove-window``. The installer's size and SHA-256 are printed, which is what the website's
   Desktop apps page shows for an upload.

The version is the one ``app/server/__init__.py`` and ``desktop/package.json`` both say, and
nothing else (``the_version``): ``--version`` and a tag are checked against it, never put in
its place. The workflow's first step is ``--check-only``, with ``--tag`` for a tag, so what it
checks before a release is this file's, which a test runs, and not PowerShell nobody had run.

What it needs on the PC: Node 22 (20.19 or later builds too), and a Python from 3.12 to 3.14 --
the range the app runs on (``start.bat``). The script may be started by any Python 3; it looks
for one in that range itself: the one running it, then ``py -3.12``, then ``uv python find``.
Nothing is installed into that Python: the packages go into ``.tools/installer-venv``, which
git does not see.

Nothing here signs the installer. Windows will say it does not know the publisher until a
code-signing certificate is bought and added to ``desktop/package.json``.

The PyInstaller arguments, the start of the bundle, the window's tests and the version are kept
in step with the workflow's by a test (``tests/test_the_installer_is_built_the_same_way_twice.py``).
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib.util
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "app" / "web"
DESKTOP = ROOT / "desktop"
VENV = ROOT / ".tools" / "installer-venv"
BUNDLE = ROOT / "dist" / "tgsell-backend"
STAGED = DESKTOP / "resources" / "backend"
RELEASE = ROOT / "release"
#: The program electron-builder packed, before NSIS wraps it: what the installer puts on a PC.
WINDOW = RELEASE / "win-unpacked" / "Saba Center.exe"
#: Where the app's own version is written: what it tells /api/v1/health, Site Settings, the hub
#: and the website's list of installations.
SERVER = ROOT / "app" / "server" / "__init__.py"
#: What names the installer and tells Windows its version.
PACKAGE = DESKTOP / "package.json"

#: The Pythons the app runs on (``start.bat`` holds the same range).
PYTHONS = ((3, 12), (3, 13), (3, 14))

#: What PyInstaller is told, after ``python -m PyInstaller``. The workflow says the same.
PYINSTALLER = (
    "--noconfirm",
    "--clean",
    "--onedir",
    "--name",
    "tgsell-backend",
    "--console",
    "--add-data",
    "alembic.ini;.",
    "--add-data",
    "app/server/migrations;app/server/migrations",
    "--add-data",
    "app/web/dist;app/web/dist",
    "--collect-submodules",
    "app.server",
    # The one part of the hub a desktop runs: the seal its imports are sent under (D235). It is
    # imported inside a function, which the analysis finds; named here so that the bundle does
    # not depend on that.
    "--hidden-import",
    "app.hub.sealing",
    # And the hub's token check (D259): center's door for a member's desktop. The desktop never
    # opens that door, but `app.server.main` imports it.
    "--collect-submodules",
    "app.hub.auth",
    "--collect-all",
    "alembic",
    "--collect-all",
    "cryptography",
    "--collect-all",
    "argon2",
    "--collect-all",
    "telethon",
    "--collect-all",
    "cryptg",
    "desktop_backend.py",
)

#: The rule for a version: ``--version``'s, and a tag's after its ``v``.
VERSION = re.compile(r"^\d+\.\d+\.\d+([-.+][0-9A-Za-z.-]+)?$")

#: The window's own tests, run in ``desktop/`` after ``npm ci`` and before anything is wrapped:
#: the port it asks for at every start (``port.test.cjs``), how closing it stops its server
#: (``stop.test.cjs``) and how the quit is wired (``quit.test.cjs``), what it says when its server
#: does not start (``startup.test.cjs``) and how the start is waited for and asked about
#: (``launch.test.cjs``), what a page may open, where it may go and what it may use
#: (``guard.test.cjs``), the zoom keys it keeps without a menu (``zoom.test.cjs``), ``main.cjs``
#: itself run against a stand-in for Electron
#: (``main.test.cjs``), and the fuses its program is packed with (``after-pack.test.cjs``), with
#: the @electron/fuses that npm ci has just installed, as electron-builder flips them with it.
#: The workflow runs the same list, and so does the release gate (``ci.yml``).
DESKTOP_TESTS = (
    "port.test.cjs",
    "stop.test.cjs",
    "quit.test.cjs",
    "startup.test.cjs",
    "launch.test.cjs",
    "guard.test.cjs",
    "zoom.test.cjs",
    "main.test.cjs",
    "after-pack.test.cjs",
    "update.test.cjs",
    "datafolder.test.cjs",
)

#: Electron's fuse wire in a packed program (``@electron/fuses``): this sentinel, then the wire's
#: version and its length, a byte each, then a byte a fuse, ``0`` off and ``1`` on (``r`` for one
#: this Electron has removed).
FUSE_SENTINEL = b"dL7pKGdnNz796PbbjQWNKmHXBZaB9tsX"
#: The wire's version 1, the fuses in its order (``FuseV1Options``).
FUSE_WIRE = (
    "RunAsNode",
    "EnableCookieEncryption",
    "EnableNodeOptionsEnvironmentVariable",
    "EnableNodeCliInspectArguments",
    "EnableEmbeddedAsarIntegrityValidation",
    "OnlyLoadAppFromAsar",
    "LoadBrowserProcessSpecificV8Snapshot",
    "GrantFileProtocolExtraPrivileges",
    "WasmTrapHandlers",
)
#: What ``desktop/scripts/after-pack.cjs`` flips, as the program that ships must have it (D240):
#: on (``True``) or off. A test holds the two equal.
FUSES = {
    "RunAsNode": False,
    "EnableCookieEncryption": True,
    "EnableNodeOptionsEnvironmentVariable": False,
    "EnableNodeCliInspectArguments": False,
    "OnlyLoadAppFromAsar": True,
    "GrantFileProtocolExtraPrivileges": False,
}

#: How long the bundled server is given to answer. It migrates an empty database first.
HEALTHY_WITHIN_SECONDS = 120

#: How long the packed window is given to start its server and have it answer: Electron's own
#: start, then the same first start as the bundle's.
WINDOW_WITHIN_SECONDS = 180


class Stop(Exception):
    """The build cannot go on, and the sentence says why."""


def say(text: str) -> None:
    print(f"\n== {text}", flush=True)


def run(command: list[str], *, cwd: Path = ROOT, env: dict[str, str] | None = None) -> None:
    print("   " + " ".join(command), flush=True)
    done = subprocess.run(command, cwd=cwd, env=env, check=False)
    if done.returncode != 0:
        raise Stop(f"{command[0]} ended with {done.returncode}: {' '.join(command)}")


def answer(command: list[str]) -> str | None:
    """What a command prints, or None when it is not there or does not end well."""
    try:
        done = subprocess.run(command, capture_output=True, text=True, check=False, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


# --------------------------------------------------------------------------- what is on the PC


def _version_of(python: str) -> tuple[int, int] | None:
    said = answer([python, "-c", "import sys; print(sys.version_info[0], sys.version_info[1])"])
    if not said:
        return None
    major, minor = said.split()
    return int(major), int(minor)


def find_python() -> str:
    """A Python from 3.12 to 3.14: the one running this, the launcher's, or one uv knows."""
    if sys.version_info[:2] in PYTHONS:
        return sys.executable
    candidates: list[str] = []
    for major, minor in PYTHONS:
        wanted = f"{major}.{minor}"
        found = answer(["py", f"-{wanted}", "-c", "import sys; print(sys.executable)"])
        if found:
            candidates.append(found)
        for uv in (["uv"], [sys.executable, "-m", "uv"]):
            found = answer([*uv, "python", "find", wanted])
            if found:
                candidates.append(found)
    for candidate in candidates:
        if _version_of(candidate) in PYTHONS:
            return candidate
    running = f"{sys.version_info[0]}.{sys.version_info[1]}"
    raise Stop(
        f"No Python from 3.12 to 3.14 was found (this one is {running}). Install Python 3.12 "
        "from https://www.python.org/downloads/windows/, or run: uv python install 3.12"
    )


def find_npm() -> str:
    node = shutil.which("node")
    npm = shutil.which("npm")
    if not node or not npm:
        raise Stop(
            "Node was not found. Install Node 22 from https://nodejs.org and run this again."
        )
    said = answer([node, "-p", "process.versions.node"]) or ""
    parts = tuple(int(part) for part in said.split(".")[:2]) if said else (0, 0)
    # Vite 8 builds on 20.19 or later, and on 22.12 or later; not on 21, nor on an early 22.
    if not (parts >= (22, 12) or (parts[0] == 20 and parts >= (20, 19))):
        raise Stop(f"Node {said or '?'} is too old to build the interface. Install Node 22.")
    return npm


def the_version(asked: str | None = None) -> str:
    """The one version the app and its installer carry, or the reason there is none.

    The app tells everything that asks the ``__version__`` in ``app/server/__init__.py``: its
    ``/api/v1/health``, Site Settings, the hub and the website's list of installations. The
    installer is named, and Windows told its version, by ``desktop/package.json``. The two are
    set together, by hand, before a build (``docs/DESKTOP_BUILD.md``), and a version asked for,
    with ``--version`` or by a tag, must be theirs. Until 2026-11-25 either named the installer
    alone: an installer called 0.2.2 would have put on a PC an app that said 0.2.1, and nobody
    could have told which PCs had taken it (install review, installer A9, D242).
    """
    app, window = _what_the_files_say()
    if app != window or (asked and asked != app):
        wanted = (
            f"This build is to be {asked}, but" if asked else "The app and its installer differ:"
        )
        raise Stop(
            f"{wanted} app/server/__init__.py says {app} and desktop/package.json {window}. "
            "Set both to the version being built (docs/DESKTOP_BUILD.md) and build again."
        )
    # Both files agreeing is not enough: a run started by hand asks for no version, and the
    # installer would be named after whatever they say (rev:release-workflow-2/3).
    if not VERSION.match(app):
        raise Stop(f"{app} is not a version: write it as 1.2.3 in both files.")
    return app


def _what_the_files_say() -> tuple[str, str]:
    """The version ``app/server/__init__.py`` says, and the one ``desktop/package.json`` says."""
    found = re.search(r'^__version__ = "([^"]+)"$', SERVER.read_text(encoding="utf-8"), re.M)
    app = found.group(1) if found else "nothing"
    window = str(json.loads(PACKAGE.read_text(encoding="utf-8")).get("version", "nothing"))
    return app, window


def _tag_again(tag: str) -> str:
    """How a tag that may not publish is taken back. A run started again builds the same
    commit, and the tag's name cannot be pushed again while it is there, on that PC or on GitHub."""
    return (
        "Delete it on the PC it was pushed from and on GitHub "
        f"(git tag -d {tag}, then git push --delete origin {tag})"
    )


def the_tagged_version(tag: str) -> str:
    """The version a tag publishes, or the reason it may not: the tag is ``v`` and the version
    both files say (``the_version``).

    The workflow checked this in PowerShell, and its message said, of a tag that named another
    version, to set both files to it and tag the merge: not that the tag had to be deleted
    first, which nothing else would say (install review, second round).
    """
    app, window = _what_the_files_say()
    asked = tag.removeprefix("v")
    if tag.startswith("v") and VERSION.match(asked) and asked == app == window:
        return app
    if not (tag.startswith("v") and VERSION.match(asked)):
        raise Stop(
            f"{tag} does not name a version: a release's tag is written v1.2.3. {_tag_again(tag)}."
        )
    files = (
        f"app/server/__init__.py and desktop/package.json say {app}"
        if app == window
        else f"app/server/__init__.py says {app} and desktop/package.json {window}"
    )
    raise Stop(
        f"{tag} names {asked}, and {files}: a tag names the version both say. {_tag_again(tag)}, "
        "set both files to the version being released, merge that into main, and tag the merge "
        "once its deploy run has passed the release gate."
    )


def the_tag_is_on_main(tag: str) -> None:
    """Stop unless the commit checked out, the tag's, is on main: ``v0.2.0`` was tagged on one
    that main took eighty minutes later, with the review's fixes it did not have, and was
    published all the same (install review, download A3). Asked of ``origin/main``, which the
    tag build fetches with all its history."""

    def git(*asked: str) -> subprocess.CompletedProcess[str]:
        try:
            return subprocess.run(
                ["git", *asked], cwd=ROOT, capture_output=True, text=True, check=False
            )
        except OSError as missing:
            raise Stop(f"Whether {tag} is on main could not be asked: {missing}.") from None

    on_main = git("merge-base", "--is-ancestor", "HEAD", "origin/main")
    if on_main.returncode == 0:
        return
    if on_main.returncode != 1:
        said = on_main.stderr.strip() or f"git ended with {on_main.returncode}"
        raise Stop(
            f"Whether {tag} is on main could not be asked: {said}. The tag build checks out all "
            "of main's history (fetch-depth: 0) to ask it."
        )
    commit = git("rev-parse", "--short", "HEAD").stdout.strip() or "its commit"
    raise Stop(
        f"{tag} is on {commit}, which is not on main. {_tag_again(tag)}, merge {commit} into "
        "main, and tag the merge once its deploy run has passed the release gate."
    )


# ------------------------------------------------------------------------------- the steps


def build_interface(npm: str, *, keep_modules: bool) -> None:
    say("The interface")
    if not (keep_modules and (WEB / "node_modules").is_dir()):
        run([npm, "ci", "--no-audit", "--no-fund"], cwd=WEB)
    run([npm, "run", "build"], cwd=WEB)
    if not (WEB / "dist" / "index.html").is_file():
        raise Stop("The interface was built, and app/web/dist/index.html is not there.")


def bundle_server(python: str) -> None:
    say("The server, its Python and the interface, as one folder")
    venv_python = VENV / "Scripts" / "python.exe"
    if not venv_python.is_file() or _version_of(str(venv_python)) not in PYTHONS:
        shutil.rmtree(VENV, ignore_errors=True)
        VENV.parent.mkdir(parents=True, exist_ok=True)
        run([python, "-m", "venv", str(VENV)])
    pip = [str(venv_python), "-m", "pip", "install", "--disable-pip-version-check", "-q"]
    run([*pip, "-r", "requirements-build.txt"])
    shutil.rmtree(BUNDLE, ignore_errors=True)
    run([str(venv_python), "-m", "PyInstaller", *PYINSTALLER])
    if not (BUNDLE / "tgsell-backend.exe").is_file():
        raise Stop(
            "PyInstaller ended well, and dist/tgsell-backend/tgsell-backend.exe is not there."
        )


def _a_free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def prove_it_starts(version: str) -> str:
    """Start the bundle as the desktop app does, and ask it whether it is healthy and which
    version it is, which must be ``version``: a bundle built from other code is not wrapped.

    With what ``desktop/main.cjs`` gives the server it starts, and in a data folder of its own,
    which is removed afterwards: the PC's own installation, if it has one, is in
    ``%LOCALAPPDATA%`` and is not opened, read or migrated by this.
    """
    say("Does the bundle start?")
    if not (BUNDLE / "tgsell-backend.exe").is_file():
        raise Stop(f"{BUNDLE / 'tgsell-backend.exe'} is not there: PyInstaller makes it (step 2).")
    port = _a_free_port()
    scratch = Path(tempfile.mkdtemp(prefix="saba-center-installer-"))
    env = {
        **os.environ,
        "TGSELL_DATA_DIR": str(scratch / "data"),
        "TGSELL_HOST": "127.0.0.1",
        "TGSELL_PORT": str(port),
        "TGSELL_OPEN_BROWSER": "false",
        # The window says it is the installed app's (D237), and the server then starts as only
        # an installed copy does: uvicorn's console kept to the server, no access log, and no
        # console for the app's own log. Without it this started the server start.bat runs, and
        # a fault in that start alone would pass here and ship (install review, second round).
        "TGSELL_WINDOW_SHELL": "electron",
    }
    (scratch / "data").mkdir()
    log = scratch / "server.log"
    url = f"http://127.0.0.1:{port}/api/v1/health"
    healthy: str | None = None
    with log.open("wb") as out:
        server = subprocess.Popen(
            [str(BUNDLE / "tgsell-backend.exe")], cwd=scratch, env=env, stdout=out, stderr=out
        )
        try:
            deadline = time.monotonic() + HEALTHY_WITHIN_SECONDS
            while healthy is None and time.monotonic() < deadline and server.poll() is None:
                try:
                    with urllib.request.urlopen(url, timeout=2) as reply:
                        if reply.status == 200:
                            body = json.loads(reply.read().decode("utf-8"))
                            healthy = str(body.get("version", "?"))
                except (urllib.error.URLError, OSError, ValueError):
                    pass
                if healthy is None:
                    time.sleep(0.5)
        finally:
            server.terminate()
            try:
                server.wait(timeout=20)
            except subprocess.TimeoutExpired:
                server.kill()
    said = log.read_text(encoding="utf-8", errors="replace")[-3000:]
    shutil.rmtree(scratch, ignore_errors=True)
    if healthy is None:
        raise Stop(
            "The bundled server did not answer /api/v1/health within "
            f"{HEALTHY_WITHIN_SECONDS} seconds. The last it said:\n{said}"
        )
    print(f"   healthy on port {port}: version {healthy}", flush=True)
    if healthy != version:
        raise Stop(
            f"The bundled server says it is {healthy}, and this build is {version}: it was not "
            "built from this checkout. Build it again."
        )
    return healthy


def _asked(url: str, *, method: str = "GET") -> tuple[int, str, str] | None:
    """Status, content type and body of a local request, or None when nothing answered."""
    request = urllib.request.Request(url, method=method, headers={"X-Requested-With": "tg-sell"})
    try:
        with urllib.request.urlopen(request, timeout=2) as reply:
            body = reply.read(256 * 1024).decode("utf-8", "replace")
            return reply.status, reply.headers.get("Content-Type", ""), body
    except urllib.error.HTTPError as refused:
        return refused.code, refused.headers.get("Content-Type", ""), ""
    except (urllib.error.URLError, OSError, ValueError):
        return None


def _the_version_it_says(port: int) -> str | None:
    said = _asked(f"http://127.0.0.1:{port}/api/v1/health")
    if said is None or said[0] != 200:
        return None
    try:
        return str(json.loads(said[2]).get("version", "?"))
    except ValueError:
        return "?"


def _serves_the_page(port: int) -> bool:
    """The address the window opens answers with the app's page, which a bundle without the
    built interface does not: it says in JSON that the frontend is not built."""
    said = _asked(f"http://127.0.0.1:{port}/")
    return said is not None and said[0] == 200 and "text/html" in said[1] and 'id="root"' in said[2]


def _end_with_all_it_started(program: subprocess.Popen[bytes], port: int | None) -> None:
    """End the window, its Chromium processes and the server it started: on Windows the whole
    tree (``taskkill /T``), elsewhere the session it was started in. A server that answers
    still, should the window have ended before it could be taken with it, is asked to stop the
    way the window's own Exit asks."""
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/PID", str(program.pid), "/T", "/F"], capture_output=True, check=False
        )
    else:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(program.pid, signal.SIGKILL)
    try:
        program.wait(timeout=20)
    except subprocess.TimeoutExpired:
        program.kill()
    if port is None:
        return
    deadline = time.monotonic() + 15
    asked = False
    while time.monotonic() < deadline and _the_version_it_says(port) is not None:
        if not asked:
            asked = True
            _asked(f"http://127.0.0.1:{port}/api/v1/system/shutdown", method="POST")
        time.sleep(0.5)


def the_fuses_of(program: Path) -> dict[str, str]:
    """Each fuse's state in a packed program, by name: ``"0"``, ``"1"`` or ``"r"``. Read from the
    wire as ``@electron/fuses`` reads it, at the first sentinel."""
    data = program.read_bytes()
    at = data.find(FUSE_SENTINEL)
    if at < 0:
        raise Stop(
            f"{program} has no Electron fuse wire: it is not the program electron-builder packs."
        )
    at += len(FUSE_SENTINEL)
    version, length = data[at], data[at + 1]
    if version != 1:
        raise Stop(
            f"{program}'s fuse wire is version {version}, and this build reads version 1. Read "
            "@electron/fuses' FuseV1Options for the new one, and FUSE_WIRE here with it."
        )
    wire = data[at + 2 : at + 2 + length]
    return {name: chr(wire[index]) for index, name in enumerate(FUSE_WIRE[: len(wire)])}


def prove_the_fuses(program: Path) -> None:
    """The packed program's fuses, read back from it, are as ``after-pack.cjs`` flips them.

    The hook stops the build on a program whose wire it cannot find, but nothing read the fuses
    of the program that ships: a hook left out of ``package.json``, or an option it no longer
    names, would have shipped Electron's defaults, a program that runs as a plain Node and takes
    ``NODE_OPTIONS`` and ``--inspect`` (install review, second pass).
    """
    say("Are the packed program's fuses flipped?")
    if not program.is_file():
        raise Stop(f"{program} is not there: electron-builder makes it (step 4).")
    found = the_fuses_of(program)
    said = {"0": "off", "1": "on", "r": "removed"}
    wrong = [
        f"{name} is {said.get(found.get(name, ''), 'not on its wire')}"
        for name, on in FUSES.items()
        if found.get(name) != ("1" if on else "0")
    ]
    if wrong:
        raise Stop(
            f"The packed program's fuses are not as desktop/scripts/after-pack.cjs flips them: "
            f"{', '.join(wrong)}. The installer would ship them so. Build it again."
        )
    print("   " + ", ".join(f"{name} {'on' if on else 'off'}" for name, on in FUSES.items()))


def prove_the_window_starts(version: str) -> str:
    """Start the packed program as a person starts it, and ask the server it starts whether it
    is healthy, which version it is, and whether it serves the app's page; then end it, and all
    it started.

    The bundle's start (``prove_it_starts``) does not reach what electron-builder adds: the
    program with its fuses flipped (D240), the ``main.cjs`` it loads from ``app.asar`` with what
    that asks for, where it finds its server (``extraResources``), and the environment and port
    it starts it with. A fault there would pass every other step and ship (install review,
    startup A4). With a ``%LOCALAPPDATA%`` of its own, removed afterwards: the PC's own
    installation, if it has one, is not opened, and its port is not taken.
    """
    say("Does the packed window start?")
    if not WINDOW.is_file():
        raise Stop(f"{WINDOW} is not there: electron-builder makes it (step 4).")
    scratch = Path(tempfile.mkdtemp(prefix="saba-center-window-"))
    folder = scratch / "Local" / "Saba Center"
    (scratch / "Local").mkdir()
    env = {**os.environ, "LOCALAPPDATA": str(scratch / "Local")}
    port: int | None = None
    healthy: str | None = None
    page = False
    program = subprocess.Popen(
        [str(WINDOW)], cwd=scratch, env=env, start_new_session=sys.platform != "win32"
    )
    try:
        deadline = time.monotonic() + WINDOW_WITHIN_SECONDS
        while healthy is None and time.monotonic() < deadline and program.poll() is None:
            if port is None:
                try:
                    port = int((folder / "desktop-port").read_text(encoding="utf-8").strip())
                except (OSError, ValueError):
                    port = None
            if port is not None:
                healthy = _the_version_it_says(port)
            if healthy is None:
                time.sleep(0.5)
        if healthy is not None and port is not None:
            page = _serves_the_page(port)
    finally:
        ended = program.poll()
        _end_with_all_it_started(program, port)
    console = folder / "data" / "logs" / "backend-console.log"
    said = (
        console.read_text(encoding="utf-8", errors="replace")[-3000:]
        if console.is_file()
        else "(nothing: its server's console was never written)"
    )
    shutil.rmtree(scratch, ignore_errors=True)
    if healthy is None:
        how = f"it ended with code {ended}" if ended is not None else "it was still running"
        where = f"on port {port}" if port is not None else "and wrote down no port"
        raise Stop(
            f"The packed window's server did not answer /api/v1/health within "
            f"{WINDOW_WITHIN_SECONDS} seconds {where}; {how}. Its server's console said:\n{said}"
        )
    print(f"   healthy on port {port}: version {healthy}", flush=True)
    if healthy != version:
        raise Stop(
            f"The packed window's server says it is {healthy}, and this build is {version}: "
            "the installer would carry another build's server. Build it again."
        )
    if not page:
        raise Stop(
            f"The packed window's server answered its health on port {port} and did not serve "
            "the app's page at /: the installer would open on nothing. Build it again."
        )
    return healthy


def wrap(npm: str, *, version: str, keep_modules: bool) -> Path:
    say("The installer")
    shutil.rmtree(STAGED, ignore_errors=True)
    shutil.copytree(BUNDLE, STAGED)
    if not (keep_modules and (DESKTOP / "node_modules").is_dir()):
        run([npm, "ci", "--no-audit", "--no-fund"], cwd=DESKTOP)
    node = shutil.which("node") or "node"
    run([node, "--check", "main.cjs"], cwd=DESKTOP)
    run([node, "--test", *DESKTOP_TESTS], cwd=DESKTOP)
    # electron-builder names the installer from desktop/package.json, which says `version`
    # (`the_version`): nothing is told it for this build alone.
    run([npm, "run", "package"], cwd=DESKTOP)
    installer = RELEASE / f"Saba-Center-Setup-{version}.exe"
    if not installer.is_file():
        raise Stop(f"electron-builder ended well, and {installer} is not there.")
    return installer


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build Saba Center's Windows installer.")
    asked = parser.add_mutually_exclusive_group()
    asked.add_argument(
        "--version",
        help="the version this build is to be: it stops unless app/server/__init__.py and "
        "desktop/package.json both say it",
    )
    asked.add_argument(
        "--tag",
        help="the tag this build publishes, v and its version: it stops unless both files say "
        "that version and the commit checked out is on main (the tag build)",
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="only check the version, and the tag with --tag, print the version and build "
        "nothing (the workflow's first step, whose output names the installer)",
    )
    parser.add_argument(
        "--keep-modules",
        action="store_true",
        help="do not reinstall a node_modules folder that is already there",
    )
    parser.add_argument(
        "--prove-only",
        action="store_true",
        help="only start dist/tgsell-backend, which PyInstaller has made, and ask it whether it "
        "is healthy and which version it is (the tag build runs this before it wraps the bundle)",
    )
    parser.add_argument(
        "--prove-window",
        action="store_true",
        help="only read the fuses of release/win-unpacked/Saba Center.exe, which electron-builder "
        "has made, start it, and ask the server it starts whether it is healthy, which version it "
        "is and whether it serves the app's page (the tag build runs this after it builds the "
        "installer)",
    )
    args = parser.parse_args(argv)

    try:
        if args.version and not VERSION.match(args.version):
            raise Stop(f"{args.version} is not a version: write it as 1.2.3.")
        if args.tag:
            built = the_tagged_version(args.tag)
            the_tag_is_on_main(args.tag)
        else:
            built = the_version(args.version)
        # The version alone, on its own line: the workflow names the installer with it.
        if args.check_only:
            print(built, flush=True)
            return 0
        if sys.platform != "win32":
            raise Stop("The installer is a Windows program and is built on Windows.")
        if args.prove_only or args.prove_window:
            if args.prove_only:
                prove_it_starts(built)
            if args.prove_window:
                prove_the_fuses(WINDOW)
                prove_the_window_starts(built)
            return 0
        started = time.monotonic()
        python = find_python()
        npm = find_npm()
        print(f"   Python: {python}\n   npm:    {npm}", flush=True)
        build_interface(npm, keep_modules=args.keep_modules)
        bundle_server(python)
        prove_it_starts(built)
        installer = wrap(npm, version=built, keep_modules=args.keep_modules)
        prove_the_fuses(WINDOW)
        prove_the_window_starts(built)
    except Stop as stop:
        print(f"\n[!] {stop}", file=sys.stderr, flush=True)
        return 1

    minutes = (time.monotonic() - started) / 60
    say(f"Built in {minutes:.0f} min")
    print(f"   {installer}")
    print(f"   {installer.stat().st_size:,} bytes")
    print(f"   SHA-256 {sha256(installer)}")
    # The same manifest the tag build uploads beside the installer (DA-02), so a build made
    # here can be imported on the website's Desktop apps page as well.
    commit = answer(["git", "rev-parse", "HEAD"])
    print(f"   manifest {_manifest_script().write(installer, version=built, commit=commit)}")
    return 0


def _manifest_script() -> ModuleType:
    """``scripts/release_manifest.py``, loaded by its path: this file is run as a script and
    loaded by tests from its path too, so ``scripts`` is not a package either way."""
    spec = importlib.util.spec_from_file_location(
        "release_manifest", Path(__file__).with_name("release_manifest.py")
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


if __name__ == "__main__":
    raise SystemExit(main())
