# Deep Analysis of the Import Module — TG Sell Automations

**Note on paths:** the actual on-disk path has two spaces — `D:\Saba Center  Projects\Selling Automations\TG_Sell_Automation` — while some references show one. All file references below are relative to the repo root.

---

# 1. Executive Summary

The Import module is the intake half of a local-first Telegram-account selling tool. The operator points the UI at a local folder containing `<phone>.session` + `<phone>.json` pairs (Telethon session files + registration sidecars). The system then:

1. **Previews** the folder without copying anything — classifying each artefact as new / duplicate / orphan / unreadable / incomplete / legacy, and probing the SOCKS5 exits the pairs would dial through.
2. **Imports** the folder through a durable background task (one transaction per pair), copying files into an encrypted-at-rest vault, creating `Account` rows as `unverified`, quarantining broken/half pairs, skipping duplicates, and recording an `ImportItem` line for every artefact.
3. **Health-scans** the result — queueing a `verify_account` task per new account (proof of sign-in against Telegram) plus one proxy check, with the report modal polling live until done.

**Overall verdict:** the import pipeline is genuinely well built and is the most heavily tested part of the codebase (a 448-line dedicated test file plus full end-to-end acceptance tests). The complete **preview → import → report → verification** chain is traceable end-to-end through real code, real routes, real DB writes, and a real worker loop. It is **not** a façade.

There are, however, a handful of real defects and gaps — the most important being:

- 🟠 **Post-import scan never completes if the operator unchecks “Verify each new account after import”** — the report modal then polls forever (infinite spinner). This is a provable logic bug in `scan_status()`.
- 🟠 **`ImportRun.error` is never written** — a fatally failed import task leaves a forever-unfinished import row with no error, so the report’s `if run.error` warning path is dead code.
- 🟡 **Live per-pair progress is documented but not implemented** — `Importer.run(progress=...)` exists but the worker never passes a callback, so the UI shows only “Importing…” with no live counter.
- 🟡 **The post-import “check the proxy exits” task ignores its `import_id` payload** and checks *all* proxies, not the import’s exits.
- 🟡 **Preview always probes proxies**; the `check_proxies` checkbox only affects the post-import task, and the preview’s probe runs synchronously inside the HTTP request.
- 🔵 The Telethon adapter has never been exercised against real Telegram (per README and the adapter’s own docstring) — the whole flow is verified against an in-memory fake gateway in tests. That is a “needs runtime verification” item, not a code defect.

---

# 2. Project Architecture Overview

## 2.1 Technology stack (verified from `package.json`, `requirements.txt`, `config.py`, `main.py`)

| Layer | Technology | Evidence |
| --- | --- | --- |
| Frontend framework | **React 19** + **TypeScript 5.7** | `app/web/package.json` |
| Frontend build | **Vite 6** + **Tailwind CSS 4** | `app/web/package.json`, `vite.config.ts` |
| Router | **react-router-dom 7** | `app/web/package.json`, `App.tsx` |
| Server state | **TanStack React Query 5** (queries/mutations) | `ImportsPage.tsx` |
| Backend framework | **FastAPI** (Python 3.14) | `app/server/main.py` |
| Backend runtime | **uvicorn**, single process: API + asyncio worker loop | `main.py` lifespan, `worker.py` |
| Database | **SQLite** (WAL mode, FK enforcement ON, busy_timeout) | `app/server/infra/db.py` |
| ORM | **SQLAlchemy 2** (DeclarativeBase, Mapped) | `app/server/infra/models.py` |
| Migrations | **Alembic**, auto-run at startup | `app/server/schema.py`, `migrations/` |
| Auth | Passphrase → Argon2id → AES-256-GCM vault key; in-memory session tokens; cookie + CSRF header + Host check | `services/auth.py`, `api/deps.py`, `infra/secrets.py` |
| Background jobs | **Durable task table + lease-based asyncio worker** (no external queue) | `app/server/worker.py`, `infra/models.py: Task` |
| File storage | Local filesystem vault: `data/vault/accounts/<phone>/`, `data/quarantine/<reason>/`; atomic temp+fsync+rename | `infra/vault.py`, `config.py` |
| External services | **Telegram MTProto** via a Telethon adapter (verification/selling only); **SOCKS5 proxy probes** via PySocks | `infra/telegram/telethon_gateway.py`, `services/proxies.py` |
| API communication | Fetch wrapper, same-origin, JSON, RFC 9457 problem+json errors, `X-Requested-With` CSRF header | `app/web/src/api/client.ts` |

## 2.2 High-level architecture map (actual, from code)

```text
Operator (browser)
   │
   ▼
ImportsPage  (/imports)                      app/web/src/features/imports/ImportsPage.tsx
   │  ── Preview button ──────────────────► POST /api/v1/imports/preview
   │  ── Import button ───────────────────► POST /api/v1/imports   (202 → Task)
   │  ── History/Quarantine tabs ─────────► GET /api/v1/imports, GET /api/v1/quarantine
   │  ── Report modal ────────────────────► GET /api/v1/imports/{id}/report
   │                                        GET /api/v1/imports/{id}/scan   (poll 1.5s)
   │                                        POST /api/v1/imports/{id}/rescan
   │  ── task polling ────────────────────► GET /api/v1/tasks/{id}          (poll 700ms)
   ▼
FastAPI app (app/server/main.py) — routers: api/routes/imports.py
   │
   ├── deps.require_operator  (Host check → session cookie → CSRF header for mutations)
   ├── validate_source()  (exists, is dir, not inside vault, optional allowed roots)
   │
   ├── Preview: services/importing.preview()      → scan() → DB lookups → sidecar/session parse → proxy probes
   └── Import:  worker.enqueue("import_path")     → Task row (state=pending)
                       │
                       ▼
Worker loop (app/server/worker.py) — same process, lease-based
   │  claim_one() → _import_path()
   │     ├── validate_source() again
   │     ├── Importer().run()                  (services/importing.py)
   │     │      per candidate (one transaction each):
   │     │        classify → quarantine bad/half pairs (vault.quarantine + QuarantineItem)
   │     │        → duplicate check (Account.phone) → skip + ImportItem(duplicate)
   │     │        → parse sidecar + read session credential
   │     │        → Vault.store_pair (copy), secret_box encrypt, Account(unverified), Proxy upsert
   │     │        → resolve matching orphan QuarantineItems
   │     │        → ImportItem(imported|resolved)
   │     │      → ImportRun counts + finished_at
   │     └── schedule_scan() → enqueue verify_account (per account, idempotent)
   │                           + enqueue check_proxies
   │
   ├── verify_account handler → services/verification.verify_account()
   │        → Telegram gateway (Telethon or fake) → liveness/availability → DB
   ├── check_proxies handler → services/proxies.check_all() → Proxy rows
   └── Task state: pending → leased → done / pending→…→dead (max 3 attempts)
```

---

# 3. Import Module File Map

