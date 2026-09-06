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
    python scripts/merge_when_green.py 17         # a PR by number
    python scripts/merge_when_green.py --dry-run  # report the verdict, merge nothing

**No check is not a pass.** A run that has not been created yet, a workflow that never fired, a
PR with no checks at all -- each of those is a silence, and the whole failure above was a
silence being read as permission. Every one of them refuses.

Standard library only, and `gh`, which is the one thing already needed to open the PR.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import subprocess
import sys
import time


def _speak_utf8() -> None:
    """Make the console able to hear what this script says.

    A Windows console defaults to cp1252, and the things printed here are not this script's
    words -- they are GitHub's. PR #17 is titled *"dev -> main: ..."* with a real arrow in it,
    and printing that on cp1252 raises `UnicodeEncodeError`: not a mangled character, a
    **traceback**, before a single check has been read.

    `app/server/cli.py::_speak_utf8` exists for exactly this, and for exactly this reason --
    `verify` once died on a `→` after it had already committed its verdict to the
    database. The lesson travels; the import does not, because this file stays standard
    library only. `errors="replace"` keeps a stubborn terminal to a `?` rather than a stack
    trace.
    """
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(Exception):  # a redirected or exotic stream may not support it
            stream.reconfigure(encoding="utf-8", errors="replace")


#: How often to ask. GitHub's own UI polls at about this rate, and this repository's suite takes
#: fourteen minutes -- a tighter loop would only spend rate limit to learn the same thing.
POLL_SECONDS = 20

#: Long enough for the slowest job here (`server (py3.14)`, ~14 min) plus a queue, short enough
#: that a workflow which will never start does not hold a terminal all afternoon.
DEFAULT_TIMEOUT_MINUTES = 45

#: What `gh pr checks --json` reports. Anything not in PASSED or PENDING is a failure, listed
#: rather than guessed at, so a new state GitHub invents is treated as bad news and not ignored.
PASSED = {"SUCCESS", "NEUTRAL", "SKIPPED"}
PENDING = {"PENDING", "QUEUED", "IN_PROGRESS", "WAITING", "REQUESTED", "EXPECTED"}


class Gh:
    """`gh` with the errors turned into something a caller can act on."""

    @staticmethod
    def run(args: list[str]) -> tuple[int, str, str]:
        proc = subprocess.run(
            ["gh", *args], capture_output=True, text=True, encoding="utf-8", errors="replace"
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()

    @classmethod
    def json(cls, args: list[str]) -> object | None:
        code, out, _ = cls.run(args)
        if code != 0 or not out:
            return None
        try:
            return json.loads(out)
        except json.JSONDecodeError:
            return None


def resolve_pr(explicit: str | None) -> tuple[int, dict] | None:
    """The PR to act on, and what GitHub currently thinks of it."""
    args = ["pr", "view", "--json", "number,state,mergeable,mergeStateStatus,title,headRefName"]
    if explicit:
        args.insert(2, explicit)
    data = Gh.json(args)
    if not isinstance(data, dict) or "number" not in data:
        return None
    return int(data["number"]), data


def classify(checks: list[dict]) -> tuple[list[dict], list[dict], list[dict]]:
    """`(passed, pending, failed)` -- every check placed, none left implicit."""
    passed, pending, failed = [], [], []
    for check in checks:
        # A completed check reports `conclusion`; one still running reports only `state`.
        verdict = (check.get("conclusion") or check.get("state") or "").upper()
        if verdict in PASSED:
            passed.append(check)
        elif verdict in PENDING or not verdict:
            pending.append(check)
        else:
            failed.append(check)
    return passed, pending, failed


def describe(check: dict) -> str:
    name = check.get("name") or check.get("context") or "?"
    verdict = (check.get("conclusion") or check.get("state") or "no state").lower()
    return f"{name} ({verdict})"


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

    deadline = time.monotonic() + args.timeout * 60
    while True:
        checks = Gh.json(["pr", "checks", str(number), "--json", "name,state,conclusion,link"])
        if not isinstance(checks, list):
            # `gh pr checks` exits non-zero when a PR has no checks at all, which lands here.
            # That is the silence this script exists to refuse.
            print(
                "\nRefusing to merge: no checks were reported for this PR.\n"
                "  A PR with no checks is not a PR that passed. If CI genuinely does not run\n"
                "  for this branch, merge it by hand and say so."
            )
            return 1

        passed, pending, failed = classify(checks)

        if failed:
            print(f"\nRefusing to merge: {len(failed)} check(s) failed.")
            for check in failed:
                print(f"  x {describe(check)}")
                if check.get("link"):
                    print(f"      {check['link']}")
            return 1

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
    fresh = Gh.json(["pr", "view", str(number), "--json", "state,mergeable"])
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
