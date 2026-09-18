# Import — Deep 2FA Workflow Audit

Companion to `IMPORT_ACCOUNTS_FULL_WORKFLOW_AUDIT.md`. This is the **most important** file for your question. Everything here is verified against the current code and the live `data/app.db`.

---

## A. How is 2FA detected?

Three sources, in order of authority: **Telegram (live) > sidecar `twoFA`/`twofa_protected` > sidecar `twofa_state`**.

### A.1 Library and calls (Telethon)

- `functions.account.GetPasswordRequest()` → `result.has_password` → `TelethonAccountSession.has_cloud_password()` returns `bool | None` (`app/server/infra/telegram/telethon_gateway.py:592-596`).
- The sign-in exception `errors.SessionPasswordNeededError` → `VerifyResult(VerifyOutcome.NEEDS_2FA, "a cloud password is set")` (`telethon_gateway.py:430`).
- `functions.account.ResetPasswordRequest()` → `ResetPasswordOk | ResetPasswordRequestedWait | ResetPasswordFailedWait` → `reset_cloud_password()` (`telethon_gateway.py:598-608`).

### A.2 Detection at **import** (from the file)

`domain/sidecar.py`:

- **`twofa_present`** (`sidecar.py:129-154`): `True` if the sidecar carries a non-empty `twoFA` string **or** `twofa_protected` is truthy. Written to `accounts.twofa_present`; the string itself is encrypted into `accounts.twofa_password_enc` (`importing.py:1709`).
- **`twofa_wall`** (`sidecar.py:106-127`): `True` **only if** `twoFA` is empty **and** `twofa_state` (lowercased) ∈ `WALL_STATES = {"wall_only","session_dead"}` (`sidecar.py:43`). Written to `accounts.twofa_wall` (`importing.py:1708`).
- Note the deliberate exclusion (`sidecar.py:129-154` docstring): the **wall is not a third way to say `twofa_present`** — because if it were, `cloud_password_gap` would be true and every consumer would offer a reset the wall session can never make.

### A.3 Detection at **verification** (from Telegram — authoritative)

`verification.verify_account` (`verification.py:274`):

- Reads `has_cloud_password()` for an ALIVE/NEEDS_2FA dial (`verification.py:360-365`).
- **Override in both directions, when read** (`verification.py:439-441`): `if cloud_password is not None and cloud_password != bool(account.twofa_present): account.twofa_present = cloud_password`. A `None` ("would not say") leaves the sidecar's word standing.
- NEEDS_2FA path also force-sets `twofa_present=True` (`verification.py:434`).

### A.4 Where detection happens — all places

1. **Import** — sidecar → `twofa_present`, `twofa_wall` (`importing.py:1705-1708`).
2. **Verification** (import health scan, `verify_sweep`, manual verify, reproxy) — Telegram `has_cloud_password` overrides (`verification.py:439`).
3. **Rescan `name_wall_sessions`** — re-reads the vault sidecar and re-writes `twofa_wall`+note, **never** `twofa_present` (`importing.py:677-754`; the docstring at :690 explains why writing `twofa_present` here caused a bug).
4. **Selling reconciliation / outcomes** — a buyer's `SECRET_REQUIRED`/`TWO_STEP_REFUSED` reply → `_TWO_FA` outcome → `LOCKED_2FA` (`outcomes.py:84,100`).

### A.5 Which source is authoritative when they disagree

- For **"is a cloud password set"** (`twofa_present`): **Telegram** (`has_cloud_password`) wins over the sidecar (`verification.py:439`).
- For **"was this saved at the wall"** (`twofa_wall`): the **file** is the only writer; Telegram never sets it (`models.py:351-353`). Telegram's answer for a wall session is simply `dead`.

### A.6 The decision logic in plain English

> At import, believe the file: if it carries a password string or says "protected", mark `twofa_present`; if it says it was saved at the wall (`wall_only`/`session_dead`) with no password, mark `twofa_wall` instead. Then dial Telegram. Whatever Telegram says about the password overrides the file. If Telegram says the account is alive and has a password we don't hold **and it wasn't a wall session**, park it in 2FA Waiting and start the 7-day reset. If Telegram says the session isn't authorised (which is what a wall session always answers), it's dead → Dead tab, and no reset is possible.