| File | Layer | Purpose | Importance |
| --- | --- | --- | --- |
| `app/web/src/features/imports/ImportsPage.tsx` | Frontend page | Entire Import UI: form, preview summary, history, quarantine, report modal, scan progress | **High** |
| `app/web/src/api/client.ts` | Frontend API | `api.importPreview/startImport/imports/importReport/importScan/importRescan/task/quarantine` + all import TS types | **High** |
| `app/web/src/App.tsx` | Frontend shell | Route `/imports`, nav rail, command palette “Import a folder”, worker/status banners | Medium |
| `app/web/src/components/ui.tsx` | Frontend shared UI | `Button`, `Modal`, `Progress`, `Checkbox`, `Tabs`, `Callout`, `Pill`, `useTicker`, `problemOf` | Medium |
| `app/web/src/components/table.tsx` | Frontend shared UI | `DataTable` (history/quarantine tables, sorting/filter/search/row click) | Medium |
| `app/web/src/features/inventory/InventoryPage.tsx` | Frontend related | Reads `?import=<id>` URL param and filters accounts by `import_id`; “Open these accounts” button target | Medium |
| `app/web/src/features/onboarding/GettingStarted.tsx`, `tourSteps.tsx` | Frontend related | Import onboarding step and tour step | Low |
| `app/server/api/routes/imports.py` | Backend route | All import endpoints: preview, start, list, report, scan, rescan, quarantine, task | **High** |
| `app/server/services/importing.py` | Backend service | `scan`, `preview`, `Importer.run/_process`, `schedule_scan`, `scan_status`, `validate_source` | **High** |
| `app/server/worker.py` | Backend queue/worker | Task table lease loop, `enqueue`, `import_path`/`verify_account`/`check_proxies` handlers, retries | **High** |
| `app/server/infra/models.py` | Backend DB | `ImportRun`, `ImportItem`, `QuarantineItem`, `Account`, `Proxy`, `Task`, `AuditEvent`, `AccountEvent` | **High** |
| `app/server/domain/states.py` | Backend domain | `TaskState`, `ImportItemOutcome`, `QuarantineReason`, `Availability`, `Liveness` enums | **High** |
| `app/server/domain/sidecar.py` | Backend domain | Parse `<phone>.json` sidecar → typed `Sidecar`/`Proxy` value objects | **High** |
| `app/server/domain/credential.py` | Backend domain | Read auth key out of Telethon `.session` (read-only, immutable mode) | **High** |
| `app/server/domain/phones.py` | Backend domain | Phone normalization/plausibility/masking, country resolution (E.164) | **High** |
| `app/server/domain/errors.py` | Backend domain | `ImportPathError`, `NotFoundError`, `LockedError`, `VaultError`, etc. | Medium |
| `app/server/infra/vault.py` | Backend storage | Atomic file copy/write, vault layout, quarantine storage, vault-inside check | **High** |
| `app/server/infra/secrets.py` | Backend security | Envelope encryption (`secret_box`) used for api_hash, 2FA, proxy password, canonical credential | **High** |
| `app/server/infra/db.py` | Backend DB | Engine, `session_scope`, `UtcDateTime`, SQLite pragmas | Medium |
| `app/server/api/deps.py` | Backend auth | `db_session`, `require_operator` (Host + cookie + CSRF) | **High** |
| `app/server/api/schemas.py` | Backend API | `ImportRequest`, `ImportPreviewOut`, `ImportSummary`, `ImportReportOut`, `ImportScanOut`, `TaskOut`, `QuarantineOut` | **High** |
| `app/server/api/errors.py` | Backend API | `AppError` → RFC 9457 problem+json, no stack traces | Medium |
| `app/server/services/proxies.py` | Backend service | SOCKS5 probe (preview + scheduled check), breaker, `check_all` | **High** (preview + post-import) |
| `app/server/services/verification.py` | Backend service | `verify_account` (proved sign-in), `build_credential`, leases | **High** (post-import scan) |
| `app/server/services/readiness.py` | Backend service | “Can it be sold now?” 6-check verdict shown in the report modal | Medium |
| `app/server/services/inventory.py` | Backend service | `record_verification`, `list_accounts` (import_id filter), stats | Medium |
| `app/server/services/audit.py` | Backend service | Append-only audit with recursive redaction | Medium |
| `app/server/jobs.py` | Backend scheduler | Periodic jobs (verify_sweep, check_proxies hourly, etc.) enqueued by worker tick | Low |
| `app/server/main.py` | Backend entry | App factory, lifespan (schema, leases, worker start), router registration | Medium |
| `app/server/cli.py` | Backend CLI | `cli import`, `doctor`, `serve` — a second (non-UI) import path | Low |
| `app/server/schema.py` | Backend DB | Auto-run Alembic migrations at startup | Low |
| `app/server/infra/telegram/gateway.py`, `telethon_gateway.py`, `fake.py` | Backend external | Telegram port, Telethon adapter, in-memory fake used by tests | Medium |
| `tests/test_importing.py` | Tests | 448 lines covering importer + preview + proxy probe + vault semantics | **High** (evidence) |
| `tests/test_the_whole_flow.py` | Tests | End-to-end: preview → import → verify → price → sell | **High** (evidence) |
| `tests/test_the_ui_reaches_the_backend.py` | Tests | Proves every `client.ts` call hits a real route with the right verb | Medium |
| `docs/WORKFLOWS.md` §3 | Docs | Specifies Workflow A (import) — useful for comparing intent vs implementation | Medium |

---

# 4. What I Understand About the Import System

This is an **“import = take delivery of Telegram accounts”** module, not a generic CSV/Excel importer. There is no file upload, no CSV, no drag-and-drop. The “file” being imported is a **folder path on the operator’s machine** — the output of an external registrator: one `.session` file (Telethon credential) + one `.json` sidecar (api_id/api_hash, 2FA, proxy, device fingerprint, registration metadata) per phone number.

The three user-facing moments, in order:

1. **Preview** — “what will this do?” without copying a byte.
2. **Import** — copy pairs into the vault, one transaction per pair, duplicates skipped, broken things quarantined, source folder never modified.
3. **Scan** — every new account is dialled (proof of sign-in) and its proxy exit is checked; the report modal fills in live.

Core business rules implemented (from `services/importing.py` docstring and code):

- **B1** — duplicates detected by phone *before any copy*; a normal outcome, never an error.
- **B2** — a pair is atomic; a half-pair is quarantined and auto-resolves when its other half arrives later.
- **B3** — nothing arrives sellable; everything lands `unverified`; only a proved sign-in promotes it.
- **B4** — country comes from the phone number (E.164), not the sidecar.
- **B20** — the source tree is never modified; the importer copies.
- **I7** — secrets never shown; phones masked; audit redacts at every depth.
- **I1/I8** — atomic file writes; audit written in the same transaction as the change.

---

# 5. Frontend Workflow Analysis

## 5.1 Entry point

- Route: **`/imports`** — `App.tsx` line 353: `<Route path="/imports" element={<ImportsPage />} />`.
- Navigation: left rail “System → Imports” (`App.tsx` line 90), `g t` keystroke shortcut, and Ctrl+K command palette action “Import a folder” (line 296).
- Dashboard onboarding “import” step links here too.

## 5.2 Component structure (actual)

```text
ImportsPage                        (features/imports/ImportsPage.tsx)
 ├── Page / PageHeader / PageFill            (shared ui.tsx)
 ├── Panel "Take delivery"
 │    ├── Field "Folder" (text input, path)          → state: path
 │    ├── Field "Note (optional)"                    → state: note
 │    ├── Button Preview                             → scan.mutate()
 │    ├── Button Import (primary)                    → start.mutate()
 │    ├── Checkbox "Verify each new account after import"  → verifyAfter
 │    ├── Checkbox "Check the proxy exits"                 → checkProxies
 │    ├── Callout (running / problem / task dead)
 │    └── PreviewSummary (when preview && !running)
 │         └── per-item table + ExitCell + country flags + status pills
 ├── Panel (Tabs)
 │    ├── Tab "History" → DataTable<ImportSummary>   (columns: When, Source, Found, Imported, Already held, Quarantined, Resolved)
 │    │      actions: "Report" → openReport(row.id); onRowClick → openReport
 │    └── Tab "Quarantine" → DataTable<QuarantineItem> (Reason, File, Number, Note, When)
 └── ImportReportModal (when report !== null)
      ├── Tile counts (Found / Imported / Already held / Quarantined)
      ├── Callouts (orphans resolved, nothing new, warnings, reconciles)
      ├── Health scan section  (useQuery api.importScan, poll 1500ms)
      │    ├── Progress bar (checked/total)
      │    ├── Outcomes (alive/dead/banned/cloud password/unreachable/waiting)
      │    ├── Proxies list
      │    └── AdmissionVerdict (readiness blockers)
      ├── "Scan again" button → rescan.mutate() (POST /imports/{id}/rescan)
      ├── Segmented per-file filter (All/Imported/Duplicates/Quarantined)
      ├── Per-file table
      └── Footer: View quarantine / Open these accounts → /inventory?import={id} / Done
```

## 5.3 User actions and their exact wiring

### Action A — Preview a folder

```
User types path (or presses Enter when path set, not running, not scanning)
   → onChange: setPath(value)                       ImportsPage.tsx:303
   → onKeyDown Enter → scan.mutate()                ImportsPage.tsx:304
   → Button Preview onClick → scan.mutate()         ImportsPage.tsx:313
   → useMutation scan: mutationFn = () => api.importPreview(path)
   → POST /api/v1/imports/preview {source_path}
   → onSuccess: setProblem(null); setPreview(result)
   → onError: setPreview(null); setProblem(error)
   → UI: PreviewSummary renders tiles + table; "stale" if path changed
```

Validation client-side: Preview button `disabled={!path || running}`; Import button `disabled={!path}` (and `loading` disables while `start.isPending || running`).

### Action B — Start an import

```
Button Import → start.mutate()                      ImportsPage.tsx:317-326
   → mutationFn: () => api.startImport(path, note||undefined, {verify_after, check_proxies})
   → POST /api/v1/imports {source_path, note, verify_after, check_proxies}
   → onSuccess: setProblem(null); setPreview(null); setTaskId(task.id)
   → onError: setProblem(error)
```

### Action C — Task polling until done

```
task = useQuery(["task", taskId], () => api.task(taskId), enabled: taskId !== null,
                refetchInterval: done/failed/dead ? false : 700)    ImportsPage.tsx:125-131
```

While running (`running = taskId !== null && task.data?.state !== "done"`): Import button shows “Importing” + spinner (via `loading={start.isPending || running}`), Preview button disabled, static info callout shown.

### Action D — On task done → open report

```
useEffect on task.data                                       ImportsPage.tsx:133-159
  if state === "done" && result?.import_id:
     api.importReport(import_id)
     → setReport(loaded); setTaskId(null)
     → invalidate ["imports","quarantine","accounts","account-stats","notifications","onboarding"]
     → toast.success("Import finished", "X imported · Y already held · Z quarantined")
```

### Action E — View history / open a report

