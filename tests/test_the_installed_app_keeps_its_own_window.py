"""The installed app keeps its own window (**D237**).

The owner installed Saba Center, signed in, and the window lost its title bar: no minimise, no
maximise, no close, nothing to drag it by. The server had taken it off. That is `start.bat`'s
window (D124, `todo.md` §21): `start.bat` opens the app in Chromium's app mode, the page asks the
server to find that window by its title and take Windows' frame off, and then draws one × of its
own that stops everything and says to start it again with `start.bat`. The installed app's
window is a Chromium window too, titled *Saba Center*, and nothing told the server that it was
not `start.bat`'s.

`desktop/main.cjs` now says so when it starts the server (`TGSELL_WINDOW_SHELL=electron`). There
the window routes are refused in one sentence, the window service leaves every window alone, the
session tells the screens, and two more of `start.bat`'s parts are not offered: *Start with
Administrator rights*, which only `start.bat` reads, and *Restart as Administrator*, which
restarts the app through it. **Started by `start.bat`, nothing changes**, and the second half of
this file holds that. Its last part holds that a `start.bat` server on the same PC takes neither
the installed app's window nor a browser's for its own.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.server.config import Settings, get_settings
from app.server.main import create_app
from app.server.schema import ensure_schema

ROOT = Path(__file__).resolve().parents[1]
HEADERS = {"X-Requested-With": "tg-sell"}
OWNER = "owner@example.test"
PASSWORD = "the-owner-passw0rd"

#: What the page, `start.bat` or a program could ask of the app's window, each its own route.
THE_WINDOW_ROUTES = [
    "/api/v1/system/window/open",
    "/api/v1/system/window/strip-frame",
    "/api/v1/system/window/minimize",
    "/api/v1/system/window/maximize",
    "/api/v1/system/window/close",
]

OWN_FRAME = {"ok": False, "reason": "own_frame"}


class _NoWindowIsTouched:
    """Stands in for Windows' `user32`: anything asked of it fails the test."""

    def __getattr__(self, name: str):
        raise AssertionError(f"user32.{name} was asked for in the installed app")


def _never(*args, **kwargs):
    raise AssertionError("a part that is start.bat's ran in the installed app")


@pytest.fixture
def installed_app(monkeypatch):
    """The server as `desktop/main.cjs` starts it."""
    monkeypatch.setenv("TGSELL_WINDOW_SHELL", "electron")
    get_settings.cache_clear()
    ensure_schema()


@pytest.fixture
def on_windows(monkeypatch):
    """These tests run on Linux, where the window service stops at *non-windows* before it
    would touch anything. Here it is Windows, and every window function of Windows fails the
    test, so a guard that is missing shows."""
    from app.server import cli
    from app.server.services import window

    monkeypatch.setattr(window.sys, "platform", "win32")
    monkeypatch.setattr(window, "user32", _NoWindowIsTouched())
    monkeypatch.setattr(cli, "_open_desktop_app", _never)


def _on_this_machine() -> TestClient:
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


def _signed_in(client: TestClient, center_gateway) -> TestClient:
    center_gateway.member(OWNER, PASSWORD)
    answer = client.post(
        "/api/v1/auth/login",
        json={"identifier": OWNER, "password": PASSWORD, "code": center_gateway.code(OWNER)},
        headers=HEADERS,
    )
    assert answer.status_code == 200, answer.text
    assert answer.json()["authenticated"] is True
    return client


def _refused_as_start_bats(answer) -> None:
    assert answer.status_code == 409, answer.text
    body = answer.json()
    assert body["code"] == "installed_app.launcher_only", body
    assert "start.bat" in body["detail"], body["detail"]
    assert "installed app" in body["detail"], body["detail"]
    assert body["detail"].count(". ") == 0, "one sentence"
    # The very sentence docs/API.md quotes, so that neither changes without the other.
    said = (ROOT / "docs" / "API.md").read_text(encoding="utf-8")
    assert f"*{body['detail']}*" in said, body["detail"]


# ------------------------------------------------------------- the shell says what it is


