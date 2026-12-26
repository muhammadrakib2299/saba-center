# Operations

The runbook. The predecessor had none — its one operational instruction lived as
recommendation 5 inside a findings report, which is where good practice goes to be forgotten.

---

## 1. Daily rhythm

| When | Do | Why |
|------|----|-----|
| Start of session | Unlock; read the Dashboard alerts; **glance at the shield in the header** | Prices, proxy, seller, channel sync, stale verifications, backup age. The shield is green when safe mode is on and amber struck-through when it is off, and one click lands on the switch |
| After **any** restart | Unlock again | The vault key lives in process memory and dies with the process — a restarted app reads nothing sensitive and starts no run until someone unlocks it. Startup applies any pending DB migrations first (`schema.ensure_schema`); once unlocked, the due price jobs run within a scheduler tick, so prices refresh on their own — **Refresh all** on Prices only forces it sooner |
| New delivery | Import → read the report modal → verify | Bad stock is found before it is offered, not during |
| Before selling | Check price freshness and the matrix; re-verify anything stale | Sell where the payout is highest, with proof that is not a week old |
| First run after **any** change | **Run one account and read its transcript** | Wording changes; the classifier is only as good as its last review. A rehearsal is no longer a step in the selling dialog, so the reading happens on a real, watched offer — which is what §2 now describes |
| Live run | Watch the console; stop on anything surprising | The only irreversible step |
| Mini-app buyer | Automated runs & settlement work end to end | Enabled for NewOne since **D93** (2026-10-04); manual hand sales stay available as fallback |
| End of session | Check Sales and the buyers' own balances; lock the app | Locking drops the vault key from memory |

## 2. The dry-run ritual

Mandatory before a buyer's first live run, and after **any** of: a marker change, a dialogue
change, an observed wording change, a Telethon upgrade, a proxy provider change.

1. Pick **one** account, in a country the buyer is paying well for.
2. Sell it, watched. The selling dialog no longer offers a rehearsal — a dry run was never
   what lifted a live block, and what does is the buyer's own `live_runs_enabled` switch —
   so the first offer after a change is a real one, with the console open and *Stop after
   this account* under your hand. Safe mode can stay on: a confirmed run opens the door for
   its own accounts only (**D48**).
   *A rehearsal is still reachable* through `POST /sell/runs {dry_run: true}` if you want
   one; it sends the buyer's entry command and nothing else, never the number and never the
   login code.
3. Read **every** transcript, not the verdict column — in the run console at
   `/inventory?run=<id>`, reached from the Dashboard's *last run* line, with **Mark as read**
   on anything the classifier could not place.
4. Check each verdict against the reply *and* the marker that matched.
5. Anything `unknown` → add a marker via the tester, read the danger report, save.
6. Only then does `live_runs_enabled` come back, and only for that rules version.

The system enforces the gate; the reading is the operator's job and cannot be automated.

## 3. Incident playbook

**Somebody cannot sign in.** People sign in with their Saba MoBeLa account, checked by the
Saba Center gateway (**D115**), so most answers are the website's: a forgotten password is reset there, a
lost phone's authenticator is reset there by an operator, and *may not sign in*
means a team manager has not switched this app on for them. Read the Sign-in log too (Users →
Sign-in log, or `GET /login-history?status=failed`): the reason says *wrong password*, *wrong
code*, *not switched on*, *suspended*, *no authenticator*, *switched off on this PC* or *too
many attempts*; a lockout here clears itself after `login_lockout_minutes`. *The sign-in server
cannot be reached* on a PC that has never signed in through it means the internet, or the
gateway's address (`TGSELL_CENTER_URL`), or the server itself being closed, as it is since
2026-12-22 (§13); a person who has signed in here before may sign in without it for seven
days. While it does not answer, a PC started with `start.bat` checks the sign-in itself —
**local mode** (**D261**) — by itself where nobody has signed in yet, and with `start.bat local`
anywhere else; the installed app never does. After a password change on the website the vault
asks once for the
recovery key or the previous password. **On this PC itself**: `tgsell users list`,
`tgsell users deactivate|activate <email>` and `tgsell users make-owner <email>` — the last for
when the only owner has gone. Nobody is created and no password is set from here.

**A run was queued and nothing happened.** The run row is created when the worker *claims*
the task, not when the button is pressed, so until then there is no console to open. Inventory
shows a strip with the queue depth and a *Stop waiting* button. `sell_run` is claimed ahead of
scheduled work, so it no longer queues behind an import's thirty proxy dials — which is what
made fifteen silent minutes look like a broken button. Pressing *Sell* again over the same
numbers is refused with a 409 rather than queueing a second run.

Since **D74** the answer is on a screen: **Settings → Lanes**. The sell lane says in words why
a run has not started — *"all 2 connected accounts are mid-run"* (wait; the first to finish
takes it) or *"narrowed to 1 of 4 — Telegram asked for 517s"* (wait it out; the lane widens
itself). **With no connected account the run is not held at all** — it is claimed and refused
by name, deliberately, because a shortage that never ends must not become a silent queue.
Check `worker_running` on the same panel first: a lane with eighty queued and a dead worker
looks exactly like a lane that is merely busy, and they need opposite reactions.

**An import and a run no longer wait for each other.** If one of them is not moving, it is not
the other one's fault — before **D74** it very often was. Read the lane, not the queue depth.

**The app stopped answering after a very large import** (2026-12-23, **D264**). More than 40,000
account files were imported and Inventory did not answer. The cause was in the code and not in
the data: figures were counted by building every account and every exit, and one statement
named every account (SQLite takes 32,766). Nothing has to be done to the data. Start the app
again once, when no import is running: the database takes four indexes then, and on a PC a copy
of it is kept before any update (`schema.keep_a_copy`), which needs the room for one more copy on
the disk. After that: hand several folders over together, a line each,
and let the queue take them one after another (*Imports*); a pre-scan says how far it is and can
be stopped. What stays long is the health scan, which dials each account through its exit: for
tens of thousands of accounts that is hours of network, and the footer's counts and **Settings →
Lanes** say that it is moving. While a large import or its health scan runs, Inventory can read
*Totals do not reconcile; bulk actions paused until both refresh*: the list and the counts were
asked at two moments and the stock moved between them. Nothing is wrong with the data, and it
clears at the next answer that agrees (`bugs.md`, 2026-12-23, open). What was measured, and what
is still open at that size, is in `docs/DECISIONS.md` D264 and `todo.md` §50.

**The run heard no login code.** Read the transcript: it now names which of three things the
account's own service chat held. *A code older than the window* means it **was** delivered and
only the operator knows whether the buyer's request was recent enough to use it. *Traffic but
no codes* is what SMS delivery looks like from in here, and no amount of waiting changes it.
*Empty or unreadable* means Telegram has never written to that account's service chat. If the
transcript instead says the code was found and sent, and the buyer still did not answer, the
problem is the buyer's.

**The bell will not go quiet.** Every notice can now be acted on. Quarantine is marked seen
with `POST /quarantine/resolve` — by `ids` or by `reason`, and it **deletes nothing**, the
files stay with the verdict Telegram gave. A dead background task that will never succeed is
accepted with `POST /tasks/{id}/dismiss`: the state stays `dead`, the error and the attempt
count stay readable, and a retry clears the acknowledgement.

**A live run is behaving strangely.** Stop it — **Stop after this account** in the run
console (`/inventory?run=<id>`), or `POST /sell/runs/{id}/stop`. It finishes the account it is on — once that account's number has gone, the
code, the receipt and the sign-out, as an unstopped run would (**D130**) — and halts: a run is never abandoned half-way through the one-way door. **A number that has not gone to the buyer yet is kept back** — a stop, of
either kind, is asked once more just before a number is sent, so the account the run was only preparing stays in stock and is not counted as offered (review S4). When even that one account is too long to wait for, the **Emergency stop** reaches inside it and keeps a login code not yet sent. Read the last three transcripts. If a verdict was wrong, check whether it
caused a sign-out (`offers.signed_out`), disable the marker that matched, then resume.

**A run says it is still going and nothing is happening.** Look at when it last did anything
rather than at its state: if the newest offer on that run settled long ago, its **process is
gone** — the app was closed, or the power went — and the row was left standing because a run's
ending is written by the run's own task. There is nothing to stop and nothing to wait for.
**Restart the app**: `selling.recover_abandoned_runs()` closes every such row at startup
(§215), recomputes its counters from its offers and stamps `ended_at` with the last thing the
run actually did. It reads *stopped — the app closed while it was running* afterwards.

