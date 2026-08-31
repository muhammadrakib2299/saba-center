"""The SPA shell is revalidated; the bundles it names are not.

`index.html` names its JavaScript by content hash, so a browser holding a *stale* shell asks
for an asset the last build replaced and renders nothing at all — no error, no console line,
a white page. `FileResponse` sends `etag` and `last-modified` but no `Cache-Control`, and a
response with neither a directive nor an expiry is heuristically cached by every browser.

Seen on 2026-08-31: the UI was rebuilt while the server ran, and an open tab stayed blank
until someone hard-reloaded it.
"""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture()
def client(data_dir, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """The shared ``client``, carrying a shell of this module's own making.

    These tests assert the *cache contract* of the shell route — the headers the route
    sets — not the contents of the real bundle, which the web build job owns. The real
    `dist/` exists on a workstation and not in CI, so the app quietly served its
    "frontend is not built yet" JSON there and all three assertions failed against the
    wrong route entirely. Fabricate the shape the route needs — an index naming one
    hashed bundle, and that bundle on disk — the way the suite fabricates session files.
    """
    from fastapi.testclient import TestClient

    from app.server import main

    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(
        '<!doctype html><script type="module" src="/assets/index-8f3a1d20.js"></script>',
        encoding="utf-8",
    )
    (dist / "assets" / "index-8f3a1d20.js").write_text("export {}\n", encoding="utf-8")
    monkeypatch.setattr(main, "WEB_DIST", dist)

    with TestClient(main.create_app(), base_url="http://127.0.0.1:8765") as test_client:
        yield test_client


def test_the_shell_is_always_revalidated(client) -> None:
    page = client.get("/inventory")

    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    assert "no-cache" in page.headers.get("cache-control", "")


def test_the_shell_still_carries_a_validator(client) -> None:
    """`no-cache` means "ask", not "send it again": the ETag turns the ask into a 304."""
    page = client.get("/")

    assert page.headers.get("etag")


def test_a_hashed_asset_is_not_forced_to_revalidate(client) -> None:
    """Their names change when their contents do, which is what makes them cacheable."""
    import re

    shell = client.get("/").text
    match = re.search(r'/?(assets/[^"\']+\.js)', shell)
    assert match, "the shell should name a hashed bundle"

    asset = client.get("/" + match.group(1))
    assert asset.status_code == 200
    assert "no-cache" not in asset.headers.get("cache-control", "")


def test_the_server_survives_a_missing_assets_directory(tmp_path, monkeypatch) -> None:
    """`npm run build` empties `dist/` before rewriting it.

    `StaticFiles` raises at construction when its directory is absent, so a start during a
    rebuild took down the API and the worker — not just the interface. Five tests errored
    exactly that way on 2026-08-31 because a build was running beside them.
    """
    from app.server import main

    half_built = tmp_path / "dist"
    half_built.mkdir()
    (half_built / "index.html").write_text("<!doctype html><title>x</title>", encoding="utf-8")
    monkeypatch.setattr(main, "WEB_DIST", half_built)

    app = main.create_app()  # must not raise

    assert app is not None
    assert not any(getattr(route, "name", "") == "assets" for route in app.routes)
