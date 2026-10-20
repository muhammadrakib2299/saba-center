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
