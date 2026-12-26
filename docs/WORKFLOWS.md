# Workflows

Every flow end to end: **operator → UI → API → service → worker → Telegram/buyer → database
→ event → UI**. Failure paths are part of each flow, not an appendix.

Rule references point at [`PRODUCT.md §6`](PRODUCT.md#6-business-rules).

---

## 1. The flows at a glance

| # | Flow | Trigger | Reversible? |
|---|------|---------|-------------|
| 0 | **The first sign-in: set up** (**D114**) — a Telegram account, then the proxy account; the app is the setup page until both are in | The first person to sign in | Yes |
| A | Import and verify | Operator gives a local path | Yes |
| B | Sell a batch (dry or live) | Operator confirms a run | **Settlement is not**. Every number it could *not* sell is filed where the buyer's reply says it belongs, with that reply on the row (**D73**) — and every one of those fates is reversible by Release |
| B2 | **Sell one account by hand** | Operator opens the drawer on a row | Until *Record sale*; **the sign-out is not** |
| B3 | **Prepare an account, or a selection of them** — a new exit, the other devices, *clear all data* | Operator, from the drawer's Actions tab, the row's `…` menu, or the selection bar's `⋯` | The exit and the devices, yes. **The clear is not** — it deletes at Telegram |
| B4 | **A program asks for a live run** (§4.5) | A program, with a key that holds `sell.run` | The ask starts nothing. Approved by a person, it is flow B |
| C | Country full → retarget | A buyer says a country is full | Yes |
| D | Real-time prices | Channels every 60s, bots hourly, or on demand | Yes |
| E | Teach the classifier | An unknown transcript | Yes |
| F | Connect and manage a seller account | Setup, health sweep, or authorisation lost | Yes |
| G | Verification sweep | Nightly, or before a run | Yes |
| H | Reconciliation and balances | Books hourly + on connect; reconcile every 6h | Yes |
| I | Classify an account's conversations | Operator, or an import opt-in | Yes |
| — | Crash recovery | Process restart | n/a |

## 2. Ground rules for every flow

- **Nothing that talks to Telegram or a buyer runs inside an HTTP request.** It is a task, and
  every task is resumable.
- **Every step that touches money or credentials writes an audit row in the same
  transaction** (**I8**).
- **Ambiguity stops and asks.** No flow guesses its way past an unexpected state.
- **One client per account, process-wide** (**B23**) — and since **D74** that is a
  process-wide lock rather than a scheduling promise, which is what lets the flows below
  overlap without ever sharing a session file. **D76** is what made that true of a *run*: a
  run holds each number for its turn like every other dialler, so an offer and a login-code
  read can no longer meet on one file.
- **Two flows run at the same time** (**D74**). Each kind of work has its own lane with its own
  width, so importing a folder, selling a batch and proving stock go on beside each other
  rather than in turn — and a full lane cannot hide another lane's work behind it. The two
  exceptions are stated where they apply: an import is one at a time by default (a number in two
  folders is one import's at a time — review I8), and the backup drains everything and runs
  alone: while the lanes empty for it, only a login-code read and a sale's sign-out are still
  admitted, and nothing is once it has started (review W4). What each lane is doing right now
  is *Settings → Lanes*.

---

## 3. Workflow A — import

*Goal: a folder becomes trustworthy inventory, and everything untrustworthy becomes visible.*

The operator gives a path — the registrator's output, a USB drive, a delivery folder. **The
source tree is never modified** (**[Q8]**).

```
POST /api/v1/imports {source_path}  → 202, import row created
        ▼   worker: import_path   (EACH PAIR COMMITTED ON ITS OWN — four in hand at a time, D264)
 1. scan     list *.session and *.json, pair by stem
 2. classify complete pair            → candidate
             session without sidecar  → quarantine(orphan_session)      [F2]
             sidecar without session  → quarantine(orphan_sidecar)      [F1]
             unparsable JSON          → quarantine(bad_sidecar)
             name and .json disagree  → quarantine(collision)          [D269]
 3. dedupe   phone already held?      → SKIP, count as duplicate         [B1]
             **unless it is filed dead or banned** (Telegram's own session
             verdict, D69) — then the fresh pair is **re-imported**: copied
             over the dead pair, the row reset to `unverified`, and the
             ordinary verify → proxy → conversation workflow decides it again
             (checked BEFORE any file is copied)
             **a number a buyer already has** — a sale it has not refused, or an
             open receipt — is taken in but SET ASIDE and NOT dialled, with a
             dated line naming the buyer; a person releases it by hand  [D140]
             (every other dial refuses it too, but the sign-out that ends its sale)
 4. copy     into vault/accounts/<phone>/  (temp + fsync + rename)       [I1]
 5. derive   country from E.164 · proxy tuple → registry · api_hash and
             twoFA encrypted · canonical credential extracted            [B4, V2]
 6. insert   accounts row: liveness=unknown, availability=unverified
 7. resolve  does this pair complete an earlier quarantined orphan?
             → release the quarantine entry, note it in the report       [B2]
 8. enqueue  verify_account (the verify lane's width, `verify_concurrency`, default 4 —
             D74) · check_proxies naming ONLY the exits
             these accounts use, in parts of 500 (D264) — and nothing at all when
             they use none, since an
             empty scope is not "check them all" · optionally one conversation_scan
             per account that verification then proves sellable       (Workflow I)
             an account that came without an exit is given one from a connected
             proxy account first, or it is not dialled                    [D99, D269]
 9. admit    Telegram's answer decides: alive/2FA stay, dead/banned leave inventory
             with their pair kept in quarantine, unreachable waits          [D41]
        ▼   events: import.progress per pair
   IMPORT REPORT MODAL, then verification lands in the background
```

**Before it, the pre-scan is asked for and then asked about (D264).** `POST /imports/prescans
{source_path}` answers at once with an id; `GET /imports/prescans/{id}` says how far it is
(*Listing the folder*, *Read 386 of 1,300 pairs*, *Trying the exits*) and, once it is done, the
answer; `DELETE` gives it up, as *Stop* and *Start over* do. Nothing is copied. The pairs are read
eight at a time; at most 48 of the folder's distinct exits are dialled, a sample spread across the
folder, and the review says so (*of the 48 exits tried, out of 60*); the answer has at most 1,000
rows, those that need attention first, beside the counts of the whole folder. Fifty pre-scans
may be unfinished at once, as many folders as one request queues; one more is refused (409). It
was one request that answered when the whole folder had been read, with a row for each pair and
a dial for each exit: at 40,000 pairs it did not answer.

**Several folders are one request and one queue (D264).** The folder box takes a folder a line,
fifty at most, and past fifty the page says so before any folder is read. *Pre-scan N folders*
reads them one after another into one table: a row for each
folder with its pairs, new, already held, needing attention and exits failing; a folder that
could not be read says why in its row and is left out of the import. *Import N folders* is
`POST /imports/batch`: an import for each folder, taken in the order given by the import lane,
one at a time. The queue is drawn under the panel (*Next*, *Waiting · 3 ahead*, *Importing 49 of
120*) with *Watch*, *Cancel* for one and *Cancel the N waiting*, and folders can be added while
it runs. A folder already waiting or being copied is not queued twice. The request looks at
every folder before it writes anything, so nothing else waits while a disk is read. Twelve
imports at the same moment were decided against: the database takes one writer, and the folders
of one delivery share their exits.

**A backup that falls due meanwhile waits for the folder being copied (D264).** Everything else
goes on; the next folder and a selling run asked for in that wait start after the backup. While a
run is already going nothing is held, and the backup is made when the run and the folder then
being copied have ended.

**The report of a large import answers with the rows that fit (D264):** 1,000 rows, those that
need a person first, the counts of everything, and *Every row (.csv)* for the rest.

**A password placeholder is never dialled** (`bugs.md`, 2026-11-18). A registrator writes a
provider's placeholder where the password goes — `KOOKEEY_AUTHPWD-…`, `NODEMAVEN_PROXYPWD` — and
every dial fills it in from the proxy account connected on *Connects → Proxy*
(`proxies.resolve_password`). With no account for that provider here, the pair is still taken in,
the placeholder kept as it stands; the preview's probe answers `not_connected` without a dial,
beside the warning that names the provider; each verification files the account *unreachable* —
never dead — with *"This account's proxy is NodeMaven, and no NodeMaven account is connected here.
Connect it on Connects → Proxy and it is checked again."*, before the lease and before any retry,
and spends no attempt on the unreachable ladder. The exit check says the same, at health
`unknown`. Every other dial of the account refuses in those words before connecting. On the
operator's PC it used to be dialled: NodeMaven answered `407` to 49 accounts, every retry
included. **Connecting the provider checks those accounts again by itself** — each provider its
own accounts, never the other's — and *Verify them now* on its card does the same.

**A fresh exit asks the account's own data centre** (`bugs.md`, 2026-11-18). *Try a fresh exit*,
the import's re-try and the unreachable ladder all ask first whether the exit the account is on
carries Telegram — a plain `req_pq_multi` to the data centre named in the account's session,
through the exit, never the account's key (`reproxy.py`, gateway `exit_carries_telegram`). An
answer keeps the exit (a working exit is never changed); a line closed at once, a provider's web
page, a reset or a timeout counts as the exit's miss, and the first fresh exit in the account's
own country that answers the same question takes the account before it is verified.

**Every other check of an exit asks the same question since 2026-12-23**: the health check (after an
import and from its button; its hourly job is switched off, **D175**), the
import preview, *Test*, the connect of a proxy account and *Change proxy*. Until then they opened a
connection to `api.telegram.org`, which says only that the exit opens a connection: 972 of 973
checks said *ok* on the owner's PC while 48 dials through the same gateway failed. The data centre is
the one in the session of an account on that exit, or Telegram's first where there is none. An exit
that connects and carries no answer reads `no_telegram`: *degraded*, and *dead* after three in a
row, like any other miss. `domain/telegram_hello.py` has the question; no key and no account is in it.

**The full pipeline is not optional.** These were three operator switches; they were removed
from the screen and forced on in the backend (SESSION §58). A half-checked import is a
half-trusted account, and the switches only ever invited someone to skip the checks that catch
a dead exit or a revoked session. The `POST /imports` request fields are accepted for
compatibility and **ignored** — every import runs all three. (`schedule_scan(verify=…,
proxies=…)` keeps its parameters for the internal callers — the hourly job, a manual rescan —
that legitimately need them; the operator's import route is simply not one of them.)

| Stage | Always runs | What it does |
|-------|-------------|--------------|
| `verify_after` | yes | Dial every new account through its exit and prove it still signs in |
| `check_proxies` | yes | Probe the exits, scoped to the ones *this import's accounts use* |
| `scan_conversations` | yes | Classify each account's chats once it proves it signs in (Workflow I) |

**While it runs**, the worker writes a throttled progress snapshot (at most one per 0.8 s,
always the final one) onto the task row: `status, total, processed, imported, duplicate,
quarantined, failed, percentage`. The screen shows *"Importing 14 of 22 · 64%"* with live
counts, and offers **Cancel**. A failed or dead task offers **Retry**.

**A browser refresh does not lose the import.** `GET /imports/active` returns unfinished runs
with their live task, so the page re-attaches on mount instead of trusting transient browser
state. A run abandoned by a hard process crash comes back with `task_id: null` — visible as
running with no progress, rather than invisible.

**A fatal failure is recorded, not silent.** The run row gets `status=failed` plus a
sanitized one-line `error` and a `finished_at`; per-pair commits already made are kept. The
report modal titles it *"Import failed"* and shows the error.

### Workflow A2 — partner delivery (browser, ZIP, or API)

**On the copy on the server (D125) this is the only way in** (2026-11-18). The server cannot
open a folder on the operator's PC, so the Imports page there offers *Choose folder* and
*Choose ZIP/files* and not the path box, and a PC path typed into the API is answered with
those words rather than *could not be opened*.

An operator or partner can deliver the same `.session` + `.json` material without granting access
to the local filesystem. From **Settings → API keys**, the operator creates a key with the
`imports.run` scope and shares either the key's own page, `/upload/<key>` (D255: the page
is drawn for a key that opens it and nothing else -- `/upload` alone, or any other key, is a bare
404), or `POST /api/v1/imports/upload` with the key in a header. The Imports page also accepts a dropped ZIP or a folder selection
and sends it through the same staged-delivery route.

On center.sabamobela.com, where deliveries go on to the hub (D234), the key is **made with the
client its files belong to** — chosen from the hub's clients or pasted — and `POST /api-keys`
refuses a delivery key without one (`key.no_client`, D252). A key made before that is listed
with *Set client*. The `/upload` page asks `GET /api/v1/imports/key` as soon as a key is typed,
and says before any file is chosen whether it can deliver and where the delivery goes:

```
API keys: New key → Import preset → Whose files? (pick | paste ID) → Create → share /upload/<key>
/upload/<key>: key live and imports.run? no → 404 Not Found (as /upload, any other key)
          yes → page → GET /imports/key → Key ready | no client | not accepted
          → choose files → Deliver → open, pieces, finish → to the hub (client's) | Imports (team)
```

The sender may add an optional note (maximum 500 characters). The server writes the archive and
manifest under `deliveries/incoming/<delivery_id>/`, outside the vault, and returns
`202 pending_acceptance`. It does not extract, verify, or import yet. The operator reviews the
file count and note under **Imports → Incoming deliveries**, then chooses **Accept & Import**;
only that action extracts the delivery and starts the ordinary `import_path` pipeline. Rejecting
or dismissing an unaccepted delivery permanently removes its staged files.

With **Site Settings → Workers → Import deliveries automatically** on (off by default, **D216**),
the five-minute `delivery_sweep` presses *Accept & Import* itself, while the vault is open, for
up to three waiting deliveries a pass that a program sent with an API key. A delivery from this
app's own page, one whose import stopped part way, and one the importer refused stay for a
person. Every delivery, waiting or done, is listed under **Imports → Deliveries** (**D215**).

**Duplicates are a normal outcome, never an error.** Re-running an import over the same folder
after adding files is the intended way to work.

**Orphans auto-resolve.** A `.session` with no sidecar is quarantined; when the sidecar
arrives in a later import, the pair is completed and the quarantine entry closes. The
`Accounts files/` fixture exercises exactly this (**V7**).

**Verification** (`verify_account`) is the only thing that may set `sellable` (**B3**), and
since **D41** the only thing that admits an account to inventory at all:

| Result | liveness | availability | sellable stock? |
|--------|----------|--------------|-----------------|
| Identity returned | `alive` | `sellable` (or `held` if a hold rule applies, or while a buyer may have it, **D98**) | yes |
| Identity returned, **and Telegram lists a cloud password nobody here holds** | `alive` | `locked_2fa` — the reset is queued at once (§12c, **D84**). `held`, with no reset, while a buyer may have it (**D98**) | yes — the session works; back in stock in about seven days, on its own |
| `SessionPasswordNeeded` | `alive` | `locked_2fa` | the sign-in shape of the row above; an imported session, already signed in, never produces it |
| `AuthKeyUnregistered` | `dead` | `quarantined` · `disposition=dead` | **no** — set aside, with Telegram's own sentence on the row (**D69**) |
| `PhoneNumberBanned` | `banned` | `quarantined` · `disposition=banned` | **no** — as above |
| Connection/proxy failure | unchanged | unchanged, `verify_result=unreachable`, retried | yes, still waiting |
| Identity returned, **as a different number than the row's** | `alive` | `quarantined`, no fate · `verify_result=wrong_number` · both numbers in the note | **no** — the buyer's login code would go to the file name's own devices (review I7). A held row stays held; a row with an offer stays with its offer |

**A refusal keeps the row** (**D69**, 2026-09-10). It used to delete it and file the pair under
`data/quarantine/`, which kept every total honest and left the number visible only as a filename —
so the app grew a second screen, *Refused*, answering the same question as the **Dead** tab beside
it. They were one question. The number is now an account that has been set aside, in the same
bucket as the ones the operator sets aside by hand (**D42**), and the pair stays in the vault where
its row points. `quarantined` was already outside every sellable count, so nothing D41 fixed comes
back — and the way out is the button every other set-aside row has: *Verify now*.

An unreachable account is **never** demoted and **never** removed — otherwise a proxy outage
looks like dead stock, and one stale password would empty the inventory. Only Telegram's own
refusal removes anything, and never for an account that is `offered` or `sold`: the ledger's
record of what we did with a number outranks a later opinion of its session.

**A verification dials once, and reads what came back** (review T5, counted on 2026-11-17;
`bugs.md`, 2026-11-18). The connection it opens is not dialled again by the library when it
drops: left to itself the library redialled an exit that accepted a connection and closed it
about three times a second, for the whole forty-five seconds, on both attempts. A drop now
ends the attempt at once, and the second attempt is the only retry. Such an account is filed
*unreachable* with what the far end did — *"the connection through its exit (host:port) was
closed as soon as it opened, before Telegram answered"*, or *"its exit (host:port) answered
with a web page (HTTP 502 Bad Gateway) instead of carrying the connection to Telegram"*, which
is a provider with no address to give that account. Every other dial — a run, the login-code
reader, a sign-out, a clear, the reset, a chat scan — keeps the library's own redial
(`docs/TODO.md`, T5).

**A fresh exit is the recovery for one, and the import does it without being asked.**
`unreachable` often means the account's individual kookeey exit IP is dead while the rest of the
country pool is fine, and kookeey encodes the exit IP in the credential's `session str`
(**kookeey/DYNAMIC_PROXY.md**). So `reproxy_and_verify` (`services/reproxy.py`) composes a handful
of fresh sessions — a new IP in the account's **own** country — probes them, points the account at
the first reachable one, and re-verifies. A proved sign-in through it makes the account `sellable`
on its own, which is the whole move. It never spends a verify through an exit it has already
probed dead, and if *every* fresh session is rejected it says so — `auth_failed` across the board
is the stale-security-identity signature (**kookeey/TROUBLESHOOTING.md**), not a dead account.

**The exit the account is on is asked first** (review T1, 2026-11-11). *Unreachable* is also
what a flood wait and a slow Telegram are filed as, and for those the exit is fine: a new IP
under a session that is signed in is what made Telegram revoke sessions on 2026-10-20
(`lessons.md` §28). So before anything is composed the current exit is probed. If it carries
a connection to Telegram it is kept, the account is verified again through it, and the audit
trail says `account.exit_kept`. A fresh session is composed only when it does not answer.

**A wait Telegram named is not an *unreachable* to mend at all** (**D103**, review T3,
2026-11-12). The wait is written on the account (`accounts.flood_until`) by the one door every
dial opens through, and until it has passed nothing that only dials goes out: the queue does
not hand out a verify, a scan, a clear or a reset for the account, a verify asked directly
answers `flood_wait` without dialling, a run's pre-flight walks past the number for free, and
the ladder waits for Telegram's time rather than its own hour. The date stays on the row
until Telegram answers again, and while it is there the exit is not asked, not probed and not
changed — by the ladder or by hand. Two things are still let through, because a buyer is
waiting on them: a sale's sign-out and a login-code read.

The import's own proofs carry `retry_unreachable`, so step 8 finishes the job:

```
verify_account → unreachable → reproxy_and_verify → verify → alive | dead | 2FA
                               (its exit, if it answers;
                                else a fresh one of its provider;
                                else one of the other provider)
                                                                        | unreachable (unresolved)
```

**Exactly one retry**, two ways over: an idempotency key per (import, phone), and the fact that
`reproxy_and_verify` calls `verification.verify_account` *directly* — its result never comes back
through the verify handler, so it cannot queue another. A dead country pool therefore costs one
extra dial per account, not a storm. A manual *Verify now* does **not** auto-retry: the operator
has the **Fresh exit** button, and turning the nightly sweep into a re-proxy pass is the failure
that guard exists to prevent. While a retry is queued the report counts the account under
`retrying` — neither a settled verdict nor "waiting" — and the scan is not `done`.

**After the import's one retry, the ladder (§260, D88).** An account left *unreachable* is in a
**streak** — `unreachable_since`, `unreachable_attempts`, `unreachable_last_at`, written by
verification and cleared by any answer from Telegram — and the hourly `unreachable_sweep` verifies it
again when its wait is up, with a fresh exit only when the one it is on has stopped answering —
one of its own provider in its own country, and, when none of those carries Telegram there, one
of the other connected provider (**D175**, step 3; never for a stale provider account, and
never an account that is working):

```
miss 1 ──1h── miss 2 ──3h── miss 3 ──6h── miss 4 ──12h── miss 5 ──24h── … daily, for 14 days
                                          │
                   7 days and 3 real attempts, still in the pool
                                          ▼
          one proposal: "these N have not answered for a week — mark them dead?"
```

A fresh exit that finds **no** working exit is the provider's miss: the clock moves, the attempt
count does not, because that count is the evidence the proposal rests on. The ladder retries an
account already marked dead **by hand** too — a late *alive* clears that fate and puts the number
back (**D69**), or holds it when a buyer may have it (**D98**) — but never a sold, offered, frozen,
banned, waiting or duplicate one, and never a
row with no credentials. The proposal is a banner on Inventory and a notice in the bell; its one
button checks every number again at the moment it is pressed. *Fix stuck accounts automatically*
(App settings → Workers; it read *Keep asking about accounts Telegram could not be reached for*
until 2026-11-18) turns the ladder off; the *Fresh exit* button stays either way. From
2026-10-18 to 2026-11-18 the ladder was off whatever that switch said (**D175**). Each stuck row
on Inventory says when it is tried again — *unreachable · retry in 2h 5m* — from the row's
`retry_at`, or that nothing retries it and which two buttons are a person's.

**A number for sale that a buyer already has is asked about too (D263).** The import holds such a
number back; one that was in stock before the buyer's receipt was read stays for sale, and a run could
offer it to somebody else. The app finds them in the books and moves none: a banner on Inventory and
a notice in the bell open the list, with the buyer, the day and why. *Set aside* files the ticked
numbers as the import does. *Keep for sale* is a person's word that the buyer does not have them,
about what the row said; the number is asked about again when the books say something else. A release
by hand is the same word, about what this PC had read by then. A number whose sale stands cannot be
kept: no run offers it to anybody else before that sale is marked refused. **Until somebody answers,
a run can still offer the ones known from a receipt or a chat.**

Rejection keeps the evidence. The pair is copied into quarantine with Telegram's verdict in
`note` *before* the vault directory goes, and `account.rejected` is audited against the phone,
which outlives the row. Re-delivering the folder re-imports the number and asks again — the
right answer if it is ever re-registered.

**What the operator sees:** a live counter, then the report modal — *"31 taken in · 28
admitted · 2 already held · 1 quarantined"* — then, as verification lands, the admitted figure
settling to what can actually be sold: *"26 admitted · 2 refused by Telegram · 1 awaiting
proof"*.

---

## 4. Workflow B — sell a batch

**Several batches may run at once — one per connected Telegram account** (2026-09-05, §148).
Twenty German numbers through one account while thirty Venezuelan go through another is two
conversations in two chats; the same account twice would be one chat with two scripts talking
over each other, so that is the boundary and the only one. `run_offers` refuses a second live
run on a busy account **by name** — *"already selling — run #12 is still going"* — before it
writes a run row, the picker shows a busy account disabled with that reason, and *whichever is
free* now means free rather than merely able.

**And the queue starts them that way** (2026-11-18, **D151**). The sell lane admits as many
runs as there are connected accounts free, *plus* the runs already going. It used to count a
running run twice — once as an account taken, once as a run in flight — so with two accounts
and one run going, the second waited for the first. The queue also chooses the account: a run
left to *whichever is free* is given one on its own task as it is claimed, so two runs started
together never pick the same one; and a run whose operator named an account that is mid-run
stays queued until that account is free, rather than starting into the refusal above. The
queue's choice is a choice, not a name (**D151**, amended 2026-11-18): a run put back to wait —
its account in use, Telegram's wait — gives it back, and the next claim chooses again, so it is
never held to an account that is taken, or gone into a cooldown, while another is free.

**Watching several at once** (2026-09-05, §150). The chip per live run that first sat above the
Inventory table is now a **board** — *Live runs* in the header, with the count, opening `/runs`:
one card per workflow, each naming the buyer **and** the connected account, because two runs may
differ in nothing else. The card carries the bar (filled on what has come *back*, not what was
sent), the account in flight with the buyer's own step and the clock on it, the money booked, and
*Stop*. `GET /sell/runs/live` draws the whole board in one request; the per-run console is
unchanged and one click away.

### 4.1 Phase 1 — scope and the price matrix (read-only, instant)

```
Inventory → filter (sellable, country, stale?, 2FA?) → select
        ▼   POST /api/v1/sell/overview
  one SQL aggregate joining accounts × buyers × buyer_country_prices × capacity
        ▼
  Buyer × Country matrix: per cell → offerable count, price, expected revenue,
                                     or the reason the cell is blocked
  best buyer per row = highest payout with capacity   (B26, B30)
  expected total for the selection, and how stale the prices are
```

No Telegram connection is made. This is the last point at which being wrong is free.

**A dry run stops before the hand-over.** It sends the buyer's entry command — `/sell` for
TG-Lion, `/start` for TG GET — and then records what it *would* have sent.

TG GET's `/start` is a **reset**: it puts the bot back at the top of its own flow so the number
cannot land in whatever the bot was left in. That guard earned its place when the bot was found
sitting in its withdraw flow and answered a phone number with *"Sorry, this is not a valid
address USDT"*. It is marked `once_per_run`, so it runs for the first number of a run and is
skipped for the rest — a reset is worth doing once per conversation, not once per number.
TG-Lion's `/sell` carries no flag and runs every time, because it is not a reset but the
command that starts one sale. That the two differ is exactly why this is dialogue data
(**D17**) and not a rule in the interpreter.

Skipping the reset is safe in a *specific* way rather than a hopeful one: if the bot has
drifted, the number is answered with something the markers do not know, `buyer_acknowledged`
stays false, and **no login code is read or sent** — so the account is not handed over. The number and the login code never leave. That is what makes a dry
run a rehearsal rather than a sale, and it is why the same accounts can be run live
afterwards (**B6**).

### 4.2 Phase 2 — the gate

```
tick rows on Inventory → Sell → one dialog
   the buyer, what is going, what will not go and why, the consequence  [C1]
        ▼  POST /sell/runs/preview
   returns: what the run will take (`selling.eligible` — every number the run's
            own pre-flight would offer, asked through the same check, `stop_for`,
            D143: not sold, held, already offered, in a full country, never or too
            long ago verified, no exit or one that never reached Telegram, outside
            the buyer's prefix rule, a clear still owed…), each skipped number with
            the pre-flight's own reason, per-country counts, expected revenue,
            rules_version, blockers (nothing can run), live_blockers (a dry run
            still can), and — for a live run with nothing in the way — a
            confirm_token bound to exactly that set                          [B15]
        ▼  the dialog states the loss in plain words, once
   "Each account TG-Lion takes is archived and signed out: our session on it ends
    at Telegram for good." (The session file is kept since 2026-10-19; it no longer
    signs in.)                                       one tick naming buyer + count [D90]
        ▼  POST /sell/runs {..., confirm_token}
   the token is verified and SPENT here, at the click (2026-11-01): its five
   minutes are measured from the preview, never from how long the run then
   waits in the queue behind another run. The queue carries the confirmed
   numbers and their fingerprint — never the token — and the run offers
   those and only those. At its start they are held to the STABLE tier
   (D143, amended 2026-11-18): an account sold, held, set aside, in another
   sale or offered meanwhile is the stock changed, and the run is refused
   rather than run against the wrong stock                             [B15]
   — what comes and goes by itself in the queue (a verification gone stale,
   Telegram's wait, an exit, a clear) is that number's turn to skip, with
   its reason; a number the preview left out stays out even if it could go now
   refused unless: seller authorised · peer pinned and matching (B13) ·
                   buyer.live_runs_enabled · token valid and matching the
                   eligible set · proxy breaker closed
   safe mode is NOT a precondition: it stays on, and the run opens the one-way
   door for each confirmed account only while that account is being sold, the
   way a hand-sale does (safety.defuse / relock)                              [D48]
   — its own window, which it alone shuts: a number sold by hand meanwhile
   keeps the window its queued sign-out is waiting on (H, 2026-11-18)
   the task is never retried by the worker — a retry would be a second run —
   and a start that finds it on a lease does not queue it again (D150, §13)
```

**A run still in the queue can be withdrawn** (2026-11-18). When every connected account is
mid-run the balancer holds the new run back until one is free. The dialog says so from the task
(*Waiting for a free connected account*), and *Cancel the run* withdraws it while it waits —
nothing has been sent, no run row exists, the numbers are free for another run. Once the worker
has taken it, it is a run, and a run is stopped from its console.

**A run that finds its account in use waits for it** (2026-11-18). The price pass, the buyers'
books and a chat rescan hold the connected account for as long as a reply takes, and the
balancer cannot see them. The run opens the account *before* it writes its row; if something
else holds it, nothing is written or sent, and the task goes back to the queue with the attempt
given back — the dialog reads *The connected account was in use; waiting for it*, and the
confirmation, carried on the task as the confirmed numbers and their fingerprint, survives the
wait — and since 2026-11-18 (**D143**, amended) a number that goes stale or meets a wait while
it waits is skipped at its turn rather than refusing the whole run. It
used to write its row first, fail it after thirty seconds with *"It will be tried again"*, and
never be tried again. Any other reason the account will not open still fails the run, on its
row, in words.

### 4.3 Phase 3 — the run

Sequential, one account at a time. Each offer:

```
┌ pre-flight (free — see §5) ──────────────────────────────┬─ fail ─────────────┐
└──────────────────┬───────────────────────────────────────┘                    │
                   ▼ pass                                          record verdict
   live only: open the ACCOUNT's own connection through its       without messaging
   exit — the login code is read there. A dry run never opens      the buyer:
   it. If the exit will not connect: this account FAILS, the       needs_2fa / dead /
   next one is offered                                             exit not working /
                   ▼                                               another device,
   OURS ALONE (D57): on that same connection, list the devices,    parked as Waiting
   sign the others out, list again. Only an account that is        until the day is up
   alone goes on to a buyer that requires it. Telegram refuses
   the reset from a session under a day old → the account is
   parked as Waiting with the date; the hourly sweep brings it
   back. Recorded on the offer (`sessions_ended`)
                   ▼
   run THIS BUYER'S dialogue on the seller client (BUYERS.md §5)
   the number goes over in E.164 — `+` and the digits, the form a person
   types. `accounts.phone` stores the digits alone: that is the identity
   (B1), not the wire format                                          [§97]
                   ▼
   bot asks for the login code → THE OTP HANDOVER (below)
                   ▼
   await confirmation → domain.classifier(reply, markers)
   fixed order: duplicate → failed → sold → country_full → blocked → needs_2fa → unknown
                   ▼
   ┌──────────┬───────────┬──────────┬─────────────┬──────────────┐
  sold     duplicate    failed     unknown     country_full
   │           │           │          │              │
 price→cents  no sale,  no signout  NO ACTION    record capacity; that country's
 [B12]        NO sign-  stays       review        remaining accounts stop at
 settlement   out: the  sellable    queue [B9]    pre-flight, every other goes on
 (§6)         Duplicate
              bucket (§5b)

   a buyer that says **it** is down — TG GET's *"-The bot is under maintenance, please be
   patient.."* — ends the offer at the top of the next step, which is *before* the number is
   sent, and stops the run on the first one: a bot under maintenance answers every number the
   same way (**D70**). The offer is `aborted`, so B6 does not count it and the same accounts
   can run again when the buyer is back. Said *after* the number went over, the run still
   stops on it, but that offer is filed as the buyer answered it — B6 counts it, and when the
   login code went too the number is held for a person (**D98**) — never as *nothing was
   sent* (2026-11-18).

   once the code went and the buyer's receipt names this number, a later line that names no
   number (*Number already exists*, *This country is full*, a password prompt, a marker's
   *failed*) does not release or file the number: it is held for a person, `handover.
   unconfirmed` (**D98**, amended 2026-11-18). And a wait hears only this exchange: an edit
   of a bubble from before the wait began is not its answer.

   an exception inside one account is that account's failure, on its offer row
   (`run.offer_error`): before the number went over → aborted, back to sellable;
   after → needs_attention, and the account is parked `held` with the reason.
   The same for the offer's database steps, not only its conversation, and for the
   read-back after it (2026-11-18: an error in either used to fail the run and, with
   the sign-out at the end, leave every account received signed in). A failure in
   the door itself — a sale that cannot be written — still stops the run.
   Two consecutive errors stop the run (`error`). Nothing escapes: the run row is
   always finished — completed · stopped · failed — never left `running`.

   after a receipt, the final wait is a refusal watch (**D176**, 2026-11-18): five-second
   looks, past repeats, until the buyer's word on this number or 15 seconds — a refusal
   heard there signs nothing out. It used to end on the first repeat, ~4.5 s in, and call it
   sixty; a later refusal was signed out.

   two hand-overs in a row with the code sent and no receipt (`handover.unconfirmed`)
   stop the run too: `handovers_unconfirmed`, "two numbers in a row were handed over with
   no receipt from the buyer" (**D135**). A number whose code never went neither counts
   nor resets it; a hand-over the buyer answered resets it.
```

#### 4.3 The OTP handover

Where the audit is ambiguous (**C5**) and where money is lost today (**R3**). This is the
**assumed** protocol and must be confirmed against one real transcript per buyer — **[Q6]**,
which blocks live runs.

1. The buyer begins signing in as the account; Telegram sends the login code **to that
   account** as a service message.
2. The **account client** — already connected from pre-flight — **reads the account's own
   Telegram service chat first**, then listens for a push, then reads the chat again after
   every missed wait. Both halves matter. Listening is event-driven rather than polling,
   because the legacy ledgers contain *"gave up after 420s"* and 40-second polls are part of
   why. But a push that lands while the exit is resetting is never delivered: on 2026-09-02
   three forty-second waits heard nothing while the code sat in the chat the whole time, and
   the hand-sale beside it — which had always asked the chat first — found its code in five
   seconds. The run now does what the button does, with a tighter freshness bound: a code is
   this sale's only if it is younger than the moment this number went to the buyer (plus the
   clocks' slack), because this sale's code is caused by the buyer's sign-in, which follows
   the number. Until 2026-11-18 the bound was the button's five minutes, and a number offered
   again soon after an earlier sign-in had that sign-in's code handed over as this one's.

   When there genuinely is no code, the transcript says **which of four things** the chat
   held: a code older than the window (it *was* delivered), recent traffic with no codes in it
   (what SMS delivery looks like from in here), nothing at all, or — since §244 — that the chat
   **could not be read**, which is the absence of evidence rather than evidence of absence and
   is never acted on as silence.

   And it does not spend three listens to learn that (§241, **D85**). After one missed listen
   the run asks whether Telegram has written *anything* to the account since the buyer asked;
   when it has not, the read stops, the transcript says so, the row's note reads *the login
   code never reached this account's Telegram*, and the run moves to the next number. A chat
   Telegram is still writing to earns the buyer's other attempts as before, and so does one that
   could not be read.

   **The window is measured from the moment the buyer acknowledged the number**, not from the
   time spent inside the listen, and it is the longer of the two readings — everything between
   the acknowledgement and the first listen is 10–30 seconds the arithmetic used to leave out
   (§244).

   **The rest of the script still runs.** The early stop ends the *listening*; it does not
   abandon the conversation, because by then the number is already in the buyer's hands and
   their verdict — *already exists*, *frozen*, *deleted* — is still to come. Reading it here is
   what keeps it filed against the number it is about instead of against the next one (§244).
3. The code is extracted and **held**, then the **seller client** sends it to the buyer.

   It is not forwarded at the instant it arrives. `otp_submit_delay_seconds` (**1 s** by default,
   changed from **Site Settings** without a restart, and overridable per step with
   `{"step": "read_otp", "delay_s": …}`) is the pause
   between *capturing* the code and *submitting* it, and it buys one thing worth having: a code
   that has not been submitted is an account that has not been handed over. An **emergency stop**
   landing inside that window therefore actually stops the hand-over — everywhere else in an
   offer a stop is honoured only *between* accounts, never mid-settlement (**OPERATIONS §3**), so
   this is the one point inside an offer where stopping is still free. An **ordinary stop** does
   not reach in here (**D130**, 2026-11-18): the number has gone, so the account it was shown
   finishes — the code, the receipt, the sign-out — and the run stops before the next number.
   It used to hold the code back as well, and the buyer, shown a number it never got, answered
   *already exists* the next time (B6).

   The pause is small on purpose: Telegram's codes expire in minutes and the buyer is waiting.
   It has a **floor of 0.5 s** (`MIN_OTP_HOLD_SECONDS`) that the setting cannot go under: a
   zero-second stop-window is no window at all, and a bot handed six digits in the same instant
   it asked for them is not behaving like the person these buyers believe they are dealing
   with. Only a dialogue step naming its own `delay_s` bypasses the floor, because that is
   buyer data. One code, one submission — the interpreter is
   per offer and refuses to send a second time, so a code read for one account can never be sent
   for another and a retried step cannot double-submit.
4. If the buyer then asks for the cloud password: send it only if one is stored; otherwise
   verdict `needs_2fa`, nothing sent, account → `locked_2fa` (**R2**).
5. Attempts are bounded (default 3 × 40s). Exhausted → `unknown`, account stays `sellable`,
   retryable later.

Every message in both directions is appended to the transcript as it happens, so a crash
never loses the evidence behind a verdict — and the transcript is now *written* as it grows
rather than only at the end, so a run can be read while it is still talking.

**The live position (D44).** The dialogue publishes where it is onto `offers.stage` as it walks
the script, in the buyer's own order:

```
preflight → opening → awaiting_prompt → submitting_number → awaiting_otp_request
          → otp_requested → reading_code → code_sent → awaiting_receipt
          → account_received → buyer_processing → classifying → [signing_out] → done
```

`awaiting_otp_request → otp_requested` is the step §77 was lost on: submitting a number does not
make Telegram send a code, **the buyer starting its sign-in does**, so "Account received" is a
later answer and never the reply to the number. `awaiting_receipt` lasts until a receipt
naming this number, the buyer's own refusal, or the step's own timeout (120 s for TG GET,
180 s for TG-LioN) — not until the first five-second slice, which is how long it lasted
until 2026-11-18 — and the stage never goes back from `code_sent` to `otp_requested`. The stages are read from the dialogue's own steps
and from `parse_event` — the same reader the classifier and reconciliation use — so the console
cannot drift from what the run understood. The login code is never among them: it is recorded as
`«login code»` at the moment it is sent.

**Events:** `offer.state` on each transition, `offer.stage` as the conversation moves.
`GET /sell/runs/{id}/live` serves both, plus each offer's separate dimensions and its timeline;
the console polls it and shows one row per account with its stage and status, the account it is
on, and that account's timeline. `GET /sell/runs/live` answers the same question across *every*
run at once, without the transcripts, for the board. `run.finished` carries totals, earned cents, per-country
breakdown, and every state change.

**When the run signs out — the operator's choice (2026-10-19).** A switch in the selling modal,
*Sign out at the end of the batch*, recorded on the run as `params.sign_out_at_end`:

```
off (default)   offer → receipt → sign out → confirm button → next account          (D29)
on              offer → receipt → HELD ┐
                offer → duplicate      │  stays signed in
                offer → receipt → HELD ┤
                       last account done ┴→ sign out each one still owed → confirm buttons
```

On, nothing is signed out while the batch is still being offered; a received account is
*held*, out of every other run, and says so on its transcript. After the last account, each
held one is asked again (`check_sign_out_eligibility` — a refusal or duplicate read back
mid-batch is left signed in) and goes through the same `settle` as the inline path, inside its
own safety window, with the buyer's confirm button pressed after it. An **emergency stop** halts
the pass between accounts and leaves the rest held with *"sign it out by hand"* on the row; an
ordinary stop still signs out what the buyer already has. The hand is the row's **Sign out** on
Inventory (the Held tab): such a row names the offer the buyer sent its receipt for
(`owed_sign_out_offer_id`), and *Sign out* resumes it through the same door a sold row's does,
behind the same confirmation (2026-11-18, F1; **D131**). The stop's dialog and toast say so, on
the console and on the board alike: received accounts stay held and signed in. The trade is D29's: TG-LioN, TG GET
and BOT - STAR verify and pay only once our session is gone, so a held account waits for its
money until the batch ends, and a buyer that checks quickly may refuse one as not logged out.

**The confirm button is this number's own** (2026-11-18). BOT - STAR states its price only on
the button under its receipt (`You will get 0.32$`), so the transcript keeps each line's
buttons and the receipt is priced off them; and the button pressed after the sign-out is the
one under the newest message that names this number — never another number's still on
screen. With none, nothing is pressed and the row says to press it by hand.

---

### 4.4 The mini-app offer (NewOne Receiver)

A mini-app buyer has no chat to script, so the run dispatches on `buyer.transport` and drives
the buyer's own HTTP backend instead of the dialogue interpreter — the same pre-flight, offer
row, possession and settlement, a different middle (`services/miniapp_selling.py`):

```
membership → permissions.add_account → POST /telegram/send-code {phone, submit_type: "login"}
    not a member, or no permission to add accounts → nothing is sent; the offer is aborted
                              (B6 does not count it) and the run stops on this first number —
                              the buyer said it of the seller, not the number (D70)
    the buyer's backend asks Telegram for a login code
    → read it from the account's own service chat (the same two calls the dialogue uses)
    → POST /telegram/{session_uuid}/sign-in {phone_code}
         empty `awaiting`  →  the buyer's app says "Your account has been added"
                              → SOLD, quoted price from the send-code reply, settlement's
                                door opens (archive + sign out) exactly as for a chat buyer
         session_password_needed → NEEDS_2FA (the password is never improvised, R2)
         product_rejected after the code → REJECTED, filed deleted — the buyer holds the
                              account and deletes what it rejects
         product_rejected at send-code → REJECTED, the number STAYS OURS — the buyer never
                              signed in as it and holds nothing (2026-11-09; until then it
                              was filed deleted too, 17 numbers in one run)
         phone_number_banned → REJECTED, filed banned — Telegram's word, whenever it comes
         idempotency_key_reused → DUPLICATE (never signed out — B8)
         phone_code_invalid/expired → resend-code, read again, bounded attempts — never the
                              code it refused, and after the resend only a code newer than
                              it (2026-11-18; the refused one used to be read and sent
                              again, the newest in the chat until the fresh one landed)
         submit_throttled, account_action_not_allowed → FAILED for the number that met it,
                              and the run stops there; the buyer said it of the seller (D70).
                              Until 2026-11-11 the run went on, and every number in the
                              selection was submitted into the same answer
```

A dry run opens the app and checks the door, then stops **before** `send-code` — the number
is the hand-over here, so it is the thing a rehearsal never sends.

**One sign-in to the buyer's app per run** (2026-11-09, `MiniAppSessionCache`). Each account
used to mint an `initData` blob through Telegram, authenticate, and read the membership and
the permission to add accounts — four round trips before the number went over, every one of
them answering the same thing for the same seller. The run opens one session on its first
account and keeps it, signing in again only when the token is about to expire (`expires_in`,
300 s observed, less a margin) or the buyer refuses it mid-run (`invalid_access_token`: the
call is made once more under a fresh token — nothing reached the buyer under the dead one);
the membership and the permissions are read once per session; the run closes it at the end.
And every line of the exchange is published to the offer's transcript as it is written, so the
console shows the sale while it happens.

**Two stops this transport needs and the chat path does not** (§274):

* **The prefix rule.** The buyer publishes `require_phone_prefix` per country and it is *not
  always the dial code* — Kazakhstan sits under `+7` and takes only `+77`, and four countries
  differ (BM, DO, KZ, VG). It is stored on the price row and the pre-flight refuses a number
  that misses it, for free, before anything is sent. A refusal here is not a free *no*: the
  buyer deletes the account (**D92**).
* **The sign-out is owed from the sign-in.** A completed `sign-in` means the buyer holds a
  Telegram session for the account, so the row is parked **held — awaiting sign-out** until
  settlement signs out, whether or not the buyer's `requires_sign_out` column says so
  (**D91**). Without that, a settlement that fails after the hand-over would put the number
  back into sellable stock with the buyer signed into it.

### 4.5 A program asks for a live run, and a person answers (D108, D109)

A key does not pass the gate of §4.2. Whatever it holds, the preview gives it no
`confirm_token`, and `POST /sell/runs` for a live run answers `409 approval.required` — before
any token is read, so a token a person was given is not spent by a program trying it
(**D108**). A key still previews, still rehearses, and still records a sale made by hand.

```
program, with a key that holds sell.run
        ▼  POST /approvals/live-run {buyer, phones, note: why now}
   the numbers that can be offered right now, and their fingerprint, are written down;
   nothing is queued. The same ask sent again is the same ask; at most twenty wait at once
        ▼  the bell: "A program is waiting for your answer" → Settings → API keys
person, signed in → Approve… — the buyer's name typed, as at the Sell dialog
        ▼  services/run_queue.py: the steps POST /sell/runs walks (live runs on for the
           buyer, nothing queued that overlaps), then the run, bound to the fingerprint
           and carrying the numbers asked for. Stock that changed since the ask (the
           stable tier — sold, held, set aside, offered): nothing starts, and the request
           says so [B15]; a number that only went stale is the run's to skip at its turn
   or → Refuse, with a reason the program can read
   or → nobody answers: thirty minutes after the ask, it has lapsed
program → GET /approvals/{id}: pending · approved · refused · expired ·
          failed (approved, and could not start)
```

An approved run is a run like any other from there on: §4.3.

## 4b. Workflow B2 — sell one account by hand

**Every completed sale in this system's history went through this path**, not through Workflow B.
It deserves the same treatment.

```
  open the drawer on a row
        │  POST /accounts/{phone}/manual-sale/start   ← idempotent
        ▼
  RESERVED  · Offer(source=manual, verdict=NULL), account → offered      (D45)
        │    no run's pre-flight and no second tab can take the number
        │    and, when another device is signed in, one `end_other_sessions`
        │    task is queued with the reservation (D57): the drawer reads back
        │    "signed N other devices out" before step 1 is reached, or the
        │    date from which Telegram will allow it
        │
        │  step 1 — copy the number, paste it into the buyer's bot
        │  POST …/manual-sale/handed-over  ← the copy IS the hand-over
        ▼
  WATCHING · one task reads that buyer's chat every 8s, for 45 minutes
        │    from the hand-over. Before §149 it started when the drawer
        │    *opened* — polling a chat the buyer had been sent nothing in,
        │    and counting the deadline from the wrong end
        │
  the buyer starts a sign-in, and asks us for the code
        │  detected: a stored message classified `code_requested`, from
        │  the bot, naming THIS number, at THIS buyer, after the hand-over
        │  → stage = otp_requested, with the message id in the audit line
        │
        │  step 2 — "Read the code now"  (or the manual fallback, for a
        │  sale made from an account this app does not hold)
        │  POST …/login-code
        ▼
  the reader dials the account through its own exit, and the code is
  held in memory for five minutes — never in the database              (§86)
        │  POST …/login-code/reveal   ← once, audited by digit count
        ▼
  step 3 — record what the buyer said
        │  POST …/manual-sale {offer_id}   ← the reservation IS the key
        ▼
  SOLD · the reservation becomes the sale — one hand-sale, one offer
        │
        └─ sign_out? ─ yes → settlement's one-way door (§6): confirm token,
                              archive, the single log_out call site
                       no  → settled here

  or, at any point before Record:
      Close            → before a login code was read: the account goes back
                         to exactly what it was
                       → after one: HELD, the offer left for a person, and a
                         toast that says why — the buyer may be signed in (D98)
      a fate           → Frozen · Banned · Dead · Deleted, reversible   (D42)
                       → Waiting · Duplicate · Set aside, after a login code
                         was read: the offer is left for a person, who is
                         asked before the number is on sale again      (D98)
      neither (tab shut) → release_abandoned_sales closes it within the hour,
                         by the same rule as Close
      a restart        → nothing: the reservation is still there, and the
                         drawer opens on it again

  A held number a buyer may have is sold by hand to that buyer only. For any
  other, the door, the preview and Record say who has it (S5).
```

**Four rules this flow enforces that the batch flow gets for free.**

1. **The account is spoken for while the drawer is open.** That is what `offered` has always
   meant, so no new state was invented and no filter had to learn one. The cost is honest:
   inventory counts move on a sale that may not happen.
2. **Starting twice is one sale.** A reload, a double click and a second tab resume the same
   reservation; recording twice replays the first answer rather than booking the number again.
3. **The buyer's turn comes first.** Telegram sends a code only once the buyer starts the
   sign-in, so the button says so and reading early spends a rate-limited attempt for nothing
   (**D44**, §77).
4. **Cancel never overrides a fate.** The drawer can end with *frozen* and then close; restoring
   `sellable` on top of that would undo what the operator just recorded.

**What still has to be true before step 1**, and is shown above it: the seven readiness checks —
credentials → exit → **signs in** → **other devices** → 2FA → country → buyer. The fourth is the
one that decides whether the buyer will ever pay (**D46**), and since **D57** it is *done* rather
than reported: the reservation signs the other devices out, and the check only stays red while
Telegram would refuse that (the day after our session was created has not come). None of them
blocks the sale: a sale agreed out of band is still worth recording, and recording never dials.
The fifth — a cloud password we do not hold — has its own way out since **D59**: *Reset the
cloud password* in the account drawer asks Telegram, the account waits seven days under
*Waiting · twofa_reset*, and the sweep finishes it. (The finishing ask was refused as a
duplicate of the wait it ends, from `cedfe75` until 2026-11-12, so the account waited past its
date for ever — review I1, now fixed: the sweep tells a running timer from a due one.)

## 4c. Workflow B3 — prepare an account, or a selection of them

*Goal: the three things done to a number **before** it is handed to anybody, none of which is a
sale and none of which may touch the credential (**D68**).*

Reachable from three places: the account drawer's **Actions** tab, the row's `…` menu, and — since
**D71** — the selection bar's `⋯`, over every number the operator ticked.

**Over a selection they go through one door**, `POST /accounts/bulk` with `set_exit` ·
`end_sessions` · `scrub`, and that door is a **loop over the same services the single-account
routes call** rather than a second implementation: the same guards, the same audit line, the same
queued task per account. What the batch adds is what to do when one number refuses — it refuses
that one, by name, under `skipped`, and keeps going. Two things are decided before the loop
starts: a `set_exit` line is parsed once, so a malformed line is one `422` that writes nothing
rather than the same skip repeated per account; and `end_sessions` is checked against `sell.run`,
which its per-account route carries, because a batch must never be the cheaper way past a
permission.

**There is no bulk sign-out.** Here a sign-out *is* the sale (§6), so the selection bar's *Sign
out* opens the batch hand-sale on stock that has not sold, and its one destructive form is
finishing sales whose sign-out never completed — `POST /offers/{id}/settle` per offer, the resume
that already existed, idempotent, through the same token, archive and safety window.

**Change proxy has three sources since 2026-10-20.** *A saved proxy* and *Type a line* point
the account — or every ticked one — at **one** exit. *From a proxy account* gives each account
its **own**, composed from a connected provider (NodeMaven, Kookeey): the account's own country
and a fresh sticky session, probed through to Telegram before it is used, then verified through.
It is queued — `provider_exit`, one `provider_exit_and_verify` task per account, because each
one dials — and an account no fresh exit answers for keeps the exit it had. With two proxy
accounts connected the operator chooses; the dialog first shows what each would do to the
selection (`POST /accounts/exits:providers`). `services/provider_exits.py`.

```
  Change proxy… → From a proxy account     POST /accounts/bulk {provider_exit, provider}
        │  per account: compose 4 sessions in its own country → probe them →
        │  the first that answers becomes its exit (provider template stored,
        │  resolved per dial) → verify_account through it
        ▼  none answered: the exit stays, the row says why (stale credentials /
           the country's pool did not answer)

  Change proxy…                            POST /accounts/{phone}/exit {line, kind}
        │  host:port · host:port:user:pass — the shape a provider publishes
        │  parsed in the request (a bad line is 422 and writes nothing)
        │  stored as a NEW exit configuration where the credential differs, so
        │  accounts still on the old one are untouched
        ▼  verify_account queued — a proved sign-in is the only proof (B3)
  the row's Ready column answers within a minute, either way

  Clear it                                 DELETE /accounts/{phone}/exit
        └─ its own button and its own confirmation: an empty box is not a clear.
           Nothing is verified afterwards, and nothing dials the account until
           it has another exit

  An account with no exit                  (D99, review T2)
        └─ nothing dials it: build_credential refuses (`account.no_exit`), and
           both gateways refuse an empty proxy. A verify answers `no_exit`
           without dialling; the doors refuse in words; the sweeps leave it
           out. Fresh exit, Change proxy and a proxy account are its way out,
           alive or not — it has no exit to keep

  Sign out other devices                   POST /accounts/{phone}/sessions/end
        └─ D57, unchanged: from the account's own connection, before a hand-over
           and never after one, and Telegram refuses it for a day after signup.
           Nobody has to remember that date: the hourly `possession_sweep` does
           it the moment the day is up and the row goes ready on its own (not a number
           a buyer has: that one stays where it is, D140), so this
           button — and its bulk form — are ways of asking *sooner*.
           *Never after* is enforced since 2026-11-11 (review S3): a number a
           buyer has — `offered` by a run, `offered` by hand once a login code
           has been read for it, or `held` with any offer of it still open —
           is refused here in words, skipped by the sweep, and left alone by a
           task that reaches it late. Until a code is read, a hand-sale's own
           step still runs, whether or not the buyer has asked.
           *Clear all data* refuses it too: its step 8 is this same call

  Clear all data                           POST /accounts/{phone}/scrub   → 202
        │  typed confirmation: CLEAR
        ▼  worker: scrub_account — lease (B23), dial through its own exit
   1. photos deleted                 5. drafts cleared
   2. bio + last name cleared        6. every chat's history deleted; groups and
   3. username released                 channels left (never `revoke` — that would
   4. contacts + contacts.resetSaved     delete the other party's copy too)
                                     7. block list cleared
                                     8. other devices — LAST, and a refusal here
                                        (Telegram's one-day rule) is not a failure
        ▼
   still authorised?  ── no ──►  logged as an error. Nothing in the path calls
        │                        log_out; this cannot happen by design, which is
        │                        exactly why it is asked rather than assumed
        ▼ yes
   the ROW is emptied with the account — username, last name, photo, chat counts,
   other devices, `scrubbed_at` — in the same transaction that records the pass,
   so no screen keeps describing a profile Telegram has deleted
```

**What it keeps, and why.** The **first name** (Telegram refuses an empty one, and renaming the
operator's stock is not what *clear all data* says) and **2FA** (removing a cloud password needs
the password — **R2**, with **D59** as the way out).

**What it refuses.** A `sold` account, which is not ours; and an `offered` one, which is
mid-conversation with a buyer — wiping its chats while a run reads its login code is two clients
on one session at best and a lost sale at worst (**B23**).

**What ends it early.** A step Telegram *refuses* is that step's failure and the pass goes on.
A call that is **not answered** within `verify_timeout_s` is the connection, not the step: the
pass stops there, the task fails and is tried again, and nothing is written on the row as
cleared (**D104**). The same deadline stands on every other call made on a stock account's
connection — the sign-out a sale is owed, the sign-out of other devices, the cloud-password
reset, a chat scan, the login-code read — and each task kind has a ceiling over it, so an exit
that dies after it connected costs minutes and a retry, not a slot until the next restart.

**Each step reports for itself.** Eight unrelated calls across several Telethon layers: one being
unavailable in this build, or refused for this account, must not abandon the other eleven. The
task result names every step, what it did, and what it could not — and a column is only cleared
when the step that clears it at Telegram actually ran.

### 4d. Clear all data, and what follows it (§237)

```
tick N rows → Clear all data → the word typed → one scrub_account task per number
   row: Status reads "clear queued", then "clearing…"           (interactive lane, 2 wide)
        │
        ▼  the pass: photos · bio and last name · username · contacts · drafts · chats · block list
   row: Note gains "Cleared: …; re-reading the chats" · profile columns emptied · scrubbed_at
        │
        ▼  verify_account {scan_conversations} — one per cleared number, idempotent to the minute
   fresh snapshot (photo, chat counts) · conversation scan over what is left (alive only)
```

Nothing here signs anything out (**B37**); the re-read is the proof the operator asked for
after clearing fifty numbers, and it is Telegram's own answer rather than the app's assumption.

**What the pass does with Telegram's refusals (§258).** A step refused with *a method that is
not available for frozen accounts* files the account `frozen`, as the reset and the sign-out do
(§224), and skips the re-read. Every step refused with *the key is not registered*, the account no
longer signed in, is a session somebody else ended: verification is queued and no clear is written.
A clear reached after its account sold, went to a buyer or was filed frozen finishes `skipped`.

**Clearing new stock without being asked — a switch, off (§261, D89).** *Site Settings → Selling →
Clear an account as it joins Active.* On, the ten-minute `clear_sweep` queues this same pass
(through the button's own door, as `system`) for every sellable, alive account this app has never
cleared — at most twenty a pass — and **nothing goes to a buyer before its clear has run**: a run's
pre-flight stops at such an account for free, and the *Ready* column reads *clearing first*. A
number back from *2FA Waiting* was cleared on Telegram's *ok* already (§229); one cleared by hand
has its date. Off by default and never a default: a clear deletes chats at Telegram.

## 5. Pre-flight

Cheap, local, and the direct answer to **R2** and **R3**: *an offer is expensive, a pre-flight
is free.*

**One check, two readers** (**D143**, 2026-11-18). The Sell preview asks every row below of the
whole selection (`selling.eligible`) and the run asks it again of each number as its turn comes
(`selling.preflight`) — both through `selling.stop_for`. So the dialog's count, its *Worth* and
the confirmation cover only numbers the run will offer, every other number is named with the
reason in the same words, and a stop at the run's own pre-flight is left for what changed in
between (a sale booked, a verification gone stale). Only the lease is the run's alone.

**Two tiers** (**D143**, amended 2026-11-18, the review of the merge). The **stable** tier is
what the number is and what this buyer has had of it — in inventory, in stock (not sold, held,
set aside, in another sale or locked for 2FA), not paid for by this buyer, not already offered
to it (`selling.STABLE_KINDS`). A queued live run carries the numbers a person confirmed and
holds them to this tier when it starts: one that fails it refuses the run (**B15**). Everything
else in the table is the **pre-flight** tier — it comes and goes by itself — and is each
number's turn to skip, never the whole run's to refuse.

| Check | Failure verdict | Why |
|-------|-----------------|-----|
| Account lease acquired | `skipped` | Two clients on one SQLite session corrupt it (**B23**) |
| `whoami()` succeeds | `dead` → quarantine | Do not spend a buyer's attention on a dead credential |
| Not stale beyond N days | re-verify first | A week-old proof is not proof (**B5**) |
| Buyer's 2FA policy satisfied | `needs_2fa` | The exact failure recorded twice in the TG-Lion ledger |
| Proxy dials and reaches a DC | `proxy_unreachable` → breaker | Prevents converting stock into `unknown` during an outage (**R5**) |
| Not sold to **another** buyer that has not refused it (**D140**) | `skipped_already_tried` (skip kind `sold_before`) | A number already sold is not offered again: the reason names the buyer and the date. Not lifted by *Offer again*. The buyer the sale is with may still complete it (the re-open below); a person who learns the buyer gave it back marks that sale refused, and this check no longer holds the number back — the account itself stays where it is (a sold number stays sold; one set aside is released by hand) |
| Not already sold to this buyer and paid for | `skipped_already_tried` (skip kind `already_sold`) | One number, one sale, per buyer — `sales` holds one row per pair. **Not** lifted by *Offer again*: the re-offer skips **B6**'s offer check, so a paid sale is asked about in its own right, before a byte is sent (`services/ledger.py`) |
| Not already offered to this buyer | `skipped_already_tried` | **B6**, enforced in SQL — by the number, counting only an offer that reached the buyer (`selling.spent_on_the_buyer`); *Ready*, *Worth* and the Duplicate note ask the same rule since 2026-11-18 |
| Cleared, while clearing new stock is switched on | `failed` (aborted — not spent) | The switch promises the buyer a cleared account (§261) |
| Buyer has capacity for the country | excluded from candidates | **B27** |
| Price for that country is fresh | warn, or exclude | Selling blind to price is the old behaviour (**N9**) |

---

## 5b. Where a number goes when it did not sell

*Goal: a run that ends leaves no number in the pool that the buyer has just told us about
(**D73**).*

Read once more from the buyer's own reply at the end of every offer — not from the verdict,
which cannot tell these apart: a freeze, a deletion and a spam limit are all `rejected`, and
they are three different buckets. Markers decide what the run *does*; the message format decides
where the number belongs afterwards.

| The buyer said | Event | The number goes | Note on the row |
|---|---|---|---|
| `❄️ … is frozen by the company` · `❄️ Freeze … No Add` | `frozen` · `rejected` | **Frozen or banned** | ✓ |
| `🔴 Spam … No Add` · `rejected due to spam!` | `rejected` (spam) | **Frozen or banned** | ✓ |
| `🚧 … is rejected due to contact address restrictions!`, or any other reason after *rejected due to* (2026-11-18) | `rejected` | **Frozen or banned** | ✓ |
| `- ❌ Error, the sent number is banned` · `👎 Number is not working` (2026-11-18) | `rejected` | **Frozen or banned** | ✓ |
| `🔴 Reset … No Add` (TG-LioN, 2026-11-18) | `deleted` | **Dead or deleted** | ✓ |
| `✖️Password is incorrect` (2026-11-18) | `needs_2fa` | **2FA** | ✓ |
| `is not a phone number` · `Login timeout` · `Invalid number` · `Code is incorrect or expired` · `Number is incorrect` (2026-11-18) | `failed` | **stays sellable** | — |
| `🔴 Deleted … No Add` | `deleted` | **Dead or deleted** | ✓ |
| `-Send Password [two-step]` · `cancel two-step verification` | `secret_required` · `two_step_refused` | **2FA** | ✓ |
| `Number already exists` | `duplicate` | **Duplicate** at once; the note names who said it and which buyers have not seen it (§239, **D85**) | ✓ |
| `This country is full` | `country_full` | **stays sellable** | ✓ |
| `you have an active session you haven't logged out from` | `blocked` | **stays sellable** | ✓ |
| `The bot is under maintenance` | `unavailable` | **stays sellable** | ✓ |
| anything unread | — | **stays sellable** | — |

**Only the number's own faults leave the pool.** The last three are the buyer's business, ours
and nobody's respectively, and none of them will still be true in an hour — a number set aside
for one is stock removed from sale for a reason that has already passed.

**One refusal is one line.** The note is *appended*, so an operator's own note survives a run and
two buyers leave two lines; the buyer's sentence is quoted verbatim and flattened to one line,
because it is the evidence a marker would be written against.

**Nothing here signs anything out, and a dry run files nothing** — it never submits the number,
so there is no answer to file it on. **D62**'s refusal path runs first and this is skipped when
it has already set the account aside.

---

## 6. The one-way door

**Two things open it, and only two.**

```
(a) a SOLD verdict                       the money is confirmed
(b) an ACKNOWLEDGED HANDOVER             the buyer named this number back to us,
                                         AND the buyer is marked requires_sign_out   (D29)
```

(b) exists because (a) is unreachable for a buyer that will not credit while our session is
live — and both chat buyers are that buyer. Their receipts classify as `unknown`, so before
this an automated run signed out of nothing and neither buyer ever paid.

The evidence for (b) is the buyer's own message, parsed as a fact and matched on the phone —
never a marker, and never the last line alone, since TG GET acknowledges mid-script. Then:

```
receipt  ->  record the sale (the buyer's quoted price, PENDING) — and when the receipt
             is under the price listed at pre-flight (`offers.listed_price_cents`) by the
             price-drop threshold, a `receipt_below_list` alert in the bell (D141).
             Nothing is priced, refused or signed out differently for it
         ->  archive the pair, hash-verified
         ->  LOG OUT
         ->  next account            one at a time, never a batch left signed in
         ->  ...the credit arrives later and reconciliation finalises the sale,
            or a rejection arrives and the account is already gone. That is the
            price of being paid at all (D29).
```


The only irreversible sequence. Ordered, journaled, resumable — because `log_out()` deletes
the `.session` and no retry recovers it (**R1**).

```
verdict = sold, or (b)'s acknowledged hand-over ← the ONLY entry conditions (B7)
  — never a duplicate: "Number already exists" signs nothing out
    (settlement.check_sign_out_eligibility, `settlement.duplicate_rejection`)
  │
  1. ASSERT  account ∈ run.confirm_token set                      (B15)
             reply came from buyer.peer_id                        (B13)
             not dry_run, buyer supports automated settlement, and the
             door is open for THIS account — the window the run (or the
             hand-sale) defused right before this step                (D48)
     ──► any failure: verdict recorded, NOTHING signed out, run pauses
  │
  2. WRITE THE SALE FIRST  (one DB transaction)                   (B12, I5)
       sales: price_cents, source, raw line, deadline, phone+country snapshot
       offers: verdict, rules_version, matched_marker_id, state=settling
       audit: intent=sign_out
     ──► crash here: sale recorded, account still signed in — detected by
         reconciliation, re-runnable. Money is never lost to a crash.
  │
  3. ARCHIVE  copy session+sidecar → vault/accounts/<phone>/sold/
              fsync · sha256 both · manifest · fsync dir · re-read and verify (B21)
     ──► verification fails: roll back the copy, offer → needs_attention, run pauses
  │
  4. LOG OUT  (the single call site of AccountSession.log_out)
     ──► failure: delete the archive copy, leave the account signed in,
         offer → needs_attention. Two places never claim one number.
  │
  5. FINALISE (one DB transaction)
       accounts: availability=sold, liveness=dead, sold_offer_id
       offers: state=settled, signed_out=1, archive_manifest
       account_events + audit: signed_out with hashes
       enqueue purge_session at now + retention_days               (B22)
  │
  6. EMIT offer.classified + run progress
  │
  7. READ BACK  the buyer's chat — now, and for run_listen_seconds after the last account
       a receipt edited into "rejected due to spam!" → the sale is void, the offer
       reads refused, the account is set aside as frozen with the buyer's words on
       it. Nothing is ever signed out on a refusal, and a sign-out that had failed
       is closed rather than retried (D62)
       a refusal written before the offer the sale now stands on began is about an
       earlier hand-over (the pair's row was re-opened since): it voids nothing and
       sets nothing aside. A credit read after a refusal clears it (2026-11-18)
```

**Why the sale is written before the destruction.** The alternative leaves a destroyed account
with no record of the money — unrecoverable. This ordering leaves at worst a recorded sale
with a live account — visible, detectable, fixable. Order the steps so a crash costs the cheap
half.

**NewOne Receiver does not enter this flow in v1.** Its sales are completed by the operator in
the mini app and recorded afterwards; no automated sign-out (**D20**).

---

## 7. Workflow C — country full and retarget

```
reply matches a country_full marker
  │ that account's verdict is country_full; the run goes ON — the remaining
  │ accounts of that country stop at pre-flight, every other country is offered
  │ country_capacity(buyer, country): last_full_at=now, reopen_after_at=now+24h
  ▼
UI: "TH is full for TG GET. 18 accounts were not offered."
    → the matrix re-renders for the remainder, that cell greyed
    → "Continue with <next best-paying buyer>" creates a child run
      (parent_run_id, retry_tried=true)                              (B11)
```

Nothing needs a special code path — it is a normal run over the remaining set. The only new
thing is that the capacity fact **outlives the run**, which the predecessor discarded every
time.

All three chat buyers' words for it are `country_full` markers: TG-LioN's *this country is
full*, and BOT - STAR's and TG GET's *capacity for this country is full*. TG GET's shipped as
`failed` until 2026-11-18, so nothing was written and the rest of the country went into the
same answer, one spent offer each (migration `d4e7a1c90b35` moves the seeded row).

---

## 8. Workflow D — real-time prices

The operator's requirement: *sell at the highest price.* Three intake paths, one normalised
result.

```
(a) PRICE CHANNELS — read every 60s, near-real-time
    the sync_price_channels job → sync_all(channels_only=True) each minute
    new posts in a pinned price channel  ──► parser (pure, per format)
    the window is parsed as ONE list: both real channels post a single
    country per message, and replaying them separately walks each country
    through its own price history                                  (D26)
    INCREMENTAL after the first full read: each minute reads only posts
    newer than the channel's last parsed one (180s overlap, 120-msg page),
    not the 7-day/500-msg window — so a per-minute cadence stays cheap
(b) BUYER BOTS — asked HOURLY, and before every run
    the sync_prices_all job
    bot_chat: send /list or /cap to the pinned peer, read the reply.
              TG-Lion's /list answers with a Sell|Buy menu, and Sell is a
              DEEP LINK, so pressing it means sending /start <payload>
    mini_app: read the price list the app itself shows
(c) MANUAL — operator types a price; flagged, never expires

    (a) runs BEFORE (b) for each buyer, so the buyer's own complete list
    has the last word over an announcement from six weeks ago       (D26)
    all reads go through the operator's durable connected account,
    never the fragile stock
                         │
                         ▼
         normalise → (buyer, country_iso, dial_code, price_cents, qty, source,
                      raw_line, observed_at)
                         │
        ┌────────────────┴─────────────────┐
   parse OK                            parse FAILS
        ▼                                   ▼
 upsert buyer_country_prices     old price KEPT, flagged stale,
 append buyer_price_history      raw text → review queue          (B29, I10)
        ▼
 alerts: price dropped > 30% · country disappeared · our confirmed
         sale price differs from the advertised one beyond tolerance
        ▼
 matrix + routing recompute; expected revenue shown before any run
        ▼
 the browser hears about it (D58): every history row is a candidate
 `price.updated` on GET /events, sent only when the price differs from the
 last one the stream saw for that buyer × country; the Prices page refetches
 within seconds instead of on its thirty-second timer. The same table feeds
 the Trend column, the ▲ / ▼ marks, and the Sales page's country chart.
```

Four formats are parsed today, each a pure function with fixture tests:

```
[🇺🇿]+998–UZ: 0.40$          → uz  +998  40     (TG-Lion /list → Sell)
[🇵🇷]+1787–PR: 0.45$         → pr  +1    45     (TG-Lion — a NANP area code)
🇽🇰XK +383 → $1               → xk  +383  100    (TG GET /cap)
+7 | 🇷🇺 | Russia | 1.4$      → ru  +7    140    (TG-Lion channel — amount last)
+964 | Iraq | 2.00$ | 🇮🇶     → iq  +964  200    (NewOne channel — flag last)
```

The two pipe shapes are the same format with the columns swapped, so the dial code and the
amount are **found** among the fields rather than counted to from either end.

The country must agree between dial code and ISO letters, or the line is rejected rather than
guessed — with one licence: a NANP territory printed with its area code attached agrees,
because the country's own code is still the prefix. A flag takes its brackets with it, and a
`+0` "country" (🇦🇶, 🇪🇺, 🇺🇳 — TG GET prices thirteen of them) is skipped in silence, because
no phone number can carry one and flagging them buries the lines that are genuinely unreadable.

**A price command answered with no price in it is an error, not a silence.** That single gap is
how TG-Lion read *never* for a day while TG GET filled the column beside it: `/start` returns an
account menu with no `$` anywhere, so nothing parsed and nothing looked enough like a price to
complain about.

---

## 9. Workflow E — teach the classifier

Turns *"edit `config.json` and hope"* into a reviewed change with a test.

```
Review queue: offers with verdict=unknown, unreviewed
  │ the operator reads the raw reply
  ▼
Marker editor → POST /buyers/{key}/markers:test
  the server replays the pattern against this transcript, every stored transcript
  for that buyer, and the imported legacy corpus (103 historical replies)
  ▼
DANGER REPORT — always, before saving:
  "3 transcripts previously 'unknown' would now be 'sold' → those accounts
   would have been signed out."
  ▼
Save → new marker row (the old one retired, never edited); rules_version changes;
       buyer.live_runs_enabled resets to 0 until a dry run is reviewed     (C1, N4)
```

A marker edit changes the thing that decides whether credentials are destroyed. It gets a diff
and a dry run, exactly like code.

---

## 10. Workflow F — connect and manage a seller account

Several may be connected (**B28**); each run names the one it speaks through. **Profile** — not
Settings — is where this lives, because a connected account is the app's one precondition, not a
piece of machinery (**UI-UX §4.8**).

```
Profile → "Connect an account" → phone → code → (cloud password) → connected
  POST /sellers/login/start    → the gateway opens a LoginSession, sends the code, returns a login_id
  Telegram sends the code to the OPERATOR'S PHONE — the backend never reads it
  POST /sellers/login/code {login_id, code}
       └─ password_needed? → POST /sellers/login/password
  → authorized=1, active=1; the session is stored OUTSIDE the account vault
  on connect a first-sync chain is queued (FIRST_SYNC_KINDS): seller_sync →
    seller_conversation_scan (which also attaches the price channels the account
    already follows, by pinned id — D38) → seller_history_sync (ninety days of the
    buyers' bot conversations and channel posts, on record — D39) → sync_prices_all →
    sync_buyer_books — books LAST, so the scan's observed routes exist before the
    books are asked along them
```

The login id is short-lived and in memory; codes are never logged (**I7**). The whole path goes
through the **gateway port** now — `SellerSession.whoami/snapshot/dialogs` and a `LoginSession`
that carries the sign-in across the two requests — so `TGSELL_TELEGRAM_FAKE` drives it like every
other Telegram path (**ARCHITECTURE §5**). A seller account is never inventory: no import,
verification, offer or sign-out can reach it — which is why its session lives in a different
directory.

**A connected account is then kept honest and managed:**

```
at each read   whichever pass asks the account who it is (prices: every minute) files a signed-
               out one: authorized=0, a reconnect reason, a warning in the bell
every 5 min    (switched off, D175)
               seller_health sweep: a cheap whoami ONLY per authorised account, never stock (a
               snapshot enumerates up to 500 dialogs — doing THAT every few minutes earns a flood
               wait, §49 E — so the routine sweep is whoami only) · a DEAD session flips
               authorized=0 with a reconnect reason (never a sign-out) · UNREACHABLE never
               demotes · a flood wait sets cooldown_until
on demand      POST /sellers/{phone}/sync         one full check now (whoami + a fresh snapshot
                                                  of the face and chat counts)
first check    the face and counts are also taken once automatically, the first time an
               account is swept (dialogs_at is null), then never on the routine cadence
               POST /sellers/{phone}/conversation-scan   classify its chats (metadata only)
               PATCH /sellers/{phone}             rename · set role (prices/offers/both) · pause
every 6 h      sync_buyer_history: top up each connected account's buyer record — only what
               is new since; the ninety-day read happens once, on connect (D39)
on demand      POST /sellers/{phone}/history-sync    read it now
every pass     one sync_runs row — health, price pull or scan — so the card reads
               "Synced 2 min ago · next in 13 min · Healthy" and the detail page shows the
               full history behind a Retry
```

Roles make a second account matter: `price_sync.sellers_for(PRICES)` and `selling`'s
`sellers_for(OFFERS)` return an ordered, cooldown-aware list, so a second connected account is
failover and load-spreading rather than decoration. A price pass that falls back to the second
account — the first is busy selling, or unreachable — asks only the buyers that account has an
observed route to (its own scanned chats hold the buyer's bot), as the books pass always has; the
rest are asked through the first account on the next pass, and a mini-app answering
`referral_required` there is a buyer not asked, not a failure (**D177**). Disconnecting forgets the account locally
and never signs it out — that word is reserved for inventory settlement (**§6**). Deleting
(`DELETE /sellers/{phone}`) removes it with everything recorded through it — scans,
conversations, the buyer record, books, sync runs, queued tasks — and quarantines the session
file; sales stay, and Telegram is still never signed out. The Conversations tab exports the
latest scan whole as `.xlsx` · `.csv` · `.json`, metadata only; the drawer downloads one chat's
last 90 days (or a year) as `.txt` · `.json` — read live, paged a hundred at a time on the
server, streamed with `no-store`, stored nowhere.

---

## 10b. Workflow F2 — sign in as a person, and manage the people

*2026-09-05, **D55**: a person signs in as themselves. 2026-11-12, **D115**: that person is a
Saba MoBeLa team account, checked by the Saba Center gateway; there is no sign-up or claim of this app's
own.*

```
First run          the same sign-in as every other (below). The first person the gateway
                     signs in on a new PC: their row made as **owner**, the vault made, and its
                     recovery key in that answer only — the gate holds it on screen until it is
                     saved (D112) · then *Choose your screen-lock PIN* (D113) · then *Set up*
                     until a Telegram account and the proxy account are connected (D114)
Every sign-in      POST /auth/login {identifier = email, password, code}
                     lockout check (name, the person's own locked_until)   → 429 `locked` row
                     the gateway: POST /api/v1/center/desktop/sign-in {project: tg_sell, email,
                       password, code, device}  — the password, the code (once), the switch
                       wrong password → 401 `bad_password` row · wrong code → 401 `bad_code` row
                       suspended / no authenticator / not switched on → 403, its words
                     the person's row: found by the address, or made — the first ever is the
                       owner, later ones members; the password hash synced to what it accepted
                     active here?                                          → 401 `inactive` row
                     vault: opened by their copy of its key — or, on a server with
                       TGSELL_SERVER_OPENS_VAULT on, by the server's own copy for them, and
                       their copy made then (D129). Shut and the copy cannot open it
                       (a password changed on Saba MoBeLa) → vault_required + pending id. **No
                       row: nothing has failed.** POST /auth/vault {the recovery key, or the
                       previous password} opens it once, and the copy is made again. The
                       step names who else can open it (`vault_openers`): somebody whose
                       own sign-in does, after which signing in again finds it open
                     the gateway's refresh token sealed on the row, its access token in memory
                     → `success` row · counters · auth.login audit {via: saba_center} · cookie
From the website   on a server only (**D128**). The gate's first button, *Continue with your
                     Saba MoBeLa account* — and a signed-out tab's first arrival, by itself,
                     once: GET /auth/handoff/start → state + verifier kept here, the state in
                     a cookie → 303 the gateway's authorize (the website: its session and the
                     switch) → GET /auth/handoff/callback {state, code}
                     address stopped (D125)                           → /?signin=wait
                     state not this browser's, used or run out       → /?signin=expired
                     the website's access_denied / temporarily_unavailable → denied / busy
                     one exchange, never two: POST …/center/handoff/exchange {code, verifier}
                       refused → expired / suspended / denied / busy · no answer → unreachable
                     no vault yet → new_installation (the form makes it) · switched off here
                       → switched_off · the vault shut → vault_shut (the form opens it) —
                       unless TGSELL_SERVER_OPENS_VAULT: the server's own copy opens it for
                       this person, audited `vault.unlocked` by server *for* them (D129)
                     the person: found by address, or made — first linked is the owner —
                       with **no password known**: the PIN step says *sign in here once*
                     → tokens kept · auth.login {via: handoff} · the form's cookie · 303 /
A new recovery     My account → Security → Vault key, an owner's (**D127**): the password
key                  again → POST /auth/vault/recovery-key → the vault's key wrapped under a
                     new recovery key in place of the old one, shown once. Nothing else
                     moves: every password still opens the vault, and a backup made before
                     still opens with the key it was made under
A recovery key     the first sign-in's key and every new one are unsaved on the server
nobody said          (`vault.recovery_key_unsaved`, the moment, never the key) until an owner
was saved            says so: POST /auth/vault/recovery-key/saved (*Continue*, *I have saved
                     it*). A window that closed first → the next sign-in, or reload, asks an
                     owner before the PIN: a new key (the password) or *I saved that one* (D244)
Without the        the gateway gives no answer at all (no network, a timeout, a 5xx):
gateway              signed in here through it before, and within 7 days of its last answer
                     for this person? → the password it last accepted, no code → a session
                     marked `signed_in_offline` until `offline_until`, said in amber in the status strip (D119)
                     never through it here, or longer ago → 503 auth.center_unreachable
Local mode         `start.bat` only, and only while the gateway gives no answer as the app
(D261)               starts (one GET /center/jwks): the app plays the gateway's part itself
                     nobody on this PC yet → the email and password sent make its owner, the
                     vault and its recovery key, as a first run does · somebody already → the
                     password this PC last knew, and no code · a stranger → what a wrong
                     password gets · by itself only where the gateway never vouched for anybody
                     here, `start.bat local` anywhere · never the installed app or a server ·
                     the session says `local_mode`; `center_contact_at` is not moved
Every request      ActorContext middleware names the person from the cookie (audit actor)
                     require_operator → the session, checked against the user row every time
                     require_permission(key) → 403 auth.forbidden without it
Screen lock        the rail's padlock, or Ctrl+Shift+L — instant, no dialog (D80, §217)
                   POST /auth/screen/lock   (409 until PUT /auth/screen/pin has set one)
                     → this session only. The data key stays held, the worker carries on, the
                       other browsers are not told, and the shell unmounts behind the curtain
                   POST /auth/screen/unlock {pin} | {password}  → five digits, or the
                     account password for a PIN nobody remembers; five wrong tries of either
                     end the session
Every sign-in      …ends here too, for anyone who has a PIN (§217): email, password and
                     code → **lock screen** → PIN → the portal.
Vault lock         the account menu, with its confirmation — POST /auth/lock
                     → the data key dropped and **every** session ended. The heavy one, and
                       the reason the two are not the same button any more
Sign out           POST /auth/logout → logout_at stamped on the row; the vault locks with the
                     last session, as it always has
People             who may use this app at all is the website's: a team manager switches it on
                     per member (D115). What they may do *here* is this PC's: the Users page
                     (off the rail since A7, at /users) — PATCH role / grants / standing ·
                     DELETE (soft) — every one an audit row under the signed-in name
```

There is no email transport here, and none is needed: people, passwords and authenticators are
the website's (**D115**) — it invites, resets and switches people off. See
[`API.md §2`](API.md#2-authentication) and [`SECURITY.md §4`](SECURITY.md#4-access-control).

## 11. Workflow G — verification sweep

```
jobs.verify_sweep (nightly, and on demand before a run)
  candidates: availability ∈ {sellable, held} AND last_verified_at < now - N days
  the verify lane's width (`verify_concurrency`, default 4), per-account lease, and a
  flood wait that defers the task past Telegram's own figure and halves the lane (D74)
  transitions as in §3
  outputs: today's dead count, dead rate per country, and the DECAY CURVE   (M9, N6)
```

An account that answers is also **looked inside** while the client is open (**D28**): its
profile photo is fetched and its chats counted by kind — private, bots, groups, channels, plus
unread and archived. Both land on the account and are drawn in the inventory drawer, so nobody
has to sign in by hand to see whose face is on a number or whether it has ever been used. The
step is read-only and total: a photo that will not download cannot change the verdict.

The decay curve is the metric the old system could never produce: **how fast stock rots**. It
is what turns "register more of country X" and "sell within N days" into evidence-based
decisions.

---

## 12. Workflow H — reconciliation and balances

```
jobs.reconcile_all (every 6h) — a PLACEHOLDER that reports rather than pretends
  ① internal   sales without an archive manifest · archives without a sale ·
               offers stuck non-terminal · quarantine age                  (F5, C7)
  ② sale events: match a buyer's "Congrats +phone Add $X" receipts to our
               sales and finalise the pending ones. Waits on the seller client
               reading buyer history itself (P2); reconcile_buyer /
               reconciliation.ingest already parses those lines            (N12)
  ▼
report both directions:
  • sales we recorded that the buyer does not acknowledge
  • buyer income we cannot attribute to a sale
  • pending money older than the buyer's stated verification window        (Q14)
```

**A sale that is stuck is a person's (D142).** The bell's *Money past the buyer's window*
lists every sale past its deadline with no credit — waiting, or blocked on a session and past
the deadline the buyer gave — and names the action: ask the buyer, or open the sale on Sales
and press **Mark refused** (a reason, a note, a confirmation). The refusal is written the way
the buyer's own is, so every figure reads it and **D140** no longer holds the number back for
it. The account stays where it is — a sold number stays sold, one held back or set aside goes
back on sale only when a person releases it — and the dialog says exactly that (2026-11-18, the
review of the merge; it said the number was free for another buyer). A person's
refusal is taken back from the same dialog, and *Mark verified* overrules it when the money
comes. It overrules any refusal — the buyer's own too — and all of it, through the step a
buyer's later credit takes (`refusals.overrule`, 2026-11-18, the review of the merge): the
sale is no longer refused, its offer reads *sold* at what the sale is worth, and a number the
refusal set aside as spam, and nobody has moved since, is sold.

**Balances moved to their own faster job.** The buyer's-books mirror is no longer part of
reconciliation. `jobs.sync_buyer_books` runs hourly and on connect, reading each buyer's own
account page — TG GET's `/account`, TG-Lion's `/settings` — through **every** connected account
that has an observed route to that buyer, and tagging each row with the account it came through,
because a buyer keeps a separate account (id, balance, sold/verified and unverified counts, rank)
per operator Telegram (**B31**, **D24**). NewOne's mini-app Payments overview stays read + assist.

This is the first independent check this operation has ever had on its own numbers.

---

## 12b. Workflow I — classify an account's conversations

*Goal: know what an account is made of — how many real people, bots, groups and channels it
carries — without ever reading what was said in them.*

Deliberately a **separate workflow** from import and from verification. An import that
succeeded must never be turned into a failure because a scan failed, and a scan is not
allowed to be a second reason to dial an account that has already been proven dead.

```
POST /accounts/{phone}/conversation-scan  {store_details}   → 202 task
   or: an import with `scan_conversations=true`, which queues one scan per account
       AFTER that account's verification comes back `sellable` — never before
        ▼   worker: conversation_scan   (ONE ACCOUNT PER TASK)
 1. guard    a PENDING/RUNNING scan already exists for this account?
             → 409 ConflictError, not a second task. A double click is not two dials
 2. open     verification lease (120 s) · credential built in the service layer ·
             dial through this account's own exit                        [B23, R5]
 3. read     dialogs(limit=500) → DialogMeta rows, metadata only
 4. classify bot → BOT · user → PERSON · megagroup → SUPERGROUP ·
             broadcast → CHANNEL · basic group → GROUP · anything else → UNKNOWN
             (a megagroup answers yes to both is_group and is_channel, so the
              order matters and is the same order the snapshot counter uses)
 5. store    the six counts always; per-conversation rows only when store_details.
             Those rows are DELETED AND REINSERTED wholesale, so a retried task
             can never duplicate them                                      [idempotency]
 6. close    completed + finished_at · or failed + a sanitized one-line error,
             re-raised so the worker's own retry/dead accounting still runs
        ▼   client always closed, lease always released, in `finally`
   Account drawer → Conversation scan: status, six counts, per-chat rows, CSV
```

**No message content is ever stored.** `account_conversations` carries `title`, `username`,
type, `is_pinned`, `is_archived`, `last_activity_at`, `member_count` and `unread_count` —
nothing else. A test fails if a column named `content`, `body`, `text` or `transcript` ever
appears on either table.

**Reading is live.** Clicking a row on the account's Conversations tab calls
`GET /sellers/{phone}/conversations/{id}/messages`, which opens the connected account, asks
Telegram for one page of that chat, hands it to the browser and closes. Search is Telegram's
own. Nothing lands in a table; the audit log records that a read happened and how many
messages came back, never what they said. The row's stored `conversation_type` is what makes
the read possible: the scan keeps Telegram's *unmarked* id, which does not say by itself
whether it names a user or a channel.

**Cancelling is soft.** `POST …/conversation-scan/cancel` marks the queued task dead and
closes the scan row as `cancelled`; a worker already mid-scan finishes its one bounded pass,
and rows already stored are never deleted.

**A failure is per-account and stays there.** Observed live on 2026-08-27: of 17 scans queued
by an import opt-in, 10 completed with real counts and 7 failed with *"the key is not
registered"* — accounts that had answered `whoami` seconds earlier. The scan rows recorded
`failed` with the error, the import stayed `completed`, and no account's availability moved.
That is the isolation working. **[Q17]** — why those seven failed is still unexplained and
wants a root-cause pass.

---

## 12c. Workflow J — a cloud password clears itself (D59, §222)

**Nobody clicks anything.** The whole path, end to end:

```
verification asks Telegram has_cloud_password
        │  yes, and we hold no password
        ▼
  availability = locked_2fa                         ← the 2FA Waiting tab
        │
        │  twofa_sweep (hourly, switchable)
        ▼
  reset_cloud_password  ──►  Telegram
        │                      │
        │  "wait, until X"     │  "ok"          │  frozen
        ▼                      ▼                ▼
  quarantined · waiting   twofa_present=False   quarantined · frozen
  · twofa_reset · until X  availability=unverified + Telegram's sentence
        │                  + verify_account        in the note
        │  possession_sweep (hourly) on the day        (D69's argument)
        └──► asks Telegram again ──────────────┘
```

**True since §236, and not before.** Until then the answer only set `twofa_present`, and the
row went to `sellable` — where nothing below the first arrow could see it: the sweep selects
`locked_2fa`, the tab lists `locked_2fa`, and the only thing that ever moved such a number into
this diagram was a buyer refusing it for the password (**D84**). The reset is now queued on the
dial that finds the password, not an hour later; the sweep stays as the safety net and also
moves any `sellable` row it finds carrying the gap.

The check at the end puts the number on sale, or holds it when a buyer may have it (**D98**).

Four properties worth keeping:

* **It cannot spin.** An account leaves `locked_2fa` the moment its reset is parked, completed or
  filed, so the sweep can pick it up once per outcome. There is no retry counter. One that a buyer may
  have gets no reset, and the sweep moves it to *held*, where a person is asked (**D98**).
* **Only Telegram's *ok* returns it.** A date passing is not an answer; the sweep asks again.
* **A refusal with a date waits for that date** (§222). Before, it wrote an audit line and left
  the account where the sweep would ask again inside the hour, against the date Telegram had
  just named.
* **It asks again when its turn comes** (**D98**, 2026-12-26). A job can wait a day in the queue. If a
  buyer may have the number by then, the password can be the buyer's own, and the number is not
  opened. If a person or a buyer's reply has set it aside meanwhile, it stays there: a password that is
  gone ends no fate but the reset's own wait, and a date from Telegram only goes in its notes.

### Operator batch for an existing 2FA Waiting backlog

The automatic verification/sweep path above remains the default. In **Account Lab → 2FA Waiting**, an
operator can also select an explicit set (up to 500) when they need to review or resume a backlog:

1. Select rows across the loaded pages; *Select loaded* is bounded to 500. Search and status
   filtering do not silently turn into an "all accounts" request.
2. **Preview selected** stores a ten-minute, operator-owned preview and queues nothing. Each row
   is classified as eligible, already waiting/queued, or blocked, with a masked phone and a
   reason. Eligibility requires a verified, signed-in session, `locked_2fa`, a missing cloud
   password that Telegram reports present, no active timer, no ban/freeze/sale, no buyer that may
   have it (**D98**), no competing account task, and no live account lease.
3. The operator attests to authority and confirms. The server reloads every row and evaluates
   those same guards again; changed or missing accounts are skipped, not force-reset. Confirmation
   of one preview is idempotent and creates at most one reset task for each eligible account.
4. Per-account tasks run through the existing bounded worker queue. Account Lab polls durable batch
   progress, which survives a reload; each row reports queued/running/completed/failed or a safe
   skip. The reset itself remains Telegram's official seven-day `account.resetPassword` process.
   Telegram's answer and the hourly sweep, not an operator status toggle, decide when an account
   returns to inventory. An active reset timer is never started again; the existing individual
   cancel action remains the way to withdraw a pending reset.

The preview and task records contain account IDs, masked numbers, reasons and task IDs only. They
never contain a cloud password, API hash, auth key, or session. Banned and frozen accounts are
not repaired by this workflow; the former requires Telegram's official appeal, and the latter
stays quarantined for inspection/recheck.

## 12d. Workflow K — work that died (§224)

A dead task is one of three things, and they get three answers: a **Telegram verdict** is filed
as a fate (with Telegram's own sentence in the note); a **transient failure** is re-queued once
— ever, keyed on the dead task's own id, and only for idempotent non-destructive kinds; and
**anything unfamiliar** is left for a person. Runs hourly and at startup. `settle_offer` is
never retried: its dead rows are safe mode refusing, which is the guard working.

## 13. Crash recovery

What the process does at startup, before accepting requests (**N3**).

```
1. Give back every lease a process that is gone left behind — tasks and accounts,
   whatever their expiry says (the lock on serve.lock proves nobody holds them).
     the last stop was asked for (the mark in the data folder, D105)
        → each interrupted task gets its attempt back: being closed is not a try
     a run (`sell_run`, tried once), mark or no mark (D150, 2026-11-18)
        → dead, unacknowledged: "The app closed during this run; it is not started
          again. Start it again from Inventory if you still want it." Its one attempt
          given back would start it by itself, with nobody there
     a task still on a lease at its last attempt
        → dead, unacknowledged, with a sentence: "the app stopped, without being
          asked to, during this task's last try" — on the bell, not queued again
     anything else → pending
2. Runs in state 'running' → 'paused', reason='process_restart'; then every run the dead
   process left standing is closed (`recover_abandoned_runs`): stopped, its counters from
   its offers, `ended_at` the last thing it did —
     queued · running · paused · stopping   → reason 'interrupted'
     an emergency stop with no ending yet   → its own reason kept (2026-11-18: it was left
                                              holding its account, "already selling —
                                              run #N", for good)
3. Non-terminal offers, classified by their last completed journal step:
     settling + sale exists + not signed out
        → resume settlement at step 3 (archive) — idempotent, safe
     awaiting_reply
        → do NOT resend. Read the buyer chat for a reply after sent_at
          (late-confirmation catch-up, M12); classify if found, else needs_attention
     precheck / dialing / offered
        → the number had gone out (a stage past the login code, or the number
          in something we sent): needs_attention, the account held (D98)
        → it had not: abort the offer; the account returns to sellable
     a hand-sale's reservation (source manual, no verdict yet)
        → left as it is. The sale is the operator's, in their own Telegram
4. Reconnect the channel listener and backfill posts missed while down.
5. Dashboard: "1 run paused · 2 offers need attention" with a resume action.
```

**Never re-send an offer automatically after a crash.** A duplicate command can sell an
account that is already gone.

**A sign-out a person asked for survives a restart** (**D131**, 2026-11-18). The safety window
that lets the door through lives in memory, so a resume queued before the process went — and a
hand-sale's sign-out whose first attempt failed — met safe mode at the worker and died. The
task a person queued carries `by_a_person`, and the worker opens the account's window again
before the door; the door asks everything else again, and shuts it the moment it is done.

---

## 14. Backend reference

| Operation | Validation | Sync or async | Failure handling |
|-----------|------------|---------------|------------------|
| `POST /imports` | path exists, readable, outside the vault | **async** | Per-pair commits; quarantine is a normal outcome |
| `POST /accounts/{phone}/verify` | exists, not leased | **async** | FloodWait backoff; never demotes on a network error |
| `POST /sell/overview` | filter parses | sync (ms) | — |
| `POST /sell/runs/preview` | candidates exist, buyer active, prices fresh | sync | Issues the confirm token; no other side effect |
| `POST /sell/runs` | token valid + set match, seller authorised, peer pinned, breaker closed, no active run, **and no queued run already covering any of these numbers** (409) | **async** | The only entry to destructive work; refuses rather than degrades. `sell_run` is an `INTERACTIVE_KIND`, so a run the operator is standing over is claimed ahead of an import's queued proxy dials |
| `POST /quarantine/resolve` | `ids` **or** `reason`; neither is a 400 | sync | Marks open items seen. **Deletes nothing** — the files stay with the verdict Telegram gave. Audited as `quarantine.resolved` |
| `POST /tasks/{id}/dismiss` | the task is `dead` (409 otherwise) | sync | Records that the operator accepts it will not succeed. State, error and attempt count all unchanged; retry clears it. Audited as `task.dismissed` |
| `PUT /settings/{key}` | the key has a definition (404 otherwise), value in range | sync | Writes the runtime override; `danger_off` keys confirm first. Audited in the same transaction |
| `POST /sell/runs/{id}/stop` | run running | sync flag, async effect | Stops after the current offer settles — never mid-settlement |
| `POST /buyers/{key}/markers` | pattern compiles, danger report acknowledged | sync | Resets `live_runs_enabled` |
| `POST /buyers/{key}/prices/refresh` | buyer has a price source | **async** | Parse failure never overwrites (**B29**) |
| `GET /sales` | date range | sync | Integer arithmetic only |
| `POST /sales/{id}/adjust` | reason required | sync | Append-only (**B19**) |
| `purge_session` | retention elapsed, sale exists | **async** | Shred + audit; sidecar retained |
| `check_proxies` | — | **async** | Retires exits no held account dials through **in its own committed transaction**, then dials only the exits in service. The two must not share a transaction: a write here would hold SQLite's single write lock across every dial, which is how a sweep once failed every write the operator made meanwhile with *database is locked* |

---

## 15. Account Lab Interactive Verification & Dynamic Proxy Gateway

### Flow J — Account Lab *(server-only on `center.sabamobela.com` since D236)*: open a real Telegram for an account, through its exit (`/tglab`)

*Goal: open a **real** Telegram — Portable on the desktop, or the Android app on a device over ADB —
for the operator to register or sign in an account **by hand**, with every connection leaving
through that account's own exit. Not an auto-loader of existing sessions: that would open an
existing auth key from a new client, the revocation risk the whole stock guards against. For
operating an account that is already imported, the app's own proxied connection is used
(verification, selling); the GUI is for the hand work — a fresh registration, or a sign-in.*

1. **Pick an account** — the server's search: any part of a phone, a name, `@username`, or a
   two-letter country code. From Inventory, the account drawer's *Open in Account Lab* selects it.
2. **Open** — one click (`POST /tglab/prepare/portable`, or `/prepare/android` on the toggle). The
   page puts the number on the clipboard and starts *Live OTP* for codes that arrive **after** the
   click (`fresh_only`), unless the account is signed in in its profile already. The server
   - starts a **loopback SOCKS5 exit bridge** for that account (`services/exit_bridge.py`) —
     a tiny `127.0.0.1` proxy that forwards every connection through the account's real exit
     (HTTP **or** SOCKS5), with the exit's credentials kept server-side (**I7** — never shown,
     never put in a deep link). It **refuses to start without an exit**: there is no
     direct-dial fallback, exactly as `telethon_gateway._proxy_tuple` has none;
   - launches the real client pointed at the bridge — Portable in an isolated
     `-workdir data/telegram_portable/{phone}` profile, handed a credential-free
     `tg://socks?server=127.0.0.1&port=…` deep link; Android via `adb reverse` + the same
     deep link, so the device's own `127.0.0.1` reaches the host bridge (no LAN exposure);
   - returns the account's own **phone, country and recorded device** for the sign-in.

   **The port is the account's for good** (`data/tglab/bridges.json`, one per account and client;
   a port an account moved off is retired, never handed to another). So once a Portable profile's
   Telegram has used it, the next open goes **without** the deep link — Telegram connects through the
   saved proxy from its first packet and asks nothing. *Send the proxy again* hands it anyway.
   Android gets the link every time: its Telegram keeps one proxy for all its accounts. Its APK is
   installed only when the device lacks it or has an older version (read from the APK's manifest).
3. **The operator signs in.** The code lands in the account's own service chat; *Live OTP* reads it
   through the same exit and the server puts it on the clipboard (a page in the background cannot) —
   on Android it can be typed into the app. A fresh number's code comes by SMS.
   *The light* — `GET /tglab/clients/{phone}`, every 2 s — is the bridge's own count: connected through
   the exit, waiting for Telegram, or the exit's refusal in its own words.
4. **Close** (`POST /tglab/close`) ends the Telegram running *this account's* profile — matched
   by its `-workdir`, never by name — takes the Android port back from the device, and closes the
   bridges, cutting their connections. No other Telegram is touched. A bridge nothing has used for
   15 minutes closes by itself.

There is no launch around the exit. The *shared* Portable profile, the operator's own Telegram
Desktop, Android's *open blank* and the Telegram Web panel's mock sign-in were removed on
2026-10-20 (`docs/TODO.md`, the Account Lab review, T2): each was a Telegram dialling from this
machine's own IP. The emulator went with LDPlayer on 2026-11-09: Android is a device on ADB.

**Considered and removed.** Converting an existing `.session` into a logged-in Telegram Desktop
profile (`opentele`) was trialled and dropped: it cannot route the resulting `tdata` through the
exit (so it would connect direct), it needs an authorised client to convert — both reopen the
revocation risk this flow avoids — and it dragged PyQt5 (~149 MB). If a proxy-verified export is
ever wanted, reintroduce it then.

### Flow K — Dynamic Residential Proxy Provider (`/profile` Proxies)

*Goal: route outbound account dials through dynamic residential proxy gateways (Kookeey or NodeMaven) with zero plaintext credential leaks.*

1. **Provider Selection**: Switch between Kookeey Residential and NodeMaven Residential. Custom/dedicated proxy menus are removed.
2. **NodeMaven Simplified Token Connect**:
   - Operator supplies **NodeMaven API Key (x-api-key Token)**. All optional configuration fields are omitted from the UI.
   - Backend queries `GET https://api.nodemaven.com/api/v2/base/users/me` with `Authorization: x-api-key <token>` to auto-fetch proxy credentials.
   - Defaults to GeoDNS SOCKS5 gateway `gate.nodemaven.com:1080` (or HTTP `8080`).
   - If traffic quota is exhausted (`traffic_allowed: false`), authentication is verified and marked `quota_exhausted`, displaying top-up instructions without blocking provider setup.
   - Credentials are sealed in the encrypted vault at rest.
3. **An exit that needs an account nobody connected is not dialled** (`bugs.md`, 2026-11-18). An exit whose password is a provider's placeholder takes the real one from the account connected here at every dial. With none connected, `proxies.resolve_password` refuses (`ProxyAccountMissing`, code `proxy.account_not_connected`) — the verification, the run, the login-code reader, both sign-outs, TG Lab's bridge, *Fresh exit*, the import preview, the exit check and the *Test* button alike — in the words *"This account's proxy is <Provider>, and no <Provider> account is connected here. Connect it on Connects → Proxy and it is checked again."* The probe and both gateways refuse a placeholder as a second lock. The exit reads `not_connected` at health `unknown` (not dead), readiness's *Exit* line repeats the words, and the bell says *Exits wait for a <Provider> account*.
4. **Connecting an account checks again the accounts it was missing for** (`bugs.md`, 2026-11-18). Every account that provider's exits left *unreachable* is queued for a verification by the connect itself — Kookeey's once the gateway accepts the identity, NodeMaven's once a gateway door has carried a dial with its login (never after the doors refused it: each verification would be a failed login). The dialog's last step says how many, by the provider's name; *Verify them now* asks again for the provider just connected (`POST /proxy-provider/reverify?provider=`). Each provider's own: a NodeMaven connect leaves Kookeey's accounts alone, and the other way round. Through the same door as *Verify* (`inventory.refuse_dial`), and never twice for one number.


### Import speed and recovery rules

The import worker scans once, commits each account pair atomically, and publishes throttled progress. The file-copy phase is kept separate from Telegram verification: the copy task can finish while the health scan continues to verify sessions and proxy exits. This makes the final report accurate without holding the import transaction open during network work.

ZIP review does not need to pay the extraction cost twice. An unchanged archive reuses its validated staging tree between preview and accepted import; changing the archive invalidates that tree. Same-named archives from different source locations are isolated by their source identity. Never raise import concurrency to make this faster: overlapping deliveries can race on phone uniqueness. If more throughput is needed, tune the separate verification lane gradually and monitor Telegram/proxy outcomes. Inside one import, four pairs are in hand at a time since **D264** (`import_pairs_at_once`, `docs/env.md`): their files are written side by side, one number is never in hand twice, and each pair writes its rows alone and commits alone. That is one delivery made faster, not two deliveries overlapping.

`start.bat` validates the project virtual environment before using it (the one launcher
since 2026-11-09; `desktop.bat` hands to it, and `tunnel.bat` was removed in **D219**). If its recorded Python installation is gone, the stale environment is removed so the next startup can rebuild it with a working interpreter. One that a first start, cut short, left without its pip is made again before anything is installed into it (2026-12-22).

---

## 16. 2026-11-20 → 2026-11-29 Workflow Additions & Updates

* **Imports — Resumable Chunked Uploads & Hub Forwarding (D198, D234, D235, `11f5e43e`):** Partner/upload flows support resumable multi-part uploads via `/imports/uploads/*`. Deliveries sent to `center.sabamobela.com` are sealed and handed off to `app/hub/` (`hub_handoff`, 1m); desktop imports forward to the hub under the house tenant when *Send imports to the hub* is on (`hub_sync`, retryable via `/imports/{id}/hub/send-again`). `GET /imports/{id}/scan` holds completion while the copy task is active (`importing._still_being_copied` + `runFollow.ts`).
* **Pre-flight & Cross-Computer Hub Offer Marks (`bbd2c4d5`):** Run preview calls `POST /hub/v1/offers/lookup` (2.5s offline-safe timeout); local `hub_offer_marks` (`a8c4e9f1b2d3`) + readiness & pre-flight refuse `offered_elsewhere`/`sold_elsewhere` and `twofa_held` accounts; spent offers are reported back via `POST /hub/v1/offers` during hub sync turns.
* **Seller History Top-Up (`11f5e43e`):** `sync_buyer_history` (every 5 minutes, D63) defers cleanly on Telegram `FloodWaitError` (`wait_s`, keeping messages read so far without writing account `cooldown_until`) and when the connected account is `busy` with a live sell run.
* **Sign-In (F2 extensions — D207, D208, D210, D128, D129):** Form sign-in splits password → TOTP (`D207`); *Keep me signed in* saves `kept_sign_ins` for 5-digit PIN *Welcome back* resume (`POST /auth/resume`, `D208`); installed PCs sign in via browser PKCE + DPoP (`POST /auth/device/start`..`claim`, `D210`); `center.sabamobela.com` supports website OAuth handoff and `TGSELL_SERVER_OPENS_VAULT` (`D128`/`D129`).
* **Cloud Passwords — Immediate Held-Password Removal (`bbd2c4d5`):** When `clear_cloud_passwords_automatically` is on (or *Remove 2FA* is clicked in the drawer, `POST /accounts/{phone}/cloud-password/remove`), accounts with stored 2FA passwords queue `remove_cloud_password` (`interactive` lane) to remove 2FA immediately on Telegram (falling back to 7-day reset on wrong password, or deferring on fresh-session waits).
* **Hub Fleet & Sealed Client Intake (`app/hub/`, D199–D235):** *Saba MoBeLa Desktop* (`client-desktop/`) scans `.session`/`.json`, seals to hub intake key (`POST /hub/v1/intake/*`), `hub-worker` unseals without internet egress and stores ciphertext, staff assign batches on `center.sabamobela.com/hub`, and desktops lease/work/report via `hub_sync`.
* **AI Assistant SSE Streaming & Daily Brief (D221, `734ade45`):** Server-only `/assistant` streams tokens, tool calls, and timings over `POST /api/v1/ai/ask/stream` (`fast` vs `deep` mode, `<5ms` inline `live_pulse`, `ThreadPoolExecutor(max_workers=4)` parallel tools); `ai_brief` generates a daily Dashboard brief.
* **Desktop Self-Update (D247, `ea630331`):** `check_for_update` checks `GET /api/v1/center/update` every 6h (1h release grace), stages SHA-256-verified installers, and `desktop/update.cjs` re-verifies SHA-256 before running `/S --updated` silently on quit or *Restart to update*.
* **API keys say whose accounts they deliver (D254, 2026-11-30):** on a hub-connected site a key with `imports.run` is made for *Our team* (`delivers_for: "team"`: the hub's house, by the word `house` at `/hub/v1/staff/intake/house/...`) or *A client* (found by name or email on sabamobela.com via `GET /api-keys/clients?q=`, an Account ID confirmed via `GET /api-keys/clients/{id}`; unknown, closed and blocked clients refused). On a server only permissions that work from another machine are offered (`ScopeOut.remote`). A partner's program checks its key with `GET /api/v1/imports/key` and sends a ZIP of `.session`/`.json` pairs to `POST /api/v1/imports/upload` (`x-api-key` header), or in pieces through `/api/v1/imports/uploads`.
