"""A desktop build writes a manifest beside its installer, which the website imports (DA-02).

The website's Desktop apps page imports the newest build (its ``TODO.md`` DA-03, DA-04): it
reads this manifest, fetches the installer it names and refuses one whose SHA-256 differs. So the
manifest must say exactly what was built, in a shape the website expects, and both ways of
building -- the tag workflow and ``scripts/build_installer.py`` on a PC -- must write it.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github" / "workflows" / "windows-desktop.yml"


def _script(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


manifest_script = _script("release_manifest")


def _installer(tmp_path: Path, version: str = "0.2.0") -> Path:
    path = tmp_path / f"Saba-Center-Setup-{version}.exe"
    path.write_bytes(b"MZ" + b"\0" * 1000)
    return path


def test_the_manifest_says_what_was_built(tmp_path: Path) -> None:
    installer = _installer(tmp_path)
    when = datetime(2026, 11, 24, 9, 30, 15, 123, tzinfo=UTC)

    body = manifest_script.manifest(installer, version="0.2.0", commit="abc123", built_at=when)

    assert body == {
        "schema": "saba-desktop-build/1",
        "application": "saba_center_desktop",
        "version": "0.2.0",
        "platform": "windows",
        "architecture": "x64",
        "channel": "stable",
        "file_name": "Saba-Center-Setup-0.2.0.exe",
        "size_bytes": 1002,
        "sha256": hashlib.sha256(installer.read_bytes()).hexdigest(),
        "commit": "abc123",
        "built_at": "2026-11-24T09:30:15Z",
    }


@pytest.mark.parametrize(
    ("version", "channel"),
    [
        ("1.0.0", "stable"),
        ("1.0.0+build.5", "stable"),
        ("1.0.0-beta", "beta"),
        ("1.0.0-beta.2", "beta"),
        ("1.0.0-rc1", "beta"),
    ],
)
def test_a_pre_release_is_never_stable(version: str, channel: str) -> None:
    assert manifest_script.channel_of(version) == channel


@pytest.mark.parametrize("version", ["v1.0.0", "1.0", "1.0.0 ", "latest", ""])
def test_a_version_that_is_not_one_is_refused(tmp_path: Path, version: str) -> None:
    with pytest.raises(ValueError, match="is not a version"):
        manifest_script.manifest(_installer(tmp_path), version=version)


def test_an_installer_that_is_not_there_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="is not a file"):
        manifest_script.manifest(tmp_path / "missing.exe", version="1.0.0")


def test_it_is_written_beside_the_installer(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    installer = _installer(tmp_path, "0.3.0-beta.1")

    assert manifest_script.main([str(installer), "--version", "0.3.0-beta.1"]) == 0

    target = tmp_path / "Saba-Center-Setup-0.3.0-beta.1.exe.manifest.json"
    written = json.loads(target.read_text(encoding="utf-8"))
    assert written["channel"] == "beta"
    assert written["commit"] is None
    assert json.loads(capsys.readouterr().out) == written


def test_the_command_says_why_it_refuses(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert manifest_script.main([str(_installer(tmp_path)), "--version", "two"]) == 1
    assert "two is not a version" in capsys.readouterr().err


def test_its_rule_for_a_version_is_the_build_s() -> None:
    """The build script's, which the workflow's first step runs: the workflow keeps no copy of
    the rule of its own (install review, second round)."""
    build_installer = _script("build_installer")
    assert manifest_script.VERSION.pattern == build_installer.VERSION.pattern
    assert "scripts/build_installer.py --check-only" in WORKFLOW.read_text(encoding="utf-8")


def test_the_tag_build_writes_and_publishes_it() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "python scripts/release_manifest.py" in text
    # Kept with the artifact and uploaded to the release beside the installer.
    assert text.count(".exe.manifest.json") >= 1
    assert re.search(r'gh release create .*"\$installer\.manifest\.json"', text)
    # A pre-release tag is a GitHub pre-release, so GitHub's "latest" never names one.
    assert "--prerelease" in text


def test_a_build_on_a_pc_writes_it_too() -> None:
    text = (ROOT / "scripts" / "build_installer.py").read_text(encoding="utf-8")
    assert "release_manifest.py" in text
    assert ".write(installer, version=built" in text
