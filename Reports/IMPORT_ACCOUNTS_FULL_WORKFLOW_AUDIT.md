# Import Accounts — Full Workflow Audit

**Audit date:** 2026-09-18
**Auditor:** Claude Opus (code + live-database trace)
**Scope:** The Import Accounts page and its complete backend workflow, end to end — UI → API → services → worker → Telegram → database → Inventory — with a deep focus on 2FA handling.
**Method:** Traced the real implementation through the codebase and cross-checked it against the **live `data/app.db`** (read-only). Every claim carries a `file:line` reference. Where documentation and code disagree, the **code is treated as authoritative** and the mismatch is reported.

> **Evidence convention.** `Observed fact` = read directly from code or the live DB. `Inference` = deduced from the code. `Recommendation` = my suggestion, not present behaviour. Anything I could not prove is marked **"Not verified from current implementation."**

Companion files (same folder):

- `IMPORT_ACCOUNTS_STEP_BY_STEP.md` — every workflow step with trigger / file / function / inputs / outputs / tables / state / branches / failures.
- `IMPORT_2FA_WORKFLOW_AUDIT.md` — the deep 2FA audit (detection, every 2FA state, recoverable-vs-wall, reset lifecycle).
- `IMPORT_DATABASE_RELATIONSHIPS.md` — tables, keys, indexes, ER diagram.
- `IMPORT_STATE_MACHINE.md` — the account state machine, every transition.
- `IMPORT_FAILURE_RETRY_WORKFLOWS.md` — every failure path.
- `IMPORT_WORKFLOW_DIAGRAMS.md` — Mermaid flow/sequence diagrams + demo examples.

---

## 1. Executive Summary

### 1.1 What you asked, and the short answer

You imported a folder (`2FA - one 19-09-26`) containing "2FA accounts", and expected each 2FA number to be **placed in the 2FA Waiting table** and to start a **7-day cloud-password reset workflow**, after which it would become sellable. That did not happen. You asked whether the system has a gap or a bug.

