"""Merge a pull request, but only after every check has actually passed.

`gh pr merge --auto` reads as though it does this. It does not. Auto-merge defers a merge until
the branch's **required** status checks pass -- and a private repository on a free plan cannot
have required status checks at all, because branch protection and rulesets are both behind
GitHub Pro. With nothing to wait for, `--auto` merges immediately.

That is not a hypothetical either. PR #17 was merged into `main` at a moment when
`server (py3.12)` and `server (py3.14)` were still `pending`, by a `--auto` that was meant to
hold it. It happened to pass; that was luck, not a gate.

So this is the gate, on the client, where this repository can actually have one:

    python scripts/merge_when_green.py            # the PR for the current branch
    python scripts/merge_when_green.py 18         # a PR by number
    python scripts/merge_when_green.py --dry-run  # report the verdict, merge nothing

**No check is not a pass.** A check still running, a workflow that never fired, a PR with no
checks at all -- each of those is a silence, and the failure above was a silence being read as
permission. Every one of them refuses.

**And a silence must not be manufactured.** The first real use of this script refused PR #18
saying *"no checks were reported"*, which was false: four checks had reported, all of them
failing. It had asked `gh` for a `conclusion` field that `gh pr checks` does not have, `gh`
exited non-zero complaining about the unknown field, and the caller read that as *no checks*.
A tooling error that impersonates a verdict is worse than a crash, so `gh` failing and a PR
genuinely having no checks are now two different things, and only the second is a silence.

Exit codes, because a caller should be able to tell these apart:

    0  merged, or nothing to do (already merged)
    1  refused -- something has not passed
    2  the pull request could not be found
    3  the checks failed without running at all (see `looks_like_nothing_ran`)
    4  `gh` itself failed -- a tooling problem, never a verdict

Standard library only, and `gh`, which is the one thing already needed to open the PR.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import re
import subprocess
import sys
import time
from datetime import datetime

#: Fields `gh pr checks --json` actually has. Asking for anything else makes `gh` exit non-zero
#: with "Unknown JSON field", which is how this script once reported four failing checks as none.
CHECK_FIELDS = "name,state,bucket,startedAt,completedAt,link"

#: How often to ask. GitHub's own UI polls at about this rate, and this repository's suite takes
#: fourteen minutes -- a tighter loop would only spend rate limit to learn the same thing.
POLL_SECONDS = 20

#: Long enough for the slowest job here (`server (py3.14)`, ~14 min) plus a queue, short enough
#: that a workflow which will never start does not hold a terminal all afternoon.
DEFAULT_TIMEOUT_MINUTES = 45

#: A pull request opened seconds ago genuinely has no checks yet -- GitHub has not registered the
#: workflows. That is *not yet*, not *never*, so it is waited out before it is treated as a
#: silence. Past this, a PR with no checks is a PR nothing is going to verify.
CHECKS_APPEAR_GRACE_SECONDS = 240

#: `gh pr checks` exits with this when a PR genuinely has no checks. Any *other* non-zero exit is
#: a tooling problem and must not be confused with it.
GH_NO_CHECKS_EXIT = 8

#: Fallback only. A job that never executed usually gives up in a couple of seconds, but not
#: always -- one `server (py3.14)` took 39 s to fail with zero steps, which this threshold called
#: an ordinary failure and sent the reader to a log that does not exist. Duration is a guess;
#: `job_step_counts` gets the fact, and this is what is left when the API cannot answer.
NOTHING_RAN_SECONDS = 60

#: `gh`'s own normalisation of a check's outcome, which is steadier than the raw state.
BUCKET_PASSED = {"pass", "skipping"}
BUCKET_PENDING = {"pending"}

#: Raw states, used when a bucket is missing. Anything not listed counts against the merge: the
#: safe default for something GitHub invents next year is *not green*, not *ignore it*.
STATE_PASSED = {"SUCCESS", "NEUTRAL", "SKIPPED"}
STATE_PENDING = {"PENDING", "QUEUED", "IN_PROGRESS", "WAITING", "REQUESTED", "EXPECTED"}


class GhError(RuntimeError):
    """`gh` failed. A tooling problem, and never to be reported as a check's verdict."""


