# Import Accounts — Step-by-Step Technical Trace

Companion to `IMPORT_ACCOUNTS_FULL_WORKFLOW_AUDIT.md`. Every meaningful step, with: **trigger · frontend · API · service/function · inputs · outputs · tables · state · branches · failures · next**. All references are `file:line` in the working tree (HEAD `0e49245`).

---

## Phase 0 — UI (what the user sees / does)

Route `/imports` → `ImportsPage` (`app/web/src/features/imports/ImportsPage.tsx`). The wizard step is derived by `useImportRun` (`useImportRun.ts:337` `stage` memo) from real facts, never stored.

---

## Step P — Pre-scan (optional)

- **Trigger:** click **Pre-scan folder**, pick a recent delivery, or press Enter in the folder box (`ImportWizard.tsx:220-235`).
- **Frontend:** `useImportRun.prescan.mutate(path)` → `api.importPreview(path)`.
- **API:** `POST /imports/preview` → `preview_import` (`api/routes/imports.py:74`), guard `require_permission("imports.run")`.
- **Service:** `importing.validate_source` (`importing.py:1147`) then `importing.preview(source, check_proxies)` (`importing.py:290`).
- **Inputs:** folder path. **Outputs:** `ImportPreviewOut` — counts (`found/new/duplicates/orphans/unreadable/incomplete/proxy_failing/twofa_held/twofa_protected/twofa_wall/legacy`), `by_country`, `warnings`, per-item list with `status`, `twofa_state`, `proxy_code`.
- **Tables touched:** reads `accounts` (duplicate check), `quarantine_items` (orphan resolution). **No writes. No copy.**
- **State changes:** none.
- **Branches per item** (`_preview_one`, `importing.py:543`): `unreadable` (not a phone / bad sidecar / bad session) · `duplicate` (phone already in `accounts`) · `new` (with sub-signal `twofa_state ∈ held|protected|wall`) · `resolves_orphan` · `orphan` · `incomplete` (no api_id/api_hash).
- **Failures:** bad path → `ImportPathError` (422). One unreadable sidecar no longer fails the whole folder (`_read_sidecar` catches `UnicodeDecodeError`, `importing.py:414`).
- **Next:** Review (Step 3 UI).

---

## Step 1 — Start import

- **Trigger:** **Import N new** (from Review) or **Import without pre-scan** (`ImportWizard.tsx:238`, `PreviewReview.tsx:327`).
- **Frontend:** `useImportRun.start.mutate()` → `api.startImport(path)`.
- **API:** `POST /imports` → `start_import` (`imports.py:127`), `status 202`.
- **Function work:**
  1. `validate_source(path)` — fails fast (path exists, is dir, inside allowed roots, not the vault) (`importing.py:1147`).
  2. **Vault must be unlocked** else `ConflictError("import.vault_locked")` (`imports.py:138`).
  3. **In-flight guard:** if a `PENDING/LEASED` `import_path` task exists for the same `source_path`, return it (`imports.py:163-173`).
  4. `enqueue("import_path", {source_path, note, verify_after:True, check_proxies:True, scan_conversations:True})` — the three switches are hardcoded True; request values are ignored (`imports.py:176-189`).
- **Tables:** inserts `tasks` (kind `import_path`), `audit_events`.
- **Outputs:** `TaskOut` (task id). UI enters `importing` stage and polls `GET /tasks/{id}`.
- **Failures:** locked vault / bad path → 4xx before any task. Duplicate submit → returns the running task (idempotent while in flight).
- **Next:** worker leases the task.

---

## Step 2 — Worker runs the import

- **Trigger:** worker loop leases `import_path` (`worker._import_path`, `worker.py:192`). Lane `import` (width 1 — `lanes.py:95`).
- **Function:** `Importer().run(source, note, verify_after, check_proxies, progress)` (`importing.py:1182`).
- **Steps inside `run`:**
  - Refuse if vault locked (raises `LockedError` → worker **defers**, `importing.py:1206`).
  - Insert `imports` (ImportRun) row, `audit_events(import.started)` (`importing.py:1214`).
  - `scan(source)` — recursive walk (depth ≤ 4), group by `(dir, stem)`, drop filesystem noise, collect legacy markers (`importing.py:154`).
  - `delivery_credentials(candidates)` — the modal `(api_id, api_hash)` used to rebuild a missing sidecar (`importing.py:441`).
  - `report.total` = candidates with a session or sidecar; emit first progress.
  - **Per candidate, each in its own `session_scope()` transaction** (`importing.py:1259`): `_process`.
  - On finish: update `imports` counts + `finished_at`, `audit_events(import.finished)`, sweep the staging dir (`importing.py:1322`).