def test_the_installed_app_tells_its_server_what_it_is(monkeypatch) -> None:
    """The one thing that tells the two apart, and the setting reads it as the installed app."""
    main = (ROOT / "desktop" / "main.cjs").read_text(encoding="utf-8")
    start = re.search(r"^function startBackend\(.*?^}$", main, re.S | re.M)
    assert start, "main.cjs starts the server in one function"
    said = re.search(r'TGSELL_WINDOW_SHELL: "([^"]+)"', start.group(0))
    assert said, "the server main.cjs starts is told what made its window"

    assert Settings(window_shell=said.group(1)).installed_app is True
    monkeypatch.delenv("TGSELL_WINDOW_SHELL", raising=False)
    get_settings.cache_clear()
    assert get_settings().installed_app is False, "start.bat's server is not the installed app"


def _screen(path: str) -> str:
    """A screen's source, its whitespace folded, so a line the formatter wraps reads the same."""
    return " ".join((ROOT / "app" / "web" / "src" / path).read_text(encoding="utf-8").split())


def _has(source: str, code: str) -> bool:
    return " ".join(code.split()) in source


def test_the_page_asks_for_the_frame_only_where_start_bat_opened_the_window() -> None:
    """The call that took the installed app's title bar away, behind the one answer. (The
    types refuse the same call without it, `onAServer.ts`; this holds the call itself.)"""
    app = _screen("App.tsx")
    assert app.count(".systemWindowStripFrame()") == 1, "the page asks in one place"
    call = app.index(".systemWindowStripFrame()")
    effect = app[app.rindex("useEffect(", 0, call) : app.index("]);", call) + 3]

    assert _has(effect, 'if (!offeredHere("window", onAServer, installedApp)) return;')
    # A tab of an ordinary browser on the same address is not that window: asked from there, the
    # server took the frame off start.bat's window, and the tab drew a × of its own. App mode is
    # `display-mode: standalone`; `locationbar.visible` is true in both (measured 2026-12-26).
    assert _has(effect, 'if (window.matchMedia("(display-mode: browser)").matches) return;')
    assert _has(effect, "}, [onAServer, installedApp]);"), "asked again once the session says"
    # The two names it reads are the session's answers, and nothing else stands in for them.
    assert _has(app, "const onAServer = useOnAServer();")
    assert _has(app, "const installedApp = useInstalledApp();")
    assert app.count("const installedApp =") == 1


def test_every_screen_reads_the_installed_app_from_the_session() -> None:
    """A grep of the one line above held the window's call alone (the second review,
    rev:window-frame-5). The answer the screens read, and the two other places that offer
    `start.bat`'s parts, are held here: bound to `false`, to another field or to nothing, each
    would offer the installed app what only `start.bat` has again."""
    session = _screen("features/account/session.ts")
    assert _has(
        session,
        "export function useInstalledApp(): boolean { "
        "return useSession().data?.installed_app === true; }",
    ), "the session's own field, and true only when it says so"

    device = _screen("features/account/DevicePermissionsTab.tsx")
    assert _has(
        device, 'const elevateHere = offeredHere("elevate", useOnAServer(), useInstalledApp());'
    )
    assert _has(device, "{elevateHere && ( <Checkbox checked={isAdmin}"), "the restart's box"
    assert _has(device, "checking: verify.isPending, elevateHere }"), "what the first box counts"

    settings = _screen("features/settings/SiteSettings.tsx")
    assert _has(
        settings, "const onAServer = useOnAServer(); const installedApp = useInstalledApp();"
    )
    assert _has(settings, "return part ? offeredHere(part, onAServer, installedApp) : !onAServer;")
    assert _has(
        settings, 'runAsAdmin={pcRow("run_as_admin", "runAsAdmin") ? find("run_as_admin") : null}'
    )


# ------------------------------------------------------------------- the installed app


