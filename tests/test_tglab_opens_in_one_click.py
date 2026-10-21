# ruff: noqa: F811 — see the imports of `db` and `env` below
"""*Open* does in one click what took ten (`docs/TODO.md`, the TG Lab review, T5 — the P1 half).

* **The proxy is offered until Telegram has it.** With the port fixed, a profile whose Telegram
  has already carried a connection through the bridge has the proxy saved: it is opened without
  the deep link, so there is no prompt to click. A profile that has not — new, or wiped since —
  is handed it, and *Send the proxy again* always hands it.
* **"Signed in here"** is read from the profile (``tdata/D877F783D5D3EF8C/maps``, which Telegram
  Desktop writes for a signed-in account), so a reopen is not treated as a first sign-in.
* **The APK only when it is missing or older.** It was reinstalled — 79 MB, 20–60 s — on every
  Android open.
* **A code from before the open is not this sign-in's.** *Open* starts the listener before the
  operator has typed the number, so it asks for codes that arrive after it; an older code still
  in the chat is from another sign-in and would be refused.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from sqlalchemy import select
from test_exit_bridge import _write_sidecar, db  # noqa: F401
from test_run_offers_end_to_end import (
    _seed,
    env,  # noqa: F401
)

from app.server.api.routes.accounts import login_code
from app.server.api.schemas import LoginCodeRequest
from app.server.domain.errors import ConflictError
from app.server.infra.models import Task
from app.server.services import exit_bridge, softwares, tglab_prepare
from app.server.services.verification import read_login_code

EXIT = [2, "exit.example.net", 1080, True, "u", "p"]
PHONE = "15551230001"


@pytest.fixture
def launches(monkeypatch) -> list[dict]:
    seen: list[dict] = []

    def launch(phone, *, deep_link=None):
        seen.append({"phone": phone, "deep_link": deep_link})
        return {"ok": True, "pid": 4242, "mode": "isolated"}

    monkeypatch.setattr(softwares, "launch_portable", launch)
    return seen


def _profile_has_settings(phone: str = PHONE) -> Path:
    tdata = softwares.portable_profile(phone) / "tdata"
    tdata.mkdir(parents=True, exist_ok=True)
    (tdata / "settingss").write_bytes(b"settings")
    return tdata


# ------------------------------------------------------------------------- the proxy prompt


def test_portable_is_handed_the_proxy_until_its_telegram_has_used_it(launches):
    _write_sidecar(PHONE, EXIT)

    first = tglab_prepare.prepare_portable(PHONE)
    exit_bridge._confirm(PHONE, "portable")  # its Telegram carried a connection through it
    _profile_has_settings()
    again = tglab_prepare.prepare_portable(PHONE)

    assert launches[0]["deep_link"] == first["bridge"]["socks_url"] and first["proxy_handed"]
    assert launches[1]["deep_link"] is None and again["proxy_handed"] is False
    assert again["bridge"]["port"] == first["bridge"]["port"]


def test_a_profile_wiped_since_is_handed_the_proxy_again(launches):
    """The record says the proxy is saved — but in a profile that is no longer there."""
    _write_sidecar(PHONE, EXIT)
    tglab_prepare.prepare_portable(PHONE)
    exit_bridge._confirm(PHONE, "portable")  # … and then the profile folder was deleted

    again = tglab_prepare.prepare_portable(PHONE)

    assert launches[1]["deep_link"] is not None and again["proxy_handed"] is True


def test_send_the_proxy_again_hands_it_whatever_the_record_says(launches):
    _write_sidecar(PHONE, EXIT)
    tglab_prepare.prepare_portable(PHONE)
    exit_bridge._confirm(PHONE, "portable")
    _profile_has_settings()

    again = tglab_prepare.prepare_portable(PHONE, resend_proxy=True)

    assert launches[1]["deep_link"] == again["bridge"]["socks_url"]


def test_signed_in_here_is_read_from_the_profile(launches):
    _write_sidecar(PHONE, EXIT)
    assert tglab_prepare.prepare_portable(PHONE)["signed_in_here"] is False

    account_data = _profile_has_settings() / "D877F783D5D3EF8C"
    account_data.mkdir()
    (account_data / "maps").write_bytes(b"map")

    assert tglab_prepare.prepare_portable(PHONE)["signed_in_here"] is True
    assert tglab_prepare.client_status(PHONE)["portable"]["signed_in_here"] is True


# ------------------------------------------------------------------------- Android's APK


@pytest.fixture
def adb(monkeypatch, tmp_path) -> dict:
    """An emulator that answers ``pm list packages`` with ``installed`` and records the rest."""
    apk = tmp_path / "Telegram.apk"
    apk.write_bytes(b"apk")
    state: dict = {"installed": "", "commands": []}

    class _Done:
        def __init__(self, stdout: str = "") -> None:
            self.returncode, self.stdout, self.stderr = 0, stdout, ""

    def run(_adb, serial, *args, check=True, timeout=15):
        state["commands"].append(list(args))
        if args[:3] == ("shell", "pm", "list"):
            return _Done(state["installed"])
        if args and args[0] == "install":
            return _Done("Success")
        return _Done()

    monkeypatch.setattr(softwares, "_find_adb_path", lambda: tmp_path / "adb.exe")
    monkeypatch.setattr(softwares, "apk_path", lambda: apk)
    monkeypatch.setattr(
        softwares, "apk_manifest", lambda _path: ("org.telegram.messenger.web", 69669, "12.9.0")
    )
    monkeypatch.setattr(tglab_prepare, "_pick_device", lambda _adb: "emulator-5554")
    monkeypatch.setattr(tglab_prepare, "_adb", run)
    return state


@pytest.mark.parametrize(
    ("installed", "action"),
    [
        ("", "installed"),
        ("package:org.telegram.messenger.web versionCode:69000", "updated"),
        ("package:org.telegram.messenger.web versionCode:69669", "kept"),
        ("package:org.telegram.messenger.web versionCode:70001", "kept"),
    ],
)
def test_the_apk_is_installed_only_when_missing_or_older(adb, installed, action):
    _write_sidecar(PHONE, EXIT)
    adb["installed"] = installed

    result = tglab_prepare.prepare_android(PHONE)

    installs = [c for c in adb["commands"] if c and c[0] == "install"]
    assert result["apk"]["action"] == action
    assert bool(installs) is (action != "kept")
    assert result["apk"]["version"] == "12.9.0"


def test_close_takes_the_android_port_back_from_the_device(adb, monkeypatch):
    monkeypatch.setattr(softwares, "close_portable", lambda phone: {"closed": 0, "message": ""})
    _write_sidecar(PHONE, EXIT)
    port = tglab_prepare.prepare_android(PHONE)["bridge"]["port"]

    tglab_prepare.close(PHONE)

    assert ["reverse", "--remove", f"tcp:{port}"] in adb["commands"]
    assert exit_bridge.status(PHONE)["android"]["running"] is False


def test_the_bundled_apk_names_its_package_and_version():
    apk = softwares.apk_path()
    if apk is None:
        pytest.skip("no Telegram.apk in tools/softwares on this machine")
    package, code, name = softwares.apk_manifest(apk)
    assert package.startswith("org.telegram.messenger")
    assert code > 0 and name


# ------------------------------------------------------------------------- Live OTP


@pytest.mark.asyncio
async def test_a_code_from_before_the_open_is_not_this_sign_ins(env):
    phone = "5215512340001"
    _seed(env, scripts={phone: []})
    env["gw"].set_account(
        phone, recent_login_code="11111", recent_login_code_age_s=90, login_code="22222"
    )

    fresh = await read_login_code(phone, owner="test", since=time.time())
    plain = await read_login_code(phone, owner="test")

    assert (fresh.code, fresh.source) == ("22222", "waited")
    assert (plain.code, plain.source) == ("11111", "recent"), "the hand-sale reader, unchanged"


def test_asking_for_a_fresh_code_records_when_it_was_asked(env):
    phone = "5215512340001"
    _seed(env, scripts={phone: []})
    before = time.time()

    with env["sf"]() as session:
        login_code(phone, LoginCodeRequest(fresh_only=True), session=session, _="test")
        session.commit()
        task = session.scalar(select(Task).where(Task.kind == "read_login_code"))

    assert before <= task.payload["since"] <= time.time()


# ------------------------------------------------------------------------- the routes


def test_the_new_routes_are_served_and_ask_who_is_calling():
    """A path that matched nothing would answer 404 or 405; these are the routes, asking for a
    sign-in before anything — the clipboard above all."""
    from fastapi.testclient import TestClient

    from app.server.main import create_app

    client = TestClient(create_app(), base_url="http://127.0.0.1:8765")
    for method, path, body in (
        ("GET", f"/api/v1/tglab/clients/{PHONE}", None),
        ("POST", "/api/v1/tglab/clipboard", {"text": "12345"}),
        ("POST", "/api/v1/tglab/close", {"phone": PHONE}),
    ):
        response = client.request(method, path, json=body)
        assert response.status_code == 401, (path, response.text)


def test_open_on_android_starts_the_installed_emulator_and_waits_for_it(adb, monkeypatch):
    """Nothing attached and LDPlayer installed: Open starts it and waits, rather than send the
    operator off to start it by hand (asked: "fully set up, so the user does not click anything")."""
    _write_sidecar(PHONE, EXIT)
    attached = iter([None, None, "emulator-5554"])  # booting, booting, up
    monkeypatch.setattr(tglab_prepare, "_pick_device", lambda _adb: next(attached))
    monkeypatch.setattr(
        softwares, "find_emulator", lambda: Path(r"C:\LDPlayer\LDPlayer9\dnplayer.exe")
    )
    started: list[str] = []
    monkeypatch.setattr(
        softwares, "start_emulator", lambda: started.append("ldconsole") or {"ok": True}
    )
    monkeypatch.setattr(tglab_prepare.time, "sleep", lambda _s: None)

    result = tglab_prepare.prepare_android(PHONE)

    assert started == ["ldconsole"]
    assert result["serial"] == "emulator-5554"


def test_an_emulator_that_never_comes_up_is_said_not_waited_on_forever(adb, monkeypatch):
    _write_sidecar(PHONE, EXIT)
    monkeypatch.setattr(tglab_prepare, "_pick_device", lambda _adb: None)
    monkeypatch.setattr(
        softwares, "find_emulator", lambda: Path(r"C:\LDPlayer\LDPlayer9\dnplayer.exe")
    )
    monkeypatch.setattr(softwares, "start_emulator", lambda: {"ok": True})
    monkeypatch.setattr(tglab_prepare, "EMULATOR_BOOT_S", 0)

    with pytest.raises(ConflictError) as refused:
        tglab_prepare.prepare_android(PHONE)

    assert refused.value.code == "tglab.no_device"
    assert "did not come up" in refused.value.message
