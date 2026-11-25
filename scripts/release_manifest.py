"""The build manifest: what the website's Desktop apps page reads to import a build (DA-02).

    python scripts/release_manifest.py release/Saba-Center-Setup-0.2.0.exe --version 0.2.0

writes ``release/Saba-Center-Setup-0.2.0.exe.manifest.json`` beside the installer and prints
it. The tag build (``.github/workflows/windows-desktop.yml``) uploads both files to the GitHub
Release; ``scripts/build_installer.py`` writes the same file for a build made on a PC.

Why a file of our own rather than GitHub's API: the website reads one small JSON whose shape we
own, and checks the installer it fetches against the SHA-256 written here before it keeps it
(website ``TODO.md`` DA-03, ``DOCS/releases/2026-11-23-desktop-apps-publish-and-card-ui-design.md``).
The manifest is signed by nobody: it says what was built, it does not vouch for it. What vouches
is the person who publishes, with their authenticator code, on the website.

The channel comes from the version (DA-05, 2026-11-24): a plain ``1.2.3`` is ``stable``; any
pre-release (``1.2.3-beta.1``, ``1.2.3-rc1``) is ``beta``, so nothing a tag marks as unfinished
ever lands on ``stable`` by default. The person publishing can still change it on the page.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

#: The shape of this file. A reader refuses any other.
SCHEMA = "saba-desktop-build/1"

#: The website's key for Saba Center (its ``catalog.CENTER_APP``). Compared exactly there.
APPLICATION = "saba_center_desktop"

#: The build's rule for a version, word for word (``build_installer.VERSION``), which the
#: workflow's first step checks a version with.
VERSION = re.compile(r"^\d+\.\d+\.\d+([-.+][0-9A-Za-z.-]+)?$")

#: A version with a pre-release part: ``-`` after the three numbers (SemVer 2.0.0 §9).
PRE_RELEASE = re.compile(r"^\d+\.\d+\.\d+-")

SUFFIX = ".manifest.json"


def channel_of(version: str) -> str:
    """``beta`` for a pre-release, ``stable`` otherwise. Build metadata (``+abc``) is neither."""
    return "beta" if PRE_RELEASE.match(version) else "stable"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def manifest(
    installer: Path,
    *,
    version: str,
    commit: str | None = None,
    built_at: datetime | None = None,
) -> dict[str, object]:
    """What is written beside ``installer``. Raises ``ValueError`` for a version that is not one."""
    if not VERSION.match(version):
        raise ValueError(f"{version} is not a version: write it as 1.2.3.")
    if not installer.is_file():
        raise ValueError(f"{installer} is not a file.")
    when = (built_at or datetime.now(UTC)).astimezone(UTC).replace(microsecond=0)
    return {
        "schema": SCHEMA,
        "application": APPLICATION,
        "version": version,
        "platform": "windows",
        "architecture": "x64",
        "channel": channel_of(version),
        "file_name": installer.name,
        "size_bytes": installer.stat().st_size,
        "sha256": sha256(installer),
        "commit": commit,
        "built_at": when.isoformat().replace("+00:00", "Z"),
    }


def write(installer: Path, *, version: str, commit: str | None = None) -> Path:
    """Write the manifest beside ``installer`` and answer its path."""
    target = installer.with_name(installer.name + SUFFIX)
    body = manifest(installer, version=version, commit=commit)
    target.write_text(json.dumps(body, indent=2) + "\n", encoding="utf-8")
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write a desktop build's manifest.")
    parser.add_argument("installer", type=Path)
    parser.add_argument("--version", required=True)
    parser.add_argument("--commit", help="the commit the build is of")
    args = parser.parse_args(argv)
    try:
        target = write(args.installer, version=args.version, commit=args.commit)
    except ValueError as problem:
        print(f"[!] {problem}", file=sys.stderr)
        return 1
    print(target.read_text(encoding="utf-8"), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