```
imports = useQuery(["imports"], api.imports)               ImportsPage.tsx:99
DataTable onRowClick={(row) => openReport(row.id)}         ImportsPage.tsx:378
actions: "Report" button → openReport(row.id)
openReport = useOpenReport(setReport)                      ImportsPage.tsx:72-81
   → api.importReport(id) → setReport; catch → toast.error
```

### Action F — Report modal: watch the health scan

```
scan = useQuery(["import-scan", report.import_id], () => api.importScan(report.import_id),
                refetchInterval: (q) => q.state.data?.done ? false : 1500)   ImportsPage.tsx:680-684
UI shows spinner while !scanData.done; Progress checked/total; outcomes; proxies; readiness blockers
```

### Action G — Scan again

```
rescan = useMutation(() => api.importRescan(report.import_id))  ImportsPage.tsx:686-693
   → POST /api/v1/imports/{id}/rescan → invalidate ["import-scan", id] → toast
```

### Action H — View quarantine / open imported accounts

```
"View quarantine" → onClose() + onViewQuarantine() → setTab("quarantine")
"Open these accounts" → navigate(`/inventory?import=${report.import_id}`)
   → InventoryPage reads params.get("import") → api.accounts({import_id: N})   InventoryPage.tsx:125,261
```

### Actions that do **not** exist

- No drag-and-drop, no file picker (typed path only).
- No cancel-import button/endpoint.
- No per-pair “retry” button (retry = re-run the folder; task-level retry is automatic, max 3).
- No download-errors/CSV export for import results (CSV export exists only for inventory).
- No remove/delete of uploaded files (N/A — source folder is never modified by design).

---

# 6. Backend Workflow Analysis

## 6.1 Endpoint table (all import-related)

| Method | Endpoint | Handler (`api/routes/imports.py`) | Service | DB actions | Response |
| --- | --- | --- | --- | --- | --- |
| POST | `/api/v1/imports/preview` | `preview_import` | `validate_source` → `importing.preview()` | Read: `Account`, `QuarantineItem`; parse sidecar/session; probe proxies (no writes) | `ImportPreviewOut` (200) |
| POST | `/api/v1/imports` | `start_import` | `validate_source` → `worker.enqueue("import_path")` | Insert `Task` (pending); audit `import.requested` | `TaskOut` (202) |
| GET | `/api/v1/imports` | `list_imports` | — | Read `ImportRun` (desc, limit ≤200) | `list[ImportSummary]` |
| GET | `/api/v1/imports/{id}/report` | `import_report` | — | Read `ImportRun` + `ImportItem` (ordered) | `ImportReportOut` |
| GET | `/api/v1/imports/{id}/scan` | `import_scan` | `scan_status()` | Read `Account`, `Task`, `Proxy`, `ImportItem`; `readiness.summarise()` | `ImportScanOut` |
| POST | `/api/v1/imports/{id}/rescan` | `import_rescan` | `schedule_scan(rerun=True)` | Insert `verify_account` tasks (no idempotency key) + `check_proxies` task; audit | `{"verify_queued": N, "proxy_check": 1}` (202) |
| GET | `/api/v1/quarantine` | `list_quarantine` | — | Read `QuarantineItem` (filter reason / resolved) | `list[QuarantineOut]` |
| GET | `/api/v1/tasks/{id}` | `get_task` | — | Read `Task` | `TaskOut` |

## 6.2 Per-endpoint execution details

### POST `/imports/preview`
1. `require_operator`: Host must be loopback (unless `allow_remote`), session cookie valid (`auth.touch`), and because it’s a mutation, `X-Requested-With: tg-sell` header must match (`api/deps.py:64-73`).
2. `ImportPreviewRequest` validates `source_path` non-empty (`schemas.py:198`).
3. `validate_source` (`importing.py:527-548`): strip → expanduser → `resolve(strict=True)` → must be a directory → must not be inside the vault/data dir → must be inside `import_allowed_roots` when that allow-list is set.
4. `preview()` (`importing.py:170-226`):
   - `scan()` groups files by stem, pairs `.session`/`.json`, flags legacy markers, warns on unrelated files.
   - For each candidate: `_preview_one()` checks phone plausibility, orphan-completion against open quarantine, duplicate against non-deleted `Account`, parses sidecar JSON, `read_credential()` on the session, resolves country, and classifies `new / duplicate / resolves_orphan / orphan / unreadable / incomplete / legacy`.
   - `_attach_proxy_health()` probes each distinct exit once (ThreadPool, ≤8 workers) through `services/proxies.probe_many()` and attaches `proxy_code/detail/label`; credentials never leave the server.
5. Response: `ImportPreviewOut` with counts, by_country, warnings, and per-item rows (masked phones).

### POST `/imports`
1. Same auth/CSRF/validation as above; `ImportRequest` defaults `verify_after=True`, `check_proxies=True` (`schemas.py:189-196`).
2. `validate_source` fails fast **before** a task exists.
3. `worker.enqueue(session, "import_path", {...})` inserts a `Task` row (state `pending`, `next_run_at=now`) and flushes.
4. Audit row `import.requested` written in the same transaction.
5. Returns `TaskOut` with **202**.

### Worker: `import_path` handler (`worker.py:93-118`)
1. `claim_one()` (`worker.py:316-352`): picks oldest due task; skips tasks whose `account_id` is leased by another live task (B23); marks `LEASED`, `attempts += 1`.
2. `_import_path` re-runs `validate_source` (path may have vanished between API and worker), then `Importer().run()`.
3. `Importer.run()` (`importing.py:557-660`):
   - Creates `ImportRun` (source_path, source_kind="folder", operator_note) + `import.started` audit.
   - For each candidate: **its own `session_scope()` transaction** → `_process()`.
   - `_process()` (`importing.py:663-876`):
     - quarantines legacy markers;
     - non-plausible phone → quarantine + `ImportItem(quarantined)`;
     - half-pair → look for open orphan of the complementary kind → if held on disk, auto-resolve; else quarantine the present half + `ImportItem(quarantined)`;
     - duplicate check **before copy** → `ImportItem(duplicate)`;
     - bad sidecar JSON → quarantine both halves + `ImportItem(quarantined)`;
     - sidecar missing api_id/api_hash → quarantine both halves (undialable) + `ImportItem(quarantined)`;
     - unreadable session → quarantine both + `ImportItem(quarantined)`;
     - good pair → `Vault.store_pair()` (atomic copies) → `secret_box.encrypt_json` canonical credential → `_create_account()` (country resolution, proxy upsert, `Account` with `availability=UNVERIFIED`, encrypted api_hash/2FA) → `AccountEvent(IMPORTED)` → mark resolved orphans → `ImportItem(imported|resolved)`.
   - Per-item defensive `except`: quarantine + `ImportItem(quarantined, "unexpected failure")` — a failure at pair 24 leaves 23 imported.
   - After all candidates: update `ImportRun` counts + `finished_at`, `import.finished` audit, reconciliation warning if `found != imported + duplicates + quarantined`.
4. Back in `_import_path`: if `(verify or proxies) and report.imported` → `schedule_scan()`:
   - for each new, non-deleted, non-SOLD account: `enqueue("verify_account", {phone, import_id}, account_id=..., idempotency_key="verify:import:{import_id}:{phone}")` — first scan idempotent per account;
   - `enqueue("check_proxies", {"import_id": import_id})` (one task);
   - audit `import.scan_scheduled`.
5. Task result dict (`import_id`, counts, `verify_queued`, `proxy_check`) is stored on the `Task` row and state → `DONE`.

### Worker: `verify_account` (`worker.py:140-151` → `services/verification.py`)
- Lease per account (120s), `build_credential` (decrypts api_hash/proxy password), gateway `whoami()`.
- Outcome map: `alive→sellable`, `dead/banned→quarantined`, `needs_2fa→locked_2fa`; `unreachable` never demotes, records `verify_result=unreachable`, retries via task backoff.
- Writes `Account.liveness/availability/verify_result/last_verified_at` + `AccountEvent(VERIFIED)` + audit.

### Worker: `check_proxies` (`worker.py:197-206`)
- **Ignores its payload** and calls `proxies.check_all(session)` — checks every `Proxy` row in the DB, not just the import’s exits. (See §14.)

### GET `/imports/{id}/report`
- 404 if no run; builds `by_country` from imported/resolved items; appends `run.error` (dead code — never written), reconciliation warning, “nothing new” warning; computes `duration_ms`; masks phones in items; returns `reconciles`.

### GET `/imports/{id}/scan`
- `scan_status()` (`importing.py:425-524`): lists import’s accounts; counts pending `verify_account` tasks; counts checked = accounts with `verify_result`; builds proxy rows (health); duplicates/quarantined/sellable counts; `availability` counter; `readiness.summarise()`; `done = len(accounts)==0 or (pending==0 and checked==len(accounts))`.

---

# 7. End-to-End Data Flow

## 7.1 The happy path (preview → import → report → verification)

