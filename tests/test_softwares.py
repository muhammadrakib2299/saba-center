"""Unit tests for softwares service discovery and TG Lab router."""

from fastapi.testclient import TestClient

from app.server.main import create_app
from app.server.services import softwares


def test_softwares_status_structure():
    status = softwares.get_softwares_status()
    # The two clients TG Lab opens through an exit. Desktop and Web are gone (T2): one was the
    # operator's own Telegram, the other a mock sign-in.
    assert {"portable", "android"} <= set(status)
    assert "desktop" not in status and "web" not in status

    # Portable check. No process list any more: whether an account's Telegram runs is its
    # bridge's to say (`GET /tglab/clients/{phone}`), not a `tasklist` every four seconds.
    assert isinstance(status["portable"]["available"], bool)
    assert "is_running" not in status["portable"]


def test_tglab_softwares_endpoint():
    app = create_app()
    with TestClient(app) as client:
        resp = client.get("/api/v1/tglab/softwares")
        # 401 when locked/no session, or 200 when authenticated
        assert resp.status_code in (200, 401, 403)


def test_prune_portable_cache(monkeypatch, tmp_path):
    phone = "+1234567890"
    profile_dir = tmp_path / "telegram_portable" / "1234567890"
    monkeypatch.setattr(softwares, "portable_profile", lambda p: profile_dir)

    # Simulate tdata with auth maps + transient caches
    auth_dir = profile_dir / "tdata" / "D877F783D5D3EF8C"
    auth_dir.mkdir(parents=True)
    (auth_dir / "maps").write_text("auth_session_data")
    (profile_dir / "tdata" / "settingss").write_text("settings")

    cache_dir = profile_dir / "tdata" / "user_data" / "cache"
    cache_dir.mkdir(parents=True)
    (cache_dir / "media_file.bin").write_bytes(b"x" * 1024)

    dumps_dir = profile_dir / "dumps"
    dumps_dir.mkdir(parents=True)
    (dumps_dir / "crash.dmp").write_bytes(b"d" * 512)

    (profile_dir / "log.txt").write_text("some logs")

    # Prune
    reclaimed = softwares.prune_portable_cache(phone)
    assert reclaimed >= 1536

    # Verify transient cache is gone while auth keys are intact
    assert (auth_dir / "maps").is_file()
    assert (profile_dir / "tdata" / "settingss").is_file()
    assert not cache_dir.exists()
    assert not dumps_dir.exists()
    assert not (profile_dir / "log.txt").exists()
