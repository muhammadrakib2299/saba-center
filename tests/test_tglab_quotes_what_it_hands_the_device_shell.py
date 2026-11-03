# ruff: noqa: F811 — see the imports of `db` and `adb` below
"""Every ``adb shell`` argument that carries data is one quoted word for the device's shell.

``adb shell`` joins its arguments with spaces and hands the line to the device's ``sh``
unescaped. Two places handed it data as if it were argv:

* **The proxy deep link** (``prepare_android``): ``tg://socks?server=127.0.0.1&port=NNNN``. The
  ``&`` backgrounded ``am start`` and ``port=NNNN`` became a shell assignment — Telegram got a
  link with no port and offered no proxy, while the server reported ``proxy_handed: true``.
* **The 2FA password / login code** (``inject_adb_text``): six characters were escaped and
  ``$``, backtick, ``;``, ``|``, ``(``… were the shell's, so ``Ab$9;x(1`` was mangled — or
  run — and the page still said "Typed".

One helper (``softwares.shell_quote``, POSIX single quotes) now wraps both. Nothing real runs:
``_adb`` and ``subprocess.run`` are the seams.
"""

from __future__ import annotations

import subprocess

import pytest
from test_exit_bridge import _write_sidecar, db  # noqa: F401
from test_tglab_opens_in_one_click import EXIT, PHONE, adb  # noqa: F401

from app.server.services import softwares, tglab_prepare

# ------------------------------------------------------------------------- the helper


@pytest.mark.parametrize(
    ("text", "word"),
    [
        ("tg://socks?server=127.0.0.1&port=41000", "'tg://socks?server=127.0.0.1&port=41000'"),
        ("Ab$9;x(1", "'Ab$9;x(1'"),
        ("it's", "'it'\\''s'"),
        ("`id`|$(id)", "'`id`|$(id)'"),
    ],
)
def test_a_word_for_the_device_shell_is_single_quoted(text, word):
    assert softwares.shell_quote(text) == word


# ------------------------------------------------------------------------- the deep link


def test_the_proxy_deep_link_reaches_the_device_whole(adb):
    _write_sidecar(PHONE, EXIT)

    result = tglab_prepare.prepare_android(PHONE)

    (start,) = [c for c in adb["commands"] if c[:3] == ["shell", "am", "start"]]
    port = result["bridge"]["port"]
    assert start[-2:] == ["-d", f"'tg://socks?server=127.0.0.1&port={port}'"]
    assert result["proxy_handed"] is True


def test_the_package_name_read_from_the_apk_is_data_too(adb):
    _write_sidecar(PHONE, EXIT)
    adb["installed"] = "package:org.telegram.messenger.web versionCode:69669"

    result = tglab_prepare.prepare_android(PHONE)

    (listed,) = [c for c in adb["commands"] if c[:3] == ["shell", "pm", "list"]]
    assert listed[-1] == "'org.telegram.messenger.web'"
    assert result["apk"]["action"] == "kept", "the quoted name still matched what the device said"


# ------------------------------------------------------------------------- typed text


@pytest.fixture
def typed(monkeypatch, tmp_path) -> dict:
    """A device that takes ``input text``; what argv adb was given is recorded."""
    state: dict = {"argv": None, "returncode": 0, "stderr": ""}

    class _Done:
        def __init__(self) -> None:
            self.returncode, self.stdout, self.stderr = state["returncode"], "", state["stderr"]

    def run(cmd, **_kwargs):
        state["argv"] = list(cmd)
        return _Done()

    monkeypatch.setattr(softwares, "_find_adb_path", lambda: tmp_path / "adb.exe")
    monkeypatch.setattr(softwares, "get_adb_devices", lambda: [{"serial": "emulator-5554"}])
    monkeypatch.setattr(softwares.device_permissions, "require_capability", lambda name: None)
    monkeypatch.setattr(subprocess, "run", run)
    return state


@pytest.mark.parametrize(
    ("password", "word"),
    [
        ("Ab$9;x(1", "'Ab$9;x(1'"),
        ("pa ss word", "'pa%sss%sword'"),  # `input text` wants a space as %s
        ("don't `rm` *", "'don'\\''t%s`rm`%s*'"),
        ('a&b<c>d"e', "'a&b<c>d\"e'"),
    ],
)
def test_a_password_is_typed_exactly_as_it_is(typed, password, word):
    result = softwares.inject_adb_text(password)

    assert typed["argv"][-4:] == ["shell", "input", "text", word]
    assert result["ok"] is True and result["text"] == password


def test_a_device_that_did_not_take_the_text_is_not_said_to_have(typed):
    typed["returncode"], typed["stderr"] = 1, "error: device offline"

    result = softwares.inject_adb_text("12345")

    assert result["ok"] is False
    assert "did not take" in result["message"] and "device offline" in result["message"]
