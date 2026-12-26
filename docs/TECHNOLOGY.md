# Technology

Every choice justified against this project's constraints, not against a generic web app.

**The constraints:**

1. **The credential format is fixed.** 1,000+ existing `.session` files are Telethon SQLite
   schema v8 (verified). Whatever runs must read that, or convert it.
2. **The valuable work is a long conversation**, not a request/response — tens of seconds to
   minutes per offer, and it must survive a crash.
3. **Prices must be near-real-time**, because routing to the best buyer is where the money is.
4. **Two active transports** (Telegram bot chat and Telegram mini app, plus channel feeds; the buyer HTTP API option was retired in D25).
5. **Distributed platform (`2026-11-29`)**: `center.sabamobela.com` (server-mode Docker container), `hub.sabamobela.com` (PostgreSQL 18 multi-tenant hub with RLS, `hub-staff`, `hub-worker`), team Windows PCs (`start.bat` Chromium + `desktop/` `v0.2.3` shipped / `0.2.4` on `dev`), and `client-desktop/` (*Saba MoBeLa Desktop* `v0.1.0`).
6. **The stock is cheap and perishable** (~$67 live). Infrastructure that costs more to run
   than it protects is a bug.
7. **One step is irreversible.** Correctness and auditability outrank throughput.

Exact dependency pins live in `requirements.txt`, `requirements-server.txt`,
`requirements-build.txt`, `app/web/package.json`, `desktop/package.json`, and
`client-desktop/package.json` (Dependabot proposes weekly grouped bumps). Current verified pins
(2026-11-29): Python 3.12 / 3.14, **FastAPI 0.165.0**, **SQLAlchemy 2.1.9**, **Alembic 1.20.1**,
**Pydantic 2.14.3**, **Telethon 1.46.0**, **cryptography 50.0.2**, **httpx 0.28.1**,
**pg8000 1.31.6**, **pytest 9.2.0**, **ruff 0.17.5**, server-only **anthropic 2.13.0** &
**google-genai 3.6.1**; **React 19.3.1**, **Vite 8.3.8**, **TypeScript 7.0.2**, Tailwind 4.0.0
(`@tailwindcss/vite 4.3.5`), **TanStack Query 5.108.0**, **React Router 7.18.6**, **lucide-react
1.75.0**, **lightweight-charts 5.3.0**, **qrcode 1.5.4**; **Electron 45.5.0 / 45.4.1** & **electron-builder
26.5.0 / 26.18.0** (`desktop/` & `client-desktop/`).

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
| **Telethon 1.46** ✅ **chosen** | Reads the existing sessions natively; asyncio-native, so it shares one loop with FastAPI; protocol layers still updated; supports `messages.requestWebView` for the mini app; and the predecessor's `log_out()` semantics — which this whole design is written against — are Telethon's. |
| Kurigram | Actively developed, richer feature surface. Different session format; conversion is mechanical but touches the one thing that must never break. **The escape hatch, not the start.** |
| TDLib | Official and robust, but a C++ dependency, a different session store and a heavier model for what is a scripted conversation. Only if pure-Python clients break. |
| GramJS / Node | One language across the stack, but loses native session reads and the Python ecosystem for this job. No. |

**Three mitigations make maintenance mode acceptable:**

