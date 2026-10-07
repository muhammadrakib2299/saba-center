"""The app starts no browser of its own, and opens the operator's only when asked (todo.md §1).

The report was *"continuously spawning, unclosed Chrome instances — one per account"*. It was
checked before anything was changed, on 2026-10-07: importing and verifying four accounts, with
every process the work could start watched, started **none**; the 24 `chrome.exe` on the machine
were one ordinary Chrome window the operator had opened, which is simply how many processes one
Chrome window is. The only code in the tree that ever launched a browser was the design-sync UI
checks (Playwright, headless), already deleted on `main`; and `serve --open` hands the
operator's own browser one tab per start.

So these keep it that way: nothing in the tree drives a browser, an import and its scan start no
process, and the one tab `serve` opens can be switched off.
"""

from __future__ import annotations

import os
import re
import subprocess
import webbrowser
from pathlib import Path

import pytest

from app.server import cli, config, serving

REPO = Path(__file__).resolve().parents[1]

#: What driving a browser looks like, in either language.
PYTHON_BROWSER = re.compile(
    r"^\s*(?:import|from)\s+(playwright|selenium|pyppeteer|undetected_chromedriver)\b", re.M
)
SCRIPT_BROWSER = re.compile(
    r"""(?:from\s+["'](?:playwright|puppeteer)[^"']*["']|require\(\s*["'](?:playwright|puppeteer)"""
    r"""|chromium\s*\.\s*launch)"""
)


def _sources() -> list[tuple[Path, re.Pattern[str]]]:
    found: list[tuple[Path, re.Pattern[str]]] = []
    for root in (REPO / "app" / "server", REPO / "scripts"):
        found += [(path, PYTHON_BROWSER) for path in root.rglob("*.py")]
    for path in (REPO / "app" / "web").rglob("*"):
        parts = set(path.relative_to(REPO / "app" / "web").parts)
        if parts & {"node_modules", "dist"} or not path.is_file():
            continue
        if path.suffix in {".ts", ".tsx", ".js", ".mjs", ".cjs"}:
            found.append((path, SCRIPT_BROWSER))
    return found


def test_nothing_in_the_tree_drives_a_browser() -> None:
    """**Deliberately not used: headless-browser automation** (TECHNOLOGY.md §2). The design-sync
    checks were the exception, and they closed their Chromium only when a check passed."""
    drivers = [
        str(path.relative_to(REPO))
        for path, pattern in _sources()
        if pattern.search(path.read_text(encoding="utf-8", errors="replace"))
    ]
    assert drivers == [], f"these launch or drive a browser: {drivers}"


def test_an_import_and_its_scan_start_no_process(
    data_dir, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The work the report blamed, run for real on the in-memory Telegram: copy four pairs,
    schedule the health scan, run every task it queues. Anything that would start a process
    fails the test where it is called."""
    from app.server import worker
    from app.server.infra.db import session_scope
    from app.server.infra.telegram import VerifyOutcome, set_gateway
    from app.server.infra.telegram.fake import FakeGateway
    from app.server.services.importing import Importer, schedule_scan
    from tests.conftest import make_pair

    def forbidden(*_a, **_k):
        raise AssertionError("the import started a process")

    monkeypatch.setattr(subprocess, "Popen", forbidden)
    monkeypatch.setattr(webbrowser, "open", forbidden)
    monkeypatch.setattr(os, "startfile", forbidden, raising=False)

    phones = [f"4479110000{i:02d}" for i in range(4)]
    fake = FakeGateway()
    set_gateway(fake)
    try:
        for phone in phones:
            make_pair(tmp_path / "delivery", phone)
            fake.set_account(phone, outcome=VerifyOutcome.ALIVE)

        report = Importer().run(tmp_path / "delivery")
        with session_scope() as session:
            # The exit check is left out: it dials sockets, not processes, and these exits are
            # fixtures — a real network probe has no place in a hermetic test.
            scan = schedule_scan(session, report.import_id, verify=True, proxies=False)
        ran = 0
        while worker.run_once(owner="test") and ran < 50:
            ran += 1
    finally:
        set_gateway(None)

    assert report.imported == len(phones)
    assert scan["verify_queued"] == len(phones)
    assert ran >= len(phones), "the scan's tasks did not run"


def test_serve_can_be_told_to_leave_the_browser_alone(
    data_dir, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--open` is the launcher's; `TGSELL_OPEN_BROWSER=false` is the operator's answer to it —
    for whoever keeps a tab open and would rather `start.bat` did not add another."""
    opened: list[str] = []
    monkeypatch.setattr(cli, "_open_when_listening", lambda host, port: opened.append(host))
    monkeypatch.setattr(serving, "run", lambda *_a, **_k: None)

    assert cli.main(["serve", "--open"]) == 0
    assert opened == ["127.0.0.1"], "the default is unchanged: --open opens"

    monkeypatch.setenv("TGSELL_OPEN_BROWSER", "false")
    config.reset_settings_cache()
    assert cli.main(["serve", "--open"]) == 0
    assert opened == ["127.0.0.1"], "switched off, --open must not open a second time"
