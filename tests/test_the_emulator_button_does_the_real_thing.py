"""*Download and install LDPlayer 9* does what it says, in the background, and the page can watch.

The button (*Install / Launch LDPlayer 9 Emulator*) ran ``tools/softwares/ldplayer9_setup.exe``
— a file nothing in the project produces: ``tools_setup`` downloads LDPlayer's own installer into
``tools/.downloads`` and deletes it once installed, and the emulator is off by default in that
setup (``tools_emulator``). So it always failed with "installer was not found", and two messages
still sent the operator to "start.bat's next start".

Now ``POST /tglab/android/install-emulator`` runs ``tools_setup``'s download + silent install on
a thread and answers at once; ``GET /tglab/softwares`` carries ``android.emulator`` —
``downloading`` → ``installing`` → ``installed`` / ``failed``, with a line of detail — for the
page to poll. An installer the operator dropped into the softwares folder is still run. Nothing
is downloaded or run here: the install is a seam.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest
from test_exit_bridge import _write_sidecar, db  # noqa: F401
from test_tglab_opens_in_one_click import EXIT, PHONE

from app.server import tools_setup
from app.server.domain.errors import ConflictError
from app.server.services import device_permissions, softwares, tglab_prepare

LDPLAYER = Path(r"C:\LDPlayer\LDPlayer9\dnplayer.exe")


@pytest.fixture(autouse=True)
def _nothing_installed(monkeypatch):
    """No emulator, no local installer, every capability granted — and the job forgotten."""
    monkeypatch.setattr(softwares, "find_emulator", lambda: None)
    monkeypatch.setattr(softwares, "_local_emulator_installer", lambda: None)
    monkeypatch.setattr(device_permissions, "is_capability_granted", lambda name: True)
    softwares._emulator_job.update(state=None, detail="", thread=None)
    yield
    thread = softwares._emulator_job.get("thread")
    if thread is not None:
        thread.join(timeout=5)
    softwares._emulator_job.update(state=None, detail="", thread=None)


@pytest.fixture
def install(monkeypatch) -> dict:
    """``tools_setup._install_emulator`` as a seam: reports a download and an install, then
    waits to be let go, then says where LDPlayer went — exactly what the real one does."""
    state: dict = {"calls": [], "release": threading.Event(), "fail": None}

    def fake(layout, *, report=None):
        state["calls"].append(layout)
        report("downloading", "120 of 809 MB (14%)")
        report("installing", "signed by JUST OKAY LIMITED; installing silently")
        state["release"].wait(timeout=10)
        if state["fail"]:
            raise tools_setup.SetupError(state["fail"])
        monkeypatch.setattr(softwares, "find_emulator", lambda: LDPLAYER)
        return f"LDPlayer 9 (signed by JUST OKAY LIMITED), at {LDPLAYER.parent}"

    monkeypatch.setattr(tools_setup, "_install_emulator", fake)
    return state


def _wait_for(state: str, timeout: float = 5.0) -> dict:
    for _ in range(int(timeout * 20)):
        current = softwares.emulator_state()
        if current["state"] == state:
            return current
        time.sleep(0.05)
    return softwares.emulator_state()


# ------------------------------------------------------------------------- the button


def test_the_button_downloads_and_installs_in_the_background_and_answers_at_once(install):
    answer = softwares.install_emulator()

    assert answer["ok"] is True and answer["state"] == "downloading"
    assert "809 MB" in answer["message"]
    progress = _wait_for("installing")
    assert progress["detail"] == "signed by JUST OKAY LIMITED; installing silently"
    assert softwares.get_softwares_status()["android"]["emulator"]["state"] == "installing"

    install["release"].set()
    done = _wait_for("installed")
    assert done["state"] == "installed" and done["detail"] == str(LDPLAYER.parent)
    assert install["calls"] and install["calls"][0].tools == softwares.REPO_ROOT / "tools"


def test_a_second_click_while_it_runs_starts_nothing_more(install):
    softwares.install_emulator()
    _wait_for("installing")

    again = softwares.install_emulator()

    assert again["state"] == "installing" and again["message"].startswith("Already installing")
    assert len(install["calls"]) == 1
    install["release"].set()


def test_a_failed_setup_is_said_and_can_be_retried(install):
    install["fail"] = "the download does not match"
    softwares.install_emulator()
    install["release"].set()

    failed = _wait_for("failed")

    assert failed["state"] == "failed" and "does not match" in failed["detail"]
    install["fail"], install["calls"] = None, []
    install["release"].clear()
    assert softwares.install_emulator()["state"] == "downloading", "the button is live again"
    install["release"].set()
    assert _wait_for("installed")["state"] == "installed"


def test_an_emulator_that_is_there_is_not_installed_again(monkeypatch, install):
    monkeypatch.setattr(softwares, "find_emulator", lambda: LDPLAYER)

    answer = softwares.install_emulator()

    assert answer["state"] == "installed" and str(LDPLAYER.parent) in answer["message"]
    assert install["calls"] == []
    assert softwares.emulator_state() == {
        "state": "installed",
        "detail": str(LDPLAYER.parent),
        "download_mb": tools_setup.LDPLAYER_MB,
    }


def test_an_installer_the_operator_dropped_in_is_still_run(monkeypatch, tmp_path, install):
    setup_exe = tmp_path / "ldplayer9_setup.exe"
    setup_exe.write_bytes(b"installer")
    monkeypatch.setattr(softwares, "_local_emulator_installer", lambda: setup_exe)
    ran: list[Path] = []
    monkeypatch.setattr(softwares, "_run_local_installer", ran.append)

    answer = softwares.install_emulator()

    assert ran == [setup_exe] and answer["state"] == "installing"
    assert install["calls"] == [], "nothing downloaded when there is an installer to run"


def test_without_administrator_privilege_it_refuses_before_downloading(monkeypatch, install):
    monkeypatch.setattr(
        device_permissions, "is_capability_granted", lambda name: name != "Administrator Privilege"
    )

    with pytest.raises(device_permissions.CapabilityDenied):
        softwares.install_emulator()
    assert install["calls"] == []
    assert softwares.emulator_state()["state"] == "missing"


# ------------------------------------------------------------------------- the messages


def test_no_message_sends_the_operator_to_start_bat_any_more(monkeypatch, tmp_path):
    monkeypatch.setattr(device_permissions, "require_capability", lambda name: None)
    started = softwares.start_emulator()
    assert started["ok"] is False and "start.bat" not in started["message"]
    assert "Download and install LDPlayer 9" in started["message"]
    assert "TGSELL_TOOLS_EMULATOR=true" in started["message"]

    _write_sidecar(PHONE, EXIT)
    monkeypatch.setattr(softwares, "_find_adb_path", lambda: tmp_path / "adb.exe")
    monkeypatch.setattr(tglab_prepare, "_pick_device", lambda _adb: None)
    with pytest.raises(ConflictError) as refused:
        tglab_prepare.prepare_android(PHONE)
    assert refused.value.code == "tglab.no_device"
    assert "start.bat" not in refused.value.message
    assert "Download and install LDPlayer 9" in refused.value.message


# ------------------------------------------------------------------------- tools_setup's side


def test_the_setup_reports_its_download_and_install_when_asked(monkeypatch, tmp_path):
    """The page's progress comes from the same install ``run.cmd`` runs — told as it goes."""
    layout = tools_setup.Layout(tmp_path / "tools")
    reported: list[tuple[str, str]] = []

    def download(url, dest, label, on_progress=None):
        on_progress(100_000_000, 809_000_000)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"installer")
        return dest

    monkeypatch.setattr(tools_setup, "_download", download)
    monkeypatch.setattr(tools_setup, "_signed_by", lambda path, publishers: "JUST OKAY LIMITED")
    monkeypatch.setattr(tools_setup, "_run_elevated", lambda exe, args, timeout_s: 0)
    monkeypatch.setattr(tools_setup.time, "sleep", lambda _s: None)
    monkeypatch.setattr(softwares, "find_emulator", lambda: LDPLAYER)

    result = tools_setup._install_emulator(layout, report=lambda s, d: reported.append((s, d)))

    assert reported[0] == ("downloading", f"LDPlayer 9, about {tools_setup.LDPLAYER_MB} MB")
    assert reported[1] == ("downloading", "100 of 809 MB (12%)")
    assert reported[2][0] == "installing" and "JUST OKAY LIMITED" in reported[2][1]
    assert "JUST OKAY LIMITED" in result
