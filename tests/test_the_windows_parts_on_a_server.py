"""The Windows-only parts, on a server (`todo.md`, V2b).

Account Lab opens a real Telegram on the PC's desktop, device access asks Windows for rights,
the window controls drive the app's own window, and *show the folder* opens Explorer. On the
copy at `center.sabamobela.com` there is no desktop, no Windows and no window: each of them
failed by itself there, untidily. Now each is refused there with one sentence that says why,
and left off the screens. **On a PC nothing changes**, and the second half of this file holds
that.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.server.config import get_settings
from app.server.infra import secrets as secrets_mod
from app.server.infra.secrets import secret_box
from app.server.main import create_app
from app.server.schema import ensure_schema
from app.server.services import auth
from app.server.services import center as center_service

HEADERS = {"X-Requested-With": "tg-sell"}
OWNER = "owner@example.test"
PASSWORD = "the-owner-passw0rd"
PUBLIC = "https://center.example"
PROXY = "172.28.0.10"
STRANGER = "93.184.216.34"
PEPPER = "a-secret-made-on-the-server-and-kept-there-0123456789"

#: (verb, address, what the sentence names). Each is a part of the app that needs the
#: Windows PC it is installed on.
THE_WINDOWS_PARTS = [
    ("GET", "/api/v1/tglab/softwares", "Account Lab"),
    ("POST", "/api/v1/tglab/prepare/portable", "Account Lab"),
    ("POST", "/api/v1/tglab/open-folder", "Account Lab"),
    ("GET", "/api/v1/tglab/android/devices", "Account Lab"),
    ("POST", "/api/v1/imports/1/open-folder", "Showing a folder"),
    # The log folder, from Diagnostics (install review, startup A8).
    ("POST", "/api/v1/system/logs/open-folder", "Showing a folder"),
    # The desktop app's since 2026-11-19, at the owner's word: a curtain for a PC a person
    # steps away from. (The tunnel that was here too is nobody's since D219: its routes are gone.)
    ("POST", "/api/v1/auth/screen/lock", "The screen lock"),
    ("PUT", "/api/v1/auth/screen/pin", "The screen lock"),
    # A PC's since 2026-11-23 (D208): the copy on a server keeps no sign-in.
    ("POST", "/api/v1/auth/resume", "A kept sign-in"),
    # The exe's since 2026-12-09, at the owner's word: center's Inventory reads the stock and
    # sells nothing -- no run, no sale by hand.
    ("POST", "/api/v1/sell/runs", "Selling"),
    ("POST", "/api/v1/sell/runs/preview", "Selling"),
    ("POST", "/api/v1/sell/recovery", "Selling"),
    ("POST", "/api/v1/offers/1/settle", "Selling"),
    ("POST", "/api/v1/accounts/+10000000000/manual-sale/preview", "Selling"),
    ("POST", "/api/v1/accounts/+10000000000/manual-sale/start", "Selling"),
    ("POST", "/api/v1/accounts/+10000000000/manual-sale/handed-over", "Selling"),
    ("POST", "/api/v1/accounts/+10000000000/manual-sale", "Selling"),
]

#: Asked from this machine only (`require_local`), so they are tried from 127.0.0.1 on the
#: server — the one caller they answer — and from the public address.
THE_LOCAL_PARTS = [
    ("GET", "/api/v1/system/permissions", "Device access"),
    ("POST", "/api/v1/system/permissions/verify", "Device access"),
    ("POST", "/api/v1/system/window/open", "The app's window"),
    ("POST", "/api/v1/system/window/strip-frame", "The app's window"),
    ("POST", "/api/v1/system/window/minimize", "The app's window"),
    ("POST", "/api/v1/system/window/maximize", "The app's window"),
    ("POST", "/api/v1/system/window/close", "The app's window"),
]


@pytest.fixture(autouse=True)
def _nothing_on_this_desktop(monkeypatch):
    """These tests run on a Windows PC. If a guard were missing, the parts they knock on would
    open Explorer, minimise or close a window called *Saba Center* — the operator's own — or
    stop the process. Here each of them fails loudly instead of doing that."""
    from app.server.services import importing, softwares, tglab_prepare, window

    def never(*args, **kwargs):
        raise AssertionError("a Windows-only part ran in a test")

    for module, names in (
        (
            window,
            (
                "open_app_window",
                "strip_window_frame",
                "minimize_window",
                "maximize_or_restore_window",
                "close_app_window",
                "stop_project",
                "_shutdown_later",
            ),
        ),
        (softwares, ("reveal_softwares_folder", "reveal_apk")),
        (tglab_prepare, ("prepare_portable", "open_profile_folder")),
        (importing, ("reveal_in_file_manager",)),
    ):
        for name in names:
            monkeypatch.setattr(module, name, never)


@pytest.fixture(autouse=True)
def _a_fresh_process():
    secret_box.lock()
    auth.reset_for_tests()
    center_service.reset_for_tests()
    secrets_mod._machine_pepper.cache_clear()
    yield
    secret_box.lock()
    auth.reset_for_tests()
    center_service.reset_for_tests()
    secrets_mod._machine_pepper.cache_clear()


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setenv("TGSELL_PUBLIC_URL", PUBLIC)
    monkeypatch.setenv("TGSELL_TRUSTED_PROXY", PROXY)
    monkeypatch.setenv("TGSELL_PEPPER", PEPPER)
    get_settings.cache_clear()
    ensure_schema()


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


def _through_the_proxy() -> TestClient:
    client = TestClient(create_app(), base_url=PUBLIC, client=(PROXY, 40000))
    client.headers["x-forwarded-for"] = STRANGER
    return client


def _on_this_machine() -> TestClient:
    return TestClient(create_app(), base_url="http://127.0.0.1:8765")


def _refused_in_one_sentence(answer, what: str) -> None:
    assert answer.status_code == 409, answer.text
    body = answer.json()
    assert body["code"] == "server.pc_only", body
    assert body["detail"].startswith(what), body["detail"]
    assert "Windows PC" in body["detail"]
    assert body["detail"].count(". ") == 0, "one sentence"


# ------------------------------------------------------------------ on a server


@pytest.mark.parametrize(("method", "path", "what"), THE_WINDOWS_PARTS)
def test_on_a_server_the_windows_parts_are_refused_in_one_sentence(
    server, center_gateway, method, path, what
) -> None:
    client = _signed_in(_through_the_proxy(), center_gateway)

    answer = client.request(method, path, headers=HEADERS, json={"phone": "+10000000000"})

    _refused_in_one_sentence(answer, what)


@pytest.mark.parametrize(("method", "path", "what"), THE_LOCAL_PARTS)
def test_on_a_server_the_local_parts_say_why_too(server, method, path, what) -> None:
    """From the public address and from the server's own 127.0.0.1 alike: on a server there is
    no Windows to ask and no window to drive."""
    for client in (_through_the_proxy(), _on_this_machine()):
        _refused_in_one_sentence(client.request(method, path, headers=HEADERS), what)


def test_on_a_server_no_door_queues_a_run(server) -> None:
    """A key or an approval reaches `run_queue` without a screen's route: it refuses there too."""
    from app.server.api.deps import PcOnlyError
    from app.server.infra.db import session_scope
    from app.server.services import run_queue

    with session_scope() as session, pytest.raises(PcOnlyError, match=r"^Selling"):
        run_queue.put_on_the_queue(
            session,
            buyer_key="any",
            phones=["+10000000000"],
            dry_run=False,
            limit=None,
            confirm_set_hash=None,
            seller_phone=None,
            retry_tried=False,
            sign_out_at_end=False,
        )