```text
USER INPUT: "D:\SB Pro\TG AC - Session & Json"
   ↓
Frontend state: path (useState)
   ↓
Validation (client): path non-empty, not running            ImportsPage.tsx:304,313
   ↓
Request payload (Preview): {"source_path": "D:\SB Pro\..."}
   ↓
POST /api/v1/imports/preview   (X-Requested-With: tg-sell + session cookie)
   ↓
Backend validation: validate_source() → resolved Path (dir, outside vault, allowed root)
   ↓
Business logic: importing.preview() → scan + classify + DB dup/orphan check + proxy probe
   ↓
Database: SELECT Account, QuarantineItem (no writes)
   ↓
Response: ImportPreviewOut {found, new, duplicates, orphans, unreadable, incomplete,
                           proxy_failing, legacy, by_country, warnings, items[]}
   ↓
Frontend state: setPreview(result) → PreviewSummary table
   ↓
USER ACTION: click "Import 31 new"
   ↓
Request payload (Import): {"source_path","note","verify_after":true,"check_proxies":true}
   ↓
POST /api/v1/imports  → 202 {"id": 17, "kind":"import_path","state":"pending",...}
   ↓
Backend: worker.enqueue → Task row (pending)
   ↓
Frontend state: setTaskId(17) → poll GET /api/v1/tasks/17 every 700ms
   ↓
Worker: claim_one() → LEASED → _import_path → Importer().run()
   │    per pair: ImportRun + ImportItem + Account + Proxy + QuarantineItem (one tx each)
   │    → ImportRun.finished_at + counts
   │    → schedule_scan → Tasks: verify_account×N, check_proxies×1
   │    → Task(17).result = {import_id, found, imported, duplicates_skipped, quarantined,
   │                         orphans_resolved, duration_ms, verify_queued, proxy_check}
   │    → Task(17).state = "done"
   ↓
Frontend: task.data.state === "done" && result.import_id
   → GET /api/v1/imports/17/report → setReport(...), setTaskId(null)
   → invalidate imports/quarantine/accounts/notifications/onboarding
   → toast "Import finished — 28 imported · 2 already held"
   ↓
Report modal: GET /api/v1/imports/17/scan every 1.5s
   ← verify_account workers update Account.liveness/availability/verify_result
   ← check_proxies updates Proxy.health
   → scan_status: checked/total, outcomes, proxies, readiness → done=true
   ↓
UI: Progress 31/31, outcomes (alive/dead/banned/2FA/unreachable), AdmissionVerdict,
    "Open these accounts" → /inventory?import=17
```

## 7.2 Actual request/response shapes

**Import request**
```json
{ "source_path": "D:\\SB Pro\\...", "note": "delivery 19 Aug", "verify_after": true, "check_proxies": true }
```

**Import response (202)**
```json
{ "id": 17, "kind": "import_path", "state": "pending", "attempts": 0,
  "last_error": null, "result": null, "created_at": "...", "updated_at": "..." }
```

**Report response**
```json
{ "import_id": 17, "source_path": "...", "found": 31, "imported": 28,
  "duplicates_skipped": 2, "quarantined": 1, "orphans_resolved": 0,
  "duration_ms": 1234, "by_country": {"es": 28}, "warnings": [],
  "items": [{"phone_masked":"34643…514","outcome":"imported","detail":"imported","country_iso":"es"}],
  "reconciles": true }
```

---

# 8. Import Features Inventory

| # | Feature | Description | Frontend | Backend | Integration | Status | Evidence |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Folder path input | Operator types a local folder path | ✅ | N/A | N/A | 🟢 Working | `ImportsPage.tsx:299-306` |
| 2 | Preview scan | Classify folder without copying | ✅ | ✅ | ✅ | 🟢 Working | `api.importPreview` → `routes/imports.py:38` → `importing.preview()`; tested `test_importing.py` |
| 3 | Preview proxy probe | Probe SOCKS5 exits during preview | ✅ (display) | ✅ | ✅ | 🟢 Working (but always-on, see §14) | `_attach_proxy_health`, `proxies.probe_many`; test lines 356-387 |
| 4 | Duplicate detection | Skip numbers already in inventory, before copy | ✅ (preview+report) | ✅ | ✅ | 🟢 Working | `_preview_one`/`_process` duplicate path; tests 63-95 |
| 5 | Orphan quarantine | Half-pairs quarantined and visible | ✅ | ✅ | ✅ | 🟢 Working | tests 97-115 |
| 6 | Orphan auto-resolution | Later import completes an orphan pair | ✅ (preview "completes orphan") | ✅ | ✅ | 🟢 Working | tests 117-135 |
| 7 | Bad sidecar/session quarantine | Unreadable pairs quarantined, not imported | ✅ | ✅ | ✅ | 🟢 Working | tests 138-163 |
| 8 | Incomplete sidecar detection | Missing api_id/api_hash ⇒ quarantined | ✅ (preview tile) | ✅ | ✅ | 🟢 Working | tests 294-336 |
| 9 | Legacy marker quarantine | `.dead_session`/`.code_hash` quarantined as evidence | ✅ (preview legacy) | ✅ | ✅ | 🟢 Working | tests 250-262 |
| 10 | Start import | Enqueue durable `import_path` task | ✅ | ✅ | ✅ | 🟢 Working | `ImportsPage.tsx:114-122`, `routes/imports.py:81`, `worker.py:93` |
| 11 | Per-pair transaction safety | Failure at pair 24 leaves 23 imported | N/A | ✅ | N/A | 🟢 Working | `importing.py:585-598`; defensive handler |
| 12 | Secrets encrypted at rest | api_hash, 2FA, proxy password, canonical credential | N/A | ✅ | N/A | 🟢 Working | tests 177-219 |
| 13 | Proxy dedup | One `Proxy` row per kind/host/port/user | N/A | ✅ | N/A | 🟢 Working | tests 221-232 |
| 14 | Country from number | E.164 resolution, sidecar only as fallback | ✅ (flags) | ✅ | ✅ | 🟢 Working | tests 29-48 |
| 15 | Import history list | Table of past runs | ✅ | ✅ | ✅ | 🟢 Working | `routes/imports.py:138`, `ImportsPage.tsx:369-396` |
| 16 | Import report modal | Counts + per-file outcomes | ✅ | ✅ | ✅ | 🟢 Working | `routes/imports.py:150`, `ImportsPage.tsx:664-919` |
| 17 | Post-import health scan progress | Poll verification progress in report modal | ✅ | ✅ | ✅ | 🟢 Working (with verify_after=true) | `scan_status`, `ImportsPage.tsx:680-684` |
| 18 | Post-import verification queueing | One `verify_account` task per new account | N/A | ✅ | ✅ | 🟢 Working | `schedule_scan`, `worker.py:140`; whole-flow test |
| 19 | Post-import proxy check | Queue one `check_proxies` task | N/A | 🟡 | ✅ | 🟡 Partial — payload `import_id` ignored; checks all proxies | `worker.py:197-206` |
| 20 | Rescan | Re-queue verification + proxy check for an import | ✅ | ✅ | ✅ | 🟢 Working | `routes/imports.py:126`, `ImportsPage.tsx:686` |
| 21 | Quarantine list | Open quarantine items with reason/file/number | ✅ | ✅ | ✅ | 🟢 Working | `routes/imports.py:205`, `ImportsPage.tsx:397-415` |
| 22 | Open imported accounts | Navigate to inventory filtered by import | ✅ | ✅ | ✅ | 🟢 Working | `ImportsPage.tsx:737`, `InventoryPage.tsx:125` |
| 23 | Live per-pair progress | Live counter during import | ⚪ (only spinner) | 🟠 (param exists, unused) | ❌ | 🟡 Not connected | `Importer.run(progress=...)` never passed; docs §3 promise “live counter” |
| 24 | Cancel import | Stop an in-flight import | ⚪ | ⚪ | ⚪ | ⚪ Not implemented | No cancel endpoint/state |
| 25 | Retry a failed import item | Per-item retry button | ⚪ | N/A | N/A | ⚪ Not implemented | Re-run whole folder is the mechanism |
| 26 | Download import errors | Export failed/quarantined rows | ⚪ | ⚪ | ⚪ | ⚪ Not implemented | Only inventory CSV export exists |
| 27 | Drag-and-drop / file picker | Upload UI | ⚪ | N/A | N/A | ⚪ Not implemented (by design — folder path only) | README/UI copy |
| 28 | Import failure recorded on ImportRun | `ImportRun.error` set on fatal failure | ⚪ | 🟠 | ❌ | 🔴 Dead code path | `run.error` read at `routes/imports.py:170` but never written |
| 29 | Idempotent first verification | Re-run of same import task cannot double-queue | N/A | ✅ | N/A | 🟢 Working | `idempotency_key` in `schedule_scan` |

---

# 9. Feature Functionality Verification Table

