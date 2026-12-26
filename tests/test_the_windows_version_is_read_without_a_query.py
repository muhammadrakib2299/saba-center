"""*Device access* reads the Windows version from Windows itself, never through a WMI query.

Python's own ``platform.platform()`` asks the WMI service since 3.12. Under load that query failed
once with a fatal exception and the whole process ended right after (``bugs.md``, 2026-12-23). In the
app that would be the server closing by itself because somebody opened a page.
"""

from __future__ import annotations

import platform
import sys

import pytest

from app.server.services import device_permissions


@pytest.mark.skipif(sys.platform != "win32", reason="what Windows answers")
def test_the_page_never_asks_wmi(monkeypatch) -> None:
    def asked(*_args, **_more):
        raise AssertionError("a WMI query was made")

    monkeypatch.setattr(platform, "_wmi_query", asked, raising=False)
    # `platform` keeps its first answer for the process: an earlier test's must not stand in.
    monkeypatch.setattr(platform, "_uname_cache", None, raising=False)
    platform._platform_cache.clear()
    asked_first = platform.win32_ver
    monkeypatch.setattr(platform, "win32_ver", asked)

    info = device_permissions.get_real_device_info()
    works, said = device_permissions._v_system_info()

    monkeypatch.setattr(platform, "win32_ver", asked_first)
    build = sys.getwindowsversion().build
    assert info["os"] == "Windows"
    assert info["os_version"].startswith("Windows-1") and str(build) in info["os_version"]
    assert info["machine"] and info["architecture"]
    assert works and said.startswith("read system info — Windows 1")


def test_elsewhere_python_says_it(monkeypatch) -> None:
    monkeypatch.setattr(device_permissions.sys, "platform", "linux")
    monkeypatch.setattr(device_permissions.platform, "system", lambda: "Linux")
    monkeypatch.setattr(device_permissions.platform, "release", lambda: "6.8")
    monkeypatch.setattr(device_permissions.platform, "platform", lambda: "Linux-6.8-x86_64")
    assert device_permissions._system() == ("Linux", "6.8", "Linux-6.8-x86_64")
