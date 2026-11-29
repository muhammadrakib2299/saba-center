"""A start installs the interface's packages exactly as the lockfile says, and leaves it alone.

`start.bat`'s engine ran `npm install` whenever `node_modules` did not match
`app/web/package-lock.json`, and before a build when `node_modules` was absent. `npm install`
resolves the tree and *writes* the lockfile. The npm 10 that comes with the portable Node 22.20.0
drops the `libc` fields Dependabot's npm 11 wrote, so the first start on an operator's machine left
the lockfile modified. It slipped into `723ffa9` once and had to be put back (`docs/TODO.md`,
2026-11-09). `npm ci` installs exactly the lock and never writes it.

`npm install` stays, as the fallback when `ci` refuses — a lockfile that no longer matches
`package.json` — so a start is never stopped by it. Both callers go through one routine, so the
rule is in one place.
"""

from __future__ import annotations

from pathlib import Path

from test_start_bat_loads_the_code_in_its_folder import _code, _section

START = Path(__file__).resolve().parents[1] / "start.bat"


def _text() -> str:
    return START.read_text(encoding="utf-8")


def test_the_packages_are_installed_with_npm_ci_and_install_is_only_the_fallback():
    routine = _code(_section(_text(), "npm_ci"))
    lines = [ln.strip() for ln in routine.splitlines() if ln.strip()]

    ci = next(i for i, ln in enumerate(lines) if "%NPM_EXEC% ci " in ln)
    install = next(i for i, ln in enumerate(lines) if "%NPM_EXEC% install " in ln)
    assert ci < install, "ci first"
    assert lines[install].startswith("if %errorlevel% NEQ 0 "), "install only when ci refused"


def test_both_callers_go_through_it_and_neither_installs_on_its_own():
    text = _text()
    for caller in ("install_modules", "build_ui"):
        code = _code(_section(text, caller))
        assert "call :npm_ci" in code, caller
        assert "install --silent" not in code, f":{caller} runs npm install itself"


def test_the_launcher_is_still_crlf_only():
    """cmd.exe misreads a batch file with LF endings (`.gitattributes`); an edit must keep them."""
    raw = START.read_bytes()
    assert raw.count(b"\n") == raw.count(b"\r\n")
