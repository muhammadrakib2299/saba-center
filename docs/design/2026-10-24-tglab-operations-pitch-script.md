# TG Lab restricted-account workflows — operations pitch script

**Audience:** Operations team  
**Length:** Approximately 5 minutes  
**Purpose:** Pitch the restricted-account workflow direction and ask for a controlled pilot.  
**Status note:** TG Lab status filters and guidance are in the current working changes. The batch preview/confirmation/progress workflow below is a proposal; do not present it as already shipped.

## Opening — 0:00–0:35

**[Slide 1: “Restricted accounts need the right next step—not another guess”]**

“Today I want to show how we’re making restricted accounts easier to work safely: frozen accounts, banned accounts, and accounts waiting on a cloud-password reset.

The goal is not to make Telegram restrictions disappear with an app button. The goal is to tell an operator what the account’s state means, what can actually be done, what must not be attempted, and what happens next—without losing track of the account or duplicating work.”

## What is changing in TG Lab — 0:35–1:20

**[Slide 2: “Find the status, see the next step”]**

“TG Lab now has quick status filters for All, Frozen, Banned, and 2FA Waiting. The list stays server-filtered and paginated, so we’re not relying on a small browser-loaded slice of inventory.

When an operator selects an account, the page explains the next safe step. Frozen means inspect the Telegram client and keep the account quarantined until the restriction is confirmed lifted. Banned means use Telegram’s official appeal path; TG Lab does not claim it can unban an account. For 2FA, the guidance distinguishes a saved password, a potentially eligible signed-in session, and a session that never passed the password wall.”

## The three workflows — 1:20–2:20

**[Slide 3: “Three statuses, three different paths”]**

“For a frozen account, an operator can recheck whether its saved session still works. That check does not clear the frozen status. A working session is not proof that a spam or method restriction has been lifted, so the account remains quarantined until a person confirms the restriction is gone.

For a banned account, the system records Telegram’s own verdict and keeps the account out of stock. The recovery path is Telegram’s official appeal and confirmation—not repeated sign-ins, proxy changes, or a supposed bypass.

For an eligible 2FA case, the account’s own signed-in session can ask Telegram to start its cloud-password reset process. That process normally has a seven-day wait; it is not an instant password removal, and someone who knows the existing password may cancel during the timer. A session saved at the password wall was never signed in and cannot request that reset.”

## Batch opportunity — 2:20–3:30

**[Slide 4: “Batch the work; keep decisions per account”]**

“Today, the API already has a bulk reset action and the cloud-password service already has account-level eligibility checks. There is also automatic reset scheduling for eligible cases when that setting is enabled. But the 2FA Waiting list is broader than the set of accounts that can safely start a reset. Some are already waiting on Telegram; some have a password stored; some are blocked at the password wall; and some are not waiting for a 2FA reset at all.

Our proposal is a preview-first batch workflow. First, TG Lab asks the server to recheck the selected accounts and shows three buckets: eligible to start, already in progress, and blocked—with a reason for every blocked row. The operator sees the impact and confirms once. Then the server creates one normal background task per eligible account, rechecks the guards, and reports the created, already-active, skipped, running, and finished counts under one batch ID.

The worker handles Telegram calls outside the web request, using the existing queue and backoff behavior. The operator can refresh and return to the same batch. A completed or still-active reset is never re-queued just because somebody pressed the button twice.”

## Safety and trust — 3:30–4:20

**[Slide 5: “Safety is enforced in the API, not just written on the screen”]**

“The review also found one area we should harden before widening batch use: the generic release action can clear frozen or banned quarantine without requiring restriction-resolution evidence. The UI can warn, but the backend should enforce that boundary too. We should use a dedicated resolution action with a reason and audit trail, and make sure a session-liveness check is not mistaken for proof that a Telegram restriction is cleared.

For batch 2FA, the API should be idempotent across the whole Telegram timer—not only while a task is pending. It should report already-active work separately from newly created tasks and record the operator, batch ID, and per-account result without logging any password or session secret.”

## Pilot ask — 4:20–5:00

**[Slide 6: “Pilot the guardrails before unattended automation”]**

“My ask is to pilot this in three stages. First, close the release and duplicate-timer gaps and add regression tests. Second, run preview-and-confirm batches with a small operator-selected group, watching the per-account outcomes and Telegram wait dates. Third, evaluate whether unattended discovery should be enabled behind the existing automation setting—with a bounded sweep, visible run history, and a global pause control.

Success means fewer duplicate actions, fewer accounts in the wrong status, faster triage, and a clear answer for every account: eligible, waiting, blocked, or resolved. The automation should remove repetitive clicking, not remove the operator’s judgment about account ownership or Telegram’s restrictions.”

## Likely questions

**“Can TG Lab unban an account?”**  
“No. It can surface the banned status and keep the account out of stock. The operator follows Telegram’s official appeal path; the app does not bypass the ban.”

**“Does batch reset remove every password immediately?”**  
“No. It asks Telegram to start its own reset flow from an eligible signed-in session. Telegram controls the timer, normally seven days, and the current password holder may cancel.”

**“Will it try the password-wall rows too?”**  
“No. Those sessions never signed in, so they cannot request Telegram’s reset. They are reported as blocked with that reason.”

**“What happens if one account fails?”**  
“The batch is per-account. One refusal does not stop the other eligible tasks; the batch reports each skip or failure separately. A retry rechecks that account’s current state first.”

**“Is unattended batch processing in production now?”**  
“Not as the proposed previewed batch feature. The existing automatic-reset setting and bounded sweep are already present; the new batch-level preview, confirmation, correlation, and progress experience still needs implementation and pilot validation.”
