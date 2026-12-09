"""What center answers for a file it does not have (todo item 4, 2026-12-09).

On 2026-11-29 `https://center.sabamobela.com/assets/index-*.js.map` answered 200 with the whole
frontend's source, and `/.env`, `/.git/config`, `/sitemap.xml` answered 200 with the app's page,
which reads to a scanner as a file found. Now the build makes no source maps, `/robots.txt` is a
real file that asks every crawler to stay out, and a path that names a file the app does not have
is a 404. The screens' own routes still get the app's page.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.server import main

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def client(tmp_path, monkeypatch) -> TestClient:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>Saba Center</title>", "utf-8")
    (dist / "assets" / "index-abc.js").write_text("console.log(1)", "utf-8")
    (dist / "robots.txt").write_text("User-agent: *\nDisallow: /\n", "utf-8")
    monkeypatch.setattr(main, "WEB_DIST", dist.resolve())
    return TestClient(main.create_app(), base_url="http://127.0.0.1:8765")


def test_the_build_makes_no_source_maps() -> None:
    config = (ROOT / "app" / "web" / "vite.config.ts").read_text("utf-8")
    assert re.search(r"sourcemap:\s*false", config), config


def test_robots_asks_every_crawler_to_stay_out(client: TestClient) -> None:
    assert (ROOT / "app" / "web" / "public" / "robots.txt").read_text("utf-8") == (
        "User-agent: *\nDisallow: /\n"
    )
    answer = client.get("/robots.txt")
    assert answer.status_code == 200
    assert "Disallow: /" in answer.text


@pytest.mark.parametrize(
    "path",
    [
        "/.env",
        "/.git/config",
        "/.well-known/security.txt",
        "/sitemap.xml",
        "/favicon.ico",
        "/assets/index-abc.js.map",
        "/wp-login.php",
        "/inventory/.env",
    ],
)
def test_a_file_the_app_does_not_have_is_a_404(client: TestClient, path: str) -> None:
    answer = client.get(path)
    assert answer.status_code == 404, (path, answer.status_code)
    assert "Saba Center" not in answer.text


@pytest.mark.parametrize(
    "path",
    ["/", "/inventory", "/profile/+447700900123/telegram", "/hub/deliveries", "/settings"],
)
def test_the_screens_routes_still_get_the_app_s_page(client: TestClient, path: str) -> None:
    answer = client.get(path)
    assert answer.status_code == 200, path
    assert "Saba Center" in answer.text
    assert answer.headers["cache-control"] == "no-cache"


def test_a_file_the_app_has_is_still_served(client: TestClient) -> None:
    assert client.get("/assets/index-abc.js").text == "console.log(1)"