1. **Pin.** `telethon==1.46.0` is pinned by exact version in `requirements.txt`. It is **not**
   pinned by hash and **not** vendored, so exact-version pinning trusts PyPI until hashes/vendoring
   are added.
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
| Language | **Python 3.12 and 3.14** | Telethon is Python; one language for domain and Telegram work; `asyncio.TaskGroup`. `ruff` targets `py312` syntax; CI lints, audits dependencies and runs the tests on both 3.12 and 3.14. | Dropping to 3.12 alone, once every machine has it. |
| Web framework | **FastAPI + Uvicorn** | Async-native, so Telethon, the channel listener, HTTP, and SSE streams (`/events`, `/prices/realtime/stream`, `/ai/ask/stream`) share one loop; Pydantic v2 is the API contract & redaction boundary; the TypeScript client in `app/web/src/api/client.ts` is hand-written and pinned by `tests/test_the_screens_and_the_server_agree.py`. | Litestar. Django is the wrong shape. |
| Validation | **Pydantic v2** | One schema layer for request, response and config; `SecretStr` for anything that must never serialise (**I7**). | — |
| ORM | **SQLAlchemy 2.1 (typed) + Alembic 1.20** | Typed models across SQLite (`app/server`, 48 tables, 90 revs) and PostgreSQL 18 (`app/hub`, 16 RLS tables, `h001`–`h014`). | Raw SQL. |
| Database | **SQLite (WAL)** + **PostgreSQL 18 (`pg8000`)** | SQLite for each local/center instance; PostgreSQL 18 with Row-Level Security (`app/hub/`) for multi-tenant fleet/intake/leases/offer marks. | — |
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
| Testing | **pytest + pytest-asyncio** | **350** `tests/test_*.py` files against in-memory Telegram, fake gateway, and optional PostgreSQL hub fixtures (`TGSELL_DATA_DIR` isolated per test in `conftest.py`). Run locally via `python scripts/check.py` and in `ci.yml` / `deploy/ci-on-server.sh`. | Hypothesis property tests. |
| Quality | **Ruff** (lint + format), both gated in CI | Every module is annotated and `from __future__ import annotations` is universal, but **mypy is named here and not installed**, so nothing checks the annotations. Turning it on for `domain/` and `services/` — where the money and the destruction live — is the version of this row that would be true. | — |
| Packaging | **pip + `requirements.txt`, pinned by version** | Every dependency is pinned to an exact version, which is most of what reproducibility needs on one machine. **There is no lockfile and no hashes**, so **T7**'s stated control is weaker than SECURITY.md claimed: a version pin trusts PyPI to keep serving the same artefact. | uv or Poetry with a hash-pinned lock, which is the fix if this ever matters. |

**Deliberately not used:** Redis, Celery, Kafka, Kubernetes, GraphQL, an event
sourcing framework, an ML classifier, headless-browser automation.

**Docker containers, on the server** (`center.sabamobela.com` + `hub.sabamobela.com`, since 2026-11-18, **D125**/**D199**). PCs still run `start.bat` or the Windows Electron installers (`desktop/` & `client-desktop/`). On the server, `deploy/docker-compose.yml` runs `saba-center` (root `Dockerfile`, `requirements-server.txt` including AI SDKs, SQLite WAL on volume) alongside the hub stack (`deploy/hub.Dockerfile`: `hub`, `hub-staff`, `hub-worker`, `hub-migrate`, `hub-postgres` on PostgreSQL 18).

> **On the mini app:** driving NewOne does **not** need Playwright or a browser (`SellerSession.mini_app_init_data` calls Telethon `messages.requestWebView` and `infra/miniapp/` speaks HTTPS via `httpx`). Price reading shipped on 2026-09-09 and **automated selling + settlement shipped in D93 (2026-10-04)**.

## 3. Frontend

The UI handles dense multi-select Inventory filtering, Live Runs monitoring, price matrices, Hub fleet administration, SSE AI streaming, and deliberate sale confirmations.

| Concern | Choice | Why | Alternative |
|---------|--------|-----|-------------|
| Framework | **React 19 + TypeScript 7 + Vite 8** | Stateful live views, typed API contract, fast Vite 8 builds (`start.bat` provisions Node 22). | — |
| Meta-framework | **None** | Static SPA served by FastAPI with no SSR runtime needed on Windows PCs. | Next.js (used for `sabamobela.com` web portal). |
| Routing | **React Router** (`BrowserRouter`, `<Routes>`) | 18+ lazy-loaded routes across desktop and server-only surfaces (`onAServer.ts` gates `/hub/*`, `/api-keys`, `/assistant`, `/users`, `/teams`, `/tglab`). | TanStack Router. |
| Server state | **TanStack Query v5** (`5.108.0`) ✅ | Caching, focus refetching, `refetchInterval`, invalidated by `/events` SSE stream. | — |
| UI state | React state + URL search params | Multi-select filters, saved views (`localStorage`), drawer/dialog state. | — |
| Components | **Tailwind 4, hand-rolled primitives** | `components/ui.tsx` (`PageHeader`, `Panel`, `PageFill`, `Modal`, `Drawer`, `ConfirmDialog`, portalled `Popover`). | — |
| Tables | **`components/table.tsx`**, hand-rolled | `DataTable` with column-header `HeaderMenu` / `FilterControl` (`InventoryColumnTools.tsx`), pinned identity/actions columns, unified footer. | — |
| Forms | Plain controlled inputs | Bounded validation backed by Pydantic errors. | — |
| Charts | **`components/charts.tsx`**, hand-drawn SVG | Bars, donut, area, sparkline inheriting `currentColor`. | — |
| The price chart | **lightweight-charts** (TradingView), `PriceChart.tsx` | Interactive price timeseries with theme-reactive CSS variables (**D67**). | — |
| Icons & QR | **Lucide (`lucide-react 1.75.0`)** + **`qrcode 1.5.4`** | Semantic icon re-exports and QR rendering (Account Lab / setup / sign-in). | — |
| Type | **Archivo** (`@fontsource/archivo`) + **IBM Plex Sans** (variable) + **IBM Plex Mono**, bundled | Archivo titles (**D117**/**D122**), IBM Plex Sans UI copy, IBM Plex Mono aligned figures/numbers; offline-safe. | — |
| Toasts | **`components/toast.tsx`**, hand-rolled | Top-right notifications and action feedback. | — |
| URL state | `useSearchParams` | Persistent inventory/sales/hub filter URLs. | — |
| Motion | **CSS transitions** (`styles.css`, `--ease-out`) | Subtle functional motion (**D96**). | — |