@pytest.mark.parametrize("path", THE_WINDOW_ROUTES)
def test_in_the_installed_app_the_window_routes_are_refused_in_one_sentence(
    installed_app, monkeypatch, path
) -> None:
    from app.server.services import window

    for name in (
        "open_app_window",
        "strip_window_frame",
        "minimize_window",
        "maximize_or_restore_window",
        "close_app_window",
        "stop_project",
        "_shutdown_later",
    ):
        monkeypatch.setattr(window, name, _never)

    _refused_as_start_bats(_on_this_machine().post(path, headers=HEADERS))


def test_in_the_installed_app_the_window_service_leaves_every_window_alone(
    installed_app, on_windows
) -> None:
    """Asked directly, with a window handle or without: nothing is looked for, opened,
    stripped, sized or closed. A title search would also find a browser tab titled Saba Center."""
    from app.server.services import window

    assert window.open_app_window() == OWN_FRAME
    for act in (
        window.strip_window_frame,
        window.minimize_window,
        window.maximize_or_restore_window,
        window.close_app_window,
    ):
        assert act() == OWN_FRAME, act.__name__
        assert act(0x1234) == OWN_FRAME, act.__name__


def test_in_the_installed_app_stopping_leaves_the_window_to_its_shell(
    installed_app, monkeypatch
) -> None:
    """`/stop` is the server's own and still answers. Its other half posted WM_CLOSE to the
    window it found by title, which in the installed app was the installed app's own. (On
    Linux an unguarded close answers *non-windows*, so the answer below is the guard's.)"""
    from app.server.services import window

    stops: list[bool] = []
    monkeypatch.setattr(window, "_shutdown_later", lambda: stops.append(True))

    answer = _on_this_machine().post("/api/v1/system/window/stop", headers=HEADERS)

    assert answer.status_code == 200, answer.text
    assert answer.json() == {"ok": True, "action": "stopping_project", "window": OWN_FRAME}
    assert stops == [True]


def test_in_the_installed_app_the_screens_are_told(installed_app) -> None:
    state = _on_this_machine().get("/api/v1/auth/session").json()

    assert (state["installed_app"], state["on_a_server"]) == (True, False)


@pytest.mark.usefixtures("a_network")
def test_in_the_installed_app_there_is_no_restart_as_administrator(
    installed_app, monkeypatch
) -> None:
    """It restarts the app through `start.bat`, which is not there: in the installed app it
    could only ever fail, with a sentence about a file the person never had."""
    from app.server.services import device_permissions

    monkeypatch.setattr(device_permissions, "relaunch_as_admin", _never)
    monkeypatch.setattr(device_permissions.sys, "platform", "win32")
    monkeypatch.setattr(device_permissions, "_is_admin", lambda: False)
    client = _on_this_machine()

    _refused_as_start_bats(client.post("/api/v1/system/permissions/elevate", headers=HEADERS))
    assert device_permissions.can_elevate() is False
    view = client.get("/api/v1/system/permissions").json()
    assert view["can_elevate"] is False
    assert view["needs_elevation"] == [], "nothing here offers an elevation"


def test_in_the_installed_app_start_with_administrator_rights_is_not_a_setting(
    installed_app, center_gateway
) -> None:
    """Only `start.bat` reads it, before the app runs. The installed app has none to read it, so
    the switch would change nothing at all."""
    from app.server.domain.errors import NotFoundError
    from app.server.infra.db import session_scope
    from app.server.services import app_settings

    assert {key for key, item in app_settings.BY_KEY.items() if item.launcher_only} == {
        "run_as_admin"
    }
    with session_scope() as session:
        listed = {item["key"] for item in app_settings.describe(session)}
        assert listed == set(app_settings.BY_KEY) - {"run_as_admin"}
        with pytest.raises(NotFoundError, match=r"start\.bat"):
            app_settings.set_value(session, "run_as_admin", False)
        with pytest.raises(NotFoundError, match=r"start\.bat"):
            app_settings.clear(session, "run_as_admin")

    client = _signed_in(_on_this_machine(), center_gateway)
    listed = {item["key"] for item in client.get("/api/v1/settings", headers=HEADERS).json()}
    assert "run_as_admin" not in listed
    assert "safe_mode" in listed
    put = client.put("/api/v1/settings/run_as_admin", json={"value": False}, headers=HEADERS)
    assert put.status_code == 404, put.text
    assert "start.bat" in put.json()["detail"]
    gone = client.delete("/api/v1/settings/run_as_admin", headers=HEADERS)
    assert gone.status_code == 404, gone.text
    assert gone.json()["detail"] == put.json()["detail"]


