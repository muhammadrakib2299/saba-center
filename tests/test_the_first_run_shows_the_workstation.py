"""The first-run screen shows the workstation it is setting up, before anything is granted.

``GET /system/permissions/workstation`` is the installer's view: the interface build, the Node
that builds it, the browser the app's window opens in, TG Lab's tools as ``tools_setup`` sees
them, the Python and the device. It answers before anyone has signed in, so it carries the same
local-only guard as the other first-run routes, and it reads — it fetches, installs and starts
nothing (``services/setup_status``).
"""

from __future__ import annotations

import subprocess
import sys

from fastapi.testclient import TestClient

from app.server import tools_setup
from app.server.main import create_app
from app.server.services import setup_status

LOCAL = {"host": "127.0.0.1:8765"}
LAN = {"host": "192.168.10.9:8765"}


def _client() -> TestClient:
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


def test_the_view_names_every_tool_the_setup_knows_and_the_interface_build() -> None:
    res = _client().get("/api/v1/system/permissions/workstation", headers=LOCAL)
    assert res.status_code == 200
    body = res.json()
    assert {tool["key"] for tool in body["tools"]} == {tool.key for tool in tools_setup.TOOLS}
    for tool in body["tools"]:
        assert tool["state"] in {"present", "missing"}
        assert tool["present"] is (tool["state"] == "present")
        assert tool["approx_mb"] > 0
    assert body["interface"]["state"] in {"missing", "stale", "fresh"}
    assert body["node"].keys() == {"present", "version", "source", "path"}
    assert body["browser"].keys() == {"path", "name", "kind"}
    assert "is_admin" in body["device"] and "status" in body["device"]
    assert body["app"]["version"] and body["app"]["python"] and body["app"]["data_dir"]
    assert body["checked_at"]


def test_the_view_is_local_only() -> None:
    assert _client().get("/api/v1/system/permissions/workstation", headers=LAN).status_code == 403


def test_the_portable_node_is_found_before_the_one_on_path(tmp_path, monkeypatch) -> None:
    folder = tmp_path / ".tools" / "node"
    folder.mkdir(parents=True)
    exe = folder / ("node.exe" if sys.platform == "win32" else "node")
    exe.write_bytes(b"")
    monkeypatch.setattr(setup_status, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(setup_status.shutil, "which", lambda _name: "C:\\elsewhere\\node.exe")
    monkeypatch.setattr(
        setup_status.subprocess,
        "run",
        lambda argv, **_k: subprocess.CompletedProcess(argv, 0, stdout="v22.20.0\n"),
    )
    setup_status.reset_cache()
    assert setup_status._node() == {
        "present": True,
        "version": "v22.20.0",
        "source": "portable",
        "path": str(exe),
    }
    setup_status.reset_cache()


def test_a_node_that_does_not_answer_is_not_present(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(setup_status, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(setup_status.shutil, "which", lambda _name: "C:\\somewhere\\node.exe")

    def crash(argv, **_k):
        raise OSError("not a program")

    monkeypatch.setattr(setup_status.subprocess, "run", crash)
    setup_status.reset_cache()
    node = setup_status._node()
    assert node["present"] is False and node["version"] is None and node["source"] == "path"
    setup_status.reset_cache()
