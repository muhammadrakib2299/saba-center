# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Saba Center: an operator tool that turns a folder of registered Telegram accounts into recorded,
reconciled sales. One rule shapes everything: Telethon's `log_out()` deletes the `.session` file,
and the auth key in it *is* the account. That step happens once, when a buyer has confirmed a
sale, and never because a program misread a sentence.

Read `SESSION.md` → *Where this stands* before anything else: it is the current state, replaced
every session. Since 2026-12-22 the one server (center, hub and the website) is closed, and the
project runs from source on a PC through **local mode** (D261); `docs/OPERATIONS.md` §13 says
what works meanwhile. Do not assume a host answers.

## Commands

From the repository root, in Git Bash. Use the project's interpreter by its path: the `python`
on PATH may be a version the project does not take (3.12 to 3.14; Node 22).

| What | Command |
|---|---|
| Run the app | `start.bat` (the first start installs everything; port 8765). Words: `status`, `stop`, `restart`, `open`, `local`, `help` |
| One test file | `.venv/Scripts/python.exe -m pytest tests/<file>.py -q` |
| One test | `.venv/Scripts/python.exe -m pytest "tests/<file>.py::<test>" -q` |
| Whole suite | `.venv/Scripts/python.exe -m pytest -n logical --dist loadfile -q` (fewer workers, or `scripts/run_suite_chunked.py`, where memory is short) |
| Lint, format | `.venv/Scripts/python.exe -m ruff check app/ tests/` and `... -m ruff format --check app/ tests/` |
| Secret scan | `.venv/Scripts/python.exe scripts/scan_secrets.py --tracked` (`--staged` before a commit) |
| Web | `npm --prefix app/web test`, then `run typecheck`, `run gate`, `run contrast`, `run build` |
| Everything CI runs | `.venv/Scripts/python.exe scripts/check.py` (`--no-web`, `--fix`) |
| The app by hand | `.venv/Scripts/python.exe -m app.server.cli serve` (also `stats`, `doctor`) |

## Architecture

- `app/server`: FastAPI and SQLite (Alembic). `api/` → `services/` → `domain/` and `infra/`.
  `domain/` is standard library only. `infra/` never imports `services/` or `api/`. Only
  `infra/telegram/` imports Telethon. Every call to the sign-in gateway goes through
  `infra/center._client()`.
- `app/web`: React and Vite. Its tests are `node --test` files beside the code they test.
- `app/hub`: the hub service (PostgreSQL). Its database tests are skipped where there is none.
- `app/mcp`: a read-only MCP server over the app (`docs/MCP.md`).
- `desktop/` and `client-desktop/`: Electron shells. `deploy/`: the server's containers and scripts.
- Sign-in (D115) is checked by the gateway at `TGSELL_CENTER_URL`. While that server gives no
  answer, local mode (D261, `services/local_mode.py`) checks it on the PC.
- There is no `.env` (D101): every setting has a default in `app/server/config.py` and a line in
  `docs/env.md`.

`docs/ARCHITECTURE.md` has the layers in full. `docs/DECISIONS.md` has the reason for each choice;
read the decision before changing what it decided.

## How work is done here

- **A failing test first.** Watch it fail for the right reason, then write the code. A test file
  is named as the sentence that must stay true (`tests/test_a_long_start_shows_it_is_alive.py`).
  `tests/conftest.py` gives every test a throwaway data folder and a database at head, and the
  `center_gateway` fixture stands in for the sign-in server. A test never reaches Telegram or a
  real host.
- **Comments say what and why in plain words**, and name the decision (`D261`) where one applies.
- **Records are part of every change** (skill `records`): `docs/DECISIONS.md`, `SESSION.md`,
  `todo.md`, `bugs.md`, `lessons.md`, and every document the change makes untrue.
- **`start.bat` and every `.bat`, `.cmd` and `.ps1` file has CRLF on every line.** `cmd.exe`
  reads a batch file by byte offset while it runs: never replace `start.bat` while a window it
  opened is still open. What the launcher has taught is in `lessons.md`.
- Windows is where the project is developed and Linux is where CI runs: paths, line endings and
  letter case must hold on both.
- Python is linted and formatted by ruff, line length 100 (`ruff.toml`). The pre-commit hook
  (`.githooks/pre-commit`, switched on by `start.bat`) scans what is staged for secrets and runs
  ruff on it. Never commit with `--no-verify`.

## Git and releases

- Work is committed on `dev`, with no other branch unless one is asked for. `main` is what
  deploys: a merge to `main` that touches `app/**`, `requirements*.txt`, `alembic.ini`,
  `Dockerfile`, `deploy/**` or the workflows runs CI and then a deploy. A `v*` tag publishes
  installers. Neither happens unless the owner says so (skill `release-check`).
- Commit or push only when asked. The message is `type(scope): sentence (Dnnn)`, then prose that
  says what changed and how it was checked.
- CI runs for `main` only (D209), so the checks are run here before a push (skill `check`).
- The repository stays private (README, *Merging to `main`*): never change its visibility.

## Hard lines

- Never read, print, copy or commit what `docs/SECURITY.md` §2 calls a secret: a `.session`
  file, `credential.enc`, `app.db`, the vault, keys, tokens, passwords, API keys (`tgs_…`).
- The live data folder (`data/` here, `%LOCALAPPDATA%\Saba Center` for the installed app) is the
  operator's. Nothing in it is edited, moved or deleted.
- Nothing signs a real Telegram account in or out, or sells one, outside a test.
- No request goes to center, the hub, a buyer or a proxy provider unless that is the task and
  the owner asked for it.
- To see the app run, use a scratch copy on a port of its own (skill `run-app`), and stop only
  what you started.
- `.mcp.json` is git-ignored on purpose: it would hold an API key. The app's MCP server is added
  to your own user settings (`docs/MCP.md`), never to a file in this folder.

## Claude Code in this repository

`.claude/settings.json` holds the shared permissions and one hook. `.claude/skills/` holds
`check`, `records`, `run-app`, `fix-bug` and `release-check`; each is also a command (`/check`).
`.claude/agents/` holds `code-reviewer` and `security-auditor`, which report and edit nothing.
A person's own notes go in `CLAUDE.local.md` and `.claude/settings.local.json`; git ignores both.
