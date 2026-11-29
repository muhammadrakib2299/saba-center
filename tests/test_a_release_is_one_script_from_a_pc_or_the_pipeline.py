"""A release is one script, whoever runs it: the pipeline on a merge to main, or a person at a PC.

On 2026-11-18 GitHub Actions stopped starting jobs on the account, and `main` could reach
center.sabamobela.com only by hand -- which is how every deploy here had always gone, since no
workflow deployed this app at all. `deploy/release.sh` is now the deploy for both: the pipeline
(`.github/workflows/deploy.yml`) and a person run the same steps, in the same order.

What it promises, each tested here against a pretend `ssh` (its `SABA_SSH`) that writes down
every command and keeps what came on stdin, and a pretend `curl`:

* nothing on the server changes before the commit is known and, unless told otherwise, its
  checks have passed -- and a failed check leaves the server as it was;
* the database is copied before any file is sent, and the files are counted before they
  replace what is there;
* the app is started with that exact commit, and the release fails unless the container then
  runs it and the public address answers.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "deploy" / "release.sh"
CHECKER = REPO / "deploy" / "ci-on-server.sh"
DEPLOY_WORKFLOW = REPO / ".github" / "workflows" / "deploy.yml"

# The last argument is the remote command. Everything on stdin is kept, one file per call.
SSH = """#!/usr/bin/env bash
command="${*: -1}"
n=$(( $(cat "$STUB_DIR/count" 2>/dev/null || echo 0) + 1 ))
echo "$n" > "$STUB_DIR/count"
cat > "$STUB_DIR/stdin-$n"
printf '%s\\n' "$command" >> "$STUB_DIR/calls"
case "$command" in
  "true") exit 0 ;;
  *"docker inspect"*) printf 'PATH=/usr/bin\\nBUILD_COMMIT=%s\\n' "$STUB_RUNNING" ;;
  *"s/^DOMAIN=//p"*) echo example.test ;;
  *"bash -s -- /root/ci/"*) exit "${STUB_CHECKS:-0}" ;;
  *"deploy/deploy.sh"*) exit "${STUB_DEPLOY:-0}" ;;
esac
exit 0
"""

CURL = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$STUB_DIR/curl"
printf '%s' "${STUB_HTTP:-200}"
"""


def _bash() -> str:
    found = shutil.which("bash")
    if found is None or "system32" in found.lower():
        pytest.skip("needs a bash that runs shell scripts here")
    return found


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", "-C", REPO.as_posix(), *args], capture_output=True, text=True, check=True
    ).stdout.strip()