class Gh:
    @staticmethod
    def run(args: list[str]) -> tuple[int, str, str]:
        proc = subprocess.run(
            ["gh", *args], capture_output=True, text=True, encoding="utf-8", errors="replace"
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()

    @classmethod
    def json(cls, args: list[str]) -> object:
        code, out, err = cls.run(args)
        if code != 0:
            raise GhError(err or out or f"gh exited {code}")
        try:
            return json.loads(out)
        except json.JSONDecodeError as exc:
            raise GhError(f"gh returned something that is not JSON: {out[:200]}") from exc

    @classmethod
    def checks(cls, number: int) -> list[dict] | None:
        """Every check on the PR, or ``None`` when it genuinely has none.

        ``None`` means *this PR has no checks*, which only `gh`'s exit 8 is allowed to say.
        Everything else raises, so a broken query can never masquerade as an empty one.
        """
        code, out, err = cls.run(["pr", "checks", str(number), "--json", CHECK_FIELDS])
        if code == GH_NO_CHECKS_EXIT or "no checks reported" in (err + out).lower():
            return None
        if code != 0:
            raise GhError(err or out or f"gh pr checks exited {code}")
        try:
            data = json.loads(out)
        except json.JSONDecodeError as exc:
            raise GhError(f"gh pr checks returned non-JSON: {out[:200]}") from exc
        if not isinstance(data, list):
            raise GhError(f"gh pr checks returned {type(data).__name__}, not a list")
        return data or None


def classify(checks: list[dict]) -> tuple[list[dict], list[dict], list[dict]]:
    """`(passed, pending, failed)` -- every check placed, none left implicit."""
    passed: list[dict] = []
    pending: list[dict] = []
    failed: list[dict] = []
    for check in checks:
        bucket = (check.get("bucket") or "").lower()
        state = (check.get("state") or "").upper()
        if bucket in BUCKET_PASSED or (not bucket and state in STATE_PASSED):
            passed.append(check)
        elif bucket in BUCKET_PENDING or (not bucket and (state in STATE_PENDING or not state)):
            pending.append(check)
        else:
            failed.append(check)
    return passed, pending, failed


def duration_seconds(check: dict) -> float | None:
    """How long the check took, or ``None`` when it did not say."""
    started, completed = check.get("startedAt"), check.get("completedAt")
    if not started or not completed:
        return None
    try:
        first = datetime.fromisoformat(str(started).replace("Z", "+00:00"))
        last = datetime.fromisoformat(str(completed).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (last - first).total_seconds()


def job_step_counts(checks: list[dict]) -> dict[str, int] | None:
    """How many steps each job actually executed, by job name, or ``None`` if it cannot be read.

    A job that ran no steps never started -- that is a fact, where a duration is a guess.
    `gh pr checks` does not carry it, but its `link` does: every check links to
    `.../actions/runs/<run id>/job/<job id>`, and the run's jobs endpoint reports each job's
    steps. One request per distinct run, so two for a repository like this one.
    """
    run_ids = {
        match.group(1)
        for check in checks
        if (match := re.search(r"/actions/runs/(\d+)", str(check.get("link") or "")))
    }
    if not run_ids:
        return None

    counts: dict[str, int] = {}
    for run_id in run_ids:
        try:
            data = Gh.json(["api", f"repos/{{owner}}/{{repo}}/actions/runs/{run_id}/jobs"])
        except GhError:
            return None  # partial evidence is not evidence
        if not isinstance(data, dict):
            return None
        for job in data.get("jobs", []):
            name = job.get("name")
            if name:
                counts[name] = len(job.get("steps") or [])
    return counts or None


def looks_like_nothing_ran(
    checks: list[dict], failed: list[dict], steps: dict[str, int] | None = None
) -> bool:
    """True when the failure is the infrastructure, not the code.

    Every check failing within a couple of seconds is not a test result. It is the shape of
    exhausted Actions minutes, a spending limit, or a runner that could not be provisioned --
    the jobs report `failure` with zero steps and there is no log to read. Telling somebody
    their tests broke, and sending them to a log that does not exist, wastes the hour they
    would otherwise spend on the actual cause.

    Every check, not merely most: one fast failure beside a job that ran for fourteen minutes
    is an ordinary failure, and `secrets` legitimately fails in eight seconds when it finds
    something.
    """
    if not failed or len(failed) != len(checks):
        return False

    # The fact first. A job reporting zero steps did not execute, whatever it took to say so.
    if steps:
        known = [steps.get(str(c.get("name"))) for c in failed]
        if all(count is not None for count in known):
            return all(count == 0 for count in known)

    # Only a guess, for when the API could not answer.
    durations = [duration_seconds(c) for c in failed]
    if any(d is None for d in durations):
        return False
    return all(d < NOTHING_RAN_SECONDS for d in durations)


def describe(check: dict) -> str:
    name = check.get("name") or "?"
    verdict = (check.get("state") or check.get("bucket") or "no state").lower()
    seconds = duration_seconds(check)
    took = f", {seconds:.0f}s" if seconds is not None else ""
    return f"{name} ({verdict}{took})"


def resolve_pr(explicit: str | None) -> tuple[int, dict] | None:
    args = ["pr", "view", "--json", "number,state,mergeable,mergeStateStatus,title,headRefName"]
    if explicit:
        args.insert(2, explicit)
    try:
        data = Gh.json(args)
    except GhError:
        return None
    if not isinstance(data, dict) or "number" not in data:
        return None
    return int(data["number"]), data


def _speak_utf8() -> None:
    """Make the console able to hear what this script says.

    A Windows console defaults to cp1252, and the things printed here are not this script's
    words -- they are GitHub's. PR #17 is titled *"dev -> main: ..."* with a real arrow in it,
    and printing that on cp1252 raises `UnicodeEncodeError`: not a mangled character, a
    **traceback**, before a single check has been read.

    `app/server/cli.py::_speak_utf8` exists for exactly this, and for exactly this reason --
    `verify` once died on a `\\u2192` after it had already committed its verdict to the
    database. The lesson travels; the import does not, because this file stays standard
    library only.
    """
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(Exception):  # a redirected or exotic stream may not support it
            stream.reconfigure(encoding="utf-8", errors="replace")


def _report_failure(checks: list[dict], failed: list[dict]) -> int:
    # Only asked for when everything failed, which is the only shape that could be infrastructure
    # -- no point spending two API calls on an ordinary red build.
    steps = job_step_counts(checks) if len(failed) == len(checks) else None
    if looks_like_nothing_ran(checks, failed, steps):
        # Say which evidence was used. "Failed within seconds" is untrue of the 39 s job
        # that prompted reading step counts at all, and a diagnosis nobody can check is
        # not a diagnosis.
        why = (
            "not one of them executed a single step"
            if steps
            else "every one gave up in under a minute"
        )
        print(f"\nAll {len(failed)} checks failed and {why}, so none of them ran.")
        for check in failed:
            print(f"  ! {describe(check)}")
        print(
            "\n  This is the infrastructure, not the code -- there will be no log to read.\n"
            "  Usually exhausted Actions minutes, a spending limit, or a runner that could\n"
            "  not be provisioned. Check billing before touching the branch.\n"
            "  Nothing was merged."
        )
        return 3

    print(f"\nRefusing to merge: {len(failed)} check(s) failed.")
    for check in failed:
        print(f"  x {describe(check)}")
        if check.get("link"):
            print(f"      {check['link']}")
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pr", nargs="?", help="PR number; default is the current branch's PR")
    parser.add_argument("--dry-run", action="store_true", help="report the verdict, merge nothing")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT_MINUTES, metavar="MINUTES")
    parser.add_argument(
        "--merge-method",
        default="merge",
        choices=("merge", "squash", "rebase"),
        help="default 'merge', which is what every PR in this repository has used",
    )
    args = parser.parse_args(argv)

    _speak_utf8()

    resolved = resolve_pr(args.pr)
    if resolved is None:
        print("Could not find that pull request. Is `gh` signed in, and does the PR exist?")
        return 2
    number, pr = resolved

    print(f"PR #{number}: {pr.get('title', '')}")
    print(f"  {pr.get('headRefName', '?')} -> base, state {pr.get('state')}")

    if pr.get("state") != "OPEN":
        print(f"\nNothing to do: this PR is {str(pr.get('state')).lower()}.")
        return 0 if pr.get("state") == "MERGED" else 1

    started = time.monotonic()
    deadline = started + args.timeout * 60

    while True:
        try:
            checks = Gh.checks(number)
        except GhError as exc:
            # Never a verdict. This is the class of bug that reported four failing checks as
            # none, so it stops loudly rather than deciding anything.
            print(f"\n`gh` failed, so nothing is known about the checks:\n  {exc}")
            print("Nothing was merged.")
            return 4

        if checks is None:
            waited = time.monotonic() - started
            if waited < CHECKS_APPEAR_GRACE_SECONDS:
                left = int(CHECKS_APPEAR_GRACE_SECONDS - waited)
                print(f"  no checks registered yet - waiting up to {left}s more for them")
                time.sleep(min(POLL_SECONDS, left + 1))
                continue
            print(
                f"\nRefusing to merge: no checks appeared in "
                f"{CHECKS_APPEAR_GRACE_SECONDS // 60} minutes.\n"
                "  A PR with no checks is not a PR that passed. If CI genuinely does not run\n"
                "  for this branch, merge it by hand and say so."
            )
            return 1

        passed, pending, failed = classify(checks)

        if failed:
            return _report_failure(checks, failed)

        if not pending:
            if not passed:
                print("\nRefusing to merge: every check reported, and none of them passed.")
                return 1
            print(f"\nAll {len(passed)} checks passed:")
            for check in passed:
                print(f"  + {describe(check)}")
            break

        left = int(deadline - time.monotonic())
        if left <= 0:
            print(f"\nGave up after {args.timeout} min with {len(pending)} check(s) pending:")
            for check in pending:
                print(f"  . {describe(check)}")
            print("Nothing was merged.")
            return 1

        names = ", ".join(sorted(c.get("name", "?") for c in pending))
        print(f"  {len(passed)} passed, {len(pending)} pending ({names}) - {left // 60}m left")
        time.sleep(POLL_SECONDS)

    if args.dry_run:
        print(f"\n--dry-run: PR #{number} would be merged now.")
        return 0

    # Re-read rather than trusting the view from before the wait: fourteen minutes is long
    # enough for someone else to have pushed, closed it, or introduced a conflict.
    try:
        fresh = Gh.json(["pr", "view", str(number), "--json", "state,mergeable"])
    except GhError as exc:
        print(f"\nCould not re-check the PR before merging:\n  {exc}\nNothing was merged.")
        return 4
    if not isinstance(fresh, dict) or fresh.get("state") != "OPEN":
        print(f"\nPR #{number} is no longer open. Nothing was merged.")
        return 1
    if fresh.get("mergeable") == "CONFLICTING":
        print(f"\nPR #{number} has conflicts now. Nothing was merged.")
        return 1

    code, out, err = Gh.run(["pr", "merge", str(number), f"--{args.merge_method}"])
    if code != 0:
        print(f"\nThe merge itself failed:\n{err or out}")
        return 1

    print(f"\nMerged PR #{number}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
