"""The gate that was missing when `.env` was committed.

`3de426f` put the live kookeey security pass into a tracked file, on a branch that is an
ancestor of both `main` and `dev`, and into the log of every push that followed. Nothing in
the repository noticed, because nothing was looking.

A scanner is only worth having if it fails on the thing it exists for and stays quiet on
everything else — a noisy one gets disabled, which is worse than none. Both halves are
tested here, and the first test is the real control: it runs against the commit that leaked.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCANNER = REPO / "scripts" / "scan_secrets.py"

sys.path.insert(0, str(REPO / "scripts"))
import scan_secrets  # noqa: E402


def _flags(line: str) -> bool:
    """Would the content rules flag this line?"""
    for _why, pattern in scan_secrets.FORBIDDEN_CONTENT:
        match = pattern.search(line)
        if not match:
            continue
        if (
            match.lastindex
            and match.lastindex >= 2
            and not scan_secrets._looks_like_a_value(match.group(2))
        ):
            continue
        return True
    return False


# --- the control -------------------------------------------------------------------


def _has_commit(rev: str) -> bool:
    return (
        subprocess.run(
            ["git", "cat-file", "-e", f"{rev}^{{commit}}"], cwd=REPO, capture_output=True
        ).returncode
        == 0
    )


@pytest.mark.skipif(not _has_commit("3de426f"), reason="history purged or shallow clone")
def test_it_catches_the_commit_that_actually_leaked():
    """`3de426f` committed .env. This is the whole reason the scanner exists."""
    result = subprocess.run(
        [sys.executable, str(SCANNER), "--rev", "3de426f"],
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 1, "the leaking commit must not pass"
    assert ".env" in result.stderr
    # The finding names the file, never the value.
    assert "KOOKEEY" not in result.stderr.upper().replace("TGSELL_KOOKEEY", "")


def test_the_current_tree_is_clean():
    """If this fails, a secret is tracked right now. Do not skip it."""
    result = subprocess.run(
        [sys.executable, str(SCANNER), "--tracked"], cwd=REPO, capture_output=True, text=True
    )
    assert result.returncode == 0, f"secret scan found something:\n{result.stderr}"


# --- paths that are never safe to track --------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        ".env",
        ".env.local",
        "data/vault/accounts/2385912118/2385912118.session",
        "data/app.db",
        "data/app.db-wal",
        "data/vault/accounts/x/credential.enc",
        "certs/server.pem",
        "id_rsa.key",
        "data/vault/anything.txt",
    ],
)
def test_forbidden_paths_are_caught(path):
    assert any(p.search(path) for _why, p in scan_secrets.FORBIDDEN_PATHS), path


@pytest.mark.parametrize(
    "path",
    [
        ".env.example",  # the documented template, deliberately tracked
        "app/server/config.py",
        "docs/kookeey/SECURITY.md",
        "tests/test_secret_scan.py",
        "app/web/src/App.tsx",
    ],
)
def test_ordinary_paths_are_not_caught(path):
    assert not any(p.search(path) for _why, p in scan_secrets.FORBIDDEN_PATHS), path


# --- content -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "line",
    [
        "TGSELL_KOOKEEY_MASTER_PASSWORD=s0meRealLookingValue",
        "API_TOKEN=ghp_abcdefghijklmnopqrstuvwxyz0123456789",
        "AWS_KEY = AKIAIOSFODNN7EXAMPLE",
        "-----BEGIN RSA PRIVATE KEY-----",
        'DB_SECRET="hunter2hunter2"',
    ],
)
def test_real_secrets_are_flagged(line):
    assert _flags(line), line


@pytest.mark.parametrize(
    "line",
    [
        # Documentation showing the shape of a variable.
        "TGSELL_KOOKEEY_MASTER_PASSWORD=<security-pass>",
        "KOOKEEY_DEVELOPER_TOKEN=<your-developer-token>",
        "# TGSELL_KOOKEEY_SECURITY_NAME=",
        "TGSELL_PASSPHRASE=",
        # Prose wrapping a variable *name* in markdown — two real false positives that this
        # scanner produced on its first run, against the audit report and SESSION.md.
        "the operator sets (`TGSELL_KOOKEEY_MASTER_PASSWORD=`) by hand",
        "| `.env` | Does not exist. `.env.example:8` has `# TGSELL_PASSPHRASE=` |",
        # A fixture announces itself in its name.
        'TEST_PASSPHRASE = "correct horse battery staple"',
        'FAKE_TOKEN = "abc123def456"',
        # Shell indirection, not a value.
        'export API_TOKEN="${CI_TOKEN}"',
    ],
)
def test_documentation_and_fixtures_are_not_flagged(line):
    assert not _flags(line), line


def test_a_value_must_be_long_enough_to_be_a_credential():
    assert not scan_secrets._looks_like_a_value("`)")
    assert not scan_secrets._looks_like_a_value("`")
    assert not scan_secrets._looks_like_a_value("abc")
    assert scan_secrets._looks_like_a_value("s0meRealLookingValue")


def test_the_content_exemption_stays_narrow():
    """This file is exempt because it quotes what is hunted. `tests/` as a whole must not be:
    a real credential pasted into a test is a real credential."""
    exempt = scan_secrets.CONTENT_EXEMPT
    assert exempt.search("tests/test_secret_scan.py")
    assert exempt.search("scripts/scan_secrets.py")
    assert not exempt.search("tests/conftest.py")
    assert not exempt.search("tests/test_p1_verification.py")
    assert not exempt.search("app/server/config.py")


def test_the_scanner_never_prints_a_matched_value(tmp_path):
    """A scanner that echoes the secret into CI output has moved it, not caught it."""
    source = (SCANNER).read_text(encoding="utf-8")
    # The reporting path formats "path[:line]: why" and nothing else.
    assert 'findings.append(f"{path}: {why}")' in source
    assert 'findings.append(f"{path}:{number}: {why}")' in source
    assert "match.group(0)" not in source