Until it is restarted, a standing run is not merely untidy: the board and the console poll it,
Inventory badges it as live, and **the connected Telegram account cannot be deleted** while one
is open (*"A sale (run N) is still using …"*). Pressing **Stop** does not help — that asks a
process that no longer exists.

**A buyer's column is empty, or its freshness says `never`.** Open Prices and read the
per-buyer pill first — `never` means nothing has ever parsed for that buyer, which is a
different problem from a stale number. Then hit its own refresh and check the log for
`price_sync.done`:

- `errors: ["<buyer>: /list was answered, but no line in the reply was a price …"]` — the
  command is wrong for that buyer, or the button label changed. Read the reply quoted in the
  error; it is usually a menu.
- `parsed: 0, unreadable: 0` with no error — the buyer answered with prose. Same cause.
- `unreadable: N` — the format moved. The raw lines are in the sync log and the audit trail,
  verbatim; they belong in `tests/fixtures/prices/` before the parser is touched. (The
  *Needs a look* panel that used to show them on the Prices screen was removed 2026-08-28 —
  it repeated a line the parser now reads, e.g. `💩IL +972 → $0.20`, once per pass.)
- `skipped: ["<buyer>: no price command configured"]` — expected for NewOne, which has only a
  channel.

**A price looks wrong after a refresh.** Check `source` on the row. A `channel` value that
disagrees with the buyer's list is an announcement from weeks ago; the command should win
(**D26**), and its own per-buyer refresh will restore it.

**A run failed at pre-flight with *The key is not registered in the system*.** Telegram's
`AUTH_KEY_UNREGISTERED`: our session was terminated from another device that holds the number —
which is what a buyer who was handed the account does, and what TG GET's own login did to
`+447585086117` four minutes after verification had called it *alive* (§168). Nothing reached
the buyer, and the console's *Buyer* column says so: *Not contacted*. The run queues a
verification, and Telegram's own answer — *holds no authorisation* — quarantines the pair
(**D41**); the hourly possession sweep does the same if it gets there first, as it did that
night at 21:47Z. Before importing an old folder, expect this: a number the record already knows
as handed over arrives with *Handed over before* on its note. Read the note before ticking it.

**An account was signed out that should not have been.** It is gone; there is no recovery.
What remains is forensics, and they exist: `matched_marker_id`, `rules_version`, the
transcript, the audit event. Fix the marker, run the danger report against the corpus to see
whether others are at risk, and note it on the buyer.

**Nothing is verifying, and the tasks are dead.** Check whether the vault was locked when
they ran: `verify_account` and `check_proxies` both need it, and a locked vault used to burn
all three retries in seven seconds and mark the task DEAD for good. It now *defers* — a
minute at a time, for up to a day — so the fix is simply to unlock and wait. If you see a
pile of `dead` tasks whose error is "The vault is locked", they predate that change; the
next `verify_sweep` re-queues those accounts.

**Everything is coming back `unknown`.** Almost always the proxy, not the classifier. The
breaker should already have paused the run after 3 consecutive failures. Do not "just retry" —
each attempt spends an OTP and a ledger row.

**Prices look wrong, or a parse is failing.** The old price is kept and flagged; nothing was
overwritten (**B29**). Fix the parser against the raw line in the review queue, or enter the
price manually and mark it. Never run a targeted country on a stale price without deciding to.

**A buyer's handle resolves to a different peer id.** The run refuses to start
(`buyer.peer_mismatch`). **Do not re-pin without checking.** A deleted bot whose handle was
re-registered is credential theft in progress — this system sends login codes to that peer.
Confirm out of band, then re-pin deliberately. The same applies to a price channel.

**Sold but not signed out.** Reconciliation reports it; the offer sits in `needs_attention`.
Resume settlement from the offer detail — the sequence is idempotent and restarts at the
archive step. The money was already recorded, which is the point of writing the sale first.

**The process crashed mid-run.** Restart. Startup recovery expires leases, pauses the run,
classifies each in-flight offer, and backfills channel posts missed while down. Read the
"needs attention" list before resuming. **Nothing re-sends an offer automatically.**

**Pending money is not clearing.** Check the buyer's own figures beside ours, and TG GET's
verified/unverified counts. If pending exceeds the buyer's stated window, stop selling to that
buyer until it clears (**M10**, **[Q14]**).

**A buyer stops paying or vanishes.** Set `active = 0` — inventory untouched, ledger intact,
matrix stops routing there. Then review outstanding unverified sales for that buyer. Note that
one buyer publicly threatens rivals (**V9**); treat sudden silence as a risk event, not a bug.

## 4. Scheduled jobs

Each job's last run is a timestamp in `settings`, so the schedule survives a restart. The
worker ticks the scheduler roughly every 20s while idle (`SCHEDULER_EVERY_TICKS = 40` at
`POLL_SECONDS = 0.5`) — tight enough that the 60-second channel job fires on time. A job with
no last run is due immediately, so after a restart the due jobs run promptly rather than
waiting out a full period.

