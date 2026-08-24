"""Unit tests for the runtime safe-mode overlay (account-scoped release window)."""

from __future__ import annotations

import time

from app.server.services import safety


def test_baseline_is_locked(data_dir) -> None:
    # Safe mode defaults to ON, and active() reflects that for any phone and globally.
    assert data_dir is not None
    assert safety.active() is True
    assert safety.active("+00") is True


def test_defuse_releases_only_the_named_account(data_dir) -> None:
    assert safety.active("+111") is True

    safety.defuse("+111")

    # The windowed account is unlocked...
    assert safety.active("+111") is False
    # ...but no other account is, and the global baseline (used by automated previews) is still ON.
    assert safety.active("+222") is True
    assert safety.active() is True


def test_relock_releases_immediately(data_dir) -> None:
    safety.defuse("+111")
    assert safety.active("+111") is False

    safety.relock("+111")

    assert safety.active("+111") is True
    # Re-locking one account does not touch another.
    safety.defuse("+222")
    assert safety.active("+222") is False
    safety.relock("+111")
    assert safety.active("+222") is False


def test_the_window_expires_and_relocks(data_dir) -> None:
    safety.defuse("+111", seconds=0.05)
    assert safety.active("+111") is False

    time.sleep(0.15)

    # No relock() call needed - expiry alone puts safe mode back on.
    assert safety.active("+111") is True


def test_safe_mode_off_disables_the_guard(data_dir, monkeypatch) -> None:
    from app.server import config

    monkeypatch.setenv("TGSELL_SAFE_MODE", "false")
    config.reset_settings_cache()
    try:
        assert safety.active() is False
        assert safety.active("+111") is False
    finally:
        config.reset_settings_cache()


def test_reset_clears_all_windows(data_dir) -> None:
    safety.defuse("+111")
    assert safety.active("+111") is False

    safety.reset()

    assert safety.active("+111") is True
