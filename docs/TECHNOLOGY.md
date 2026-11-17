# Technology

Every choice justified against this project's constraints, not against a generic web app.

**The constraints:**

1. **The credential format is fixed.** 1,000+ existing `.session` files are Telethon SQLite
   schema v8 (verified). Whatever runs must read that, or convert it.
2. **The valuable work is a long conversation**, not a request/response — tens of seconds to
   minutes per offer, and it must survive a crash.
3. **Prices must be near-real-time**, because routing to the best buyer is where the money is.
4. **Three transports**: chat bot, Telegram mini app, HTTP API — plus channel feeds.
5. **One Windows machine, `127.0.0.1`** — one operator until 2026-09-05, a few people signing in as themselves since, all on that machine (**D55**).
6. **The stock is cheap and perishable** (~$67 live). Infrastructure that costs more to run
   than it protects is a bug.
7. **One step is irreversible.** Correctness and auditability outrank throughput.

Versions below were the current major lines in August 2026; the exact pins are in
`requirements.txt`, `app/web/package.json` and `desktop/package.json`, moved weekly by Dependabot
behind the CI gate since 2026-11-01. As of 2026-11-09: Python 3.12 / 3.14, FastAPI 0.162, SQLAlchemy
2.1, Alembic 1.20, Pydantic 2.14, **Telethon 1.45.0**, cryptography 50; React 19.3, **Vite 8.3**,
**TypeScript 7.0**, Tailwind 4.3, TanStack Query 5.106, React Router 7.18; Electron 45.2 for the
installer wrapper.

---

## 1. The load-bearing dependency: the MTProto client

The only choice that can kill the project, so it gets the most space.

**Verified, August 2026:** Telethon's GitHub repository was **archived 2026-02-21** with the
notice *"Moved to https://codeberg.org/Lonami/Telethon. The GitHub repository may be deleted
in the future."* On Codeberg it is alive — release **1.44.0 (2026-06-15)**, last commit
**2026-08-23 ("Update to layer 229 again")** — with v1 described as *"for the most part in
maintenance mode: new layers are still updated to when released, bug fixes are welcome"*.
There is no v2. Pyrogram is unmaintained; **Kurigram** is its actively maintained fork.

| Option | Verdict |
|--------|---------|
| **Telethon 1.45** ✅ **chosen** | Reads the existing sessions natively; asyncio-native, so it shares one loop with FastAPI; protocol layers still updated; supports `messages.requestWebView` for the mini app; and the predecessor's `log_out()` semantics — which this whole design is written against — are Telethon's. |
| Kurigram | Actively developed, richer feature surface. Different session format; conversion is mechanical but touches the one thing that must never break. **The escape hatch, not the start.** |
| TDLib | Official and robust, but a C++ dependency, a different session store and a heavier model for what is a scripted conversation. Only if pure-Python clients break. |
| GramJS / Node | One language across the stack, but loses native session reads and the Python ecosystem for this job. No. |

**Three mitigations make maintenance mode acceptable:**

1. **Pin and mirror.** `telethon==1.45.0` (the 2026-09-10 release; pinned since the
   2026-11-08 group bump, 1.43.2 before it) is pinned by version in `requirements.txt`. It is
   **not** pinned by hash and **not** vendored, though this line said both for months — so
   the mitigation is currently half of what it claims. The GitHub mirror may be deleted;
   never depend on a URL you do not control, and a version pin against PyPI is not the same
   as holding the wheel.
2. **One port, no leakage.** Every Telethon symbol lives in `infra/telegram/`. Domain and
   services import an interface.
3. **Canonical credential form.** The vault stores `{dc_id, auth_key, api_id, api_hash}`
   beside the session file (**V2**) — the entire credential, handable to any MTProto library.
   This is what makes mitigation 2 real rather than aspirational.