| Feature | UI | Handler | API | Backend | DB | Response | UI Update | Final Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Folder path input | ✅ | ✅ | N/A | N/A | N/A | N/A | ✅ | 🟢 Working |
| Preview scan | ✅ | ✅ | ✅ | ✅ | ✅ (read) | ✅ | ✅ | 🟢 Working |
| Preview proxy probe | ✅ | ✅ | ✅ | ✅ | ✅ (read) | ✅ | ✅ | 🟢 Working |
| Duplicate detection | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | 🟢 Working |
| Orphan quarantine | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | 🟢 Working |
| Orphan auto-resolution | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | 🟢 Working |
| Bad sidecar/session quarantine | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | 🟢 Working |
| Incomplete sidecar | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | 🟢 Working |
| Legacy marker | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | 🟢 Working |
| Start import | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ (202) | ✅ (task polling) | 🟢 Working |
| Import history | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | 🟢 Working |
| Report modal | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | 🟢 Working |
| Health scan progress (verify on) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | 🟢 Working |
| Health scan progress (verify off) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ❌ (infinite spinner) | 🔴 Broken edge case |
| Post-import verification | N/A | N/A | ✅ | ✅ | ✅ | ✅ | ✅ | 🟢 Working |
| Post-import proxy check | N/A | N/A | ✅ | ✅ | ✅ | ✅ | ✅ | 🟡 Partial (unscoped) |
| Rescan | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | 🟢 Working |
| Quarantine list | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | 🟢 Working |
| Open imported accounts | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | 🟢 Working |
| Live per-pair progress | ⚪ (static callout) | N/A | N/A | 🟠 (`progress` param unused) | N/A | N/A | ⚪ | 🟡 Not connected |
| Cancel import | ⚪ | ⚪ | ⚪ | ⚪ | ⚪ | ⚪ | ⚪ | ⚪ Not implemented |
| Import failure recorded on ImportRun | ⚪ | ⚪ | ⚪ | 🟠 (`run.error` read, never written) | ✅ (column exists) | ⚪ | ⚪ | 🔴 Broken (dead code) |

---

# 10. Import State Machine

## 10.1 Task states (`domain/states.py: TaskState`)

```text
            enqueue()
                │
                ▼
            PENDING ──claim_one()──► LEASED
                ▲                      │
                │ failure (attempts < max)  │ success
                │ backoff 2^attempts (≤60s) │
                │ (or LockedError: defer 60s, ▼
                │  attempt not counted)    DONE
                │
                │ failure at attempts >= max (3)
                └──────────────────────► DEAD
```

| State | Created by | Updated by | Stored where | Frontend display | Valid transitions |
| --- | --- | --- | --- | --- | --- |
| `pending` | `worker.enqueue` | worker `claim_one`, failure handler | `tasks.state` | (nothing explicit; task query sees it) | → `leased` |
| `leased` | worker `claim_one` | success/failure/locked handlers | `tasks.state` | Import button “Importing” (via `running`) | → `done`, → `pending` (retry/defer), → `dead` |
| `done` | worker success handler | — | `tasks.state` | triggers report fetch | terminal (for this task) |
| `failed` | **never used by worker** | — | (enum exists) | frontend checks for it in refetch interval | — |
| `dead` | worker failure handler (max attempts) or no-handler | — | `tasks.state` | red callout with `last_error` | terminal |

> Note: `TaskState.FAILED` is defined but never assigned anywhere (`grep` shows only PENDING/LEASED/DONE/DEAD in `worker.py`). Frontend polling treats `failed` as terminal; backend never produces it. Cosmetic inconsistency, not a bug.

## 10.2 ImportRun lifecycle (implicit — no status column)

```text
POST /imports → Task(pending)
     │
     ▼ worker
ImportRun created (started_at=now, counts=0, finished_at=NULL)   ← "running" is implicit
     │
     ├── per pair → ImportItem + Account/QuarantineItem
     │
     ▼ success
ImportRun counts updated, finished_at=now                        ← "completed" is implicit
     │
     ▼ (verify_after=true)
verify_account/check_proxies Tasks → Account.liveness/availability changes
     │
     ▼
scan_status.done = true (report modal)
```

**Missing transition:** if `Importer.run()` raises fatally (e.g., `validate_source` fails inside the worker, or `scan()` raises), the task goes `dead` after retries, but `ImportRun` is left with `finished_at=NULL`, `found_pairs=0`, `error=NULL` forever. There is no explicit “import failed” state and no code sets `ImportRun.error`. The report endpoint’s `if run.error` branch (`routes/imports.py:170`) can therefore never fire.

## 10.3 ImportItemOutcome

```text
imported · duplicate · quarantined · resolved
```

`resolved` counts as “imported” in the run totals (`report.imported += 1`, `orphans_resolved += 1`).

## 10.4 Account availability (import-relevant transitions)

```text
(unverified, liveness=unknown)          — created by Importer._create_account (B3)
        │  verify_account
        ├── alive  → sellable  (or held if a hold applies)
        ├── dead   → quarantined
        ├── banned → quarantined
        ├── needs_2fa → locked_2fa
        └── unreachable → unchanged (verify_result=unreachable, never demoted)
```

## 10.5 QuarantineItem lifecycle

```text
open (resolved_at=NULL)
   │  later import supplies missing half (B2)
   ▼
resolved (resolved_at=now, resolved_by_import_id=N)
```

---

# 11. Database Analysis

## 11.1 Tables/models involved

| Table/Model | Purpose | Key fields | Relationships | Used by |
| --- | --- | --- | --- | --- |
| `imports` (`ImportRun`) | One folder import; provenance for accounts | id, source_path, source_kind, started_at, finished_at, found_pairs, imported, duplicates_skipped, quarantined, orphans_resolved, operator_note, error | has many `ImportItem`; referenced by `Account.import_id`, `QuarantineItem.import_id` | importing service, routes, CLI |
| `import_items` (`ImportItem`) | One line per artefact in a report | id, import_id FK, phone, outcome (enum CHECK), detail, country_iso, created_at | belongs to ImportRun | report endpoint, scan_status |
| `quarantine_items` (`QuarantineItem`) | Broken artefacts, visible and resolvable | id, import_id FK (SET NULL), reason (enum), phone, filename, stored_path, source_path, note, created_at, resolved_at, resolved_by_import_id | none | quarantine list, orphan resolution, stats |
| `accounts` (`Account`) | Inventory; identity = phone | phone unique, telegram_user_id, names, liveness, availability, country_iso/source, import_id FK, proxy_id FK, vault_path, api_id, api_hash_enc, device_fingerprint, twofa_present/password_enc, verify_result, last_verified_at, lease fields, timestamps | events (AccountEvent), proxy | importer, verification, inventory, readiness |
| `proxies` (`Proxy`) | Deduplicated exits from sidecars | kind, host, port, username, password_enc, rdns, health, last_code/detail, fail/success counts | has many accounts | importer upsert, proxies service, scan_status |
| `tasks` (`Task`) | Durable queue | kind, payload JSON, state (enum), attempts/max_attempts, next_run_at, lease_owner/until, idempotency_key unique, account_id, last_error, result JSON | none | worker, routes/imports (task lookup) |
| `audit_events` | Append-only audit | actor, action, entity_type/id, before/after JSON (redacted) | none | audit service, all import events |
| `account_events` | Account’s own history | account_id FK, kind (enum), from_state, to_state, actor, detail JSON | belongs to Account | importer (IMPORTED), verification (VERIFIED) |
| `settings` | App state, job timestamps, wrapped vault key | key PK, value JSON | none | auth, jobs |

## 11.2 Data flow through the DB (actual)

```text
Import request
   ↓
tasks: INSERT Task(kind=import_path, state=pending)
   ↓ (worker)
imports: INSERT ImportRun (started_at)
audit_events: INSERT import.started
   ↓ (per pair)
import_items: INSERT (outcome=imported|duplicate|quarantined|resolved)
quarantine_items: INSERT (bad/half pairs, legacy markers)  [files copied to data/quarantine/<reason>/]
accounts: INSERT (availability=unverified, liveness=unknown, encrypted secrets)  [files copied to data/vault/accounts/<phone>/]
proxies: SELECT-or-INSERT (dedup by kind/host/port/username)
account_events: INSERT IMPORTED
   ↓ (run end)
imports: UPDATE counts + finished_at
audit_events: INSERT import.finished
   ↓ (schedule_scan)
tasks: INSERT verify_account × N (idempotency_key=verify:import:{id}:{phone}, account_id set)
tasks: INSERT check_proxies × 1 (payload {import_id})
   ↓ (verification)
accounts: UPDATE liveness/availability/verify_result/last_verified_at
account_events: INSERT VERIFIED
proxies: UPDATE health/last_code/last_detail/fail_count
audit_events: INSERT account.verified.*
   ↓ (report modal)
reads imports + import_items + accounts + tasks + proxies (+ buyer prices for readiness)
```

---

# 12. Error Handling & Edge Cases

