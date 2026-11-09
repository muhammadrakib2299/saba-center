# Where the manual work is — measured

*Written 2026-09-18 (SESSION §255), for the standing brief of 2026-09-15 in `docs/TODO.md`
("minimise the manual work"). The brief says nothing is to be automated before an audit names
where the manual work actually is, measured against the running app and the real data. This is
that audit. Its numbers are a snapshot and will rot. Re-run the queries in the appendix before
quoting them.*

## What was measured

- **This installation's own record, read-only.** `data/app.db` opened with `mode=ro` while the
  app was running. A reader never blocks it. Only counts and dates were read: no number, name,
  note, buyer message or secret column was printed or copied here.
- **The window.** 2026-09-07 10:02 to 2026-09-18 04:48 UTC: eleven days.
  - **5,963 audit events.** **1,597** were made by a person, in **83 sittings**. A sitting is a
    run of actions with no gap longer than ten minutes.
  - **6,229 background tasks**, of which **133 failed**.
  - The stock: 1,195 accounts from 33 imports, 1,017 sales, 1,354 offers and 28 runs.
- **The code, for every manual action that showed up.** What the app already knew at that
  moment, what it asked the person to do, and — before any recommendation — whether it already
  does the thing by now. Two of the first draft's findings turned out to be fixed since, and are
  marked so below.
- **Batching.** Every figure is counted in both **events** and **sittings**. Marking 282 accounts
  in one bulk action is one decision, not 282; typing the vault key 72 times is 72.

## The short answer, ranked

Ranked by what each costs the operator (sittings, then events), weighted by how often it ends in
a failure that has to be dealt with again.

| # | Where the manual work is | Measured, 11 days | What to do | Automate? |
|---|---|---|---|---|
| 1 | **The selling itself happens outside the app** | 980 of 1,017 sales (96%) were read back from the buyers' chats; the app's runs made 30. 28 runs: 9 failed with an error; of 71 offers, 21 sold and 18 failed | Make runs worth trusting, then the schedule page: consent given once per plan, bounded | **Yes, within consent the operator gives in advance** |
| 2 | **Signing in, and the vault that locks behind the operator** | 79 sign-ins and 72 vault unlocks, in 68 and 67 sittings. The app started 81 times, and a restart signs everyone out. After 60 idle minutes the last session ends and the vault locks with it; background work that needs the vault then waits | **The operator's decision** (item 2): the vault's lifetime is a security choice, and it decides whether anything can run unattended — the schedule page included. Deferred with that page to the end of the project (2026-09-18) | **The operator decides first** |
| 3 | *Accounts verification cannot reach* — **built** | 482 *unreachable* verifications; 96 accounts stuck at *unknown*; 240 unverified accounts marked dead by hand ahead of a verdict, 98 of them still unreachable today. Exit refreshes failed 205 times and worked 84 | §260: the ladder (a fresh exit and a re-verify at 1 h, 3 h, 6 h, 12 h, then daily, for 14 days) and **one** proposal after 7 days and 3 real attempts, with the evidence | Retries automatic; the verdict stays a person's |
| 4 | *The hand-sale drawer used to look, not to sell* — **fixed before this audit** | Opened and closed 25 times, every one within 47 s; each opening reserved the account and wrote two audit events | Already done by §221 (2026-09-15): the drawer reserves at the first step that commits. The 25 are the pre-fix openings §221 counted (§256) | Done |
| 5 | *Clear all data, by hand, per account* — **built as a switch** | 69 requests in 15 sittings; 13 finished incomplete | §261: one installation-wide switch, off, rather than per buyer — the laptop's cleared accounts sold to all three buyers, and a clear must happen before a buyer is known. On, new stock is cleared and nothing goes out before its clear has run. The incomplete clears were verdicts, not transients (§258) | Once a person switches it on |
| 6 | *Password resets, by hand, per account* — **already the policy** | 34 requests in 8 sittings; 21 failed — 13 frozen, 3 empty password, 5 where Telegram did not finish | Already automatic since §222: the hourly sweep starts a reset for every locked account and re-queues one whose task died, behind *Clear cloud passwords automatically*; frozen ones are filed (§224). All 5 hand resets on the laptop are dated the day before §222 (§256) | Done |
| 7 | *Price drops nobody can close* — **fixed** | 31 of 54 alerts open: 23 *delisted*, 7 *price_drop*, 1 *no_reply*. No screen can acknowledge an alert, and a *price_drop* never closes itself | §259: a price drop closes when the price recovers, a short list when a whole one arrives, and marking the notice read acknowledges the alerts behind it | Done |
| 8 | **A fate undone in bulk** | 301 accounts marked dead by hand in 9 sittings; on 2026-09-15, 282 of them moved back to plain *set aside* in ten minutes | **A question for the operator** before anything is built: why? | — |
| 9 | *Frozen accounts* — **fixed** | 40 failed actions, all on 2026-09-10, each on an account not yet known frozen | Since §224 Telegram's error files the fate. §258 closed what was left: the menus, the drawer and the API no longer offer a reset, a sign-out or a clear on an account filed frozen, and a clear that meets the freeze files it | Done |
| 10 | *Rows that cannot be dialled, verified anyway* — **fixed** | 27 rows with no API credentials, verified on 2026-09-15, three failures each | The importer has refused such pairs since 2026-08-25, and §258 closed the rest: the verification answers instead of failing, *Scan again*, *Verify now*, *Fresh exit* and the menus leave those rows out | Done |