| Job (`jobs.py`) | Cadence | Output |
|-----|---------|--------|
| `sync_price_channels` | Every `price_channel_seconds` (60 s) | Near-real-time channel prices — reads only what is *new* since the last parsed post (incremental). A channel post is live; a bot ask is not. The pace is a Site Setting (**D61**) |
| `seller_health` | Every 5 min | A cheap `whoami` per connected account, so a sign-out shows within minutes. The operator's own durable accounts only — never stock |
| `sync_prices_all` | Every `price_refresh_seconds` (hourly), and before every run | Buyer-bot prices and capacity per buyer, plus a full channel re-read; alerts on drops (at `price_drop_alert_percent`), disappearances, parse failures |
| `sync_buyer_books` | Hourly, and once on connect | Each connected account's own books at every buyer it has an observed route to — balance, buyer-side account id, verified/unverified counts, rank. Per account, since a buyer keeps separate books for each; the buyer's word, never our ledger (**D24**). The first sync's reads through the account being connected alone; an account in use is passed over until the next pass, not counted as a failure |
| `sync_buyer_history` | Every `buyer_history_seconds` (5 min) | Each connected account's buyer conversations and price-channel posts on record — ninety days on connect, then only what came after the newest stored message (Telegram's own `min_id`, one request per chat that is usually empty). Reconciliation runs after every top-up that stored something, so a credit or a refusal reaches the Sales page within minutes (**D39**, **D63**) |
| `seller_conversation_rescan` | Hourly | One `dialogs` read per connected account, as its own scan task: the Conversations tab, the chat counts and the unread figures on the profile follow the account rather than the day it was connected (**D63**) |
| `release_abandoned_sales` | Every 15 min | Gives back accounts reserved by a hand-sale nobody finished. Opening the *Sell by hand* drawer reserves the account (`offered`) so no run and no second tab can take it mid-sale; closing the tab instead of the drawer leaves that reservation behind, and without this the number never returns to stock. A reservation that became a sale is never touched, and a fate recorded meanwhile (frozen, banned) is left alone. **A hand-sale a login code was read for is held, not released** (**D98**, amended 2026-11-11): the buyer may be signed in, so its offer is left for a person and the row says why. One filed meanwhile as *Waiting*, *Duplicate* or *Set aside* stays there, and its offer is left for a person too (2026-12-26) |
| `check_proxies` | Hourly when idle, before every run | First **retires** every exit no held account dials through, in its own committed transaction; then dials only the exits in service. Health transitions, breaker state. Retirement is not deletion — the row holds a sealed credential and is named by offers — and attaching an account puts one straight back |
| `reconcile_all` | Every 6 h | Reconciles unverified sales against stored `buyer_messages` and flags internal ledger inconsistencies (**D24**). |
| `verify_sweep` | Every 12 h *(disabled in `AUTO_DISABLED_JOBS`, D175)* | Liveness refresh when enabled. Skips accounts with no exit (**D99**). |
| `purge_sessions` | Daily | The daily clean-up. Session files are kept for ever (operator policy); what goes is machinery: `sync_runs` rows past the retention window, the names callers gave their requests a day ago (`idempotency_keys`, **D107**), and **finished tasks over fourteen days old** (review W5) — never work still to run, a task that gave up and nobody has looked at, or the newest of each kind. The audit trail, the buyers' messages and each account's history are not touched |
| `backup` | **Hourly** (§226; `backup_interval_seconds`) | Encrypted DB + vault archive, retention applied |
| `prune_login_history` | Daily | Drops `login_events` rows older than `login_history_days` (default 365). The counters on each person's row — sign-ins, failures, first and last — are kept for ever |
| `twofa_sweep` | Hourly, needs the vault · switch: *Clear cloud passwords before selling* | For `locked_2fa` / `sellable` accounts holding a stored password (`twofa_held`), queues `remove_cloud_password` (`interactive`) to remove it immediately on Telegram (falling back to 7-day reset on wrong password); for accounts without a stored password, starts Telegram's 7-day reset (**D59**, `bbd2c4d5`). A number behind a password that a buyer may have gets neither: it goes to *held*, with the buyer and the offer in its reason, and is listed under `left_alone`. A job queued before that was known leaves the number alone when its turn comes, and so does one whose number was set aside meanwhile: nothing is opened, the stored password is kept, and the task finishes `skipped` with the reason (**D98**, 2026-12-26). |
| `triage_dead_tasks` | Hourly, **and at startup** | **Work that died gets an answer** (§224). A Telegram verdict — *"not available for frozen accounts"* — is filed as the `frozen` fate with Telegram's own sentence in the note; a transient failure (a sign-in timeout) is re-queued **once, ever**, keyed on the dead task's own id, and only for an allow-list of idempotent non-destructive kinds; anything unfamiliar is left for a person. `settle_offer` is deliberately not retryable. The dead row itself is never rewritten — it is evidence |
| `consistency_sweep` | Daily | **Does the database still agree with itself?** (§225). Sales whose offer has gone · sold accounts naming no offer · one number paid for by two buyers within a day, one of them by hand (review P5) · **stock set aside as dead that still signs in** · Waiting rows with no date · sellable stock unproven for a month · leases outliving their process · accounts `offered` with nothing offering them. It **reports**; the one thing it acts on is queueing a re-verification for the fates Telegram's own answer is allowed to end (`dead`, `banned` — **D41**, **D69**), one per account per day. A number that signs in is back on sale, except one a buyer may have: that one goes to *held*, with the buyer and the offer in its reason, and waits for a person (**D98**, 2026-12-26) |
| `read_proxy_balances` | Every 30 min, needs the vault (re-armed as it opens) | **What each proxy account has left** (2026-11-09). Asks kookeey's and NodeMaven's own APIs with the sealed keys — traffic left, whether it may carry traffic — and keeps the answer in memory, for the bell (`proxy_balance_<provider>`: *critical* with no balance left, *warning* under 200 MB, the card's amber line) and for an import's Review, which names the account and how many of the folder's accounts it carries. Reads only; dials nothing |
| `possession_sweep` | Hourly, needs the vault | The Waiting fate's clock (**D57**, **D59**): a *sessions* wait whose day is up is released and its `end_other_sessions` task queued; a *twofa_reset* wait is asked of Telegram again (`reset_cloud_password`) and only its *ok* puts the account back; a wait with no kind is released and re-verified. A wait whose number a buyer may have, with nobody having said otherwise, ends in *held* with the buyer named in its reason, is not dialled, and is listed under `left_alone` (**D98**, 2026-12-26). Also queues one `end_other_sessions` task for every sellable or kept account another device is signed in to, once Telegram's day-old rule allows it — **except an account with no exit** (**D99**) **and a number a buyer has** (`held` with any offer of it still open: waiting for its sign-out or for a person to read an answer nobody could, stopped inside the sign-out door, or after a power cut), which is listed under `left_alone` in the job's result and never queued, because the buyer's own sign-in is one of its other devices (review S3, 2026-11-11). Nothing dials in the sweep itself. A task that finds the session revoked — *the authorization has been invalidated* — queues a verification (**D41**) and stops, rather than dying three times an hour |
| `center_keep_alive` | Every 5 min, needs the vault | **May everybody signed in here still use this app?** (**D115**). For each person with a session, the gateway's access token — refreshed with the sealed refresh token when it has run out — asks Saba Center `/me`. A no (the switch off, the account suspended, the session ended on the website) signs them out here at once and keeps nothing of the gateway's; no answer marks their sessions offline until seven days after the last one, then signs them out. Never dials Telegram |
| `buyer_stats` | Hourly | Refreshes `buyers.sold_rate` from closed non-aborted offers for routing tie-breaks. |
| `cleanup_sold_accounts` | Every 7 days | Permanently removes `data/vault/accounts/<phone>` copies once hash-verified in `account_archives` / `archive_files` (**§282**, `bugs.md` §14). |
| `unreachable_sweep` | Hourly · switch (`SWITCHES`) | Schedules automatic backoff re-checks (1h/3h/6h/12h/daily up to 14d, **D88**) for `unreachable` accounts with exits. |
| `clear_sweep` | Every 10 min · switch (`SWITCHES` / `clear_new_stock_automatically`) | Queues `scrub_account` on newly active stock (**D89**). |
| `delivery_sweep` | Every 5 min · switch (`SWITCHES` / `import_deliveries_automatically`) | Auto-accepts & imports eligible partner deliveries (**D216**). |
| `tidy_unpacked` | Every 15 min | Removes the unpacked copy of a `.zip` that was pre-scanned and that no import took, after 30 minutes (**D269**). The `.zip` itself is not touched. |
| `ai_brief` | Scheduled daily on server (10 min check tick) | Pre-generates the morning Dashboard brief via AI Assistant on `center.sabamobela.com` (**D221**). |
| `hub_handoff` | Every 1 min (`ONLY_WHERE`: server w/ hub) | Hands off delivered/received batches sealed to `app/hub/` (**D234**). |
| `hub_alerts_check` | Every 5 min (`ONLY_WHERE`: server w/ hub) | Polls `app/hub/` limit & intake alerts into the server bell (**D232**). |
| `hub_anchor_copy` | Hourly (`ONLY_WHERE`: server w/ hub) | Copies daily hub event chain hashes to center (`hub_anchors`, **D231**). |
| `hub_sync` | Every 1 min (`ONLY_WHERE`: desktop w/ hub turn or offer reports, `11f5e43e`/`bbd2c4d5`; not in local mode, 2026-12-23) | Leases assigned hub accounts, downloads sealed files, uploads desktop imports (`D229`/`D235`), and reports/refreshes cross-computer `offer_marks` (`h014`). |
| `check_for_update` | Every 6 h (installed desktop only) | Checks for newer stable Windows installers after 1h grace and stages verified SHA-256 downloads (**D247**). |

*Note:* Three jobs (`verify_sweep`, `check_proxies`, `seller_health`) sit in `jobs.AUTO_DISABLED_JOBS` (`app/server/jobs.py`, D175) and remain paused unless re-enabled. Every active job writes a row the Dashboard reads, so a silently dead job shows as an ageing timestamp rather than an absence.

## 4b. The worker's heartbeat

The scheduler writes `worker.heartbeat` into `settings` on every tick (twenty seconds), and
`/health` reports it as `worker_heartbeat_at` beside `worker_running` — the first is the fact,
the second is this process's own task. A heartbeat five minutes old raises the critical
*The worker has gone quiet* notice, which is the one that used to be an absence: no price
read, no reconciliation, no sweep, and nothing on any screen saying so (**D61**). The Settings
page's *Diagnostics* card shows the heartbeat, the queue depth, the database size and schema
revision, the free disk, and the copies in the backup folder with their dates — the folder
itself is named under the list, since it can be another disk (§5).

## 5. Backup and restore

Hourly (`backup_interval_seconds`, default 3600), automatic, encrypted. The newest 72 **sets**
are kept (`backup_keep`), each of them whole, and there is no weekly tier.

**A backup waits for the folder being copied** (**D264**). A set that falls due during an import
is made when that folder ends, before the next folder of the queue begins; every other job goes
on meanwhile, except that a selling run asked for in that wait starts after the set is made.
Until 2026-12-23 it held every other job for as long as the import ran, which with 40,000 pairs
was the better part of an hour. It still waits for a selling run that is going, as before, and
while one is going the folders of the queue go on: the set is then made when the run has ended
and the folder being copied at that moment has ended too. How long a set takes with a vault of
40,000 accounts has not been measured (`todo.md` §50).

**A set is three files with one stamp** (**D100**, review W1):

| File | What it is |
|---|---|
| `key-<stamp>.json` | The vault's data key, **wrapped** by the recovery key and by each owner's password (**D112**). It opens the other two, on this PC or another, with no database. Written first. |
| `app-<stamp>.db.enc` | The database (`VACUUM INTO`), encrypted with the data key. |
| `vault-<stamp>.zip.enc` | Everything under `data/vault`, encrypted with the data key. |

Until 2026-11-12 there was no key file: the only stored copy of the key was a row inside
`app.db`, so the backup of the database could be opened only by the database. A dead disk
left every `.enc` unopenable. Three things follow from the key file, and each is worth
knowing before the day it matters:

- **The recovery key, or an owner's password, opens it** (**D112**, 2026-11-12). The recovery
  key is the one the app showed once when it was set up; on an installation made before
  2026-11-12 it is the vault key chosen then. An owner's password opens a set taken after
  their copy of the key was made — a backup older than a password change wants the password
  of then, or the recovery key. There is no reset beyond these: keep the recovery key
  somewhere that is not this PC.
- **The folder is as sensitive as the PC.** Whoever holds a set can try recovery keys and
  owners' passwords against it at their own pace. Guard a copy the way the PC is guarded
  (SECURITY §9).
- **Any key file opens any backup of the same installation**, because the data key is never
  changed. A set written before 2026-11-12 has no key file of its own; the newest one in the
  folder opens it, and the restore command finds it by itself.

**What the app checks by itself.** Each file is written under a temporary name (`.part`),
read back and opened — an encrypted file is decrypted under the name it is about to take —
and only then renamed. A power cut or a full disk therefore leaves no file that looks like a
backup and is not; the next backup sweeps what was left. The bell says when the newest backup
is older than three intervals (*The newest backup is old*), when there is none,
when the backup folder is not there, and when its disk has room for fewer than three more
sets. A backup is still skipped while the app is locked, and that is now one of the things
the first notice means.

**What it cannot check.** That the disk will still read the file next year, and that the
recovery key is kept, or an owner's password remembered. Only the drill below answers those.

### Put the backups on a second disk

By default a set is written to `data/backups` — the same disk as the data, which covers a
deleted row and a corrupted file and nothing else. Move it in the app:

**Settings → Site Settings → Backup → Backup folder.** Type the folder as a whole path —
`E:\tgsell-backups` — and *Save*. Only the owner can. The folder is proved on the spot: it is
made, written to once, and refused in words if it cannot be (*…takes a whole path, from the
drive down*; *…cannot be written*). The very next backup goes there, with no restart, and
*Copies on disk* under Diagnostics shows the folder and its files. *Use the default* takes the
choice back. If the disk is later unplugged, the app still starts; the backup is skipped, and
the bell says *The backup folder is not there* until it is back. A copy of the folder on a
USB stick or another PC is the same thing done by hand.

There is no `.env` to put this in (**D101**): the choice is a row in the database, which is
in every backup, so a restored installation remembers where its backups go.

### The restore drill — quarterly, on a copy

`tgsell <command>` in this document is `.venv\Scripts\python.exe -m app.server.cli <command>`,
run from the project folder. With the installed app it is `tgsell-backend.exe <command>`
(*Restore on a replacement PC*, below), with `TGSELL_DATA_DIR` set to the drill's own folder,
`D:\restore-drill`, so that nothing of it is written into the live one. The drill reads the
backup folder and writes a scratch folder; the live database and vault are neither read nor
written, and the app may be running.

1. **Open the newest set with its key file.** Each command asks for the recovery key — or an owner's password — and
   says which key file it used:

   ```bat
   tgsell backup --restore "E:\tgsell-backups\app-<stamp>.db.enc" --to "D:\restore-drill\app.db"
   tgsell backup --restore "E:\tgsell-backups\vault-<stamp>.zip.enc" --to "D:\restore-drill\vault.zip"
   ```

   `opened with key-<stamp>.json; no database was used` is the line
   that matters: the key came from the file, as it will on the day there is no database.
2. **Unpack the archive beside the database.** From a source install:

   ```bat
   .venv\Scripts\python.exe -m zipfile -e "D:\restore-drill\vault.zip" "D:\restore-drill\vault"
   ```

   With the installed app there is no Python; in PowerShell:

   ```powershell
   Expand-Archive "D:\restore-drill\vault.zip" "D:\restore-drill\vault"
   ```

3. **Ask about the copy, not the live data.** `doctor` checks that every account in the
   restored database has its files in the restored vault; `sales` prints the ledger's totals
   to set against the Sales page:

   ```bat
   set TGSELL_DATA_DIR=D:\restore-drill
   tgsell doctor
   tgsell sales
   set TGSELL_DATA_DIR=
   ```

   With the installed app, in PowerShell:

   ```powershell
   $backend = "$env:LOCALAPPDATA\Programs\Saba Center\resources\backend\tgsell-backend.exe"
   $env:TGSELL_DATA_DIR = "D:\restore-drill"
   & $backend doctor
   & $backend sales
   Remove-Item Env:TGSELL_DATA_DIR
   ```

4. **Delete `D:\restore-drill`.** It is a plaintext copy of every session file.

Fifteen minutes, quarterly. A backup that has never been restored is a hypothesis.

### Restore on a replacement PC

The disk died, or `app.db` did. What is needed: one whole set (three files, same stamp) and
the recovery key or an owner's password. Nothing of the old PC is needed — not its database, not
its Windows account, not its keyring. The installed app does it with the program it already
carries, `tgsell-backend.exe` (the vault review's A5, 2026-11-25); a source install with
`tgsell`, as below.

1. **Install the app on the new PC, and do not sign in.** The first sign-in on an empty data
   folder makes a vault of its own, with a new recovery key, and a new key opens no backup ever
   written (D112). The restore refuses to lay a database over another one's leftovers, so:
   - *The installed app* (`Saba-Center-Setup-<version>.exe`) opens when the installer finishes.
     Close it at the sign-in screen (*Exit*). That start made an empty database in
     `%LOCALAPPDATA%\Saba Center\data`: rename that `data` folder to `data.empty`.
   - *A source install* (README → *On a machine that has never run it*): do not start the app
     yet. If it was started, stop it and rename `data` to `data.empty`.
2. Copy the set anywhere on the new PC. **Do not rename the files** — each is sealed to its
   own name and does not open under another.
3. Restore the database into place, then the archive, and unpack it into the data folder's
   `vault`. Each command asks for the recovery key, or an owner's password, and says which key
   file opened it.

   **The installed app**, in PowerShell, with the app closed. `Programs\Saba Center` is where
   the installer puts it unless another folder was chosen:

   ```powershell
   $env:TGSELL_DATA_DIR = "$env:LOCALAPPDATA\Saba Center\data"
   $backend = "$env:LOCALAPPDATA\Programs\Saba Center\resources\backend\tgsell-backend.exe"
   & $backend backup --restore "D:\from-backup\app-<stamp>.db.enc" --to "$env:TGSELL_DATA_DIR\app.db"
   & $backend backup --restore "D:\from-backup\vault-<stamp>.zip.enc" --to "D:\from-backup\vault.zip"
   Expand-Archive "D:\from-backup\vault.zip" "$env:TGSELL_DATA_DIR\vault"
   ```

   **A source install**, from the project folder:

   ```bat
   tgsell backup --restore "D:\from-backup\app-<stamp>.db.enc" --to "data\app.db"
   tgsell backup --restore "D:\from-backup\vault-<stamp>.zip.enc" --to "D:\from-backup\vault.zip"
   .venv\Scripts\python.exe -m zipfile -e "D:\from-backup\vault.zip" "data\vault"
   ```

   The command does not create a database and never asks for a *new* passphrase. What it
   says when it will not go on, and what to do:

   | It says | Do |
   |---|---|
   | `There is no key to open … with` | The key file is not beside the backup. Pass it: `--key-file "…\key-<stamp>.json"`. Any key file of the installation will do. |
   | `That recovery key or password does not open the vault` | Neither opened it. Nothing was written. A set that was in the PC's backup folder when a newer recovery key was made opens with that newer one; a copy taken off the PC before it, with the key of its day (D245). |
   | `… did not open. A backup opens only under the name it was written with` | The file was renamed, or the key file is another installation's. |
   | `…app.db-wal is beside the target` | The app was started on this folder first. Stop it, rename `data` out of the way, and run the command again. |
   | `… already exists; pass --force to overwrite` | Something is at `--to` already. Look at it before adding `--force`. |
4. **Start the app and sign in with an owner's Saba MoBeLa account** (a source install:
   `tgsell doctor` first, then `start.bat`). The owner's own password opens the restored vault,
   through the copy of its key that an owner keeps for exactly this (D112); there is no vault
   key to type. If that password was changed after the backup was made, the vault step asks
   once for the recovery key, or for the password at the time of the backup. Sign in as an
   owner first: the other people in the restored database sign in after that, while it is open.
5. **The installation is now as it was at the stamp, not as it was when the disk died.** A
   sale made after the backup is not in the ledger, and an account sold after it is listed as
   stock again while its session is in fact signed out. Verify the stock before anything is
   offered, and set the Sales page against the buyers' own receipts for the hours in between.
   Then delete `D:\from-backup\vault.zip` — it is plaintext.

**What a set does not hold.** `app.db` and `data\vault`, and nothing else under `data`: not
`quarantine`, `inbox`, `exports`, `avatars`, `logs` or `tglab` (§10: without
`tglab\bridges.json` each account's proxy is enabled once more in its Telegram). Pairs waiting
in quarantine are therefore not in any backup.

**Not done from here.** These steps were written and tested against the code on 2026-11-12.
`tests/test_a_backup_opens_without_the_database.py` restores a whole installation onto a
machine with another keyring. The commands above were then run by hand, end to end, in a
scratch folder: a backup to a second folder, a restore into an empty data folder, the unpack,
`doctor`, and each refusal in the table — on Linux, in a container, with an empty
installation. **Nothing here has been run on a Windows PC, or against real stock**: not the
restore on a second machine, not a backup to a real second disk, and not the installed app's
`tgsell-backend.exe backup --restore` (2026-11-25), which `docs/DESKTOP_BUILD.md` checks by hand
on each new installer. That run is the operator's, and the first drill is the place to do it;
what it finds belongs in this section.

**Reset a machine to fresh — without bricking the backups.** Done on the laptop 2026-08-31
(SESSION §78). The trap: the wrapped vault key is a `settings` row *inside* `app.db`
(DATABASE §3.20), so "delete the database" taken literally destroys the copy of the key the
app itself reads, and with it the vault's `credential.enc` files. (The backups no longer go
with it: since 2026-11-12 the key file beside each set holds the same wrapped key.) A reset
therefore empties tables; it never deletes the file.

1. Stop the app. Confirm no process holds the DB.
2. Snapshot cold: `VACUUM INTO` a copy of `app.db`, and zip `data/vault/`, into
   `data/backups/pre-fresh-<date>/`. Open the copy and count what you are about to delete —
   the wipe inherits the restore drill's rule: unverified, it is a hypothesis.
3. Wipe rows: `DELETE` from every table **except** `alembic_version`, and in `settings` keep
   only `vault.key`. Then `VACUUM`. The schema stays at head, the passphrase stays the same,
   startup's `upgrade head` is a no-op.
4. Clear the files: `vault/accounts/*`, `vault/sellers/*`, `quarantine/*`; truncate the logs.
   Keep `backups/` — it is the recovery net, and step 3 kept it decryptable.
5. Afterward: sellers re-link by SMS, buyers re-seed at startup, `settlement.token_secret`
   re-mints itself, and safe mode should read **on**. Note the order it resolves in —
   **database override → code default** — so check the shield in the header. Step 3 keeps
   only `vault.key`, which drops any `config.safe_mode` override with it, so a fresh tree
   falls back to the default, which is on; that is why this step works. It also drops the
   backup folder and the Administrator switch, which go back to their defaults.
6. Delete the `pre-fresh-<date>/` folder (it is plaintext) once the fresh start is confirmed.

**Or: set the whole directory aside** — done 2026-09-01 (SESSION §94), and the better choice
when the answer to *"do I need any of this?"* is **no**.

```
data/  →  data.wiped-<stamp>/          # then start the app; it rebuilds data/ from nothing
```

It survives the same trap for a different reason. The procedure above keeps `vault.key` because
the vault stays put; this one moves the key **with** the vault, so the two never separate and
recovery is one `mv` back. What it must never become is a *partial* move: `app.db` and `vault/`
in different places is the one arrangement that destroys both.

- **The old backups belong to the old key.** `data.wiped-*/backups/` opens with the old
  installation's passphrase and one of *its* key files (sets from before 2026-11-12 have none,
  and need `data.wiped-*/app.db`). The fresh tree mints its own key, so never mix the two
  sets in one folder: the restore command takes the newest key file beside a backup, and a
  key of the other installation opens nothing.
