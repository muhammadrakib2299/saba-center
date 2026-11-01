## What this changes

<!-- One paragraph. The reasoning goes in the commit bodies; this is the summary. -->

## How it was verified

Run `python scripts/check.py` (everything CI runs, in the same order) and fill the table in.
A row left blank is a check that did not run.

| Check | Result |
|---|---|
| `python scripts/scan_secrets.py --tracked` | |
| `ruff check app/ tests/` · `ruff format --check app/ tests/` | |
| `pytest -q` | _N passed, M skipped_ |
| `npm test` (app/web) | |
| `npm run typecheck` · `npm run build` (app/web) | |
| New or changed behaviour has a test that was watched **red** first | |

## Review notes

<!-- Anything a reviewer should look at first, and anything deliberately left out. -->
