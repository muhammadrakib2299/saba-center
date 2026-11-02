"""The first start on a new PC sets TG Lab's tools up by itself — and never runs what it cannot vouch for.

Asked on 2026-10-20: *"download TG Lab's tools itself on a new PC, also Chromium and the emulator —
install and fully set up automatically, so the user does not click anything."* ``tools\\`` is not
in git, so a fresh clone had none of them (OPERATIONS §11). ``run.cmd`` now runs
``app.server.tools_setup`` before the server: what is there is skipped; what is missing is fetched
from its maker and **checked before it is put in place** — a signature (Telegram, Google, LDPlayer's
publisher) or the source's own checksum (scrcpy, Chromium). An archive that would write outside its
folder is refused. A failure is one line, never the end of the start.

No network here: the download is a seam, the archives are built in the test, and Windows' signature
check is stubbed — what is tested is what the setup does with each answer.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from app.server import tools_setup
from app.server.tools_setup import Layout, SetupError


def _zip(path: Path, files: dict[str, bytes]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return path


@pytest.fixture
def layout(tmp_path) -> Layout:
    return Layout(tmp_path / "tools")


def _no_network(monkeypatch):
    def refuse(*_a, **_k):
        pytest.fail("something was downloaded")

    monkeypatch.setattr(tools_setup, "_download", refuse)
    monkeypatch.setattr(tools_setup, "_get_json", refuse)


# --------------------------------------------------------------------------- what is there


def test_a_tool_that_is_there_is_left_alone(monkeypatch, layout):
    _no_network(monkeypatch)
    (layout.platform_tools).mkdir(parents=True)
    (layout.platform_tools / "adb.exe").write_bytes(b"adb")

    results = tools_setup.setup(layout, only={"adb"}, look_elsewhere=False)

    assert results == {"adb": "present"}


def test_the_emulator_can_be_left_out(monkeypatch, layout):
    _no_network(monkeypatch)
    results = tools_setup.setup(layout, only={"emulator"}, emulator=False, look_elsewhere=False)
    assert results["emulator"].startswith("skipped:")


def test_switched_off_the_start_checks_nothing(monkeypatch):
    monkeypatch.setenv("TGSELL_TOOLS_AUTOSETUP", "false")
    from app.server.config import get_settings

    get_settings.cache_clear()
    monkeypatch.setattr(tools_setup, "setup", lambda *a, **k: pytest.fail("set up while off"))
    assert tools_setup.main([]) == 0


# --------------------------------------------------------------------------- unpacking


def test_an_archive_is_unpacked_under_its_own_top_folder_dropped(tmp_path, layout):
    archive = _zip(
        tmp_path / "pt.zip",
        {"platform-tools/adb.exe": b"adb", "platform-tools/lib/AdbWinApi.dll": b"dll"},
    )

    tools_setup._unpack(archive, layout.platform_tools, must_have="adb.exe")

    assert (layout.platform_tools / "adb.exe").read_bytes() == b"adb"
    assert (layout.platform_tools / "lib" / "AdbWinApi.dll").is_file()
    assert not (layout.platform_tools.parent / "platform-tools.unpacking").exists()


def test_an_archive_that_writes_outside_its_folder_is_refused(tmp_path, layout):
    archive = tmp_path / "evil.zip"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zipped:
        zipped.writestr("scrcpy/scrcpy.exe", b"x")
        zipped.writestr("scrcpy/../../escaped.txt", b"owned")
    archive.write_bytes(buffer.getvalue())

    with pytest.raises(SetupError, match="unsafe path"):
        tools_setup._unpack(archive, layout.scrcpy, must_have="scrcpy.exe")

    assert not layout.scrcpy.exists()
    assert not any(tmp_path.rglob("escaped.txt"))


def test_a_download_that_fails_its_check_is_never_put_in_place(tmp_path, layout):
    archive = _zip(tmp_path / "tp.zip", {"Telegram/Telegram.exe": b"not really telegram"})

    def not_signed(staged: Path):
        raise SetupError("Telegram.exe is not validly signed (NotSigned)")

    with pytest.raises(SetupError, match="not validly signed"):
        tools_setup._unpack(archive, layout.portable, must_have="Telegram.exe", check=not_signed)

    assert not layout.portable.exists()


def test_into_a_folder_that_has_a_profile_the_profile_stays(tmp_path, layout):
    """The shared Portable folder can hold a Telegram profile: unpacking over it keeps it."""
    (layout.portable / "tdata").mkdir(parents=True)
    (layout.portable / "tdata" / "key_datas").write_bytes(b"a profile")
    archive = _zip(
        tmp_path / "tp.zip", {"Telegram/Telegram.exe": b"exe", "Telegram/modules/x.dll": b"dll"}
    )

    tools_setup._unpack(archive, layout.portable, must_have="Telegram.exe")

    assert (layout.portable / "tdata" / "key_datas").read_bytes() == b"a profile"
    assert (layout.portable / "Telegram.exe").read_bytes() == b"exe"


# --------------------------------------------------------------------------- downloads


def test_a_cut_download_never_looks_finished(monkeypatch, tmp_path):
    class Short:
        headers = {"Content-Length": "10"}

        def __init__(self):
            self.chunks = [b"12345", b""]

        def read(self, _n):
            return self.chunks.pop(0)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(tools_setup.urllib.request, "urlopen", lambda *a, **k: Short())
    monkeypatch.setattr(tools_setup.time, "sleep", lambda _s: None)
    dest = tmp_path / "x.zip"

    with pytest.raises(SetupError, match="stopped at 5"):
        tools_setup._download("https://example.invalid/x.zip", dest, "X")

    assert not dest.exists() and not (tmp_path / "x.zip.part").exists()


def test_scrcpy_is_refused_when_it_does_not_match_its_release(monkeypatch, tmp_path, layout):
    monkeypatch.setattr(
        tools_setup,
        "_get_json",
        lambda url: {
            "tag_name": "v5.0.1",
            "assets": [
                {
                    "name": "scrcpy-win64-v5.0.1.zip",
                    "browser_download_url": "https://example.invalid/s.zip",
                    "digest": "sha256:" + "0" * 64,
                }
            ],
        },
    )

    def fake_download(url, dest, label):
        return _zip(dest, {"scrcpy-win64-v5.0.1/scrcpy.exe": b"tampered"})

    monkeypatch.setattr(tools_setup, "_download", fake_download)

    with pytest.raises(SetupError, match="SHA-256"):
        tools_setup._install_scrcpy(layout)
    assert not layout.scrcpy.exists()


def test_chromium_is_the_build_at_the_stable_release_not_an_older_namesake(monkeypatch):
    """The store lists by prefix: page 16975 also lists 6-digit revisions from years ago."""

    def answers(url):
        if "chromiumdash" in url:
            return [{"chromium_main_branch_position": 1697595}]
        return {"prefixes": ["Win_x64/169750/", "Win_x64/1697577/", "Win_x64/1697598/"]}

    monkeypatch.setattr(tools_setup, "_get_json", answers)

    assert tools_setup._chromium_revision() == 1697577


def test_chromium_that_does_not_match_googles_checksum_is_refused(monkeypatch, layout):
    monkeypatch.setattr(tools_setup, "_chromium_revision", lambda: 1697577)
    monkeypatch.setattr(
        tools_setup, "_get_json", lambda url: {"md5Hash": "AAAAAAAAAAAAAAAAAAAAAA=="}
    )
    monkeypatch.setattr(
        tools_setup,
        "_download",
        lambda url, dest, label: _zip(
            dest, {"chrome-win/chrome.exe": b"x", "chrome-win/chrome.dll": b"y"}
        ),
    )

    with pytest.raises(SetupError, match="checksum"):
        tools_setup._install_chromium(layout)
    assert not layout.browser.exists()


# --------------------------------------------------------------------------- signatures


def test_a_publisher_with_a_comma_in_its_name_is_read_whole():
    subject = (
        'CN="XUANZHI INTERNATIONAL CO., LIMITED", O="XUANZHI INTERNATIONAL CO., LIMITED", C=HK'
    )
    assert tools_setup._subject_field(subject, "O") == "XUANZHI INTERNATIONAL CO., LIMITED"
    assert (
        tools_setup._subject_field(
            "E=info@telegram.org, CN=Telegram FZ-LLC, O=Telegram FZ-LLC", "O"
        )
        == "Telegram FZ-LLC"
    )


# --------------------------------------------------------------------------- the emulator


@pytest.fixture
def emulator_world(monkeypatch, layout):
    """An installer already downloaded; find_emulator answers what `installed` says."""
    from app.server.services import softwares

    state = {"installed": None, "ran": []}
    layout.downloads.mkdir(parents=True)
    (layout.downloads / tools_setup.LDPLAYER_FILE).write_bytes(b"installer")
    monkeypatch.setattr(softwares, "find_emulator", lambda: state["installed"])
    monkeypatch.setattr(tools_setup.time, "sleep", lambda _s: None)

    def run(exe, args, timeout_s):
        state["ran"].append((Path(exe).name, list(args)))
        state["installed"] = Path(r"C:\LDPlayer\LDPlayer9\dnplayer.exe")
        return 0

    monkeypatch.setattr(tools_setup, "_run_elevated", run)
    return state


def test_the_emulator_installs_silently_once_its_signature_is_ldplayers(
    monkeypatch, layout, emulator_world
):
    monkeypatch.setattr(tools_setup, "_signed_by", lambda path, publishers: "JUST OKAY LIMITED")

    result = tools_setup._install_emulator(layout)

    assert emulator_world["ran"] == [(tools_setup.LDPLAYER_FILE, ["-silence"])]
    assert "JUST OKAY LIMITED" in result
    assert not (layout.downloads / tools_setup.LDPLAYER_FILE).exists(), (
        "the installer is cleaned up"
    )


def test_an_emulator_installer_signed_by_anyone_else_is_never_run(
    monkeypatch, layout, emulator_world
):
    def someone_else(path, publishers):
        raise SetupError(f"{path.name} is signed by 'Somebody Ltd', not by LDPlayer's publisher")

    monkeypatch.setattr(tools_setup, "_signed_by", someone_else)

    with pytest.raises(SetupError, match="Somebody"):
        tools_setup._install_emulator(layout)
    assert emulator_world["ran"] == []
    assert not (layout.downloads / tools_setup.LDPLAYER_FILE).exists(), "a suspect file is not kept"


def test_the_emulator_respects_device_permissions(monkeypatch, layout, emulator_world):
    from app.server.services import device_permissions

    monkeypatch.setattr(
        device_permissions, "is_capability_granted", lambda name: name != "Administrator Privilege"
    )
    monkeypatch.setattr(tools_setup, "_signed_by", lambda path, publishers: "JUST OKAY LIMITED")

    with pytest.raises(SetupError, match="Administrator Privilege"):
        tools_setup._install_emulator(layout)
    assert emulator_world["ran"] == []


def test_one_tool_failing_does_not_stop_the_next_or_the_start(monkeypatch, layout):
    order: list[str] = []

    def failing(lay):
        order.append("adb")
        raise SetupError("no internet")

    def working(lay):
        order.append("scrcpy")
        return "scrcpy v5"

    monkeypatch.setattr(
        tools_setup,
        "TOOLS",
        (
            tools_setup.Tool("adb", "ADB", 8, lambda lay: False, failing),
            tools_setup.Tool("scrcpy", "scrcpy", 11, lambda lay: False, working),
        ),
    )

    results = tools_setup.setup(layout, look_elsewhere=False)

    assert order == ["adb", "scrcpy"]
    assert results["adb"].startswith("failed: no internet")
    assert results["scrcpy"] == "installed: scrcpy v5"


# --------------------------------------------------------------------------- the app's side


def test_the_window_finds_a_downloaded_chromium_and_quiets_its_keys_bar(monkeypatch, tmp_path):
    from app.server import cli

    monkeypatch.delenv("TGSELL_CHROMIUM_PATH", raising=False)
    root = Path(cli.__file__).resolve().parents[2]
    own = cli.chromium_env(str(root / "tools" / "browser" / "chrome.exe"))
    other = cli.chromium_env(r"C:\Program Files\Google\Chrome\Application\chrome.exe")

    assert own is not None and own["GOOGLE_API_KEY"] == "no"
    assert other is None, "an installed Chrome keeps its own keys"


def test_tools_emulator_defaults_to_false_for_lightweight_operation():
    from app.server.config import Settings

    settings = Settings()
    assert settings.tools_emulator is False


def test_chromium_elsewhere_detects_system_browser(monkeypatch, layout):
    _no_network(monkeypatch)
    from app.server import cli

    fake_chrome = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")
    monkeypatch.setattr(cli, "_find_chromium_candidates", lambda: [str(fake_chrome)])
    monkeypatch.setattr(Path, "is_file", lambda p: str(p) == str(fake_chrome))

    tool = next(t for t in tools_setup.TOOLS if t.key == "chromium")
    assert tools_setup._elsewhere(tool) is True