- **Ignore it in git.** `data/` does not match `data.wiped-*/`, and the folder holds the same
  live `.session` files as the live one. Both patterns are in `.gitignore` as of 2026-09-01; on a
  public repo that gap is the difference between an ignored directory and a published account.
- **Afterward is step 5 above, plus one more:** the fresh tree has no key, so the first screen
  is first-run setup rather than sign-in — and it ends on a **new recovery key** (D112), shown
  once. The old installation's recovery key opens only the old installation's backups.

## 6. Housekeeping

| Task | Cadence | Note |
|------|---------|------|
| Review the quarantine | Weekly | Orphans and collisions accumulate; each has a reason and a resolve action |
| Review unknown transcripts | Weekly | The classifier's backlog is money and risk |
| Check the 2FA gap | Weekly | `twofa_present AND password IS NULL` — the recurring failure (**R2**) |
| Sanity-check prices by hand | Weekly | Compare two countries against the bot; a silent mis-parse mis-routes everything |
| Compare quoted vs paid | Weekly | The underpayment detector |
| **Rotate the TG-Lion API key** | **Once, now** | It was supplied in a plaintext note (**N8**) |
| Confirm `Privious_AC` is offline and encrypted | Monthly | 451 credentials earning nothing (**R6**) |
| Rotate the vault key | Yearly, or after suspected exposure | Documented, transactional, backup first |

