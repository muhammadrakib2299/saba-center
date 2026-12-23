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
    verify_capabilities,
    verify_core_capabilities,
)

# Capabilities whose verifier exercises something every machine the suite runs on can do: the
# app's own files and folders, a child process, a command, the environment, the configuration.
# Deliberately not here: the database and the audit history (no app.db under the isolated data
# dir), the registry/firewall/winget checks (Windows and elevation), and anything that dials
# out — those are asserted by shape, not by `ok`.
ALWAYS_VERIFIABLE = {
    "File Read",
    "File Write",
    "File Delete",
    "Folder Management Access",
    "Process Monitoring",
    "Process Control",
    "Command Execution",
    "System Information Access",
    "Environment Variables Access",
    "Application Configuration Access",
    "Log Access",
    "Device Information Access",
    "Browser Profile Access",
    "Privileged Operation Approval",
}

# Dialled out, so a runner with no route may answer either way.
NETWORK_CAPABILITIES = {"Network Access", "Network Diagnostics", "API Access"}

VALID_STATES = {"verified", "needs_elevation", "unavailable", "not_granted"}


@pytest.fixture(autouse=True)
def isolate_device_permissions(tmp_path, monkeypatch, a_network):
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


# --- verification -----------------------------------------------------------------------------
# The probes above answer "could the OS do this?". These cover the on-demand run that actually
# exercises each granted capability once, so a tick on the screen means something was tried.


def test_every_capability_has_a_real_verifier():
    """No capability can be reported as working by a check that tried nothing."""
    assert set(dp._VERIFIERS) == set(ALL_CAPABILITY_NAMES)


def test_verification_reports_every_capability_with_a_coherent_state():
    reset_device_permissions()
    save_device_permissions(ALL_CAPABILITY_NAMES, all_access=True)
    summary = verify_capabilities()

    assert set(summary["results"]) == set(ALL_CAPABILITY_NAMES)
    for name, result in summary["results"].items():
        assert result["state"] in VALID_STATES, name
        assert isinstance(result["ok"], bool), name
        assert isinstance(result["granted"], bool), name
        assert isinstance(result["needs_elevation"], bool), name
        assert result["detail"], name
        assert result["checked_at"] == summary["checked_at"], name
        # The state and the flags cannot disagree.
        assert (result["state"] == "verified") == (result["granted"] and result["ok"]), name
        assert (result["state"] == "not_granted") == (not result["granted"]), name

    assert summary["granted_count"] == len(ALL_CAPABILITY_NAMES)
    assert summary["verified_ok"] == sum(1 for r in summary["results"].values() if r["ok"])
    assert summary["all_verified"] == (summary["verified_ok"] == summary["granted_count"])
    assert isinstance(summary["is_admin"], bool)


def test_a_full_grant_really_exercises_the_disk_process_and_environment():
    """The checks that must pass on any machine the suite runs on actually did something."""
    reset_device_permissions()
    save_device_permissions(ALL_CAPABILITY_NAMES, all_access=True)
    summary = verify_capabilities()

    for name in sorted(ALWAYS_VERIFIABLE):
        result = summary["results"][name]
        assert result["ok"] is True, f"{name}: {result['detail']}"
        assert result["state"] == "verified", name

    # Network checks are asserted by shape, never by ok: a runner may have no route out.
    for name in sorted(NETWORK_CAPABILITIES):
        result = summary["results"][name]
        assert isinstance(result["ok"], bool), name
        assert result["state"] in VALID_STATES, name
        assert result["detail"], name

    # Every probe cleaned up after itself: nothing of its own is left in the app's data dir.
    data_dir = dp._data_dir()
    assert not (data_dir / ".verify_probe_file").exists()
    assert not (data_dir / ".verify_probe_dir").exists()
    assert not (data_dir / "telegram_portable" / ".verify_probe").exists()


