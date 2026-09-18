# Import — Failure & Retry Workflows

Companion to `IMPORT_ACCOUNTS_FULL_WORKFLOW_AUDIT.md`. For each failure: does the whole import stop, does only that account stop, is it retried and how many times, queued, marked dead, set aside, noted, shown in History, notified, re-importable.

---

## Guiding rules (verified)

- **Per-pair isolation:** each pair commits in its own `session_scope()`; a failure at pair *n* leaves *n-1* imported (`importing.run:1259`).
- **Custody ≠ admission:** a readable pair is always taken into the vault and given an `unverified` row; only Telegram's answer refuses it (D41/D69).
- **Unreachable never demotes:** a network failure is not a fact about the account (`verification.py:390`).
- **Task retries:** `max_attempts = 3`, backoff `min(60, 2**attempts)`s; then DEAD (`worker.py:1253-1264`). DEAD tasks are dismissable/retryable from the UI (`imports.py:706,751`).

---

## Failure matrix

| Failure | Import stops? | Only that account? | Retried? | Queued? | Marked dead? | Set aside? | Note? | History? | User notified? | Re-importable? |
|---|---|---|---|---|---|---|---|---|---|---|
| **Vault locked (at start)** | Yes (refused before run) | — | Task **deferred** 60s, up to 1 day | Yes (stays pending) | No | No | — | Shows "Waiting for the vault" | UI callout (`ImportWizard.tsx:419`) | n/a |
| **Vault locked (mid-run)** | Run closed failed; pairs already in kept | — | Worker defers + re-runs folder | Yes | No | No | — | run=failed | callout | Yes (rest as duplicates) |
| **Invalid session (bad `.session`)** | No | Yes | No (deterministic) | No | No (it's a *file* fault) | Quarantined `BAD_SESSION` | Yes (quarantine note) | Report ▸ Broken | quarantine badge | Yes |
| **Bad/unreadable sidecar** | No | Yes | No | No | No | Quarantined `BAD_SIDECAR` | Yes | Report ▸ Broken | badge | Yes |
| **Missing half (orphan)** | No | Yes | Auto-resolves when other half arrives | Held in quarantine | No | Quarantined `ORPHAN_*` | Yes | Report ▸ Broken | badge | Yes (auto-resolve) |
| **Missing sidecar, rebuildable** | No | Yes | — | No | No | **Rebuilt & imported** | Note "sidecar rebuilt" | Imported | — | — |
| **Telegram: dead (no auth) / wall** | No | Yes | Re-dial on Scan again | No | **Yes → `disposition=dead`** | Yes (D69, row kept) | Yes (Telegram's sentence) | refused count; Dead tab | notice if many | Yes (duplicate) |
| **Telegram: banned** | No | Yes | — | No | Yes → `disposition=banned` | Yes | Yes | refused; Banned tab | — | Yes (duplicate) |
| **2FA gap (recoverable)** | No | Yes | Reset queued; swept hourly | Yes (`reset_cloud_password`) | No | Parked `locked_2fa` | Yes | health `needs_2fa` | 2FA Waiting | — |
| **2FA wall / password only** | No | Yes | No reset (guarded) | No | Yes (dead) | Yes (Dead) | Yes (wall + verdict) | refused + twofa_wall | pre-scan warning | Yes (duplicate) |
| **Duplicate** | No | Yes | — | No | No | No (no row) | — | duplicates count | — | Yes (normal) |
| **Unreachable (proxy/handshake)** | No | Yes | **1×** immediate reproxy; then ladder 1h→3h→6h→12h→daily/14d | Yes (`reproxy_and_verify`, then `unreachable_sweep`) | Never automatically | No (stays in pool) | Streak columns | health `unreachable`/`retrying` | header "Fresh exit · N"; one-time proposal after 7d | — |
| **API/provider failure** | No | Yes | Task retry 3× → dead | Yes | No | No | task `last_error` | task shows failed/dead | notice "background work gave up" | retry/dismiss |
| **Timeout (Telegram no handshake)** | No | Yes | Treated as UNREACHABLE (never dead) | Yes (reproxy) | No | No | `_who_stalled` detail | unreachable | — | — |
| **Unreadable service chat (login code)** | No (selling only) | Yes | — | No | No | No | `_explain_missing_code` | — | drawer message | — |
| **Malformed file (not text)** | No | Yes | No | No | No | Quarantined `BAD_SIDECAR` | Yes | Report ▸ Broken | badge | Yes |
| **DB error mid-pair** | No (caught) | Yes | Quarantined "unexpected failure", `failed++` | No | No | Quarantined | Yes | Broken + failed | — | Yes |
| **Two imports of same folder** | Loser caught per-pair | Yes | In-flight guard returns first task | — | No | No | — | one extra run at worst | — | Yes |
| **Worker down** | Import can't start | — | Starts when worker returns | Stays pending | No | No | — | "Queued, but nothing is running it" | callout + `/health` `claim_stall` | — |
| **Flood wait** | No | Whole lane paced | Deferred past Telegram's figure; lane halved | Yes | No | No | task note | — | — | — |

---

## Retry counters, precisely

- **Import task:** 3 attempts, exponential backoff; DEAD after.
- **Verify unreachable:** in-attempt retry `UNREACHABLE_RETRIES=1` (`verification.py:51`); **plus** one import-queued `reproxy_and_verify` (idempotency key `reproxy:{import}:{phone}`, `worker.py:321`); **plus** the hourly ladder for 14 days (`unreachable.py:BACKOFF`, `GIVE_UP_AFTER`).
- **Cloud-password reset:** one open reset per account (`queue_reset`/`request_reset` guard); Telegram's `wait`/`retry` park it; swept on the day.
- **Vault-locked deferral:** not an attempt (`attempts` decremented back); gives up after 1 day (`worker.py:1239`).

---

## Where a failure is surfaced

- **Import copy phase:** `tasks.result.progress` → the wizard's live counts + "Pairs reported finished".
- **Health phase:** `GET /imports/{id}/scan` → outcome bar + callouts (`needs_2fa`, `unreachable`, `retrying`).
- **Broken files:** `quarantine_items` → Report ▸ Broken / `QuarantinePanel`.
- **Refused numbers:** `accounts.disposition ∈ {dead,banned}` → Inventory ▸ Dead/Banned; counted in History `refused`.
- **Dead tasks:** `services/notifications` counts unacknowledged DEAD tasks; dismiss/retry from the UI.
- **Worker not claiming:** `worker.claim_stall()` → `/health` → "Queued, but nothing is running it".