## Item by item

### 1. The selling happens outside the app

This is the largest manual job in the installation, and the audit's most important finding.
Of 1,017 sales on the books:

| How the sale reached the books | Sales |
|---|---:|
| Read back from the buyer's own chat history (`source = buyer_history`) | 980 |
| Made by the app's runs (`app`) | 30 |
| Recorded through the hand-sale drawer (`manual`) | 6 |
| Other (`button`) | 1 |

So almost every sale was made by the operator, by hand, in Telegram, and the app learned of it
afterwards. The app's own path — a run — was started 28 times by a person, in 19 sittings over
eleven days. (The runs table holds 34 rows; six are the bookkeeping record each hand sale writes,
with `stop_reason = manual`, and are not runs.) Of the 28, 18 completed, **9 failed with an
error** and 1 was stopped. They were small, 3.6 candidates on average. Their 71 offers ended:
21 sold, 18 failed, 14 duplicates, 8 refused later, 5 unknown, 3 skipped as already tried, and 2
needing a password. The offer errors were, in order: 8 *could not sign the other devices out —
frozen account* (item 9), 4 *could not connect through its exit* (item 3), 3 transient request
failures, and a handful of buyer refusals.

**What to do.** The operator does not need to be asked more often. They need runs that work,
and consent that does not have to be given at the moment of selling.

- **Take out what makes a run fail.** Frozen accounts and dead exits are 12 of the offer errors.
  Duplicates — an account the buyer already had — are 14 offers more. How many of those the
  buyer's own history held *before* the offer is the next thing to measure, and only then worth
  building on.
- **The schedule page (item 12 of the gap review) moves consent earlier and bounds it.** A plan
  names the buyer, the countries, the most accounts, a floor price and a window, and is armed by
  one tick that names the buyer, as a live run is since **D90**. At fire time every guard a manual run checks
  is checked again, and the confirm token is minted through the same code path. The person
  decides *what may be sold, to whom, and for no less than what*; the app decides *when*. It
  cannot fire while the vault is locked (item 2).

**What stays a person's.** Consent to an irreversible sale, and the floor under it.

### 2. Signing in, and the vault behind it

79 sign-ins and 72 vault unlocks, in 68 and 67 sittings, over eleven days in which the app
started **81** times. Many of those starts were restarts while the app was being built, and power
cuts, which the live checkpoint at the top of `todo.md` exists because of. Two things in the code decide the rest:

- **A restart signs everyone out.** Sessions live in the process's memory, by design
  (`services/auth.py`, the header says so). The vault key does too, so the first person in after
  a restart types the passphrase.
