"""What `start.bat` must check before it starts the app.

Two things have now gone wrong twice on two different machines, for the same reason: the
repository moved and the machine did not follow it.

* **A new pin arrives and the virtualenv keeps the old set.** the launcher tested this by
  importing `telethon` — which cannot notice a dependency that was *added*. `python-socks`,
  `cryptg` and `python-multipart` were caught by a failing test in §53; `segno` was not caught
  at all, because it is imported lazily and would only have raised at 2FA enrolment.
* **The UI is rebuilt into `dist/`, and the launcher only built it when `dist/index.html` was
  absent.** A build 14 commits behind the source it serves is not absent, so it was served.
* **The interface's packages were installed only when `node_modules` was absent** — the same
  fault a third time (2026-10-07). A pull that moved a package in `package-lock.json` left the
  old one installed for good; that day it was a security fix that would have reached no machine
  that had installed once already.

None is subtle once looked for, and none had anything to check it. This module is that check,
and `start.bat` calls it on every start.

**Standard library only, and no imports from the rest of the app.** It runs *before*
`pip install`, on a virtualenv that may be missing everything, so anything else would make the
diagnostic fail in exactly the situation it exists to diagnose.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
REQUIREMENTS = REPO_ROOT / "requirements.txt"
WEB = REPO_ROOT / "app" / "web"
DIST_INDEX = WEB / "dist" / "index.html"
LOCKFILE = WEB / "package-lock.json"

#: The settings file this project used to read, and the names an editor saved it under
#: instead (Windows Explorer will not start a file name with a dot, and Notepad adds `.txt`).
#: **None of them is read any more** (**D101**): settings are kept in the database and changed
#: in the app. One that is still in the folder is said, by name and by the names of what is in
#: it, because the operator may still believe in it — 2026-10-07, `env`, a kookeey identity
#: unused and a dozen imported accounts unreachable on `auth_failed`, with no word from anyone.
SETTINGS_DIR = REPO_ROOT
SETTINGS_FILES = (".env", "env", "env.txt", ".env.txt")
#: A line of ours in such a file: `TGSELL_SOMETHING = value`, value not empty.
_OUR_LINE = re.compile(r"^\s*(TGSELL_[A-Z0-9_]+)\s*=\s*(\S.*)$")
#: npm's own record of what it installed, rewritten by every install that changes anything.
INSTALLED_LOCK = WEB / "node_modules" / ".package-lock.json"

#: Sources whose change should force a rebuild. `src/` plus the files that decide how it is
#: built — a Tailwind or Vite change alters the output without touching a single component.
#: `public/` is copied into `dist/` as it is: the theme script and the icon live there.
UI_SOURCES = ("src", "public", "index.html", "package.json", "package-lock.json")
UI_CONFIG_GLOBS = ("vite.config.*", "tailwind.config.*", "postcss.config.*", "tsconfig*.json")

_PIN = re.compile(r"^\s*([A-Za-z0-9_.\-]+)\s*(?:\[[^\]]*\])?\s*==\s*([^\s;#]+)")


def _normalise(name: str) -> str:
    """PEP 503 normalisation, so `python-socks` and `python_socks` are one name."""
    return re.sub(r"[-_.]+", "-", name).lower()


def pinned() -> dict[str, str]:
    """Every `name==version` in requirements.txt, comments and extras stripped."""
    out: dict[str, str] = {}
    if not REQUIREMENTS.exists():
        return out
    for raw in REQUIREMENTS.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        match = _PIN.match(line)
        if match:
            out[_normalise(match.group(1))] = match.group(2).strip()
    return out


def dependency_drift() -> list[tuple[str, str, str | None]]:
    """`(package, required, installed_or_None)` for everything that does not match."""
    try:
        from importlib.metadata import PackageNotFoundError, version
    except ImportError:  # pragma: no cover - importlib.metadata is stdlib since 3.8
        return []

    drift: list[tuple[str, str, str | None]] = []
    for name, want in sorted(pinned().items()):
        try:
            got = version(name)
        except PackageNotFoundError:
            drift.append((name, want, None))
            continue
        except Exception:  # pragma: no cover - a broken dist must not stop the app starting
            continue
        if got != want:
            drift.append((name, want, got))
    return drift


def modules_drift() -> list[tuple[str, str, str | None]]:
    """`(package, locked, installed_or_None)` for each package `node_modules` does not match.

    By content, not by timestamp: npm need not rewrite its record when there is nothing to do,
    and a check that asked for an install it could never satisfy would run one on every start.
    A package the lockfile marks optional may be absent — npm lists every platform's build of
    esbuild and installs this machine's — but a version that differs is drift either way.
    """
    locked = json.loads(LOCKFILE.read_text(encoding="utf-8")).get("packages", {})
    installed = json.loads(INSTALLED_LOCK.read_text(encoding="utf-8")).get("packages", {})
    drift: list[tuple[str, str, str | None]] = []
    for path, entry in locked.items():
        if not path.startswith("node_modules/"):
            continue
        want = str(entry.get("version", ""))
        got = installed.get(path)
        if got is None:
            if not (entry.get("optional") or entry.get("devOptional")):
                drift.append((path.removeprefix("node_modules/"), want, None))
        elif str(got.get("version", "")) != want:
            drift.append((path.removeprefix("node_modules/"), want, str(got.get("version", ""))))
    return drift


def leftover_settings() -> list[tuple[Path, list[str]]]:
    """Settings files still in the project folder, each with the names of what it holds.

    Names only, never a value: one of them is the proxy account's password. A file with no
    line of ours in it is somebody else's and is not reported. Nothing is read *from* these
    files and nothing is imported out of them — a file that has decided nothing for a month
    does not get to decide the passphrase, the data folder or the proxy identity because the
    app was updated. Nothing deletes them either: the file is the operator's.
    """
    found: list[tuple[Path, list[str]]] = []
    for name in SETTINGS_FILES:
        path = SETTINGS_DIR / name
        try:
            if not path.is_file():
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        names: list[str] = []
        for line in text.splitlines():
            ours = _OUR_LINE.match(line)
            if ours and ours.group(1) not in names:
                names.append(ours.group(1))
        if names:
            found.append((path, names))
    return found


def launcher_choices() -> dict[str, str]:
    """What the operator chose in the app that `start.bat` must act on before the app runs.

    One thing today: whether to ask Windows for Administrator rights. The launcher cannot ask
    the server — it is not running yet — and it used to read the answer from `.env`. It is a
    Site Settings row now, so this reads that row straight out of `data/app.db`, read-only,
    with the standard library, and prints `NAME=value` for the launcher to take.

    **Only what was chosen is printed.** No row, no line, and the launcher keeps its own
    default. And nothing here can stop a start: no database, a locked one, or a file a power
    cut left half-written are all "nobody chose anything".
    """
    import os
    import sqlite3
    from urllib.parse import quote

    database = Path(os.environ.get("TGSELL_DATA_DIR") or REPO_ROOT / "data") / "app.db"
    try:
        # Read-only is the whole of the care taken here: opened any other way, asking this
        # question on a new machine would leave an empty `app.db` behind for the app to find.
        connection = sqlite3.connect(
            f"file:{quote(database.as_posix(), safe='/:')}?mode=ro", uri=True, timeout=1
        )
        try:
            row = connection.execute(
                "SELECT value FROM settings WHERE key = ?", ("config.run_as_admin",)
            ).fetchone()
        finally:
            connection.close()
    except sqlite3.Error:
        return {}
    if row is None:
        return {}
    try:
        chosen = json.loads(row[0]) if isinstance(row[0], str) else row[0]
    except ValueError:
        return {}
    if isinstance(chosen, bool):
        return {"RUN_AS_ADMIN": "true" if chosen else "false"}
    return {}


def _newest_source_mtime() -> float:
    newest = 0.0
    for entry in UI_SOURCES:
        path = WEB / entry
        if path.is_file():
            newest = max(newest, path.stat().st_mtime)
        elif path.is_dir():
            for child in path.rglob("*"):
                if child.is_file():
                    newest = max(newest, child.stat().st_mtime)
    for pattern in UI_CONFIG_GLOBS:
        for path in WEB.glob(pattern):
            if path.is_file():
                newest = max(newest, path.stat().st_mtime)
    return newest


def ui_state() -> tuple[str, float, float]:
    """`(state, built_at, newest_source)`, where state is `missing` · `stale` · `fresh`."""
    if not DIST_INDEX.exists():
        return "missing", 0.0, _newest_source_mtime()
    built = DIST_INDEX.stat().st_mtime
    newest = _newest_source_mtime()
    return ("stale" if newest > built else "fresh"), built, newest


def _report_deps() -> int:
    drift = dependency_drift()
    if not drift:
        return 0
    print("Dependencies do not match requirements.txt:")
    for name, want, got in drift:
        print(f"  {name}: need {want}, {'not installed' if got is None else 'have ' + got}")
    return 1


def _report_settings() -> int:
    found = leftover_settings()
    if not found:
        return 0
    for path, names in found:
        print(f"  [!] {path.name} is in the project folder and is not read: settings are kept")
        print("      in the app now (Settings, Site Settings; the proxy account on Connects).")
        print(f"      It holds {len(names)} setting(s), none of them in effect:")
        for name in names:
            print(f"        {name}")
    print("      Set the ones you still want in the app, then delete the file.")
    print("")
    return 1


def _report_launcher() -> int:
    for name, value in launcher_choices().items():
        print(f"{name}={value}")
    return 0


def _report_modules() -> int:
    if not INSTALLED_LOCK.exists():
        print("The interface's packages have never been installed.")
        return 1
    try:
        drift = modules_drift()
    except (OSError, ValueError):
        print("npm's record of what it installed cannot be read, so the packages reinstall.")
        return 1
    if not drift:
        return 0
    print("The interface's packages do not match package-lock.json:")
    for name, want, got in drift[:10]:
        print(f"  {name}: need {want}, {'not installed' if got is None else 'have ' + got}")
    if len(drift) > 10:
        print(f"  ...and {len(drift) - 10} more")
    return 1


def _report_ui() -> int:
    state, built, newest = ui_state()
    if state == "fresh":
        return 0
    if state == "missing":
        print("The interface has never been built.")
    else:
        from datetime import datetime

        stamp = datetime.fromtimestamp(built).strftime("%Y-%m-%d %H:%M")
        change = datetime.fromtimestamp(newest).strftime("%Y-%m-%d %H:%M")
        print(f"The built interface is older than its source (built {stamp}, changed {change}).")
    return 1


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    what = argv[0] if argv else "all"
    if what == "deps":
        return _report_deps()
    if what == "ui":
        return _report_ui()
    if what == "modules":
        return _report_modules()
    if what == "settings":
        return _report_settings()
    if what == "launcher":
        return _report_launcher()
    return 1 if (_report_deps() or _report_ui()) else 0


if __name__ == "__main__":  # pragma: no cover - exercised through start.bat
    raise SystemExit(main())