## 7. What to watch, and the number that means "act"

| Metric | Healthy | Act when |
|--------|---------|----------|
| Price freshness per buyer | < 1 h | > 6 h, or `sync_price_channels` has stopped advancing |
| Quoted vs paid gap | < 5% | > 15% on a buyer — you are being underpaid |
| OTP success rate per country | > 85% | < 70% over 10 offers — the activation route or proxy is broken (**R3**) |
| `unknown` rate per buyer | < 10% | > 20% — wording changed; dry-run and re-tune |
| Dead rate per week | Establish a baseline first | Any doubling — stock is rotting faster; sell sooner (**M9**) |
| Proxy failures | 0 | 3 consecutive — the breaker opens; fix before resuming |
| Verification staleness | < 7 days | > 14 days on stock you intend to sell |
| Pending money age per buyer | Within the buyer's window | Beyond it — stop selling to that buyer |
| Unreviewed unknown transcripts | < 10 | > 25 — the queue has become a backlog |
| Backup age | < 3 h (hourly) | The bell says it at three missed backups (§5); act the same day |

## 8. Capturing the NewOne mini app  (**[Q13]**, **D20**)

NewOne Receiver is the best-paying buyer for several countries, and until 2026-10-04 it was the
only one a run could not sell to. It is not a chat bot: ninety days of conversation with
`@Virtual_Nuumberr_bot` is two messages — `/start`, and *"Choose an app below"*. Selling happens
inside a Telegram **mini app** over an HTTP backend nobody here had read, so **D20** kept
`supports_automated_settlement` off and the run refused it by name.

> **Both switches are on as of 2026-10-04 (§275).** The pipeline was built (§272), verified
> against the live backend (§274), and the switch — which until then had no handle anywhere in
> the product, **D93** — was thrown by the operator from the Buyers page. A run can now sell to
> this buyer. What §8 still asks for is unchanged and is now the whole of it: **rehearse with a
> dry run, read the transcript, then watch one real sale**, because the success envelope and
> the refusal envelopes on the wire can only be learned from a sale that happens.

> **Done on 2026-09-09, and not this way.** *"Only a real sale produces one"* turned out to be
> false: the app is a Vite build that ships its whole API in one bundle, so the backend, the
> auth exchange, all thirty-three endpoints and the order book were read from the operator's
> browser **with no account submitted**. See [`capture/newone-miniapp.md`](capture/newone-miniapp.md);
> prices have come from `GET /orders` since that day.
>
> **The procedure below still stands for what is left** — the event stream's frames, what a
> completed sale returns, and the refusal envelopes — because those genuinely need one sale.

What unblocks that is an observation, and only a real sale produces one. This is the procedure.
It is written down because it is done once and must not have to be guessed at the second time.

**Before you start.** Sell an account you were going to sell anyway — the capture is a
by-product of ordinary work, not a reason to spend stock. Have the number's login code path
ready as usual; nothing about the sale changes.

1. **Open Telegram in Chrome**, not the desktop app: `https://web.telegram.org/k/`. A desktop
   client's webview cannot be recorded.
2. **Open DevTools → Network** *before* opening the mini app. Tick **Preserve log**. Leave the
   filter empty — the interesting host is not known yet, which is the whole point.
3. Open `@Virtual_Nuumberr_bot` → **Open App** → **＋ Sell account**.
4. **Do one complete sale**, start to finish, including whatever the app shows afterwards —
   the order appearing in the list, the status changing, the balance moving. The endpoints that
   report a sale's *outcome* are the ones a rulebook is made of, and they only appear after the
   handover.
