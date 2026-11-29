## What this changes

<!-- One paragraph. The reasoning goes in the commit bodies; this is the summary. -->

## How it was verified

CI (`.github/workflows/ci.yml`) runs only at merge to `main` as `deploy.yml`'s gate (**D209**)
and currently skips Python `pytest` and `client-desktop` unit tests (`380aad73`). Run
`python scripts/check.py`, `npm --prefix app/web run gate`, `npm --prefix app/web run contrast`,
and `npm --prefix client-desktop test` locally before merging and fill the table in.
A row left blank is a check that did not run.

| Check | Result |
|---|---|
| `python scripts/scan_secrets.py --tracked` | |
| `ruff check app/ tests/` · `ruff format --check app/ tests/` | |
| `pytest -q` | _N passed, M skipped_ |
| `npm test` · `npm run gate` · `npm run contrast` (`app/web`) | |
| `npm run typecheck` · `npm run build` (`app/web`) | |
| `npm test` (`client-desktop`, 36 tests) · `node --test "desktop/*.test.cjs"` | |
| New or changed behaviour has a test that was watched **red** first | |

## Review notes

<!-- Anything a reviewer should look at first, and anything deliberately left out. -->