def test_on_a_server_stopping_and_the_code_check_still_answer_this_machine(server) -> None:
    """The container's own health check reads `/system/code`; it is not a window control."""
    assert _on_this_machine().get("/api/v1/system/code").status_code == 200


def test_the_screens_are_told_it_is_a_server(server) -> None:
    assert _through_the_proxy().get("/api/v1/auth/session").json()["on_a_server"] is True


def test_on_a_server_a_sign_in_never_ends_on_the_lock_screen(server, center_gateway) -> None:
    """On a PC every sign-in ends on the lock screen for a person who has a PIN (§217). On a
    server there is no screen lock (**D178**): a PIN chosen there before 2026-11-19 is left in
    the database, and the form's sign-in ends in the app as the hand-off does."""
    from sqlalchemy import select

    from app.server.infra.db import session_scope
    from app.server.infra.models import User

    first = _signed_in(_through_the_proxy(), center_gateway)
    assert first.get("/api/v1/auth/session").json()["screen_locked"] is False
    with session_scope() as session:
        person = session.scalar(select(User).where(User.email_key == OWNER))
        auth.set_screen_pin(session, person, "48151")

    again = _signed_in(_through_the_proxy(), center_gateway)

    state = again.get("/api/v1/auth/session").json()
    assert (state["authenticated"], state["screen_locked"]) == (True, False)
    assert again.get("/api/v1/state", headers=HEADERS).status_code == 200
    # Asking whether a PIN is set, and giving one up, still answer there; only locking and
    # choosing one are the desktop app's.
    assert again.get("/api/v1/auth/screen/pin", headers=HEADERS).status_code == 200
    unlocking = again.post("/api/v1/auth/screen/unlock", headers=HEADERS, json={"pin": "48151"})
    assert unlocking.json().get("code") != "server.pc_only", unlocking.text