5. If the app refuses the number — already sold, country full, an active session — **capture
   that too, in a second file.** A refusal is worth as much as a success: those replies are what
   the classifier has to recognise, and a capture of one happy path cannot supply them.
6. Right-click in the Network panel → **Save all as HAR with content**. Keep it outside the
   repository.

**Then read it, never commit it.**

```
python scripts/read_miniapp_capture.py newone.har --hosts
python scripts/read_miniapp_capture.py newone.har -o docs/capture/newone-miniapp.md
```

The first command names the hosts so the backend can be identified; the second writes the
observation. **The raw HAR never goes into git** — it holds the `initData` blob, which is a
bearer credential for that session, and the numbers being sold. The document the script writes
is the artefact: it keeps methods, paths, status codes, call order, payload *keys and types*,
and where the credential rides, and redacts every value that could be one. `.gitignore` refuses
`*.har`, and `scan_secrets.py` refuses the obvious rest.

**What comes after.** Review the document, then write a `MiniAppAdapter` against it and dry-run
it like any other buyer. `supports_automated_settlement` stays `0` until a rehearsal has been
read, and `expects_otp` stays derived from the script rather than asserted. Until then NewOne is
sold to by hand from Inventory, which the drawer already explains in the buyer's own words:
*Open @Virtual_Nuumberr_bot → Open App → "＋ Sell account", then enter the number.*

## 8b. Decommissioning the predecessor

Before `D:\Saba Mobela working` is switched off — the only chance:

1. **Export `settings/config.json` in full.** The `selling_*_markers` lists and TG GET's real
   sell command are documented nowhere else (**M4**, **[Q3]**).
2. **Copy all ledgers**, including `sell_ledger.sttar.json` if it ever appears.
3. **Save one complete transcript per buyer**, including the OTP exchange and the confirmation
   line — this answers **[Q6]**, which blocks live selling.
4. **Snapshot `sessions/`** (`active`, `2fa`, `keep`, `Sold`, `Privious_AC`) to encrypted cold
   storage before anything imports from it.
5. Keep the old app installed but **not running** until the new one has completed a full live
   run and a clean reconciliation. Two apps must never hold the same session file open
   (**B23**).

## 9. Starting, Re-Opening & Exiting the Project