| Scenario | Handled? | Frontend behavior | Backend behavior | Data safety | Recommendation |
| --- | --- | --- | --- | --- | --- |
| Empty/missing folder | ✅ | `problemDetail` in red callout (`import.path_invalid`) | `validate_source` raises `ImportPathError` 422 | Safe | — |
| Path is a file | ✅ | Same | `ImportPathError("must be a folder")` | Safe | — |
| Path inside vault | ✅ | Same | `ImportPathError("Refusing to import the vault into itself")` | Safe | — |
| Path outside allowed roots | ✅ | Same | `ImportPathError` when `TGSELL_IMPORT_ALLOWED_ROOTS` set | Safe | Ship a default allow-list? Empty = any readable path. |
| Invalid sidecar JSON | ✅ | Preview “unreadable”; import quarantines | both halves quarantined + ImportItem | Safe (nothing copied to vault) | — |
| Unreadable session file | ✅ | Preview “unreadable”; import quarantines | both halves quarantined | Safe | — |
| Sidecar missing api_id/api_hash | ✅ | Preview “incomplete”; import quarantines | both halves quarantined (undialable) | Safe | — |
| Legacy marker files | ✅ | Preview “legacy”; quarantined | quarantined as evidence | Safe | — |
| Duplicate phone | ✅ | Preview “already held”; import skips before copy | `ImportItem(duplicate)` | Safe; existing vault files untouched (tested) | — |
| Pair 24 of 100 fails | ✅ | (no per-pair UI during run) | per-pair try/except → that pair quarantined; run continues | 23 imported committed | — |
| Worker crash mid-import | ✅ | task stays `leased`; on restart leases reclaimed | `recover_stale_leases()` on startup; per-pair commits mean partial import is real inventory | Partial import recorded; re-run is safe | — |
| Vault locked during import | ✅ | task query keeps polling; error surfaces on dead | `LockedError` deferred 60s, attempts not counted, gives up after 1 day | Safe | — |
| Vault locked during verification | ✅ | scan keeps showing pending | same deferral logic | Accounts stay `unverified` | — |
| Task fails 3× | ✅ | red callout `task.data.last_error` | state=dead, `last_error` set | ImportRun may be left unfinished with **no error** (see §14) | Set `ImportRun.error` in the worker failure path |
| Network failure (proxy) during verify | ✅ | outcome “unreachable”, “scan again” offered | never demotes; `verify_result=unreachable`; task retried | Safe | — |
| User refreshes during import | 🟡 | taskId lost; import continues in worker, but page won’t auto-open report; history won’t auto-refresh | durable task keeps running | Safe | Poll `/imports` list while an import is likely in-flight, or persist taskId in URL |
| User starts multiple imports | 🟡 | blocked while `running` (button disabled via `loading`); after refresh no guard | backend has no concurrent-import guard; duplicates make second run mostly harmless (B1) | Safe by design | Optional: refuse a second `import_path` while one is pending/leased |
| User closes browser | ✅ | — | task durable in DB; completes | Safe | — |
| Cancel import | ❌ | no button | no endpoint; `Task` has no cancel state | n/a | Implement cancel = mark task dead + leave partial import as-is |
| Retry a failed import item | 🟡 | no per-item button | whole-folder re-run is the intended retry (B1) | Safe | Document in UI copy (already implied) |
| Import report read fails after done | ✅ | toast “finished, but report could not be read” | — | Safe | — |
| Preview with many distinct proxies | 🟡 | request blocks; probes ≤8 concurrent, 6s timeout | synchronous in HTTP request | Safe | Make proxy probe optional or time-boxed per preview |
| `verify_after=false` | 🔴 | report modal: infinite spinner “0 of N checked” | scan_status `done` never true | Safe but bad UX | Fix `done` computation (§16 P0) |
| Negative `limit` on `/imports` | 🟡 | N/A | `min(limit,200)` with negative → SQLite LIMIT -1 = unlimited | Safe | Validate `limit ≥ 1` |

---

# 13. Security Review

| Security area | Current implementation | Risk level | Problem | Recommendation |
| --- | --- | --- | --- | --- |
| Authentication | All import endpoints behind `require_operator`: valid in-memory session cookie | 🟢 Good | — | — |
| Authorization | Single operator role; role seam exists (`require_role`) but unused | 🟢 Good | — | — |
| CSRF | Mutations require `X-Requested-With: tg-sell` + Host must be loopback (unless `allow_remote`) | 🟢 Good | — | — |
| DNS rebinding | Host header check against `127.0.0.1/localhost/[::1]` | 🟢 Good | — | — |
| Path traversal (source) | `resolve(strict=True)`, must be dir, vault-inside refused, optional allowed roots | 🟢 Good | Empty `import_allowed_roots` = any readable path outside vault | Ship with a sensible default or require explicit config |
| File type validation | Only `.session`/`.json` paired by stem processed; `.session` opened read-only via SQLite `immutable` URI; sidecar parsed as JSON | 🟢 Good | — | — |
| File size limits | None | 🟡 Low | A malicious multi-GB “.session/.json” could exhaust disk during copy or probe | Add size cap (e.g., 50 MB/session, 1 MB/sidecar) |
| Malicious session file | Opened with `mode=ro&immutable=1`; auth key length checked (256B) | 🟢 Good | — | — |
| Secrets at rest | api_hash, 2FA, proxy password, canonical credential all encrypted (AES-256-GCM, per-row AAD) | 🟢 Good | Session files themselves are plaintext on disk (documented trade-off) | — |
| Secrets in transit/UI | Preview/report/scan expose only masked phones, host:port proxy labels, `has_credentials` booleans | 🟢 Good | — | — |
| Audit redaction | Recursive redaction of api_hash/twofa/password/auth_key/passphrase at every depth | 🟢 Good | — | — |
| Error information leakage | RFC 9457 problems, correlation id, no stack traces in responses | 🟢 Good | Worker `last_error = str(exc)` is returned via `GET /tasks/{id}` and rendered by UI; could contain local paths (acceptable) but keep an eye on exception strings | Truncate/sanitize `last_error` |
| SQL injection | SQLAlchemy ORM + bound parameters throughout; no string-built SQL in import paths | 🟢 Good | — | — |
| Rate limiting | None (local loopback desktop app; failed unlock limited to 5) | 🟡 Low | A hostile local page could spam import requests (CSRF header mitigates) | Acceptable for desktop; revisit if `allow_remote` is ever enabled |
| Duplicate request protection | `enqueue` idempotency keys for verification tasks; no idempotency for `import_path` | 🟡 Low | Double-click is UI-blocked; a refresh could enqueue a second import (safe by B1) | Optional idempotency key on import start |
| Import history/results access | Same operator session; no multi-tenancy | 🟢 Good | — | — |
| Logging of secrets | Structured logs never include secrets; audit redacts | 🟢 Good | — | — |

---

# 14. Broken or Disconnected Workflows

## 🔴 B1 — `ImportRun.error` is dead code; failed imports leave a forever-unfinished row

```text
routes/imports.py:170   if run.error: warnings.append(run.error)
```

`grep` across the backend shows **no code ever writes `ImportRun.error`**. `services/importing.py` writes counts and `finished_at` only on success; `worker.py` stores the exception on the `Task.last_error`, not on the `ImportRun`.

**Consequence:** if `Importer.run()` fails fatally (e.g., source folder deleted between API validation and worker execution), the task goes `dead` with a `last_error`, but the import row stays `found_pairs=0, finished_at=NULL, error=NULL` forever. Opening its “report” shows `found=0`, `reconciles=true` (0 == 0+0+0), and “Nothing new arrived” — misleading. The UI does show the task’s `last_error` callout only while the dead task is the current `taskId`; after navigation away, the failed import in history looks like an empty successful import.

**Affected files:** `app/server/services/importing.py`, `app/server/worker.py`, `app/server/api/routes/imports.py:170`, `app/server/infra/models.py:131`.

## 🔴 B2 — Health scan never completes when `verify_after=false`

```text
services/importing.py:523
done: len(accounts) == 0 or (pending == 0 and checked == len(accounts))
```

`checked` counts accounts with `verify_result`. With `verify_after=false`, `schedule_scan` enqueues **no** `verify_account` tasks, so `checked` stays `0`, `pending` stays `0`, and `done` is `False` forever for any non-empty import.

**Consequence:** `ImportReportModal` (`ImportsPage.tsx:683`) polls `GET /imports/{id}/scan` every 1.5 s indefinitely, shows a spinner and “0 of N checked · 0 waiting” forever. Only cosmetic, but it is a permanent, user-visible stuck state reachable from a first-class checkbox.

**Affected files:** `services/importing.py:505-524`, `ImportsPage.tsx:680-684`.

## 🟠 B3 — Post-import `check_proxies` ignores `import_id`

```text
schedule_scan: enqueue(session, "check_proxies", {"import_id": import_id})   importing.py:413
worker._check_proxies(_payload): proxies.check_all(session)                  worker.py:197-206
```

The handler is named `_check_proxies(_payload)` and checks **every** `Proxy` row in the database, not the exits used by this import. The payload is dead data. Functionally a proxy check still happens (broader than advertised), so it’s “partially working”, but the import-scoped intent (and the UI label “Check the proxy exits”) is not what runs.

**Affected files:** `worker.py:197-206`, `services/importing.py:411-414`.

## 🟡 B4 — Live per-pair progress is documented but not wired

```text
services/importing.py:557-563   Importer.run(..., progress: Callable[[ImportReport], None] | None = None)
worker.py:96                    Importer().run(Path(source), note=payload.get("note"))   # no progress
```