def test_on_a_server_the_network_answer_is_the_sites_own_address(server, center_gateway) -> None:
    """What a partner uploads to and what another program is pointed at: the public address,
    not the container's on its own network (as it was until 2026-11-19)."""
    client = _signed_in(_through_the_proxy(), center_gateway)

    answer = client.get("/api/v1/system/network/info", headers=HEADERS)

    assert answer.status_code == 200, answer.text
    info = answer.json()
    assert info["public_url"] == PUBLIC
    assert info["upload_endpoint"] == f"{PUBLIC}/upload/<key>"  # each key's own page (D255)
    assert info["push_endpoint"] == f"{PUBLIC}/api/v1/imports/push"
    assert (info["tunnel_url"], info["tunnel_active"], info["lan_url"]) == (None, False, None)


#: The settings that are a Windows PC's own: how ``start.bat`` starts the app, which disk the
#: backups go to, and how long a sign-in is kept (D208).
THE_PCS_OWN = {"run_as_admin": False, "backups_dir": "/tmp/somewhere-else", "kept_sign_in_days": 30}


def test_on_a_server_a_setting_of_the_pc_is_neither_listed_nor_changed(server) -> None:
    """*Start with Administrator rights* is read by start.bat on Windows, *Backup folder* is for
    a second disk, and *Keep a sign-in for* is how long this PC keeps one (D208). The copy on a
    server has no start.bat, one volume and no kept sign-in: none of them is on its page, and
    none can be set there by a request that names it (the owner, 2026-11-19, of the site's
    settings: "keep only those we need")."""
    from app.server.domain.errors import NotFoundError
    from app.server.infra.db import session_scope
    from app.server.services import app_settings

    assert {key for key, definition in app_settings.BY_KEY.items() if definition.pc_only} == set(
        THE_PCS_OWN
    )
    with session_scope() as session:
        listed = {item["key"] for item in app_settings.describe(session)}
        # Everything that is not a PC's own is still there, and nothing that is.
        assert listed == set(app_settings.BY_KEY) - set(THE_PCS_OWN)
        for key, something in THE_PCS_OWN.items():
            with pytest.raises(NotFoundError, match="Windows PC"):
                app_settings.set_value(session, key, something)
            with pytest.raises(NotFoundError, match="Windows PC"):
                app_settings.clear(session, key)


def test_on_a_server_the_page_cannot_name_one_either(server, center_gateway) -> None:
    """The same refusal over HTTP, where the page -- or anything holding a session -- asks."""
    client = _signed_in(_through_the_proxy(), center_gateway)

    listed = {item["key"] for item in client.get("/api/v1/settings", headers=HEADERS).json()}
    assert not listed & set(THE_PCS_OWN)
    assert "safe_mode" in listed
    for key, something in THE_PCS_OWN.items():
        put = client.put(f"/api/v1/settings/{key}", json={"value": something}, headers=HEADERS)
        assert put.status_code == 404, put.text
        assert "Windows PC" in put.json()["detail"]
        assert client.delete(f"/api/v1/settings/{key}", headers=HEADERS).status_code == 404


def test_on_a_server_a_row_left_from_before_is_not_followed(server, tmp_path) -> None:
    """A PC's own setting has no say on a server. A *Backup folder* somebody chose there before
    2026-11-19 would otherwise still be where the backups went, on a copy whose page no longer
    shows it; and the one other folder that passes the check there is memory."""
    from app.server.config import get_settings
    from app.server.infra.db import session_scope
    from app.server.infra.models import SettingRow
    from app.server.services import app_settings, backup

    with session_scope() as session:
        session.add(
            SettingRow(key=app_settings.PREFIX + "backups_dir", value=str(tmp_path / "elsewhere"))
        )
    app_settings.reset_cache()

    assert backup.folder() == get_settings().backups_dir
    assert app_settings.value("backups_dir") == get_settings().backups_dir


# ------------------------------------------------------------------ on a PC, as it was


def test_on_a_pc_every_setting_is_listed_the_pcs_own_among_them() -> None:
    from app.server.infra.db import session_scope
    from app.server.services import app_settings

    ensure_schema()
    with session_scope() as session:
        listed = {item["key"] for item in app_settings.describe(session)}

    assert listed == set(app_settings.BY_KEY)
    assert "run_as_admin" in listed


def test_on_a_pc_the_screens_are_told_it_is_not(center_gateway) -> None:
    ensure_schema()

    assert _on_this_machine().get("/api/v1/auth/session").json()["on_a_server"] is False


def test_on_a_pc_the_guard_lets_everything_through() -> None:
    """The guard itself, for every part it stands in front of. (Calling the parts for real on
    a PC would open Explorer, Telegram and the app's window on the machine running the tests;
    their own tests hold what they do.)"""
    from app.server.api.deps import pc_only

    for what in {what for _, _, what in THE_WINDOWS_PARTS + THE_LOCAL_PARTS}:
        assert pc_only(what)() is None


@pytest.mark.usefixtures("a_network")
def test_on_a_pc_account_lab_and_device_access_still_answer(center_gateway) -> None:
    ensure_schema()
    client = _signed_in(_on_this_machine(), center_gateway)

    assert client.get("/api/v1/tglab/softwares").status_code == 200
    assert client.get("/api/v1/system/permissions").status_code == 200