- **The vault locks when the last session ends, restart or not.** A session expires after 60
  minutes without use (`session_ttl_minutes`), and when the last one goes, `_drop_token` locks
  the vault: *"an unattended unlocked app is an unattended vault"*. From then on every background
  task that needs the vault is deferred every minute, and given up after a day, until somebody
  signs in.

That is a deliberate security position, and a sound one for a machine people walk away from. It
is also why nothing can run unattended: an operator who steps away for an hour stops the automatic
work that needs a key, and a scheduled run would never fire. Neither can be changed without the
operator choosing:

- **Keep the vault open for the life of the process,** independent of browser sessions, with the
  screen lock and PIN guarding the screen. The key would sit in memory as long as the app runs.
- **Keep the vault tied to a person, and accept that automation stops when nobody is signed in.**
  The schedule page could then run only while someone is signed in.
- **Unlock with the Windows account (DPAPI) at start-up, opt-in.** The key is then only as safe
  as the Windows login. It would also take the typing out of a power cut.

Until one is chosen, the schedule page is a page that cannot fire. That is why this item sits
second.

### 3. Accounts verification cannot reach

Verification reported *unreachable* **482** times. **96** accounts are still at *unknown*
liveness for that reason. Exit refreshes — a fresh address in the account's own country — failed
**205** times and worked **84**, and `reproxy_and_verify` ran 359 times.

The operator did not wait for it. **240 unverified accounts were marked dead by hand**, 177 of
them on 2026-09-08 and most of the rest on 2026-09-10. Telegram later refused **126** of those
numbers, so for those the call was right (their rows were deleted on refusal and re-created,
without credentials, by the **D69** migration). **98** are still unreachable today.

**What to do.** Retrying belongs to the app: a fresh exit, back-off, a daily re-verify for as
long as the account is unknown. The verdict *dead* does not, because an unreachable account may
be alive. After a set time — say seven days unreachable through exits that answer — the app makes
**one** proposal: "these N accounts have been unreachable for D days; mark them dead?", with the
evidence per account. That is one decision where there were 240.

*Built in §260 (D88)* — the streak on the account, the hourly `unreachable_sweep`, and the proposal
as an Inventory banner and a bell notice. A fresh exit that finds no working exit is not counted as
an attempt: a week of the provider's outage is not evidence about the account.

### 4. The hand-sale drawer

The drawer was opened and closed without a sale **25** times, every one within **47 seconds**
(most within 20). Each opening reserves the account — rightly, for a sale in progress — and
writes a *started* and a *cancelled* event. These are looks, not sales.

**What to do.** Reserve at the first step that commits: copying the number or fetching the login
code. Opening the drawer to read an account then costs nothing and leaves no trail.

*Already done when this was written — found in §256.* §221 (2026-09-15) moved the reservation to
the first committing step (`ManualSell.tsx`, `ensureReserved`). The 25 openings above are the
same 25 §221 measured before its fix; none is after it.

### 5. Clear all data

69 requests in 15 sittings; 54 finished and 13 finished incomplete. The operator is preparing
accounts one at a time.

**What to do.** Clearing destroys chats, so a person decides it — **once, per buyer**, as a
policy: "accounts for this buyer are cleared before they are offered". After that the app clears
as part of preparing an account, and retries an incomplete clear by itself.

*Built in §261 (D89), and not per buyer.* On the laptop the cleared accounts that sold went to all
three buyers, and a clear is minutes of Telegram work that cannot share a session file with a sale
— it has to happen before anybody knows the buyer. So it is one switch, off, which clears new stock
and holds each account back until its clear has run. As for *an incomplete clear retries itself*:
of the laptop's 18 incomplete clears, 12 were a username fault fixed on 2026-09-11 and 5 were
Telegram's *frozen* refusal, which no retry changes — §258 files that as the verdict it is.

### 6. Password resets

34 requests in 8 sittings, 21 of them failed: 13 on accounts that turned out frozen (item 9), 3
with an empty password, and 5 where Telegram did not finish. Nine accounts are at the password
wall today.