- **Starting**: Run `start.bat` (or `desktop.bat` for standalone desktop mode). This bootstraps virtual environment and Node dependencies if needed, applies schema migrations, and opens the app in its own Chromium window — the portable one in `browser\` first — with no browser tab (since 2026-10-20; `TGSELL_OPEN_BROWSER=true` adds one; with no Chromium on the machine a tab opens instead).
- **As Administrator, from the first click** (since 2026-10-21): before it starts anything, `start.bat` asks Windows for Administrator rights — Windows' own UAC prompt, naming *Windows Command Processor* — and continues in a new, elevated window, so Device Access shows every admin capability in effect without a trip to *Restart as Administrator*. *No* starts the app with standard rights as before. To stop being asked: **Settings → Site Settings → Security → Start with Administrator rights**, off — `start.bat` reads that choice at the next start (`preflight launcher`; it was a line in `.env` until 2026-11-12). The elevated window gets the first one's `TGSELL_` settings. What follows from it: everything the app starts — its Chromium window, Account Lab's Telegram, the emulator's installer — runs with the same rights.
- **Re-Opening Active Instances**: If the project is already running, clicking `start.bat` or `desktop.bat` detects the active server through its health route and asks it one more question — **is it the code in this folder?** (`GET /system/code`, `services/code_freshness.py`). The same version: the server opens its own window (`POST /system/window/open`), so the window has the server's rights — a standard-rights Chromium could not join an elevated one — and nothing else happens; Windows is asked for nothing. A newer folder — a file the server runs changed after it started, or the interface's source moved past its build since then; a server too old to know the route counts too — is loaded: the launcher stops the server, waits for the port to close, and starts it again, the interface rebuilt on the way up. Until 2026-11-09 a click after an update reopened the old version, and the only way to the update was to stop the app by hand. A live sell run would end in that restart, so then the launcher asks (*Y/N*; No in 30 seconds, and with no console to answer in) and opens the running window when the answer is No. `start.bat open` only opens the window — it never starts or restarts a server.
- **From a command line** (`start.bat help`): `start.bat status` says whether it is running, on which port, and whether this folder holds a newer version; `start.bat stop` stops the server and its workers and **waits until the port has closed** before saying so (until 2026-10-20 it printed *cleanly stopped* whether anything had stopped or not); `start.bat restart` stops it and starts it again on request; `start.bat local` starts it, or starts it again, with the sign-in checked on this PC, for while the sign-in server is closed (**D261**, §13) (`start.bat tunnel` was removed in **D219**). `desktop.bat` takes the same words.
- **The port** is `8765`, or `TGSELL_PORT` when the window sets it — in every launcher and in the app, the same two places and no third. No file is read. **Another program on that port is said to be one** (since 2026-12-22), by its name and process id where Windows gives them: *Port 8765 is in use by another program, not Saba Center*. Until then anything that listened there was taken for the app — `status` said *running*, `stop` asked it to stop, and a click opened the app's window onto its page. Close that program, or set `TGSELL_PORT` to another port in a command window before `start.bat`. An app that is still starting, or too busy to answer, gives the health route no answer at all and is still taken for the app, so that a second one is never started on its port.
- **The window that started the app stays open while it runs.** Since 2026-12-22 nothing of `start.bat` is read after the app has ended, and the app's own exit code is the file's. `cmd.exe` reads a batch file as it goes, from a place it remembers: a window left open across an update that replaced `start.bat` carried on from the old place in the new file when the app stopped. A window opened by a `start.bat` older than that still does so, once — close the app before updating a PC that was started by one.
- **Close Confirmation Protection**: When closing the project by clicking the cross icon (`X`) in the top right corner of the window or in the in-app top-right header, a confirmation modal prompts the user before exit, preventing accidental termination of active background workers and Telegram sessions.

## 10. Account Lab — opening an account in a real Telegram *(server-only on `center.sabamobela.com` since D236)*

1. **Find the account** — Account Lab's search takes any part of the number, a name, `@username`, or a
   country code (`mx`). From Inventory: open the account, then the flask button, *Open in Account Lab*.
2. **Choose the client** with the two icons beside *Open* — Telegram Portable (this PC) or Android
   (a device on ADB). The choice is remembered.
3. **Open.** The number goes onto the clipboard and the code listener starts.
   - Portable, first time for this account: Telegram offers a proxy — **Enable** it. From then on
     it opens already on its proxy and asks nothing.
   - Android: *Enable* the proxy every time — its Telegram keeps one proxy for all its accounts.
   - *Signed in here*: nothing to sign in; Open just reopens it.
4. **Sign in.** Paste the number. The code arrives with a chime and is already on the clipboard
   (on Android it can be typed for you — tick *Type the code into the app*). Then the 2FA password,
   if it has one: *Reveal* and paste.
5. **Close** when done. It ends this account's Telegram only — every other Telegram stays — and its
   bridge. A bridge nobody uses closes itself after 15 minutes.

**Reading the light.** Green — connected through the exit. Amber *waiting* — Telegram has not
connected: enable the proxy it offered, or press *Send the proxy again*. Red — the exit refused, in
its own words: try *Fresh exit* on the account in Inventory, then Open again.

**When the app stops,** Account Lab's Telegram windows stay open and cannot connect at all — they go out
only through the app's bridges — until it is started again.

**`data/tglab/bridges.json`** is the record of each account's port. It is not in the backup. Lost,
every account's proxy has to be enabled once more in its Telegram, and ports an account moved off
are no longer known — keep it.

## 11. A new PC — `start.bat` sets everything up by itself

*Checked 2026-10-20 with a fresh clone of `dev` from GitHub, started by its own `start.bat` on a spare
port: the server answered after **182 s** with the first-run screen. Account Lab's tools were added to the
first start the same day — five of them downloaded for real into a scratch folder and checked.*

*And on 2026-12-22, a fresh clone on another PC, with a slow line and little free memory: about
**32 minutes** from the click to the sign-in screen — the Python packages done after about twelve,
the web packages and the interface after twenty-seven, the tools after thirty. For most of it the
window showed one line, "starting project very soon", and for part of it the window stood still
because it had been clicked. What changed that day is marked below.*

**Double-click `start.bat`. On the first start, by itself:**

1. **Python 3.12** and **Node.js** — used if they are there; if not, **downloaded, checked and
   installed without a question** (since 2026-11-03, the operator: *"when user click that file then
   automatically download all the things"*): Python 3.12.10 from python.org, installed for this user
   only with *Add python.exe to PATH* ticked, and run only with the Python Software Foundation's
   Authenticode signature on it; Node 22 as a portable copy from nodejs.org, unpacked into
   `.tools\node` only when its SHA-256 matches the `SHASUMS256.txt` published beside it. A download
   that fails its check is deleted, never run, and the address to install by hand is shown.
   `TGSELL_AUTO_INSTALL=false` asks before each download, as the file did before. A Node already
   on the machine is used only if the interface build can run on it — 20.19+ or 22.12+ (Vite 8);
   an older one is named and the portable copy is unpacked beside it. The checks need no
   working Windows PowerShell: the Node digest goes through `certutil`, and the Administrator
   prompt, the port probe and the installer's signature use PowerShell 7 when 5.1 cannot load
   (found on a machine on 2026-11-09). With neither PowerShell the app still starts, with
   standard rights, and says what it could not check.
2. **The Python packages**, **the web packages**, **the interface**, **the database**. Each long
   step says what it is doing and how long that usually takes, counts the time, and shows the
   newest line of what it runs (`app/server/launch_step.py`, since 2026-12-22). All it wrote is kept
   in `%TEMP%` — `tgsell-venv.log`, `tgsell-pip.log`, `tgsell-npm.log`, `tgsell-web-build.log` — and
   the end of it is shown when a step fails. A first start says that it takes minutes and to leave
   the window open.
3. **Account Lab's tools** (`app/server/tools_setup.py`, run by `start.bat` before the server) — each from its
   maker, and **checked before it is used**:

   | Tool | From | Checked by | Size |
   |---|---|---|---|
   | ADB | dl.google.com | `adb.exe` signed by Google LLC | 8 MB |
   | scrcpy | Genymobile's GitHub releases | the release's SHA-256 | 11 MB |
   | Telegram Portable | telegram.org | `Telegram.exe` signed by Telegram FZ-LLC | 77 MB |
   | Telegram for Android | telegram.org | its manifest names Telegram | 71 MB |
   | Chromium — the app's window | Google's Chromium build store | Google's own MD5 (skipped if system Edge/Chrome/Brave is present) | 356 MB |

   **Lightweight by default.** Chromium is skipped whenever Chrome, Edge or Brave is already installed;
   Account Lab runs on the ~77 MB Telegram Portable. No Android emulator is fetched or installed: LDPlayer left
   the project on 2026-11-09 (the operator: *"permanently remove"*), and *Open on Android* means a device
   over ADB — USB, or Wi-Fi with *Connect ADB*. Transient media caches in `data/telegram_portable/<phone>`
   are pruned when Account Lab closes an account, and sold accounts lose their portable profiles in the 7-day
   retention cleanup.
4. **The app opens** in its own Chromium window, on setting the app up — no wizard in front of it
   (**D111**). Saying *Yes* to the Administrator prompt is the consent; nothing is withheld until
   somebody changes it under *My account → Device access* — two boxes, *Allow device access* and
   *Run as Administrator*, each with its state in a few words (**D120**). What the steps above put
   here is still readable at `GET /system/permissions/workstation`, for support.

5. **Signing in.** With the sign-in server answering: the Saba MoBeLa account — email, password
   and the code from its authenticator. With it closed, as since 2026-12-22: the PC checks the
   sign-in itself, and on a PC nobody has signed in on the first person chooses an email and a
   password and becomes its owner (**local mode**, §13).

**Nothing in the tool setup needs Administrator rights**: every tool unpacks into `tools\`. The one
prompt a start shows is `start.bat`'s own request to run the app as Administrator (since 2026-10-21).

**A start that was cut short mends itself** (since 2026-12-22). A window closed while the first
start was still making `.venv` left a Python in it and no pip; every start after that said *check
your internet connection* and stopped at `No module named sqlalchemy`, and only deleting `.venv` by
hand helped. `start.bat` now asks the environment for its pip before it installs anything, and makes
it again, with another Python than its own, when there is none. An environment that works is used
without searching the PC for Python first: that search cost about twenty seconds on every start.

**An install that may not read pip's cache is tried once more without it** (since 2026-12-22). A
start as Administrator leaves in pip's cache the one package it has to build itself (`pyaes`), with
rights for administrators only. A later start with standard rights — the prompt answered *No*, or
`TGSELL_RUN_AS_ADMIN=false` — then stopped at `[Errno 13] Permission denied` whenever it had to
install. The window now says *stopped … (Permission denied). Once more, without pip's saved
downloads*, and the second try downloads what it needs; both tries are in `%TEMP%\tgsell-pip.log`.
Any other failure is shown as it is and not tried again.

**A click in the window no longer stops the start.** Windows' console holds every program that
writes to a window while something in it is selected, and a click selects: the title turns to
*Select …* and nothing moves until Esc or Enter. The long steps, the tools' download and the app
itself now switch that off for as long as they run (`app/server/console.py`). In the few seconds
between two steps a click can still hold the window: press Esc.

**Afterwards, Account Lab needs nothing by hand either.** *Open on Android* installs Telegram on the attached
device when missing or older, and switches its proxy to the account's exit.

**Switches**, set in the window before the click (`set NAME=false`) — there is no `.env`, and
neither is something an operator needs: `TGSELL_AUTO_INSTALL=false` asks before Python or
Node is downloaded; `TGSELL_TOOLS_AUTOSETUP=false` leaves `tools\` alone. Chromium is not updated by itself — delete
`tools\browser\` and the next start fetches the current stable build.

**What is still yours to copy** — your data never travels in git:

| Copy from the old PC | What it is | Without it |
|---|---|---|
| `data\` (with the app **stopped** on both PCs) | the database, the vault, every account's session, `tglab\bridges.json` | the app starts **empty**, at the first-run screen |
| *(nothing else)* | settings are rows in `data\app.db`, and the proxy account is sealed in it | — there is no `.env` (**D101**). One left over from before is not read; the start says so |

## 12. Deploying to center.sabamobela.com

> **Closed since 2026-12-22.** The server these steps deploy to — 185.174.252.24, at Contabo — was
> switched off over a bill, and `center`, `hub`, `www` and the bare `sabamobela.com` all point at
> it. Until a new server stands (§13), none of this can be carried out: a merge to `main` that
> changes the app starts a deploy that has no server to reach. What follows is how it worked until
> that day, and how it works again once the address in it is a server that answers.

*Since 2026-11-19. Before that, every deploy to the server was made by hand (D125), and on
2026-11-18 — GitHub Actions starting no jobs on the account, and the server's key on another
machine — a merged `main` waited a day for it.*

**By itself.** A merge to `main` that changes what the server runs (`app/**`, `requirements.txt`,
`requirements-server.txt`, `alembic.ini`, `Dockerfile`, `.dockerignore`, `deploy/**`,
`.github/workflows/deploy.yml`, `.github/workflows/ci.yml`) starts `.github/workflows/deploy.yml`:
CI as the release gate and then `deploy/release.sh`. A merge of documents/tests alone deploys
nothing. **Current CI state (2026-11-29):** both `.github/workflows/ci.yml` and
`deploy/ci-on-server.sh` run the secret scan, `ruff` on `app/` and `tests/`, `pip-audit --strict`,
Python `pytest` (with the `postgres:18` hub DB tests and the `nsis` compile check), web (`npm test`,
`build`, `npm audit --omit=dev --audit-level=high`, plus `npm run gate` in `ci-on-server.sh`),
`desktop` and `client-desktop` tests, and the container smoke test (`saba-center` + `hub` +
`hub-staff` + `hub-worker` + `hub-postgres`). `380aad73` skipped the tests for a few hours that
day; `a648b248` reverted it whole (D250). Two repository secrets make deploys work:

| Secret | What it holds |
|---|---|
| `VPS_SSH_KEY` | the private half of the key made for the pipeline alone; the server's root accepts it with `restrict` (commands only: no forwarding, no terminal) |
| `VPS_SSH_KNOWN_HOSTS` | the server's host keys (`ssh-keyscan 185.174.252.24`): the runner talks to that server and to no other |

**From a PC**, when the pipeline cannot run — the same script, so the same steps:

```bash
# once: a key the server accepts, under the alias saba-vps in ~/.ssh/config
#   Host saba-vps
#     HostName 185.174.252.24
#     User root
#     IdentityFile ~/.ssh/saba_vps
#     IdentitiesOnly yes
bash deploy/release.sh                  # origin/main, after the checks pass on the server
bash deploy/release.sh --ref <commit>   # a commit that is on origin/main
```

Git Bash on Windows runs it as it is. In order, stopping at the first failure:

1. **The commit** — `origin/main` unless named; refused unless it is on `origin/main`.
2. **The checks** (skipped by `--no-checks`) — the secret scan on this PC, then
   `deploy/ci-on-server.sh` on the server in throwaway containers (`ruff`, the `pytest` shards,
   the `client-desktop` tests, and web `test`, `typecheck`, `gate`, and `build`). Nothing on the server has
   changed until here.
3. **A copy of the database**, taken while the app runs (SQLite's own backup), kept in
   `/root/saba-center-snapshots/` — the last 10, named by time and by the commit that was
   running. To go back: stop the app, copy one over `app.db` in the volume, start it.
4. **The files** — unpacked beside `/opt/saba-center`, counted against the commit, then synced
   so the folder holds exactly the commit. `deploy/.env` (the pepper, the domain) is the
   server's own and is never replaced or removed.
5. **`deploy/deploy.sh <commit>`** — build, start, wait until healthy, and refuse private-network
   bypass (`403`). Since H-15 (D203) the same step runs **the hub stack**: makes/preserves hub keys in
   `deploy/.env`; starts `hub-postgres` and `hub-migrate` (`python -m app.hub.provision` applying
   `h001`–`h014` and `app/hub/grants.py` RLS role rights); then starts `hub`, **`hub-staff`** (internal
   dashboard assertion service on `:8771`), and **`hub-worker`** (no-egress intake/sealing/blind-index
   worker); waits until healthy and proves both paths (`http://hub:8770` beside the website's API
   and hub JWKS fetch through Caddy).
6. **From outside** — the container runs the commit, and `https://center.sabamobela.com/api/v1/health`
   answers 200.

**After a deploy** the vault is shut until somebody signs in (S10); on the hosted copy it opens
for the first person the sign-in server vouches for (D129).

## 13. While the server is closed (2026-12-22 →)

One server carried everything that is not a PC: the sign-in gateway and the website
(`sabamobela.com`, `www`), the app's copy for the browser (`center.sabamobela.com`) and the hub
(`hub.sabamobela.com`). It was switched off over a bill on 2026-12-22. The owner means to buy one
from another provider; there is no date yet.

**What still works, on a PC started from source with `start.bat`:** everything that is the PC's
own — Inventory, selling to the buyers, Account Lab, proxies, the PC's own backups (§5). Telegram
and the proxy providers are not on that server.

**What does not, anywhere, until a server answers again:**

| | Why |
|---|---|
| Signing in with the Saba MoBeLa account, the authenticator code, *Sign in with Saba MoBeLa* in the browser, *Forgot password?* | the gateway is the website's |
| Adding a person, or switching one on or off | the Admin Portal is the website's |
| The installed app, seven days after the server last answered for its person | D115's bound; local mode is never the installed app's (D261) |
| *Restart to update*, the download page, a new release reaching a PC | installed apps ask the website |
| Imports and deliveries through the hub, upload links, API keys, the connections a PC takes from center | the hub and center were on it |
| A deploy (§12), and a release, which needs a deploy run that passed on the tagged commit | no server to deploy to |

**Starting a PC.** Double-click `start.bat`. As it starts, the app asks the sign-in server once
whether it answers, and the window says what it found.

- **A PC nobody has signed in on** goes into local mode by itself. The screen says so; choose the
  email and the password you will use here, type the password twice, save the recovery key it
  shows once, and choose a PIN. You are that PC's owner. Use the email of your Saba MoBeLa
  account: when the server is back the same person signs in through it, and everything on the
  PC stays theirs.
- **A PC people have signed in on through the server** keeps D115's rule: for seven days after
  the server last answered for them, their password alone signs them in. After that — or for
  anybody at once — close the window and run `start.bat local`: whoever is on that PC's list
  signs in with the password it last knew, and no code.
- **`set TGSELL_LOCAL_MODE=never`** in the window before `start.bat` keeps local mode off.
- The jobs that need the server (`hub_sync`, `hub_lease_renew`, `bring_connections`) are not queued in
  local mode, and start again when the server checks the sign-ins.
- Nobody new can be added to a PC in local mode, and what the server would have checked is not
  checked: no code, and with `start.bat local` no seven days and no switch on the website. That
  is the price, written down in **D261**.

**When a server answers again** there is nothing to switch back. The next start finds it; people
sign in with their Saba MoBeLa account, the code included; a sign-in kept in local mode asks to
sign in again; a password that differs from the one chosen here has the vault ask once for the
recovery key or the previous password.

**What was on the closed server, and is not in git.** The records say every backup of the server
was on its own disk; taking them off it was still open (`todo.md`, H-03). Before the old server is
given up for good, ask the provider for these, or for the disk:

| On the server | What it is | Without it |
|---|---|---|
| `/opt/saba-center/deploy/.env` | the pepper, the hub's keys and its master key | a new master key leaves every account stored in the hub unopenable (`docs/env.md`) |
| the Docker volume `data` | center's database and vault, its backups and deliveries | center starts empty |
| the volumes `hub-postgres-data`, `hub-intake`, `hub-files` | the hub's database, and clients' and accounts' files, sealed | the hub starts empty; what clients delivered is gone |
| `/root/saba-center-snapshots/` | the last ten copies of center's database, one per deploy | — |
| the website's own database and files | every account people sign in with, their authenticators and their switches | every account is made again there, each with a new authenticator |

A PC's own `data\` folder was never on the server, and is as safe as that PC and its backups.
**It is no copy of the server either:** a PC's backup sets hold that PC's database and vault and
nothing of center, the hub or the website. GitHub's secrets are the pipeline's SSH access, and
none of the keys below.

**First of all: keep the disk (2026-12-23).** Until a copy has been opened somewhere else, the old
server's disk is the only one there is.

1. **Ask Contabo in writing** until what date the disk is kept, and that nothing on it is
   deleted, reinstalled or given to another customer before then. Paying the bill to have it back
   for a month costs less than what is on it.
2. **Take the whole disk** where they offer it: a snapshot or an image, or their rescue system
   and a copy from there. It cannot leave out something this list forgot.
3. **Failing that, these, and all of them.** The two settings files first; they are small, and
   the rest cannot be read without them:
   - `/opt/saba-center/deploy/.env`. `HUB_MASTER_KEY` opens every account stored in the hub,
     `HUB_INTAKE_PRIVATE_KEY` what clients have sent and the worker has not opened yet, and
     `HUB_BLIND_KEY` finds a number among them. `CENTER_PEPPER` belongs to center's vault.
   - `/opt/saba/infrastructure/contabo/.env`, the website's.
   - the volumes and folders of the table above. Copy a database's volume while its container is
     stopped, or make a dump.
4. **Nothing is merged to `main` before the copy is made**, and no deploy is started by hand. A
   deploy that finds the server writes to it, and `deploy/deploy.sh` makes new keys where it
   finds none.
5. **Two copies, on two disks, neither of them this PC's own**, encrypted: whoever has the
   settings file and the volumes has every account. Never in git, in a chat or in an e-mail.
6. **A copy is good when it has been opened**: both settings files name every key that
   `deploy/docker-compose.yml` asks for (look at the names, never print the values); the hub
   started from the copy on a machine with no way out to the internet opens one stored account;
   center's vault opens. Only then is the old server given up.

**A new server: where the pieces are.** There is no single runbook for it yet; these are the parts.

1. **The website's side first** — the reverse proxy (Caddy) and the server's first setup are in the
   website's repository (`infrastructure/contabo/`, its `bootstrap-vps`), not here. This app's
   compose file expects that proxy's Docker network to exist already, under the name `saba_edge`
   (`deploy/docker-compose.yml`).
2. **DNS** — `center`, `hub`, `www` and the bare name each have an A record to the old address;
   all four move to the new one.
3. **The pipeline's secrets** — `VPS_HOST` (the workflow falls back to the old address without
   it), `VPS_SSH_KEY` and `VPS_SSH_KNOWN_HOSTS` for the new server (§12).
4. **`deploy/.env`** — put the old one back before the first deploy. `deploy/deploy.sh` writes a
   new one where it finds none, with new keys, and that is right only for a server that starts
   with nothing.
5. **The volumes** — restored before the first start, or the app and the hub start empty.
6. **Then §12**, as written. What the hosted copy must have closed before it is reachable is in
   `docs/superpowers/specs/2026-11-18-saba-center-on-the-server-design.md`, and the hub's
   hardening in `docs/superpowers/specs/2026-11-20-saba-platform-design.md`.
