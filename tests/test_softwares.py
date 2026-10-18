"""Unit tests for softwares service discovery and TG Lab router."""

from fastapi.testclient import TestClient

from app.server.main import create_app
from app.server.services import softwares


def test_softwares_status_structure():
    status = softwares.get_softwares_status()
    assert "portable" in status
    assert "desktop" in status
    assert "android" in status
    assert "web" in status

    # Portable check
    assert isinstance(status["portable"]["available"], bool)
    assert isinstance(status["portable"]["is_running"], bool)

    # Web check
    assert status["web"]["available"] is True
    assert "https://web.telegram.org/a/" in status["web"]["web_a_url"]
    assert "https://web.telegram.org/k/" in status["web"]["web_k_url"]


def test_tglab_softwares_endpoint():
    app = create_app()
    with TestClient(app) as client:
        resp = client.get("/api/v1/tglab/softwares")
        # 401 when locked/no session, or 200 when authenticated
        assert resp.status_code in (200, 401, 403)