`docs/WORKFLOWS.md` §3 says “events: import.progress per pair” and “What the operator sees: a live counter”. In reality the task row has no progress field, the worker never passes a progress callback, and the UI shows a static callout + spinner for the entire run. Not broken (import completes), but the promised feature is missing.

**Affected files:** `worker.py:93-118`, `services/importing.py:557-563`, `docs/WORKFLOWS.md:59,82`.

## 🟡 B5 — Preview always probes proxies, synchronously, with no off switch

```text
routes/imports.py:47        report = preview(source)          # check_proxies defaults True
client.ts:141-145           importPreview sends only {source_path}
```

The frontend’s “Check the proxy exits” checkbox only affects the post-import task; the preview API cannot disable probing. The probe runs inside the HTTP request (up to 8 concurrent × 6 s timeouts), so preview latency can grow with the number of distinct exits.

**Affected files:** `api/routes/imports.py:38-47`, `services/importing.py:170-223`, `client.ts:141-145`.

## 🟡 B6 — `TaskState.FAILED` is defined but never produced

Frontend polling treats `"failed"` as terminal (`ImportsPage.tsx:130`), but the worker only ever sets `pending/leased/done/dead`. Harmless inconsistency; either use it or remove it.

## 🟡 B7 — No auto-discovery of an import that finished after page refresh

If the operator refreshes during an import, `taskId` is lost, the report won’t auto-open, and the history list has no `refetchInterval` (only `useTicker(60s)` re-render for relative times). The operator must manually refresh to see the new row. Worker-side durability is fine.

**Affected files:** `ImportsPage.tsx:99-100,125-131`.

## ⚪ B8 — Cancel import not implemented

No UI, no endpoint, no task state transition for cancellation. A large folder cannot be stopped once started.

---

# 15. Code Quality Review

## Frontend

| Area | Assessment |
| --- | --- |
| Component architecture | Good decomposition inside a single large file (`ImportsPage.tsx`, 939 lines): `PreviewSummary`, `ExitCell`, `AdmissionVerdict`, `ImportReportModal`, `Tile`, `Outcome` are local, cohesive components. Splitting into files would help but is not urgent. |
| Reusability | Excellent use of shared `DataTable`, `Modal`, `Pill`, `Progress`, `Callout`, `Segmented` — no import-specific table reinvention. |
| State management | React Query for all server state, `useState` for transient UI state. Clean separation. |
| Type safety | Hand-written TS types mirror the Pydantic schemas closely; a dedicated test (`test_the_ui_reaches_the_backend.py`) guards path/verb mismatches between `client.ts` and FastAPI routes. |
| API abstraction | Single `request()` wrapper centralizes BASE, credentials, CSRF header, problem+json error normalization. Good. |
| Error handling | `problemDetail()` helper deliberately handles non-HTTP `TypeError` (connection reset) that previously blanked the app. Good. |
| Loading/empty/error states | Present for both tables (`loading`, `error`, `onRetry`, `EmptyState`) and for scan (`Progress`, spinner). |
| Performance | `useMemo` on report items filtering; fine at this scale. The scan query polling is react-query-managed and stops when `done`. |
| Memory leaks | `useTicker` clears its interval; react-query intervals are managed; no manual subscriptions. Good. |
| Dead code | `ImportReportModal`'s `scanned` fields all used. No obvious dead branches. |

## Backend

| Area | Assessment |
| --- | --- |
| Layer separation | Clean: routes → services → domain → infra; Telegram isolated behind a port; no Telethon imports outside the adapter. |
| Validation | Pydantic request models + `validate_source` path checks. Gaps: `note` unbounded, `list_imports.limit` unvalidated. |
| Error handling | Strong: `AppError` hierarchy → RFC 9457; worker per-item defensive quarantine; LockedError deferral logic is a genuinely careful piece of work (comment documents a real 31-account incident). |
| Transaction safety | Per-pair transactions are the central design (B1/B2) and are well executed. Minor: file copy happens before DB insert within the same transaction; commit failure after copy leaves files that a re-run overwrites (acceptable). |
| Database efficiency | Preview issues 2 queries per candidate (duplicate + orphan) — fine for hundreds of rows on local SQLite, but could be batched for thousands. `scan_status`/`readiness.summarise` build indexes once per sweep — good. |
| Concurrency | Worker lease model + per-account lease for verification; single asyncio loop; WAL allows concurrent reads. Sound at desktop scale. |
| Queue reliability | Durable task table; lease reclamation at startup; retry with backoff; idempotency keys for verification. Strong. |
| Logging | Structured JSON logs with event names (`import.done`, `task.failed`, etc.); no secrets. Good. |
| Scalability | Deliberately single-process; SQLite adequate for the stated scale. |

---

# 16. Final Import Feature Status Table

| # | Import feature | Frontend UI | Frontend logic | API integration | Backend logic | Database | Queue/Worker | End-to-end | Issues |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Folder path input | ✅ | ✅ | N/A | N/A | N/A | N/A | 🟢 Working | — |
| 2 | Preview scan | ✅ | ✅ | ✅ | ✅ | ✅ (read) | N/A | 🟢 Working | — |
| 3 | Preview proxy probe | ✅ | ✅ | ✅ | ✅ | ✅ (read) | N/A | 🟢 Working | Always-on; synchronous in request |
| 4 | Duplicate detection (before copy) | ✅ | ✅ | ✅ | ✅ | ✅ | N/A | 🟢 Working | — |
| 5 | Orphan quarantine + visibility | ✅ | ✅ | ✅ | ✅ | ✅ | N/A | 🟢 Working | — |
| 6 | Orphan auto-resolution | ✅ | ✅ | ✅ | ✅ | ✅ | N/A | 🟢 Working | — |
| 7 | Bad sidecar/session quarantine | ✅ | ✅ | ✅ | ✅ | ✅ | N/A | 🟢 Working | — |
| 8 | Incomplete sidecar (no api_id/hash) | ✅ | ✅ | ✅ | ✅ | ✅ | N/A | 🟢 Working | — |
| 9 | Legacy marker quarantine | ✅ | ✅ | ✅ | ✅ | ✅ | N/A | 🟢 Working | — |
| 10 | Start import (202 + Task) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | 🟢 Working | — |
| 11 | Per-pair transaction safety | N/A | N/A | N/A | ✅ | ✅ | ✅ | 🟢 Working | — |
| 12 | Secrets encrypted at rest | N/A | N/A | N/A | ✅ | ✅ | N/A | 🟢 Working | — |
| 13 | Proxy dedup | N/A | N/A | N/A | ✅ | ✅ | N/A | 🟢 Working | — |
| 14 | Country from number (B4) | ✅ | ✅ | ✅ | ✅ | ✅ | N/A | 🟢 Working | — |
| 15 | Import history | ✅ | ✅ | ✅ | ✅ | ✅ | N/A | 🟢 Working | No auto-refresh after refresh-during-import |
| 16 | Import report modal | ✅ | ✅ | ✅ | ✅ | ✅ | N/A | 🟢 Working | `run.error` branch dead |
| 17 | Health scan progress (verify on) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | 🟢 Working | — |
| 18 | Health scan progress (verify off) | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | 🔴 Broken | Infinite spinner; `done` never true |
| 19 | Post-import verification queue | N/A | N/A | ✅ | ✅ | ✅ | ✅ | 🟢 Working | — |
| 20 | Post-import proxy check | ✅ (label) | ✅ | ✅ | 🟡 | ✅ | ✅ | 🟡 Partial | Payload `import_id` ignored; checks all proxies |
| 21 | Rescan | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | 🟢 Working | — |
| 22 | Quarantine list | ✅ | ✅ | ✅ | ✅ | ✅ | N/A | 🟢 Working | — |
| 23 | Open imported accounts in inventory | ✅ | ✅ | ✅ | ✅ | ✅ | N/A | 🟢 Working | — |
| 24 | Live per-pair progress | ⚪ (spinner only) | ⚪ | N/A | 🟠 (`progress` param unused) | ⚪ | ⚪ | 🟡 Not connected | Docs promise “live counter” |
| 25 | Cancel import | ⚪ | ⚪ | ⚪ | ⚪ | ⚪ | ⚪ | ⚪ Not implemented | — |
| 26 | Per-item retry | ⚪ | ⚪ | ⚪ | ⚪ | ⚪ | N/A | ⚪ Not implemented | Re-run folder is the intended retry |
| 27 | Download import errors | ⚪ | ⚪ | ⚪ | ⚪ | ⚪ | N/A | ⚪ Not implemented | — |
| 28 | Drag-and-drop / file picker | ⚪ | ⚪ | N/A | N/A | N/A | N/A | ⚪ Not implemented | By design (folder path) |
| 29 | Import failure recorded on ImportRun | ⚪ | ⚪ | ⚪ | 🔴 | ✅ (column) | ⚪ | 🔴 Broken | `run.error` never written |

---

# 17. Import Module Health Score

