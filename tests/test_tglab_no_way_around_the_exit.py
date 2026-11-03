"""TG Lab opens a Telegram through the account's exit, or not at all — and closes only its own
(`docs/TODO.md`, the TG Lab review, T2 and T3).

The review found four ways to a Telegram that skipped the exit, all still on the page: *Launch .exe*
on the Telegram Web panel (Portable, no bridge), ``POST /tglab/launch/portable`` (the **shared**
profile by default, no proxy), Android's *open blank*, and *Launch Desktop* — the operator's own
Telegram, nothing to do with the account. Each one is a client dialling from this machine's own
IP, which is exactly what the bridge exists to refuse. They are gone: the only launch left is the
prepared one, and a Portable launch is always the account's own profile.

And *Kill Telegram* ran ``taskkill /F /IM Telegram.exe``: every Telegram on the machine — the
operator's own, and every other account's window — to close one. *Close* ends the Telegram
running **this account's** profile, matched by its ``-workdir``, and nothing else.
"""

from __future__ import annotations

import os
import subprocess

import pytest

from app.server.main import create_app
from app.server.services import softwares

PHONE = "5215512340001"


# ------------------------------------------------------------------------- T2


def test_no_route_opens_a_telegram_that_skips_the_exit():
    # The OpenAPI document, not ``app.routes``: since FastAPI 0.162 an included router sits
    # under the app as one nested object with no ``path`` of its own, so a flat walk of
    # ``app.routes`` saw five paths and none of the API's. Every route this test names is in
    # the schema, and the document is what the app itself publishes at /api/openapi.json.
    paths = set(create_app().openapi()["paths"])

    assert "/api/v1/tglab/prepare/portable" in paths, "the way that goes through the exit stays"
    assert "/api/v1/tglab/prepare/android" in paths
    for gone in (
        "/api/v1/tglab/launch/portable",  # the shared profile, no proxy
        "/api/v1/tglab/launch/desktop-app",  # the operator's own Telegram
        "/api/v1/tglab/android/launch",  # "open blank": the app, no exit
        "/api/v1/tglab/kill-telegram",  # every Telegram on the machine
    ):
        assert gone not in paths, gone


def test_a_portable_launch_is_always_the_accounts_own_profile(monkeypatch, tmp_path):
    exe = tmp_path / "Telegram.exe"
    exe.write_bytes(b"")
    monkeypatch.setattr(softwares, "portable_exe", lambda: exe)
    started: list[list[str]] = []

    class _Proc:
        pid = 4242

    def popen(args, **_kwargs):
        started.append(list(args))
        return _Proc()

    monkeypatch.setattr(subprocess, "Popen", popen)

    softwares.launch_portable(PHONE, deep_link="tg://socks?server=127.0.0.1&port=41000")

    (args,) = started
    assert args[args.index("-workdir") + 1] == str(softwares.portable_profile(PHONE))
    assert args[-2:] == ["--", "tg://socks?server=127.0.0.1&port=41000"]


# ------------------------------------------------------------------------- T3


def _cmd(workdir: str) -> str:
    return subprocess.list2cmdline(
        [r"D:\tools\softwares\Telegram-portable\Telegram.exe", "-many", "-workdir", workdir]
    )


def test_close_ends_this_accounts_telegram_and_nothing_else(monkeypatch):
    mine = str(softwares.portable_profile(PHONE))
    running = [
        (101, _cmd(mine) + " -- tg://socks?server=127.0.0.1&port=41000"),
        (102, _cmd(mine + "0")),  # another account whose number starts with this one
        (103, r'"C:\Users\op\AppData\Roaming\Telegram Desktop\Telegram.exe"'),  # the operator's
        (104, r"D:\tools\softwares\Telegram-portable\Telegram.exe"),  # the shared profile
        (105, _cmd(mine + os.sep)),  # the same folder, written with a trailing separator
    ]
    monkeypatch.setattr(softwares, "_telegram_processes", lambda: running)
    ended: list[int] = []
    monkeypatch.setattr(softwares, "_terminate", ended.append)

    result = softwares.close_portable(PHONE)

    assert sorted(ended) == [101, 105]
    assert result["closed"] == 2


def test_close_with_nothing_running_says_so(monkeypatch):
    monkeypatch.setattr(softwares, "_telegram_processes", lambda: [])
    monkeypatch.setattr(softwares, "_terminate", lambda pid: pytest.fail("nothing to end"))

    result = softwares.close_portable(PHONE)

    assert result["closed"] == 0
    assert "not running" in result["message"]