- **Progress:** `progress_payload` written to `tasks.result["progress"]` at most every 0.8s (`worker.py:146,184`).
- **Failures:** fatal (bad scan, locked mid-run) → `_mark_failed` sets `imports.error`, closes run, re-raises (worker retries/kills). Per-pair failure → quarantined "unexpected failure", `report.failed++`, run continues (`importing.py:1272`).

---

## Step 3 — Per-pair processing (`Importer._process`, `importing.py:1396`)

Order of branches (first match wins):

1. **Legacy markers** (`.dead_session`, `.code_hash`) → quarantined as evidence (`LEGACY_MARKER`). If *only* markers, return `None` (not counted in `found`).
2. **Implausible phone** → quarantine `BAD_SIDECAR`, `ImportItem(quarantined, "not a phone number")`.
3. **Orphan auto-resolve:** if only one half present, look for an open `ORPHAN_SESSION`/`ORPHAN_SIDECAR` quarantine row for the phone; adopt it (`importing.py:1443`).
4. **Sidecar rebuild:** session present, sidecar missing, delivery credentials known → write a synthetic sidecar (`_write_rebuilt_sidecar`, `importing.py:1745`). Carries `twoFA:""`, no proxy, no fingerprint, `rebuilt_by_tgsell:true` (`rebuilt_sidecar`, `importing.py:476`).
5. **Still a half-pair** → quarantine `ORPHAN_*`, `ImportItem(quarantined, "<missing> missing")`.
6. **Duplicate check** (`select Account where phone == cand.phone`, **not** filtered by `deleted_at`) → `ImportItem(duplicate)`, no row created (`importing.py:1510`).
7. **Parse sidecar** (`_read_sidecar`); failure → quarantine `BAD_SIDECAR`.
8. **Required-field check** (`sidecar.missing_required`: api_id, api_hash) → quarantine `BAD_SIDECAR`, `ImportItem(quarantined)`.
9. **Read session credential** (`read_credential`); failure → quarantine `BAD_SESSION`.
10. **Store pair in vault** (`Vault.store_pair`) + **encrypt canonical credential** (`Vault.store_credential`).
11. **`_create_account`** (see Step 4). On any exception, `remove_account_dir` + re-raise.
12. **Resolve orphan** rows; return `ImportItem(imported | resolved, detail, country_iso)`. Wall sessions get `detail = WALL_NOTE`.

- **Tables:** `quarantine_items`, `import_items`, `accounts`, `proxies`, `account_events`, `audit_events`.

---

## Step 4 — Account record creation (`Importer._create_account`, `importing.py:1672`)

- **Inputs:** parsed `Sidecar`, vault directory, `import_id`.
- **Writes one `accounts` row:**
  - `phone`, `telegram_user_id`, `first_name/last_name/username`.
  - `liveness = UNKNOWN`, **`availability = UNVERIFIED`** (B3 — nothing arrives sellable).
  - `country_iso/country_source/dial_code` from `phones.resolve_country` (E.164 first, sidecar ISO fallback).
  - `import_id`, `proxy_id` (`_upsert_proxy`), `vault_path`, `api_id`, `api_hash_enc` (encrypted).
  - `device_fingerprint` (JSON).
  - **`twofa_present = sidecar.twofa_present`**, **`twofa_wall = sidecar.twofa_wall`**, **`twofa_password_enc = encrypt(sidecar.twofa)`** (`importing.py:1705-1711`).
  - `reg_outcome/reg_provider/register_time`.
  - If `twofa_wall`: first note line = `WALL_NOTE` (`importing.py:1719`).
- **AccountEvent** `kind=imported, to_state=unverified`, detail includes `twofa_present`, `twofa_wall` (`importing.py:1723`).
- Then `_note_prior_handover` (if the number was sold/refused before, append a note) and, for rebuilt sidecars, `_note_rebuilt_sidecar`.
- **State:** row is `unverified`. Not yet in any sellable count.

---

## Step 5 — Schedule the scan (`importing.schedule_scan`, `importing.py:757`)

