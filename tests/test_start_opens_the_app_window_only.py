"""``start.bat`` opens the app in its own window — the Chromium this project ships — and no tab.

Asked on 2026-10-20, after a start: *"it opened in the web browser — I need it to open like Windows
software, in the Chromium browser; don't open the web browser."* Both switches defaulted to on, so
every start opened the app's own window **and** a tab in the operator's browser. The tab is now
off by default and the window is the app; a tab opens only when no Chromium window can
(``TGSELL_OPEN_BROWSER=true`` still asks for one).
"""

from __future__ import annotations

import socket
import threading
import webbrowser
from pathlib import Path

import pytest

from app.server import cli
from app.server.config import Settings


def test_by_default_a_start_opens_the_app_window_and_no_browser_tab(monkeypatch):
    monkeypatch.delenv("TGSELL_OPEN_BROWSER", raising=False)
    monkeypatch.delenv("TGSELL_OPEN_DESKTOP_APP", raising=False)

    settings = Settings(_env_file=None)

    assert settings.open_desktop_app is True
    assert settings.open_browser is False


@pytest.fixture
def listening():
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(4)
    yield server.getsockname()[1]
    server.close()


def _opened(monkeypatch, *, window_opens: bool) -> tuple[list[str], list[str]]:
    windows: list[str] = []
    tabs: list[str] = []

    def open_window(url: str) -> bool:
        windows.append(url)
        return window_opens

    monkeypatch.setattr(cli, "_open_desktop_app", open_window)
    monkeypatch.setattr(webbrowser, "open", lambda url, *a, **k: tabs.append(url) or True)
    return windows, tabs


def _wait_for_the_opener() -> None:
    for thread in threading.enumerate():
        if thread.name == "tgsell-open-browser":
            thread.join(timeout=10)


def test_the_window_opens_and_the_browser_is_left_alone(monkeypatch, listening):
    windows, tabs = _opened(monkeypatch, window_opens=True)

    cli._open_when_listening("127.0.0.1", listening, open_browser=False, open_desktop_app=True)
    _wait_for_the_opener()

    assert windows == [f"http://127.0.0.1:{listening}"]
    assert tabs == [], "a browser tab opened beside the app's own window"


def test_with_no_chromium_to_open_the_browser_is_the_way_in(monkeypatch, listening):
    """A machine with no Chromium at all still gets the app — in a tab, rather than nothing."""
    windows, tabs = _opened(monkeypatch, window_opens=False)

    cli._open_when_listening("127.0.0.1", listening, open_browser=False, open_desktop_app=True)
    _wait_for_the_opener()

    assert len(windows) == 1
    assert tabs == [f"http://127.0.0.1:{listening}"]


def test_the_chromium_this_project_ships_is_the_first_choice(monkeypatch):
    monkeypatch.delenv("TGSELL_CHROMIUM_PATH", raising=False)
    shipped = Path(cli.__file__).resolve().parents[2] / "browser" / "chromium.exe"
    if not (shipped.is_file() and (shipped.parent / "chrome.dll").is_file()):
        pytest.skip("no portable Chromium in browser\\ on this machine")

    first = Path(cli._find_chromium_candidates()[0])

    # `browser\` is a link to `tools\browser\`: either name is the shipped one.
    assert first.name == "chromium.exe"
    assert first.parent.resolve() == shipped.parent.resolve()


# --------------------------------------------------------------------------- the banner


def test_the_banner_shows_the_port_the_app_will_serve_and_keeps_its_box(monkeypatch):
    """Found on a fresh-clone start on port 8799: the banner said 8765 — a fifth copy of the
    port, hard-coded, after the launchers had been given one rule (TGSELL_PORT, else .env, else
    8765) the same morning."""
    import re

    from app.server import banner
    from app.server.config import get_settings

    def visible_widths(text: str) -> set[int]:
        lines = [re.sub(r"\x1b\[[0-9;]*m", "", line) for line in text.splitlines() if line.strip()]
        return {len(line) for line in lines}

    monkeypatch.setenv("TGSELL_PORT", "8799")
    get_settings.cache_clear()
    shown = banner.get_banner_text(py_name="3.12.10", node_ver="v26.10.0")

    assert "http://127.0.0.1:8799" in shown and "8765" not in shown
    assert len(visible_widths(shown)) == 1, "the box's right edge moved"
