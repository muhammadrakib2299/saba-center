"""The gate that was missing when PR #17 was merged.

`gh pr merge --auto` reads as though it holds a merge until CI passes. It only defers to the
branch's **required** status checks — and this repository is private on a free plan, where
branch protection and rulesets are both refused with *"Upgrade to GitHub Pro or make this
repository public"*. There is nothing to require, so `--auto` merged PR #17 into `main` while
`server (py3.12)` and `server (py3.14)` were still `pending`. It passed. That was luck.

`scripts/merge_when_green.py` is the gate that can exist here, and the only thing it has to get
right is the verdict: **a check that has not passed is not a check that passed**, however it
phrases itself. The states below are the ones GitHub actually emits, plus one it does not, since
the rule for a state nobody anticipated is the whole point.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(REPO / "scripts"))
import merge_when_green  # noqa: E402


def _check(name: str, *, state: str | None = None, conclusion: str | None = None) -> dict:
    """One row as `gh pr checks --json name,state,conclusion,link` reports it."""
    row: dict = {"name": name, "link": f"https://example.invalid/{name}"}
    if state is not None:
        row["state"] = state
    if conclusion is not None:
        row["conclusion"] = conclusion
    return row


# --- the control -------------------------------------------------------------------------


def test_the_exact_shape_that_merged_pr_17_is_not_green() -> None:
    """The real thing: two green, two still running. This must not read as passed."""
    checks = [
        _check("secrets", conclusion="SUCCESS"),
        _check("web", conclusion="SUCCESS"),
        _check("server (py3.12)", state="PENDING"),
        _check("server (py3.14)", state="PENDING"),
    ]
    passed, pending, failed = merge_when_green.classify(checks)

    assert not failed
    assert len(passed) == 2
    assert [c["name"] for c in pending] == ["server (py3.12)", "server (py3.14)"]


def test_the_shape_it_became_fourteen_minutes_later_is_green() -> None:
    checks = [
        _check(name, conclusion="SUCCESS")
        for name in ("secrets", "web", "server (py3.12)", "server (py3.14)")
    ]
    passed, pending, failed = merge_when_green.classify(checks)

    assert len(passed) == 4
    assert not pending and not failed


# --- a failure is a failure ----------------------------------------------------------------


@pytest.mark.parametrize("conclusion", ["FAILURE", "TIMED_OUT", "CANCELLED", "ACTION_REQUIRED"])
def test_a_check_that_did_not_succeed_is_a_failure(conclusion: str) -> None:
    _passed, _pending, failed = merge_when_green.classify(
        [_check("secrets", conclusion="SUCCESS"), _check("server (py3.14)", conclusion=conclusion)]
    )
    assert [c["name"] for c in failed] == ["server (py3.14)"]


def test_a_state_github_has_not_invented_yet_counts_against_the_merge() -> None:
    """The safe default for something unrecognised is *not green*, not *ignore it*."""
    _passed, _pending, failed = merge_when_green.classify(
        [_check("something-new", conclusion="SOME_FUTURE_STATE")]
    )
    assert len(failed) == 1


# --- a silence is not a pass ---------------------------------------------------------------


@pytest.mark.parametrize("state", ["QUEUED", "IN_PROGRESS", "WAITING", "REQUESTED", "EXPECTED"])
def test_every_way_of_saying_not_finished_yet_is_pending(state: str) -> None:
    _passed, pending, failed = merge_when_green.classify([_check("server (py3.12)", state=state)])
    assert len(pending) == 1
    assert not failed


def test_a_check_with_no_verdict_at_all_is_pending_not_passed() -> None:
    """A row carrying neither `state` nor `conclusion` is a question, not an answer."""
    _passed, pending, _failed = merge_when_green.classify([_check("nameless")])
    assert len(pending) == 1


def test_no_checks_at_all_is_not_a_pass() -> None:
    """An empty list yields nothing passed, which is what the caller refuses on.

    This is the failure mode in one line: silence read as permission.
    """
    passed, pending, failed = merge_when_green.classify([])
    assert not passed and not pending and not failed


# --- the states that are green without succeeding ------------------------------------------


@pytest.mark.parametrize("conclusion", ["SUCCESS", "NEUTRAL", "SKIPPED"])
def test_a_skipped_or_neutral_check_does_not_block(conclusion: str) -> None:
    """A path filter that skips `web` should not hold a merge open for ever."""
    passed, pending, failed = merge_when_green.classify([_check("web", conclusion=conclusion)])
    assert len(passed) == 1
    assert not pending and not failed


# --- the script says which check, by name --------------------------------------------------


def test_a_refusal_names_the_check_and_its_verdict() -> None:
    """ "Something failed" sends a person to the Actions tab to find out what."""
    assert merge_when_green.describe(_check("server (py3.14)", conclusion="FAILURE")) == (
        "server (py3.14) (failure)"
    )
    assert merge_when_green.describe(_check("web", state="IN_PROGRESS")) == "web (in_progress)"
