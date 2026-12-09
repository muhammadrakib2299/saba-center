"""The Windows installer is built the same way on a PC as by GitHub Actions, and has an icon.

Until 2026-11-19 the only written way to an installer was the workflow
(``.github/workflows/windows-desktop.yml``). The owner asked for the desktop app's ``.exe`` on a
day the account's Actions could not run at all, so the steps were written a second time, for a
Windows PC (``scripts/build_installer.py``). Two copies of one list drift: this repository has
been bitten by that in its launchers. These tests read both and hold them together.

They drifted all the same. The script started its bundle before it wrapped it, and ran the
window's own tests; the workflow did neither, and it is the workflow that published 0.2.1. A tag,
the app and the installer were also free to name three versions (install review, installer A3
and A9, startup A4, download A3, A12 and A13). The workflow runs the script's start of the bundle
now, and the same tests, and publishes only a version the app says, from main, in a job of its
own (D242); the tests below hold it to that.

The installer also had no icon, so Windows drew Electron's own for the installed app, its
shortcut and its taskbar button. The icon is a committed file and the script that draws it
(``scripts/make_desktop_icon.py``); the two are held together here as well.

The files are read, as the launcher tests read theirs: neither PyInstaller nor electron-builder
runs on CI's Linux, and an installer is not something a unit test should make.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shlex
import shutil
import struct
import subprocess
import sys
import time
import uuid
import zlib
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
import yaml

from app.server import __version__

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "windows-desktop.yml"
PACKAGE = ROOT / "desktop" / "package.json"
LOCK = ROOT / "desktop" / "package-lock.json"
ICON = ROOT / "desktop" / "build" / "icon.ico"
SIDEBAR = ROOT / "desktop" / "build" / "installerSidebar.bmp"
HEADER = ROOT / "desktop" / "build" / "installerHeader.bmp"

#: electron-builder's namespace for the key an install is filed under, made of the appId
#: (``ELECTRON_BUILDER_NS_UUID`` in its ``NsisTarget.js``).
ELECTRON_BUILDER_NS_UUID = uuid.UUID("50e065bc-3134-11e6-9bab-38c9862bdaf3")
#: The key every Saba Center install so far is filed under: ``HKCU\Software\<it>``, where it
#: was installed, and ``...\CurrentVersion\Uninstall\<it>``, how it is removed.
INSTALL_KEY = "0c17b599-1635-5fd7-9f14-6663eae769ca"


def _script(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _step(name: str) -> str:
    """One step of the workflow, from its name to the first line that is not indented under it:
    the next step, the comment above that, or the next job."""
    text = WORKFLOW.read_text(encoding="utf-8")
    match = re.search(
        rf"^      - name: {re.escape(name)}\n(.*?)(?=^ {{0,6}}\S|\Z)", text, re.S | re.M
    )
    assert match, f"the workflow has no step called {name}"
    return match.group(1)


def _jobs() -> dict[str, Any]:
    """The workflow's jobs, as GitHub reads them."""
    loaded: dict[str, Any] = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    return dict(loaded["jobs"])


def _names(job: dict[str, Any]) -> list[str]:
    return [step.get("name") or step["uses"] for step in job["steps"]]


def _named(job: dict[str, Any], name: str) -> dict[str, Any]:
    found = [step for step in job["steps"] if step.get("name") == name]
    assert len(found) == 1, f"one step called {name}"
    return dict(found[0])


# ------------------------------------------------------------------------------- one list


def test_pyinstaller_is_told_the_same_on_a_pc_as_by_the_workflow() -> None:
    step = _step("Package local backend")
    folded = step.split("run: >", 1)[1]
    said = shlex.split(" ".join(line.strip() for line in folded.splitlines()))

    assert said[:3] == ["python", "-m", "PyInstaller"]
    assert tuple(said[3:]) == _script("build_installer").PYINSTALLER


def test_what_the_bundle_must_carry_is_named() -> None:
    """The three things the server reads from beside itself: its migrations, their settings,
    and the built interface. Left out, the installed app starts and has no database, or no
    pages -- which is what the script's own start of the bundle is there to catch."""
    told = _script("build_installer").PYINSTALLER
    carried = {told[i + 1] for i, word in enumerate(told) if word == "--add-data"}

    assert carried == {
        "alembic.ini;.",
        "app/server/migrations;app/server/migrations",
        "app/web/dist;app/web/dist",
    }
    for pair in carried:
        source = pair.split(";")[0]
        if source != "app/web/dist":  # built, not committed
            assert (ROOT / source).exists(), source
    assert told[-1] == "desktop_backend.py" and (ROOT / told[-1]).is_file()


def test_a_version_is_the_same_thing_in_both() -> None:
    """One rule, the script's: the workflow's first step asks the script, and keeps no rule of
    its own that could drift from it, as its PowerShell copy of the rule could."""
    rule = _script("build_installer").VERSION.pattern
    setting = _step("Set installer version")

    assert "scripts/build_installer.py --check-only" in setting
    assert rule not in setting and "-match" not in setting


def test_both_make_the_file_the_installer_is_named() -> None:
    """``Saba-Center-Setup-<version>.exe``: what electron-builder is told to call it, what the
    workflow uploads, and what the script looks for when it is done."""
    package = json.loads(PACKAGE.read_text(encoding="utf-8"))
    script = (ROOT / "scripts" / "build_installer.py").read_text(encoding="utf-8")

    assert package["build"]["win"]["artifactName"] == "Saba-Center-Setup-${version}.${ext}"
    assert package["build"]["directories"]["output"] == "../release"
    assert 'RELEASE / f"Saba-Center-Setup-{version}.exe"' in script
    assert "release/Saba-Center-Setup-${{ steps.version.outputs.version }}.exe" in _step(
        "Upload installer artifact"
    )


def test_the_guide_says_how() -> None:
    guide = (ROOT / "docs" / "DESKTOP_BUILD.md").read_text(encoding="utf-8")

    assert "python scripts/build_installer.py" in guide
    assert "--prove-only" in guide and "--prove-window" in guide
    # The installer's name before 2026-11-13. The guide went on promising it for a week.
    assert "TG-Sell-Setup" not in guide
    # And the first version's, in the steps a release follows (install review, installer A14).
    assert "Saba-Center-Setup-0.1.0" not in guide
    # A choice the installer never offered: it makes the desktop shortcut without asking.
    assert "optional desktop" not in guide
    # What the person meets first, before any page of the installer's.
    assert "Windows protected your PC" in guide
    # Why the installed app fetches none of start.bat's tools: Account Lab is not the reason for
    # the portable Chromium, which is start.bat's window (install review, second round).
    assert "the page they are for" not in guide
    assert "the portable Chromium is the window `start.bat` opens" in " ".join(guide.split())


# ------------------------------------------------------------------------ what the tag ships


def test_the_tag_build_starts_the_bundle_before_it_wraps_it() -> None:
    """The script started the bundle and asked it whether it was healthy; the workflow, which
    published 0.2.1, never did (install review, installer A3 and startup A4). It runs the
    script's own step now, on the folder PyInstaller has just made, before anything wraps it."""
    build = _jobs()["build"]
    names = _names(build)
    proving = "Start the bundle and ask whether it is healthy"

    assert _named(build, proving)["run"] == (
        "python scripts/build_installer.py --prove-only"
        ' --version "${{ steps.version.outputs.version }}"'
    )
    assert names.index("Package local backend") < names.index(proving)
    assert names.index(proving) < names.index("Build Windows installer")


def test_the_tag_build_holds_the_data_folder_s_lock_on_windows() -> None:
    """The lock is ``msvcrt``'s on Windows and ``flock`` elsewhere (D238), and the suite runs on
    Linux: the Windows branch had been tried only against a stand-in that enforces nothing
    (install review, second pass). The tag build runs that file on its Windows runner, with the
    pytest the build's requirements carry, before anything is bundled."""
    build = _jobs()["build"]
    names = _names(build)
    locking = "The data folder's lock, on Windows"

    assert _named(build, locking)["run"] == (
        "python -m pytest -p no:cacheprovider tests/test_a_stale_lock_never_blocks_a_start.py"
    )
    assert names.index("Install Python packaging dependencies") < names.index(locking)
    assert names.index(locking) < names.index("Package local backend")
    assert "-r requirements.txt" in (ROOT / "requirements-build.txt").read_text("utf-8")
    assert re.search(r"^pytest==", (ROOT / "requirements.txt").read_text("utf-8"), re.M)
    lock_tests = (ROOT / "tests" / "test_a_stale_lock_never_blocks_a_start.py").read_text("utf-8")
    assert "signal.SIGKILL" not in lock_tests, "a signal Windows does not have"