**One sharp edge worth writing down.** `Message.click()` handles a callback button by sending
the callback query, and a **URL** button by *returning the URL* — it does not follow it, and it
does not raise. A caller that treats the return value as "pressed" gets silence. TG-Lion's
keyboard is mostly `t.me/<bot>?start=<payload>` deep links, so this cost a day of a buyer
showing no prices at all with nothing in the logs. The adapter now resolves such a button into
the `/start <payload>` message the client would have sent, and logs
`telegram.button_is_deep_link` with what it resolved to.

## 2. Backend

| Concern | Choice | Why | Alternative that would win |
|---------|--------|-----|----------------------------|
| Language | **Python 3.12 and 3.14** | Telethon is Python; one language for domain and Telegram work; `asyncio.TaskGroup`. The pins were chosen against **3.12**, and `ruff` still targets `py312` syntax so nothing 3.13+-only creeps in. But the office desktop runs **3.14** (3.12 is not installed there), so CI runs the suite on both — untested drift between the machine and the gate is how a version-specific failure reaches the operator first. | Dropping to 3.12 alone, once every machine has it. |
| Web framework | **FastAPI + Uvicorn** | Async-native, so Telethon, the channel listener and HTTP share one loop; Pydantic v2 is both the API contract and the redaction boundary; first-class WebSocket *if one is ever built* — none is, and the screens poll; OpenAPI generates the frontend client. | Litestar (comparable, smaller ecosystem). Django is the wrong shape. Flask/bottle loses async — the `gevent`+Telethon pairing is exactly the hazard being avoided (**N7**). |
| Validation | **Pydantic v2** | One schema layer for request, response and config; `SecretStr` for anything that must never serialise (**I7**). | — |
| ORM | **SQLAlchemy 2.0 (typed) + Alembic** | Typed models, real migrations, and a genuine path to Postgres. Migrations matter because this schema will change while holding data that cannot be recreated. | Raw SQL for 5 tables; painful at 18. |
| Database | **SQLite (WAL)** | Single machine, single writer, tens of thousands of rows; zero ops; backup by file copy; already the de-facto format here (sessions are SQLite). | Postgres the moment a second machine or writer appears. |
| Background work | **In-process asyncio worker + durable `tasks` table, run in lanes** | Long-lived Telegram I/O that must resume after a crash and must never run twice per account. Leases give durability and visibility in ~200 lines with nothing to install; one lane per kind of work (**D74**) is what lets an import and a selling run overlap without a second process. | Celery/RQ + Redis only when the worker must run **elsewhere** — the lanes answer *at once*, which is a different question and the one that was actually being asked. Two processes and a broker to protect $67 of stock is the definition of over-engineering. |
| Scheduling | **`jobs.py`**, hand-rolled | Near-real-time channel price reads (every 60s, incremental), hourly bot price sync, per-account buyer-book sync, seller health, verify sweep, reconcile, proxy checks, backup, purge. Each job's last run is a row in `settings`, so the schedule survives a restart and a silently dead job shows as an ageing timestamp rather than an absence — which APScheduler in memory would not have given us. The idle tick was tightened to ~20s (`SCHEDULER_EVERY_TICKS = 40`) so the 60s channel job fires on time. | APScheduler, if cron expressions are ever needed; OS Task Scheduler + CLI if the app should not need to be running. |
| Buyer HTTP | **httpx (async)** | One client with per-buyer timeouts, TLS verification and no retry on non-idempotent calls. | `requests` is sync and would block the loop. |
| SOCKS5 transport | **`python-socks[asyncio]`** (+ `PySocks` for the sync probe) | Not optional and not interchangeable. Telethon 1.43 **silently ignores `proxy=`** when `python-socks` is absent: it prints a warning to stderr and dials **direct from the operator's IP**. Every account in this stock exists behind an exit; a direct dial is the exact **R5**/**B23** failure the exits are there to prevent. `_require_proxy_support()` now raises rather than letting a configured exit be bypassed, `cli doctor` checks the condition, and three tests pin it. | Nothing. The alternative is a silent IP leak. |
| Telegram crypto | **`cryptg`** | Telethon does AES in pure Python without it — and does not raise, it just gets slow, which is invisible until every account is doing it through a SOCKS5 exit. `doctor` reports its absence as a problem because the *condition* is checkable even though the warning fires at import, long before `doctor` runs. | None; it is a C extension with wheels for every supported Python. |
| Session → Desktop | **Considered: `opentele` — removed** | A Telethon-`.session` → Telegram Desktop `tdata` converter, trialled for a session export. Removed 2026-10-19: nothing imports it, it cannot route the `tdata` through a proxy (so it could not meet Account Lab's exit-only rule), and it dragged `PyQt5` (~149 MB) plus `tgcrypto` (whose top-level `tests` package shadowed this project's `tests/`). Account Lab's real client is routed through each account's exit by a loopback SOCKS5 bridge on `python-socks` instead. | Reintroduce `opentele` only if a proxy-verified export is ever actually needed. |
| Phone numbers | **`phonenumbers`** | Fixes **F3**/**R4** properly: E.164 parsing, NANP region resolution, formatting. Highest value-per-line dependency in the project. | — |
| Price parsing | **Hand-written pure functions + fixtures** | Three known formats, each a few lines, each with real sample lines as tests. A mis-parsed price mis-routes every account (**B29**). | A generic "smart" parser: unauditable, and wrong silently. |
| Logging | **structlog → JSON lines + rotation** | Greppable per run and per offer; one scrubber processor enforces **I7**. | — |
| Secrets | **`cryptography` (AES-GCM) + Windows DPAPI via `keyring`** | Encrypts 2FA passwords, `api_hash` and proxy credentials so a copied vault is not an instant dump (**R6**). | OS disk encryption alone is weaker: any local process can read the files. |
| Testing | **pytest + pytest-asyncio** | **559 tests** against an in-memory Telegram — 558 passed, 1 skipped for a tool the machine lacks, on 2026-11-09 (188 on 2026-10-19, after the 2026-10-08 purge the review records). **Every test gets a throwaway data directory** from an autouse `tests/conftest.py` that points `TGSELL_DATA_DIR` at a temp dir and resets the engine/settings cache — added 2026-10-19 after the WiFi-import tests were caught minting real API keys into the live `data/app.db`. (Rigs that build their own temp DB — the archive, run-offers and emergency-stop fixtures — still do, and are unaffected.) The earlier lesson still holds (§275): before the autouse guard, seven NewOne mini-app tests opened production and passed for the worst reason — the live database already held the rows they needed. The classifier, parsers and routing are pure with a real corpus of captured replies, which is where the value is. | **Hypothesis is named here and not installed** — the property that would earn it ("no reply is `sold` unless a `sold` marker matched") is currently an example-based test. |
| Quality | **Ruff** (lint + format), both gated in CI | Every module is annotated and `from __future__ import annotations` is universal, but **mypy is named here and not installed**, so nothing checks the annotations. Turning it on for `domain/` and `services/` — where the money and the destruction live — is the version of this row that would be true. | — |
| Packaging | **pip + `requirements.txt`, pinned by version** | Every dependency is pinned to an exact version, which is most of what reproducibility needs on one machine. **There is no lockfile and no hashes**, so **T7**'s stated control is weaker than SECURITY.md claimed: a version pin trusts PyPI to keep serving the same artefact. | uv or Poetry with a hash-pinned lock, which is the fix if this ever matters. |

**Deliberately not used:** Redis, Celery, Kafka, Kubernetes, GraphQL, an event
sourcing framework, an ML classifier, headless-browser automation.

**Docker, on the server only** (since 2026-11-18, **D125**). A PC still runs the app from
`start.bat` or the Windows installer and has no use for a container. The copy on the server is
one image, one process, one port — the same app, built by the `Dockerfile` at the root — run
by `deploy/docker-compose.yml` beside the website's stack, with its data on a volume. Nothing
else changes: SQLite, one writer, the worker in the same process.

> **On the mini app:** driving NewOne does **not** need Playwright or a browser — and as of
> **2026-09-09 it does not, in running code**. `SellerSession.mini_app_init_data` calls
> Telethon's `messages.requestWebView`, lifts `tgWebAppData` out of the returned URL's
> fragment, and hands it to `infra/miniapp/` — ordinary `httpx` against the buyer's own
> backend. The capture **[Q13]** asked for is done, and this buyer's price list has come from
> its own API since that date. Selling through it still waits on **D20**.

## 3. Frontend

The UI must make a 500-row table feel instant, a live price matrix feel current, and one
irreversible button feel deliberate.

| Concern | Choice | Why | Alternative |
|---------|--------|-----|-------------|
| Framework | **React 19 + TypeScript 7 + Vite 8** | The run console, the price matrix and the confirmation flows are genuinely stateful; the component ecosystem for exactly this is unmatched; Vite keeps the build boring. Vite 8 wants Node 20.19+ or 22.12+; `start.bat` ships 22.20.0. | Svelte 5 (less code, smaller table ecosystem). HTMX + Jinja is the serious contender and loses on the streaming run console and the live matrix. |
| Meta-framework | **None** | No SEO, no SSR. A static SPA served by FastAPI is one artefact and one process. | Next.js would add a Node runtime to a Python desktop app. |
| Routing | **React Router (data router)** | Eight routes with typed loaders. | TanStack Router if typed params matter later. |
| Server state | **TanStack Query** ✅ | Caching, background refetch, and one place to invalidate from. It is also what stands in for the unbuilt WebSocket: every live screen carries a `refetchInterval`. | — |
| UI state | React state, lifted | Run progress and table selection are local; everything else is server state or the URL. | A store, if two distant screens ever need the same live value. |
| Components | **Tailwind, hand-rolled primitives** | `components/ui.tsx` owns `Modal`, `Drawer`, `ConfirmDialog`, `Field`, `Panel`, `Pill`. Copy-in you can audit — which matters for a dialog whose job is to make destroying a credential feel deliberate. | Radix, if keyboard and focus behaviour outgrows what is written here. |
| Tables | **`components/table.tsx`**, hand-rolled | One table, ~1,300 lines: server paging, a filter row inside the header, pinned identity and actions columns, per-table view preferences. | TanStack Table, if the column model gets harder than the grid is worth. |
| Forms | Plain controlled inputs | Eight screens, no form has more than five fields, and the server validates with Pydantic anyway. | react-hook-form + zod, at the point a form has branches. |
| Charts | **`components/charts.tsx`**, hand-drawn SVG | Bars, donut, area, sparkline — they inherit the theme through `currentColor` and measure their own container, which is what makes one panel correct at 380px and 900px. | Recharts, if a chart ever needs interaction beyond a crosshair. |
| The price chart | **lightweight-charts** (TradingView), in `components/PriceChart.tsx` | The one chart with a price scale, a crosshair, zoom and pan — a trading chart is the standard for a price over time, and the operator asked for the standard (**D67**). Canvas, so the theme is read from the CSS variables at mount and on every theme change. | Recharts, if the app ever needs a second interactive chart that is not a price. |
| Icons | **Lucide**, re-exported under semantic names | The picture can be reconsidered without touching eight screens. | — |
| Type | **IBM Plex Sans** (variable, with a width axis) + **IBM Plex Mono**, bundled via `@fontsource` | Drawn as one family, so a phone number in the mono sits beside a country name in the sans without a change of voice; the mono's dotted zero settles `0`/`O` in a number; the width axis tightens column headings without shrinking them. Bundled, never fetched — the workstation may be offline (UI-UX §10). | Inter + JetBrains Mono, the pair every operator console ships with — and what this app wore until 2026-09-01. |
| Toasts | **`components/toast.tsx`**, hand-rolled | Top-right, success 4.5s, errors 20s. Run progress is transient and must never be modal. | sonner. |
| URL state | `useSearchParams` | Filters live in the URL, so a view survives a reload and a link. | `nuqs`, for typed parsing. |
| Motion | **CSS only** — one curve (`--ease-out`) and three durations in `styles.css` | Motion answers something: a menu, dialog, drawer, toast or tooltip opening. A page opening is not an event, and nothing pulses (**D96**; anime.js removed 2026-11-04). | anime.js, if a figure ever needs to count. |

> **This table used to name Zustand, shadcn/ui, TanStack Table, react-hook-form, zod,
> Recharts, sonner and `nuqs` as the choice. None of them is installed** — check
> `app/web/package.json`. The design pass in SESSION.md §12–13 hand-rolled the table, the
> charts, the toasts and the icon set deliberately and for good reasons, and this file was
> never updated to say so. It says so now: the dependency list is React, React Router,
> TanStack Query, Tailwind, Lucide, `country-flag-icons`, two bundled fonts (IBM Plex Sans
> and IBM Plex Mono), lightweight-charts for the one price chart. (anime.js came in on
> 2026-11-03 and went out on 2026-11-04 with the redesign, **D96**: motion is CSS only.)

**Deliberately not used:** Redux, GraphQL clients, i18n, a theme builder — and, as it turns
out, most component libraries. (An animation library was on this list until the operator asked
for one; the row above says the terms it was let in on.) The rule that emerged from
building it: a dependency earns its place when the thing it replaces is *hard*, not when it
is merely tedious. A table with pinned columns was hard and got 1,300 lines of care; a
toast was tedious and got 120.

## 4. Delivery

| Option | Verdict |
|--------|---------|
| **A Chromium window in application mode** (`--app=http://127.0.0.1:8765`) ✅ since 2026-10-20 | What `start.bat` opens: the project's portable Chromium, else an installed Chrome, Edge or Brave, frameless (§290), with the window controls in the app's own top bar. Zero extra runtime; a plain browser tab is the fallback on a machine with no Chromium (`TGSELL_OPEN_BROWSER`). |
| **Browser at `http://127.0.0.1:8765`** | The MVP delivery and still the developer's: real devtools, and remote access later is auth plus a tunnel. |
| **Electron wrapper + PyInstaller backend** (`desktop/`, `desktop_backend.py`) | Exists, for an installer a user can run with no Python or Node (`docs/DESKTOP_BUILD.md`, the *Windows desktop installer* workflow). Built only by hand or on a `v*` tag; the workflow has never produced a release (REVIEW §7.5), and `ci.yml` does not exercise `desktop/`, so a bump there is verified by launching it locally. Not the day-to-day path. |
| pywebview / Tauri | Not used. The Chromium window above does the job with nothing to install. |

One click starts everything (`start.bat`: the toolchain if missing, the venv, the UI build,
Uvicorn, the window). The frontend builds to static files served by FastAPI — one process, one
port, one log.

## 5. Infrastructure

| Need | Choice |
|------|--------|
| Storage | Local **vault** + `app.db`. No object storage, no CDN. |
| Backups | Hourly (`backup_interval_seconds`) `VACUUM INTO` + an **encrypted** archive of the vault + the key file that opens both without the database (**D100**). Each file is written under a temporary name, opened again, and renamed last. `backup_keep` (default 72, settable 1–2000 from Site Settings) keeps the newest N sets, each whole; **there is no weekly tier**. The folder can be a second disk (`TGSELL_BACKUPS_DIR`). An unencrypted backup is a second copy of every credential. |
| Monitoring | Structured logs + an in-app health panel (worker, channel sync, seller, price staleness, queue depth, breaker, last backup). |
| Error tracking | Local error table and log file. **Not Sentry** — traces here contain phone numbers, buyer text and paths. Nothing leaves the machine. |

## 6. What changes at scale

| Scale | Changes | Unchanged |
|-------|---------|-----------|
| Today (100s of accounts, 3 buyers, 1 operator) | Nothing | — |
| 1,000s of accounts, more buyers, 2–3 people | Worker and listener as separate entrypoints; possibly Postgres. (Roles and login shipped on 2026-09-05 — argon2id passwords on the same library the vault uses, no new dependency) | `domain/`, the ports, the vault layout, the API shape |
| Multi-machine / unattended | Postgres + Redis queue; vault on network storage; Prometheus; TLS | Same |

Every row is an adapter swap, and none of them touches `domain/`.