# ------------------------------------------------------------- started by start.bat, as it was


def test_started_by_start_bat_the_screens_are_told_it_is_not() -> None:
    ensure_schema()

    assert _on_this_machine().get("/api/v1/auth/session").json()["installed_app"] is False


def test_started_by_start_bat_the_guard_lets_everything_through() -> None:
    """The guard itself, for the parts it stands in front of. (Calling them for real would
    take the frame off a window on the machine running the tests; their own tests hold that.)"""
    from app.server.api.deps import launcher_only

    assert launcher_only("Driving the app's window", "it is not")() is None
    assert launcher_only("Restart as Administrator", "it is not")() is None


def test_started_by_start_bat_the_window_service_still_drives_its_window(monkeypatch) -> None:
    """On Linux the service stops at *non-windows*, after the guard: the guard did not answer."""
    from app.server.services import window

    monkeypatch.setattr(window, "user32", None)
    assert window.strip_window_frame() == {"ok": False, "reason": "non-windows"}
    assert window.close_app_window() == {"ok": False, "reason": "non-windows"}


# ------------------------------------------------- start.bat's window, among the others on a PC

#: Where the programs are on the owner's PC: Chrome, the portable Chromium start.bat sets up, Edge,
#: the installed app, and its shell run from its source (`npm start` in desktop/).
CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PORTABLE = r"D:\saba-center\tools\browser\chrome.exe"
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
INSTALLED = r"C:\Users\owner\AppData\Local\Programs\Saba Center\Saba Center.exe"
FROM_SOURCE = r"D:\saba-center\desktop\node_modules\electron\dist\electron.exe"


@pytest.fixture
def windows_on_this_pc(monkeypatch):
    """Windows' visible Chromium windows, front first, as (handle, title, program): the server
    is start.bat's, and Windows is asked nothing else (`_NoWindowIsTouched`)."""
    from app.server.services import window

    monkeypatch.setattr(window.sys, "platform", "win32")
    monkeypatch.setattr(window, "user32", _NoWindowIsTouched())

    def these(*windows: tuple[int, str, str | None]) -> None:
        programs = {hwnd: program for hwnd, _, program in windows}
        monkeypatch.setattr(window, "_chromium_windows", lambda: [(h, t) for h, t, _ in windows])
        monkeypatch.setattr(window, "_program_of", programs.__getitem__)

    return these


def test_started_by_start_bat_the_installed_app_s_window_is_not_its_own(windows_on_this_pc) -> None:
    """The installed app open beside a start.bat server, even minimised or in front: the same
    class and the same title, and only the program that made it tells them apart. The server
    took its title bar off as the installed app's own server had (rev:window-frame-1)."""
    from app.server.services import window

    windows_on_this_pc((0x10, "Saba Center", INSTALLED), (0x20, "Saba Center", PORTABLE))
    assert window.find_app_window() == 0x20

    windows_on_this_pc((0x10, "Saba Center", INSTALLED), (0x30, "Saba Center", FROM_SOURCE))
    assert window.find_app_window() is None
    assert window.strip_window_frame() == {"ok": False, "reason": "window_not_found"}
    assert window.close_app_window() == {"ok": False, "reason": "window_not_found"}


