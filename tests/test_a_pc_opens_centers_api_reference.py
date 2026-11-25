"""On a PC, Help's *API reference* opens center.sabamobela.com's, in the person's own browser.

The reference a program is written against is center's: the keys are made there (SP-02, D219),
and a PC's own ``/api/docs`` sends whoever asks there. Help asked for that local address in a
window of its own, so in the installed app the redirect took an app window to center, where
nobody is signed in. Since 2026-11-25 the window refuses a redirect that leaves the app's
address (install review, startup A7), and the session says where the reference is: the screens
open it there directly, and the installed app hands an address that is not its own to the
person's browser. The site's reference is its own.
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.server.config import get_settings
from app.server.main import create_app
from app.server.schema import ensure_schema

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = "https://center.example"
PROXY = "172.28.0.10"
STRANGER = "93.184.216.34"
PEPPER = "a-secret-made-on-the-server-and-kept-there-0123456789"


def _on_this_pc() -> TestClient:
    ensure_schema()
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


def test_a_pcs_session_says_where_the_api_reference_is() -> None:
    session = _on_this_pc().get("/api/v1/auth/session").json()

    assert session["on_a_server"] is False
    assert session["api_reference_url"] == f"{get_settings().center_url.rstrip('/')}/api/docs"


def test_it_is_where_the_pcs_own_reference_sends_whoever_asks() -> None:
    """The address the screens open and the redirect a program reading the PC's own
    ``/api/docs`` is given are one place."""
    client = _on_this_pc()

    sent = client.get("/api/docs", follow_redirects=False)

    assert sent.status_code == 307, sent.text
    said = client.get("/api/v1/auth/session").json()["api_reference_url"]
    assert sent.headers["location"] == said


def test_it_is_one_address_however_the_setting_is_written(monkeypatch) -> None:
    """The session's address and the redirect's are made in one place (`center.api_reference_url`),
    so a setting with a space or a slash too many gives both the same (install review, second
    pass: the redirect was made a second time, without the strip)."""
    monkeypatch.setenv("TGSELL_CENTER_URL", " https://center.example/ ")
    get_settings.cache_clear()
    client = _on_this_pc()

    sent = client.get("/api/docs", follow_redirects=False)

    assert sent.status_code == 307, sent.text
    assert sent.headers["location"] == "https://center.example/api/docs"
    assert (
        client.get("/api/v1/auth/session").json()["api_reference_url"] == sent.headers["location"]
    )


def test_an_address_that_may_not_be_used_is_not_offered(monkeypatch) -> None:
    """Not to the screens, and not to a program reading the PC's own ``/api/docs`` either: the
    redirect sent whoever asked to the address the session refused (install review, second
    pass)."""
    monkeypatch.setenv("TGSELL_CENTER_URL", "http://center.sabamobela.com")
    get_settings.cache_clear()
    client = _on_this_pc()

    assert client.get("/api/v1/auth/session").json()["api_reference_url"] is None
    refused = client.get("/api/docs", follow_redirects=False)
    assert refused.status_code == 404, refused.text
    assert "location" not in refused.headers
    assert "TGSELL_CENTER_URL" in refused.json()["detail"]


def test_the_sites_session_sends_nobody_elsewhere(monkeypatch) -> None:
    monkeypatch.setenv("TGSELL_PUBLIC_URL", PUBLIC)
    monkeypatch.setenv("TGSELL_TRUSTED_PROXY", PROXY)
    monkeypatch.setenv("TGSELL_PEPPER", PEPPER)
    get_settings.cache_clear()
    ensure_schema()
    client = TestClient(create_app(), base_url=PUBLIC, client=(PROXY, 40000))
    client.headers["x-forwarded-for"] = STRANGER

    session = client.get("/api/v1/auth/session").json()

    assert session["on_a_server"] is True
    assert session["api_reference_url"] is None


def test_help_opens_the_address_the_session_names() -> None:
    """Read as text, as the other screen-and-server tests read the screens: Help opens the
    address `apiReferenceHere` gives (the site's own, or the one the PC's session names, which
    `onAServer.test.mjs` holds), and offers nothing where there is none. It fell back to the
    PC's own ``/api/docs``, which in the installed app opened a window the app then refused to
    take to center (install review, second pass)."""
    menu = (ROOT / "app" / "web" / "src" / "features" / "onboarding" / "HelpMenu.tsx").read_text(
        encoding="utf-8"
    )

    assert "apiReferenceHere(session?.on_a_server, session?.api_reference_url)" in menu
    assert "{apiReference !== null && (" in menu
    assert 'window.open(apiReference, "_blank", "noopener,noreferrer")' in menu
    assert '"/api/docs"' not in menu