**The answer, proven from the live database (import run #17):** For *these particular files*, the system behaved **exactly as designed** — there is **no bug in this import**. The reason is that the files in that folder are **not recoverable-2FA accounts**. They are **"cloud-password wall" sessions**: sessions the registrator saved *at* the moment Telegram demanded a cloud password, **before ever signing in**. Such a session holds no working authorisation, so Telegram answers *"Telegram holds no authorisation"* (dead), and the number correctly lands in the **Dead** tab — not 2FA Waiting.

The genuinely-recoverable 2FA path **does work** and is live right now (12 accounts currently sit in **2FA Waiting** with a reset queued — see §1.4). But that path requires two things these files did not have: a **signed-in session** and a **cloud password Telegram itself confirms**. A password reset (`account.resetPassword`) is a request that can only be made *by a signed-in session*; a wall session was never signed in, so it can never make it.

### 1.2 The live evidence (import #17, `imports.id = 17`)

Traced from `imports`, `import_items`, `accounts`, `account_events`, `tasks`:

| Fact | Value | Source |
|---|---|---|
| Source folder | `…\TG-ACC-Files\2FA - one 19-09-26` | `imports.source_path` |
| Pairs found | 27 | `imports.found_pairs` |
| Imported (new rows) | 4 | `imports.imported` |
| Duplicates skipped | 23 | `imports.duplicates_skipped` |
| Quarantined | 0 | `imports.quarantined` |
| Went to **2FA Waiting** | **0** | `accounts` where waiting_kind=twofa_reset ∩ import 17 = none |
| Reset workflows started | **0** | `tasks` kind=reset_cloud_password ∩ import 17 = none |

The 4 new accounts:

| Phone | sidecar `status` / `twofa_state` | Verify outcome | Final state | Why |
|---|---|---|---|---|
| `4915122687436` | `2FA` / `session_dead` | dead | `quarantined · dead`, `twofa_wall=1` | wall session, Telegram holds no auth |
| `4915203173701` | `2FA` / `session_dead` | dead (after a fresh-exit retry) | `quarantined · dead`, `twofa_wall=1` | wall session |
| `66637712806` | `2FA` / `wall_only` | dead | `quarantined · dead`, `twofa_wall=1` | wall session |
| `66951701725` | `Free` (signed in, `user_id` present) | alive | `sold` | the only real account; verified sellable, then sold |

The 23 "duplicates": every one is already in inventory as `quarantined · dead · twofa_wall=1` (they were imported earlier — import #13 carried 23 walls — dialled dead, and sit in the Dead tab). Re-importing the folder correctly detected them as already held.

**Conclusion:** the "2FA" folder was 23 numbers already dead in the Dead tab + 3 new dead wall sessions + 1 live account that sold. Nothing in it was a recoverable-2FA number, so nothing went to 2FA Waiting. *(Observed fact.)*

### 1.3 The one distinction that explains everything

The system draws a hard line, deliberately (**§240 / D84** in the code comments), between:

- **Recoverable 2FA** (`accounts.twofa_present = 1`, `twofa_password_enc IS NULL`, `twofa_wall = 0`) — a **signed-in** session on a number that carries a cloud password nobody here holds. **Property:** `Account.cloud_password_gap` (`app/server/infra/models.py:357`). → goes to **2FA Waiting** (`locked_2fa`), reset queued, back to sellable after 7 days.
- **Wall / unrecoverable** (`accounts.twofa_wall = 1`) — a session saved **at the wall, never signed in**. **Property:** `Account.cloud_password_unreachable` (`app/server/infra/models.py:379`). → Telegram refuses it (dead) → **Dead** tab. No reset is possible or attempted.

The registrator writes `twofa_state: "wall_only"` or `"session_dead"` into the sidecar for exactly the second case; the importer reads that into `accounts.twofa_wall` and **deliberately does not** treat it as a recoverable password (`app/server/domain/sidecar.py:106-127`, `WALL_STATES` at line 43).

### 1.4 The recoverable path is alive (proof it is not globally broken)

Live DB, all accounts (`accounts`, `deleted_at IS NULL`), 2FA-relevant buckets:

| availability | disposition | twofa_present | has stored pw | twofa_wall | waiting_kind | count |
|---|---|---|---|---|---|---|
| quarantined | waiting | 1 | 0 | 0 | twofa_reset | **12** |
| quarantined | dead | 1 | 0 | 1 | — | 25 |
| quarantined | dead | 0 | 0 | 1 | — | 3 |
| sold | waiting | 1 | 0 | 0 | twofa_reset | 9 |
| quarantined | dead | 0 | 0 | 0 | — | 2221 |

The **12** `quarantined · waiting · twofa_reset` rows are recoverable-2FA numbers in 2FA Waiting, resets running, from imports #3/#5/#6 — the workflow you expected, working. *(Observed fact.)*

### 1.5 Critical findings (detail in §17)

> **Fixes applied this session (2026-09-18)**, after the operator asked to fix everything found: (A) a **latent 2FA gap** — a mislabelled wall session that Telegram proves alive now clears `twofa_wall` and reaches 2FA Waiting + a reset instead of sitting sellable; (B) the **`sold`-row stale-fate** data bug (17 rows), fixed at all three sold-doors + repair migration `a9d3f1c72e64`. Both with tests; targeted suites green. See §17. No behaviour that was correct-by-design (the wall→Dead routing) was changed.

- **CRITICAL: none found** that would cause wrong stock, lost data, or an unsafe reset in the current code. The import #17 behaviour is correct-by-design.
- **HIGH: naming / expectation mismatch (product, not a code bug).** A folder an operator calls "2FA" can be entirely wall/dead sessions that can never be reset. The pre-scan *does* warn about this (`preview.twofa_wall`, `PreviewReview.tsx:163`), but only if you pre-scan; importing straight from the box skips that warning until the Dead tab.
- **MEDIUM (data integrity): `sold` rows retain a stale fate.** The `reconciliation` door to `sold` (`reconciliation.py:786-805`) cleared **none** of the parked/fate fields; settlement and the hand sale cleared `disposition`/`held_reason` but not `waiting_*`. **17 live `sold` rows** are affected: 9 `sold·waiting·twofa_reset`, 1 `sold·dead·twofa_reset`, and **7 `sold·dead`**. The last eight are worse than cosmetic — the Dead tab filters `disposition='dead'` with no availability constraint, so a `sold·dead` row appears in **both** the Sold **and** Dead tabs. *(Observed fact — fixed; see §17 M1.)*
- **LOW: historical dead reset tasks.** 12 `reset_cloud_password` tasks are `dead` — 10 with *"A sold account is not ours to touch"* and 2 with *"The key is not registered"* — a burst at `2026-09-18T06:36`, from before the account sold or from a wall session that predated the §240 guard. No current effect. *(Observed fact.)*

---

## 2. Audit Scope

Traced deeply (not restricted to files named `import`):

- **Frontend:** `app/web/src/features/imports/*` (ImportsPage, ImportWizard, PreviewReview, HealthScan, ImportHistory, ImportReportModal, QuarantinePanel, useImportRun, vocabulary), `features/inventory/InventoryPage.tsx`, `api/client.ts`.
- **API routes:** `app/server/api/routes/imports.py`, `accounts.py`, `health.py`.
- **Services:** `importing.py`, `verification.py`, `cloud_password.py`, `possession.py`, `inventory.py`, `readiness.py`, `outcomes.py`, `unreachable.py`, `reproxy.py`, `scrubbing.py`, `consistency.py`, `settlement.py`, `selling.py` (2FA gates).
- **Domain:** `states.py`, `sidecar.py`, `credential.py`, `phones.py`, `classifier.py`.
- **Infra:** `models.py`, `worker.py`, `jobs.py`, `lanes.py`, `telegram/gateway.py`, `telegram/telethon_gateway.py`.
- **Migrations:** the schema history under `app/server/migrations/versions/`.
- **Live DB:** `data/app.db` (read-only).

---

## 3. Current Architecture

```
Browser (React/TS)                    FastAPI (loopback)                 Durable worker (asyncio, lanes)
──────────────────                    ──────────────────                 ──────────────────────────────
ImportsPage / ImportWizard  ──POST /imports/preview──▶ importing.preview()   (synchronous, no copy)
  useImportRun (stage machine)                                              
                            ──POST /imports──────────▶ enqueue("import_path") ──▶ Importer.run()
                            ◀── 202 TaskOut (task id)                              └─ per pair: copy → vault → Account row
  polls GET /tasks/{id}                                                            └─ schedule_scan(): enqueue verify_account × N
  polls GET /imports/{id}/scan ─────────▶ importing.scan_status()                     + check_proxies
                                                                            verify_account ──▶ Telegram (Telethon over SOCKS5)
                                                                              └─ inventory.record_verification / refuse_account
                                                                              └─ cloud_password.found_at_verification (if 2FA gap)
                                                                            reproxy_and_verify (retry unreachable, 1×)
                                                                            conversation_scan (if alive)
InventoryPage tabs  ◀──GET /accounts?filter──── inventory.list_accounts()   
                                                                            Scheduled jobs (jobs.py): twofa_sweep, possession_sweep,
                                                                              unreachable_sweep, clear_sweep, consistency_sweep, …
```

Key architectural rules the code enforces:

- **Nothing that talks to Telegram runs in an HTTP request** (`worker.py:6`). The import, verification, resets and clears are all worker tasks.
- **The database is the state authority; the filesystem holds files** (`inventory.py:2`, **B20**). Account state lives in `accounts`, never in a folder name.
- **Custody ≠ admission** (**D41/D69**). Every readable pair is copied into the vault and given an `accounts` row *unverified*; only Telegram's answer promotes it to sellable or refuses it.
- **Lanes, not one queue** (`lanes.py`). `import_path` (width 1), `verify` (width 4), `interactive` (resets/clears/sign-outs), `sync`, `maintenance` (sweeps), `exclusive` (backup/purge). A full lane stops asking for work, so an import is never stuck behind 400 verifications.

---

## 4. Import Accounts UI — exactly what the user sees

Route `/imports` → `ImportsPage` (`app/web/src/features/imports/ImportsPage.tsx`). Layout: a **"Take delivery"** panel (the wizard) above a **History** table. The wizard is a five-step rail driven by `useImportRun` (`useImportRun.ts`), where the step is **derived** from facts, never stored (table at `useImportRun.ts:11-22`).

The five steps on the rail (`ImportWizard.tsx:51`): **Folder → Pre-scan → Review → Import → Health scan**. Pre-scan and Review are **skippable** (marked "skipped", not "done", if you import straight from the box — `railMarks`, `ImportWizard.tsx:54`).

**Step 1 — Folder** (`SourceStep`, `ImportWizard.tsx:192`):
- A text box for a folder path (`D:\…`), an **[Pre-scan folder]** primary button, and an **[Import without pre-scan]** button.
- A **"pick a recent delivery"** dropdown (`recent_deliveries`, `importing.py:1958`) listing folders beside past imports, newest first, each labelled `name · day · N pairs · imported #id`. Choosing one runs a pre-scan immediately. **The path is never taken from a request for the "open folder" action** — only the id (`imports.py:236`).
- If a previous run just finished, a **FinishedStrip** (`ImportWizard.tsx:285`) shows over the box: `Import #N · <verdict>`, counts (admitted / sellable now / cloud password / refused), and buttons **Full report**, **Open these accounts**, **2FA Waiting**, dismiss.

**Step 2 — Pre-scan** (`PrescanStep`, `ImportWizard.tsx:359`): a spinner + "Reading `<path>`", shimmer rows. Backend: `POST /imports/preview` → `importing.preview()` (no copy). *(§ step-by-step file, step P.)*

**Step 3 — Review** (`PreviewReview.tsx`): four tiles (Pairs found / New / Already held / Needs attention), a verdict callout, and **crucially, three 2FA callouts**:
- `preview.twofa_protected > 0` → info: *"N carry a cloud password the registrator did not hand over. They import and verify like the rest, then wait about a week in 2FA Waiting…"* (`PreviewReview.tsx:150`).
- `preview.twofa_wall > 0` → **warn**: *"N were saved at the cloud-password wall — the registrator never got past it and never signed in. They import for the record, Telegram will refuse them, and the row on the Dead tab says why. Nothing here can recover them: a password reset needs a signed-in session."* (`PreviewReview.tsx:163`). **This is the exact warning that describes your import #17.**
- `preview.incomplete > 0` → bad: sidecars missing API credentials.
- A per-pair table with a **Result** pill and a 2FA pill (`password held` / `cloud password` / `password wall`) (`PreviewReview.tsx:256-282`).
- A **"What happens next"** strip: `Copy files → Create records → Dial each account → Quarantine refusals → Report` (`PreviewReview.tsx:344`).
- Button: **[Import N new]**.

**Step 4 — Import** (`ImportingStep`, `ImportWizard.tsx:382`): progress bar `Importing X of Y · %`, live counts (taken in / already held / broken / failed), and a sampled **"Pairs reported finished"** list (newest first). Special states: **Queued** (worker busy), **Waiting for the vault to be unlocked**, **Queued but nothing is running it** (worker down), **failed/cancelled** with Retry/Start-over.

**Step 5 — Health scan** (`AfterStep` + `HealthScan.tsx`): four tiles (Taken in / Admitted / Sellable now / Refused), a progress bar, an outcome bar (`alive · dead · banned · cloud password · unreachable · getting a fresh exit · waiting`), the **exits** table, and callouts including:
- `outcomes.needs_2fa > 0` → *"N carry a cloud password nobody here holds — in 2FA Waiting, with the reset queued. Telegram removes the password after seven days…"* with an **Open 2FA Waiting** button (`HealthScan.tsx:152`).
- An **AdmissionVerdict** panel: *"X of Y can be sold now… · set aside — dead, banned or parked"* + the ranked blocker list (`HealthScan.tsx:189`).

**History table** (`ImportHistory.tsx`): one row per run with an outcome bar (`admitted / already held / dead or broken` — `vocabulary.tsx:275`), status pill, and a click opens the **ImportReportModal** (same HealthScan panel + per-item report).

---

## 5. The complete workflow, as implemented

See `IMPORT_ACCOUNTS_STEP_BY_STEP.md` for the full per-step breakdown. In brief, the real pipeline is:

```
UI click → POST /imports (validate path + vault) → enqueue import_path
  → Importer.run(): scan folder → borrow delivery credentials → PER PAIR:
       plausible? → auto-resolve orphan half → rebuild missing sidecar → duplicate check
       → parse sidecar → read session credential → store pair in vault → encrypt credential
       → create Account (unverified) → write ImportItem + AccountEvent(imported)
  → schedule_scan(): name wall sessions (rescan only) → enqueue verify_account per dialable account
       + enqueue check_proxies
  → verify_account (per account): lease → build credential → dial Telegram
       → whoami / has_cloud_password / sessions / snapshot → classify outcome
       → record_verification OR refuse_account → (if 2FA gap) found_at_verification → queue reset
       → (if unreachable) enqueue reproxy_and_verify (1×)
       → (if alive & scan_conversations) enqueue conversation_scan
  → account now visible in Inventory under its tab
  → later: hourly/periodic sweeps (twofa, possession, unreachable, consistency, clear) may move it
```

---

## 6. Exact number of workflow steps

**Question: how many *meaningful* steps does the complete Import Accounts workflow have?**

Counting **backend/business stages**, not UI screens. There are **two phases**: a synchronous **Import** phase (files → rows) and an asynchronous **Verify/Classify** phase (rows → sellable/dead/waiting). Per account, the meaningful stages are:

| # | Stage | Where | Sync/async |
|---|---|---|---|
| 1 | Source validation (path allowed, is a dir, vault unlocked) | `importing.validate_source` + `imports.start_import` | sync (request) |
| 2 | Enqueue `import_path` task | `worker.enqueue` via `imports.py:179` | sync |
| 3 | Folder scan / pairing (recursive, dedup by dir+stem) | `importing.scan` | worker |
| 4 | Delivery-credential borrowing (for sidecar rebuild) | `importing.delivery_credentials` | worker |
| 5 | Per pair: plausibility + orphan auto-resolve + sidecar rebuild | `Importer._process` | worker |
| 6 | Per pair: duplicate detection (by phone, before any copy) | `Importer._process:1510` | worker |
| 7 | Per pair: sidecar parse + required-field check | `_read_sidecar`, `sidecar.missing_required` | worker |
| 8 | Per pair: session credential read (auth key) | `credential.read_credential` | worker |
| 9 | Per pair: store pair in vault + encrypt canonical credential | `Vault.store_pair` / `store_credential` | worker |
| 10 | Per pair: **create `Account` row (unverified)** + `ImportItem` + `AccountEvent(imported)` | `Importer._create_account` | worker |
| 11 | Prior-handover / rebuilt-sidecar note | `_note_prior_handover`, `_note_rebuilt_sidecar` | worker |
| 12 | Schedule scan: enqueue `verify_account` per dialable account + `check_proxies` | `importing.schedule_scan` | worker |
| 13 | **Verify: lease + build credential** | `verification.verify_account` | worker (verify lane) |
| 14 | **Telegram connect (SOCKS5) + whoami** | `telethon_gateway.account_session` / `whoami` | worker |
| 15 | **Cloud-password probe + sessions list + snapshot** (alive only) | `has_cloud_password`, `sessions`, `snapshot` | worker |
| 16 | **Classify outcome → (liveness, availability)** | `verification.OUTCOME_MAP` + gap rule | worker |
| 17 | **Write verdict**: `record_verification` (sellable/locked_2fa) or `refuse_account` (dead/banned) | `inventory.*` | worker |
| 18 | If 2FA gap: `found_at_verification` → note + `queue_reset` | `cloud_password.found_at_verification` | worker |
| 19 | If unreachable: enqueue `reproxy_and_verify` (once) | `worker._verify_account:312` | worker |
| 20 | If alive & requested: enqueue `conversation_scan` | `worker._verify_account:289` | worker |
| 21 | Inventory placement (query-time; the account appears in a tab) | `inventory.list_accounts` | sync (read) |
| 22 | Import History / Health counts | `importing.scan_status`, `imports.list_imports` | sync (read) |

**So: ~22 meaningful stages**, of which ~12 are the synchronous import and ~10 are the per-account async verify/classify/route. The 2FA-reset lifecycle (§8) adds further **async** stages *after* placement (found → queued → reset call → wait 7d → sweep re-asks → ok → sellable → re-verify → clear), which is why the honest count of "everything that can happen to a 2FA number" is higher than the visible five-step rail.

The **UI rail** shows **5 steps** (Folder, Pre-scan, Review, Import, Health scan). That is a faithful *summary*, not the whole business process.

---

## 7. Normal import example (timeline)

Traced against real code paths. Account `+66951701725` from import #17 (the one account that actually sold). Times are illustrative; the code paths are exact.

```
T+00.0s  Operator clicks "Import" (or picks the folder)         ImportWizard SourceStep → useImportRun.start
T+00.1s  POST /imports {source_path}                            imports.start_import:127
          - validate_source() ok, vault unlocked ok
          - no running import_path for this path
          - enqueue("import_path", {verify_after:T, check_proxies:T, scan_conversations:T})
          ◀ 202 TaskOut(id)                                     UI → stage "importing"
T+00.2s  Worker leases import_path                              worker._import_path:192
T+00.3s  Importer.run(): scan() finds 27 pairs                  importing.run:1237
          delivery_credentials() = (6, <hash>)                 importing.py:1244
T+00.4s  _process(+66951701725): plausible, not duplicate       Importer._process
          parse_sidecar → status "Free", user_id 8244690628, twoFA "" (empty), no twofa_state
          read_credential(.session) → auth key ok
          Vault.store_pair + store_credential
          _create_account: Account(liveness=unknown, availability=UNVERIFIED,
             twofa_present=FALSE, twofa_wall=FALSE, import_id=17, proxy_id=…)
          AccountEvent(kind=imported, to_state=unverified)      account_events row 64
          ImportItem(outcome=imported, detail="imported")       import_items row 3020
T+00.5s  run() finishes: imports.imported=4, duplicates=23      imports #17 finished
T+00.5s  schedule_scan(17): enqueue verify_account × 4          importing.schedule_scan:757
          idempotency_key="verify:import:17:66951701725"        + check_proxies {proxy_ids}
T+09.2s  verify_account(+66951701725)                           verification.verify_account:274
          _acquire_lease ok → build_credential
          gateway.account_session (SOCKS5 connect) → whoami()   telethon_gateway:393
             is_user_authorized()=T, get_me() ok, no unsellable flag → ALIVE
          has_cloud_password() → False                          telethon_gateway:592
          sessions() → other_sessions=0                         telethon_gateway:549
          snapshot() → photo, dialogs
          OUTCOME_MAP[ALIVE] = (alive, SELLABLE)
          cloud_password False, twofa_present already False → no change
          record_verification: liveness=alive, availability=SELLABLE,
             verify_result="alive", last_verified_at=now                inventory.record_verification:763
          AccountEvent(kind=verified, from=unverified, to=sellable)      account_events row 69
T+09.3s  scan_conversations & alive → enqueue conversation_scan  worker._verify_account:289
T+…      Account now appears in Inventory → Sellable tab         inventory.list_accounts
T+…      (later) operator sells it → settlement → availability=SOLD, AccountEvent(signed_out→sold)
```

Tables written: `imports`, `import_items`, `accounts`, `account_events`, `proxies`, `tasks`, `audit_events`, `conversation_scans`. State assigned: `unverified → sellable`. Note created: none (clean account). Inventory bucket: **Sellable** (query `availability=sellable`). *(Observed / inferred from code + DB.)*

The full 2FA and password-wall example timelines are in `IMPORT_WORKFLOW_DIAGRAMS.md` (Examples 2, 3) and `IMPORT_2FA_WORKFLOW_AUDIT.md`.

---

## 8. 2FA — detection, states, recoverable-vs-wall, reset lifecycle

**Full treatment in `IMPORT_2FA_WORKFLOW_AUDIT.md`.** Summary of the verified facts:

### 8.1 How 2FA is detected

- **Library:** Telethon. Two calls: `functions.account.GetPasswordRequest()` → reads `has_password` (`telethon_gateway.py:592-596`); and the sign-in exception `errors.SessionPasswordNeededError` → mapped to `VerifyOutcome.NEEDS_2FA` (`telethon_gateway.py:430`).
- **At import (from the file):** `sidecar.twofa_present` = `bool(twoFA string) OR twofa_protected` (`sidecar.py:129-154`); `sidecar.twofa_wall` = `twoFA empty AND twofa_state ∈ {wall_only, session_dead}` (`sidecar.py:106-127`, `WALL_STATES` line 43). Written to `accounts.twofa_present`, `accounts.twofa_password_enc`, `accounts.twofa_wall` (`importing.py:1705-1711`).
- **At verification (from Telegram — authoritative):** for an ALIVE/NEEDS_2FA dial, `has_cloud_password()` is read and **overrides the sidecar in both directions** — but only when actually read (a `None` "would not say" leaves the sidecar's word standing) (`verification.py:434-441`).
- **Where detection happens:** import (sidecar), **verification** (Telegram, authoritative), health scan re-dial (same verify path), and `name_wall_sessions` on an explicit rescan (writes `twofa_wall` from the file, never `twofa_present` — `importing.py:677-754`).
- **Authoritative source when they disagree:** Telegram's `has_cloud_password` for `twofa_present`; the **file** for `twofa_wall` (Telegram never writes it — `models.py:351-353`).

### 8.2 The 2FA-related states (verified from code)

| Name / column | Meaning | Signed in? | Password held? | Reset possible? | Inventory tab |
|---|---|---|---|---|---|
| Normal | no cloud password | yes | n/a | n/a | Sellable |
| `twofa_present=1` + stored pw (`twofa_password_enc` set) | password we **hold** | yes | yes | not needed | Sellable (held pw revealed for buyers) |
| `cloud_password_gap` (`twofa_present=1, pw NULL, twofa_wall=0`) | recoverable 2FA — password we don't hold | yes | no | **yes** | **2FA Waiting** (`locked_2fa`) |
| `LOCKED_2FA` (`availability=locked_2fa`) | the parked state for the gap | yes | no | yes (running) | **2FA Waiting** |
| `waiting_kind=twofa_reset` (`quarantined·waiting`) | reset is running its 7 days | yes | no | in progress | **2FA Waiting** |
| `twofa_wall=1` (`cloud_password_unreachable`) | wall session, never signed in | **no** | no | **no** | **Dead** (`quarantined·dead`) |
| `session_dead` / `wall_only` (sidecar values) | the registrator's word for a wall session | no | no | no | (becomes `twofa_wall`) |

There is **no** `twofa_wall` availability/verdict enum — it is a **boolean column** (`accounts.twofa_wall`) that rides alongside `availability=quarantined, disposition=dead`. `LOCKED_2FA` is a real `Availability` enum value (`states.py:25`). `session_dead`/`wall_only` are **sidecar `twofa_state` strings**, not DB states.

### 8.3 Recoverable 2FA vs Password Wall — the two cases you asked about

**Case A — Recoverable (signed in + cloud password + we don't have it):**
- Detected: verification dials, `whoami`=ALIVE, `has_cloud_password()`=True, no stored pw. `verification.py:459` promotes `SELLABLE → LOCKED_2FA` because `account.cloud_password_gap` is true.
- DB state: `availability=locked_2fa`, `twofa_present=1`, `twofa_password_enc=NULL`, `twofa_wall=0`.
- Goes to 2FA Waiting: **yes**. Reset queued: **yes** — `found_at_verification` (`verification.py:562-565` → `cloud_password.found_at_verification:90`) calls `queue_reset` → `reset_cloud_password` task, *if* the "clear cloud passwords automatically" switch is on (else the hourly `twofa_sweep` is the safety net).
- Worker handling reset: `reset_cloud_password` handler (`worker.py:508`) → `cloud_password.reset_task` → `client.reset_cloud_password()` (`telethon_gateway.py:598`). Answers: `ok` → clear flag, `SELLABLE`, re-verify, optional clear; `wait` → park `waiting·twofa_reset` with Telegram's date; `retry` → park with retry date; frozen → filed frozen.
- After 7 days: `possession.sweep` (`possession.py:483`) re-queues the reset for `twofa_reset` rows whose `waiting_until` passed; only Telegram's `ok` puts it back sellable.

**Case B — Password wall / never signed in (your import #17):**
- Detected at import: `sidecar.twofa_wall` from `twofa_state` (`sidecar.py:106`). At verification: `whoami` → `is_user_authorized()=False` → `VerifyOutcome.DEAD, "Telegram holds no authorisation"` (`telethon_gateway.py:397-398`).
- DB state: `availability=quarantined`, `disposition=dead`, `twofa_wall=1`.
- Recoverable: **no**. Reset attempted: **no** — `queue_reset` refuses a wall session (`cloud_password.py:170`), `request_reset` (the drawer button) raises a plain-English refusal (`cloud_password.py:213-221`), `park_gap_rows`/`sweep` exclude `twofa_wall=1` (`cloud_password.py:140, 418`).
- Inventory: **Dead** tab. Counted as `refused` in the import history/report; also surfaced separately as `twofa_wall` count in the report and the finished-strip.
- Future scans/imports: a re-dial answers dead again; a re-import is a duplicate; an explicit *Scan again* re-writes the wall note via `name_wall_sessions`.

**This distinction is verified from the current code (2026-09-18), not documentation.** It is enforced in ≥6 places: `sidecar.twofa_present`/`twofa_wall`, `Account.cloud_password_gap`/`cloud_password_unreachable`, `cloud_password.queue_reset`, `cloud_password.request_reset`, `cloud_password.sweep`/`park_gap_rows`, and `readiness.for_account` (three-way 2FA check, `readiness.py:273-289`).

---

## 9. Inventory — exactly where a 2FA number goes

Full trace in `IMPORT_2FA_WORKFLOW_AUDIT.md §9`. The recoverable-2FA path:

```
2FA detected (verify: has_cloud_password=True, no stored pw)
  → verification.py:459  availability := LOCKED_2FA
  → inventory.record_verification writes accounts.availability='locked_2fa'   [table accounts, column availability]
  → found_at_verification → _note (accounts.notes) + queue_reset (tasks: reset_cloud_password)
  → reset_task 'wait' → cloud_password.park → set_availability(QUARANTINED, disposition=WAITING,
       waiting_kind='twofa_reset', until=<Telegram date>)                     [accounts.availability='quarantined',
                                                                               disposition='waiting', waiting_until, waiting_kind]
Query: GET /accounts?twofa_waiting=true
  → AccountFilter(twofa_waiting=True)  (accounts.py:149)
  → inventory._apply:136  WHERE availability='locked_2fa' OR disposition='waiting'   (an OR, deliberately)
Frontend: InventoryPage tab "2FA Waiting" (value TWOFA_WAITING)
  → count = mix.locked_2fa + dispo.waiting   (InventoryPage.tsx:1710)
```

- **Table:** `accounts`. **Model:** `Account` (`models.py:289`). **Status column:** `availability` (`locked_2fa`) and/or `disposition` (`waiting`) + `waiting_kind`/`waiting_until`.
- **Backend query:** `inventory._apply` `twofa_waiting` branch = `OR(availability=LOCKED_2FA, disposition=WAITING)` (`inventory.py:136-142`).
- **Tab:** **2FA Waiting** (`InventoryPage.tsx:1696-1718`), one tab over both halves (D59), shown only when the sum > 0.

A **wall** number instead goes to **Dead** (`?disposition=dead`, `InventoryPage.tsx:1734` via `FATE_TABS`).

---

## 10. Inventory state mapping (every `?` filled from code)

```
Imported account
│
├── Verified alive, no 2FA          → availability=sellable        → Inventory ▸ Sellable   (?availability=sellable)
├── Verified alive, we hold pw      → availability=sellable        → Inventory ▸ Sellable   (drawer reveals pw)
├── Verified alive, 2FA gap         → availability=locked_2fa      → Inventory ▸ 2FA Waiting (?twofa_waiting=true)
├── 2FA reset running               → quarantined + disposition=waiting + waiting_kind=twofa_reset
│                                                                    → Inventory ▸ 2FA Waiting (?twofa_waiting=true)
├── twofa_wall (never signed in)    → quarantined + disposition=dead + twofa_wall=1
│                                                                    → Inventory ▸ Dead       (?disposition=dead)
├── Verified dead (Telegram no auth)→ quarantined + disposition=dead → Inventory ▸ Dead       (?disposition=dead)
├── Verified banned                 → quarantined + disposition=banned → Inventory ▸ Banned   (?disposition=banned)
├── Unreachable (network)           → availability unchanged, verify_result=unreachable
│                                                                    → stays in prior tab; header "Fresh exit · N"
├── Duplicate (buyer said so)       → quarantined + disposition=duplicate → Inventory ▸ Duplicate (?disposition=duplicate)
├── Frozen (buyer/Telegram)         → quarantined + disposition=frozen → Inventory ▸ Frozen   (?disposition=frozen)
├── Sessions reset waiting (D57)    → quarantined + disposition=waiting + waiting_kind=sessions
│                                                                    → Inventory ▸ 2FA Waiting (rides the same OR tab)
├── Set aside by hand, no fate      → quarantined + disposition=NULL → Inventory ▸ Set aside  (?availability=quarantined + undispositioned)
├── Offered (mid-sale)              → availability=offered          → Inventory ▸ Offered
└── Sold                            → availability=sold             → Inventory ▸ Sold        (?availability=sold)
```

Broken **files** (orphans, unreadable, collisions — never became accounts) live in `quarantine_items`, shown on the import report's **Broken** view / QuarantinePanel, **not** in Inventory. *(All verified: `InventoryPage.tsx:1690-1750`, `inventory._apply`, `states.AccountDisposition`.)*

---

## 11. Database relationships

Full ER diagram + keys/indexes in `IMPORT_DATABASE_RELATIONSHIPS.md`. The import-relevant core:

- `imports` 1─* `import_items` (FK `import_id`, CASCADE)
- `imports` 1─* `accounts` (FK `import_id`, **SET NULL**)
- `imports` 1─* `quarantine_items` (FK `import_id`, SET NULL)
- `proxies` 1─* `accounts` (FK `proxy_id`, SET NULL)
- `accounts` 1─* `account_events` (FK `account_id`, CASCADE)
- `accounts` 1─* `tasks` (no FK; `tasks.account_id` is a plain int used for the per-account lease guard, `models.py:124`)
- `accounts` 1─* `offers` / `sales` (by `account_phone`, denormalised so money survives account purge)

`accounts.phone` is **UNIQUE** across live and soft-deleted rows — the basis of duplicate detection (`models.py:295`, `importing.py:1504-1510`).

---

## 12. Import History / Health — how counts are generated

- **Import History rows** (`GET /imports` → `imports.list_imports`, `imports.py:341`): `found/imported/duplicates/quarantined` come from the stored `imports` row; **`admitted`** and **`refused`** are computed live off `accounts` (not from `import_items`) — `admitted` = undeleted rows whose disposition is not (dead|banned); `refused` = rows with disposition in (dead|banned); `twofa_wall` = rows with `twofa_wall=1` (`imports.py:375-421`). These three are **counted off the `accounts` table**, deliberately, so the row agrees with the Dead tab (§262 in the code).
- **Health scan** (`GET /imports/{id}/scan` → `importing.scan_status`, `importing.py:885`): reads the **newest `verify_account` task per account** for progress, and buckets settled accounts via `_scan_bucket` (`importing.py:867`) — which maps a `locked_2fa` / `waiting·twofa_reset` account to `needs_2fa`, otherwise to `verify_result`. `twofa_wall` is counted off `accounts.twofa_wall` (`importing.py:1022`). `readiness` comes from `readiness.summarise`.
- **Same account can appear in multiple counts:** yes — `admitted`+`refused` partition the accounts, but `twofa_wall` is an *overlapping* count over the same rows (a wall session is both `refused` and `twofa_wall`), and the code explicitly documents that these are two populations, not subsets (`imports.py:404-410`).
- **Wall accounts** are represented as `refused` + `twofa_wall`, with a note line. **Dead/refused** are `refused`, disposition dead/banned, Dead tab. *(All observed.)*
- **UI counts from different stages:** yes — the wizard's tiles read `scan` (live, off `accounts`+tasks) while the History row reads `imports.list_imports` (off `accounts`). Both now count admitted/refused off `accounts`, so they agree; the copy-phase progress (`task.result.progress`) counts off the in-flight `ImportReport` (`worker.progress_payload`).

---

## 13. Failure & retry workflows

Full matrix in `IMPORT_FAILURE_RETRY_WORKFLOWS.md`. Headline behaviours:

- **Per-pair isolation:** each pair commits in its own transaction; a failure at pair 24 leaves 23 imported (`importing.run:1259-1281`). An unexpected per-pair error → quarantined as *"unexpected failure"*, counted under `failed`, run continues.
- **Vault locked:** refused **before** a run row exists at the API (`imports.py:138`) and at `Importer.run` (`importing.py:1206`); a lock mid-run closes the run failed and the worker **defers** (not fails) the task for 60s up to 1 day (`worker.py:1222-1252`).
- **Invalid session / Telegram refusal (dead/banned):** the account is **set aside** (`refuse_account`, D69) — row kept, pair kept in vault, Dead/Banned tab. Not retried as a failure.
- **2FA gap:** parked `locked_2fa`, reset queued (§8).
- **Wall / password-only:** dead → Dead tab, **no** reset (§8).
- **Duplicate:** normal outcome, `ImportItem(duplicate)`, no row created.
- **Unreachable (proxy/handshake):** **never demotes** (`verification.py:390`); one immediate `reproxy_and_verify` retry per import-queued proof (`worker.py:312`); then the hourly `unreachable_sweep` ladder (1h,3h,6h,12h,daily for 14 days — `unreachable.py`), then a one-time human proposal.
- **Flood wait:** deferred past Telegram's own figure, lane halved (`worker.py:1193`).
- **API/provider failure, timeout, unreadable service chat, malformed file, missing sidecar, DB error:** all handled — see the failure file.
- **Task retries:** `max_attempts=3`, exponential backoff `min(60, 2**attempts)`s (`worker.py:1260-1264`); DEAD tasks can be dismissed or retried from the UI.

---

## 14. Background / delayed workflows that change an imported account later

From `jobs.py` (all enqueue one task per account; none dial in the scheduler):

| Job | Interval | Can it change an imported account? |
|---|---|---|
| `verify_sweep` | 12h | Re-verifies stale sellable/unverified/held → can move to dead/banned/locked_2fa (`verification.stale_candidates`). |
| `twofa_sweep` | 1h (switch) | **Starts the cloud-password reset** for `locked_2fa` gap rows; `park_gap_rows` moves a sellable-with-gap → locked_2fa. Excludes wall sessions. |
| `possession_sweep` | 1h | Releases Waiting rows whose date passed; re-queues 2FA reset on the day; signs other devices out. |
| `unreachable_sweep` | 1h (switch) | Fresh exit + re-verify for unreachable streaks. |
| `consistency_sweep` | 24h | Re-verifies "set aside as dead but session alive" rows (the only thing it *acts* on). |
| `clear_sweep` | 10m (switch) | Queues `scrub_account` for new sellable stock (deletes chats at Telegram). |
| `check_proxies` | 1h | Exit health → affects readiness, not availability. |
| `reconcile_all` | 6h | Can mark an account sold/blocked/rejected from buyer chat records. |

**Answer:** yes — several background jobs can move an imported account's state hours or days later. The two that matter most for 2FA are `twofa_sweep` (starts resets) and `possession_sweep` (releases after the wait).

---

## 15. State machine

Full transitions in `IMPORT_STATE_MACHINE.md`. States that actually exist (`states.Availability` + `AccountDisposition`):

```
Availability:   unverified · sellable · held · locked_2fa · offered · sold · quarantined
Disposition (only while quarantined): frozen · banned · dead · deleted · waiting · duplicate · NULL(set-aside)
```

Core path: `NEW(unverified) → verify → {sellable | locked_2fa | quarantined·dead | quarantined·banned}`. `locked_2fa → quarantined·waiting(twofa_reset) → [7d] → sellable`. `quarantined·dead → (Telegram later says alive) → sellable` (D69 reversal). `sellable → offered → sold` (terminal).

---

## 16. Code reference map (index)

| Concern | File · symbol · line |
|---|---|
| Preview (no copy) | `services/importing.py · preview` :290 |
| Import run | `services/importing.py · Importer.run` :1182 |
| Per-pair processing | `services/importing.py · Importer._process` :1396 |
| Account creation | `services/importing.py · Importer._create_account` :1672 |
| Sidecar parse / 2FA flags | `domain/sidecar.py · parse_sidecar` :278, `twofa_present` :129, `twofa_wall` :106 |
| Schedule scan | `services/importing.py · schedule_scan` :757 |
| Health scan status | `services/importing.py · scan_status` :885, `_scan_bucket` :867 |
| Verify | `services/verification.py · verify_account` :274 |
| 2FA gap → locked_2fa | `services/verification.py` :459 |
| Telegram whoami / 2FA | `infra/telegram/telethon_gateway.py · whoami` :393, `has_cloud_password` :592 |
| Refuse (dead/banned) | `services/inventory.py · refuse_account` :664 |
| Cloud-password reset | `services/cloud_password.py · reset_task` :294, `queue_reset` :161, `sweep` :387 |
| Wall guard | `domain/sidecar.py` :43,106; `cloud_password.py` :170,213 |
| Possession / waiting release | `services/possession.py · sweep` :458 |
| Unreachable ladder | `services/unreachable.py` |
| Inventory filter | `services/inventory.py · _apply` :126, `list_accounts` :182 |
| Import routes | `api/routes/imports.py` |
| Account filter (params) | `api/routes/accounts.py` :143, :168 |
| Worker handlers | `server/worker.py` (`_import_path` :192, `_verify_account` :276, `_reset_cloud_password` :508) |
| Scheduled jobs | `server/jobs.py · JOBS` :50 |
| Import UI | `web/src/features/imports/ImportWizard.tsx`, `PreviewReview.tsx`, `HealthScan.tsx` |
| Inventory tabs | `web/src/features/inventory/InventoryPage.tsx` :1690 |

---

## 17. Remaining issues (severity-ranked)

### Critical
- **None found.** No path in the current code produces wrong stock, lost data, an unsafe reset, or incorrect selling for the import/2FA flow. The import #17 outcome is correct by design.

### Fixed this session
- **F1 (was a latent gap) — a wall session Telegram proves alive now reaches 2FA Waiting.** `verification.verify_account` clears `twofa_wall` on an ALIVE/NEEDS_2FA dial so `cloud_password_gap` applies and the number parks as `locked_2fa` with a reset, instead of landing `sellable` behind a password a buyer refuses. Telegram is authoritative (same principle as `twofa_present`); a real wall verifies dead and is untouched. 2 tests. *(Directly serves the operator's "2FA should go to 2FA Waiting" concern for the recoverable edge case.)*
- **F2 — the `sold`-row stale-fate bug (M1).** See M1 above.

### High
- **H1 — a wall session was indistinguishable from ordinary dead stock. FIXED / BUILT (2026-09-18, operator delegated the decision).** A "2FA" folder of wall sessions produced "dead" rows an operator expecting 2FA Waiting reads as failure, and there was no way to tell "never signed in, unrecoverable" from "was good, later revoked". I decided **against** attempting recovery (a reset needs a signed-in session the wall never had; building that would reintroduce §240's dead-task storm or destroy accounts), **against** a separate tab (D69 merged "dead stock" precisely to avoid two screens), and **against** skipping the verify dial (trades away D41 + F1). Instead `twofa_wall` is now **first-class and legible**: a **"never signed in" pill** on the Inventory row, a **`?twofa_wall=true` filter** + removable chip + a `twofa_wall` count in `/accounts/stats`, and a **"See these" deep-link** on the post-import Health scan and report modal. Files: `inventory.py`, `accounts.py`, `schemas.py`, `client.ts`, `InventoryPage.tsx`, `HealthScan.tsx`, `ImportWizard.tsx`, `ImportsPage.tsx`, `ImportReportModal.tsx`; 2 tests; `ruff` + `tsc` clean.

### Medium
- **M1 — `sold` rows kept a stale fate. FIXED (2026-09-18).** The `reconciliation` door to `sold` (`reconciliation.py:786-805`) cleared **none** of the parked/fate fields; settlement (`settlement.py`) and the hand sale (`inventory.record_manual_sale_state`) cleared `disposition`/`held_reason` but not `waiting_*`. **17 live rows** affected: 9 `sold·waiting·twofa_reset`, 1 `sold·dead·twofa_reset`, 7 `sold·dead`. The 8 `*·dead` ones showed in **both** Sold and Dead tabs (the Dead filter has no availability constraint). **Fix:** all three doors to `sold` now clear `disposition`/`held_reason`/`waiting_until`/`waiting_kind`; repair migration **`a9d3f1c72e64`** (new head; runs on next app start) cleans the 17 existing rows — money and `sold_offer_id` untouched. New test in `tests/test_p1_reconciliation.py`.

### Low
- **L1 — 12 historical `dead` `reset_cloud_password` tasks** (10 "sold account", 2 "key is not registered"), a burst at 2026-09-18T06:36, from accounts that sold between queue and run, or wall sessions that predated the §240 guard. No current effect; dismissable. *(Observed.)*
- **L2 — `verification_skipped` health-scan branch is only reachable via the CLI** (`POST /imports` hardcodes `verify_after=True`; the three switches are accepted-and-ignored — `imports.py:176-188`). Not a bug (documented CLI path), but a reader of the API alone would think it dead code. *(Observed.)*
- **L3 — the three request switches (`verify_after`, `check_proxies`, `scan_conversations`) on `ImportRequest` are ignored by the HTTP path** but still stored on the run row from the worker payload (always True). Cosmetic API-contract drift.

### Documentation vs implementation
- The code's own doc-comments (D-numbers, §-numbers) match the implementation closely — they are the most reliable "documentation" in the repo. I did **not** find a place where `docs/*.md` contradicts the code on the 2FA/import flow that isn't already annotated in-code. The `README`/API docs describe the CLI `verify_after=False` path, which is real (§L2). **No material documentation mismatch found for this flow.** *(Observed; a full docs audit was out of scope.)*

### Test coverage / other
- 207 test files exist; a full-suite run needs the app stopped and Chrome closed on this laptop (memory), so I did **not** run it as part of this read-only audit. **Not verified from current implementation:** the exact current pass/fail count.

---

## 18. Risk assessment

| Risk | Likelihood | Impact | Mitigation in code |
|---|---|---|---|
| A 2FA number silently sells behind an unremoved password | Low | High (spent offer) | `cloud_password_gap` → `locked_2fa` before it can be offered; `selling` pre-flight refuses it (`selling.py:253, 518`); consistency sweep backstops (`consistency.py:178`). |
| A wall session gets a reset it can't complete | Very low | Wasted tasks | Refused in `queue_reset`/`request_reset`/`sweep` (§8). Historically produced the 2 dead tasks in L1. |
| Two clients on one session file (corruption) | Very low | High | Per-account lease (`verification._acquire_lease`), `claim_one` busy-account guard (`worker.py:1005-1032`). |
| Unreachable proxy turns whole stock dead | Very low | High | Unreachable never demotes (`verification.py:390`); ladder retries (`unreachable.py`). |
| Race: two imports of same folder | Low | Noise | UNIQUE phone + per-pair txn + in-flight guard (`imports.py:163`). |

---

## 19. Final end-to-end summary

When you click **Import**: the browser POSTs the folder to `/imports`, which validates the path and the vault and enqueues an `import_path` worker task. The worker scans the folder, and for **each `.session`+`.json` pair** decides duplicate / orphan / broken / new, copies the good ones into the encrypted vault, and creates an **`accounts`** row as **`unverified`** — reading the sidecar's 2FA hints into `twofa_present` (a password exists) and `twofa_wall` (saved at the wall, never signed in). It then queues one **`verify_account`** task per account. Each verify **dials Telegram** through the account's SOCKS5 exit and asks three questions: *is this session authorised* (`whoami`), *is a cloud password set* (`has_cloud_password`), *who else is signed in* (`sessions`). The answer decides the account's fate:

- **alive, no/held password →** `sellable` → **Sellable** tab.
- **alive, password Telegram confirms but we don't hold →** `locked_2fa` → **2FA Waiting** tab, and a **7-day `account.resetPassword`** is queued; after the wait the possession sweep re-asks, and only Telegram's *ok* returns it to `sellable`, re-verified.
- **not authorised (a wall session that was never signed in, i.e. your import) →** `dead` → **Dead** tab, **no reset possible**.
- **banned / frozen / deleted / duplicate →** the matching fate tab.
- **unreachable →** unchanged, retried (fresh exit, then the hourly ladder).

For **import #17 specifically**, all 27 files were either already-dead duplicates, dead wall sessions, or one live account that sold — **none were recoverable-2FA numbers**, so **none went to 2FA Waiting and no reset started, and that is correct**. The recoverable-2FA workflow itself is working (12 accounts are in 2FA Waiting right now with resets running). The gap is one of **expectation and labelling**, not of implementation: a "2FA" folder of wall sessions can never be reset, and the clearest signal of that is the **pre-scan's password-wall warning**, which is skipped when you import without pre-scanning.

---

*Generated 2026-09-18. Every `file:line` reference is to the working tree at audit time (branch `main`, HEAD `0e49245`). Where the live database is cited, it is `data/app.db` read read-only.*
