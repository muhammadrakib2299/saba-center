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
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(REPO / "scripts"))
import merge_when_green  # noqa: E402


def _check(
    name: str,
    *,
    state: str | None = None,
    conclusion: str | None = None,
    bucket: str | None = None,
    seconds: float | None = None,
) -> dict:
    """One row as `gh pr checks --json name,state,bucket,startedAt,completedAt,link` returns it.

    `conclusion` is accepted and mapped onto `state` on purpose: the field does not exist in
    `gh pr checks`, and asking for it is what broke the first real run. Keeping the keyword
    here documents the mistake without reintroducing it into the payload.
    """
    row: dict = {"name": name, "link": f"https://example.invalid/{name}"}
    if state is not None or conclusion is not None:
        row["state"] = state if state is not None else conclusion
    if bucket is not None:
        row["bucket"] = bucket
    if seconds is not None:
        start = datetime(2026, 9, 6, 21, 38, 11, tzinfo=UTC)
        row["startedAt"] = start.isoformat().replace("+00:00", "Z")
        row["completedAt"] = (start + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")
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


# --- a tooling error is not a verdict ------------------------------------------------------


def test_an_unknown_json_field_is_an_error_and_never_an_empty_result(monkeypatch) -> None:
    """The bug that made this section necessary.

    The first real run asked `gh pr checks` for a `conclusion` field, which it does not have.
    `gh` exited non-zero saying so, the caller read that as *no checks*, and PR #18 was refused
    with "no checks were reported" while four checks sat there failing. A tooling error that
    impersonates a verdict is worse than a crash.
    """
    monkeypatch.setattr(
        merge_when_green.Gh,
        "run",
        classmethod(lambda cls, args: (1, "", 'Unknown JSON field: "conclusion"')),
    )
    with pytest.raises(merge_when_green.GhError, match="Unknown JSON field"):
        merge_when_green.Gh.checks(18)


def test_only_ghs_no_checks_exit_means_no_checks(monkeypatch) -> None:
    """Exit 8 is the one answer allowed to mean *this PR has none*."""
    monkeypatch.setattr(
        merge_when_green.Gh,
        "run",
        classmethod(
            lambda cls, args: (merge_when_green.GH_NO_CHECKS_EXIT, "", "no checks reported")
        ),
    )
    assert merge_when_green.Gh.checks(18) is None


def test_an_empty_list_is_treated_as_no_checks_not_as_all_green(monkeypatch) -> None:
    monkeypatch.setattr(merge_when_green.Gh, "run", classmethod(lambda cls, args: (0, "[]", "")))
    assert merge_when_green.Gh.checks(18) is None


# --- the infrastructure is not the code ----------------------------------------------------


def test_the_real_shape_of_exhausted_actions_minutes_is_not_reported_as_a_test_failure() -> None:
    """PR #18's actual payload: four checks, every one FAILURE in 2-3 seconds.

    The jobs reported `failure` with zero steps and no log, because none of them ran -- the
    account's Actions minutes were gone. Calling that "your tests failed" and pointing at a
    log that does not exist costs an hour on the wrong question.
    """
    checks = [
        _check("secrets", state="FAILURE", bucket="fail", seconds=3),
        _check("server (py3.12)", state="FAILURE", bucket="fail", seconds=3),
        _check("server (py3.14)", state="FAILURE", bucket="fail", seconds=2),
        _check("web", state="FAILURE", bucket="fail", seconds=3),
    ]
    _passed, _pending, failed = merge_when_green.classify(checks)

    assert len(failed) == 4
    assert merge_when_green.looks_like_nothing_ran(checks, failed)


def test_one_quick_failure_beside_a_long_job_is_an_ordinary_failure() -> None:
    """`secrets` legitimately fails in eight seconds when it finds something."""
    checks = [
        _check("secrets", state="FAILURE", bucket="fail", seconds=8),
        _check("server (py3.12)", state="SUCCESS", bucket="pass", seconds=800),
    ]
    _passed, _pending, failed = merge_when_green.classify(checks)

    assert not merge_when_green.looks_like_nothing_ran(checks, failed)


def test_every_check_failing_slowly_is_a_real_failure() -> None:
    """Four genuine failures after real work is bad code, not bad billing."""
    checks = [
        _check("server (py3.12)", state="FAILURE", bucket="fail", seconds=760),
        _check("server (py3.14)", state="FAILURE", bucket="fail", seconds=800),
    ]
    _passed, _pending, failed = merge_when_green.classify(checks)

    assert not merge_when_green.looks_like_nothing_ran(checks, failed)


def test_without_timings_it_will_not_guess_infrastructure() -> None:
    """No `startedAt`/`completedAt` means no claim -- report it as an ordinary failure."""
    checks = [_check("secrets", state="FAILURE", bucket="fail")]
    _passed, _pending, failed = merge_when_green.classify(checks)

    assert not merge_when_green.looks_like_nothing_ran(checks, failed)


# --- gh's own bucket is preferred to the raw state ------------------------------------------


@pytest.mark.parametrize(
    ("bucket", "where"),
    [
        ("pass", "passed"),
        ("skipping", "passed"),
        ("pending", "pending"),
        ("fail", "failed"),
        ("cancel", "failed"),
    ],
)
def test_the_bucket_decides_when_it_is_there(bucket: str, where: str) -> None:
    passed, pending, failed = merge_when_green.classify([_check("web", bucket=bucket)])
    got = {"passed": passed, "pending": pending, "failed": failed}
    assert len(got[where]) == 1, f"bucket {bucket!r} should be {where}"


def test_a_duration_is_shown_so_a_two_second_failure_is_visible() -> None:
    """The 2s is the whole tell that nothing ran; it belongs in the line a person reads."""
    line = merge_when_green.describe(_check("server (py3.14)", state="FAILURE", seconds=2))
    assert line == "server (py3.14) (failure, 2s)"


# --- step counts are the fact; duration was only ever a guess --------------------------------


def test_a_slow_job_with_no_steps_still_never_ran() -> None:
    """The case duration got wrong.

    On the second attempt one `server (py3.14)` took 39 s to fail — over the old 20 s
    threshold — so the script called it an ordinary failure and offered a link to a log. The
    Actions API said `steps: 0`: it had not run either, it just took longer to give up.
    """
    checks = [
        _check("secrets", state="FAILURE", bucket="fail", seconds=3),
        _check("server (py3.12)", state="FAILURE", bucket="fail", seconds=3),
        _check("server (py3.14)", state="FAILURE", bucket="fail", seconds=39),
        _check("web", state="FAILURE", bucket="fail", seconds=3),
    ]
    _passed, _pending, failed = merge_when_green.classify(checks)
    steps = {"secrets": 0, "server (py3.12)": 0, "server (py3.14)": 0, "web": 0}

    assert merge_when_green.looks_like_nothing_ran(checks, failed, steps)


def test_steps_outrank_a_fast_duration() -> None:
    """A job that failed in three seconds *having run steps* is a real, fast failure."""
    checks = [
        _check("secrets", state="FAILURE", bucket="fail", seconds=3),
        _check("web", state="FAILURE", bucket="fail", seconds=3),
    ]
    _passed, _pending, failed = merge_when_green.classify(checks)

    assert not merge_when_green.looks_like_nothing_ran(checks, failed, {"secrets": 6, "web": 5})


def test_partial_step_evidence_falls_back_to_duration() -> None:
    """A name missing from the map means the API did not cover it; do not decide on half."""
    checks = [
        _check("secrets", state="FAILURE", bucket="fail", seconds=3),
        _check("web", state="FAILURE", bucket="fail", seconds=3),
    ]
    _passed, _pending, failed = merge_when_green.classify(checks)

    # Only one name known -> fall through to duration, which says nothing ran.
    assert merge_when_green.looks_like_nothing_ran(checks, failed, {"secrets": 0})


def test_job_step_counts_reads_each_run_once(monkeypatch) -> None:
    """Two checks from one run are one API call, not two."""
    calls: list[list[str]] = []

    def fake_json(cls, args):
        calls.append(args)
        return {"jobs": [{"name": "secrets", "steps": []}, {"name": "web", "steps": [{}, {}]}]}

    monkeypatch.setattr(merge_when_green.Gh, "json", classmethod(fake_json))
    checks = [
        {"name": "secrets", "link": "https://x/actions/runs/34062127568/job/1"},
        {"name": "web", "link": "https://x/actions/runs/34062127568/job/2"},
    ]

    assert merge_when_green.job_step_counts(checks) == {"secrets": 0, "web": 2}
    assert len(calls) == 1


def test_job_step_counts_gives_up_rather_than_half_answering(monkeypatch) -> None:
    """A failed API call returns None, so the caller falls back instead of deciding on partials."""
    monkeypatch.setattr(
        merge_when_green.Gh,
        "json",
        classmethod(lambda cls, args: (_ for _ in ()).throw(merge_when_green.GhError("nope"))),
    )
    checks = [{"name": "secrets", "link": "https://x/actions/runs/1/job/1"}]

    assert merge_when_green.job_step_counts(checks) is None


def test_a_check_with_no_link_yields_no_step_evidence() -> None:
    assert merge_when_green.job_step_counts([{"name": "secrets"}]) is None