class Release:
    """A pretend server behind a pretend ssh, and the real release.sh pointed at it."""

    def __init__(self, root: Path) -> None:
        # release.sh ships a commit with `git archive`: a copy without history cannot say which.
        if shutil.which("git") is None or not (REPO / ".git").exists():
            pytest.skip("needs this repository's git checkout")
        self.dir = root
        self.tools = root / "tools"
        self.tools.mkdir()
        (self.tools / "ssh").write_text(SSH, encoding="utf-8", newline="\n")
        (self.tools / "curl").write_text(CURL, encoding="utf-8", newline="\n")
        for tool in self.tools.iterdir():
            tool.chmod(0o755)
        self.commit = _git("rev-parse", "HEAD")

    def run(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        environment = dict(os.environ)
        environment["PATH"] = f"{self.tools}{os.pathsep}{environment['PATH']}"
        environment["SABA_SSH"] = (self.tools / "ssh").as_posix()
        environment["STUB_DIR"] = self.dir.as_posix()
        environment["STUB_RUNNING"] = self.commit
        environment["SABA_RELEASE_WAIT"] = "0"
        environment.update(env)
        return subprocess.run(
            [_bash(), SCRIPT.as_posix(), "--any-ref", *args],
            env=environment,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )

    def calls(self) -> list[str]:
        log = self.dir / "calls"
        return log.read_text(encoding="utf-8").splitlines() if log.exists() else []

    def stdin_of(self, wanted: str) -> bytes:
        number = next(n for n, call in enumerate(self.calls(), start=1) if wanted in call)
        return (self.dir / f"stdin-{number}").read_bytes()

    def curled(self) -> list[str]:
        log = self.dir / "curl"
        return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def _index(calls: list[str], wanted: str) -> int:
    return next(position for position, call in enumerate(calls) if wanted in call)


@pytest.fixture
def release(tmp_path: Path) -> Release:
    return Release(tmp_path)


def test_the_database_is_copied_then_the_files_counted_then_that_commit_started(
    release: Release,
) -> None:
    done = release.run("--ref", "HEAD", "--no-checks")

    assert done.returncode == 0, done.stderr
    calls = release.calls()
    assert calls[0] == "true", "the server is reached before anything is sent"
    snapshot = _index(calls, "bash -s")
    assert b"saba-center-snapshots" in release.stdin_of("bash -s"), "the first script is the copy"
    shipped = _index(calls, "tar -xzf - -C /opt/saba-center.incoming")
    files = len(_git("ls-tree", "-r", "--name-only", "HEAD").splitlines())
    synced = _index(calls, f"bash -s -- {files}")
    started = _index(calls, f"deploy/deploy.sh {release.commit}")
    assert snapshot < shipped < synced < started
    assert release.stdin_of("tar -xzf -")[:2] == b"\x1f\x8b", "a gzip of the commit"
    assert b"--exclude=/deploy/.env" in release.stdin_of(f"bash -s -- {files}"), (
        "the server's own settings are never replaced or removed"
    )
    assert release.curled() == [
        "-sS -o /dev/null -w %{http_code} -m 25 https://center.example.test/api/v1/health"
    ]
    assert f"Released {release.commit}" in done.stdout


def test_checks_that_fail_leave_the_server_as_it_was(release: Release) -> None:
    done = release.run("--ref", "HEAD", STUB_CHECKS="1")

    assert done.returncode != 0
    assert "the checks did not pass" in done.stderr
    assert release.stdin_of("bash -s -- /root/ci/center-") == CHECKER.read_bytes(), (
        "the checker is this checkout's, sent on stdin"
    )
    changing = ("/opt/saba-center.incoming", "deploy/deploy.sh")
    calls = release.calls()
    assert not [call for call in calls if any(step in call for step in changing)]
    # The copy of the database is a script sent on stdin: only what was sent can show it.
    sent = [(release.dir / f"stdin-{n}").read_bytes() for n in range(1, len(calls) + 1)]
    assert not [body for body in sent if b"saba-center-snapshots" in body], "no copy was taken"


def test_a_build_that_fails_is_not_called_released(release: Release) -> None:
    done = release.run("--ref", "HEAD", "--no-checks", STUB_DEPLOY="1")

    assert done.returncode != 0
    assert release.curled() == []
    assert "Released" not in done.stdout


def test_a_container_on_another_commit_fails_the_release(release: Release) -> None:
    done = release.run(
        "--ref", "HEAD", "--no-checks", STUB_RUNNING="0123456789abcdef0123456789abcdef01234567"
    )

    assert done.returncode != 0
    assert f"not {release.commit}" in done.stderr


def test_an_address_that_does_not_answer_fails_the_release(release: Release) -> None:
    done = release.run("--ref", "HEAD", "--no-checks", STUB_HTTP="502")

    assert done.returncode != 0
    assert "answered 502" in done.stderr
    assert len(release.curled()) == 6, "asked again, a few times, before giving up"


def test_a_name_that_is_not_a_commit_is_refused_before_the_server_is_reached(
    release: Release,
) -> None:
    done = release.run("--ref", "no-such-commit-anywhere", "--no-checks")

    assert done.returncode != 0
    assert "is not a commit" in done.stderr
    assert release.calls() == []


def test_the_pipeline_deploys_through_this_script_after_the_release_gate() -> None:
    workflow = DEPLOY_WORKFLOW.read_text(encoding="utf-8")

    assert 'bash deploy/release.sh --ref "$GITHUB_SHA" --no-checks --any-ref' in workflow
    assert "uses: ./.github/workflows/ci.yml" in workflow
    assert "release: true" in workflow
    assert "needs: [checks]" in workflow
    assert "StrictHostKeyChecking=yes" in workflow, "the runner talks to the pinned server only"