def test_started_by_start_bat_a_browser_s_own_window_is_not_its_own(windows_on_this_pc) -> None:
    """The browser sign-in's page is titled Saba Center, and a browser names itself after a
    page's title in its own windows; start.bat's window, in Chromium's app mode, carries the
    title alone (rev:window-frame-2)."""
    from app.server.services import window

    windows_on_this_pc(
        (0x10, "Saba Center - Google Chrome", CHROME),
        (0x20, "Saba Center - Chromium", PORTABLE),
        (0x30, "Saba Center - Personal - Microsoft\u200b Edge", EDGE),
        (0x40, "Saba Center and 2 more pages - Microsoft\u200b Edge", EDGE),
        (0x50, "Saba MoBeLa Desktop", None),
        (0x60, "Saba Center", PORTABLE),
    )
    assert window.find_app_window() == 0x60

    windows_on_this_pc((0x10, "Saba Center - Google Chrome", CHROME))
    assert window.find_app_window() is None

    # Nor one a browser titles by the address, before the page has a title, or by the old name.
    for title in (
        "127.0.0.1:8765 - Google Chrome",
        "localhost:8765/vault - Personal - Microsoft\u200b Edge",
        "TG Sell Automations - Google Chrome",
        "How to reach 127.0.0.1:8765",
    ):
        windows_on_this_pc((0x10, title, CHROME))
        assert window.find_app_window() is None, title


def test_started_by_start_bat_on_another_port_its_window_is_found_by_that_address(
    windows_on_this_pc, monkeypatch
) -> None:
    """`TGSELL_PORT` moves start.bat's server, and its window is titled by that address."""
    from app.server.config import get_settings
    from app.server.services import window

    monkeypatch.setenv("TGSELL_PORT", "9123")
    get_settings.cache_clear()
    windows_on_this_pc((0x10, "127.0.0.1:9123/", PORTABLE))
    assert window.find_app_window() == 0x10
    windows_on_this_pc((0x10, "127.0.0.1:8765/", PORTABLE))
    assert window.find_app_window() is None


def test_started_by_start_bat_its_window_is_found_as_before(windows_on_this_pc) -> None:
    """Before its page has a title it is titled by its address; a window an older build opened
    has the old name; and a window whose program Windows will not name is taken for it, as
    every window was."""
    from app.server.services import window

    for title in ("Saba Center", "saba center", "127.0.0.1:8765/", "localhost:8765/vault"):
        windows_on_this_pc((0x10, title, PORTABLE))
        assert window.find_app_window() == 0x10, title
    windows_on_this_pc((0x10, "TG Sell Automations", CHROME))
    assert window.find_app_window() == 0x10
    windows_on_this_pc((0x10, "Saba Center", None))
    assert window.find_app_window() == 0x10
    # The installed app's own address is not start.bat's.
    windows_on_this_pc((0x10, "127.0.0.1:18765/", None))
    assert window.find_app_window() is None


def test_started_by_start_bat_a_window_whose_program_is_not_named_is_said_in_the_log(
    windows_on_this_pc, monkeypatch
) -> None:
    """Taken for start.bat's, its title bar can be taken off: were it the installed app's, the
    first fault this file is about would be back, and nothing else would say why. A lookup
    Windows refuses, or one that no longer works, is said once for each window it was asked
    about; a window whose program is named is not."""
    from app.server.services import window

    said: list[tuple[str, dict]] = []

    class _Log:
        def warning(self, event: str, **fields) -> None:
            said.append((event, fields))

    monkeypatch.setattr(window, "log", _Log())
    windows_on_this_pc(
        (0x10, "Saba Center - Google Chrome", None),
        (0x20, "Saba Center", INSTALLED),
        (0x30, "Saba Center", None),
    )

    assert window.find_app_window() == 0x30
    assert said == [("window.program_unknown", {"hwnd": 0x30})]


def test_started_by_start_bat_restart_as_administrator_is_offered(monkeypatch) -> None:
    from app.server.services import device_permissions

    ensure_schema()
    monkeypatch.setattr(device_permissions.sys, "platform", "win32")
    monkeypatch.setattr(device_permissions, "_is_admin", lambda: False)
    monkeypatch.setattr(
        device_permissions, "relaunch_as_admin", lambda: {"already_admin": True, "launched": False}
    )

    assert device_permissions.can_elevate() is True
    answer = _on_this_machine().post("/api/v1/system/permissions/elevate", headers=HEADERS)
    assert answer.status_code == 200, answer.text
    assert answer.json()["already_admin"] is True