| Area | Score | Status |
| --- | ---: | --- |
| Frontend | **9/10** | 🟢 — complete UI, correct states, defensive error handling; only the infinite-spinner edge case and no live progress |
| Backend | **8.5/10** | 🟢 — rigorous service layer, per-pair transactions, careful retries; `run.error` dead code and scan `done` bug deduct |
| API Integration | **9.5/10** | 🟢 — path/verb matching proven by automated test; payloads and types align |
| Database | **9/10** | 🟢 — clear schema, enums as CHECK constraints, FK enforcement, WAL |
| Queue/Processing | **8.5/10** | 🟢 — durable leased task table, retries, idempotency, lease recovery; no cancel; `check_proxies` unscoped |
| Error Handling | **8/10** | 🟢 — excellent per-pair containment; failure not persisted on ImportRun |
| Security | **9/10** | 🟢 — strong local security model; minor file-size/rate-limit gaps |
| **Overall** | **8.8/10** | 🟢 — a genuinely working, well-tested import pipeline with a few targeted defects |

---

# 18. What Is Fully Working

Traced end-to-end through actual code and corroborated by tests (`tests/test_importing.py`, `tests/test_the_whole_flow.py`, `tests/test_the_ui_reaches_the_backend.py`):

1. **Preview** — `ImportsPage` → `api.importPreview` → `POST /imports/preview` → `validate_source` → `importing.preview()` → classification + proxy probe → `PreviewSummary` UI. ✅
2. **Start import** — `start.mutate()` → `POST /imports` (202 Task) → worker `import_path` → `Importer.run()` → DB rows → task `done`. ✅
3. **Duplicate skip before copy** (B1) — verified by tests including the “existing vault bytes untouched” test. ✅
4. **Orphan quarantine + auto-resolution** (B2) — verified by tests. ✅
5. **Bad/unreadable/incomplete/legacy quarantine** — verified by tests. ✅
6. **Secrets encryption** (api_hash, 2FA, proxy password, canonical credential) — verified by tests. ✅
7. **Post-import verification** (`verify_after=true`) — full chain to `Account.sellable` via the whole-flow test. ✅
8. **Report modal + scan progress + readiness verdict** — `scan_status`/`readiness.summarise` with live polling. ✅
9. **Rescan** — fresh verification tasks, no idempotency key, UI toast. ✅
10. **History & quarantine lists** — DataTable with filters/sort/search, row click opens report. ✅
11. **“Open these accounts”** — `/inventory?import={id}` → `Account.import_id` filter. ✅
12. **Task durability** — lease model, retries, startup lease reclamation. ✅

# 19. What Is Partially Working

1. **Post-import proxy check** — works, but ignores `import_id` and checks all proxies (`worker.py:197`).
2. **Import failure reporting** — task-level `last_error` works and is shown when the dead task is current; but `ImportRun.error` is never set, so history-level reporting is missing.
3. **Import progress display** — the import works and the button/spinner states work; there is simply no live per-pair counter (the `progress` callback is unused).
4. **Recovery after page refresh during import** — the import completes server-side; the UI just doesn’t auto-discover/reopen the report.

# 20. What Is Broken

1. 🔴 **`verify_after=false` → health scan stuck forever** (`scan_status.done` logic). The report modal polls indefinitely with a spinner. Root cause: `done` assumes verification tasks were always queued.
2. 🔴 **`ImportRun.error` never written** → the report warning branch is unreachable, and a fatally failed import masquerades as an empty finished import in history. Root cause: no code path assigns the column.

# 21. What Is Missing

- Cancel/stop an in-flight import (no task state, endpoint, or button).
- Per-item retry or a “retry failed items” action (re-running the folder is the only mechanism).
- Downloadable import error report (CSV/export of quarantine/failed rows).
- Live per-pair progress events (documented in `docs/WORKFLOWS.md` §3 but not implemented).
- Auto-refresh of history when an import finishes after a page refresh (no `refetchInterval` on `/imports`, no persisted `taskId`).
- Any use of `TaskState.FAILED` (defined, never produced) — either implement or delete.
- File-size caps on imported `.session`/`.json` files.

# 22. Priority Fix Roadmap

```text
P0 — Critical
  1. Fix scan_status.done when verify_after=false
     Problem: infinite spinner/polling in the report modal for a first-class UI option.
     Root cause: `done = len(accounts)==0 or (pending==0 and checked==len(accounts))`
                ignores whether verification was requested for this import.
     Files: app/server/services/importing.py (scan_status), app/web/src/features/imports/ImportsPage.tsx
     Fix: make `done` = (no verify tasks were ever scheduled) OR (pending==0 and checked==len(accounts)).
           E.g., return `verify_queued`/`verify_enabled` from scan_status, or compute done as
           `pending == 0 and checked == max(checked_target, len(accounts))`.
     Impact: removes a permanent stuck UI state.

  2. Set ImportRun.error on fatal import failure
     Problem: failed imports are indistinguishable from empty imports in history; report warning branch is dead code.
     Root cause: worker stores the error on Task.last_error only.
     Files: app/server/worker.py (_import_path), app/server/services/importing.py
     Fix: wrap Importer().run() in try/except in _import_path; on failure open a session,
           set ImportRun.error = str(exc), maybe finished_at = now, then re-raise so task retry/dead logic still runs.
     Impact: failed imports become truthful and diagnosable from the UI history.

P1 — High Priority
  3. Scope (or rename) the post-import proxy check
     Problem: `check_proxies` payload {"import_id": N} is ignored; the task checks all proxies.
     Files: app/server/worker.py (_check_proxies), app/server/services/proxies.py, importing.py
     Fix: either pass the import's proxy ids in the payload and check only those,
           or change the UI label to "Check every configured exit".
     Impact: matches operator expectation; avoids surprising writes to unrelated proxies.

  4. Wire live progress (or remove the promise from docs)
     Problem: docs §3 promise "live counter" and "import.progress per pair"; UI shows only a spinner.
     Files: app/server/worker.py, app/server/services/importing.py (progress param), docs/WORKFLOWS.md
     Fix: pass a progress callback that updates Task.result (or a dedicated field) per N pairs,
           and render it in the running callout. At minimum, amend the docs.
     Impact: honest UI for large folder imports.

P2 — Medium Priority
  5. Make preview proxy probing optional and/or async
     Problem: preview always probes, synchronously, inside the HTTP request.
     Files: api/routes/imports.py, client.ts, ImportsPage.tsx
     Fix: add `check_proxies` to ImportPreviewRequest and pass it through; or run probes in a task.
     Impact: faster, predictable previews.

  6. Validate list_imports.limit and ImportRequest.note length
     Files: api/routes/imports.py, api/schemas.py
     Fix: `limit: int = Query(50, ge=1, le=200)`; `note: str | None = Field(default=None, max_length=500)`.
     Impact: closes trivial input-validation gaps.

  7. Recover UI after refresh during an import
     Files: ImportsPage.tsx
     Fix: poll `/imports` while any import row has `finished_at == null`, or persist taskId in the URL/localStorage.
     Impact: no manual refresh needed to see a finished import.

P3 — Improvement
  8. Add cancel-import capability (task cancel state + endpoint + button).
  9. Batch preview DB lookups (dup/orphan checks) for very large folders.
  10. Split ImportsPage.tsx into per-feature files (form, history, quarantine, report modal).
  11. Add file-size caps for .session/.json.
  12. Either implement or remove TaskState.FAILED.
```

---

# 23. Final Conclusion

The Import module is the strongest part of this codebase. It is a **real, working, end-to-end system** — not UI scaffolding or disconnected stubs. The complete chain

```text
ImportsPage → api client → FastAPI route → validate_source → preview/Importer service
→ SQLite (ImportRun/ImportItem/QuarantineItem/Account/Proxy/Task/Audit) → durable worker
→ per-pair transactions → vault copy + encryption → verification queue → Telegram adapter
→ scan_status/readiness → report modal
```

is traceable in actual code and is backed by an unusually thorough test suite (a dedicated 448-line importer test file, a full end-to-end import→verify→sell test, and an automated test that proves every frontend API call matches a real backend route with the right HTTP verb).

The business rules are implemented with real care: duplicates are checked before any byte is copied, half-pairs are quarantined and auto-resolve, nothing arrives sellable, the source tree is never modified, secrets are encrypted at rest, audit records are append-only and redacted, and each pair commits on its own transaction.

The defects that do exist are narrow and fixable:

- One logic bug that puts the report modal into an infinite spinner when verification is deliberately skipped (`verify_after=false`).
- One dead data path (`ImportRun.error` never written) that hides failed imports.
- A few integration honesty gaps (proxy check ignores its import_id, live progress documented but not wired, preview probing always-on).

None of these undermine the core import data path — files are copied safely, records are written correctly, and duplicates are never destructive. With the P0/P1 fixes applied, this module would be a model implementation of “take delivery and know exactly what arrived.”

**Runtime caveat (🔵 Needs Runtime Verification):** every Telegram-touching path is exercised in tests against an in-memory fake gateway; the Telethon adapter itself has never been run against live Telegram (stated explicitly in the README and the adapter’s docstring). Verification outcomes against real Telegram — flood waits, real SOCKS5 exits, real session files — are the one part of this system that code inspection cannot confirm.
