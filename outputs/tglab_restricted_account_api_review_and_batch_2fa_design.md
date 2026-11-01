# TG Lab restricted-account API review and batch 2FA recovery design

**Prepared:** 2026-10-24  
**Scope:** Frozen and banned status updates, 2FA Waiting API behavior, and a proposed operator-confirmed batch reset workflow.  
**Boundary:** This is a code/documentation review and design proposal. It does not contact Telegram, queue jobs, or change account state.

## Executive summary

The backend already has useful safety foundations: status lists are server-filtered; Telegram verification writes the account verdict; frozen rechecks go through a guarded service and keep quarantine; cloud-password reset runs as a background task; and the bulk route continues after per-account refusals.

The main integrity issue is that the generic `release` bulk action can clear a frozen or banned disposition and set availability to sellable without requiring restriction-resolution evidence. For 2FA, the existing bulk action can queue work, but it has no dry-run/preview envelope or batch-level progress, and its result can count an already-existing task as newly queued. Also, an active seven-day Telegram reset window is stored on the account as `waiting_kind=twofa_reset`; the manual reset service checks for open tasks but does not explicitly refuse a second request while that timer is active.

The safest path is to keep the existing per-account worker task, add an eligibility preview and confirmed batch record around it, and make status resolution distinct from ordinary release.

## 1. Current API integration

### Account discovery

`GET /api/v1/accounts` accepts `disposition`, `liveness`, `availability`, `twofa_waiting`, and `twofa_wall`. The `twofa_waiting` filter deliberately returns a **combined operational bucket**: accounts with `locked_2fa` availability or a `waiting` disposition. This is good for discovery, but not a sufficient eligibility rule for an automated reset. The result is server-paged and includes useful fields such as `twofa_wall`, `twofa_password_stored`, `dialable`, `disposition`, `waiting_kind`, and `waiting_until`.

### Frozen and banned updates

`POST /api/v1/accounts/bulk` accepts the `frozen` and `banned` actions under `inventory.write`. The route maps these actions to a quarantined availability plus a disposition, then calls `inventory.set_availability`; each successful state change is recorded as an account event with the actor. Telegram-derived verdicts take another path: `verification.verify_account` maps a Telegram `BANNED` outcome to `liveness=banned`, `availability=quarantined`, and `disposition=banned`, with a Telegram verdict/audit trail.

The explicit frozen recheck uses `action=recover_frozen` through the same bulk endpoint. `account_recovery.queue_frozen_recheck` requires a quarantined frozen disposition, refuses Telegram-banned and undialable accounts, blocks active leases and duplicate verification jobs, queues `verify_account`, and audits that the state is preserved. A successful session check does not clear the frozen disposition. This is the right separation: session access is not proof that Telegram lifted a restriction.

There is no “unban” action that contacts Telegram. A later successful verification currently clears `dead`/`banned` session fates, while frozen is retained. That makes it especially important not to treat `liveness=alive` as a universal confirmation that an account restriction is gone.

### Cloud-password reset

`POST /api/v1/accounts/{phone}/cloud-password/reset` is a 202 background-task route, protected by `inventory.write`. The bulk route also accepts `action=reset_2fa`; it loops through selected phones, calls the same `cloud_password.request_reset` service, and returns `changed` and `skipped` counts.

The service already enforces important account-level preconditions: the account must have a Telegram cloud password, the app must not hold it, it must not be a password-wall session, banned/dead/deleted, frozen, sold/offered, or undialable, and an open reset task must not already exist. A successful task asks Telegram to start its own reset timer; it does not instantly remove the password. Telegram can allow the person who knows the existing password to cancel during that period. The scheduled sweep also starts eligible resets when automatic reset is enabled, up to its per-run limit, and the normal worker/possession sweep handles later progress.

## 2. Findings and gaps

### P0 — Generic `release` can clear frozen/banned quarantine without proof

The generic bulk branch maps `release` to sellable availability and calls `inventory.set_availability`, which clears the disposition. It does not reject `disposition=frozen`, `disposition=banned`, or `liveness=banned`, and it does not require a resolution reason or appeal evidence. That means an operator or UI caller can remove a restriction label without changing Telegram's state. A banned row can even become `availability=sellable` while `liveness=banned` remains, creating a contradictory internal status.

**Recommendation:** Guard generic release for frozen/banned rows. Add an explicit resolve action with a required resolution source/reason and separate rules: frozen can be released only after the operator confirms Telegram's restriction is lifted; banned requires the official appeal/status path and must not be presented as an app-side fix. Preserve the before/after state and resolution evidence in the audit event. Keep a backend guard even if the UI adds a confirmation dialog.

