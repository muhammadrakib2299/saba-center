"""`serve --host` says it is not the way to bind (bugs.md §9), and the banner shows the port the
launcher resolved, even on a Python that cannot read the app's settings (the checkpoint of 2026-10-21)."""

from __future__ import annotations

import pathlib

from app.server import banner, cli, serving
from app.server.config import get_settings


def _no_serving(monkeypatch) -> list[dict]:
    calls: list[dict] = []
    monkeypatch.setattr(serving, "run", lambda *a, **kw: calls.append(kw))
    return calls


def test_a_host_the_app_will_not_bind_is_refused_with_the_setting_named(monkeypatch, capsys):
    monkeypatch.setenv("TGSELL_HOST", "127.0.0.1")
    get_settings.cache_clear()
    calls = _no_serving(monkeypatch)

    assert cli.main(["serve", "--host", "0.0.0.0"]) == 2

    assert calls == [], "it must not start on an address the operator did not ask for"
    assert "TGSELL_HOST" in capsys.readouterr().err


def test_the_host_the_app_binds_anyway_is_accepted(monkeypatch):
    monkeypatch.setenv("TGSELL_HOST", "127.0.0.1")
    monkeypatch.setenv("TGSELL_PORT", "8791")
    get_settings.cache_clear()
    calls = _no_serving(monkeypatch)

    assert cli.main(["serve", "--host", "127.0.0.1"]) == 0
    assert cli.main(["serve"]) == 0

    assert [c["host"] for c in calls] == ["127.0.0.1", "127.0.0.1"]


def test_the_banner_takes_the_port_it_is_given(monkeypatch):
    def settings_unreadable():
        raise ImportError("the system Python has no pydantic_settings")

    monkeypatch.setattr("app.server.config.get_settings", settings_unreadable)

    assert "http://127.0.0.1:8799" in banner.get_banner_text("3.12", "v24", port="8799")
    # Nothing usable passed: the old reading, and its default when that fails too.
    assert "http://127.0.0.1:8765" in banner.get_banner_text("3.12", "v24", port="")


def test_start_bat_hands_the_banner_its_port():
    text = pathlib.Path("start.bat").read_text(encoding="utf-8", errors="replace")
    line = next(ln for ln in text.splitlines() if "-m app.server.banner" in ln)
    assert '--port "%PORT%"' in line
