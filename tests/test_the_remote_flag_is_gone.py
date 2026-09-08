"""The one switch that could open this app to the network is removed, not gated.

Phase 7.1 offered a choice: gate ``allow_remote`` on TLS, or delete the flag. Deleted, and the
reasoning is worth keeping.

It was plain HTTP with no TLS anywhere in the project, nothing on any screen set it, and it
turned off the *only* thing standing between this app and a network: the loopback host check.
§186 found that check covering just the routes behind ``require_operator`` — sign-in, unlock,
``/health`` and the whole static shell answered to any name — and made it a pure-ASGI
middleware that runs first. A boolean that switches that off is a bigger hole than the one
§186 closed, reachable by a typo in a ``.env`` file.

And there is nothing to gate it *on*. The vault's key is unwrapped from a passphrase held by
one machine; the session cookie is not ``secure``; the whole design assumes one operator at one
keyboard. Remote access is not a flag, it is a different product. Re-adding it behind real TLS
later is a cleaner change than leaving a half-guard that reads as if it were supported.
"""

from __future__ import annotations

from pathlib import Path

from app.server import config
from app.server.api.deps import host_allowed


def test_a_foreign_host_is_refused_whatever_the_environment_says(monkeypatch) -> None:
    """The setting is gone, so an environment that still names it changes nothing."""
    monkeypatch.setenv("TGSELL_ALLOW_REMOTE", "true")
    config.reset_settings_cache()

    assert host_allowed("127.0.0.1:8765") is True
    assert host_allowed("localhost:8765") is True
    assert host_allowed("evil.example.com") is False
    assert host_allowed(None) is False


def test_the_setting_no_longer_exists() -> None:
    config.reset_settings_cache()
    assert not hasattr(config.get_settings(), "allow_remote")


def test_nothing_in_the_tree_still_reads_it() -> None:
    """A removed flag that something still *uses* is a crash; one a document still *promises*
    is a lie. Neither is allowed — but explaining why it went is neither, so this looks for
    the attribute being read and for the environment variable being offered, not for the
    word."""
    offenders: list[str] = []
    for path in Path("app/server").rglob("*.py"):
        if ".allow_remote" in path.read_text(encoding="utf-8", errors="replace"):
            offenders.append(f"{path} reads the attribute")
    for path in [Path(".env.example"), *Path("docs").rglob("*.md")]:
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if "TGSELL_ALLOW_REMOTE" in text and "docs/TODO.md" not in path.as_posix():
            offenders.append(f"{path} still offers the variable")
    assert offenders == [], offenders
