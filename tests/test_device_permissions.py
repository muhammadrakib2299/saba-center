"""Tests for device permissions service and system capabilities endpoints."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import app.server.services.device_permissions as dp
from app.server.main import create_app
from app.server.services.device_permissions import (
    ALL_CAPABILITY_NAMES,
    CORE_CAPABILITY_NAMES,
    SENSITIVE_CAPABILITY_NAMES,
    CapabilityDenied,
    ElevationRequired,
    get_device_permissions,
    get_real_device_info,
    is_capability_granted,
    require_admin_capability,
    require_capability,
    reset_device_permissions,
    save_device_permissions,
    verify_core_capabilities,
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

    # Initial state: nothing is withheld before a record exists, and the answer says so —
    # an empty grant here is what the first-run screen used to adopt and save as "withhold
    # everything" (tests/test_first_run_withholds_nothing.py).
    initial = get_device_permissions()
    assert initial["completed"] is False
    assert initial["total_count"] == len(ALL_CAPABILITY_NAMES)
    assert initial["all_access"] is True
    assert initial["granted_count"] == len(ALL_CAPABILITY_NAMES)

    # Save capabilities
    saved = save_device_permissions(ALL_CAPABILITY_NAMES, all_access=True)
    assert saved["completed"] is True
    assert saved["all_access"] is True
    assert saved["granted_count"] == len(ALL_CAPABILITY_NAMES)
    assert saved["sensitive_count"] == len(SENSITIVE_CAPABILITY_NAMES)
    assert saved["completed_at"] is not None

    # Read back saved state
    current = get_device_permissions()
    assert current["completed"] is True
    assert len(current["granted_permissions"]) == len(ALL_CAPABILITY_NAMES)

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
    assert data["total_count"] == len(ALL_CAPABILITY_NAMES)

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


def test_availability_is_real_and_marks_granted_but_unavailable():
    """Every capability reports a real state; a granted one the OS cannot back is not in effect."""
    reset_device_permissions()
    save_device_permissions(ALL_CAPABILITY_NAMES, all_access=True)
    perms = get_device_permissions()
    av = perms["availability"]
    assert set(av) == set(ALL_CAPABILITY_NAMES)
    for v in av.values():
        assert isinstance(v["available"], bool) and v["detail"]
        assert v["granted"] is True
        assert v["in_effect"] == (v["available"] and v["granted"])
    # Admin and the firewall need elevation; under a standard-user test runner they are granted
    # but not in effect — the honest state the screen now shows.
    assert perms["in_effect_count"] <= perms["granted_count"]
    assert perms["not_available_count"] == sum(
        1 for v in av.values() if v["granted"] and not v["available"]
    )


def test_require_capability_enforces_the_grant():
    reset_device_permissions()
    save_device_permissions(["Process Monitoring"], all_access=False)
    assert is_capability_granted("Process Monitoring") is True
    require_capability("Process Monitoring")  # granted: does not raise
    assert is_capability_granted("Browser Automation") is False
    with pytest.raises(CapabilityDenied):
        require_capability("Browser Automation")


def test_require_admin_capability_demands_real_elevation(monkeypatch):
    """An admin capability that is granted but run as a standard user asks for elevation, not a lie."""
    reset_device_permissions()
    save_device_permissions(["Firewall Management"], all_access=False)

    # Granted but standard user -> ElevationRequired (the UI turns this into "Restart as Administrator").
    monkeypatch.setattr(dp, "_is_admin", lambda: False)
    with pytest.raises(ElevationRequired):
        require_admin_capability("Firewall Management")

    # Granted and elevated -> passes.
    monkeypatch.setattr(dp, "_is_admin", lambda: True)
    require_admin_capability("Firewall Management")

    # Not granted at all -> CapabilityDenied, same as any withheld capability (even when elevated).
    with pytest.raises(CapabilityDenied):
        require_admin_capability("Software Installation")


def test_core_capabilities_must_be_granted():
    """Withholding a load-bearing capability is reported; granting everything clears it."""
    reset_device_permissions()
    save_device_permissions(
        sorted(set(ALL_CAPABILITY_NAMES) - {"Database Access"}), all_access=False
    )
    missing = verify_core_capabilities()
    assert "Database Access" in missing
    assert set(missing) <= CORE_CAPABILITY_NAMES

    save_device_permissions(ALL_CAPABILITY_NAMES, all_access=True)
    assert verify_core_capabilities() == []


def test_record_exposes_elevation_fields(monkeypatch):
    """The payload tells the UI which admin capabilities are waiting and whether it can elevate."""
    monkeypatch.setattr(dp, "_is_admin", lambda: False)
    monkeypatch.setattr(dp.sys, "platform", "win32")
    reset_device_permissions()
    save_device_permissions(ALL_CAPABILITY_NAMES, all_access=True)
    rec = get_device_permissions()
    assert "Firewall Management" in rec["needs_elevation"]
    assert rec["can_elevate"] is True
    assert set(rec["admin_capabilities"]) == {
        "Administrator Privilege",
        "Software Installation",
        "Firewall Management",
    }


def test_action_site_guard_blocks_a_real_feature():
    """Enforcement reaches the action sites: deny Process Monitoring and the ADB scan refuses."""
    from app.server.services import softwares

    reset_device_permissions()
    save_device_permissions([], all_access=False)  # grant nothing
    with pytest.raises(CapabilityDenied):
        softwares.get_adb_devices()


def test_the_dangerous_capabilities_were_removed():
    """The app never used these; they are gone, not merely unchecked."""
    gone = {
        "Camera Access",
        "Audio Access",
        "Mouse Control",
        "Keyboard Control",
        "Screen Capture Access",
        "Registry Write",
        "Security Settings Management",
        "Scheduled Task Management",
        "Windows Service Access",
        "Power Management",
    }
    assert gone.isdisjoint(ALL_CAPABILITY_NAMES)