- **Trigger:** back in `worker._import_path`, after `run`, if `report.imported > 0` (`worker.py:223`).
- **Work:** for each account of the import that is `deleted_at IS NULL` and not `SOLD`:
  - (rescan only) `name_wall_sessions` writes `twofa_wall`+note from the vault sidecar (`importing.py:677`).
  - Skip `not account.dialable` (counted as `undialable`).
  - `enqueue("verify_account", {phone, import_id, scan_conversations, retry_unreachable:True}, idempotency_key="verify:import:{id}:{phone}")`.
  - Once: `enqueue("check_proxies", {proxy_ids})`.
- **Tables:** `tasks`, `audit_events(import.scan_scheduled)`.
- **Next:** the verify lane (width 4) picks these up.

---

## Step 6 — Verify each account (`verification.verify_account`, `verification.py:274`)

- **Trigger:** worker leases `verify_account` (`worker._verify_account`, `worker.py:276`). Lane `verify`.
- **Guards:** sold → returns "sold" (no dial); `not dialable` → `_undialable` (set aside, no fate); else `_acquire_lease` (else `ConflictError`).
- **Dial:** `build_credential` → `gateway.account_session` (SOCKS5 connect, bounded by `verify_timeout_s`) → `whoami()`.
  - For ALIVE/NEEDS_2FA: also `snapshot()`, `sessions()` (→ `other_sessions`), **`has_cloud_password()`** (`verification.py:334-365`).
  - One retry only for `UNREACHABLE` (`UNREACHABLE_RETRIES=1`).
- **Classify** (`OUTCOME_MAP`, `verification.py:79`): ALIVE→(alive,SELLABLE) · DEAD→(dead,QUARANTINED) · BANNED→(banned,QUARANTINED) · NEEDS_2FA→(alive,LOCKED_2FA).
- **Overrides (all `file:line` in verification.py):**
  - `434`: NEEDS_2FA and not `twofa_present` → set `twofa_present=True`.
  - `439`: `cloud_password` (Telegram) overrides `twofa_present` in both directions, when read.
  - `445`: HELD stays HELD.
  - **`459`: SELLABLE + `cloud_password_gap` → LOCKED_2FA.** (The recoverable-2FA promotion.)
  - `472`: a quarantined `dead/banned` row that now verifies sellable/locked_2fa → clear the fate (D69); other fates stand.
- **Write verdict:**
  - dead/banned (and not OFFERED/SOLD) → `record_verification` + `_record_verdict` + **`refuse_account`** (set aside, disposition dead/banned, pair kept) (`verification.py:512-551`).
  - else → `record_verification` + `_record_verdict`; if newly `parked` (locked_2fa) → **`cloud_password.found_at_verification`** (note + queue reset) (`verification.py:562`).
  - UNREACHABLE → never demote; write `unreachable_since/attempts/last_at`; return (`verification.py:390`).
- **Tables:** `accounts` (availability, liveness, verify_result, last_verified_at, twofa_present, other_sessions*, notes, disposition, waiting_*), `account_events`, `audit_events`, `proxies` (dial success), `tasks` (reset/reproxy/conversation_scan enqueued).
- **Branches after:**
  - `retry_unreachable` + UNREACHABLE → enqueue `reproxy_and_verify` once (`worker.py:312`).
  - `scan_conversations` + alive → enqueue `conversation_scan` (`worker.py:289`).

---

## Step 7 — Inventory placement (query-time)

- **Trigger:** operator opens `/inventory` (optionally `?import=17`, `?twofa_waiting=true`, `?disposition=dead`).
- **API:** `GET /accounts` → `accounts.list_accounts` (`accounts.py:168`) → `inventory.list_accounts` (`inventory.py:182`) → `_apply` filter.
- **The account "appears" in a tab because of its `availability`/`disposition` columns** — placement is not a write, it is a filtered read. Tab→filter map in the main audit §10.

---

## Step 8 — Import History / Health

- **History:** `GET /imports` → `list_imports` (`imports.py:341`); `admitted/refused/twofa_wall` computed live off `accounts`.
- **Health:** `GET /imports/{id}/scan` → `scan_status` (`importing.py:885`); progress off newest verify task per account, buckets off `_scan_bucket` + `readiness.summarise`.
- **Report modal:** `GET /imports/{id}/report` → per-`import_items` list (`imports.py:432`).

---

## Cross-cutting: what triggers a state change *after* placement

`verify_sweep` (12h), `twofa_sweep` (1h), `possession_sweep` (1h), `unreachable_sweep` (1h), `consistency_sweep` (24h), `clear_sweep` (10m), `reconcile_all` (6h) — see main audit §14 and `IMPORT_STATE_MACHINE.md`.