def test_an_ungranted_capability_is_not_exercised():
    """A withheld capability is reported, not tried — no file is written to prove it works."""
    reset_device_permissions()
    save_device_permissions(["File Read"], all_access=False)
    summary = verify_capabilities()

    assert summary["granted_count"] == 1
    assert summary["results"]["File Read"]["state"] == "verified"

    withheld = summary["results"]["File Write"]
    assert withheld["granted"] is False
    assert withheld["ok"] is False
    assert withheld["state"] == "not_granted"
    assert withheld["detail"] == "not granted"
    # The write probe never ran, so its file was never created.
    assert not (dp._data_dir() / ".verify_probe_file").exists()
    # Only granted capabilities count towards the summary.
    assert summary["unavailable"] == []
    assert summary["needs_elevation"] == []


def test_an_admin_capability_asks_for_elevation_rather_than_reading_as_broken(monkeypatch):
    """Granted, failing, and a restart would fix it: `needs_elevation`, not `unavailable`."""
    monkeypatch.setattr(dp, "_is_admin", lambda: False)
    monkeypatch.setattr(dp, "can_elevate", lambda: True)
    reset_device_permissions()
    save_device_permissions(["Administrator Privilege"], all_access=False)

    summary = verify_capabilities()
    result = summary["results"]["Administrator Privilege"]
    assert result["granted"] is True
    assert result["ok"] is False
    assert result["needs_elevation"] is True
    assert result["state"] == "needs_elevation"
    assert summary["needs_elevation"] == ["Administrator Privilege"]
    assert summary["unavailable"] == []
    assert summary["is_admin"] is False

    # Where no restart would help (a non-Windows runner), the same failure is `unavailable` —
    # the screen must not offer "Restart as Administrator" on a machine that has no UAC.
    monkeypatch.setattr(dp, "can_elevate", lambda: False)
    summary = verify_capabilities()
    result = summary["results"]["Administrator Privilege"]
    assert result["needs_elevation"] is False
    assert result["state"] == "unavailable"
    assert summary["needs_elevation"] == []
    assert summary["unavailable"] == ["Administrator Privilege"]


def test_a_missing_tool_is_not_reported_as_needing_administrator(monkeypatch):
    """*winget was not found* is not fixed by restarting elevated, and is not offered it.

    Both admin-gated checks fail the same way to the loop — granted, `ok` False, on Windows, not
    elevated — but for two different reasons. Reported alike, the screen would put a **Restart as
    Administrator** button under a machine that has no winget, where the restart changes nothing.
    """
    monkeypatch.setattr(dp, "_is_admin", lambda: False)
    monkeypatch.setattr(dp, "can_elevate", lambda: True)
    monkeypatch.setattr(dp.sys, "platform", "win32")
    reset_device_permissions()
    save_device_permissions(["Software Installation", "Firewall Management"], all_access=False)

    # The tools are there: only the rights are missing, so a restart is the fix.
    monkeypatch.setattr(dp.shutil, "which", lambda name: f"C:/Windows/System32/{name}.exe")
    summary = verify_capabilities()
    assert summary["results"]["Software Installation"]["state"] == "needs_elevation"
    assert summary["results"]["Firewall Management"]["state"] == "needs_elevation"
    assert summary["needs_elevation"] == ["Firewall Management", "Software Installation"]
    assert summary["unavailable"] == []

    # The tools are not there: elevation is not the blocker, and is not claimed to be.
    monkeypatch.setattr(dp.shutil, "which", lambda name: None)
    summary = verify_capabilities()
    for name in ("Software Installation", "Firewall Management"):
        result = summary["results"][name]
        assert result["ok"] is False, name
        assert result["needs_elevation"] is False, name
        assert result["state"] == "unavailable", name
        assert "not found" in result["detail"], name
    assert summary["needs_elevation"] == []
    assert summary["unavailable"] == ["Firewall Management", "Software Installation"]


def test_the_result_is_stored_and_the_next_get_returns_it():
    reset_device_permissions()
    save_device_permissions(ALL_CAPABILITY_NAMES, all_access=True)
    assert get_device_permissions()["last_verification"] is None

    summary = verify_capabilities()
    stored = get_device_permissions()["last_verification"]
    assert stored is not None
    assert stored["checked_at"] == summary["checked_at"]
    assert stored["verified_ok"] == summary["verified_ok"]
    assert set(stored["results"]) == set(ALL_CAPABILITY_NAMES)

    # A changed grant drops the old result rather than describing a grant that no longer exists.
    save_device_permissions(["File Read"], all_access=False)
    assert get_device_permissions()["last_verification"] is None