def test_the_tag_build_asks_windows_which_program_made_a_window() -> None:
    """``services/window`` passes over the installed app's window by the program Windows names
    for it, and takes a window it cannot name for ``start.bat``'s (D237). The suite on Linux
    has stand-ins for that lookup; the tag build's Windows runner runs it on windows of its
    own, before anything is bundled (install review, second round). Skipped anywhere else, so
    the file is not on Linux's list of what must run."""
    build = _jobs()["build"]
    names = _names(build)
    asking = "The app's window among the others, on Windows"
    windows_only = ROOT / "tests" / "test_a_window_s_program_on_windows.py"

    assert _named(build, asking)["run"] == (
        f"python -m pytest -p no:cacheprovider tests/{windows_only.name}"
    )
    assert names.index("Install Python packaging dependencies") < names.index(asking)
    assert names.index(asking) < names.index("Package local backend")
    source = windows_only.read_text("utf-8")
    assert 'pytestmark = pytest.mark.skipif(\n    sys.platform != "win32"' in source
    for asked in ("window._program_of(", "window._chromium_windows()", "window.find_app_window()"):
        assert asked in source, asked


def test_the_tag_build_runs_the_window_s_own_tests() -> None:
    """The same list in both builds, after ``npm ci`` (the fuses' test needs what it installs)
    and before the installer is made; and every test the window has is on it."""
    build = _jobs()["build"]
    names = _names(build)
    told = _script("build_installer").DESKTOP_TESTS
    testing = _named(build, "Test desktop launcher")

    assert testing["working-directory"] == "desktop"
    assert testing["run"].split() == ["node", "--test", *told]
    assert names.index("Install desktop wrapper dependencies") < names.index(
        "Test desktop launcher"
    )
    assert names.index("Test desktop launcher") < names.index("Build Windows installer")
    assert set(told) == {path.name for path in (ROOT / "desktop").glob("*.test.cjs")}
    script = (ROOT / "scripts" / "build_installer.py").read_text(encoding="utf-8")
    assert 'run([node, "--test", *DESKTOP_TESTS], cwd=DESKTOP)' in script


def test_the_release_gate_runs_the_window_s_tests_too() -> None:
    """Only the installer's builds ran them, and the workflow only for a tag: a change that
    broke the window was found at the next release, if then (install review, second pass). The
    gate a merge to main passes runs the same list, with nothing installed."""
    gate = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text("utf-8"))
    testing = _named(gate["jobs"]["desktop"], "The installed app's window")

    assert testing["working-directory"] == "desktop"
    assert testing["run"].split() == ["node", "--test", *_script("build_installer").DESKTOP_TESTS]
    assert "uses" not in testing and "npm" not in testing["run"]


def test_the_app_and_its_installer_say_one_version() -> None:
    """What the app tells /api/v1/health, Site Settings, the hub and the website's list of
    installations, and what the installer is named and tells Windows: one number, set in the
    three files together (``npm version`` writes the lock with ``package.json``)."""
    package = json.loads(PACKAGE.read_text(encoding="utf-8"))
    lock = json.loads(LOCK.read_text(encoding="utf-8"))

    assert package["version"] == __version__
    assert lock["version"] == lock["packages"][""]["version"] == __version__
    assert _script("build_installer").the_version() == __version__


def test_an_install_script_is_allowed_at_the_version_the_lock_installs() -> None:
    """npm from 11.19 runs a dependency's install script only when ``allowScripts`` names it at
    its version, and the pin is exact so that a new version asks to be looked at again
    (``bugs.md`` §8). The window's named electron@44.7.0 long after the lock moved on, an
    approval of nothing (install review, installer A9). The package's own postinstall runs
    Electron's ``install.js`` either way; the pin keeps npm 11 from warning at every install."""
    pins = json.loads(PACKAGE.read_text(encoding="utf-8")).get("allowScripts", {})
    installed = json.loads(LOCK.read_text(encoding="utf-8"))["packages"]

    for pin in pins:
        name, _, version = pin.rpartition("@")
        assert installed[f"node_modules/{name}"]["version"] == version, pin


def test_a_version_the_app_does_not_say_stops_the_build() -> None:
    """``--version`` named the installer for one build and left the app as it was: an installer
    called 0.2.2 would have put on a PC an app that said 0.2.1 (install review, installer A9)."""
    build_installer = _script("build_installer")

    with pytest.raises(build_installer.Stop) as stopped:
        build_installer.the_version("9.9.9")

    said = str(stopped.value)
    assert "9.9.9" in said and __version__ in said
    assert "app/server/__init__.py" in said and "desktop/package.json" in said
    assert "extraMetadata" not in (ROOT / "scripts" / "build_installer.py").read_text("utf-8")


def test_files_that_disagree_stop_the_build(tmp_path: Path, monkeypatch: Any) -> None:
    build_installer = _script("build_installer")
    server = tmp_path / "__init__.py"
    server.write_text('"""Saba Center — server package."""\n\n__version__ = "0.2.2"\n', "utf-8")
    package = tmp_path / "package.json"
    package.write_text(json.dumps({"version": "0.2.1"}), "utf-8")
    monkeypatch.setattr(build_installer, "SERVER", server)
    monkeypatch.setattr(build_installer, "PACKAGE", package)

    with pytest.raises(build_installer.Stop) as stopped:
        build_installer.the_version()

    assert "0.2.2" in str(stopped.value) and "0.2.1" in str(stopped.value)


def test_a_tag_publishes_only_the_version_the_app_says_from_main() -> None:
    """The tag build took its version from the tag and wrote it into ``desktop/package.json`` on
    the runner (``npm version``), and nothing read the app's (install review, download A12); and
    any tag published, on any commit (download A3). It checked both in PowerShell next, which
    nobody had run and a test held by two of its words (install review, second round). Its
    first step asks the build script now, with the tag for a tag build, before anything is
    built, and writes down what the script prints; the script's checks are run below, against
    a repository of their own."""
    build = _jobs()["build"]
    checkout = build["steps"][0]
    setting = _named(build, "Set installer version")
    workflow = WORKFLOW.read_text(encoding="utf-8")

    assert checkout["uses"].startswith("actions/checkout@")
    assert checkout["with"]["fetch-depth"] == 0  # main's history is there to ask
    assert setting["id"] == "version" and setting["shell"] == "pwsh"
    assert setting.get("if") is None, "for a tag and for a run started by hand"
    assert [line.strip() for line in setting["run"].splitlines()] == [
        'if ($env:GITHUB_REF_TYPE -eq "tag") {',
        "$version = python scripts/build_installer.py --check-only --tag $env:GITHUB_REF_NAME",
        "} else {",
        "$version = python scripts/build_installer.py --check-only",
        "}",
        "if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }",
        '"version=$version" >> $env:GITHUB_OUTPUT',
    ]
    assert "git merge-base" not in workflow and "The tag is on main" not in workflow
    assert "npm version" not in workflow
    assert _names(build).index("Set installer version") < _names(build).index(
        "Install web dependencies"
    )


def _without_git_s_own() -> dict[str, str]:
    """This environment without ``GIT_DIR`` and the like, which a hook that runs the suite sets
    and which would point every git below at this repository instead of the one it made."""
    return {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}


