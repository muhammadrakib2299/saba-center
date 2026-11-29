"""``start.bat`` starts TG Sell as Administrator — and a second click still opens its window.

Asked on 2026-10-21: *"when the user clicks start.bat it opens directly in full access mode"* — not
sign in, Account → Device Access, *Restart as Administrator*. ``start.bat`` now asks Windows for
the rights itself (one UAC prompt) before anything starts. That half is the launcher's and was run
by hand (SESSION.md). This half is the server's.

A server running as Administrator opens its window with the same rights, and that window's
Chromium holds the profile. A second ``start.bat`` click runs with standard rights, and a Chromium
it starts would have to hand its URL to the running one by window message — which Windows drops
from a lower-rights process to a higher one. So ``start.bat`` asks the server to open the window,
and every window has the server's rights. When the server cannot open one, it says so with a
status ``curl -f`` sees, and ``start.bat`` falls back to its own browser lookup.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.server import cli
from app.server.config import get_settings
from app.server.main import create_app

LOCAL = {"host": "127.0.0.1:8765"}
LAN = {"host": "192.168.10.9:8765"}


@pytest.fixture
def client():
    from app.server.schema import ensure_schema

    ensure_schema()
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


@pytest.fixture
def opened(monkeypatch) -> list[str]:
    urls: list[str] = []
    monkeypatch.setattr(cli, "_open_desktop_app", lambda url: urls.append(url) or True)
    return urls


def test_the_server_opens_its_own_window_at_its_own_address(client, opened):
    res = client.post("/api/v1/system/window/open", headers=LOCAL)

    assert res.status_code == 200
    assert res.json()["ok"] is True
    # The address a browser can visit — never the 0.0.0.0 the server binds to.
    assert opened == [f"http://127.0.0.1:{get_settings().port}"]


def test_no_window_is_a_failure_start_bat_can_see(client, monkeypatch):
    monkeypatch.setattr(cli, "_open_desktop_app", lambda url: False)

    res = client.post("/api/v1/system/window/open", headers=LOCAL)

    # `curl -f` fails on it, and start.bat opens the app by its own lookup instead.
    assert res.status_code == 503
    assert res.json()["ok"] is False


def test_only_this_machine_opens_a_window(client, opened):
    assert client.post("/api/v1/system/window/open", headers=LAN).status_code == 403
    cross_site = {**LOCAL, "origin": "https://evil.example"}
    assert client.post("/api/v1/system/window/open", headers=cross_site).status_code == 403
    assert opened == []
