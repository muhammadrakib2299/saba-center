"""The page keeps to the policy the server sends with it, and names its own icon (bugs.md §4, §5).

`index.html` set the stored theme with an inline script, written on 2026-08-24 so a dark app
would not flash white on every load. On 2026-09-15 (§226) the server began sending
`script-src 'self'`, which refuses inline script — rightly — and from that day the browser
refused this one on every load. The page also named no icon, so the browser asked for
`/favicon.ico` on every load and was answered with the page itself, which it cannot use.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

from app.server import preflight
from app.server.main import SecurityHeaders

WEB = Path(__file__).resolve().parents[1] / "app" / "web"


class _Head(HTMLParser):
    """Every `<script>` (with its body) and every `<link>` the page carries."""

    def __init__(self) -> None:
        super().__init__()
        self.scripts: list[tuple[dict, str]] = []
        self.links: list[dict] = []
        self._open: dict | None = None
        self._body = ""

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag == "script":
            self._open, self._body = dict(attrs), ""
        elif tag == "link":
            self.links.append(dict(attrs))

    def handle_data(self, data: str) -> None:
        if self._open is not None:
            self._body += data

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._open is not None:
            self.scripts.append((self._open, self._body))
            self._open = None


def _page() -> _Head:
    head = _Head()
    head.feed((WEB / "index.html").read_text(encoding="utf-8"))
    return head


def _source_of(url: str) -> Path:
    """Where a root-relative URL in the page comes from: Vite's entry under `src/`, or a file
    copied as it is from `public/`."""
    relative = url.lstrip("/")
    return WEB / relative if relative.startswith("src/") else WEB / "public" / relative


def test_the_policy_still_refuses_inline_script() -> None:
    """The fix moves the script, not the policy."""
    policy = SecurityHeaders.HEADERS["content-security-policy"]
    [script_src] = [part for part in policy.split(";") if part.strip().startswith("script-src")]
    assert "'unsafe-inline'" not in script_src


def test_the_page_carries_no_script_the_policy_would_refuse() -> None:
    inline = [body.strip() for attrs, body in _page().scripts if "src" not in attrs]
    assert inline == [], (
        "an inline <script> in index.html is refused on every load by `script-src 'self'` — "
        "put it in app/web/public/ and load it with src"
    )


def test_every_file_the_page_names_is_there() -> None:
    page = _page()
    named = [attrs["src"] for attrs, _ in page.scripts if "src" in attrs]
    named += [link["href"] for link in page.links]
    missing = [url for url in named if not _source_of(url).is_file()]
    assert named and missing == []


def test_the_page_names_an_icon() -> None:
    icons = [link for link in _page().links if "icon" in link.get("rel", "").split()]
    assert icons, "with no icon the browser asks for /favicon.ico and is answered with the page"
    assert _source_of(icons[0]["href"]).is_file()


def test_the_theme_is_read_from_where_the_app_writes_it() -> None:
    """The early script and the React theme must agree on the key, or the flash comes back."""
    written = re.search(
        r'STORAGE_KEY\s*=\s*"([^"]+)"',
        (WEB / "src" / "components" / "theme.tsx").read_text(encoding="utf-8"),
    )
    assert written is not None
    early = (WEB / "public" / "theme.js").read_text(encoding="utf-8")
    assert f'localStorage.getItem("{written.group(1)}")' in early


def test_a_change_to_public_rebuilds_the_interface() -> None:
    """`public/` is copied into `dist/`, so `run.cmd` must rebuild when it changes."""
    assert "public" in preflight.UI_SOURCES


@pytest.fixture()
def served(data_dir, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """The app serving a `dist/` of the shape a build leaves: the page, its two files from
    `public/`, and a bundle — fabricated, because CI has no built interface."""
    from fastapi.testclient import TestClient

    from app.server import main

    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>shell</title>", encoding="utf-8")
    (dist / "assets" / "index-8f3a1d20.js").write_text("export {}\n", encoding="utf-8")
    for name in ("theme.js", "favicon.svg"):
        (dist / name).write_bytes((WEB / "public" / name).read_bytes())
    monkeypatch.setattr(main, "WEB_DIST", dist)

    with TestClient(main.create_app(), base_url="http://127.0.0.1:8765") as client:
        yield client


def test_the_icon_and_the_script_are_served_as_what_they_are(served) -> None:
    """`nosniff` is on every response, so a wrong type would be refused, not guessed at."""
    icon = served.get("/favicon.svg")
    script = served.get("/theme.js")

    assert icon.status_code == 200 and icon.headers["content-type"].startswith("image/svg+xml")
    assert script.status_code == 200
    assert script.headers["content-type"].split(";")[0] in {
        "text/javascript",
        "application/javascript",
    }