**Web checks (`app/web`):** `npm test` runs **459** `node --test` tests across 61 files; `npm run typecheck`, `npm run build`, `npm run gate` (empty allow-list), and `npm run contrast` (52 text pairs + 4 focus pairs per theme).

## 4. Delivery

| Option | Verdict |
|--------|---------|
| **A Chromium window in application mode** (`--app=http://127.0.0.1:8765`) ✅ | What `start.bat` opens: portable Chromium or system Chrome/Edge/Brave, frameless, with single `×` control. |
| **Electron wrappers (`desktop/` v0.2.3 shipped / 0.2.4 on `dev` & `client-desktop/` v0.1.0)** ✅ | Self-updating team installer (`desktop/`, **D247**, **D251** data-folder move on `0.2.4`, releases `v0.2.0`–`v0.2.3` shipped via `windows-desktop.yml`, `ci.yml` runs its 11 `node --test` files) + clients' Electron app (`client-desktop/`, DPAPI `safeStorage`, Electron fuses, 36 unit tests). |
| **Hosted Web (`center.sabamobela.com` & `hub.sabamobela.com`)** ✅ | Docker deployment — live on Contabo until that server was switched off over a bill on 2026-12-22, and waiting for a server from another provider (`docs/OPERATIONS.md` §13) — serving server-only Hub, AI Assistant, Remote MCP, API keys, Account Lab, and client/hub APIs (local `tunnel.bat` removed in **D219**). |

## 5. Infrastructure

| Need | Choice |
|------|--------|
| Storage | Local `vault/` + SQLite `app.db` on center/desktops; `hub-postgres` PostgreSQL 18 + ciphertext `hub-files` / `intake` volumes on hub. |
| Backups | Hourly (`backup_interval_seconds`) `VACUUM INTO` + encrypted archive + `key-<stamp>.json` (**D100**), atomic `.part` swap, `backup_keep=72`. |
| Monitoring | Structured JSON logs, in-app health/bell, Hub chain anchors (`chain_anchors` + optional `TGSELL_HUB_ANCHOR_WEBHOOK`). |
| Error tracking | Local error table and log files with secret scrubbing (**I7**). |

## 6. What changes at scale

| Scale | State on `2026-11-29` | Unchanged |
|-------|-----------------------|-----------|
| 4 buyers, multi-computer fleet | Center on Docker + Hub on PostgreSQL 18 (RLS) + team & client Electron apps + SSE AI Assistant & Remote MCP | `domain/`, Telegram gateway ports, archive/settlement core |