**What to do.** A policy, then automatic, as in item 5. Retry what Telegram did not finish. The
seven-day wait is already tracked (`waiting_until`).

*Already the policy — found in §256.* Since §222 the hourly `twofa_sweep` starts the reset for every
account Telegram says has a password nobody here holds, and queues it again when the last one
died; *Clear cloud passwords automatically* (Site Settings → Selling, on by default) is the
policy. Frozen ones are filed by §224 and wall sessions refused by §240. On the laptop all five
hand resets are dated 2026-09-14, the day before §222.

### 7. Price drops nobody can close

31 of 54 price alerts are open: 23 *delisted*, 7 *price_drop*, 1 *no_reply*. In the code:

- Three kinds close themselves. A *delisted* alert closes when the country returns in a full
  list, *no_reply* when the bot answers, *parse_failed* when a later pass reads the line.
- *price_drop* and *short_list* never do.
- **No screen can acknowledge an alert.** The endpoint exists (`POST /prices/alerts/{id}/ack`)
  and the client defines it, but nothing calls it since the Prices page's *Needs a look* strip
  went.
- Marking the bell's notice read is kept in that browser's storage only; it closes nothing.

So the 7 price drops will stay open for good.

**What to do.** Close a price drop when the price recovers to where it was. Let marking the
notice read acknowledge the alerts it stands for. The 23 delisted alerts are working as meant:
each waits for its country to come back.

*Done in §259*, both halves, and `short_list` with them — it never closed either, and a whole
list arriving is the proof the short one was a delivery fault.

### 8. A fate undone in bulk

301 accounts were marked *dead* by hand, in 9 sittings. On 2026-09-15, between 15:49 and 16:00,
**282** of them were moved back to plain *set aside*. *Dead* is a verdict about the account; *set
aside* only takes it out of the pool. The record does not say why they were moved back, and
nothing should be built on a guess.

**A question for the operator:** what was wrong with *dead* for those 282?

### 9. Frozen accounts — fixed since

Three kinds of action failed on accounts Telegram had frozen, each with Telegram's own words
*"a method that is not available for frozen accounts"*: 13 password resets, 19 *sign the other
devices out*, and 8 offers inside runs. **All 32 of the task failures were on 2026-09-10, and
every one was on an account not yet known to be frozen.** First contact is how the app learns it.

Since §224 (2026-09-15) that first contact files the fate by itself. The reset and the sign-out
catch the error and set *frozen* with Telegram's sentence as the reason, and triage does the same
for older dead tasks. **Left:** the row menu, the bulk menu and the drawer still offer a reset or
a sign-out on an account already filed frozen, and the API accepts it. There is no such case in
the data. When there is, it costs one task that fails and files the account again.

*Fixed in §258.* The reset, the sign-out and *Clear all data* are refused at the door for an
account filed frozen, greyed in the menus and the drawer with the reason, and a clear that meets
Telegram's frozen refusal files the fate the way the reset and the sign-out do — on the laptop,
five clears had met it and been recorded as *incomplete*, three of them after §224.

### 10. Rows that cannot be dialled — fixed since

The importer has refused a pair whose sidecar has no API credentials since 2026-08-25. The 193
such rows today are the refused numbers **D69** gave back (2026-09-10), set aside as dead on
purpose. On 2026-09-15, 27 of them were queued for verification anyway — *Scan again* re-queues
every unsold row of an import. Each failed three times with *"has no API credentials in its
sidecar; it cannot be dialled"*, 81 failures in all, and nothing was filed.

**Left:** treat that error as a verdict rather than retrying it, and keep *Scan again* and a
manual verify off rows that cannot be dialled.

*Fixed in §258.* The verification answers `undialable` instead of raising (a row still in the pool
is set aside with the sentence), and *Scan again*, *Verify now*, *Try a fresh exit*, *Fresh exit ·
N* and the menus leave such rows out — *Scan again* counts them in its answer.

## Noticed on the way