def _git_in(folder: Path, *asked: str) -> str:
    git = shutil.which("git")
    if git is None:
        pytest.skip("needs git")
    me = ["-c", "user.name=Saba Center", "-c", "user.email=build@example.invalid"]
    done = subprocess.run(
        [git, *me, "-c", "commit.gpgsign=false", *asked],
        cwd=folder,
        env=_without_git_s_own(),
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


def _a_checkout(
    folder: Path, *, app: str = "0.2.2", window: str = "0.2.2", where: str = "on main"
) -> tuple[Path, str]:
    """A repository as the tag build checks one out, with the build script and the two files
    that say a version, and its short ``HEAD``: a commit main has, main having moved on since
    (``on main``); one past main (``off main``); or no ``origin/main`` to ask (``no main``)."""
    (folder / "scripts").mkdir(parents=True)
    shutil.copy2(ROOT / "scripts" / "build_installer.py", folder / "scripts")
    (folder / "app" / "server").mkdir(parents=True)
    (folder / "app" / "server" / "__init__.py").write_text(f'__version__ = "{app}"\n', "utf-8")
    (folder / "desktop").mkdir()
    (folder / "desktop" / "package.json").write_text(json.dumps({"version": window}), "utf-8")
    _git_in(folder, "init", "-q")
    _git_in(folder, "add", "-A")
    _git_in(folder, "commit", "-q", "-m", "The merge that sets the version")
    merge = _git_in(folder, "rev-parse", "HEAD")
    _git_in(folder, "commit", "-q", "--allow-empty", "-m", "The next commit")
    later = _git_in(folder, "rev-parse", "HEAD")
    if where != "no main":
        _git_in(
            folder, "update-ref", "refs/remotes/origin/main", later if where == "on main" else merge
        )
    _git_in(folder, "checkout", "-q", "--detach", later if where == "off main" else merge)
    return folder, _git_in(folder, "rev-parse", "--short", "HEAD")


def _checked(folder: Path, *asked: str) -> subprocess.CompletedProcess[str]:
    """The workflow's first step, as it runs the script: from the checkout, with Python."""
    return subprocess.run(
        [sys.executable, "scripts/build_installer.py", "--check-only", *asked],
        cwd=folder,
        env=_without_git_s_own(),
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


@pytest.mark.parametrize("asked", [[], ["--tag", "v0.2.2"]], ids=["by-hand", "tag"])
def test_the_check_prints_the_version_and_nothing_else(tmp_path: Path, asked: list[str]) -> None:
    """What the workflow names the installer with: for a tag, one on a commit main has, main
    having moved on since."""
    folder, _ = _a_checkout(tmp_path)

    done = _checked(folder, *asked)

    assert done.returncode == 0, done.stderr
    assert done.stdout == "0.2.2\n"


def test_a_run_started_by_hand_with_files_that_differ_is_told_to_set_them(tmp_path: Path) -> None:
    """The workflow's message took the window's number for the build's and told a run started by
    hand to set the app to it, merge, and tag the merge: such a run releases nothing (install
    review, second round). Which of the two is right only the person knows."""
    folder, _ = _a_checkout(tmp_path, app="0.2.1", window="0.2.2")

    done = _checked(folder)

    assert done.returncode == 1 and done.stdout == ""
    assert "app/server/__init__.py says 0.2.1 and desktop/package.json 0.2.2" in done.stderr
    assert "Set both to the version being built" in done.stderr
    assert "tag" not in done.stderr


def test_a_run_started_by_hand_on_files_that_say_no_version_stops(tmp_path: Path) -> None:
    """Both files agreeing is not enough: a run started by hand asks for no version, and the
    first step once refused a version that broke the rule for every run (rev:release-workflow-2/3)."""
    folder, _ = _a_checkout(tmp_path, app="0.2", window="0.2")

    done = _checked(folder)

    assert done.returncode == 1 and done.stdout == ""
    assert "0.2 is not a version: write it as 1.2.3 in both files." in done.stderr


def _deleted(tag: str) -> str:
    """What every tag that may not publish is told: a run started again builds the same commit,
    and a tag cannot be pushed under a name that is there, on GitHub or on the PC it is pushed
    from."""
    return (
        "Delete it on the PC it was pushed from and on GitHub "
        f"(git tag -d {tag}, then git push --delete origin {tag})"
    )


@pytest.mark.parametrize(
    ("app", "window", "said"),
    [
        ("0.2.2", "0.2.2", "and app/server/__init__.py and desktop/package.json say 0.2.2"),
        ("0.2.2", "0.2.3", "and app/server/__init__.py says 0.2.2 and desktop/package.json 0.2.3"),
    ],
    ids=["files-agree", "files-differ"],
)
def test_a_tag_that_names_another_version_is_told_to_delete_it(
    tmp_path: Path, app: str, window: str, said: str
) -> None:
    folder, _ = _a_checkout(tmp_path, app=app, window=window)

    done = _checked(folder, "--tag", "v0.2.3")

    assert done.returncode == 1 and done.stdout == ""
    assert f"v0.2.3 names 0.2.3, {said}" in done.stderr
    assert _deleted("v0.2.3") in done.stderr
    assert (
        "merge that into main, and tag the merge once its deploy run has passed the release gate"
        in done.stderr
    )


def test_a_tag_that_is_no_version_is_told_to_delete_it(tmp_path: Path) -> None:
    """The workflow runs on any tag that begins with v."""
    folder, _ = _a_checkout(tmp_path)

    done = _checked(folder, "--tag", "vnext")

    assert done.returncode == 1 and done.stdout == ""
    assert "vnext does not name a version" in done.stderr and _deleted("vnext") in done.stderr


def test_a_tag_off_main_is_told_to_delete_it_and_merge_its_commit(tmp_path: Path) -> None:
    """``v0.2.0`` was on a commit main took eighty minutes later (install review, download A3).
    Its message said "Delete the tag" without how, and it is deleted in two places."""
    folder, commit = _a_checkout(tmp_path, where="off main")

    done = _checked(folder, "--tag", "v0.2.2")

    assert done.returncode == 1 and done.stdout == ""
    assert f"v0.2.2 is on {commit}, which is not on main." in done.stderr
    assert _deleted("v0.2.2") in done.stderr
    assert (
        f"merge {commit} into main, and tag the merge once its deploy run has passed" in done.stderr
    )


def test_a_tag_whose_place_cannot_be_asked_does_not_publish(tmp_path: Path) -> None:
    """A checkout without main's history, which the PowerShell took for a tag off main."""
    folder, _ = _a_checkout(tmp_path, where="no main")

    done = _checked(folder, "--tag", "v0.2.2")

    assert done.returncode == 1 and done.stdout == ""
    assert "Whether v0.2.2 is on main could not be asked: " in done.stderr
    assert "origin/main" in done.stderr and "fetch-depth: 0" in done.stderr


def test_what_builds_the_installer_cannot_write_to_the_repository() -> None:
    """The build runs npm's and pip's install code, electron's postinstall among it, and ran it
    with a token that could write to the repository, kept on disk by the checkout (install
    review, download A13). It reads only, and keeps no token; publishing is a job of its own
    that runs none of that code and takes only what the build uploaded."""
    workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    jobs = _jobs()
    build, publish = jobs["build"], jobs["publish"]

    assert workflow["permissions"] == {"contents": "read"}
    assert set(jobs) == {"build", "publish"}
    assert "permissions" not in build
    assert build["steps"][0]["with"]["persist-credentials"] is False
    assert not [step for step in build["steps"] if "gh release" in step.get("run", "")]

    assert publish["needs"] == "build"
    assert publish["if"] == "github.ref_type == 'tag'"
    # It may write, and read how the release gate ended on the tag's commit; nothing else.
    assert publish["permissions"] == {"contents": "write", "actions": "read"}
    assert [step.get("uses", "").split("@")[0] for step in publish["steps"]] == [
        "",
        "actions/download-artifact",
        "",
    ]
    for step in publish["steps"]:
        for installing in ("npm", "pip", "node "):
            assert installing not in step.get("run", "")
    # The action it runs is pinned to a commit, with the tag that was it beside it: a tag can be
    # moved, and an action can take the job's token as an input's default (install review,
    # second round).
    for step in publish["steps"]:
        if "uses" in step:
            assert re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", step["uses"]), step["uses"]
            pinned = re.escape(step["uses"])
            assert re.search(
                rf"uses: {pinned} # v\d+\.\d+\.\d+$", WORKFLOW.read_text("utf-8"), re.M
            )
    published = _named(publish, "Publish GitHub Release")["run"]
    assert "gh release create" in published and "--verify-tag" in published
    # The artifact the build uploaded, found by the version the build settled.
    assert build["outputs"]["version"] == "${{ steps.version.outputs.version }}"
    uploaded = _named(build, "Upload installer artifact")["with"]["name"]
    downloaded = publish["steps"][1]["with"]["name"]
    assert uploaded == "Saba-Center-Setup-${{ steps.version.outputs.version }}"
    assert downloaded == "Saba-Center-Setup-${{ needs.build.outputs.version }}"


def test_the_release_says_what_windows_will_say_of_it() -> None:
    """The installer is not signed (H-60), so Windows stops it first with *Windows protected
    your PC*, and only *Don't run* shows until *More info* is chosen. Nothing a person read said
    so (install review, installer A4); the release's notes do now, above GitHub's own."""
    step = _named(_jobs()["publish"], "Publish GitHub Release")
    notes = step["env"]["NOTES"]

    assert "Windows protected your PC" in notes
    assert "More info" in notes and "Run anyway" in notes
    assert "not signed" in notes
    assert '--notes "$NOTES" --generate-notes' in step["run"]


#: A stand-in for GitHub's CLI that writes down what it was told, a word a line, and answers a
#: ``run list`` with ``$RUNS``, as ``--jq`` would have made it: a run a line, its status and its
#: conclusion.
GH = """#!/usr/bin/env bash
printf '%s\\n' "$@" > "$STUB_DIR/gh"
if [ "$1 $2" = "run list" ]; then printf '%s' "$RUNS"; fi
"""


def _run_step(step: dict[str, Any], folder: Path, **env: str) -> subprocess.CompletedProcess[str]:
    """A step's script, run with bash as GitHub runs it, against the stand-in ``gh``."""
    bash = shutil.which("bash")
    if bash is None or "system32" in bash.lower():
        pytest.skip("needs a bash that runs shell scripts here")
    tools = folder / "tools"
    tools.mkdir(exist_ok=True)
    (tools / "gh").write_text(GH, encoding="utf-8", newline="\n")
    (tools / "gh").chmod(0o755)
    environment = {
        **os.environ,
        "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
        "STUB_DIR": folder.as_posix(),
        **env,
    }
    return subprocess.run(
        [bash, "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]],
        cwd=folder,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )


def test_a_tag_publishes_only_what_passed_the_release_gate() -> None:
    """On main was not enough: PR #130's merge was on main and failed its gate (``todo.md``),
    and a tag on it would have published (install review, second pass). The publish job reads
    how deploy.yml's run on the tag's commit ended, before it takes anything the build
    uploaded; the guide says to tag the merge once that run has passed."""
    publish = _jobs()["publish"]
    gate = _named(publish, "The release gate passed on this commit")
    guide = " ".join((ROOT / "docs" / "DESKTOP_BUILD.md").read_text(encoding="utf-8").split())

    assert publish["steps"][0].get("name") == gate["name"], "before anything is downloaded"
    assert gate["env"]["COMMIT"] == "${{ github.sha }}"
    assert gate["env"]["GH_TOKEN"] == "${{ github.token }}"
    assert 'gh run list --workflow deploy.yml --commit "$COMMIT"' in gate["run"]
    deploy = yaml.safe_load((ROOT / ".github" / "workflows" / "deploy.yml").read_text("utf-8"))
    assert deploy["jobs"]["checks"]["uses"] == "./.github/workflows/ci.yml"
    assert deploy["jobs"]["checks"]["with"] == {"release": True}
    assert "app/**" in deploy[True]["push"]["paths"], "a version set in the app runs the gate"
    # And so do the build script's messages for a tag (above).
    assert "once its deploy run has passed the release gate" in guide


@pytest.mark.parametrize(
    ("runs", "passes", "said"),
    [
        ("completed success\n", True, "passed"),
        ("completed failure\ncompleted success\n", True, "passed"),
        ("completed failure\n", False, "did not pass"),
        ("completed cancelled\n", False, "did not pass"),
        ("in_progress \n", False, "still running"),
        ("queued \ncompleted failure\n", False, "still running"),
        ("", False, "has not run"),
    ],
    ids=["passed", "passed-again", "failed", "cancelled", "running", "queued", "never"],
)
def test_the_gate_s_own_script_publishes_only_a_pass(
    tmp_path: Path, runs: str, passes: bool, said: str
) -> None:
    gate = _named(_jobs()["publish"], "The release gate passed on this commit")
    commit = "f446520" + "0" * 33

    done = _run_step(gate, tmp_path, COMMIT=commit, RUNS=runs)

    assert (done.returncode == 0) is passes, done.stdout + done.stderr
    assert said in done.stdout
    told = (tmp_path / "gh").read_text(encoding="utf-8").splitlines()
    assert told[:6] == ["run", "list", "--workflow", "deploy.yml", "--commit", commit]


@pytest.mark.parametrize(("version", "beta"), [("0.2.2", False), ("0.3.0-beta.1", True)])
def test_the_release_is_made_of_the_build_s_two_files_and_its_notes(
    tmp_path: Path, version: str, beta: bool
) -> None:
    """The publish step's own script, run as GitHub runs it, against a stand-in ``gh``: the
    tag, the installer and its manifest, the notes before GitHub's, a tag it may not make, and
    a pre-release only for a pre-release version (``scripts/release_manifest.py``)."""
    step = _named(_jobs()["publish"], "Publish GitHub Release")

    done = _run_step(step, tmp_path, TAG=f"v{version}", VERSION=version, NOTES=step["env"]["NOTES"])

    assert done.returncode == 0, done.stderr
    told = (tmp_path / "gh").read_text(encoding="utf-8").splitlines()
    installer = f"release/Saba-Center-Setup-{version}.exe"
    assert told[:5] == ["release", "create", f"v{version}", installer, f"{installer}.manifest.json"]
    assert told[told.index("--notes") + 1] == step["env"]["NOTES"]
    assert told[told.index("--title") + 1] == f"Saba Center {version}"
    assert "--generate-notes" in told and "--verify-tag" in told
    assert ("--prerelease" in told) is beta


# ------------------------------------------------------------------ the start of the bundle

#: A stand-in for the bundled server, on a PC that is not Windows: it answers /api/v1/health on
#: the address it is given, as the bundle does, with the version written into it; or it says
#: why it cannot start and ends, as a bundle missing a part does. Started without what the
#: window tells its server, it ends too: that start is start.bat's, not the one that ships. It
#: tells the test, in ``$STAND_IN_SAYS`` when that is set, what it was started with.
STAND_IN = """\
import http.server, json, os, sys

SAYS, FAILS = {says!r}, {fails!r}
if "STAND_IN_SAYS" in os.environ:
    with open(os.environ["STAND_IN_SAYS"], "w") as told:
        json.dump({{k: v for k, v in os.environ.items() if k.startswith("TGSELL_")}}, told)
if FAILS:
    print(FAILS, file=sys.stderr)
    sys.exit(3)
if os.environ.get("TGSELL_WINDOW_SHELL") != "electron":
    print("Started as start.bat starts the code, not as the window starts the bundle.")
    sys.exit(4)


class Health(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({{"status": "ok", "version": SAYS}}).encode()
        self.send_response(200 if self.path == "/api/v1/health" else 404)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


address = (os.environ["TGSELL_HOST"], int(os.environ["TGSELL_PORT"]))
http.server.HTTPServer(address, Health).serve_forever()
"""

needs_a_script_to_run_by_its_name = pytest.mark.skipif(
    sys.platform == "win32", reason="Windows does not run a script by its name alone"
)


def _a_bundle(folder: Path, *, says: str = "", fails: str = "") -> Path:
    """A folder with a ``tgsell-backend.exe`` that is the stand-in."""
    exe = folder / "tgsell-backend.exe"
    exe.write_text(f"#!{sys.executable}\n" + STAND_IN.format(says=says, fails=fails), "utf-8")
    exe.chmod(0o755)
    return folder


@needs_a_script_to_run_by_its_name
def test_a_bundle_that_answers_with_the_version_is_proved(tmp_path: Path, monkeypatch: Any) -> None:
    build_installer = _script("build_installer")
    monkeypatch.setattr(build_installer, "BUNDLE", _a_bundle(tmp_path, says="0.2.2"))

    assert build_installer.prove_it_starts("0.2.2") == "0.2.2"


@needs_a_script_to_run_by_its_name
def test_the_bundle_is_started_with_what_the_window_gives_its_server(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """``main.cjs`` tells the server it starts that the window is the installed app's
    (``TGSELL_WINDOW_SHELL``, D237), and the server then starts as only an installed copy does:
    uvicorn's console kept to the server, no access log, no console handler for the app's log.
    The bundle's start left that out, so it proved the server start.bat runs, and a fault in the
    installed app's own start passed it; one such fault, in ``ServerLinesOnly``, was found only
    by reading (c5d22d3d; install review, second round). Each name ``main.cjs`` gives is given
    here, with its value where ``main.cjs`` writes one out."""
    main = (ROOT / "desktop" / "main.cjs").read_text(encoding="utf-8")
    start = re.search(r"^function startBackend\(.*?^}$", main, re.S | re.M)
    assert start, "main.cjs starts the server in one function"
    given = dict(re.findall(r"^\s+(TGSELL_\w+): (.+),$", start.group(0), re.M))
    assert "TGSELL_WINDOW_SHELL" in given
    for name in [name for name in os.environ if name.startswith("TGSELL_")]:
        monkeypatch.delenv(name)
    told = tmp_path / "told.json"
    monkeypatch.setenv("STAND_IN_SAYS", str(told))
    build_installer = _script("build_installer")
    monkeypatch.setattr(build_installer, "BUNDLE", _a_bundle(tmp_path, says="0.2.2"))

    build_installer.prove_it_starts("0.2.2")

    started = json.loads(told.read_text(encoding="utf-8"))
    assert set(started) == set(given)
    for name, said in given.items():
        if said.startswith('"'):
            assert started[name] == json.loads(said), name


@needs_a_script_to_run_by_its_name
def test_a_bundle_that_says_another_version_stops_the_build(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """The health answer's version was printed and nothing else (install review, installer
    A9): a bundle built from other code went on to be wrapped."""
    build_installer = _script("build_installer")
    monkeypatch.setattr(build_installer, "BUNDLE", _a_bundle(tmp_path, says="0.2.1"))

    with pytest.raises(build_installer.Stop) as stopped:
        build_installer.prove_it_starts("0.2.2")

    assert "0.2.1" in str(stopped.value) and "0.2.2" in str(stopped.value)


@needs_a_script_to_run_by_its_name
def test_a_bundle_that_cannot_start_stops_the_build_with_what_it_said(
    tmp_path: Path, monkeypatch: Any
) -> None:
    build_installer = _script("build_installer")
    why = "ModuleNotFoundError: No module named 'app.server.migrations'"
    monkeypatch.setattr(build_installer, "BUNDLE", _a_bundle(tmp_path, fails=why))
    began = time.monotonic()

    with pytest.raises(build_installer.Stop) as stopped:
        build_installer.prove_it_starts("0.2.2")

    assert why in str(stopped.value)
    assert time.monotonic() - began < 30, "a bundle that has ended is not waited for"


def test_no_bundle_stops_the_build(tmp_path: Path, monkeypatch: Any) -> None:
    build_installer = _script("build_installer")
    monkeypatch.setattr(build_installer, "BUNDLE", tmp_path / "tgsell-backend")

    with pytest.raises(build_installer.Stop, match="is not there"):
        build_installer.prove_it_starts("0.2.2")


def test_prove_only_starts_the_bundle_and_builds_nothing(
    monkeypatch: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    """What the workflow runs between PyInstaller and electron-builder: the version checked
    first, then the bundle started, and nothing found, built or wrapped."""
    build_installer = _script("build_installer")
    proved: list[str] = []
    monkeypatch.setattr(
        build_installer, "sys", SimpleNamespace(platform="win32", stderr=sys.stderr)
    )
    monkeypatch.setattr(build_installer, "prove_it_starts", proved.append)
    for step in ("find_python", "find_npm", "build_interface", "bundle_server", "wrap"):
        monkeypatch.setattr(build_installer, step, lambda *_, **__: pytest.fail("built"))

    assert build_installer.main(["--prove-only", "--version", __version__]) == 0
    assert build_installer.main(["--prove-only"]) == 0
    assert proved == [__version__, __version__]

    assert build_installer.main(["--prove-only", "--version", "9.9.9"]) == 1
    assert proved == [__version__, __version__], "nothing is started for a version not the app's"
    assert "9.9.9" in capsys.readouterr().err


# ------------------------------------------------------------------- the packed app's start

#: A stand-in for the packed program, on a PC that is not Windows: as ``main.cjs`` does, it
#: writes down a port beside the data folder it reads from ``LOCALAPPDATA``, starts its server
#: with its console in the logs folder, and lives as long as that server does. Its server
#: answers its health with the version written into it, and ``/`` with the app's page or with
#: what a bundle without the interface says; or the window ends at once, its server's console
#: saying why. It tells the test, in ``$STAND_IN_SAYS``, where it was and what it started.
STAND_IN_WINDOW = """\
import json, os, socket, subprocess, sys
from pathlib import Path

SAYS, PAGE, ENDS = {says!r}, {page!r}, {ends!r}
SERVER = '''
import http.server, json, sys
port, says, page = int(sys.argv[1]), sys.argv[2], sys.argv[3] == "yes"
class Answers(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/api/v1/health":
            kind, body = "application/json", json.dumps({{"status": "ok", "version": says}})
        elif page:
            kind, body = "text/html", '<!doctype html><div id="root" class="h-full"></div>'
        else:
            kind, body = "application/json", '{{"note": "The frontend is not built yet."}}'
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.end_headers()
        self.wfile.write(body.encode())
    def log_message(self, *args):
        pass
print("Started server process", flush=True)
http.server.HTTPServer(("127.0.0.1", port), Answers).serve_forever()
'''

folder = Path(os.environ["LOCALAPPDATA"]) / "Saba Center"
logs = folder / "data" / "logs"
logs.mkdir(parents=True)
told = {{"local": os.environ["LOCALAPPDATA"]}}
if ENDS:
    (logs / "backend-console.log").write_text(ENDS + "\\n")
    Path(os.environ["STAND_IN_SAYS"]).write_text(json.dumps(told))
    sys.exit(2)
with socket.socket() as free:
    free.bind(("127.0.0.1", 0))
    port = free.getsockname()[1]
(folder / "desktop-port").write_text(str(port))
console = open(logs / "backend-console.log", "w")
server = subprocess.Popen(
    [sys.executable, "-c", SERVER, str(port), SAYS, PAGE], stdout=console, stderr=console
)
Path(os.environ["STAND_IN_SAYS"]).write_text(json.dumps({{**told, "port": port}}))
server.wait()
"""


def _a_window(
    folder: Path, monkeypatch: Any, *, says: str = "", page: str = "yes", ends: str = ""
) -> tuple[ModuleType, Path]:
    """The build script with ``release/win-unpacked/Saba Center.exe`` as the stand-in, and the
    file in which the stand-in tells the test what it did."""
    build_installer = _script("build_installer")
    program = folder / "release" / "win-unpacked" / "Saba Center.exe"
    program.parent.mkdir(parents=True)
    script = STAND_IN_WINDOW.format(says=says, page=page, ends=ends)
    program.write_text(f"#!{sys.executable}\n" + script, "utf-8")
    program.chmod(0o755)
    monkeypatch.setattr(build_installer, "WINDOW", program)
    told = folder / "told.json"
    monkeypatch.setenv("STAND_IN_SAYS", str(told))
    return build_installer, told


@needs_a_script_to_run_by_its_name
def test_a_packed_app_whose_server_answers_is_proved_and_ended(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """The program is started with a ``%LOCALAPPDATA%`` of its own, the port it wrote down is
    asked, and afterwards nothing it started answers and its folder is gone."""
    build_installer, told = _a_window(tmp_path, monkeypatch, says="0.2.2")

    assert build_installer.prove_the_window_starts("0.2.2") == "0.2.2"

    what = json.loads(told.read_text("utf-8"))
    assert what["local"] != os.environ.get("LOCALAPPDATA"), "never the PC's own"
    assert not Path(what["local"]).exists(), "its folder is removed"
    assert build_installer._the_version_it_says(what["port"]) is None, "its server is ended too"


@needs_a_script_to_run_by_its_name
def test_a_packed_app_whose_server_says_another_version_stops_the_build(
    tmp_path: Path, monkeypatch: Any
) -> None:
    build_installer, told = _a_window(tmp_path, monkeypatch, says="0.2.1")

    with pytest.raises(build_installer.Stop) as stopped:
        build_installer.prove_the_window_starts("0.2.2")

    assert "0.2.1" in str(stopped.value) and "0.2.2" in str(stopped.value)
    assert build_installer._the_version_it_says(json.loads(told.read_text())["port"]) is None


@needs_a_script_to_run_by_its_name
def test_a_packed_app_that_serves_no_page_stops_the_build(tmp_path: Path, monkeypatch: Any) -> None:
    """A bundle without the built interface answers its health and says in JSON, at ``/``, that
    the frontend is not built: an installer that opens on nothing."""
    build_installer, _ = _a_window(tmp_path, monkeypatch, says="0.2.2", page="no")

    with pytest.raises(build_installer.Stop, match="did not serve the app's page"):
        build_installer.prove_the_window_starts("0.2.2")


@needs_a_script_to_run_by_its_name
def test_a_packed_app_that_ends_stops_the_build_with_what_its_server_said(
    tmp_path: Path, monkeypatch: Any
) -> None:
    why = "error [schema.newer]: This PC's data was written by a newer Saba Center."
    build_installer, _ = _a_window(tmp_path, monkeypatch, ends=why)
    began = time.monotonic()

    with pytest.raises(build_installer.Stop) as stopped:
        build_installer.prove_the_window_starts("0.2.2")

    assert why in str(stopped.value)
    assert "it ended with code 2" in str(stopped.value)
    assert time.monotonic() - began < 30, "a window that has ended is not waited for"


@needs_a_script_to_run_by_its_name
def test_a_packed_app_that_never_answers_in_time_is_ended_and_stops_the_build(
    tmp_path: Path, monkeypatch: Any
) -> None:
    build_installer, told = _a_window(tmp_path, monkeypatch, says="0.2.2")
    monkeypatch.setattr(build_installer, "WINDOW_WITHIN_SECONDS", 0)

    with pytest.raises(build_installer.Stop, match="it was still running"):
        build_installer.prove_the_window_starts("0.2.2")

    if told.exists() and "port" in json.loads(told.read_text()):
        assert build_installer._the_version_it_says(json.loads(told.read_text())["port"]) is None


def test_no_packed_app_stops_the_build(tmp_path: Path, monkeypatch: Any) -> None:
    build_installer = _script("build_installer")
    monkeypatch.setattr(build_installer, "WINDOW", tmp_path / "Saba Center.exe")

    with pytest.raises(build_installer.Stop, match="is not there"):
        build_installer.prove_the_window_starts("0.2.2")


# ------------------------------------------------------------- the packed program's fuses

#: The fuses as an Electron of this generation ships them, in the wire's order.
SHIPPED_FUSES = "101100011"


def _a_packed_program(folder: Path, states: str = SHIPPED_FUSES, *, version: int = 1) -> Path:
    """A file laid out as Electron's program is around its fuse wire: the sentinel, the wire's
    version and length, and a byte a fuse."""
    build_installer = _script("build_installer")
    program = folder / "Saba Center.exe"
    wire = build_installer.FUSE_SENTINEL + bytes([version, len(states)]) + states.encode()
    program.write_bytes(b"MZ the program's own bytes " + wire + b" and more of them")
    return program


def _as_the_hook_flips_them() -> str:
    build_installer = _script("build_installer")
    states = list(SHIPPED_FUSES)
    for name, on in build_installer.FUSES.items():
        states[build_installer.FUSE_WIRE.index(name)] = "1" if on else "0"
    return "".join(states)


def test_the_fuses_read_back_are_the_ones_the_hook_flips() -> None:
    """``FUSES`` is what ``after-pack.cjs`` flips, option for option, and ``FUSE_WIRE`` the
    order its test lays the wire out in, and ``@electron/fuses``'s own where it is installed."""
    build_installer = _script("build_installer")
    hook = (ROOT / "desktop" / "scripts" / "after-pack.cjs").read_text(encoding="utf-8")
    flipped = {
        name: said == "true"
        for name, said in re.findall(r"\[FuseV1Options\.(\w+)\]: (true|false),", hook)
    }
    hook_test = (ROOT / "desktop" / "after-pack.test.cjs").read_text(encoding="utf-8")
    shipped = re.findall(r'^  \["(\w+)", "[01]"\],$', hook_test, re.M)

    assert flipped == build_installer.FUSES
    assert tuple(shipped) == build_installer.FUSE_WIRE
    assert "".join(re.findall(r'^  \["\w+", "([01])"\],$', hook_test, re.M)) == SHIPPED_FUSES
    config = ROOT / "desktop" / "node_modules" / "@electron" / "fuses" / "dist" / "config.d.ts"
    if config.is_file():
        options = re.search(r"enum FuseV1Options \{(.*?)\}", config.read_text("utf-8"), re.S)
        assert options
        order = re.findall(r"(\w+) = (\d+)", options.group(1))
        assert tuple(name for name, _ in sorted(order, key=lambda o: int(o[1]))) == (
            build_installer.FUSE_WIRE
        )


def test_a_program_with_the_hooks_fuses_is_proved(tmp_path: Path) -> None:
    build_installer = _script("build_installer")
    program = _a_packed_program(tmp_path, _as_the_hook_flips_them())

    build_installer.prove_the_fuses(program)

    found = build_installer.the_fuses_of(program)
    assert found["RunAsNode"] == "0" and found["OnlyLoadAppFromAsar"] == "1"
    # What the hook leaves alone is read as it is.
    assert found["EnableEmbeddedAsarIntegrityValidation"] == "0"
    assert found["WasmTrapHandlers"] == "1"


@pytest.mark.parametrize("name", list(_script("build_installer").FUSES))
def test_each_fuse_left_as_electron_ships_it_stops_the_build(tmp_path: Path, name: str) -> None:
    """A hook left out of ``package.json``, or an option it no longer names, shipped Electron's
    defaults: nothing read the program's fuses back (install review, second pass)."""
    build_installer = _script("build_installer")
    states = list(_as_the_hook_flips_them())
    index = build_installer.FUSE_WIRE.index(name)
    states[index] = SHIPPED_FUSES[index]
    program = _a_packed_program(tmp_path, "".join(states))

    with pytest.raises(build_installer.Stop) as stopped:
        build_installer.prove_the_fuses(program)

    said = "on" if SHIPPED_FUSES[index] == "1" else "off"
    assert f"{name} is {said}" in str(stopped.value)
    assert str(stopped.value).count(" is o") == 1, "only the one that is wrong is named"


def test_a_program_as_electron_ships_it_names_every_fuse(tmp_path: Path) -> None:
    build_installer = _script("build_installer")

    with pytest.raises(build_installer.Stop) as stopped:
        build_installer.prove_the_fuses(_a_packed_program(tmp_path))

    for name in build_installer.FUSES:
        assert name in str(stopped.value)


def test_a_program_without_a_fuse_wire_or_with_another_stops_the_build(tmp_path: Path) -> None:
    build_installer = _script("build_installer")
    bare = tmp_path / "bare"
    bare.mkdir()
    (bare / "Saba Center.exe").write_bytes(b"MZ nothing of Electron's")
    newer = tmp_path / "newer"
    newer.mkdir()

    with pytest.raises(build_installer.Stop, match="has no Electron fuse wire"):
        build_installer.prove_the_fuses(bare / "Saba Center.exe")
    with pytest.raises(build_installer.Stop, match="version 2"):
        build_installer.prove_the_fuses(_a_packed_program(newer, version=2))
    with pytest.raises(build_installer.Stop, match="is not there"):
        build_installer.prove_the_fuses(tmp_path / "Saba Center.exe")


def test_the_fuses_the_hook_flips_are_read_back_as_flipped(tmp_path: Path) -> None:
    """The hook itself, with the ``@electron/fuses`` npm ci installs, run on a wire as
    electron-builder hands it the program, and read back by the build script."""
    node = shutil.which("node")
    if node is None or not (ROOT / "desktop" / "node_modules" / "@electron" / "fuses").is_dir():
        pytest.skip("node and desktop/node_modules (npm ci in desktop/) run the hook")
    build_installer = _script("build_installer")
    program = _a_packed_program(tmp_path)
    context = {
        "appOutDir": str(tmp_path),
        "electronPlatformName": "win32",
        "packager": {"appInfo": {"productFilename": "Saba Center"}, "executableName": "x"},
    }
    flip = f"require('./scripts/after-pack.cjs')({json.dumps(context)}).catch((e) => {{ console.error(e); process.exit(1); }})"

    subprocess.run([node, "-e", flip], cwd=ROOT / "desktop", check=True, timeout=60)

    build_installer.prove_the_fuses(program)


def test_prove_window_starts_the_packed_app_and_builds_nothing(monkeypatch: Any) -> None:
    """What the workflow runs once electron-builder has made the installer: the packed
    program's fuses read back, then the program started."""
    build_installer = _script("build_installer")
    proved: list[Any] = []
    monkeypatch.setattr(
        build_installer, "sys", SimpleNamespace(platform="win32", stderr=sys.stderr)
    )
    monkeypatch.setattr(build_installer, "prove_the_fuses", lambda program: proved.append(program))
    monkeypatch.setattr(build_installer, "prove_the_window_starts", proved.append)
    monkeypatch.setattr(build_installer, "prove_it_starts", lambda *_: pytest.fail("bundle"))
    for step in ("find_python", "find_npm", "build_interface", "bundle_server", "wrap"):
        monkeypatch.setattr(build_installer, step, lambda *_, **__: pytest.fail("built"))

    assert build_installer.main(["--prove-window", "--version", __version__]) == 0
    assert proved == [build_installer.WINDOW, __version__]
    assert build_installer.main(["--prove-window", "--version", "9.9.9"]) == 1
    assert proved == [build_installer.WINDOW, __version__], "nothing for a version not the app's"


def test_a_pc_s_build_starts_the_packed_app_once_it_is_wrapped() -> None:
    """Both builds start what they ship, in the same order: the bundle before it is wrapped, the
    packed program after."""
    main = (ROOT / "scripts" / "build_installer.py").read_text(encoding="utf-8")
    steps = main[main.index("        build_interface(npm, keep_modules=args.keep_modules)") :]

    assert steps.index("prove_it_starts(built)") < steps.index("installer = wrap(")
    assert steps.index("installer = wrap(") < steps.index("prove_the_fuses(WINDOW)")
    assert steps.index("prove_the_fuses(WINDOW)") < steps.index("prove_the_window_starts(built)")
    assert steps.index("prove_the_window_starts(built)") < steps.index("except Stop as stop:")


def test_the_tag_build_starts_the_packed_app_before_it_ships() -> None:
    """The bundle's start did not reach what electron-builder adds: the program with its fuses
    flipped, the ``main.cjs`` it loads from ``app.asar``, where it finds its server, and the
    environment and port it gives it. Nobody had started a packed Saba Center, and the next tag
    publishes the first whose fuses are flipped (install review, startup A4)."""
    build = _jobs()["build"]
    names = _names(build)
    starting = "Start the packed app and ask its server"

    assert _named(build, starting)["run"] == (
        "python scripts/build_installer.py --prove-window"
        ' --version "${{ steps.version.outputs.version }}"'
    )
    assert names.index("Build Windows installer") < names.index(starting)
    assert names.index(starting) < names.index("Write build manifest")
    assert names.index(starting) < names.index("Upload installer artifact")
    build_installer = _script("build_installer")
    package = json.loads(PACKAGE.read_text(encoding="utf-8"))
    output = (ROOT / "desktop" / package["build"]["directories"]["output"]).resolve()
    assert output / "win-unpacked" / f"{package['build']['productName']}.exe" == (
        build_installer.WINDOW
    )


# ----------------------------------------------------------------------------- the window


def test_every_file_the_window_needs_is_packed() -> None:
    """electron-builder packs the files `desktop/package.json` names and no others. A module
    `main.cjs` asks for, or one of those asks for in turn, and the list leaves out is an
    installed app that stops at its first line with *Cannot find module*, on every PC but the
    one that built it."""
    package = json.loads(PACKAGE.read_text(encoding="utf-8"))
    its_own: set[str] = set()
    reading = [package["main"]]
    while reading:
        source = (ROOT / "desktop" / reading.pop()).read_text(encoding="utf-8")
        for name in re.findall(r'require\("\./([^"]+)"\)', source):
            assert (ROOT / "desktop" / name).is_file(), name
            if name not in its_own:
                its_own.add(name)
                reading.append(name)

    assert {
        "port.cjs",
        "stop.cjs",
        "quit.cjs",
        "startup.cjs",
        "launch.cjs",
        "guard.cjs",
        "zoom.cjs",
    } <= its_own
    packed = set(package["build"]["files"])
    assert package["main"] in packed
    assert its_own <= packed, its_own - packed


def test_every_module_the_window_packs_is_loaded_by_its_tests() -> None:
    """`node --check main.cjs` reads that file alone, not what it asks for: a module with a
    syntax error passes it, and the installed app stops at its first line. Each module packed
    beside it is loaded by one of the window's tests, which both builds run before anything is
    wrapped, and `main.test.cjs` loads `main.cjs` itself."""
    package = json.loads(PACKAGE.read_text(encoding="utf-8"))
    told = _script("build_installer").DESKTOP_TESTS
    loaded: set[str] = set()
    for name in told:
        source = (ROOT / "desktop" / name).read_text(encoding="utf-8")
        loaded |= set(re.findall(r'require(?:\.resolve)?\("\./([^"]+\.cjs)"\)', source))

    modules = {name for name in package["build"]["files"] if name.endswith(".cjs")}
    assert modules - loaded == set(), "packed, and loaded by no test"


def test_the_window_asks_for_the_same_port_at_every_start() -> None:
    """A new port at every start was a new address for the page at every start, and a browser
    keeps what a person chose -- the theme, the folded rail, each table's columns -- under the
    address: the installed app forgot all of it each time it was opened. `port.cjs` keeps the
    port, `port.test.cjs` holds it (run by both builds), and this holds that the window uses it
    and that the builds run those tests. `main.test.cjs` starts the window itself and holds that
    it opens at the port written down."""
    main = (ROOT / "desktop" / "main.cjs").read_text(encoding="utf-8")

    assert "port: () => choosePort(userDataDirectory(), HOST)," in main
    assert "listen(0" not in main, "a port asked for anew in main.cjs is the old fault"
    assert "port.test.cjs" in _script("build_installer").DESKTOP_TESTS
    assert "main.test.cjs" in _script("build_installer").DESKTOP_TESTS
    assert "port.test.cjs" in _named(_jobs()["build"], "Test desktop launcher")["run"]
    assert (ROOT / "desktop" / "port.test.cjs").is_file()


def _function(source: str, name: str) -> str:
    """One top-level function of a script, from its first line to its closing brace."""
    found = re.search(rf"^function {name}\(.*?^}}$", source, re.S | re.M)
    assert found, f"the script has one function {name}"
    return found.group(0)


def test_a_page_opens_only_what_it_is_meant_to() -> None:
    """Every page the window makes is given the same guards, as it is made: where it may go,
    by a link or by its server's redirect, and what it may open. Somebody else's site goes to
    the person's own browser, and only as http or https. No page holds another in a
    `<webview>`.

    A redirect was not guarded until 2026-11-25 (install review, startup A7): on a PC the server
    sent *API reference* to center.sabamobela.com, and an app window followed it there.

    The rules are `desktop/guard.cjs`'s, and `desktop/guard.test.cjs` runs them on addresses,
    those they must refuse among them (install review, second pass). This holds the wiring: that
    `main.cjs` asks them, with the app's own address, at every way a page has out."""
    main = (ROOT / "desktop" / "main.cjs").read_text(encoding="utf-8")

    imported = re.search(r"^const \{([^}]*)\} = require\(\"\./guard\.cjs\"\);$", main, re.M)
    assert imported, "the rules are guard.cjs's"
    assert {"isTheApps", "mayGoToTheBrowser", "whatAPageMayUse"} <= {
        name.strip() for name in imported.group(1).split(",")
    }
    assert "guard.test.cjs" in _script("build_installer").DESKTOP_TESTS
    ours = _function(main, "isOurs")
    assert ours.split("\n")[1] == "  return isTheApps(trustedOrigin, target);"
    assert main.count("isTheApps(") == 1, "asked in one place, with the app's address"
    guard = re.search(r'^app\.on\("web-contents-created".*?^}\);$', main, re.S | re.M)
    assert guard, "every page is guarded as it is made"
    assert "setWindowOpenHandler(whatAPageMayOpen)" in guard.group(0)
    navigate = re.search(r'contents\.on\("will-navigate".*?\n  \}\);', guard.group(0), re.S)
    assert navigate, "a link is guarded"
    assert navigate.group(0).split("\n")[1] == "    if (!isOurs(target)) event.preventDefault();"
    redirect = re.search(r'contents\.on\("will-redirect".*?\n  \}\);', guard.group(0), re.S)
    assert redirect, "a redirect is guarded as a link is"
    assert redirect.group(0).split("\n")[1:4] == [
        "    if (isOurs(target)) return;",
        "    event.preventDefault();",
        "    handToTheBrowser(target);",
    ]
    assert 'contents.on("will-attach-webview", (event) => event.preventDefault());' in (
        guard.group(0)
    )
    # One way out to the browser, for a window asked for and a redirect alike, and only for an
    # address the rule lets go.
    handed = _function(main, "handToTheBrowser")
    assert handed.split("\n")[1] == "  if (!mayGoToTheBrowser(url)) return;"
    assert handed.count("shell.openExternal(") == main.count("shell.openExternal(") == 1
    opened = _function(main, "whatAPageMayOpen")
    assert opened.split("\n")[1] == "  if (isOurs(url)) {"
    assert opened.rstrip("}\n ").endswith('handToTheBrowser(url);\n  return { action: "deny" };')
    # The windows the app makes itself keep the page away from Node, each of them.
    assert main.count("nodeIntegration: false") == main.count("sandbox: true") >= 3
    assert "nodeIntegration: true" not in main


def test_the_installed_window_has_no_menu_and_no_developer_tools() -> None:
    """Electron's own menu was behind Alt, with Reload on Ctrl+R and the developer tools on
    Ctrl+Shift+I, over the page that holds the signed-in session (install review, startup A7
    and installer A12). The app sets none, before its first window; and each window it makes
    has the developer tools only where it is run from its source, not installed."""
    main = (ROOT / "desktop" / "main.cjs").read_text(encoding="utf-8")

    ready = main.split("app.whenReady().then(", 1)[1]
    assert "Menu.setApplicationMenu(null);" in ready
    assert ready.index("Menu.setApplicationMenu(null);") < ready.index("showSplash();")
    assert main.count("devTools: !app.isPackaged") == main.count("sandbox: true") >= 3
    assert "openDevTools" not in main
    # devTools: false keeps the tools from being opened on a page; it does not stop a debugger
    # attaching from outside, by Chromium's remote-debugging switches, which no fuse covers. The
    # installed app takes those off its command line before Electron reads them: `guard.test.cjs`
    # runs the rule, and `main.test.cjs` holds that main.cjs does it before it asks to be ready
    # (install review, second pass).
    door = "closeTheDebuggersDoor(app.commandLine, { packaged: app.isPackaged });"
    assert main.count(door) == 1
    assert main.index(door) < main.index("app.whenReady()")


def test_the_program_is_packed_with_the_clients_programs_fuses() -> None:
    """The team's program was packed with Electron's fuses as Electron ships them: run as a
    plain Node by ELECTRON_RUN_AS_NODE, handed code by NODE_OPTIONS, attached to by --inspect,
    its cookies, the kept sign-in's among them, unencrypted (install review, installer A12 and
    startup A7). The clients' program flips them (H-61, D225). The team's does now, with the
    same code, which `desktop/after-pack.test.cjs` runs against a fuse wire."""
    package = json.loads(PACKAGE.read_text(encoding="utf-8"))
    clients = json.loads((ROOT / "client-desktop" / "package.json").read_text(encoding="utf-8"))
    ours = (ROOT / "desktop" / "scripts" / "after-pack.cjs").read_text(encoding="utf-8")
    theirs = (ROOT / "client-desktop" / "scripts" / "after-pack.cjs").read_text(encoding="utf-8")

    assert package["build"]["afterPack"] == "scripts/after-pack.cjs"
    code = 'const path = require("node:path");'
    assert ours[ours.index(code) :] == theirs[theirs.index(code) :]
    # It runs its own app.asar and nothing beside it (OnlyLoadAppFromAsar): it is packed in one.
    assert package["build"]["asar"] is True
    # A build hook, not a part of the program.
    assert not [name for name in package["build"]["files"] if name.startswith("scripts")]
    # The clients' program's @electron/fuses, in the lock npm ci installs from.
    pinned = clients["devDependencies"]["@electron/fuses"]
    assert package["devDependencies"]["@electron/fuses"] == pinned
    lock = json.loads((ROOT / "desktop" / "package-lock.json").read_text(encoding="utf-8"))
    assert lock["packages"][""]["devDependencies"]["@electron/fuses"] == pinned
    assert lock["packages"]["node_modules/@electron/fuses"]["version"] == pinned
    script = (ROOT / "scripts" / "build_installer.py").read_text(encoding="utf-8")
    assert '"after-pack.test.cjs"' in script
    assert (ROOT / "desktop" / "after-pack.test.cjs").is_file()


def test_a_page_may_write_to_the_clipboard_and_is_given_nothing_else() -> None:
    """Electron says yes to every permission a page asks for unless it is told otherwise (the
    camera, the microphone, the PC's location). The app's pages use one, the clipboard that
    every copy button writes to, and are given that alone, at the app's own address (install
    review, installer A12). Both ways a page learns it are answered by the one rule: the check
    most uses make first, and the request made when the check says no.

    The rule is `guard.whatAPageMayUse`, which `desktop/guard.test.cjs` runs on permissions and
    addresses; this holds that both handlers ask it, before the first page."""
    main = (ROOT / "desktop" / "main.cjs").read_text(encoding="utf-8")

    ready = main.split("app.whenReady().then(", 1)[1]
    first_page = ready.index("showSplash();")
    checked = ready.index("session.defaultSession.setPermissionCheckHandler(")
    asked = ready.index("session.defaultSession.setPermissionRequestHandler(")
    assert checked < first_page and asked < first_page, "before the first page"
    assert ready[checked:asked].count("whatAPageMayUse(trustedOrigin, permission, origin)") == 1
    assert (
        "answer(whatAPageMayUse(trustedOrigin, permission, details.requestingUrl))"
        in ready[asked:first_page]
    )
    assert main.count("whatAPageMayUse(") == 2, "asked by the two handlers alone"


def test_the_window_is_the_program_its_shortcuts_name() -> None:
    """The installer gives the Start-menu and desktop shortcuts the appId as their
    AppUserModelID, and Windows puts a running window under a taskbar pin by that ID. The
    window took none (install review, installer A8): Saba Center opened from a pin showed a
    second button beside it. It takes the appId now, on Windows, before anything else is
    started. electron-builder leaves ``build`` out of the package.json it packs, so the window
    names the appId itself, and this holds the two together."""
    package = json.loads(PACKAGE.read_text(encoding="utf-8"))
    main = (ROOT / "desktop" / "main.cjs").read_text(encoding="utf-8")

    said = (
        f'if (process.platform === "win32") app.setAppUserModelId("{package["build"]["appId"]}");'
    )
    assert main.count("app.setAppUserModelId(") == 1
    assert said in main
    assert main.index(said) < main.index("app.requestSingleInstanceLock()")


def test_the_next_installer_finds_the_copy_installed() -> None:
    """The appId keeps its old name (D116). The installer files an install under a key made of
    it, and the next one finds the copy it replaces by that key: a new appId alone would leave
    two Saba Centers in Installed apps, in two program folders. A changed appId needs
    ``nsis.guid`` set to the old key (``docs/DESKTOP_BUILD.md``)."""
    build = json.loads(PACKAGE.read_text(encoding="utf-8"))["build"]

    key = build["nsis"].get("guid") or str(uuid.uuid5(ELECTRON_BUILDER_NS_UUID, build["appId"]))

    assert key == INSTALL_KEY


# ------------------------------------------------------------------------------- the icon


def _pictures(data: bytes) -> dict[int, bytes]:
    """The pictures in an icon file, by their side in pixels."""
    reserved, kind, count = struct.unpack("<HHH", data[:6])
    assert (reserved, kind) == (0, 1), "not an icon file"
    out: dict[int, bytes] = {}
    for index in range(count):
        width, height, _, _, _, bits, size, offset = struct.unpack(
            "<BBBBHHII", data[6 + 16 * index : 22 + 16 * index]
        )
        assert width == height and bits == 32
        out[width or 256] = data[offset : offset + size]
    return out


def test_the_installed_app_has_saba_centers_icon() -> None:
    package = json.loads(PACKAGE.read_text(encoding="utf-8"))

    assert package["build"]["win"]["icon"] == "build/icon.ico"
    pictures = _pictures(ICON.read_bytes())
    # electron-builder refuses an icon with no picture of 256; the taskbar draws the small ones.
    assert {16, 32, 48, 256} <= set(pictures)
    assert pictures[256].startswith(b"\x89PNG")


def test_the_shortcuts_say_what_the_program_is() -> None:
    """The package's description is what the Start-menu and desktop shortcuts show when the
    pointer rests on them, and the comment on the app's entry in Programs and Features. It said
    *Windows desktop installer for Saba Center*, over a shortcut that opens the app (install
    review, installer A6). The installer's own file description is the same text, which reads
    as well there."""
    package = json.loads(PACKAGE.read_text(encoding="utf-8"))

    assert package["build"]["productName"] in package["description"]
    assert "installer" not in package["description"].lower()


def _pixels_of_a_png(data: bytes) -> bytes:
    """What a PNG holds once unpacked. Two zlibs pack the same pixels into different bytes --
    the one a Windows Python has is not the one CI's has -- so the pixels are compared."""
    packed, at = b"", 8
    while at < len(data):
        (length,) = struct.unpack(">I", data[at : at + 4])
        if data[at + 4 : at + 8] == b"IDAT":
            packed += data[at + 8 : at + 8 + length]
        at += 12 + length
    return zlib.decompress(packed)


def test_the_icon_is_the_one_the_script_draws() -> None:
    """A mark changed in the script and not drawn again is an installer with the old one."""
    kept = _pictures(ICON.read_bytes())
    drawn = _pictures(_script("make_desktop_icon").build())

    assert set(kept) == set(drawn)
    for size in kept:
        if size == 256:
            assert _pixels_of_a_png(kept[size]) == _pixels_of_a_png(drawn[size])
        else:
            assert kept[size] == drawn[size], size


def test_every_size_is_drawn_on_whole_pixels() -> None:
    icon = _script("make_desktop_icon")

    for size in icon.SIZES:
        padding, square, gap = icon.geometry(size)
        assert 2 * padding + 2 * square + gap == size
        rows = icon.picture(size)
        colours = {pixel for row in rows for pixel in row}
        assert colours == {icon.TILE, icon.RED, icon.INK}, size
        # Red at the top left and the bottom right, as the mark is on the website.
        assert rows[padding][padding] == icon.RED
        assert rows[size - padding - 1][size - padding - 1] == icon.RED
        assert rows[padding][size - padding - 1] == icon.INK


# ------------------------------------------------------------------ the installer's pictures


def _bitmap(data: bytes) -> tuple[int, int, int, int]:
    """A Windows bitmap file's width, height, bits a pixel and compression, from its headers."""
    kind, size, _, _, start = struct.unpack("<2sIHHI", data[:14])
    assert kind == b"BM", "not a bitmap file"
    assert size == len(data) and start == 54
    info, width, height, _, bits, compression = struct.unpack("<IiiHHI", data[14:34])
    assert info == 40
    return width, height, bits, compression


def test_the_installer_s_pages_have_saba_centers_pictures() -> None:
    """electron-builder found no picture of the app's for the installer's pages, and put NSIS's
    own there: a blue panel with a laptop beside *Completing Saba Center Setup*, and on the
    uninstaller's first and last pages (install review, installer A2, the owner's photo 1). The
    panel, and the corner picture of the pages between, are the mark's now, as NSIS shows
    them: a bitmap file of its sizes, 24 bits a pixel and uncompressed, with no opacity. One
    panel for both programs, as electron-builder would take it anyway, named for both."""
    nsis = json.loads(PACKAGE.read_text(encoding="utf-8"))["build"]["nsis"]

    assert nsis["installerSidebar"] == nsis["uninstallerSidebar"] == "build/installerSidebar.bmp"
    assert nsis["installerHeader"] == "build/installerHeader.bmp"
    assert _bitmap(SIDEBAR.read_bytes()) == (164, 314, 24, 0)
    assert _bitmap(HEADER.read_bytes()) == (150, 57, 24, 0)


def test_the_installer_s_pictures_are_the_ones_the_script_draws() -> None:
    """As the icon is: a mark changed in the script and not drawn again is an installer with
    the old one."""
    icon = _script("make_desktop_icon")

    assert SIDEBAR.read_bytes() == icon.as_bmp(icon.sidebar())
    assert HEADER.read_bytes() == icon.as_bmp(icon.header())


def test_the_installer_s_pictures_carry_the_mark() -> None:
    icon = _script("make_desktop_icon")

    for rows, ground in ((icon.sidebar(), icon.TILE), (icon.header(), icon.WHITE)):
        marked = [
            (x, y)
            for y, row in enumerate(rows)
            for x, pixel in enumerate(row)
            if pixel in (icon.RED, icon.INK)
        ]
        left, right = min(x for x, _ in marked), max(x for x, _ in marked)
        top, bottom = min(y for _, y in marked), max(y for _, y in marked)
        assert right - left == bottom - top, "the mark is square"
        # Red at the top left and the bottom right, as the mark is on the website.
        assert rows[top][left] == rows[bottom][right] == icon.RED
        assert rows[top][right] == rows[bottom][left] == icon.INK
        assert {pixel for row in rows for pixel in row} <= {ground, icon.RED, icon.INK, icon.LINE}


def test_a_bitmap_is_written_bottom_row_first_in_padded_rows() -> None:
    """What a reader of a bitmap file expects: a mistake here is a picture upside down, its
    red and blue swapped, or each row slid along by the padding of the one before."""
    icon = _script("make_desktop_icon")
    top, bottom = icon.RED, icon.INK

    data = icon.as_bmp([[top] * 3, [bottom] * 3])  # nine bytes a row, padded to twelve

    assert _bitmap(data) == (3, 2, 24, 0)
    assert data[54:] == (
        bytes(reversed(bottom)) * 3 + b"\0\0\0" + bytes(reversed(top)) * 3 + b"\0\0\0"
    )