### P1 — The 2FA Waiting filter is broader than reset eligibility

The API's `twofa_waiting=true` set combines `locked_2fa` accounts with all `waiting` dispositions. Some Waiting rows are waiting for another reason, some are already in a seven-day reset period, and some may be manual waits. The filter is suitable for a work queue, but must not itself be treated as “reset every row.”

**Recommendation:** Give the batch preview three clear buckets: **Eligible to start**, **Already in progress** (especially `waiting_kind=twofa_reset` with a future `waiting_until`), and **Not eligible** with a reason. Only a fresh, server-validated eligible set can be submitted.

### P1 — A second reset may be requested during an active Telegram timer

`cloud_password.request_reset` deduplicates pending/leased reset tasks. Once the first task finishes, however, the account is parked in `waiting_kind=twofa_reset` while Telegram's timer is still active. That completed task is no longer an open task, and `request_reset` does not explicitly check the account's active waiting kind/date before queuing another reset. A repeated single-account or bulk request could therefore attempt another reset during the current timer.

**Recommendation:** Treat any `waiting_kind=twofa_reset` as part of the existing reset lifecycle and do not enqueue another reset. A future `waiting_until` is **in progress**; a past-due date is **due for the existing sweep/follow-up**, not permission to restart it. Return those outcomes distinctly. Recheck this rule inside the service/transaction, not only in a preview or UI.

### P1 — Bulk response does not distinguish created from existing work

The bulk handler increments its `queued` list whenever `request_reset` returns successfully. But the single-account service can return an existing pending task. Therefore the bulk response's `changed` count may include work it did not create. The response also has no parent batch ID or per-account task ID/status, which makes reconciliation and resume after refresh harder.

**Recommendation:** Return explicit `created`, `already_active`, `skipped`, and `failed` items, with masked account identifiers in user-visible summaries and a stable batch ID. Keep one child task per account and correlate children to the parent batch.

### P1 — Banned status currently combines session liveness and restriction state

A Telegram ban verdict updates both `liveness` and `disposition`. On a later `ALIVE` verification, `verification.py` clears `dead` and `banned` as session fates, while it correctly keeps a frozen disposition. Confirm that the specific verification outcome is authoritative evidence that the *ban/restriction* is lifted, not only that the saved authorization can answer `whoami`. If it is not, separate “session can authenticate” from “Telegram restriction is cleared” and require explicit operator resolution.

### P2 — Manual status labeling is not distinguished from Telegram evidence

The generic `frozen`/`banned` actions can file a disposition but do not set liveness to a Telegram verdict or require a reason. Audit events identify the actor and transition, but the data model does not visibly distinguish an operator-assigned label from a Telegram-verified status. Preserve that distinction in UI copy and in the event details (e.g. `source=operator` versus `source=telegram_verification`, plus a required note for manual labels).

### P2 — One API docstring contradicts the actual 2FA guard

The `BulkAction` schema comment currently describes `reset_2fa` as a reset for “password-wall stock.” The service and guard tests correctly say a session saved at the password wall was never signed in and **cannot** request the reset. Update that comment so future UI/API work does not use the wrong eligibility rule.

### Existing positive coverage

- `test_account_recovery_guards.py` checks frozen recheck guards, password-wall refusal, and an eligible 2FA reset.
- `test_bulk_action_contract.py` ensures the UI action union and the backend bulk schema stay aligned; it protects against the historical 422 caused by a missing `reset_2fa`/`recover_frozen` allow-list entry.
- The current coverage should be extended with route-level mixed-batch tests and the active-timer regression test described below.

## 3. Proposed automated batch 2FA workflow

### Operator experience: preview first, confirm once