---

## B. Every 2FA-related state (verified from code + live DB)

| State / signal | Where it lives | Meaning | Signed-in session? | Password available to us? | Recoverable? | Reset possible? | Inventory destination |
|---|---|---|---|---|---|---|---|
| **Normal** | `twofa_present=0, twofa_wall=0` | no cloud password | yes | n/a | n/a | n/a | Sellable |
| **`twofa_present`, pw held** | `twofa_present=1, twofa_password_enc≠NULL` | password we hold | yes | **yes** | already usable | not needed | Sellable (drawer reveals pw for a buyer) |
| **`cloud_password_gap`** | property: `twofa_present=1 ∧ pw NULL ∧ twofa_wall=0` (`models.py:357`) | recoverable 2FA | yes | no | **yes** | **yes** | routed to `locked_2fa` |
| **`LOCKED_2FA`** | `availability='locked_2fa'` (enum `states.py:25`) | parked recoverable 2FA | yes | no | yes (reset queued) | yes | **2FA Waiting** |
| **`waiting · twofa_reset`** | `availability='quarantined', disposition='waiting', waiting_kind='twofa_reset'` | reset running its 7 days | yes | no | in progress | in progress | **2FA Waiting** |
| **`twofa_wall`** = `cloud_password_unreachable` | `twofa_wall=1` (property `models.py:379`) | saved at wall, never signed in | **no** | no | **no** | **no** | **Dead** (`quarantined·dead`) |
| **sidecar `wall_only` / `session_dead`** | `twofa_state` string (not a DB state) | registrator's word for a wall session | no | no | no | no | → becomes `twofa_wall` |

**Distinct meanings — do NOT conflate:**

- `twofa_present` ("a password exists") is *not* `cloud_password_gap` ("a password exists that we can't sign in past and can remove"). A held password is `twofa_present` but not a gap.
- `LOCKED_2FA` (availability) ≠ `waiting·twofa_reset` (disposition) — the first is *before* the reset, the second is *during*. They are two halves of one mechanism and share the **2FA Waiting** tab via an SQL `OR` (`inventory.py:136`).
- `twofa_wall` / `wall_only` / `session_dead` are the **unrecoverable** family — the opposite of the above. They land in **Dead**.
- There is no enum value literally named `twofa_wall` or `wall_only` or `session_dead` in `Availability`/`AccountDisposition` — those are a boolean column and sidecar strings respectively. *(Observed — `states.py`.)*

Live counts (2026-09-18): 12 `locked_2fa/waiting·twofa_reset`; 28 `twofa_wall=1` (all dead); 0 `sellable` with an open gap (the park path is keeping up).

---

## C. Case A — Recoverable 2FA (signed in + cloud password + we don't have it)