def test_a_verification_never_creates_the_grant_file():
    """On a machine with no saved grant the result is returned but not stored.

    Writing it would leave a file carrying a verification and no ``all_access`` flag, which
    :func:`get_device_permissions` reads as *everything withheld* — a first-run screen that was
    never answered would silently withhold every capability.
    """
    reset_device_permissions()
    path = dp._get_storage_path()
    assert not path.is_file()

    summary = verify_capabilities()
    assert summary["granted_count"] == len(ALL_CAPABILITY_NAMES)  # nothing is withheld yet
    assert not path.is_file()

    record = get_device_permissions()
    assert record["completed"] is False
    assert record["all_access"] is True
    assert record["last_verification"] is None


def test_verify_does_not_mutate_the_callers_set():
    reset_device_permissions()
    granted = {"File Read", "File Write"}
    verify_capabilities(granted)
    assert granted == {"File Read", "File Write"}

    # A name that is not a capability is dropped, not reported as one.
    summary = verify_capabilities({"File Read", "Telepathy"})
    assert summary["granted_count"] == 1
    assert "Telepathy" not in summary["results"]


def test_verify_route_answers_with_the_full_view():
    app = create_app()
    client = TestClient(app, base_url="http://127.0.0.1:8765")

    reset_device_permissions()
    save_device_permissions(ALL_CAPABILITY_NAMES, all_access=True)

    resp = client.post("/api/v1/system/permissions/verify")
    assert resp.status_code == 200
    body = resp.json()

    # The whole GET payload, plus the fresh result.
    assert body["completed"] is True
    assert body["total_count"] == len(ALL_CAPABILITY_NAMES)
    assert body["availability"]
    assert body["device_info"]["os"]

    verification = body["last_verification"]
    assert verification is not None
    assert verification["granted_count"] == len(ALL_CAPABILITY_NAMES)
    assert set(verification["results"]) == set(ALL_CAPABILITY_NAMES)
    assert verification["results"]["File Read"]["state"] == "verified"

    # And the stored copy comes back on a plain GET, without re-running the checks.
    again = client.get("/api/v1/system/permissions").json()
    assert again["last_verification"]["checked_at"] == verification["checked_at"]


def test_verify_route_is_fresh_even_when_nothing_could_be_stored():
    """A machine with no saved grant still gets an answer, and still has no grant file."""
    app = create_app()
    client = TestClient(app, base_url="http://127.0.0.1:8765")
    reset_device_permissions()

    resp = client.post("/api/v1/system/permissions/verify")
    assert resp.status_code == 200
    body = resp.json()
    assert body["last_verification"] is not None
    assert body["completed"] is False
    assert not dp._get_storage_path().is_file()


def test_a_crashing_verifier_does_not_take_down_the_run(monkeypatch):
    """One bad check reports itself; the other twenty-four still answer."""

    def boom() -> tuple[bool, str]:
        raise RuntimeError("the disk caught fire")

    monkeypatch.setitem(dp._VERIFIERS, "File Read", boom)
    reset_device_permissions()
    save_device_permissions(ALL_CAPABILITY_NAMES, all_access=True)

    summary = verify_capabilities()
    broken = summary["results"]["File Read"]
    assert broken["ok"] is False
    assert broken["state"] == "unavailable"
    assert "the disk caught fire" in broken["detail"]
    assert len(summary["results"]) == len(ALL_CAPABILITY_NAMES)
    assert summary["results"]["File Write"]["ok"] is True


def test_the_internet_check_opens_a_connection_and_sends_nothing(a_network):
    """The page's own words for it: *reached api.telegram.org:443*."""
    assert dp._v_api_access() == (True, "reached api.telegram.org:443")
    assert a_network == [("api.telegram.org", 443)]


def test_with_no_way_out_the_internet_check_says_so(monkeypatch, a_network):
    def refused(self, _address):
        raise OSError("no route")

    monkeypatch.setattr(dp.socket.socket, "connect", refused)
    assert dp._v_api_access()[0] is False
    assert dp._probe_network()[0] is False