1. **Open 2FA Waiting.** Keep the broad server-side filter for discovery. Add subviews for **Needs review**, **Eligible now**, **Reset in progress**, and **Blocked**, all backed by the server rather than just the loaded page.
2. **Build a preview.** The operator selects one or more accounts or chooses “Preview eligible.” The server reloads every account and returns a frozen candidate snapshot with counts and specific skip reasons. The UI shows how many are eligible, already waiting on Telegram, have a password stored, are password-wall sessions, are frozen/banned/dead, lack credentials, are busy, or otherwise do not qualify.
3. **Explain the impact.** Before confirmation, say plainly: “For each eligible account, TG Sell will ask Telegram to start its cloud-password reset process. Telegram controls the timer (normally seven days); this is not an instant password removal. A person who knows the password may cancel during the wait. No password is revealed or bypassed.”
4. **Confirm and enqueue.** One operator confirmation creates a batch record and queues one normal `reset_cloud_password` task per eligible account. Revalidate eligibility at enqueue time, cap request size, and preserve the existing worker lane/concurrency and Telegram backoff behavior. Do not dial Telegram inside the HTTP request.
5. **Track the batch.** A resumable progress panel shows `created / already active / skipped / running / completed / failed`, per-account reason, task link, and expected wait date when Telegram supplies it. Refresh/reopen must restore progress from the API, not browser memory.
6. **Handle cancel and retry carefully.** “Cancel batch” stops child tasks that have not started. A reset already accepted by Telegram needs the existing per-account cancel task; require a separate explicit operator action and show its outcome. Retry only a failed child after the service rechecks eligibility; never retry a successful or still-active reset.
7. **Close the loop.** The existing Telegram result and scheduled waiting sweep remain authoritative. When Telegram says the reset is complete, follow the established post-reset verification/cleanup policy; do not mark an account ready from the batch's queue acknowledgement alone.

### Candidate rules

**Eligible to start** (server decides, at preview and again at confirmation):

- Account still exists and is not deleted.
- `twofa_present=true`, `twofa_password_stored=false`, `cloud_password_gap=true`, and `twofa_wall=false`.
- Current state is the intended reset-entry state (prefer `availability=locked_2fa`); if `waiting_kind=twofa_reset` is already set, classify it as in progress or due for follow-up instead of starting again, regardless of whether its date is future or past.
- Not sold or offered; not frozen, banned, dead, deleted, duplicate, or otherwise quarantined for a reason unrelated to this reset.
- Dialable, not under an active lease, and without another conflicting task.
- No open reset task and no active Telegram reset timer.

**Never auto-queue:** password-wall sessions (`twofa_wall=true`), accounts with a stored cloud password, frozen/banned/dead/deleted accounts, rows with no dialable credentials, sold/offered accounts, or ambiguous state. Show the reason and send the operator to the correct workflow; do not “try anyway.”

### Suggested API shape

Keep the bulk request cap at or below the existing 500-phone limit, but add a two-step contract:

```text
POST /api/v1/accounts/recovery/2fa/preview
  { "phones": [ ... ] }
  -> { "preview_id", "expires_at", "eligible": [...], "already_active": [...], "blocked": [...] }

POST /api/v1/accounts/recovery/2fa
  { "preview_id", "idempotency_key": "..." }
  -> 202 { "batch_id", "created": 12, "already_active": 3, "skipped": 2 }

GET /api/v1/accounts/recovery/batches/{batch_id}
  -> batch summary + child task state/reason/date
```

The preview is advisory, not authorization to act later: confirmation must reload every row, verify the preview has not expired, and re-evaluate every eligibility guard inside the write transaction. Make retries with the same idempotency key return the same batch. Audit the operator, eligible/skipped counts, action, batch ID, and per-account outcomes; never log passwords or session material.

### Rollout and operational controls

- **Phase 1:** fix generic release guards, active-timer idempotence, response accounting, schema comments, and tests.
- **Phase 2:** ship preview/confirm, batch correlation, and a small pilot with an operator-selected batch; keep Telegram reset scheduling under the normal worker lane.
- **Phase 3:** only after the pilot, consider unattended batch discovery/queueing behind the existing `clear_cloud_passwords_automatically` setting. Keep a bounded sweep, an operator-visible run history, a global pause switch, and per-account opt-outs. Do not make the 2FA Waiting filter itself an automation trigger.

### Minimum acceptance tests

1. Mixed input returns eligible, already-active, and blocked candidates with stable reasons; eligible siblings still proceed.
2. `twofa_wall=true`, password stored, frozen, banned, dead, deleted, sold, offered, undialable, leased, duplicate task, and unrelated waiting disposition never queue a reset.
3. `waiting_kind=twofa_reset` with either a future or past-due `waiting_until` is returned as already in the reset lifecycle; repeated confirmation creates no second task.
4. A state changed after preview is skipped/rejected at confirmation; stale preview and duplicate idempotency key behave deterministically.
5. Partial enqueue failures are individually reported; one bad row does not poison the other accounts or lose the batch audit trail.
6. Generic release cannot turn frozen/banned quarantine into sellable without the dedicated resolution path.
7. Verification ALIVE behavior for banned is tested against the intended “restriction cleared” policy, not only the session-liveness field.
8. The API response does not call an existing task “newly queued,” and the batch can be reloaded after browser refresh/server restart.