- **How detected:** verify dial → `whoami`=ALIVE, `has_cloud_password()`=True, `twofa_password_enc` NULL, `twofa_wall`=0 → `account.cloud_password_gap` true → `verification.py:459` sets `availability := LOCKED_2FA`; `parked` flag true (`verification.py:505`).
- **DB state written:** `availability='locked_2fa'`, `twofa_present=1`, `verify_result='alive'`, `last_verified_at`, `AccountEvent(verified, to=locked_2fa)`.
- **Becomes LOCKED_2FA:** yes.
- **Goes to 2FA Waiting:** yes (the `locked_2fa` half).
- **Reset queued:** yes — `cloud_password.found_at_verification` (`verification.py:562` → `cloud_password.py:90`): writes a note and, **if the "clear cloud passwords automatically" switch is on** (`clear_cloud_passwords_automatically`), calls `queue_reset` → `tasks(reset_cloud_password)`. If the switch is off, the hourly `twofa_sweep` is the safety net (`cloud_password.sweep:387`).
- **Which worker handles reset:** `worker._reset_cloud_password` (`worker.py:508`) → `cloud_password.reset_task` (`cloud_password.py:294`), in the **interactive** lane (rank 1, so it isn't stuck behind clears — `worker.py:943`).
- **What happens during reset:** `client.reset_cloud_password()` (`telethon_gateway.py:598`):
  - `ok` → `twofa_present=False`, `twofa_password_enc=None`, `availability→SELLABLE`, enqueue a re-verify, optionally queue a clear; note "removed; back in stock" (`cloud_password.py:326-358`).
  - `wait` → `park(until=Telegram date or now+7d)` → `quarantined·waiting·twofa_reset` (`cloud_password.py:359-361`).
  - `retry` (FailedWait) → `park(until=retry date or now+1d)` (`cloud_password.py:363-376`).
  - frozen → `outcomes.file_telegram_freeze` → `quarantined·frozen` (`cloud_password.py:310-319`).
- **If reset succeeds:** account returns to **Sellable**, re-verified.
- **If reset fails / times out:** stays parked with Telegram's date; the hourly `possession.sweep` re-queues the reset on the day (`possession.py:483-487`).
- **How it moves afterward:** `waiting·twofa_reset` → (day arrives) `possession.sweep` re-queues reset → `ok` → `sellable`.

### Also: `has_2fa` / stored password
An account whose sidecar carried the `twoFA` string imports as `twofa_present=1` **with** `twofa_password_enc` set — this is **not** a gap (`cloud_password_gap=False`). It stays sellable; the drawer can reveal the password for a buyer that asks. Selling pre-flight does not stop it.

---

## D. Case B — Password wall / never signed in (your import #17)

- **Exact detection:** at import, `sidecar.twofa_wall` from `twofa_state ∈ {wall_only, session_dead}` with empty `twoFA` (`sidecar.py:106`). At verify, `is_user_authorized()` returns False → `VerifyOutcome.DEAD, "Telegram holds no authorisation"` (`telethon_gateway.py:397`).
- **Exact state:** `availability='quarantined'`, `disposition='dead'`, `twofa_wall=1`, `verify_result='dead'`. Note carries the wall line + Telegram's sentence (`refuse_account`, `inventory.py:664`).
- **Recoverable:** **no** (never signed in).
- **Reset attempted:** **no** — guarded in four places:
  - `queue_reset` returns False for `twofa_wall` (`cloud_password.py:170`).
  - `request_reset` (drawer button) raises a plain-English refusal (`cloud_password.py:213-221`).
  - `park_gap_rows` and `sweep` exclude `twofa_wall=1` (`cloud_password.py:140, 418`).
  - `cloud_password_gap` is False by construction (`models.py:376`).
- **Reset task incorrectly created?** No, not in current code. (Historically, before §240, it could — the 2 dead "key is not registered" tasks in the live DB are that history.)
- **Where in Inventory:** **Dead** tab (`?disposition=dead`).
- **Counted as:** `refused` in the import history/report, **and** separately as `twofa_wall` (an overlapping count over the same rows — `imports.py:404-421`). Not counted as `wall_only`/`session_dead` anywhere (those are file strings, not DB states).
- **Future scans/imports:** a re-dial answers dead again; a re-import is a duplicate (this is exactly the 23 duplicates of import #17); an explicit *Scan again* re-writes the wall note via `name_wall_sessions`.

**This distinction is verified from the current code, 2026-09-18 — not from documentation.**

---

## E. Trace: what happens when 2FA is detected (recoverable)

```
Account imported (unverified, twofa_present from sidecar)
  ↓ verify_account leases + dials
Telegram verification: whoami=ALIVE
  ↓ has_cloud_password() = True   (telethon_gateway.py:592)
Cloud password detected
  ↓ verification.py:439  twofa_present := True (Telegram authoritative)
System decides: SELLABLE + cloud_password_gap → LOCKED_2FA   (verification.py:459)
  ↓ inventory.record_verification
Database state: accounts.availability='locked_2fa'; AccountEvent(verified→locked_2fa)
  ↓ verification.py:562  found_at_verification
Queue/task: note appended; if automatic → enqueue reset_cloud_password   (cloud_password.py:104)
  ↓
Inventory: 2FA Waiting tab (locked_2fa half)
  ↓ reset_task runs → Telegram 'wait' → park
2FA Waiting: quarantined·waiting·twofa_reset, waiting_until = <Telegram +7d>
  ↓ possession.sweep on the day → re-queue reset
Reset: reset_task → 'ok' → twofa_present=False, availability=SELLABLE, re-verify enqueued
  ↓
Re-verification: verify_account → alive → SELLABLE confirmed
  ↓
Final state: Sellable
```

**Edge answers:**
- **Password known (stored):** not a gap — stays sellable, no reset.
- **Password unknown:** the gap path above.
- **Session signed in:** required for the whole path.
- **Session not signed in (wall):** dead → Dead tab, no reset (Case B).
- **Reset succeeds:** → Sellable, re-verified.
- **Reset fails:** parked with Telegram's retry date; swept again.
- **Telegram rejects the session mid-reset:** `_open` raises; if it's a frozen account → filed frozen; otherwise the exception surfaces and the task retries/dies.
- **Vault locked:** `reset_cloud_password` task deferred by the worker (`worker.py:1222`).
- **API/provider fails:** task fails → retry (3×) → dead; dismissable/retryable.
- **Verification times out:** UNREACHABLE — never demotes; retried via reproxy + ladder.

---

## F. Inventory routing for a 2FA number — exact chain

```
Table:     accounts
Model:     Account (app/server/infra/models.py:289)
Columns:   availability='locked_2fa'  and/or  disposition='waiting' + waiting_kind='twofa_reset' + waiting_until
Backend query: inventory._apply, twofa_waiting branch (inventory.py:136):
             WHERE deleted_at IS NULL AND (availability='locked_2fa' OR disposition='waiting')
API:       GET /accounts?twofa_waiting=true  → accounts.list_accounts (accounts.py:168,174)
API response: AccountSummary rows (availability, disposition, waiting_until, twofa_present, …)
Frontend page: InventoryPage (features/inventory/InventoryPage.tsx)
Tab:       "2FA Waiting" (value TWOFA_WAITING), count = mix.locked_2fa + dispo.waiting (InventoryPage.tsx:1710)
Component:  the table row; the Ready cell shows a countdown for waiting rows (waitingOn/countdown, :181,:194)
```

**Why it appears in that tab:** because its `availability` is `locked_2fa` (the problem) or its `disposition` is `waiting` (the way out), and the tab's filter is an SQL `OR` over exactly those two — one worklist, two halves (D59). A **wall** number is not here; it is in **Dead** because its `disposition='dead'`.

---

## G. Second verification pass (required by the audit rules)

Re-checked against code and DB:

- **2FA detection mechanism:** ✔ `GetPasswordRequest.has_password` + `SessionPasswordNeededError` (telethon_gateway).
- **`twofa_present`:** ✔ sidecar OR flag, Telegram override (sidecar.py:129, verification.py:439).
- **`twofa_wall`:** ✔ file-only, `WALL_STATES`, excluded from `twofa_present` and every reset path (sidecar.py:43,106; cloud_password guards).
- **`LOCKED_2FA`:** ✔ real `Availability` enum; set at verification.py:459 and settlement.py:2820.
- **cloud password gap:** ✔ `models.py:357`.
- **reset eligibility:** ✔ signed-in only; wall refused (cloud_password.py:161,194).
- **Inventory routing:** ✔ `OR(locked_2fa, waiting)` (inventory.py:136; InventoryPage.tsx:1710).
- **DB tables:** ✔ `accounts` (state), `tasks` (reset), `account_events` (history), `audit_events`.
- **Import History counts:** ✔ admitted/refused/twofa_wall off `accounts` (imports.py:375-421); health `needs_2fa` bucket off `_scan_bucket` (importing.py:867).
- **State transitions:** ✔ see `IMPORT_STATE_MACHINE.md`.

All confirmed consistent between code and live data.
