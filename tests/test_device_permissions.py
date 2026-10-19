"""Tests for device permissions service and system capabilities endpoints."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.server.main import create_app
from app.server.services.device_permissions import (
    ALL_CAPABILITY_NAMES,
    SENSITIVE_CAPABILITY_NAMES,
    get_device_permissions,
    get_real_device_info,
    reset_device_permissions,
    save_device_permissions,
)


@pytest.fixture(autouse=True)
def isolate_device_permissions(tmp_path, monkeypatch):
    """Isolate device permissions file to temporary directory so tests never touch production data."""
    test_file = tmp_path / "device_permissions.json"
    monkeypatch.setattr(
        "app.server.services.device_permissions._get_storage_path",
        lambda: test_file,
    )
    yield


def test_real_device_info_structure():
    info = get_real_device_info()
    assert "os" in info
    assert "machine" in info
    assert "username" in info
    assert "architecture" in info
    assert "is_admin" in info
    assert "status" in info


def test_device_permissions_lifecycle():
    reset_device_permissions()

    # Initial state
    initial = get_device_permissions()
    assert initial["completed"] is False
    assert initial["total_count"] == 40
    assert initial["granted_count"] == 0

    # Save capabilities
    saved = save_device_permissions(ALL_CAPABILITY_NAMES, all_access=True)
    assert saved["completed"] is True
    assert saved["all_access"] is True
    assert saved["granted_count"] == 40
    assert saved["sensitive_count"] == len(SENSITIVE_CAPABILITY_NAMES)
    assert saved["completed_at"] is not None

    # Read back saved state
    current = get_device_permissions()
    assert current["completed"] is True
    assert len(current["granted_permissions"]) == 40

    # Reset
    reset_res = reset_device_permissions()
    assert reset_res["ok"] is True
    after_reset = get_device_permissions()
    assert after_reset["completed"] is False


def test_device_permissions_api_routes():
    app = create_app()
    client = TestClient(app, base_url="http://127.0.0.1:8765")

    reset_device_permissions()

    # GET initial
    resp = client.get("/api/v1/system/permissions")
    assert resp.status_code == 200
    data = resp.json()
    assert data["completed"] is False
    assert data["total_count"] == 40

    # POST save permissions
    payload = {
        "permissions": ["Administrator Privilege", "Process Monitoring"],
        "all_access": False,
    }
    resp = client.post("/api/v1/system/permissions", json=payload)
    assert resp.status_code == 200
    saved = resp.json()
    assert saved["completed"] is True
    assert saved["granted_count"] == 2
    assert saved["sensitive_count"] == 1  # Administrator Privilege is sensitive

    # GET updated
    resp = client.get("/api/v1/system/permissions")
    assert resp.status_code == 200
    assert resp.json()["granted_count"] == 2

    # POST reset
    resp = client.post("/api/v1/system/permissions/reset")
    assert resp.status_code == 200
    assert resp.json()["ok"] is True
