---
name: check
description: Use when asked to run the checks, the tests or the gate in this repository, to say whether the work is green, or before a commit, a push or a merge.
argument-hint: "[python | web | all]"
---

# Check

CI runs for `main` only (D209), so the gate is run here. `scripts/check.py` is that gate: the
same steps in the same order, stopping at the first failure.

## What to run

| Asked for | Command, from the repository root |
|---|---|
| Everything (`all`, or nothing said) | `.venv/Scripts/python.exe scripts/check.py` |
| The Python half (`python`) | `.venv/Scripts/python.exe scripts/check.py --no-web` |
| The web half (`web`) | `npm --prefix app/web test`, then `run typecheck`, `run gate`, `run contrast`, `run build` |
| Only what a change touched, while working | the test files of the change, then `ruff check` and `ruff format --check` on `app/ tests/` |

`check.py` runs the suite in one process. Where memory is short, run its other steps by hand and
the suite as `.venv/Scripts/python.exe -m pytest -n <workers> --dist loadfile -q`, or with
`scripts/run_suite_chunked.py`. `CLAUDE.local.md` says what this PC can take.

`npm run contrast` is not in `check.py`: run it whenever a colour, a theme or a style changed.

Before a commit, also `.venv/Scripts/python.exe scripts/scan_secrets.py --staged`.

## What to report

1. Each step and its result, with the numbers the tool printed (passed, failed, skipped).
2. Every failure by its full name (`tests/<file>.py::<test>`), with the line that says why.
3. For a failure that looks unrelated to the change: run that one test on untouched code
   (`git stash` is not used for this; use a clean copy outside the folder). Say which it is,
   "fails on untouched code too" or "caused by this change", with what you ran.
4. What was not run, and why.

A run that was cut short, or a step that was skipped, is said in the first line and never
reported as green. Skipped tests are counted and explained (the hub's database tests need a
PostgreSQL), and a number of skips that moved is looked into.
