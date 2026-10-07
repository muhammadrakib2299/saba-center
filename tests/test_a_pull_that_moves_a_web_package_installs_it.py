"""A pull that moves a package in the interface's lockfile installs it on the next start.

`run.cmd` installed `app/web/node_modules` only when the folder was absent, so a pull that moved
a package left the old one in place for good. On 2026-10-07 that was a security fix —
source-map-js 1.2.2, `bugs.md` §7 — which would have reached no machine that had installed once
already. The operator asked the same day for `start.bat` to carry everything that changed.

`preflight modules` now compares `node_modules` with the lockfile package by package, the way
`preflight deps` compares the virtualenv with `requirements.txt`, and `run.cmd` installs when they
differ. By content, not by timestamp: npm need not touch its own record when there is nothing to
do, and a check that asks for an install it can never satisfy would run one on every start.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.server import preflight

ROOT = Path(__file__).resolve().parents[1]

#: The repository's lockfile, in miniature: a build tool, a runtime package, and a platform
#: build for another machine — which npm lists and, rightly, never installs here.
LOCKED = {
    "": {"name": "web", "version": "0.1.0"},
    "node_modules/source-map-js": {"version": "1.2.2", "dev": True},
    "node_modules/react": {"version": "19.0.0"},
    "node_modules/@esbuild/linux-x64": {"version": "0.25.12", "optional": True, "os": ["linux"]},
}

#: What npm records in `node_modules/.package-lock.json` after installing exactly that.
INSTALLED = {
    "node_modules/source-map-js": {"version": "1.2.2", "dev": True},
    "node_modules/react": {"version": "19.0.0"},
}


def _write(path: Path, packages: dict[str, dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"name": "web", "lockfileVersion": 3, "packages": packages}), encoding="utf-8"
    )


@pytest.fixture()
def web(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An `app/web` of its own: the lockfile, and whatever `node_modules` the test gives it."""
    monkeypatch.setattr(preflight, "LOCKFILE", tmp_path / "package-lock.json")
    monkeypatch.setattr(
        preflight, "INSTALLED_LOCK", tmp_path / "node_modules" / ".package-lock.json"
    )
    _write(tmp_path / "package-lock.json", LOCKED)
    return tmp_path


def _installed(web: Path, packages: dict[str, dict]) -> None:
    _write(web / "node_modules" / ".package-lock.json", packages)


def test_installed_as_locked_starts_without_an_install(web: Path) -> None:
    _installed(web, INSTALLED)
    assert preflight.modules_drift() == []
    assert preflight.main(["modules"]) == 0


def test_a_package_the_pull_moved_is_named(web: Path, capsys) -> None:
    _installed(web, {**INSTALLED, "node_modules/source-map-js": {"version": "1.2.1"}})

    assert preflight.modules_drift() == [("source-map-js", "1.2.2", "1.2.1")]
    assert preflight.main(["modules"]) == 1
    assert "source-map-js: need 1.2.2, have 1.2.1" in capsys.readouterr().out


def test_a_package_the_pull_added_is_named(web: Path, capsys) -> None:
    _installed(web, {"node_modules/react": {"version": "19.0.0"}})

    assert preflight.modules_drift() == [("source-map-js", "1.2.2", None)]
    assert preflight.main(["modules"]) == 1
    assert "source-map-js: need 1.2.2, not installed" in capsys.readouterr().out


def test_a_platform_build_for_another_machine_is_not_missing(web: Path) -> None:
    """npm lists every platform's esbuild and installs this one's. Asking for the others would
    run `npm install` on every start for ever."""
    _installed(web, INSTALLED)
    assert "node_modules/@esbuild/linux-x64" not in INSTALLED
    assert preflight.modules_drift() == []


def test_a_scoped_package_is_named_with_its_scope(web: Path) -> None:
    _write(
        web / "package-lock.json",
        {**LOCKED, "node_modules/@tailwindcss/vite": {"version": "4.1.0", "dev": True}},
    )
    _installed(web, {**INSTALLED, "node_modules/@tailwindcss/vite": {"version": "4.0.9"}})
    assert preflight.modules_drift() == [("@tailwindcss/vite", "4.1.0", "4.0.9")]


def test_never_installed_says_so(web: Path, capsys) -> None:
    assert preflight.main(["modules"]) == 1
    assert "never been installed" in capsys.readouterr().out


def test_an_unreadable_record_is_an_install_not_a_crash(web: Path, capsys) -> None:
    """A half-written `.package-lock.json` — an install killed midway — must not stop the app
    starting with a traceback. It is answered the only way that can repair it."""
    record = web / "node_modules" / ".package-lock.json"
    record.parent.mkdir(parents=True)
    record.write_text('{"packages": {', encoding="utf-8")
    assert preflight.main(["modules"]) == 1
    assert "reinstall" in capsys.readouterr().out


def test_run_cmd_installs_what_moved_before_it_builds() -> None:
    """The order matters: a build against the old packages would be called fresh and served."""
    script = (ROOT / "run.cmd").read_text(encoding="utf-8")
    modules = script.index("app.server.preflight modules")
    assert modules < script.index("app.server.preflight ui"), "install first, then build"
    assert "call :install_modules" in script
    assert "\n:install_modules\n" in script