- **A run's own summary does not count its sales.** `sell_runs.sold` reads 0 for all 28 runs,
  although 21 of their offers were sold and 30 sales name one of them. Whatever reads that column
  says a run sold nothing when it sold. Fix it before the schedule page reports "sold today".
  *Fixed in §257:* the column was written once, when the run ended, and the buyers credit later.
  A finished run is now recounted whenever reconciliation writes a buyer's later word onto one of
  its offers, and a migration recounted the rows already written.
- **Not manual work, though it looks like it:** `seller.first_sync_requested` is the connect
  dialog starting the first sync by itself (`ConnectAccount.tsx`), under the person's name.
- **Error texts can carry a buyer's words.** Some offer errors quote the buyer's reply. They were
  only ever grouped by class here, and are not quoted.

## What genuinely needs a person

- **Consent to an irreversible sale**, bounded: which accounts, which buyer, the floor price, and
  when the consent runs out. Given once per plan (item 1), not once per click.
- **How long the vault stays open** (item 2). It decides whether anything runs unattended.
- **The *dead* verdict on an account that may be alive**, as one batch decision with evidence
  (item 3).
- **A destructive policy**, set once: clearing new stock — one switch for the installation since
  §261, not one per buyer, because a clear has to happen before a buyer is known — and signing
  an account out on sale.
- **Bringing the files.** Deliveries arrive by hand. All 33 imports were a folder chosen on
  screen, and the *verify after* and *check exits* defaults were already on for every one.
- **A buyer's refusal in its own words.** The app records it; it does not argue with it.

## What is already automatic, and working

Over the same eleven days the app ran 6,229 tasks on its own, and 133 failed. Of the recurring
jobs:

| Job | Runs | Failed |
|---|---:|---:|
| Account verification | 2,040 | 54 (item 10) |
| Price channel reads | 1,672 | 0 |
| Seller health checks | 384 | 0 |
| Buyer chat history reads | 381 | 0 |
| Fresh exit and re-verify | 359 | 27 (item 10) |
| Release of abandoned hand sales | 153 | 0 |
| Exit checks | 142 | 0 |
| Conversation scans | 127 | 4 |
| Reconciliation | 109 | 0 |
| Sole-possession sweep | 102 | 0 |
| Backups | 91 | 0 |

The books reconcile themselves (1,002 of 1,017 sales verified, 8 refused, 7 inside their window),
prices are read without anyone asking, and since §224 a task that dies of a known cause files the
answer itself. The work that is left is the list above.

*Since the audit:* the failures marked *item 10* answer instead of failing (§258), and a
verification that reaches a sold account answers too (§260; eleven had died on 2026-09-18). Two
jobs have joined the table — `unreachable_sweep` (hourly, §260) and `clear_sweep` (every ten
minutes, behind its switch, §261).

## Appendix: the queries

Run against a copy of `data/app.db`, or read-only (`sqlite3 "file:data/app.db?mode=ro"`). Every
one returns counts only.

```sql
-- person actions (actor is a user name, or "operator" before the owner account existed)
select action, count(*) from audit_events
 where lower(actor) in (select lower(username) from users) or lower(actor) = 'operator'
 group by action order by 2 desc;

-- where sales come from
select source, count(*) from sales group by source order by 2 desc;

-- runs (a hand sale writes a run row with stop_reason = 'manual'; leave those out)
select state, stop_reason, count(*) from sell_runs
 where coalesce(stop_reason, '') != 'manual' group by 1, 2;

-- tasks that failed, by kind and day
select kind, substr(created_at, 1, 10), count(*) from tasks
 where state in ('dead', 'failed') group by 1, 2 order by 3 desc;

-- accounts stuck unreachable
select count(*) from accounts
 where availability = 'quarantined' and liveness = 'unknown' and verify_result like 'unreachable%';

-- price alerts left open
select code, count(*) from price_alerts where acknowledged_at is null group by code;
```

Join audit rows to accounts on the number (`audit_events.entity_id = accounts.phone`), not the
id. A row re-created by a migration keeps the number and loses what the first row knew, so check
the dates before reading an account's present state into its past.
