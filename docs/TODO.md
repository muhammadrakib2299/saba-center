# TODO

The live work list. `ROADMAP.md` records *phases and why*; this records *what is open right
now, in order*. Every session updates both this file and `SESSION.md` — a session that
changed the code and left this stale has not finished. **Closed work is not kept here**: the
dated entries in `SESSION.md` are the record of what was done and why.

Status: `[ ]` open · `[~]` in progress · `[!]` blocked on the operator

**2026-11-18 — the app fixes stuck accounts by itself (D175): built, and what is left.** The
owner chose it that day (*Auto-fix stuck accounts*), asked for it to wait, and asked for it
again the same evening (*"we need apply automatic workflows in inventory page"*). On `dev`
since: the ladder follows its switch, the other connected provider takes an account its own
has no exit for, the switch says the four steps, and a stuck row on Inventory says when it is
tried again (`todo.md` → *Stuck accounts are fixed by the app*). Left:

- [ ] **Seen against a live exit.** Steps 2 and 3 have run against doubles only (the
      gateway's in-memory exit check). The first hourly pass on the operator's PC is the
      proof: `unreachable.sweep` and `reproxy.*` in `app.jsonl`, and `account.exit_moved`
      (`automatic`) on the trail of an account that changed provider.
- [ ] **The hand move still asks the Bot API.** *Change proxy → From a proxy account*
      (`provider_exits.move_and_verify`) tests its fresh exits with `proxies.probe_many` — a
      TCP connect to `api.telegram.org` — where the re-proxy asks the account's own data
      centre (`exit_carries_telegram`; `bugs.md`, 2026-11-18). That is how the Iraqi number
      was put by hand on a Kookeey exit that reset every connection. Give it the same
      question.
- [ ] **Should *Try a fresh exit* cross providers while the switch is off?** It does: the
      button runs the same chain as the ladder. If the owner wants the button to stay on the
      account's own provider, step 3 takes the switch as a condition.
- [ ] **The server's vault step says "this PC"** (`features/account/Gate.tsx`): word it for
      the hosted copy too.
- [ ] **A connected account's card says "next 1h ago"** (Connects → Telegram Accounts, seen
      2026-11-18): the 5-minute account check (`seller_health`) is one of the jobs switched off
      since 2026-10-18, so the next check it names is already in the past. Say that the check
      is off (or when it would run once it is on), with the switch.
- [ ] **Check the *Change proxy…* dialog's switcher** (`AccountActions.tsx`, *From a proxy
      account | Type a line*): a screenshot of the one-account dialog showed its highlight half
      over both choices — a frame mid-animation, or a real fault.

**2026-11-18 — the live Cuba run: proposed, waiting for the owner's word.**

- [ ] **A second try for an account that could not connect.** Of ten Cuban numbers sold to
      TG-LioN, three ended *could not connect through its exit — Telegram did not finish the
      sign-in within 45s*, though the exit answered in about 400 ms; the log had 23
      `telegram.reconnecting` in the same eight minutes. Nothing was sent and all three went back
      to stock, so selling them again works by hand. Proposed: at the end of a run, try each such
      account once more (a fresh dial, then a fresh exit). It changes what a run does, so it
      waits for the owner.
- [ ] **Contact restrictions on fresh accounts.** TG GET refused two of fourteen Syrian numbers
      *due to contact address restrictions*; NewOne's own screen refuses accounts *with contact
      limits or synced contacts*, and refused one French number a second after taking it. If
      the registration tool imports contacts, that costs sales. Not looked into.

**2026-11-18 — seen on the server copy's log, not yet looked into.**

- [ ] **Buyers' price replies are near the reading cap** (`price_sync.reply_near_cap`: about
      4,000 units each for TG-LioN, TG GET and BOT - STAR, hourly). A longer list would lose
      its end.
- [ ] **The server copy's backup is skipped while its vault is shut** (`backup.skipped_locked`
      after a restart, until someone signs in): a server with nobody signed in backs nothing up.

**2026-11-18 — the review of the merge, left alone.**

- [ ] **The listener drops edits of this offer's own receipt sent before our code message.**
- [ ] **Pre-flight builds a whole `Known` per number** — a cost per number on a large selection.

**2026-11-12 — signing in through the Saba Center gateway (D115), what is left.** The CLI's `create-owner`,
`reset-password` and `disable-2fa`, the local TOTP code and the Users page's *Add person* and
*Reset password* went the same night: nobody is created and no password is set on this PC.

- [ ] **A timing test that fails under load.**
      `tests/test_every_call_after_the_connect_has_a_time_limit.py::test_a_task_that_never_comes_back_is_stopped_at_its_ceiling`
      wants the worker's slot back within 1.5 s of a 0.05 s ceiling. In the server run of
      2026-11-18 (six shards and the web build at once, on `782d92b`) it took 2.7 s; its whole
      file then passed three times alone on the server and the test three times on the PC. The
      task was stopped at its ceiling as it should be: the slot came back late, not never.
      Either the bound is too tight for a loaded machine or something after the ceiling waits;
      not looked into.
- [ ] **A test that fails now and then on the PC of 2026-11-18.**
      `tests/test_a_backup_opens_without_the_database.py::test_the_bell_says_when_the_newest_backup_is_old`
      expects *9 hours ago* in the bell's sentence. It failed once in a full run and once in
      six runs alone, and passed in fourteen more; the change being checked touched neither
      backups nor the bell. Not looked into. A full run was repeated until it was green, which
      is not the same as the test being right.
- [ ] **An empty code box, as the real gateway answers it.** `tests/fake_center.py` checks the
      password first and then calls a missing code `invalid_code`. The real gateway checks the
      request's shape before anything else, so an empty code is `422 VALIDATION_FAILED` with
      `body.code: string_too_short`, **whatever the password** (`center/routes.py`, `SignInBody`).
      This app treats both alike — *That code is not right*, counted toward the lockout
      (`_refused_by_center`) — so a person who leaves the box empty with a wrong password is
      told about the code first, and five empty tries lock the name for fifteen minutes though
      nothing was guessed. Small. To decide: say *Enter the code from your authenticator* and
      do not count it, and make the test double answer in the gateway's order.

**2026-11-11 — the backend review.** Asked for by the operator; written up in
[`REVIEW-2026-11-11.md`](REVIEW-2026-11-11.md), with the evidence, the fix and an order of work
for each finding. **Fixed so far:** S2 and S1 on every path (**D98**); S6, which was found
while closing S1 (**D70**, amended); S3 (**D57**, amended twice: a second read found three
holes in the first fix); S5, with a restart that put a hand-sold number on sale (**D98**,
amended); T1 (**D43** and **D88**, amended); and T2 (**D99**) — all 2026-11-11 — and W1
(**D100**) on 2026-11-12, all in `bugs.md`. **Added since, and closed the same day:** W8 —
the server had not read `.env` since 2026-10-13. The operator's answer was not to put the
file back: there is no `.env` now, and settings are rows in the database (**D101**).
**Since, all 2026-11-12:** the frontend against the backend (**D102**); I1's day-seven ask;
P1 (a price list in two messages); P2's first bullet (a dead price command on the bell); T3
(**D103**: a wait Telegram asks of a stock account is written on the account); T4
(**D104**: a deadline on every call after the connect, a ceiling on every task); W2
(**D105**: the attempts limit holds across a restart, and being closed is not an attempt);
W3 (`GET /state` answers once a backup exists); L1 (a locked app's window stops asking
for the live stream); and, from the *reported* list, S4 (a stopped run does not send the
number it was about to send), T7 (the in-memory Telegram can fail the way the real one does)
and T6 (a key revoked at the connect is not a bad exit), I2 (a verdict about the session
does not move a number that is with a buyer), I3 (an import run again carries on with
its own run), I4 (a delivery whose import did not finish is kept), I5 (the same dead
session is not imported twice), I6 (half a pair for a number in stock), I7 (a session
that signs in as another number is not sold under the file's name), I8 (two imports
that hold one number take it in turn), P3 (a channel post from before the bot's own
answer does not replace it), P4 (a country named by an unread line is not delisted),
P5 (a paid hand sale under the wrong buyer is moved, not booked twice), P6 (an open
order beats a full one), W4 (a login code does not wait for the backup), W5 (the live
stream reads what changed; finished tasks are pruned), W6 (a task's times, a failing
job, an honest `/health`) and W7 (the connection pool has room for the lanes). **Every
finding of the review's *reported* list has now been read again and answered.** The
order they are worked in is `todo.md` → *The work list*. Still open, the ones read twice in
the code first:

- `[!]` **The desktop wrapper's stop mark was written and not run** (D105, W2).
  `desktop/main.cjs` writes `data/worker.stop-asked` before it ends the service; Electron is
  not in the container this was built in. It parses, and a test holds its file name to the
  worker's. What to look for in the installed app: close it while an import is running, open
  it again — the import carries on, its *attempts* is not higher than before, and
  `worker.stop-asked` is gone from the data folder. If the file is never written, the only
  loss is that each such close counts as one of the job's three tries.
- `[ ]` **Imports left *running* by an old power cut stay that way** (noticed while fixing
  I3). An import that is interrupted now carries on with its own run. A run interrupted
  before 2026-11-12 was followed by a second run, and the first still has no ending. They
  can be told by `finished_at IS NULL` on a row older than the newest task for its folder.
  Their accounts were unverified with nothing queued until the nightly sweep took them.
- `[!]` **The MCP server has not been opened inside a desktop application, and not on
  Windows** (D110). It was driven by the tests and by the official MCP client libraries
  (Python SDK 2.3.0, TypeScript SDK 1.32.2), on Linux, against a running app. The first
  person to add it to Claude Desktop or Claude Code (`docs/MCP.md`) should see thirty tools
  and get an answer from `system_state`. If the client shows nothing, its own log has the
  server's sentence; the table in `docs/MCP.md` says what each means.
- `[ ]` **The MCP server speaks the handshake revisions only** (D110): `2025-06-18` and the
  two before it. `2025-11-25` is not claimed — a client offering it is answered
  `2025-06-18`, which the official clients accept. `2026-07-28` has no handshake; a client
  looks for it with `server/discover`, is told *no such method*, and falls back. A client
  that only speaks `2026-07-28` will not connect. To follow it: read the specification
  (it could not be reached from the session that built this), or take the official SDK.
- `[ ]` **An approved run can still be stopped by its own pre-flight** (D109, the cost it
  names). The ask checks that the numbers can be offered to the buyer. It does not run
  everything a preview does (a connected account, each number's exit). The run then says
  so itself. If programs ask often, give the ask the preview's blockers too.
- `[ ]` **Only a live run can be asked for** (D109). A hand sale's sign-out by a key is
  refused (D108) and has no ask yet. The table and the routes take more than one action.
- `[ ]` **Two kinds of live event are not replayed on a resumed stream** (review §7 item 4,
  the part that cannot be done with what is stored). `sale.updated` and `seller.updated`
  are found by comparing two looks. A sale's dates are the buyer's own message times, so
  nothing on the row says when it changed. Replaying them needs a *changed at* column on
  `sales` (and the three seller stamps read as times). The hello names both.
- `[ ]` **74 answers the API document cannot describe** (review §7 item 2, the part not
  done). 56 operations answer an object with no named keys; 18 answer a file, a picture
  or a stream and are still called JSON. Both lists are in
  `tests/test_the_api_document_can_be_trusted.py`; giving a route a response model takes
  it off its list. A response model drops what it does not declare, so each one needs its
  handler read first — as `/state` was (`StateOut`).
- `[ ]` **Whether a change can be undone is not in the API document** (same item). It
  needs a judgment per route, 152 of them, and nothing in the code records it today.
- `[?]` **How long to keep the record** (W5 — the operator's to decide). The audit trail,
  the buyers' messages, the channel posts, each account's history, the price history and
  the hourly balance rows are never pruned. They are evidence: the books are corrected
  from them. `GET /api/v1/state` → `size.rows` says how big each is. If one is ever too
  big, the choice is a number of days for *that* table, and for messages and audit it
  should be years.
- `[ ]` **Read `most_in_use` after a day of real work** (W7). `GET /api/v1/state` →
  `work.db_pool`, or `db.pool_most_in_use` in `run.logs`. Under fifteen: the old pool was
  never what a task waited on. Over it: it was, and the new ceiling is what fixed it.
- `[ ]` **A run pressed while the lanes drain for a backup still waits** (W4, left as it
  was on purpose). Only a login-code read and a sale's sign-out get through a drain. A
  run is hours and would put the backup behind it. If it is ever a real wait, the answer
  is to bound the drain (give up after N minutes and try at the next quiet moment), not
  to let more kinds through.
- `[ ]` **Pairs P5 already wrote are reported, not merged.** The nightly consistency pass
  lists *One number, paid for by two buyers*. There is no way to delete a sale; the copy
  is adjusted to zero by hand, with the reason. A real merge (one sale, both rows'
  history kept) is not built.
- `[ ]` **One look at the operator's own price history for P3.** One country with a
  `channel` row and then a `command` row seconds apart, on the hour, in
  `buyer_price_history` before 2026-11-12, is the flip the fix ends. None after that date
  is what to expect.
- `[ ]` **A pair's own sidecar is not compared with its file name at import** (I7, left out
  on purpose). Telegram's answer at verification is what decides, one step later. A
  mislabelled pair therefore still enters as *unverified* and is dialled once before it is
  set aside. And a set-aside *another number* row that is released by hand is set aside
  again at its next verification: there is no "sell it anyway".
- `[~]` **T5: measured on the live machine, closed for a verification, open for every other
  dial.** When an exit drops, Telethon redials through the same proxy session by itself, and
  the provider may answer it from a new IP. The log counts those (`telegram.reconnecting`),
  and on 2026-11-17 the operator's PC counted **1,169 in twenty-eight minutes** — one for the
  eleven accounts of the first import, nearly all the rest beside four accounts whose exit
  accepted the connection and closed it again (816 times with nothing at all, 314 times with
  a web page). A redial that connects is neither counted nor paused for, so that is about
  three dials a second for a verification's forty-five seconds, twice.
  **Done 2026-11-18:** a verification's connection is not redialled; a drop is *unreachable*
  at once, in words (`bugs.md`).
  **Left, and it needs a decision as much as a measurement:** a run, the login-code reader,
  the sign-out a sale is owed, the sign-out of other devices, a clear, the reset and a chat
  scan keep the library's redial. An account whose exit closes every connection would be
  redialled the same way under any of them, for as long as that call's deadline — it did not
  happen that night only because such an account never gets past its verification. Turning
  it off there too makes a single dropped connection fail a step a buyer is waiting on. The
  middle way is a redial that is counted and stopped (two or three, then give up), which the
  library does not offer and would have to be built on its insides. And the finding's own
  question is still unanswered: note which task was running when the line appears beside a
  *live* account, and compare the exit's IP before and after (Connects → Proxy shows it).
- `[ ]` **Telethon's warnings are written into `data/logs/app.jsonl` as plain text.** 1,183
  lines of it on 2026-11-17 (*"Server closed the connection: …"*, mostly), between 2,557
  lines of JSON. The file is not the JSON Lines its name says, a reader that parses it line
  by line has to skip a third of it, and those lines carry no time and no account. They
  should go through the same renderer as the app's own, as a `telegram.library` event.
  Noticed while reading that night's log; not changed.
- `[ ]` **A sale's sign-out reads a key revoked at its connect as a failed sign-out** (noticed
  while fixing T6; left alone because it is the money path). Telegram revoking the key is
  our session gone, which is what the sign-out is for — `log_out` already takes a 401 as
  success for that reason. Here the offer is left *needs attention* instead, and settling it
  again meets the same answer.
- `[ ]` **A wait still counts as one of the unreachable streak's attempts** (noticed while
  fixing T3). Three attempts and seven days put an account in the proposal to mark it dead,
  and a wait Telegram named is an answer, not a miss. A person still presses the button and
  every number is checked again when they do.
- `[ ]` **Telethon's own `FloodWaitError`, raised by a call after the connect, is not the
  gateway's `FloodWait`** (noticed while fixing T3). It is not written on the account
  (`accounts.flood_until`), and the worker files it as an ordinary failure: three attempts
  on a two-, four- and eight-second back-off, inside a wait that is minutes long.
- `[ ]` **The operator's own connected account has no deadline on its calls** (T4, left out
  on purpose: **D104**). Nothing stands between it and Telegram that can swallow an answer,
  and its waits for a buyer have timeouts. A send, a history read or a channel read that
  hangs would hold its lane's slot, and those task kinds have no ceiling.
- `[ ]` **Neither T3 nor T4 has met the real thing.** The tests use the in-memory Telegram
  for a wait and the real adapter over a silent client for a dead exit. The first real flood
  wait, and the first exit that dies mid-task, are what to watch in `run.logs`:
  `account.flood_wait`, and a task whose error reads *did not answer*.
- `[ ]` **The other three bullets of P2, and the three `[reported]` items under I1**, as the
  review lists them: a price line with no `$`, NewOne's capacity read as 0, health for the
  mini-app `orders` feed; and I1's own.

- `[!]` **`start.bat` and `tunnel.bat` were edited and not run** (D101). `cmd.exe` is not in
  the container this was built in. The three resolvers follow patterns already in the file,
  the tests read the text, and `preflight launcher` was run as a subprocess the way the
  launcher runs it. The first click on Windows is the test: the banner, the Administrator
  prompt (and no prompt once *Start with Administrator rights* is off), and `start.bat help`.
- `[!]` **A `.env` on each machine is now only a file with a password in it** (D101). The
  start and the bell name it and what it holds. Set what is still wanted on Site Settings and
  Connects → Proxy, then delete it.
- `[ ]` **The port is not a setting in the app** (D101, left out on purpose). It is 8765, or
  `TGSELL_PORT` in the window. If a machine ever has 8765 taken, that is the day to give it
  a row and teach the launcher to read it the way it reads the Administrator switch.
- `[ ]` **Twenty-five settings have no row in the app** (D101). None is something an operator
  has needed; each has a default. The list is `docs/env.md`. `TGSELL_OPEN_BROWSER`,
  `TGSELL_TOOLS_AUTOSETUP` and `TGSELL_IMPORT_ALLOWED_ROOTS` are the ones most likely to be
  asked for.
- `[x]` **`scripts/scan_secrets.py` exempts `tests/test_secret_scan.py`, which does not
  exist** (noticed while removing the `.env.example` exemption). **Done 2026-11-12:** the
  file exists. It holds the scanner to its newest rule — an API key of this app, written
  into a file (D110).
- `[ ]` **A forgotten password and a lost recovery key is a lost vault** (D112), on purpose:
  there is no reset beyond the recovery key and the other owners' passwords. A second owner is
  the cheap insurance; the app does not say so anywhere yet.
- `[ ]` **The device-access routes still answer without a person** (D111). `/system/permissions`
  — read, save, verify, *Restart as Administrator* — were made for a wizard that asked before
  anybody had signed in, so they could ask only *where from* (`require_local`). The wizard is
  gone and only *My account → Device access* calls them now; they could ask *who*, and which
  permission.
- `[ ]` **The secret scanner's older rules have no test.** The forbidden paths, the private
  key block, the GitHub and AWS tokens and the populated assignment were never held by
  one; `tests/test_secret_scan.py` is where they would go.

- `[!]` **The restore has not been run on a second Windows PC** (W1's last step). The steps
  are OPERATIONS §5; they were tested and then run by hand in a Linux container, on an
  empty installation. The first quarterly drill is where to run them on the real thing.
- `[ ]` **What is not in a backup set** (noticed while fixing W1). A set is `app.db` and
  `data/vault`. `data/quarantine` (pairs that did not import, some of them stock), `inbox`,
  `exports`, `avatars`, `logs` and `tglab/bridges.json` are not in it, and a restore onto a
  new PC comes back without them. Whether the quarantine belongs in the archive is a
  question about its size on the operator's machine, which is not known here.
- `[ ]` **Two documents describe rotating the vault key; nothing rotates it** (noticed while
  fixing W1). OPERATIONS §6 lists *Rotate the vault key — documented, transactional, backup
  first* and SECURITY §3 says the same; there is no such command, and `ROADMAP.md` has it as
  future work. **D100** leans on its absence: any key file opens any backup *because* the
  data key never changes.
- `[ ]` **A restore's default target is a plain file in the backup folder** (noticed while
  fixing W1; as it was before). `--restore FILE` with no `--to` writes `FILE` without its
  `.enc` beside it — a plain database on what may be the second disk, until the prune takes
  it with its set. The runbook always passes `--to`.
- `[ ]` **An artefact is held in memory whole** (as it was before; one more pass since W1).
  `_seal` reads the plain file, holds the ciphertext, and the read-back holds it again.
  Megabytes on this installation. At gigabytes it wants a streamed format.
- `[ ]` **`/health` needs no session and names the data and backup folders** (the first as it
  was; the second since W1, for the screens). Other devices on the network are held to the
  delivery routes, so this is the local machine reading its own paths.

- `[ ]` **`owed_sign_out` never asks whether the login code went** (noticed while fixing S1). A
  receipt that arrives before the code, followed by a code that never comes, would be signed
  out. The operator knows whether any buyer orders it that way.
- `[ ]` **A code the operator reads somewhere else is not seen** (noticed while fixing S5).
  What says a buyer may be signed in to a hand-sold number is the line the app's own reader
  writes. A code read on another device signed in to the account, and pasted to the buyer,
  writes nothing. Closing the drawer then gives the number back. The watch on the buyer's
  chat knows the buyer *asked*; a receipt read there would be the better evidence.
- `[ ]` **A refusal at the archive leaves the release window and the hold to run out by
  themselves** (noticed in the second read of S3; *read, not tested*). `settle()` relocks
  and steps aside on a refused sale write and on a failed sign-out. Between them,
  `_archive` raises with neither. A run's own `finally` covers it; the `settle_offer` task
  has none, so the window and the task's hold last until they expire. The offer stays
  `settling`, which the possession guard now reads as *with a buyer*.
- `[ ]` **The act could refuse a device newer than the hand-over** (an idea from the second
  read of S3, not built). `possession.with_a_buyer` infers who has the number from the
  account's state and its offers. `take_sole_possession` reads the device list before it
  ends anything, and a device that signed in after the number went out is the buyer's by
  definition. A check there would hold whatever the states say. It needs each device's
  date from Telegram, and one reset call ends every device at once.
- `[ ]` **`tgsell proxy-refresh` writes a new exit onto a working account with no guard**
  (the review's report under T1, *reported*, not read again). `proxy_refresh.apply` sets
  `Account.proxy_id` to the row its source sidecar names. The routes refuse that for an
  account that is working on the exit it has (`inventory.refuse_dial`, `lessons.md` §28),
  and since T1 the re-proxy task asks the exit first. The tool does neither. Read it against
  what it is for — renewed credentials on the *same* exit are not a move — before guarding.
- `[ ]` **An unreachable account with no exit is given one by the app** (noticed while fixing
  T2; *read*, not run). Since **D99** a verify answers `no_exit` and no account enters the
  unreachable ladder that way. But one already filed `unreachable` before **D99**, with no
  exit, is still picked by the ladder and by *Fresh exit · N*, and `reproxy_and_verify`
  composes it a kookeey exit. **D97** left giving an exit to accounts that carry none to
  the operator. The count of such rows on the operator's machine is not known here.
- `[ ]` **A *sold* answer with no sign-out owed leaves the account `sellable` on its way to
  the door** (noticed while fixing S3). `_offer_one` files it `needs_attention` /
  `settlement.pending` with the account `sellable`, and **D98**'s hold skips an offer that
  is on its way to settlement. If the door then refuses, or the app stops first, the number
  is on sale with the buyer signed in. It needs a buyer with *requires sign-out* off and no
  `sign_out_required` step; none of the four seeded buyers is set up that way, three of the
  five templates for a new buyer are.
- `[ ]` **An offer a mid-run reconcile moved to `classified` is not in recovery's list**
  (noticed while fixing S3; *inferred*, not run). `reconciliation._apply` moves an in-flight
  offer to `classified` when it reads the buyer's receipt. `settlement.recover()` selects
  `precheck`, `dialing`, `offered`, `awaiting_reply` and `settling`. A power cut between
  the two would leave the offer `classified` and its account `offered`, which only the daily
  consistency report would name. To confirm: kill a run after a reconcile pass has read its
  receipt and before the run files it.
- `[ ]` **I1 — the cloud-password reset never makes its day-seven ask.** `queue_reset` refuses
  every account that is already waiting.
- `[ ]` **P1 — a price list in two Telegram messages is half read, and the rest is delisted.**
  BOT - STAR's list is at 94% of one message and growing. Item **3.2** below marks a quiet
  period as done; `await_reply` still returns on the first message.
- `[ ]` **W3 — `GET /api/v1/state` answers 500 once a backup exists** (`taken_at` for `at`).
  When it is fixed: `list_backups()` lists key files too since W1, so date the newest backup
  from the encrypted rows, as `_diagnostics` does.
- `[ ]` **L1 — the live stream retries every five seconds while the app is locked** in a
  background window: 301 warnings in 30 minutes on 2026-11-04.
- `[ ]` The rest — T3–T7, I2–I8, P2–P6, W2, W4–W7, S4, S5, the improvements and the ideas — is
  in the review, each marked *reported* or *inferred*.

**2026-11-11 (machine *Combosoft*) — CI red on `main` since #61, fixed and merged (PR #64,
`362b2ff`; `main` is green again).** Three launcher tests read their fake Windows paths with
Linux's rules on CI's runner; `pip-audit`, the step after them, had not run since. Recorded in
`SESSION.md` → *Session 2026-11-11*, `bugs.md` and `lessons.md` §33. Left open:

- `[x]` **An invalid escape in `app/server/tools_setup.py`'s docstring** (line 24, ``tools\``
  followed by a backtick). Python 3.12+ prints a `SyntaxWarning` whenever the file is compiled
  without a cache, as in CI's containers, and a future Python will refuse the file. Make the
  docstring raw, or double the backslash. **Done 2026-11-12 (cont. 37):** the backslash
  doubled, after a fresh clone started the way `start.bat` starts it showed the warning would
  be among the first lines on a new PC. `tests/test_no_source_file_warns_when_it_is_compiled.py`
  compiles every Python file of the project with the warning made an error.
- `[ ]` **Show CI's verdict beside the local gate** (optional). `scripts/check.py` could end by
  printing the branch's last CI conclusion (`gh run list --branch <branch> --limit 1`) when `gh`
  is there, so a red CI is on the same screen as a green Windows gate.

**2026-11-09 (evening, machine *Combosoft*) — the project read whole; BOT - STAR's arrow prices,
NodeMaven's two doors, a default proxy account (D97), a dry proxy account said, and the launcher's
`npm ci` built.** Recorded in `SESSION.md` → *Session 2026-11-09 (evening)* and its continuation,
and in `bugs.md`. One finding from the same read is left open:

- `[ ]` **The buyer-history sync reads on into a flood wait.** `buyer_history.sync_seller_history`
  catches a `FLOOD_WAIT` per chat and `continue`s to the next buyer, and `flood_sleep_threshold=0`
  (`telethon_gateway.py`) makes every wait an exception. So after the first wait, every remaining
  buyer and channel read goes into the same wait on the operator's own account. It happened at
  every start in this machine's `run.logs`: 2026-11-05 twice (0 messages stored), 2026-11-09
  (TG-Lion 2,914 messages, then the other three and the channel all refused). Stop the pass at
  the first wait, or wait out a short one and go on, as the price channels have since
  `bugs.md` §12. The next five-minute top-up already carries on from the cursor.

**2026-11-09 — the documents brought back to the code; the tree pruned.** Every count, version,
route and table in the document set was checked against `main` at `e66883f` after the 2026-11-08
dependency merges; what was wrong is listed in `bugs.md` → *2026-11-09* and fixed in `SESSION.md`
→ *Session 2026-11-09*. `.env.example` is back, `gitcommits.md` and a duplicate SVG are gone,
`docs/nodemaven-Proxy Provider/` is `docs/nodemaven/`. What that pass leaves open — none of it
urgent, all of it small:

- `[ ]` **Two stale `allowScripts` pins.** `desktop/package.json` allow-lists `electron@44.7.0`
  (now 45.2.3) and `app/web/package.json` `esbuild@0.25.12` (Vite 8 no longer installs esbuild).
  Harmless today; the Electron one means a fresh `npm ci` in `desktop/` runs no install script
  unless npm ignores the version. Update both when the next bump lands.
- `[x]` **A Node floor in `start.bat`.** *Done 2026-11-09:* `:try_node` takes 20.19+, 22.12+ or
  23+ and names an older one before unpacking the portable 22.20.0 beside it (`bugs.md`).
- `[!]` **This machine's Windows PowerShell 5.1 does not load** (error 80070002). The launchers
  and the tool setup now use PowerShell 7 when it is there (it is, 7.6.6) and say so when neither
  runs; repairing 5.1 itself is a Windows matter (`sfc /scannow`, or the .NET Framework repair).
- `[ ]` **Overlap the next account's preparation with the current one's login-code wait**
  (2026-11-09, from the selling audit). A run is sequential by design — one seller chat — but
  the dial and the possession step of account N+1 do not touch that chat, and the wait for
  account N's login code (up to `code_attempts × code_wait_seconds`, 40–120 s) is the largest
  cost per account on a mini-app sale. Prepare N+1 under its own lease while N waits; keep the
  hand-overs strictly one at a time. Needs its own tests on the lease and the safety window.
- `[ ]` **Skip the per-account chat read-back for a mini-app buyer** (2026-11-09). `_read_back`
  reads the seller's chat with the buyer after every account to catch a refusal edited into a
  receipt (**D62**) — a chat buyer's habit. NewOne's verdicts come over HTTP; its chat carries
  nothing the run needs, and the read is a `GetHistory` per account that the buyer-history sync
  already meets flood waits on. Skip it when `buyer.transport is MINI_APP`, keep the end-of-run
  one.
- `[ ]` **A cheap `desktop/` job in `ci.yml`** — `npm ci` + `node --check main.cjs` — so an
  Electron bump is at least loaded in CI; today only the manual installer workflow touches it,
  and it has never run to a release (REVIEW §7.5).
- `[ ]` **The desktop wrapper's electron-builder tree carries npm advisories** (undici, high);
  an electron-builder bump clears them. Not in CI's audit, which covers `app/web` only.
- `[ ]` **Rebuild `test_the_ui_reaches_the_backend.py`** — every path and verb in
  `api/client.ts` asserted against the OpenAPI document. It went with the 2026-10-08 purge; the
  2026-11-03 pass checked the calls by hand, and nothing holds them now.
- `[ ]` **The journal split** (REVIEW §8.4): `SESSION.md` is 1.6 MB and `ruff.toml` excludes
  `*.md` because of it. Move the four running logs to `docs/journal/` and cut `SESSION.md` by
  month; keep `docs/DECISIONS.md` where it is.
- `[ ]` **Vendor Telethon** or hash-pin the Python side (TECHNOLOGY §1, SECURITY T7) — the
  mitigation D2 still half-claims.
- `[!]` **The review's open decisions**, unchanged: run as Administrator or not (§4.5/§4.6);
  the plaintext LAN delivery link (§4.2); the NodeMaven password in git history (rotate).

**2026-11-04 — three imports watched live; one defect, found in the queue.** A 377-pair import
of cloud-password-wall sessions queued 292 conversation scans that could not succeed — the
post-verify hook read `liveness == "alive"` and could not tell *signed in with two-step* from
*never finished signing in*. 876 attempts spent in the width-4 verify lane before they died.
Fixed and closed in `SESSION.md` → *Session 2026-11-04 (cont.)*; the measured entry is in
`bugs.md`. What that leaves:

- `[!]` **310 unrecoverable wall sessions sit in `locked_2fa`.** No reset can be asked for one.
  Inventory's *Never Signed In (Wall)* filter gathers them and one bulk fate clears them; which
  fate they deserve is a commercial call about stock, not a cleanup, and was left to the operator.
- `[ ]` **`open_quarantine` counts refused *files*, and is read as refused *numbers*.** Two real
  and different sets. Name them apart, or report both.
- `[ ]` **Verify fan-out is one task row per account** — 377 for that batch. Measured at
  0.86 s/account wall-clock (lane width 4, ≈3.4 s per dial), so ~2.4 hours and 10,000 rows for a
  10,000-account import. Chunk 25–50 per task before a five-figure import; not urgent below that.
- `[ ]` **Triage known-sold numbers before dialling them.** A batch that is wholly `sold_before`
  with completed hand-overs spends a paid dial per number to confirm the ledger.
- `[ ]` **A deterministic refusal should not spend three attempts.**

**2026-11-03 — Device access is verified for real, not asserted.** Granting *all access* used to
store ticks and nothing more: 17 of the 25 capabilities carried a probe that answered *available*
without trying anything. Each now has a verifier that exercises it once, `POST
/system/permissions/verify` runs them, the result is stored on the grant, and the **Device
permissions** tab shows a per-capability state with a *Verify now* button. Built and closed in
`SESSION.md` → *Session 2026-11-03 (cont.): device access, verified*. What that leaves open is
not code:

- `[!]` **Three capabilities cannot be verified from a standard-user run** — Administrator
  Privilege, Firewall Management, Software Installation. The tab reads them *Needs admin* and
  offers **Restart as Administrator** (Windows' own UAC prompt); whether this installation should
  run elevated at all is the operator's decision, still open as `docs/REVIEW-2026-11-01.md`
  §4.5/§4.6 left it. Nothing is wrong until it is answered.
- `[!]` **Remote Access reads *Not available* until a delivery tunnel is configured** — correctly:
  there is nothing to accept deliveries over. The row links to *Settings → API keys*, where the
  tunnel is set.

**2026-10-20 — Account Lab reviewed end to end, then P0 and P1 built the same day.** Read the routes, `tglab_prepare`,
`exit_bridge`, `softwares`, the OTP reader and `TgLabPage.tsx` against this machine's own state
(two per-account profiles exist; the bundle is Portable 7.3.1, the Desktop installer, a 79 MB APK and
LDPlayer). Findings, worst first:

- [x] **T1. The bridge dials the sidecar's exit, not the account's current one.** *Fixed 2026-10-20 —
  `proxies.current_exit()`, asked by the dialer and the bridge alike; Fresh exit had the same root
  and moved NodeMaven accounts back to kookeey — fixed with it (bugs.md).* Every dial — verify,
  sell, and Account Lab's own Live OTP read — uses `account.proxy_id`; `exit_bridge._exit_for` reads the
  sidecar. After *Fresh exit*, *Change proxy* or a move to NodeMaven the GUI leaves through the old
  (possibly dead) exit while the OTP read uses the new one: one sign-in from two IPs.
- [x] **T2. Paths that bypass the exit are still on the page.** The *Telegram Web* panel is still the
  mock sign-in (NEXT → CONFIRM → "Live Session Active", a made-up user id fallback) and its *Launch
  .exe* opens Portable with no bridge; `POST /tglab/launch/portable` defaults to the **shared** profile
  with no proxy; Android *open blank*; *Launch Desktop* opens the operator's own Telegram. *Fixed
  2026-10-20 — all four gone; a Portable launch is always the account's own profile. Corrected: the
  shared profile (`tools/softwares/Telegram-portable/tdata`) is **not** signed in, as first read —
  it has no `D877F783D5D3EF8C/maps` (what a signed-in profile writes) and its log shows no traffic.*
- [x] **T3. *Kill Telegram* is `taskkill /F /IM Telegram.exe`** — every Telegram on the machine,
  the operator's own and every other account's window included. *Fixed 2026-10-20 — *Close* ends
  the Telegram whose `-workdir` is this account's profile, and its bridge.*
- [x] **T4. Search reaches the first 200 of 1,623 accounts** (`page_size: 200`, filtered in the
  browser); the API's own `q` is unused. *Fixed 2026-10-20 — the server's `q` (or `country` for two
  letters), 100 a page, *Show more*.*
- [x] **T5. Slow by construction:** a random bridge port per open (the proxy saved in the account's
  profile breaks, *Enable proxy* every time); Live OTP started by hand after the sign-in began; phone,
  code and 2FA copied by hand on Portable; the APK reinstalled on every Android open (20–60 s); a
  4 s poll running `tasklist` (120–270 ms) and `adb devices` for as long as the page is open; a
  profile already signed in is not recognised, so every open looks like the first; no sign that the
  client is actually using the exit. *Built 2026-10-20 — P1 below.*

Proposals: P0 — fix T1–T4. P1 — a stable per-account bridge port and a bridge that
lives while that account's Telegram runs; one-click *Open* (also from Inventory) that prepares,
launches, starts the OTP listener and copies the phone; the code delivered (copied, and typed on
Android, opt-in); *already signed in here* → reopen without a sign-in; the APK only when missing or
older; cheap status; a live *connected through the exit* indicator. P2 — batch open; signing the TG
Lab session out when done, through the D57 path, so the GUI session never trips a sale.

*2026-10-20: **P0 and P1 built** (the operator: "go with your recommendation — fix, and complete
all; then I will say what I actually need from Account Lab"). **P2 is open**, for that list. Two limits
found on the way, recorded rather than fixed:*

- [ ] **A Portable profile's first launch talks to Telegram directly, for a moment.** Telegram
  Desktop has no start-with-a-proxy flag: a new profile starts with no proxy, connects to fetch its
  config, and only then shows the proxy prompt. No account is signed in by then, but the profile's
  first key is made from this machine's own IP. Every later open is through the exit from its first
  packet (the port no longer moves). The fix is outside the app: a Windows Firewall rule that blocks
  `tools\softwares\Telegram-portable\Telegram.exe` from everything but loopback — needs
  Administrator once. The operator's call.
- [ ] **Android's Telegram keeps one proxy for every account in it.** Two accounts signed in on one
  emulator both leave through whichever account's proxy was enabled last. *Open on Android* switches
  it each time; one account per emulator instance keeps them apart.

**2026-10-20 — the whole-project read is worked through.** Findings 1–7 are fixed, each line below
says how (1: `services/ledger.py`; 2: `Buyer.sold_rate` computed hourly; 3: `qty_wanted` honoured,
with F5's fill; 4: the breaker's word reaches the Sell dialog; 5: an unread field deleted; 6: decay in
two aggregates; 7: the README count). 8 is half done (`run.logs` ignored; `SESSION.md` is the record
and stays tracked). The feature proposals F1–F4 and F6–F9 are still undecided.

**2026-09-23 — the whole-project read leads, and nothing in it is fixed.** A read of the tree end
to end, with every candidate fault checked against the live database rather than against the code.
**Eight findings, one of them red:** a re-offer to a buyer that already holds a sale row meets the
unique index on `sales`, kills the run **after** the number and the code have gone over, and leaves
the account `held` for ever with no retry that can pass — **reproduced**, and armed on this machine
today (27 numbers re-offered, 7 of those pairs already carrying a sale). Two more are a column and
a field the app writes down and never asks: `Buyer.sold_rate`, which three documents call the
routing tie-break and which is NULL for all four buyers, and `qty_wanted`, which is parsed, stored
and drawn on screen while `plan()` still multiplies price by the whole count. Its section below
has the evidence, and the line-by-line. **Nine feature proposals** from the same read follow
it, filed the same day and none of them decided — the first being that one delivery folder has
been imported **six times for one sale** and nothing in the app has ever said so.

**2026-09-21 — the §265–§270 review is closed.** A max-effort review of the six web
commits §265–§270 found 32 things — three of them able to start a sale or mis-say one — and
**§271 fixed all 32** (server: a refused sale is no longer *booked*, and the ledger's *blocked*
leaves out a sale verified by hand). Owed: `npm run build` with Chrome closed, the app started
again, then the full suite. Its section below says what to carry forward.

**2026-09-18 — two sections lead.** *The UI gap review* comes first: items 1–11 built
(§245–§255), the audit's follow-ups built or closed with evidence (§256–§261), and item 12, the
schedule page, **deferred by the operator to the end of the project**, with the vault decision it
waits on. *The §239–§243 review* is second, and §244 closed it: all fifteen findings fixed, plus
the six smaller items — five of them could send a number somewhere wrong; one migration
(`c3f7a1e94b26`), 20 new tests across 8 files, every one watched red first where the fault was
reachable from a test. The one thing that session left open, the report's *Refused 0*, is §262.

Last updated: **2026-10-19** (Public HTTPS reverse tunnels via Cloudflare & ngrok integrated for remote account upload portal & API; 1-click launchers in tunnel.bat and start.bat; test suite passing 100%, frontend build clean).

**2026-10-19 — Recent Completed Work:**
- `[x]` **Public HTTPS Reverse Tunnel (Cloudflare & ngrok) for Remote Account Import**:
  - Direct integration into Settings -> API keys with provider toggle, 1-click launch commands, reachability probe, and custom URL override.
  - Automatically formats minted API keys and upload portal links (`/upload?key=...`) with the public HTTPS tunnel URL for seamless worldwide distribution.
  - Backend host header validation (`app/server/api/deps.py`) allows configured tunnel host while preserving loopback CSRF defense.
  - `tunnel.bat` provides 1-click zero-config launcher with winget auto-install and ngrok fallback; integrated with `start.bat tunnel`, and `desktop.bat tunnel`.
  - Unit tests in `tests/test_network_and_remote_imports.py` passing 100% (9/9).

**2026-10-18 — Recent Completed Work:**
- `[x]` **First-Run Device Permission Setup Workflow (`/setup/permissions`)**:
  - `Gate.tsx` intercepts fresh installations before login, account setup, or vault unlock screens.
  - 40 capabilities across 6 categories (17 high-impact) persisted to `data/device_permissions.json`.
  - Streamlined UI: removed search bar, sidebar text, top banner bar, and permission text; compact toggle bar; custom scroll container (`.scroll-area`) with pinned header/footer preventing clipping.
  - Read-only Device Access view on `http://127.0.0.1:8765/account` (`DevicePermissionsTab.tsx`).
  - Unit tests in `tests/test_device_permissions.py` (3/3 passed).
- `[x]` **In-App Desktop Window Controls & Win32 Chrome Stripping**:
  - Automatically strips native browser caption chrome (`WS_CAPTION`) via `ctypes.windll.user32` when running in Chromium desktop app mode (`--app=http://127.0.0.1:8765`).
  - In-app Minimize, Maximize/Restore toggle, and Close controls in top-right app header with exit confirmation dialog.
  - API routes: `POST /api/v1/system/window/minimize`, `POST /api/v1/system/window/maximize`, `POST /api/v1/system/window/close`, `POST /api/v1/system/window/strip-frame`.
- `[x]` **Account Lab Real Client Workflows & Real App Automation (`/tglab`)**:
  - **Lightweight Toolchain & Storage Optimization (2026-11-02)**:
    - Android emulator (LDPlayer 9, 809 MB) made opt-in via `TGSELL_TOOLS_EMULATOR=false` by default, saving 4–8 GB of virtual disk storage.
    - System Chromium detection (`tools_setup.py`) checking installed Google Chrome, Microsoft Edge, and Brave before downloading redundant 356 MB portable Chromium.
    - Automated transient cache pruning (`prune_portable_cache`) stripping `dumps/`, `cache/`, `media_cache/` on `close_portable` while keeping authentication session intact.
    - Automated cleanup of `data/telegram_portable/<phone>` folders in `services/cleanup.py` during 7-day retention sweep.
  - Real-time automatic streaming of Telegram official service OTP codes (channel 777000) via MTProto.
  - 1-click Cloud 2FA Password reveal from encrypted vault.
  - Sandboxed multi-instance native Telegram Portable (`Telegram.exe` v7.3.1.0 with `-many` and `-workdir data/telegram_portable/{phone}`).
  - Dedicated Web container/frame profile ensuring operator's existing Telegram login in the browser is never logged out.
  - Real Android application launcher via ADB / emulator or scrcpy using `tools/softwares/Telegram.apk`.
  - Quick-clear `X` button on selected account area restoring selection to empty state.
- `[x]` **NodeMaven Dynamic Residential Integration & UI Streamlining (`/profile` Proxies)**:
  - Removed custom/dedicated proxy tabs; residential provider focus only.
  - Simplified Connect Modal: ONLY required field `NodeMaven API Key (x-api-key Token)` is rendered; all optional fields removed from UI.
  - Auto-fetches proxy username and password from `GET /users/me`.
  - Removed three modal disclaimer notes.
  - Increased `NodeMavenIn.api_key` `max_length` from `256` to `2048` for 277-char JWT bearer tokens.
  - Quota exhaustion resilience: identifies `traffic_limit_reached` / negative balances, marks probe `quota_exhausted` with top-up advice, and completes connection.
  - Fixed Windows single-instance lock in `cli.py` checking `GetExitCodeProcess` for `STILL_ACTIVE (259)`.
- `[x]` **Launch Resilience & Close Protection**:
  - Duplicate launch protection in `start.bat` and `desktop.bat` re-opening existing active instances via fast HTTP/TCP health probe.
  - Cross icon `X` window close interceptor with confirmation dialog.

**§231 — the queue stops lying about work it already has.** Three faults read off the running
queue in four minutes: the cloud-password reset sorted *below* bulk clears and sat pending for
fifty minutes while the installation had no sellable stock (`CLAIM_RANK` now ranks the
interactive lane in three, and a test pins that a login code still outranks the reset); a task
outrunning its five-minute lease was re-claimed by its own worker and seen at `attempts 4/3`;
and the drawer's reset button had no dedupe where the sweep beside it has had one since §222.
Plus the notes: worst line **163 → 58 characters**, by quoting a buyer whole or not at all.
**§232 — one fact, one home.** Three things were drawn twice in the account drawer and in each
case only one of the two could act on what it drew. *Overview* is a sixth tab, because *Session*
held ten of fourteen sections while three tabs held one each. Four *apparent* duplicates across
the bulk actions and the hand sale turned out to be correct design and are recorded as such.
**§233 — the registrator already said it.** `parse_sidecar` maps 14 of the 63 keys this stock
writes; `twofa_protected` is now believed at import (**283** accounts carried it and were
ignored), and the sidecar's *still owed* keys — a 2FA flood wait and the note that produced it,
a sessions-reset date — are on Overview instead of behind a collapsed section. It buys knowing
before dialling, **not** stock: Telegram has since answered `dead` for 274 of those 283.
**§234 — the Imports *Source* cell opens its delivery folder**, and names the path when the
drive is gone. The path is never taken from the request.

**§229 — the cloud-password path clears the number and says so on the row.** Three of the six
things the operator asked for already ran themselves since §220/§222 (a run files `locked_2fa`,
the hourly sweep starts the reset, Telegram's *ok* puts it back sellable and re-verifies). The
three that did not: **the clear was never in the workflow** — it now runs on Telegram's *ok*
rather than on arrival, so nothing irreversible is spent on a number that has not come back;
**the row said nothing** — both ends of the path now append a dated note; and **the *Ready*
column drew a dash** where a number mid-workflow should read `in 2d 4h`, ticking.
**§230 — the tables.** The Note cell showed one line of six behind a `+5`, because it was an
`<input>` and an `<input>` flattens newlines; a `<textarea>` removes the cause, so every note is
readable *and* editable again, wrapped inside a fixed 220px. ***Rows* came back out of the *View*
menu** onto the toolbar — 50 · 100 · 200 · **All** — and `MAX_PAGE_SIZE = 2000` is what makes
*All* true rather than decorative on a 1,157-account inventory.

**Today, §220–§228 — the workflows close their own loops.**
§220 — a *Waiting* fate with **no date was permanent**: `possession.sweep` selects on
`waiting_until IS NOT NULL`, and the fate grid's one-click *Waiting* button sent no date, so
every hand-applied one was stranded. It gets seven days (**D81**), migration `d4e9b3a71c58`
repaired the one existing row, and **2FA and Waiting became one tab, *2FA Waiting***.
§221 — the hand-sale drawer **stopped reserving on open**: 25 reservations, 20 cancelled inside
two seconds, 19 of 25 `manual` offers never became a sale, and each look queued a Telegram
sign-out. §222 — **the cloud-password path runs itself** end to end, `locked_2fa` → 2FA Waiting →
Active Stock, with the frozen verdict filed rather than retried. §223 — **a bad number no longer
stops a batch** (**D82**): the breaker asks whose failure it was. §223b — the row stops naming a
buyer that already has the number (**B6** was ignored by readiness). §224 — **work that died gets
an answer**: a verdict is filed, a transient failure retried once, the rest left for a person.
§225 — a **nightly consistency pass** asks whether the database still agrees with itself.
§226 — **security headers, log rotation, hourly backups, a per-key rate limit**. §227 — **a run
signs out our device and nobody else's** (**D83**). §228 — **`GET /state`**, one machine-readable
snapshot. Plus [`docs/ASSESSMENT.md`](ASSESSMENT.md), a whole-project review that classifies what
**not** to build as carefully as what to.

§218 — **the Inventory table's two corners and three things off
Sales**: the Worth sum moved from a Σ row that landed wherever the last row ended into the
footer, labelled; the page stepper stopped vanishing on single-page tabs; `1–50 of 61 accounts`
and the *Rows* select came off the bottom, with rows-per-page moving into **View** (now the
glyph alone, on every table). On Sales: the picker says the name, *Export CSV* came off the top
bar (`GET /sales/export.csv` still answers — it was the only way in from the interface), the
*Not stated* chip and tile are gone (the *Paid* column and `?status=unstated` still carry the
fact), and *Reconcile* is `ListChecks` rather than the circular arrow this app spends on
*reload*. §219 — **Exits moved from Settings to Activity**, where status belongs beside the log
that records it; `/settings?tab=exits` redirects. `[!]` §219 was not seen rendering — the
browser tooling went unresponsive — so the tab bar, the redirect and Settings' four tabs are
worth one look.
§216 — **the front door**: the sign-in page asked for three
secrets at once in a 400px card adrift in the window, and first run asked for an unrecoverable
vault key **with no confirm box beside it**. Now it is one secret per screen — username and
password, then the vault key on a screen of its own — behind a real server step, because
reading the old `401 auth.vault_locked` as "ask for the key next" would have written a failed
sign-in for every successful one (**D79**). The gate moved into `features/account/Gate.tsx`:
two columns, a step rail, and five faces. First run became three steps with the key typed
twice. On screen it is the **vault key** now; the wire keeps `passphrase`.
§217 — **screen lock** (**D80**): the rail's padlock stopped raising a dialog and became a
curtain over this session — instant, `Ctrl+Shift+L`, a five-digit PIN to come back — while the
*vault* lock kept its reach and moved into the account menu. Server-side on the session, so a
reload does not step round it; the shell is not built behind it; every sign-in ends there for
anyone holding a PIN, and the account password is the way back from a forgotten one.
**1,928 tests across 172 files**; 29 new across the two, every one verified red first.
§214 — **Inventory's first column split, and five faults found reading the rest of the page**: *Registered & imported* is now **Registered** (first, with **adopted** / **registered** under the date — `reg_outcome`, on the account drawer since P1 and on no list) and **Imported** (after *Worth*, before *Note*); `register_time` is sortable and the CSV carries the outcome. Found while checking it: the holder's **name was searchable nowhere** despite §185 removing it from the row on that promise (158 accounts have one, 13 have a username); **every keystroke was a full server query**, now debounced 220ms; **a page past the end was a dead end** with the stepper gone and no way back; a **sort counted as a filter**; and two comments claiming the page pre-ticks rows it has not ticked since 2026-09-07. §215 — **the run that stood live for nineteen hours**: `sell_runs` 25 sat in `stopping` from 12:47 on the 10th with all four accounts resolved, because a run's ending is written by its own task and that process had died — badging three screens as live and **blocking the connected account's deletion**, with *Stop* asking a process that was gone. `selling.recover_abandoned_runs()` closes such rows at startup, recomputing the counters from the offers and dating the end by the last offer rather than by the restart (**D78**). **1,894 tests across 171 files**; 21 new this session, 17 verified red first. Also filed, **not built and nothing decided**: the **schedule page** the operator asked for — research and the design question it turns on are in *🔵 A schedule page* below.

§212 — **the pulled code verified, and `dev` retired**: the full chunked suite ran to the end over §207–§211 for the first time — **1,856 passed, 5 skipped, every group green** — with `ruff`, the format check, the secret scan and the web build clean; PR #24's server and web diffs were read line by line and no functional fault found. Two filed items closed (the scrub's username step, the two §201s), §210 was written into `SESSION.md` where the session that built it never appended it, D77 records its rebooking rule, and `dev` was deleted locally and on the remote: **`main` is the only branch now**, and work commits to it directly.
§209 — **a `.session` with no `.json` is rebuilt and
asked**: import #11 shelved `+584149155064` as *broken · sidecar missing* while 297 numbers sat
in the same queue, each a good Telethon session waiting for a registrator file that was never
coming. A lone session now borrows its delivery's own API credentials — api_id `6` is ~90% of
every folder here — takes its number and country from the filename, and goes through the
ordinary path, where **Telegram decides**. Nothing is invented: a delivery with nothing to learn
from still waits, which is what keeps B2's waiting room honest.
§207 — **the buyer answered and the books never
heard**: the operator found `+584146320674` on the Sales page reading *pending · overdue 27h
53m* while TG-Lion's `🔴 Deleted +584146320674 No Add` had been on the record since the morning
before. Two faults, either one enough: a stored `event_kind` is a snapshot of the parser and
nothing ever re-derived it (corrected by hand three times before this), and `deleted` was a
verdict `_RECORD_KINDS` and `_apply` did not act on. Both closed above; rehearsed on a snapshot
of the real database, where 19 rows gain a late-learned kind and exactly one sale changes.
§208 — **the UI, at the operator's request**: the two wide tables scroll rather than drop
columns (their call), the dead Hold/Release dialog is gone, reconcile-by-paste stops writing a
source word the vocabulary does not know, a rehearsal stops claiming the buyer answered, the
Buyers cards can be read to the end, and the copy pass is closed — four of its five named areas
turned out to have been done already, which is why this file now says so.
§199 — **"today" meant the last twenty-four hours**:
the dashboard's *Received today · Sold today* tile measured `utcnow() - 1 day` and called it
today, so at 17:50 on the operator's clock it carried five sales made between 21:30 and 23:18
the night before — **42 and $29.20** where the day itself held **37 and $24.70**, the error
widening every hour until midnight. The browser sends its own UTC offset now
(`GET /reports/dashboard?tz_offset=`), and *this week* is seven days rather than 7×24h. The
**Paid under quote** tile went from the Sales page at the operator's request: all 797 sales
carrying both a quote and a payment were paid what was quoted, so its honest answer was always
$0.00 — a sale credited under its quote still warms its row and prints its *Paid* in amber.
§198 — **the Dashboard and Inventory, read against
the database**: the run console offered *Mark as read* on every successful hand-over, because it
tested the verdict and not the receipt — the server's own count has excluded an acknowledged
offer since **D29**, and three offers carry a `reviewed_at` spent on a button that changed
nothing; the importer's *"Handed over before…"* warning was **assigned** to `account.notes`,
destroying whatever the operator had written; *Unread* on a connected account read **47,928**
(the sum of every chat's count, 24,012 of it one university supergroup) and now reads *41
chats*; the dashboard's *Needs attention* tile counted **offers** and linked to an unfiltered
list of **accounts**, and its ten country bars were inert while the donut beside them
deep-linked every slice; the account drawer had two sections called **Devices** and **Device**
under one glyph, and no note field at all — which mattered because the Note *column* was
switched off in this machine's `localStorage` and nothing said so. **Still open from §198:** the
drawer's twelve sections want tabs, its fingerprint is a raw `tz_offset`/`perf_cat` dump, and
the Dashboard still scrolls where §197 made the account page fill the window.
§197 — **the connected-account page, read end to end**: eleven bugs, of which the largest was
that **every hour the app read an account's chat list and then erased what it knew about it** —
the hourly rescan stored no rows, the counter refresh counted rows *of that scan* and wrote
seven zeros, and `conversations_total` was a parameter nobody ever passed, so five screens said
`0 0 0 0` about an account holding 89 chats and the delete dialog promised *"its 0 scanned
conversations"* would go. Also: the chat list opened on 2020 (`id DESC` over rows stored
newest-first); clicking *Bots & channels* dialled Telegram for up to 500 dialogs the scan
already held (new `GET /sellers/{phone}/reachable`); *Add buyer* was offered on buyers that
already were; `RelativeTime` stopped at days (**2273d ago** — fixed app-wide); two message
meanings had no filter chip; *Groups 38* showed 13. Two duplicated panels became one, four
stat tiles became a clickable strip, and every tab got a URL, a full-window height and flush
edges. §196 — **the Sold tab was sorted by the wrong date**:
Inventory carries two — `imported_at`, when a number arrived, and `sales.sold_at`, when it left —
and every tab defaulted to the first, so on the one tab that is a ledger the newest sales drew
third and fourth beneath numbers sold two days earlier. It is a **server** sort key
(`SORTABLE["sold_at"]`, a correlated `max`), because the sale is joined after the accounts are
paged and a browser sort would only reshuffle the fifty rows the server already picked wrongly.
Switching tabs now clears the sort, which also ends *Worth* — a Sellable column — following the
operator to Sold. §195 — **a sale names the account that sold it**: the
*Account* column the operator asked for, on the Sales table and the Inventory **Sold** tab, from
the seller the offer has recorded since §158; the name falls back label → @name → masked number
from one helper the picker now shares; the CSV carries `sold_by`. It costs 124px on two tables
that were already too wide — see the item below. **The build sequence is complete — all 26 steps**, and
the work was pulled onto the second machine and re-checked there (§194): lint, format, secret
scan, migration chain and test collection all clean, and **the kookeey exits now answer** — the
one open question §190 left. **The only gate still owed is a single full `pytest -q`.**
(SESSION.md §188 — **BOT - STAR, read but not
changed**: `/cap` stopped answering on 10 August, not today; its channel is fine; its 144 sales
read $0.00 because the price is on an inline button the record does not keep. §187 — **a serial task waits its turn**:
the worker's batch fill claimed whatever was next, so a one-minute price pass could open the
operator's own session file beside a live run; and the per-account guard read only the twenty
candidates in front of it. §186 — **the front door answers this machine, and only about
itself**: the static shell served any file on disk, an anonymous lock ended every session, the
loopback host check covered only the routes behind `require_operator`, a passphrase-only
session could create people, and the second factor came off with nothing but a cookie. §185 — **one cell for one answer**: Number and
Country merged on Inventory with the import beside them, the number spaced by its dial code,
nothing ticked on arrival, and a buyer's whole published price list — with the raw line each
price was parsed from — one click from the freshness strip. §184 — **dead stock is a number, not two
filenames**: the numbers Telegram refused have a screen at last, on Inventory under *Refused*,
one row each with the country and the verdict; the Imports page's *Dead & broken* tab is gone
and the report's per-file table carries the later verdict. §183 — **what the Imports page shows that the code
does not do**: an audit of every element on that screen against its backend. Almost everything
is backed; the exception that cost something was a column the window was too narrow for, which
kept its tick in *View*, was left out of the "N hidden" count, and could not be recovered.
§182 — **the screens read in the operator's words**:
the Prices page reordered so the matrix leads, the Inventory row halved in height, the Activity
log written in English rather than in audit codes, and eight defects found by looking at the
running app. §175 — **the page shows the accounts the app holds**:
*All Accounts* on Sales, the Dashboard and the CSV export mean every account the app holds;
sales through accounts since deleted stay on the books and off the page. §174 — **a window
that ended says when**: the Sales
table's Window column shows the clock a sale was verified or refused at, and since when a
blocked one is blocked, on every screen that draws a sale. §173 — **five sellable rows, and
why a run took none**:
a sellable row another device is signed in to says when Telegram lets it be signed out.
§171 — **a sale reads the same on every screen**. The
Sold view, the Sales table and the account drawer draw a sale in one vocabulary — Buyer ·
Quoted · Paid · Verified · Window · Source · Sold — from one module; the row and the detail
carry the quote and the buyer's window; the drawer gained a *Sale* section (**D66**). §172 —
**the price chart is a trading chart, and
the moves are a feed**. The Prices page draws one country with lightweight-charts and lists
every move newest first; the parser reads NewOne's name-and-amount column and BOT - STAR's
one-country-per-post channel; an alert about a line the parser has since learned retires
itself; the alerts strip is gone (**D67**). §170 — **the bell carries news**. The feed tells
news (a run finished, a refusal, a credit, an import, numbers Telegram refused, a price cut)
from standing states; the bell counts the news and the critical states, lists the rest
quietly, drops *money inside its window*, and gains *money past the window*; the Prices page
gives the parser's alerts a *Seen* button (**D65**). §169 — **the price line is a monitor**. The Prices
page gained a pulse strip that beats once per move, one lane per buyer, newest at the right
edge; the per-country line moved there from Sales and was redrawn on an axis that follows its
values, every move marked (**D64**). The Sales toolbar opens on *3d* and *Not stated*, the
account picker is names only with *All Accounts*, and the source line beside it is gone — all
at the operator's request. §168 — **a number that was never ours**. A re-imported
number that TG GET had refused nine days earlier answered the run's first request with *The key
is not registered in the system* — the buyer's own device had ended our session. The run now
queues a verification on a revoked session so Telegram's answer takes the number out of stock
(**D41**), the console says *Not contacted*, and the import writes a number's history on its note.
§167 — **the record is read every five minutes, and
the screens follow the connected account**. The buyer record is topped up on a Site Setting
(five minutes, was six hours) with Telegram's own cursor; six live events carry the record,
settling sales, sellers, accounts, books and syncs to the browser; the chat list is re-read
hourly; the Sales page has a *Refused* tile and the Buyers card a *Lately* line (**D63**).
§166 — **a buyer's refusal after the hand-over is read,
and a spam refusal is a fate**. TG GET edits its receipt into *rejected due to spam!* seconds
after the sign-out; seventeen of those sat unread on the record. The parser reads it, a run reads
its chat back after every settlement, the sale is void, the offer reads *Refused*, the account is
set aside as *frozen* with the buyer's words on it, and notices name their numbers (**D62**).
§165 — **the TOTP module is back; D59 had written over
it**. Twenty-one two-factor tests had been failing on `dev` since §162, whose cloud-password
service was written as `services/twofa.py`, the TOTP module's own name; they are `twofa.py` and
`cloud_password.py` now and the full suite is clean again. §164 — **the Settings page sets the
pace, and hears the worker**. Three numbers a price decision depends on — how often the channels are read, how
often the bots are asked, how far a payout may fall before an alert — are Site Settings under
*Prices*, and the scheduler follows within a tick; the scheduler leaves a heartbeat every tick,
`/health` reports it with the database size, the free disk, the schema revision and the copies on
disk, and a heartbeat five minutes old is the critical *worker has gone quiet* notice (**D61**).
§159 — **Buyers and Sales follow the connected
account**. The old Telegram account was disconnected, not deleted, kept the default flag, and
both pages followed nobody: *Sold by this app 848* above *64 sold by this app*. The default is a
connected account now (**D56**), a page's one scope is an account with every choice counted,
and a buyer card scoped to an account shows that account's own trading. §157 — **the account
page, looked at**. The operator's
review of the first cut was *"looking so basic and poor"*, and what they had seen was its
emptiest state drawn as an apology: one card now, the way a ledger keeps an account, with the
empty seat and the claim button on it, permissions in words, a password checklist that ticks
itself, and thirty days of sign-ins as bars. The claim dialog then opened inside its own
animating card and was never seen — `Modal` and `Drawer` are portalled to the body now, as
`Dropdown` already was. Still open: **the installation is unclaimed** — press *Create the owner
account* on `/account` or the banner; nothing else changes until that is done; the new screens
have still only been seen on the operator's monitor; remote/TLS would want the `secure` cookie
and a rethink of who opens the vault; there is no email transport, so an invitation is a
temporary password handed over. §156 — **a person signs in, not a passphrase**. Accounts,
three roles with named grants, a team label, an account page, per-person two-factor and a sign-in
history, on top of the passphrase rather than instead of it (**D55**). §138 — **the page knew the answer and
made you tick it anyway**. Four fixes on `/inventory?availability=sellable`, all the same shape: the app
already knew and the screen made the operator work it out. The rows `readiness.evaluate` calls
*ready* are ticked on arrival (§129's request, open six sessions), with the split stated beside
the paging and *ready for nobody* said in a banner when no connected account could carry an
offer. The seven readiness blockers had **two** translation maps and had already drifted —
`other_sessions` reached the Imports report in §119 and never reached Inventory, where it renders
in a table cell — so they have one home and a test that fails when a key loses its words.
*Fresh exit · N* counted the rows in view and acted on those; it acts on every unreachable
account now, over an endpoint that takes no phone list. And **B6's re-offer is reachable**:
`retry_tried` existed end to end on the server and nothing in the browser sent it — nor could it
have worked, because `preview_run` never applied it and would have minted the confirm token over
the wrong set. Also read, and not fixed: **733 sales / $429.14** where §136 counted 789 /
$459.82, because 708 of them are `source = "buyer_history"` and the connected account was
replaced on 2026-09-04. §137 — **a number the buyer already has moves on**.
Reported from a live TG-Lion batch: `👎 Number already exists` was named correctly and then
waited out — the marker is read at the *end* of the dialogue, so the run stood in
`await code_requested` for its full 90 seconds per number waiting for a code request the bot
had just refused to make (20 listens, now 2), and then took the duplicate to a settlement
door that refuses it by configuration, leaving a `needs_attention` row per number. Read as an
event now, alongside the three other refusals that arrive the same way. §136 — **the Sales toolbar**: a 24-hour window, the
account picker on the left and the period on the right, and the note under the control removed.
§135's repair is confirmed live — 789 sales, $459.82, 2 refused, 4 pending, nothing left
unreconciled. §135 — **the reconciler had lost its place and had
been reporting "nothing new" for two days**. Reported by the operator as *"Sales data are not
showing accurately — check the buyer chat history"*, and they were right: TG-Lion had answered
thirteen of the fifteen pending sales, every answer was already on record, and none had been
applied. A per-buyer cursor in `settings` held a `buyer_messages.id` that the deletion of the
previous account had left **six thousand rows past the end of the table**, so the incremental
read matched nothing for every buyer, on every run. 11 credits, 3 refusals and **130 unbooked
sales worth $85.28** were sitting unread. Fixed by marking the message rather than keeping a
cursor. §134 — **the account the app speaks through is now
chosen rather than inherited**. There has always been a default: `sellers_for` ordered by
`created_at`, so the oldest connected account read the prices, mirrored the buyer books and
sent the offers — decided by the order the operator happened to sign in. `is_default` makes it
a choice, and it is **ordering, not permission**: a paused or signed-out default is skipped by
the same rules as before and the rest still answer. The Buyers filter follows it and the sell
dialog marks it. §133 — **the Buyers toolbar down to one control** at the
operator's request: the name search, *active only* and the *Reachable through* label are gone and
the account picker stays, with the two dead filters removed rather than left as state nothing
could set. §132 — **the Telegram accounts page measured rather
than looked at**, live in the browser: the layout is sound and the feature set complete, and
four smaller things were wrong. A time in the future read as *"just now"* because
`RelativeTime` tested `now - then < 1 minute`; six pixels separated the tab strip from the
panels it labels, because one sits outside the scroll container and one inside it; three
different page widths across seven screens meant *View* shifted the content 50px; and the
card grid asked the **viewport** how wide the cards were when they live in a box 216px
narrower — a plain `2xl:grid-cols-3` put three 420px cards where the card needs 454. Profile's
tile row went too, into one header line, which is §121's own rule applied to a page with no
tabs. §131's fixes are confirmed live: `price_alerts` **2,882 → 10**, and BOT - STAR now
carries **31 country prices** where it had none. §131 — **the running app reviewed screen by screen
against the database**, and six things fixed out of it. The app works: no console errors, no
clipped layout, every headline figure reconciles. The operator's own question — *"maybe still
showing previously accounts data"* — was right: **642 of 659 sales were reconstructed from the
chat history of the Telegram account deleted on 2026-09-01**, and nothing on screen said so.
It cannot be back-attributed (the messages went with the account, and the overlap between the
810 numbers in those offers and the 195 on record is *seven*), so the Sales page now states the
composition from `sales.source` instead: *15 sold by this app · 642 read from a buyer's chat ·
1 recorded by hand*. The find that pays for itself: **BOT - STAR publishes a price list in a
fifth format nothing could read** — 35 lines, one new pattern reads all 35 — which was costing
an empty matrix column, a buyer routing could never rank, two permanent bell notices, an
`audit_events` flood that made the Activity log unreadable, **972 `price_alerts` rows in
thirty-four minutes** on their way to 41,000 a day, and real money (five Thai accounts sold at
$0.20 to TG-Lion while BOT - STAR publishes $0.32). Also: the Dashboard stopped printing
*"0/1 sold"* over a sale, one country stopped having two names, and seven imports stopped
looking like one. §130 — **a full read of the tree before starting new
work**, and one measured defect out of it: runs 6–14 handed over sixteen accounts, signed every
one of them out and booked $7.55 — and every one of those runs scores itself
`sold = 0 · earned = $0.00`, because TG-Lion's receipt has no `sold` marker and `classify()`
returned `unknown` sixteen times out of sixteen. `_handover_acknowledged` rescued every one,
which is why the money is on the books at all. The console already works around it
(`RunConsole.tsx:182`); the Dashboard does not, and reads *"0/1 sold"* about a sale. Also found:
three built endpoints with no caller in the UI, readiness having no check for *"is anything
connected that could sell this"*, a **Runs** menu three documents still promise and `7d90e19`
removed, and the test, migration and machine numbers drifted again in eight places since §118
squared them. Nothing in the app was changed. §125–§128 — **the connected-account → sales audit**,
opened from the operator's report that the Sales page was empty after swapping Telegram
accounts. It was neither a Sales-page bug nor about disconnecting: `offers.seller_account_id`
was read by two features and written by none of the selling paths, so **856 of 856 offers were
NULL**, `earned_here()` could never match, and a freshly connected account selling perfectly
would have reported $0.00 for ever. The run had always known — `SellRun.seller_account_id` is
set — and the offer beside it never copied it. Fixed at creation, with migration `e4b7a2c19f36`
recovering 21 offers and 15 sales; the 827 hand sales stay unattributed on purpose, because the
app is not in that conversation. Then the consequences: the Sales page opens on *Every sale*
with both populations counted on the control; the Buyers cards lead with the real total; and,
with a second account connected, the run finally says which account it will speak through —
`sellers_for` orders by `created_at`, so the newer account would never have sold anything and
no screen said so. §124 — **the reading half of the NewOne capture is
built**. `scripts/read_miniapp_capture.py` turns a recorded session into the observation **D20**
demands: backend host, where the credential rides, every endpoint with its payload keys and
types, and the call order — with every value redacted unless it is a short word naming a state,
because `status` is a secret to nobody and is what a rulebook is made of. Its own test found the
bug in it: the first draft showed one sample per endpoint and so dropped `paid`, the terminal
state, from an order poll that also returned `verifying`. A capture can never be committed —
`.gitignore` refuses `*.har` and `scan_secrets.py` refuses it on purpose. §123 — **NewOne cannot be automated yet, and the dry
run stopped pretending otherwise**. Ninety days of conversation with `@Virtual_Nuumberr_bot` is
`/start` and *"Choose an app below"*: it is a mini app, seeded with no dialogue on purpose
(**D20**), and **[Q13]** — the capture — is what stands between it and a normal adapter. The
live path was already refused before any row was written; the dry run was not, and walked an
empty script to an empty transcript. Pre-flight now refuses a scriptless buyer with a reason and
an alternative, as an `ABORTED` row that **B6** does not count. §122 — **the page titles removed from the headers**,
which after §121 had left a bare word in a bar of its own directly right of a rail already
showing that word, highlighted. The heading is `sr-only` rather than deleted: a screen reader
has no rail to look at and a page with no `h1` has nothing to announce. The Dashboard's search,
the only one left, widened from 214px to 294px. §121 — **the page-header summary lines removed**.
Eight of them, one per page, sixteen pixels under the heading in muted ink, which is where the
eye learns to skip a block; and a title block six hundred pixels wide was pushing the global
search into the middle of the bar. §1.4 asks a screen to state what it is showing, not to do it
in the title bar. Every fact survives where it is used -- tab counts, totals rows, outcome bars,
rail badges -- and three queries that existed only to feed those lines came out with them. The
one surviving subtitle is the connected-account breadcrumb, which is navigation. The page icon
went too -- eleven copies of the glyph the rail was already showing, selected, two hundred
pixels to the left -- and the search box now appears on the Dashboard alone, because leaving a
page is something you do from the screen you arrive at; Ctrl+K still opens the palette
anywhere. §120 — **the report stopped opening itself**. It was
throwing a dialog carrying the verdict, the counts, the health scan and the actions over a step
already carrying all four, so finishing an import began with dismissing something; §1.6 allows
that dialog *because the operator asked for it*, and unasked is the case the exception does not
cover. Two sentences that were not true went with it: "Reading the folder" over a task the
worker had not claimed — one task at a time, so an import behind eight verifications sits in
PENDING with nothing read — which is a **Queued** state now, and silence when the report cannot
be read, which is an inline warning. §119 — **the Imports page rebuilt**, and four numbers
on it corrected. The quarantine badge said 55 where the rail said 58, because it de-duplicated
by *masked* phone and three pairs in this installation collide on one; it groups by filename
stem now and both read 58. A readiness blocker rendered as the raw column name
`other_sessions`. The report headline said *Import complete* over an import that kept 5 of 62.
The per-file list said *Quarantined 0* beneath a tile reading *Refused 57*, because that list
is written by the copy and the refusals land minutes later — it says *as it arrived* now.
`POST /quarantine/resolve` existed and had no UI, so 58 numbers badged the rail with no way to
clear them. One 1,323-line file became nine, the stage is derived rather than stored, and the
step rail marks a skipped pre-scan **skipped** rather than done. Two bugs written and caught in
the same session: the page went stale while the health scan ran, and the table sized to its
content instead of filling its panel. One backend field, `ImportSummary.error`, so the list can
tell a cancelled run from a failed one. §118 — **every document squared against the build**.
Twelve sessions of shipped work had no documentation pass behind them, which is **N26** firing
again. Corrected across all fifteen files plus the README: a buyer-adapter port that was never
built, a `--safe-mode` flag that does not exist, four Settings tabs where there are three, a
worker described as 4–8 wide when it has always been serial, backups "14 daily / 8 weekly"
with two files contradicting each other, and `GET /settings` listed as unbuilt a hundred lines
below its own documentation. Test counts of 426, 477, 727 and 777 are all 1,083. Five locked
decisions (**D49**–**D53**), two findings (**N27**, **N28**), two business rules and three
runbook incidents went in. The removed dry-run ritual was still being prescribed by five
documents *and two refusal strings in the code*. §117 — TG GET's `/start` is a *reset*, and a reset
is worth doing once per conversation rather than once per number: three sold accounts opened
with the same two steps against a bot the run had already greeted, costing 2 s at best and
11 s on one of them. Both steps now carry `once_per_run`, which the interpreter skips after
the first account. It is dialogue data because the buyers differ — TG-Lion's `/sell` starts
one sale and runs every time — and skipping is safe in a specific way: a bot in the wrong
flow answers with something no marker knows, so no code is sent and no account is handed
over. §116 — **the first fully automated sale**: two
Venezuelan numbers to TG-Lion, 2 of 2 offered, 2 sold, $1.60 pending, with the transcript
reading *"the login code was already in the account's chat"* — §115's fix, working. Three
things came off watching it: the console timeline is boxed and scrolled, because a six-line
receipt pushed the table and the stop control off the window; the panel says *Signed out ·
session deleted* rather than half of it; and the hold before a code reaches the buyer has a
**0.5 s floor**, because Site Settings could take it to zero and a code handed over in the
same instant it was asked for leaves no moment to stop and does not read as a person.
§115 — **the automated run and the hand-sale read
the same login code from the same chat, and only one of them read it properly.** A run's
`read_otp` called the update listener alone, three times; the hand-sale asks the account's
own service chat first. With the account's connection resetting every few seconds the push
never arrived, so run 8 ended `otp_attempts=3, otp_received=0` while the code sat in the
chat — and the same stock sold by hand minutes later found its code instantly. The run now
reads the chat first and after every miss, and says which of three things happened when
there is genuinely no code. Nothing downstream needed changing: the receipt already holds
the account and settlement already signs it out (**D29**). Also: starting a live run is one
dialog instead of three — the *Dry run* button and the stacked confirm are gone, the typed
buyer name stays, and the Getting Started checklist lost the rehearsal step that asked for a
button the app no longer has; and the rail badge beside Inventory counts live stock instead of
offers wanting attention. §114 — **every timestamp
this API emits was the
wrong one.** `FixedWidthJSONResponse` never fired: FastAPI serialises through the
`response_model` before any response class is reached, so its `custom_encoder` only ever saw
strings. A moment on a whole second went out as `…T15:31:21Z` with the fraction dropped —
the pair that sorts backwards as text, in `/audit`, which is the failure the class was
written for. One formatter now serves both the database and the wire, declared on the field
as `schemas.Utc`, with a test sweeping every model so a new field cannot regress it.
§113 — the operator asked for two notices to be
cleared and neither could be: `quarantine_items.resolved_at` was only ever written by a later
import supplying an orphan's missing half, and a `dead` task's only exit was *retry*, which is
no exit for work that fails the same way every time. `POST /quarantine/resolve` and
`POST /tasks/{id}/dismiss` are the two answers, neither of which deletes anything or pretends
any work succeeded. Run on this machine: 296 quarantine files (144 numbers) resolved and one
dead conversation scan dismissed, 0 rows deleted, feed 6 notices → 4. §112 — the hourly exit
sweep took **6 min 18 s**,
dialling 254 exit rows for 97 accounts; a request landing inside one was answered after 7.9 s
and the blank page read as the app being broken. A number Telegram refuses leaves its exit
behind (**D41**) and nothing collected them, so two thirds of every sweep was spent on exits
carrying nothing. `proxies.retired_at` takes them out of service — not deleted: the row holds
a sealed credential and is named by offers — and attaching an account puts one straight back.
Migration `b3f7d2a19c84` retired 157 of 254 on the operator's own data. §111 — three counts in
the notification feed were
about database rows rather than about the business: **168 critical** "handed over, but still
signed in" on a machine with 97 accounts and zero sold (every one a sale reconciliation had
reconstructed from the buyer's own chat, already paid and already verified, and unclearable
because nothing sets `signed_out` on such a row); quarantine counted in files (296) beside a
rail badge counting numbers (144) about the same quarantine; and the dead-exit escalation
measured against 254 exit rows of which 157 carry nothing, so a total outage could never
read critical. The rail's amber **1** beside *Inventory* is not a count of accounts and now
says so on hover. §110 — CI's `server` job took twenty-three minutes
instead of six from the §105 push on: the patient wait in the dialogue interpreter spun in
real time against a fake that answers "nothing" at once — eleven older tests at 90 s each,
TG-Lion's `code_requested` timeout. An empty answer is now charged as the slice it stood
for, so a transport with no clock costs nothing, and a test pins that cost at zero. §109 — a
dry run said *started* and then did
nothing for fifteen minutes: `sell_run` was not in `INTERACTIVE_KINDS`, so a run the operator
was standing over queued behind an import's 32 proxy dials. Queue jump, honest toasts, a
visible "queued" strip carrying the queue depth, and a duplicate-run guard — pressing Sell
again had simply queued another. §108 — a deleted Telegram account went on
trading: its 615 sales stayed on the books (correctly — they are the ledger's fact) but
nothing could tell them from the new account's 60, because reconciliation was handed the
account whose history it read and dropped it before writing the offer. Attribution restored,
60 of 882 offers recovered from the record, and `delete_account` now clears the offer pointer
so a reused SQLite row id cannot hand one account's sales to the next. §107 — BOT - STAR read **$0.00** on the Sales
page beside two buyers with money. Not a sync bug: its 140 sales are real and its offer is on
an inline button, which is not message text, so no amount ever reaches the record. `unpriced`
now travels with every total `/sales/summary` reports and the chart says *not stated*. The
buyer-history Message column was clamped to two lines of a twelve-line balance reply. §106 — **Site Settings**: Safety, Security and
Backup are one page, and seven settings that were read once at startup from `.env` are now
changeable at runtime and stored in the `settings` table, safe mode among them. Safe
mode also left the top-of-screen banner for an indicator in the header — a standing
state is not an event — and that indicator is one click from the switch. The
pre-commit hook runs the formatter now, because the push before it went red on
`ruff format --check` and the gate sits *above* the tests — so the branch failed without a
single test having run. §105 — the first live sale, and the three doors it had to get
through. §104 — plain words on the Imports page, and the
same quarantine counted as 22 files in two places and 11 numbers in a third. §103 — the
Imports domain audited against two
real deliveries: the history row said *Imported 11* for a batch that gained zero accounts, and
a folder could be imported twice at once. §102 — BOT - STAR's 1,673 messages produced no
sales because `buyer_messages.event_kind` is a cache of the parser written once at store time
and never re-derived; re-deriving it also recovered every sale's country from its own number.
§101 — the Sales table keeps all nine of its
columns, because the five that look dead are only empty on history-imported rows; what was
actually wrong is that *Verified* showed two states over a three-state fact, and `rejected_at`
was read in three places and written in none. §100 — BOT - STAR stops being inert: its
protocol read off 1,673 real messages, a fifth price format, a dialogue, and the button press
that has to happen after the sign-out. Ninety days of the other two buyers' chats then gave
six more markers, including the seller-level ban that had been costing an offer per account.
§99 — the 90-day chat download failed for four in
five of this account's chats because a non-ASCII chat title went into a latin-1 response header;
fixed per RFC 6266 at all six download sites, with a second bug found alongside it where a
capped export kept the oldest messages instead of the newest. Earlier: §68–§71 — the import path audited end to end: five
bugs fixed, and inventory now admits only accounts Telegram accepts (**D41**); then the
inventory table itself, where the tab badges disagreed with the tabs; then the hand-sale
panel, which now says what the row already knew before the number reaches a buyer. Earlier
that day, §67 — a connected account can be deleted from its card
with everything recorded through it; every conversation exports as a workbook, CSV or JSON with
the rest of the dialog read; the drawer downloads ninety days of a chat, live; and the
conversations table holds the latest scan only — the 388 was four scans of 97).

> **This file describes the workstation it was written on.** `data/` is git-ignored — correctly,
> it holds live credentials — so the database does **not** travel between machines with the code.
> Read the machine name before acting on a number.
>
> | Machine | Stock, read from `data/app.db` | Schema |
> |---|---|---|
> | **The laptop**, `D:\Projects\TG_Sell_Automation` (`DESKTOP-IPQ2GLC`) | **reset to 0 on 2026-09-01** (§98) — no accounts, no sales, no offers, no exits, no seller connected, an uninitialised vault. The previous tree is at `data.wiped-20260901-111433/` (19 MB, 87 session files, its own key inside it). Source pairs: `D:\Telegram Accounts\Active\` — **320 `.session` files** across eight batches | `d4a7f1b60e29` — at head |
> | **Office desktop** (this one), `D:\projects\SB Pro\TG_Sell_Automation` (`DESKTOP-1USL5GS`) | **Read from the database on 2026-09-03**, not written from memory. **31 accounts** — 17 sold, 7 quarantined by a hand-recorded fate (5 *dead*, 2 *frozen*), 3 sellable, 3 unverified, 1 locked by 2FA — and **0 ready to sell**: all three sellable accounts are blocked on `alive`, from a dial that failed at 09:47–10:07 while their exits dialled reachable at 14:50. Live stock is 🇫🇯 3 · 🇸🇿 4 · 🇧🇷 4 · 🇬🇧 1 · 🇻🇪 2. **9 imports** — all seven `Active` batches plus `Two` — offered 209 pairs and admitted 31; **179 numbers (358 files) sit in quarantine**, refused by Telegram. **659 sales, $374.54**, of which **16 were sold by this app** on 2026-09-02; 827 offers stay unattributed by design. Two sellers were connected (`+8801611345818` *Md. Rakib* `@Mdrakib5561`, `+8801338141680` *Adip Mahmud* `@Apdm1`) and **both were disconnected at 15:03 on 2026-09-02**, so prices are going stale and the bell reads *No Telegram account is connected*. `config.safe_mode` is **`false`** in `settings`. Source pairs: `D:\projects\SB Pro\Telegram Accounts\Active\` — **209 `.session` files** across seven batches, which the importer cannot read as one folder (see below) | `e4b7a2c19f36` — at head, 36 revisions |
> | The older `SB Pro\TG_Sell_Automations` tree | 31 accounts, 9 alive, 21 dead, 1 sold — as of §47; retired | — |

---

## ✅ §272 and §273 verified live, four faults fixed · §274 · 2026-09-23

*Asked:* review and verify the NewOne sell pipeline and the dead-account re-import actually
work, with the browser and Telegram handed over; then fix whatever the review found.

**Verified, without spending an account.** The buyer's backend was read live with the
operator's own session — bundle still `index-CWZq3MnK.js`, `/auth` · `/me` · `/membership` ·
`/dashboard` · `/orders` matching the adapter field for field, the error envelope confirmed on
two refusals, **`permissions.add_account: true`** and **both channels joined**. §273 was proved
against real stock: three already-imported folders re-previewed as 12 × `reimport` and 14 ×
`duplicate`, and the **RE-IMPORT** pill seen on screen.

**Four faults, all fixed** (SESSION.md §274 is the record):

1. **A signed-in buyer could lose its hold on the number.** NewOne was the only buyer without
   `requires_sign_out`, so a sale whose settlement was refused put the account back in
   **sellable** stock while the buyer was signed into it — and **B6** is per buyer, so the next
   run could hand it to TG GET. Migration `c8f2a5d70b13`, the seed, and `_offer_one_miniapp`
   now reading the exchange's own `sign_out_required`.
2. **A failed re-import `rmtree`d the vault directory of the row it was refreshing** — the DB
   rolls back, the filesystem does not. The rollback now runs only for a new import.
3. **`require_phone_prefix` was read and dropped.** Now on the price row
   (`buyer_country_prices.required_prefix`, migration `d1a94e6c7b28`) and refused at
   pre-flight. For this buyer a refusal deletes the account, so this is not a cosmetic guard.
4. **The re-import audit line lost which verdict it reversed.**

**Two migrations run on the next restart.** Rehearsed on a copy of the live database; neither
enables the buyer. **A NewOne price pass is needed after the restart** to fill
`required_prefix` — until then it is `NULL` on all 705 rows, which the guard reads as *no rule*.

---

## 🔴 The whole-project read — 8 findings, **none fixed yet** · read 2026-09-23

*Asked:* "explore this full project, end to end analyze try to deeply the under stand workflows,
backend logics, find the bugs, gaps, errores, then explain me whats you found and whats you
understood also suggest me more new and advance features for this project".

A read of the tree as it stands at `753edde` — the server (56,127 lines), the web source (42,743),
the 17 docs — with every candidate fault then checked against **the live `data/app.db`** rather
than against a reading of the code. `ruff` is clean, `tsc -b --noEmit` is clean, and there are
three TODO markers in the whole of `app/`. The full suite was started and had not finished when
this was written; it is still owed (the checkpoint of that day, item 5 — `git show 03e25c0:TODO-NOW.md`).

Two of these are a shape this file has recorded before — **a column nothing writes is not a
column, it is a silent zero on two screens** (`Offer.seller_account_id`, all 856 rows NULL). These
are `Buyer.sold_rate`, read by the router and written by nobody, and `qty_wanted`, parsed, stored,
drawn on screen and asked by nothing.

- [x] **1. A re-offer to a buyer that already holds a sale row crashes the run and strands the
  account after the hand-over.** **Fixed 2026-10-20** — `services/ledger.py` books every pair's
  sale for both doors (the run's `settle` and the hand sale): a refused or pending row is
  **re-opened** for the offer that sold the number (a price difference is a `SaleAdjustment`,
  **B19**; the row's old fields go into the `settlement.sale_reopened` audit line); a **paid** row
  is refused in words, and pre-flight and the preview refuse it before a byte is sent — even under
  *Offer again* (skip kind `already_sold`). A write race is asked again once, then refused in words.
  `tests/test_one_sale_per_number_per_buyer.py` (8; 6 watched red). The original finding, as read:
  **Reproduced**, against the real fixtures:
  `(sqlite3.IntegrityError) UNIQUE constraint failed: sales.buyer_id, sales.account_phone`.
  `settlement.settle()` looks an existing sale up **by `offer_id` alone**
  (`services/settlement.py:453`) and then inserts (`:455`), but migration `b8d4f6a20c37` put a
  unique index on **`(buyer_id, account_phone)`**. A *second* offer to the same buyer for the same
  number therefore writes a second `Sale` and meets the index. `IntegrityError` is not
  `SettlementRefused`, so the run's inner handler (`services/selling.py:1528`) misses it, the outer
  `except Exception` marks the run **failed** with a SQL string as its reason, and the rest of the
  batch is never offered. There is **no `IntegrityError` handler anywhere in `app/server`**.
  *What it costs:* it fires **after** the number and the login code have gone over. The buyer holds
  the account, our session is still signed in — so nothing will be credited — the row sits
  `held · "awaiting sign-out"` for ever, and no retry can ever pass, because the index refuses it
  every time.
  *How it is reached,* both of them documented operator workflows: a refusal after the hand-over
  (sale written → `rejected_at` → set aside frozen) → the fate released → re-offered under the
  *already offered* tick (**B6**, **D90**) → it sells this time; or a `settlement.logout_failed`
  (sale written, offer `needs_attention`, *"can be settled again"*) → released → re-offered → sells.
  `preflight` has no check for an existing sale at all, and `retry_tried=True` skips **B6**'s offer
  check entirely (`services/selling.py:287`).
  *It is armed on this machine today:* **27** numbers have already been re-offered to the same
  buyer, and **7 of those pairs already carry a sale row**. It has not fired only because in all
  seven the earlier offers aborted and the *last* offer produced the sale — the safe order. Reverse
  it once and the account is gone.
  *The fix is a decision, not a patch:* look the sale up by `(buyer_id, account_phone)`, then
  either re-open the voided row (clear `rejected_at`, book the difference as a `SaleAdjustment`,
  **B19**) or refuse it as a `SettlementRefused` in words. Either way catch `IntegrityError` at the
  door and convert it — a constraint must never strand a handed-over account — and say it in
  `preflight`, **before** the number goes out.

- [x] **2. `Buyer.sold_rate` is documented in three places and computed nowhere.** **Fixed
  2026-10-20** — `pricing.refresh_sold_rates`, written hourly by the `buyer_stats` job: kept ÷
  (kept + refused + already-had) over live, non-aborted offers, shrunk toward the pooled rate
  (weight 10) (`tests/test_sold_rate_breaks_the_tie.py`). The finding:
  `routing.best_buyer` ranks on `(price_cents, sold_rate)` (`domain/routing.py:116,119`) and its
  own docstring says *"Ties break toward the better historical sold-rate: the highest advertised
  price is worthless if that buyer refuses half of what it is sent"* (`:85`). `DATABASE.md:241`
  calls it *the routing tie-break*, `:759` ranks by it, and `ARCHITECTURE.md:354` and
  `BUYERS.md:625` repeat it. It is read into the quote at `services/pricing.py:669`. **Nothing in
  the repository ever writes it**, and the live database agrees: `sold_rate` is **NULL for all four
  buyers**. So `sold_rate or 0.0` is `0.0` for every one of them, and a price tie is settled by
  list order — whichever buyer `max()` happened to reach first. The unit test
  (`test_p2_pricing_routing.py:207`) passes because it builds `BuyerQuote` by hand with hand-fed
  rates: the pure function is tested and the wiring is not.
  *The data has been in `offers` all along.* From this installation's own ledger, over offers that
  reached a buyer: tglion **0.909** (500/550), tg_get2 **0.789** (374/474), botstar **0.829**
  (145/175) — a twelve-point spread between the two main buyers, invisible to routing.

- [x] **3. `qty_wanted` is parsed, stored, shown — and never routed on.** **Fixed 2026-10-20**,
  with F5's fill — `routing.plan()` fills each buyer up to its `qty_wanted`, the rest to the
  next; the Dashboard, the Prices overview and the Sell estimate count only what would be taken
  (`tests/test_qty_wanted_is_honoured.py`). The finding: Buyers publish how many
  they want per country. It is parsed (`domain/price_parsers.py:157`), stored on
  `BuyerCountryPrice` and `BuyerPriceHistory`, and drawn on the Prices page as `×5`
  (`features/prices/BuyerPriceList.tsx:235`). `BuyerQuote` has **no quantity field at all**, so
  `routing.plan()` is `expected = price × count` (`domain/routing.py:155`).
  *Two costs:* the Sell dialog's `expected_total_cents` **over-states the money** whenever the
  buyer wants fewer than are ticked, and the plan routes **the whole of a country to one buyer**
  even where the runner-up could take the overflow at a good price. Forty Indonesian numbers
  against a buyer wanting five is thirty-five *country full* replies, learned one at a time.

- [x] **4. `proxies.breaker_open` returns a warning nobody reads.** **Fixed 2026-10-20** — the
  Sell dialog's preview asks the breaker: a dead pool is a blocker before the click, the warning
  is a warning, and a run started with one keeps it on its record
  (`tests/test_the_breaker_says_what_it_knows.py`). The finding: It computes two
  `(False, "<warning>")` cases — *"no exit has been tested with its credentials"* and *"proxy
  health has not been checked in over a day"* — under a comment that says *"never let silence read
  as consent"*. Its only caller reads the boolean and drops the string
  (`services/selling.py:1341`). The unproven-exits half **is** surfaced, by the bell
  (`services/notifications.py:533`), so this is dead code rather than a silent gap — but the
  stale-check half reaches nobody, and least of all at the moment *Sell* is pressed.

- [x] **5. `BuyerQuote.live_runs_enabled` is populated and never read.** **Deleted 2026-10-20**
  — routing is about price; the switch is enforced where a run is armed
  (`tests/test_routing_is_about_price_not_the_switch.py`). The finding: Set from the buyer row at
  `services/pricing.py:668`; `_blocked_reason` never asks. Defensible — routing is about price and
  the switch is an arming control, and `readiness.py` does not ask either, so the two agree — but
  it is an unused field on a frozen dataclass, and the next reader has to prove that on purpose.
  Read it or delete it.

- [x] **6. `reporting.decay()` loads a month of events and then queries per row.** **Fixed
  2026-10-20** — two aggregates (totals; per country through one join), the answer unchanged
  (`tests/test_decay_reads_in_one_pass.py`: 5 reads for 4 events before, 2 now). The finding: Every `VERIFIED`
  `account_event` in the window comes back as an object, and `session.get(Account, …)` runs inside
  the loop (`services/reporting.py:37`). With the verify sweep twice a day over four figures of
  stock that is tens of thousands of rows in memory and a query per distinct account. Latent, not
  live: it is reachable only from `/ops/decay`, which the web app never calls. One `join` and one
  `group_by` closes it — worth doing **before** the shelf-life work below reads the same table in
  anger.

- [x] **7. The README's test count is stale.** **Fixed 2026-10-20** — 219, the suite as it
  runs today (yesterday's refresh had set 188). The original line: `README.md:18` says **"2,105 tests across 198
  files"**; there are **207**. The same line is what that day's checkpoint, item 1 (`git show 03e25c0:TODO-NOW.md`), already owes an update to
  once the full suite has run.

- [ ] **8. Housekeeping.** `run.logs` is **18.7 MB** and `SESSION.md` is **1.4 MB**, both tracked.
  `.env` is correctly ignored and untracked — checked.

**What was put to the test and found correct**, written down so nobody re-derives it: the
`recount` / `booked_by_run` arithmetic for a refused sale (consistent through all four branches of
`refusals.apply`); the sale-before-logout ordering; the account-lease chain across `settle` and
`run_offers`, including the `finally` belt-and-braces; the two *best buyer* implementations in
`domain/routing.py` and `services/readiness.py` (they agree on active, delisted, capacity, age and
already-offered — only `live_runs_enabled` is absent from both, item 5); `app_settings`' cache
write-through (`_coerce` is idempotent and the TTL is 2 s, so neither the double-coercion nor the
moved stamp matters); `schedule_due`'s PENDING-suppression; the SSE stream's session handling
(short sessions off the loop, no held transaction); `importing.validate_source`; the order of the
host, CSRF and API-key checks in `api/deps.py`; and `buyer_history`'s read-then-insert dedupe.

**The features this read suggested** are the section immediately below — *Features the
whole-project read suggested*, filed at the operator's request on the same day. Two of them are
items 2 and 3 of this list done properly rather than merely repaired; the rest are upstream of the
selling engine, which is where the read found the money actually leaks. Nothing about any of them
is decided, and `ROADMAP.md` is where one belongs once it is.

---

## 🔵 Features the whole-project read suggested — **nothing decided** · filed 2026-09-23

*Asked:* "also tell me explain me any new features suggestion for this projects" and "also add in
todo.md files all features you suggested for this project".

Nine proposals, in the order they are worth building, each with the evidence from **this
installation's own database** that argues for it. **Nothing here is decided and none of it is
designed** — this is the case for each, not a specification. `ROADMAP.md` is where any of them
belongs once it is chosen; they are here because they were asked for here.

The ranking is not by cleverness. It is by where the money leaks, and the read found that the
largest leak is **not** in the selling engine — which is good — but **upstream of it**, in what
gets imported at all.

### Tier 1 — where the money actually is

- [ ] **F1. Source yield: score the folder, not just the import.** The app records
  `imports.source_path` and every account it produced, and never once compares them. Per delivery
  folder, from this database:

  | source folder | imports | accounts | sold | yield |
  |---|---|---|---|---|
  | `…\sessions\2Fa Accounts` | **6** | **98** | **1** | **1.0%** |
  | `…\Downloads\sf` | 1 | 18 | 0 | 0% |
  | `…\TG-Active-23-09-26-A` | 1 | 12 | 0 | 0% |
  | `…\TG-AC_2FA-15-09-2026` | 1 | 14 | 10 | **71%** |
  | `…\TG-New-system--09-22-26` | 1 | 6 | 5 | **83%** |
  | `…\TG-mornig-22-09` | 1 | 9 | 9 | **100%** |

  One folder has been imported **six times** for **one sale**, and nothing in the app has ever
  said so — so it was imported a sixth time. Two others returned 83–100%. The whole feature is one
  aggregate over `imports` × `import_items` × `accounts`, shown on the Imports screen and in the
  preview gate: *"this folder has produced 98 accounts and 1 sale across 6 imports — 1.0%. The
  last three yielded nothing."* Cheapest thing on this list and the largest single lever.

- [ ] **F2. Pre-import triage: refuse the delivery, not the account.** 1,018 accounts died
  **within a day of import** against 737 that died later, and `verify_result` across the whole
  database is **dead 1,106 · unreachable 74 · alive 73**. So the dominant cost is not stock rotting
  on the shelf — it is stock that was **already dead when it arrived**, each one still paid for
  with a vault copy, a proxy dial and a queue slot. Verify a random sample of a delivery **before**
  committing the rest: *"12 of 20 sampled are dead — this looks like the 1% folder. Import anyway?"*
  Depends on F1 for the prior, and **D41** is not weakened: Telegram still decides, this only
  decides how much to ask it.

- [ ] **F3. Sourcing: what to register next.** Buyers publish prices for **245 countries**; stock
  has ever existed in **41**. **204 priced countries have never been held.** Against a realised
  average sale of **72c**:

  | country | best | buyers pricing it | vs your average |
  |---|---|---|---|
  | 🇰🇷 KR | **280c** | 3 | **3.9×** |
  | 🇧🇭 BH | **200c** | **4** | 2.8× |
  | 🇸🇬 SG | **180c** | 3 | 2.5× |
  | 🇫🇰 FK | 1000c | 3 | 13.9× |

  FK, CK, SH, NU, AC are micro-territories where numbers are near-unobtainable, so the ranking must
  be **price × obtainability**, not price — which is why this is a screen that *proposes* and not
  a number that instructs. KR, BH and SG are ordinary countries paying multiples of what the
  current mix returns, with several buyers competing. Registration is out of scope (**ROADMAP**,
  *what should not be built*) — **telling the registrator where to point** is not.

- [ ] **F4. Expected-value routing: `price × P(accept)`, not `price`.** This is finding 2 of the
  review done properly, and it is worth more than the tie-break alone. The router maximises the
  advertised price; the money is the price **times the chance that buyer keeps it**. On this
  ledger, for the two countries with enough offers to judge:

  | country | tg_get2 | tglion | router picks | better |
  |---|---|---|---|---|
  | **gb** | 0.41 × 36c = **14.8c** | 0.33 × 40c = 13.2c | tglion (40c) | tg_get2, **+12%** |
  | **ve** | 0.76 × 83c = **63c** | 0.67 × 85c = 57c | tglion (85c) | tg_get2, **+10%** |

  It picks the **lower**-expected-value buyer in both, and `ve` is the largest country here — 222
  sales. Per-country counts are thin, so the estimate must shrink toward the buyer's global rate by
  sample size (`(sold + k·global)/(n + k)`, k≈10) rather than trusting a 3-offer country. Global
  rates are already computable: tglion **0.909**, tg_get2 **0.789**, botstar **0.829**.

### Tier 2 — closing loops the app has already half-built

- [x] **F5. Capacity-aware allocation.** **Built 2026-10-20 with finding 3** — as the estimate
  and the recommendation's detail; a run still goes to the one buyer the operator picks. Finding 3 of the review, as a feature: fill each buyer up
  to its published `qty_wanted`, then spill the rest to the next-best. Turns `plan()` from an
  argmax into a small greedy fill over sorted expected values, and makes `expected_total_cents`
  honest for the first time.

- [ ] **F6. Margin, not revenue.** `Account.cost_cents` exists, is documented *"[Q1] — null until
  the production cost is known"*, and is NULL on every row. Nothing in this app knows what an
  account **cost** — so a country selling at 30c could be loss-making and no screen could say so.
  With kookeey's proxy cost and a per-batch acquisition cost, the Sales page can show net margin
  per country, which is the number F3 should actually rank on.

- [ ] **F7. Buyer health: watch the rate, alert on the change.** TG GET has refused **96** offers
  against TG-LioN's **27**; that gap is a standing fact and not news. A *move* in it is. Track each
  buyer's rolling accept rate, refusal rate and credit latency — the latency data is already there
  (tglion averages **0.4h** to confirm, tg_get2 **0.6h** but with a **180h** tail) — and raise it
  in the bell **before** twenty offers are spent learning it. Feeds directly off F4's numbers.

### Tier 3 — engineering leverage

- [ ] **F8. Marker regression replay.** **4,306 buyer messages and 1,479 channel posts** are on
  record and every offer carries a `rules_version`. Re-classify the whole corpus on any marker or
  parser change and diff the verdicts: *"3 messages change: 2 unknown→rejected (good), 1
  sold→unknown (regression)"* — before it ships. `classify` is pure and the corpus is already in
  the database, so this is a test harness rather than a feature, and it is the highest-leverage
  test this repository does not have. **D62**, **§100** and **§207** were each a marker or an event
  kind being wrong about real stored text; each of them is a row this would have caught.

- [ ] **F9. Autopilot, propose-only first.** Every piece exists — lanes, the scheduler, readiness,
  routing, confirm tokens, per-account safe-mode windows. What is missing is a policy layer that
  reads stock, prices, capacity, F1's yields and F7's health and **proposes today's batch**. It
  must ship as a Dashboard card with a one-click confirm that mints the token, and only later
  behind a schedule. **D48** is not touched by it: the token, the buyer's live-runs switch and the
  per-account window stay exactly where they are, so the destructive path is as guarded as it is
  today. The schedule page already filed below is the natural home for the second half.

### Considered, and argued against

Two ideas that looked obvious and that **this database contradicts**. Written down so they are not
proposed again without new evidence.

- **A shelf-life / sell-before-it-rots model.** The premise is that stock decays and should be sold
  in age order. It does not, here: median time from import to quarantine is **0 days**, 58% die
  within one day and 91% within seven. That is not decay with a curve to model, it is **stock that
  arrived dead** — a supplier problem (F1, F2), not a timing problem. `reporting.decay()` already
  measures the real thing and nothing on screen reads it.
- **Price forecasting / hold-for-a-better-price.** 16,677 observations across 770 buyer × country
  series look like a forecasting problem and are not one. The spread that matters is **between
  buyers at the same moment** (Iraq: 100c, 100c, 140c, 160c across four buyers on the same day),
  which is F4's business, not **across time for one buyer**. And holding costs real money when
  most stock dies inside a week. Revisit only if F1/F2 raise the survival rate enough that holding
  is safe.

---

## ✅ The §265–§270 review — 32 findings, **all fixed** · read and fixed 2026-09-21

*Asked, of the review's findings: "fix all buggs, errors, gaps, we found recently, after fix all
must be update todo and sesiond md files".* A max-effort read of §265–§270's six web commits
(`a9069d7..69e07b0`): ten finder angles, every candidate put to a verifier (31 confirmed, 2
plausible, 1 refuted — the phone's *typing…*, which is the documented design), and a sweep for
what the first pass missed, which found nothing new. **§271 fixed all 32**; the finding-by-finding
record, with what each one cost and what was changed, is `SESSION.md` → *§271 — The §265–§270
review, and every finding fixed*. Three things worth carrying forward from it:

* **A refused sale is not booked, anywhere.** `booked_by_run` lives in `services/selling.py` and
  leaves refused sales out (**D62**); the runs board, the console, the Dashboard's last run and the
  bell all read that one definition — the bell had kept a copy of its own.
* **The ledger's four buckets are disjoint.** A blocked sale marked verified by hand is verified
  and nothing else, so *agreed* never counts it twice.
* **The sell tick is D90 as written:** Space ticks, Enter only starts, a key's repeat does nothing,
  and the tick goes whenever the run stops being ready.

- [ ] **Owed before any of it is on screen:** `npm run build` — close Chrome first on this laptop
  (the memory note) — and the app started again for the server half. Then watch a tick and a
  single Enter, a stopped run's stickers, and a Sales tile's tip on focus.

---

## 🟠 Five things off the running app · asked 2026-09-18, evening · being built in order

*Asked, from `/inventory?availability=sold`, `/sales`, `/inventory` and a live run, with the app
running and the browser handed over to check each one live: "do this right now, then go for
built others". One commit each, in this order; the rest of this file follows after them.*

- [x] **1. The Window column is a clock.** *Done — SESSION §265: `components/clock.tsx`, seen
  ticking live on :8765 (`15:36:53`, `03:35:05`).* On the Sales table, Inventory's Sold tab and the
  account drawer's sale, a sale inside the buyer's window reads `16h 4m left`, redrawn once a
  minute. **Done:** `HH:MM:SS`, each digit rolling as it changes and the seconds counting down
  every second; one shared one-second clock drives every countdown on a screen, so the table
  itself does not re-render each second; amber inside the last hour; the ended, blocked and
  overdue branches say what they said; reduced motion gets the numbers without the roll.
- [x] **2. The Sales tiles say more, and lead somewhere.** *Done — SESSION §266; pressing a tile
  still to be seen live (the browser tab was hidden and paused).* *Sales 22 · 20 confirmed*, *Verified
  $16.75 · 20 sales the buyer confirmed*, *Waiting $0.50 · 2 still inside the window*, *Refused
  $0.00 · no sale in this window was refused*: two tiles repeat one count, the total agreed is on
  none of them, the Waiting tile cannot say *when* the money lands, and a zero costs a sentence.
  **Done:** each tile opens its own slice of the table and shows that it is open; *Sales* carries
  the agreed total and a bar of verified · waiting · refused; *Verified* the share confirmed and
  the average; *Waiting* the next confirmation as a live clock and the next buyers due; *Refused*
  a plain *none* or the rate and the buyers' reasons; each against the period before it.
- [x] **3. The Note column says it short.** *Done — SESSION §267: `components/notes.ts`, seen
  live on the Dead tab.* 2,258 accounts here carry a note; 2,214 of them are
  the same 55-character sentence (*Telegram answered dead: Telegram holds no authorisation*), and
  the longest runs to 384 characters over five lines — a rebuilt sidecar's line alone is 235.
  **Done:** every line the app writes is drawn as a short dated tag — *Dead · never signed in*,
  *2FA reset → 25 Sep*, *Cleared · 3 chats*, *TG-LioN: duplicate* — with the whole sentence on
  the hover; a line the operator typed is shown as typed, two lines at most. The note itself is
  not rewritten: the edit box and the drawer still carry every word.
- [x] **4. Starting a run is one tick, not a typed name.** *Done — SESSION §268, **D90**; not
  seen live (no sellable stock to open it on).* The buyer's name typed into the dialog
  is the third of **D48**'s three acts, and it is checked only in the browser — the server's
  guards are the buyer's live-runs switch and the one-use token over exactly these numbers, and
  both stay. **Done:** a checkbox that says what it arms (*Sell N accounts to the buyer — each is
  signed out on the buyer's receipt*), unticked again whenever the buyer, the account or the set
  changes, then *Start selling*. **D90** records the change.
- [x] **6. The Inventory tabs say which one is open.** *Done — SESSION §269; the pill seen live on
  Dead, the slide still to be watched (the tab was hidden).* *Asked mid-build:* "Active Stock 0 ·
  2FA Waiting 12 · Sold 83 · Frozen 11 · Dead 2251 · Duplicate 3 · Set aside 2 · All — add all of
  them like active tab button, right now confusing which tab I am, make it more modern UI and add
  little animation". Today the open tab differs from the rest only by its ink and its count's
  tint. **Done:** every tab a button, the open one on a raised pill that slides to the tab you
  pick, the count in the tab's own tone; built before item 5 because it is small and on the
  screen the operator works in.
- [x] **5. The run console is a phone.** *Done — SESSION §270; seen live on run 37. A run in
  flight (typing, the plane moving, confetti) is still to be watched — no stock to run.* Today it is a table of stages, four boxes of state and a
  transcript of raw bot text (a TG-LioN receipt alone is six lines). **Done:** the run's accounts
  as a strip of stickers with a paper plane flying to the one in flight; the conversation drawn on
  a phone — ours on the right, the buyer's on the left, the app's own notes as small centred
  pills — every message said short (*Send the code*, *Received · $0.20 · confirms in 18h*,
  *Already has this number*) with the buyer's exact words on the hover; the login code a masked
  bubble and never the code (**D44**); a typing indicator while the buyer is thinking; a small
  celebration when a sale lands; nothing moves for anyone whose machine asks for reduced motion.

---

## 🟠 The UI gap review — twelve items · asked 2026-09-18 · being built in order

*Asked, after the design-sync pass had rendered the 73 shared components one by one and measured
them: "Contrast improve, Typography normalize, Tooltip dependency, Keyboard accessibility improve,
Form accessibility improve, Animation · Functional/UI bugs: type-to-confirm focus, toast
animation, table selection/total overlap, chart rendering · Missing features: schedule page, full
minimize-manual-work audit — all add in todo.md file then go for built, one by one built all,
need complete all."*

Each item says what is wrong, the evidence, and what **done** means. They are built in this
order: the four faults first, because each is a wrong thing on screen today; the six system items
next, because the schedule page is built out of them; then the audit, because the standing brief
below says no automation is built before the audit names where the manual work is; then the
schedule page, last and largest.

### The faults

- [x] **1. Type-to-confirm opens with focus on ✕, not on the phrase.** *Done — SESSION §245,
  and it was worse: the overlay re-ran its set-up on every render of the page behind it, so the
  space in "TG GET" pressed ✕ and closed the dialog.* `useDismiss` (`ui.tsx`)
  focuses the first focusable element after mount, which overrides the phrase field's
  `autoFocus`: every destructive confirmation costs a click into the box before the buyer's name
  can be typed. **Done:** the phrase field has focus the moment the dialog opens; a dialog with
  no `autoFocus` control still focuses its first one.
- [x] **2. Toasts arrive with no motion.** *Done — SESSION §246.* `toast.tsx` puts `toast-in` on every card and
  `styles.css` never defines it. **Done:** a toast slides in once from the right, and the reduced
  motion rule stops it.
- [x] **3. The selection bar can cover the totals row.** *Done — SESSION §247; it covered the
  `footer` strip too.* `DataTable`'s `tfoot` is
  `sticky bottom-0` and the selection bar floats `absolute bottom-4` over the same edge. No screen
  combines them today; the first Sales screen with row selection would hide its sum. **Done:**
  with rows ticked, the totals row stays readable.
- [x] **4. Three chart faults.** *Done — SESSION §248; the clipped label had a deeper cause: two
  lines on one chart anchored every arrow to the line added last.* `AreaLine` and `Sparkline` smooth with a flat tangent at every
  point, so a steady rise draws as a row of waves — the opposite of what the comment above
  `smooth()` promises; `HBars` draws a 2% sliver for a zero or an unknown, so *no buyer* still
  gets a bar; `PriceChart` clips its marker labels against the top of the pane. **Done:** a
  monotone curve that follows the data, no bar where there is no value, labels inside the pane.

### The system

- [x] **5. Contrast.** *Done — SESSION §249: 104 of 104 token pairs pass, and six
  opacity-dimmed texts that no token could have saved.* `--c-faint` measures 2.89–3.22:1 on the light surfaces and 4.15–4.42:1 on
  the dark ones; WCAG AA for text is 4.5:1, and the token is used **395 times**, mostly for hints
  and meta at 10.5–11.5px. **Done:** every text token passes AA on every surface it is drawn on,
  in both themes, measured and written down beside the tokens.
- [x] **6. Typography.** *Done — SESSION §250: eleven named steps, and a `Row` that wraps a
  value instead of cutting it, because the check that compared the two builds found a buyer
  card cutting four facts at 1280px.* **23** pixel sizes written in by hand, 8.5px to 40px, **120 uses under
  11px**, and no named scale; the scale `ui.tsx` documents says the page title is 15px, and it is
  13.5px. **Done:** a named scale in `@theme`, every size in `src/` on it, nothing smaller than
  10px, and the documented scale is the real one.
- [x] **7. Tooltips.** *Done — SESSION §251. The count was 190, not 370: the other 180 are
  component props named `title` that are headings. A second check found 18 controls whose only
  name had been their title, and named them.* **370** native `title` attributes, several of them carrying the only
  statement of a fact — why a menu item is disabled, what a sale state means, when a window
  closes. Native tooltips are slow, unstyled, and unreachable from the keyboard or a touch
  screen; there is no tooltip component. **Done:** a `Tooltip` that opens on hover *and* focus,
  closes on Escape and describes its trigger (`aria-describedby`); every `title` that carries
  something a person needs moves to it.
- [x] **8. Keyboard.** *Done — SESSION §252: tabs a tablist, segments a radiogroup, menus
  worked by the arrows with the focus handed back, two dropdowns that were never menus made
  labelled dialogs, copy buttons shown on focus and on touch.* `Tabs` have no `tablist`/`tab` roles and no arrow keys; menus say
  `role="menu"` but hold no `menuitem`s and ignore the arrows; the copy buttons in the number,
  value and country cells are `opacity-0` until hovered, so keyboard focus lands on nothing
  visible. **Done:** arrows (and Home/End) move through tabs, segments and menus, and whatever has
  focus can be seen.
- [x] **9. Forms.** *Done — SESSION §253: `Field` wires its control by id, errors mark it and
  are announced; the 30 controls the accessibility tree found with no name at HEAD are named.*
  A `Field` error colours its sentence and not the control; **one**
  `aria-invalid` in the app across **67** raw form controls; the hint and the error are not tied
  to the control they describe. **Done:** `Field` wires its label, hint and error to its control
  by id, an error marks the control (`aria-invalid` and the bad rule), and the app's fields use it.
- [x] **10. Motion.** *Done — SESSION §254: every screen opens with no entrance (the Dashboard
  played 22); live lists move only for what arrives; charts draw in when what they show changes.*
  Every `Panel` and every `Stat` plays `rise` on every mount, so every page
  load animates every panel on it — motion by default rather than by purpose. **Done:** motion is
  opt-in, and a screen has at most one entrance.

### Missing

- [x] **11. The minimise-manual-work audit.** *Done — SESSION §255: `docs/MANUAL-WORK.md`. Ten
  findings ranked; its follow-ups are the list below this section.* The standing brief below, done: measured against
  the code and this installation's own data, where the manual work actually is, ranked, and what
  to do about each — which of it is safe to automate, and which genuinely needs a person.
- [ ] **12. The schedule page.** **Deferred by the operator to the end of the project
  (2026-09-18), and still blocked on a decision (MANUAL-WORK.md item 2):** the vault
  locks when the last session ends, so a plan cannot fire unattended. The operator chooses how
  long the vault stays open before this is built. *(`sell_runs.sold` is kept up to date since
  §257, so the page's *sold today* can read it — or `booked_by_run`, which counts the
  hand-overs.)* The note below, built to the shape it settles: consent moved
  earlier and bounded, a mandatory floor price, armed by one named tick (**D90**), every guard a
  manual run checks re-checked at fire time and the confirm token minted then, one line per plan
  saying why it will or will not fire, sold-today against the cap, the last fire linked to its
  run, and a kill switch.

### Follow-ups from the audit (`docs/MANUAL-WORK.md`, §255)

- [ ] **The vault's lifetime — the operator's decision** (item 2): open for the life of the
  process, tied to a signed-in person (today), or unlocked by the Windows account at start-up.
- [x] **`sell_runs.sold` counts nothing** — *done, §257.* It counted, once, when the run ended,
  and TG-LioN credits eighteen hours later. Reconciliation now recounts a finished run whenever a
  buyer's later word lands on one of its offers, the run's closing block and the startup recovery
  count the same way (`selling.recount`), and migration `473c16eecb5b` recounted the rows
  already written: on this laptop 15 of 35, `sold` across the runs **3 → 32**, `earned_cents`
  **$0.00 → $23.85**.
- [x] **Unreachable accounts** (item 3) — *done, §260, D88*. A streak on the account
  (`unreachable_since/attempts/last_at`, migration `6e2156a08d53`), the hourly `unreachable_sweep`
  (a fresh exit and a re-verify at 1 h, 3 h, 6 h, 12 h, then daily, for 14 days), and one proposal
  after 7 days and 3 real attempts — a banner on Inventory, a notice in the bell, one button that
  checks every number again. Rehearsed on the laptop's data: 89 streaks, 87 retried, 0 proposed
  yet (all 86 at *unknown* were already marked dead by hand; the ladder can only put them back).
- [x] **The hand-sale drawer reserves on opening** (item 4) — *already done by §221* on
  2026-09-15, before the audit ran: the drawer reserves at the first committing step
  (`ensureReserved`). The audit's 25 openings are the pre-fix ones §221 counted (§256).
- [x] **Clearing and password resets as per-buyer policies** (items 5 and 6). *Password resets
  are already the policy* — the hourly `twofa_sweep` since §222, behind *Clear cloud passwords
  automatically*; all five hand resets on the laptop predate it (§256). *Clearing — done, §261,
  D89*: one installation-wide switch, off, not per buyer (the cleared accounts that sold went to
  all three buyers, and a clear has to happen before any buyer is known); on, the ten-minute
  `clear_sweep` clears new stock and nothing goes out before its clear has run.
- [x] **Price drops that can never close** (item 7) — *done, §259*. A `price_drop` closes when
  the price is back at or above where it fell from, a `short_list` when a whole list arrives, and
  marking the bell's notice read acknowledges the alerts it stands for (`POST
  /prices/alerts:ack`; the notice carries `alert_ids`). `NoticeOut` also declares `phones`, which
  every response had been dropping.
- [ ] **Ask the operator** why 282 dead accounts were set aside on 2026-09-15 (item 8).
- [x] Small: the menus still offer a reset or a sign-out on a frozen account (item 9); treat
  *no API credentials* as a verdict and keep *Scan again* off those rows (item 10) — *done,
  §258*. Refused at the door with a sentence (`account.frozen`, `account.undialable`), greyed
  with the reason in the menus and the drawer, and a clear that meets Telegram's freeze files
  it (five on the laptop had been recorded *incomplete*). The verification answers `undialable`
  instead of failing three times; *Scan again*, *Verify now*, *Fresh exit* leave such rows out.

---

## ✅ The §239–§243 review — 15 findings, **all fixed** · read and fixed 2026-09-18

A ten-angle read of the shipped tree (`305430f`), verified a second time against the source,
every `file:line` re-checked by hand. Fifteen findings — five of them able to send a number
somewhere wrong — plus six smaller items. **§244 closed all twenty-one**; the finding-by-finding
record, with what each one cost and what was changed, is `SESSION.md` → *§244 — The §239–§243
review, fixed*. Three things worth carrying forward from it:

* **Two facts were sharing columns with two other facts**, and in both cases either write could
  destroy the other. Migration `c3f7a1e94b26` separates them: `accounts.twofa_wall` (the
  registrator's password wall, which is deliberately *not* `twofa_present`, because that flag is
  what `cloud_password_gap` is built from and everything reading the gap offers a reset a session
  that never signed in cannot ask for) and `country_capacity.closed_at`/`closed_note` with a
  nullable `last_full_at` (the operator's close, which no longer writes the price sync's three).
* **An absent fact and a failed read are not the same fact.** `ServiceChatState.unreadable`
  exists because `[]` was standing for both, and a run ended on it.
* **A break taken before a hand-over is not the same break taken after one.** `code_never_came`
  was reusing `no_code_is_coming`'s, and the buyer's late verdict was landing on the next number.

### Checked in the same read, and clean — do not re-spend the effort

The Alembic chain has a single head (`b8e1d5c2f7a4` then, `c3f7a1e94b26` now; 60 files, no branch
points, no dangling `down_revision`); `_full_pairs`/`eligible`'s set→dict change is key-membership
only with no external caller; `ImportItem.phone == Account.phone` (both `cand.phone`), so
`items.get(account.phone)` matches; `buyers_left_for` returns keys, so `Buyer.key.in_(left)` is
right and `display_name` is non-nullable; `session.get(CountryCapacity, (buyer.id, iso))` matches
the declared PK order at all four call sites; the TanStack keys `["prices"]`/`["sell-overview"]`
match exactly; `set_aside` is plumbed end to end and `total == ready + in_flight + set_aside +
Σblockers` holds; no CLAUDE.md exists anywhere in the governing chain; both enforced ruff gates
pass clean.

---

## 🔵 A schedule page — asked for by hand, 2026-09-11 · **a note, nothing decided**

*Asked: "in sidebar i need a new page like schedule or task this type — from page user set the
time and amount of number then our system automatically start selling that time. also user can
set conditions type like the selected country price is more then price or equal, then our system
automatically start selling." The operator's own words, and their own framing: **"i just share
with you my thought, now explore, research and analyze"** — so this is research, kept for a
decision that has not been made. **Nothing here is agreed and nothing is built.***

### What decides the whole design, before any of the rest matters

Every live run passes three deliberate acts (**D48**): the buyer's `live_runs_enabled` switch,
a **confirm token** — an HMAC over the exact account set, `CONFIRM_TTL` **5 minutes**, single
use, verified inside `run_offers` against the set `eligible()` actually takes (**B15**) — and
the buyer's name typed into the modal. They exist because a sale is irreversible: the account
is signed out and handed to somebody else.

A schedule removes the person from the moment of the sale, so the design question is not *where
to store a time*. It is **what stands in for the person at that moment.**

The shape that does not weaken anything: **consent moves earlier and becomes bounded.** Not
"I confirm these eight numbers now" but "for the next fourteen days, up to twenty a day, to
TG GET, never below $1.00." The server then **mints the confirm token at fire time, against the
plan's own bounds, and spends it through the same code path** — nothing is bypassed, and
`run_offers` is not touched. The plan *is* the confirmation, so it has to carry what the modal
carries: a named buyer, a bounded set, and one deliberate act to arm it. A token cannot simply
be minted in advance; five minutes is the whole of its life, and the eligible set will have
moved by the time any schedule fires.

### What this installation's own data says (read 2026-09-11)

* **The strongest trigger is not time or price — it is capacity.** TG-LioN has **25 countries
  full right now**, every one of them reopening at **07:08Z on the 12th**, and *nothing in the
  app acts on that*: `reopen_after_at` is read as a filter by `eligible`, `readiness` and
  `pricing` and by nothing else. When it lapses the country quietly becomes sellable again and
  waits to be noticed. There is no job for it — the fourteen scheduled kinds are listed in
  `jobs.py` and none of them is about capacity.
* **Selling only happens while the operator is awake.** All 32 app-made sales landed between
  **07:00 and 13:00Z** — 13:00 to 19:00 local. The value of a schedule is the other eighteen
  hours.
* **Prices move constantly**: 1,228 `buyer_price_history` rows on the 10th, 3,457 on the 7th. A
  bare *price ≥ X* condition fires far more often than anyone wants it to. It needs a floor and
  a cooldown, not a threshold.
* **Runs serialise.** One connected Telegram account, and `sellers_running` refuses a second
  live run on the same one, so plans must **queue** rather than fail.

### The shape, if it is built

**One object, three triggers.** The operator asked for two things; they are the same object.
Do not build two features, and do not build a condition language — `ROADMAP.md`'s *What should
NOT be built* is right about this kind of machinery.

| Trigger | Reads |
|---|---|
| **At a time** — daily, or on chosen days | the clock |
| **When a country reopens** — a buyer's capacity lapses | `country_capacity.reopen_after_at` |
| **When the price is at or above X** | `buyer_country_prices` |

All three then do one thing: pick stock → offer to the buyer → stop at a cap.

**A plan carries:** buyer · countries (optional) · **a floor price, mandatory** · how many per
fire · a total cap · an expiry · which connected account talks.

**Arming is the deliberate act** — one tick naming the buyer and the bounds, as the run modal
asks for it since **D90**.

**At fire time** the server re-checks every guard a manual run checks and refuses on any of:
a price older than `DEFAULT_MAX_AGE` (6h — the limit routing already enforces), an
unacknowledged `price_drop` alert standing for that country, the proxy breaker open, the seller
account busy, `live_runs_enabled` off.

**The page has to say why a plan will or will not fire**, one line each, the way Inventory's
*Ready* column names its blocker — otherwise it is a black box holding the one irreversible
action in the app. Plus a visible kill switch, sold-today against cap, and the last fire linked
to its run.

### Three objections to settle before any of this is built

1. **There is nothing to sell.** 1 sellable account, 5 live, 2,225 set aside. A scheduler built
   today would sit idle. The bottleneck is stock quality — the 09 Sept delivery came back 1,484
   dead of 1,533 — and a schedule does not touch it.
2. **A floor price cannot be optional.** The entire premise is that nobody is watching. Without
   one, a price fall at 03:00 sells the shelf at $0.10.
3. **The operator is asleep when it fails.** `services/notifications` is an in-app feed. A plan
   that stalls at 03:00 is found at 13:00. Either plans stay small and conservative, or reaching
   a sleeping person is a separate problem to solve first.

**If it is built, the order is: reopen first** — it has a concrete job waiting tomorrow morning
— then time, then price-threshold last, because that one needs the most tuning not to be noise.

---

## 🔵 Standing brief — minimise the manual work · asked 2026-09-15

*The operator's words, kept because every automation decision below is measured against them.*

> Redesign and optimize the UI/UX so that the **amount of manual work required from the user is
> minimized as much as technically possible**. The system should **automate as much of the
> complete workflow as reasonably possible**, while keeping the experience simple, clear,
> reliable, and scalable.
>
> * Minimise unnecessary clicks, inputs, selections, confirmations and repetitive actions.
> * Automatically handle tasks that can be safely determined or executed by the system.
> * Use intelligent defaults; pre-fill or pre-select whenever the system has enough information.
> * Validate inputs before allowing an action to proceed.
> * Prevent invalid, conflicting, duplicate or potentially destructive actions wherever possible.
> * Guide the user toward the correct action instead of relying on them to understand complex
>   system logic.
> * Clearly distinguish what is safe to automate from what genuinely requires confirmation.
> * Eliminate repetitive workflows by reusing existing configuration, saved preferences,
>   previous selections and available system data.
> * Provide clear status, progress, warnings, confirmations and concise errors.
> * Recover automatically from errors where possible instead of making the user troubleshoot.
> * Make destructive or irreversible actions hard to trigger accidentally, and confirm only
>   where the confirmation earns its friction.
> * Avoid popups, dialogs, forms and confirmation steps that add friction without safety.
> * Automation must never compromise security, permissions, data integrity or user control.
>
> **The user should only need to make decisions that genuinely require human input.**
>
> Inspect the existing architecture, workflows, UI components, backend logic and current user
> interactions first; identify where manual work, unnecessary clicks, repetitive actions,
> confusing decisions and potential mistakes occur. Then propose and implement the most
> practical, scalable, secure and maintainable improvements without breaking what works.
>
> **Do not add automation simply for the sake of automation.** Every automated behaviour needs a
> clear purpose, predictable behaviour, proper validation, safe failure handling and an obvious
> UI state.

**The first instance of it is already done** — §220's dateless *Waiting* fate (**D81**). A
one-click button wrote a state the operator could not see, could not act on and could not undo,
and the fix was an intelligent default rather than a new form to fill in. That is the shape the
rest of this work should take.

**Status:** audit not yet written. Nothing here is to be built before the audit names where the
manual work actually is, measured against the running app and the real data.

## 🧭 The build sequence — what to do next, in order

*Written 2026-09-07, 22:00 local, at the operator's request: "the rest of the task or phase
need complete write in todo with build workflow sequence". Each phase below is one commit.
Do them in order — the earlier ones are money and safety, the later ones are comfort.*

**The sequence every phase follows** (this repository's own rhythm, not a new rule):

```
1. read      the code the change touches, and the docs section that describes it
2. write     a failing test first, where the bug is behavioural
3. change    the code — the smallest edit that makes the test pass
4. verify    .venv/Scripts/python -m pytest -q                (~9 min, 1,544 tests)
             .venv/Scripts/python -m ruff check app/ tests/
             .venv/Scripts/python -m ruff format --check app/ tests/
             .venv/Scripts/python scripts/scan_secrets.py
             (web change only) cd app/web && npx tsc -b --noEmit && npm run build
5. record    SESSION.md   — a new section: asked / what was wrong / the fix / verified / left open
             docs/TODO.md — tick what closed, add what the work opened
             todo.md      — the live checkpoint at its top, saved after every step
6. commit    locally, house style, one phase per commit
```

> **Close Chrome before `npm run build`** — 8 GB, and Node cannot allocate a heap with the
> browser open (§164). The Python gates are fine with it open.

---

### Phase 0 — the session path the database brought from another machine

> **Done 2026-09-08** — 0.1 in SESSION §189, 0.2 in §193.

*Found 2026-09-08 while reading the handover, and done ahead of Phase 1 because Phase 1 cannot
be verified behind it. Full entry: `SESSION.md` §189.*

`data/` is git-ignored and is carried between machines by hand. `seller_accounts.session_path`
is **absolute**, and is written on whichever machine signed the account in — so a database
moved from `D:\Projects\SB Pro\...` to `D:\SB Projects\...` made **every** price pass fail
`unable to open database file`, fifty times in one evening, while the session file sat in this
machine's own vault the whole time. Three call sites in `app/server/services/price_sync.py`
trusted the column. Everything else in the codebase already derives the path — which is exactly
why `seller_health`, `sync_buyer_history` and `seller_conversations` kept working while
`price_sync` alone failed.

- [x] **0.1 The three price paths derive the session file.** `sync_all`, `sync_buyer_books` and
      `sync_one` open `seller_session_path(phone)`, as `sellers.py` already did at each of its
      own three call sites; the three now-unused local `from pathlib import Path` imports came
      out with them.
      Tests: `tests/test_a_session_path_from_another_machine_is_not_used.py` — four, **all four
      failing on the old code**, including a NULL column degrading to `Path("")`, the working
      directory. The existing suite could not have caught this: `FakeGateway.seller_session`
      drops its `session_path` argument and every test seeds the column with the literal
      `"ignored-by-the-fake.session"`, so the new tests subclass the fake to record the path it
      is actually asked for.
- [x] **0.2 `accounts.vault_path` carries the same stale path** on all 226 rows of this
      database. **Cosmetic, not broken**: its only readers are the account-detail response and
      the importer that writes it, and every real file access derives through
      `vault.session_path(phone)`. It shows a wrong path on one screen. Worth one line the next
      time that screen is touched.

---

### Phase 1 — BOT - STAR: the price is on the button, and the list is on the channel

> **Done 2026-09-08** — SESSION §191. Migration `a7c3e5b91d24` adds `buyer_messages.buttons`; the parser, the record, reconciliation and the hourly run all carry them. 1.5 needed no bespoke UI for the material part (*never priced* and the *Not stated* filter are both derived), and its one card sentence is batched with Phase 5 so the browser closes for `npm run build` once.

*Asked by the operator on 2026-09-07: "for get price update for this BOT - STAR @STTAR1_BOT —
every hour we sent this bot /cap for price list, today saw this not working … how to show the
data of this bot [on /sales] … every number sold to that each number sold price".*

**What the record says** (read from `data/app.db`; 1,821 messages of that chat are on record):

| | |
|---|---|
| `/cap` sent | **91 times** since 2026-08-10 |
| `/cap` answered | **once** — the first ask, 2026-08-10 13:58:34Z. **Ninety asks since have had no reply at all** |
| Today | 3 price syncs marked FAILED, all of them `botstar: no reply to /cap` |
| Its channel | **works**: 677 posts on record, **59 countries priced**, last read 15:10:00Z |
| Its sales | **144 — every one `price_source = "unstated"`, $0.00** |

So this did not break today. It broke on 10 August, and nothing said so, because the channel
kept the prices flowing while the failed-run counter climbed quietly.

**Why the sales have no price.** The bot never states an amount in text. Its receipt is
`🇹🇭 Account +66… received!` and the offer is the label of the **inline button** underneath
(`You will get 0.32$`); its credit is `🎉 Congratulations, number +66… confirmed`, with no
figure in it. The gateway *does* read button labels — `_to_message` fills `Message.buttons`
and `history()` returns them — and `store_buyer_messages` **drops them**, because
`buyer_messages` has no column to put them in. The money was on the wire and the record threw
it away.

- [x] **1.1 The price on the button reaches the record.**
      - migration: `buyer_messages.buttons` (JSON, nullable), revising `f3a8b2c9d4e1`
      - `models.BuyerMessage.buttons`
      - `buyer_history.store_buyer_messages`: store `message.buttons`; on a re-read, fill in
        the buttons a stored row does not have yet and re-annotate it, clearing
        `reconciled_at` when the meaning changed — the same shape as the D62 edit path
      - `buyer_history._as_messages`: carry buttons through the backfill
      - `domain/buyer_messages.parse_event(text, buttons=())`: a BOT - STAR receipt reads
        `You will get 0.32$` out of the buttons into `price_cents`. It is a **quote**, not a
        credit — the RECEIVED branch already puts it on `offer.quoted_price_cents`
      - `reconciliation`: `Dated` carries the buttons, and `reconcile_from_record` passes
        `row.buttons`
      - tests: a receipt whose button carries the offer produces a RECEIVED event with that
        price; a stored row that gains buttons on a re-read is re-annotated
- [x] **1.2 A confirmed sale with no stated amount is booked at the buyer's own quote.**
      The SOLD branch of `_apply` books `price_cents = 0, price_source = "unstated"` when the
      credit names no figure. Where the offer holds a quote **captured from that buyer's own
      receipt for that number**, book that instead, as `price_source = "button"` — a new and
      visibly distinct source. Never from the price list: a quote today is not what a buyer
      paid three weeks ago, and that rule stays.
      - the 144 sales already on record keep `unstated` until their receipt comes back with
        its button. The five-minute top-up re-reads the last ~50 messages, so recent ones fill
        in by themselves; the older ones need **1.4**
      - tests: a receipt-and-confirmation pair books the sale at the button's price with
        `price_source = "button"`; a confirmation with no quote anywhere still books
        `unstated`, never a zero that reads as *nothing*
- [x] **1.3 A bot that stopped answering is not a failed sync every hour.**
      `_ask` puts *no reply* into `report.errors`, and any error marks the whole run FAILED
      even when three other buyers updated. For a buyer whose prices are arriving from an
      active channel, *no reply to the price command* is a **skip** with a plain sentence and
      a single deduped `PriceAlert` (`code = "no_reply"`) — not an hourly failure. It retires
      itself the moment the bot answers again, the way `parse_failed` already does.
      - tests: a buyer with a live channel whose bot says nothing leaves the run COMPLETED and
        raises exactly one alert across three passes; a buyer with **no** channel still fails
- [x] **1.4 Re-read one chat in full** (only if 1.2 leaves too much on the table).
      A `seller_history_sync` variant that ignores `min_id` for one peer and pages the whole
      ninety-day window, so historical receipts gain their buttons and their sales gain their
      prices. One full read per buyer; worth it once.
- [x] **1.5 Say it on the screens.** On `/sales`, BOT - STAR's rows stop reading `—` and carry
      the button's figure; the *Not stated* filter and the Buyers card's *never priced* become
      accurate on their own. On `/buyers`, the BOT - STAR card should say where its prices come
      from (its channel) and that its bot has not answered since 10 August.

---

### Phase 2 — the money the ledger reports wrongly

> **Done 2026-09-08** — SESSION §192. Migration `b8d4f6a20c37` makes `(buyer_id, account_phone)` unique on `sales`, rehearsed against the operator's own 904 sales first: **0 duplicate groups**, so it applies with no repair step.

- [x] **2.1** Exclude `rejected_at` sales from `reporting.dashboard` and
      `BuyerOut.revenue_cents`. *Small.* (Detail in the audit section below.)
- [x] **2.2** `refusals.apply` may only rewrite the offer while its sale is unverified; mirror
      the guard in `selling._read_back`. *Small.*
- [x] **2.3** Time-aware reconciliation: choose the offer and the sale by proximity to the
      message's own timestamp, refuse to mark SOLD an account imported *after* it, and add a
      unique index on `(buyer_id, account_phone)` with a guard in settlement and in manual
      sales. *Medium — a migration, and a rehearsal on a copy of the database first.*

### Phase 3 — prices that do not lie

> **Done 2026-09-08** — all three. Migration `c1a7e3f95b62` gives a channel somewhere to record why it could not be read and when to try again.
>
> **3.1 and 3.2** — SESSION §192. The floor on 3.2's guard was found by the suite: the first version broke three delisting tests, because a buyer publishing two countries and dropping one is ordinary trading. It applies to lists of ten or more only.

- [x] **3.1** Make **D26** real: never let an older observation overwrite a newer one, keep the
      bot's list authoritative inside its refresh window, and dedup open `price_drop` alerts
      per buyer and country. *Medium.*
- [x] **3.2** `_ask` collects every message the bot sends in a short quiet period, and refuses
      `full_list` when a reply is much shorter than the last one. *Small.*
- [x] **3.3** Per-channel back-off and a notice for a private or unreachable channel; map
      `ChannelPrivateError` in `history()` as `read()` already does; a failed channel is a
      partial result, not a failed run. *Medium.*

### Phase 4 — the worker and the session files

> **Done 2026-09-08** — SESSION §193. **4.1 ships in half, on purpose.** `worker._run` calls `asyncio.run(func(payload))`, so every task gets a new event loop which is closed when the task ends, and a Telethon client belongs to the loop that made it — a long-lived client needs the worker on a single persistent loop first, which is a bigger change than this phase and sits in the component §187 just stabilised. What ships is the **lock**, which removes the corruption risk; the churn it leaves is a cost, not a hazard. **The long-lived client is still open work** and is filed below.

- [x] **4.1** One long-lived Telethon client per connected account, behind a lock, instead of a
      fresh client per pass. Removes the churn and the last session-file race. *Large — the
      other half of §187.*
- [x] **4.2** Persist flood waits in the price path to `cooldown_until`, and set
      `flood_sleep_threshold=0` so a wait never blocks the worker. *Small.*

### Phase 5 — the screens

> **Done 2026-09-08** — SESSION §193. Verified with `tsc -b --noEmit` and `vite build`; there is no frontend test framework in this project, so those two are the gate, exactly as CI runs them.

- [x] **5.1** A way to mark quarantine seen — mount `QuarantinePanel`, or put the action on the
      Refused tab. Today that badge can never clear. *Small.*
- [x] **5.2** Lock the buyer select once a hand sale is reserved. *Small.*
- [x] **5.3** Treat `paused` as live in the run console's poll and its Stop button. *Small.*
- [x] **5.4** Put `activeOnly` in the `["buyers"]` cache key. *Small.*
- [x] **5.5** Page the Sales table on the server; compute the tiles from the summary. *Medium.*
- [x] **5.6** Focus trap and focus restore in `Modal`/`Drawer`; suspend the table hotkeys while
      an overlay is open. *Medium.*

### Phase 6 — retention and noise

> **Done 2026-09-08** — SESSION §193. Migration `d2f8b6c41e93`. The daily heartbeat is what makes the bounded lookback in `moves()` safe: without a row for an unmoved price, a chart cannot tell *unchanged* from *unobserved*.

- [x] **6.1** Call `sync_runs.prune`; write a `buyer_price_history` row only when something
      moved, plus a daily heartbeat row; index and bound `moves()`. *Small.*

### Phase 7 — the security leftovers (after §186)

> **Done 2026-09-08** — SESSION §193. Two decisions worth reading before the code: **7.1** deletes `allow_remote` rather than gating it, because there is nothing to gate it on; and **7.2** adds a passphrase-only recovery wrap, which makes backups restorable and means **a copied database is now only as strong as the passphrase**. That trade-off is stated in the code and in §193 rather than buried.

- [x] **7.1** Gate `allow_remote` on TLS, or delete the flag.
- [x] **7.2** A passphrase-only recovery wrap of the DEK, so a backup can be restored on
      another machine; and log the keyring-pepper fallback at error level.
- [x] **7.3** A nonce on the confirm token, so `API.md`'s "single use" becomes true.
- [x] **7.4** Stop one browser's failed sign-ins from locking every browser on this PC.

### Standing, and not code

- [x] **The kookeey exits are fine, and always were.** This line used to read *"the identity in
      `.env` is the pre-rotation one — 208 of 222 exits answer `auth_failed`"*. It was wrong, and
      §190 said why: the **probe** dialled the raw `KOOKEEY_AUTHPWD-…` template while the
      application resolved it, so the sweep wrote `auth_failed` onto exits it would have reached.
      Proven on the second machine 2026-09-08 (§194): **76 of 77 exits in service read
      `reachable`**, one `auth_failed`, and the verify log says it in words — *"the exit is fine
      (gate.kookeey.info:1000 answered in 337 ms) — Telegram did not finish the sign-in within
      45s"*. **The proxies are not what blocks selling.** What an unreachable number now means is
      what the operator always said it meant: sold, banned, frozen or 2FA-locked at Telegram.
- [!] **Purge the two leaked secrets from git history.** The section below has the procedure.
- [x] **The vault passphrase was rotated** on 2026-09-07 at 23:23 — it had been lost
      (`vault.unlock_failed` at 23:11), and `scripts/rekey_vault.py` minted a new DEK and
      repaired `accounts.api_hash_enc` and `proxies.password_enc` from the plaintext sidecars.
      The script is **tracked** since `7665d9b` — it names no secret and takes the passphrase as
      an argument, and the installation it rescued is reason enough to keep it.

---

## 🟠 From the four audits (2026-09-07) — five left of nineteen

*Four read-only audits ran against the tree on the evening of 2026-09-07: auth and secrets, the
price/buyer-record/reconciliation services, the React frontend, and the worker. Two were closed
the same night (§186, §187). **The build sequence closed fourteen more** — §191, §192 and §193 —
and this section was left ticked open until §194 read it back against the code. What is below is
what is genuinely still open, worst first. Every one was confirmed in the source, twice.*

**Closed by the build sequence** — detail in `SESSION.md`, not repeated here:

| Finding | Where it was fixed |
|---|---|
| Refused sales counted as money earned | 2.1 · §192 — `reporting.dashboard` and `BuyerOut` filter `rejected_at` |
| Reconciliation blind to time | 2.3 · §192 — migration `b8d4f6a20c37`, unique `(buyer_id, account_phone)` |
| A refusal rewrites the offer after the money landed | 2.2 · §192 |
| A price flips twice an hour, alert re-raised every hour | 3.1 · §192 — **D26** is real now |
| The bot's whole list read from one message | 3.2 · §192 — a quiet period, and a short-reply floor |
| A private channel fails every minute with no back-off | 3.3 · §192 — migration `c1a7e3f95b62` |
| Flood waits stall the worker | 4.2 · §193 — `flood_sleep_threshold=0`, wait persisted to `cooldown_until` |
| `sync_runs.prune` has no caller | 6.1 · §193 — called, plus a daily price heartbeat and migration `d2f8b6c41e93` |
| Quarantine can never be marked seen | 5.1 · §193 — the action is on the *Refused* tab, by verdict |
| A hand sale can be booked to the wrong buyer | 5.2 · §193 |
| A paused run freezes the console | 5.3 · §193 |
| One cache key serves three buyer queries | 5.4 · §193 |
| Sales loads the whole ledger into the browser | 5.5 · §193 — the summary answers every tile |
| Modal and Drawer have no focus trap | 5.6 · §193 — with the table's hotkeys suspended |

**Still open — money and the worker**

- [ ] **A duplicate refusal names no number, so it is read and dropped.** BOT - STAR answers a
      number it already holds with `⚠️ ⚠️ Error, the number is already registered.` — which
      `parse_event` reads as `duplicate` and which carries **no phone**, because the number is
      only in the *preceding outgoing message*. `_apply` skips any event with no phone, so every
      one of these is parsed and thrown away. Resolve the phone from the last outgoing message
      in the same chat. Found 2026-09-08 against the operator's own chat export (SESSION §191).
      *Small.*

- [ ] **One long-lived Telethon client per connected account.** The half of 4.1 that could
      not ship. `worker._run` calls `asyncio.run(func(payload))`, so each task gets a new event
      loop that is closed when the task ends, and a Telethon client belongs to the loop that
      created it — so a client cannot outlive one task. Doing it properly means running the
      worker on a single persistent loop and submitting coroutines to it, which is a change to
      the heart of the scheduler §187 has just stabilised. The per-account lock (§193) removes
      the corruption risk in the meantime; what remains is the churn of a fresh client per
      pass. *Large.*

**Still open — prices**

- [ ] **Parser edges:** `.5$` reads as 500 cents; `_quantity`'s fallback searches the whole
      line against its own docstring; a `FULL` line with no amount is read as *delisted* rather
      than *full*. **Small.**

**Still open — the frontend** (both re-confirmed in the source, §194)

- [x] **The Hold/Release confirm dialog is dead code** — removed 2026-09-10 (§208), not wired
      up. It was never finished: its confirm button read *"Release them"* for the quarantine
      case and its body had no branch for one, so making it appear would have been inventing
      behaviour rather than restoring it. Every action it stood in front of — Hold back, Put
      back to sellable, the four fates — is reversible in one click, and the two that are not,
      *Clear all data* and *Sign out*, have their own dialogs and their own typed phrases. The
      comment beside the selection bar claiming Hold and Release confirmed with a count went
      with it; they never did.
- [x] **Reconcile-by-paste writes `source: "paste"`** — done 2026-09-10 (§208). The two callers
      no longer send `source` at all, so the server's own `buyer_history` stands. A paste is a
      *transport*, not a provenance: the words are the buyer's own either way, and the
      vocabulary stays three long — run · by hand · buyer's chat. No sale on the operator's
      record carried `paste`, so there is nothing to repair.

**Built and unreachable** (endpoints with no caller): sale adjustments (`POST /sales/{id}/adjust`),
inventory CSV export, price-alert acknowledgement, dead-task dismiss, offer transcripts, the
reconciliation/decay/OTP reports, `GET /sell/recovery`, reset-a-setting-to-default, cancel a
seller scan. **Served but never drawn:** `restart_required` on a site setting, a job's `enabled`
flag, an account's `held_reason` and `cost_cents`, a seller's `cooldown_until`.

---

## 🟠 Left open by the UI pass (SESSION §182)

- [ ] **Twelve API routes are specified and absent** (audited 2026-09-07, §185, against the
      live spec rather than the document). `POST /buyers` and `PUT /buyers/{key}/dialogue` —
      adding or re-scripting a buyer is a migration, not a form; `POST
      /buyers/{key}/dialogue/dry`; `GET`/`POST /buyers/{key}/channels` — a price feed is
      attached by migration; `PATCH /buyers/{key}/prices/{iso}` — the `manual` price source
      exists in the schema and cannot be entered; `POST /offers/{id}/record`; `POST
      /sell/runs/{id}/pause`/`resume`/`retarget` — only `stop` exists; `GET /sell/runs/{id}`
      and `GET /offers/{id}`. Nothing on screen is waiting for any of them. `GET
      /prices/history` was listed with these and has been built since **D67**; that row is
      corrected in `docs/API.md`.

- [ ] **A note on a sale and on a buyer.** The operator asked for a *Note* column on every
      table (§184). Inventory has one, the refused rows carry the one written at the rejection,
      and the import report's per-file table now shows it — but `sales` and `buyers` have no
      note column at all, so those two are a migration, an endpoint each and a field each
      rather than a screen change. A sale's note is the one an operator writes when a buyer
      pays under the quote; a buyer's is the standing one about how it settles.

- [x] **The copy pass — closed 2026-09-10 (§208), and it was mostly already done.** This item
      listed five areas still in the app's older voice; four of them had been rewritten by the
      sessions since §182 and nobody came back to tick it. Measured rather than assumed: the
      longest operator-facing strings in the import wizard (124 chars), the settings rows (118)
      and the Buyers cards (179) are all `title=` tooltips, which are *supposed* to carry the
      long form; the readiness sentences are already the short pill / long sentence pair this
      file asked for. **Three genuine holdovers were found and fixed**, all in the run console:
      `otp_requested` read *"OTP requested"* while the rest of the app — including the
      dimension derived from that very stage — says **login code**; `classifying` read
      *"Classifying"*, which names our machinery rather than the wait (*"Reading the buyer's
      reply"*); and the code panel said *"submitted through the authorized flow"*. A stale
      to-do that names four false targets is worse than none: it sends the next session
      rewriting text that is already right.
- [x] **The Buyers cards truncate their descriptions with no way to read the rest** — done
      2026-09-10 (§208). Four lines, then **Read the rest**, and the toggle appears only when
      something is actually behind the clamp (measured, not guessed from a character count).
      These notes run 402–675 characters and what gets cut is the end, which is where the
      settlement conditions are.
- [x] **Two tables are wider than the window** — settled 2026-09-10 (§208). **The operator's
      call, asked and answered: scroll sideways inside the table, and lose nothing.**
      The tables had scrolled since they had a `minWidth`; what lost columns was `hideBelow`,
      which drops them by media query — so at the 1369px the operator works at, Sales simply
      had no *Buyer said* column and Inventory no *Worth*, with nothing on screen to say so.
      `hideBelow` is off on both tables now (it stays for the other six that use it). Verified
      in the running app at an 892px table: Sales keeps all 11 columns, the Sold tab all 13,
      Inventory all 8; the page itself never scrolls sideways; the pinned Actions column keeps
      its shadow while there is more to reach, and at the far end the last column ends exactly
      where Actions begins. The *View* control remains the way to put a column away
      deliberately — which is the difference that mattered: it says what it hid, and a media
      query does not.
- [ ] **The worker writes its lease id as the audit actor.** `worker.worker_id()` —
      `DESKTOP-IPQ2GLC:16368`, a hostname and a pid — is passed as `owner=` to the services,
      which write it to `audit.actor`. §182 translates it for display (*this app*), which is the
      right place for a display concern, but the row itself would read better with `worker` in
      the actor and the lease in the payload. `audit.py`'s own docstring already says background
      work sets `scheduler`, `worker`, `system`.
- [ ] **A chart of one flat line spends a whole panel on a ±7¢ band.** With only hours of
      `buyer_price_history` for a country, `fitContent()` fits to that span and lightweight-charts
      auto-scales the axis around a single value — which is what the operator's *What Iraq is
      worth* looked like. Verified not to be a rendering fault: seeded with five days it draws
      three correct stepped lines. Worth a floor on the visible range, or a word when there is
      too little history to plot.
- [ ] **The arrow labels on the price chart read ambiguously.** An arrow sits at the step it
      annotates and carries the *new* price, so at a glance it reads as labelling the plateau
      below it. Putting the **change** on the arrow rather than the new price would say what an
      arrow is for.

---

## 🔴 Now — security, then this machine's stock

- [x] **A task that outruns its lease is re-claimed while it is still running** — closed
      2026-09-15 (**§231**), the same night it was found. Not the heartbeat this entry first
      proposed: `_InFlight` carries its task ids and `_claim` excludes them, because the fault
      was that the worker could not tell its own work from an orphan, and a longer lease only
      moves the length at which that starts happening. The lease stays what it was designed to
      be — recovery for a process that died.

- [ ] **One thing from that investigation is still unexplained.** With `#3996` holding one slot
      of the interactive lane's two, **the other slot sat idle while eight claimable tasks were
      passed over**. The re-claim accounts for the held slot and not for the idle one, and
      `_fill` alone does not explain it. Reproduce by queueing nine `scrub_account` tasks
      against a lane of two and watching `claim_one` over several passes. Possibly nothing —
      the observation was made on a live queue with an import-era backlog beside it — but it
      was real enough to write down.

      **§235 has a candidate, not an answer.** The obvious suspect is ruled out on timing: the
      `exclude_ids` crash began at 00:58Z, and `#3996` was observed at 22:54Z the evening
      before, on the pre-§231 build. What fits instead is that **the second slot was never
      idle** — §231's own finding is that the re-claim *"held a second slot in a lane two
      wide"*, so both slots were `#3996`, and an observer seeing one task would read the
      second slot as free. If that is it, the eight passed over were a full lane behaving
      correctly and there is nothing here to fix. Worth ten minutes against the reproduction
      above before anyone spends longer.


- [!] **Purge the two leaked secrets from git history, now that rotation is done.** The kookeey
      security identity was rotated at kookeey.net on 2026-08-29 (both halves; the pass that sat
      in `3de426f`'s `.env` and in every CI log before `e4609a4` is now worthless), and the new
      values are in `.env` on this laptop, verified by dialling all exits. What remains is hygiene:
      `git filter-repo` over `.env` and the `f3e3c49` `SESSION.md` line, then force-push — and
      **every machine re-clones or hard-resets afterwards**, or the next push restores the very
      commits removed. Procedure: [`kookeey/SECURITY.md`](kookeey/SECURITY.md#purging-history).

- [x] **Rotate the vault passphrase** — the one in `SESSION.md` at `f3e3c49`. **Done 2026-09-07
      at 23:23**, by `scripts/rekey_vault.py`, after the old passphrase was lost. Not remotely
      exploitable in the first place (no `.session`, `.db`, `vault/` or `.enc` file has ever been
      committed on any branch — re-verified 2026-08-28 with
      `git log --all --diff-filter=A --name-only`), but it should never have been written down.
      **The line is still in history**, so it goes out with the purge above.

- [ ] **A rotation should be one edit, not an inventory-wide repair.** *Half of this closed in
      §190: the **probe** (`proxies._as_value`) resolves both halves at dial time now, so it can
      no longer write `auth_failed` onto a working exit. The storage half below is untouched —
      `importing._upsert_proxy` still calls `resolved_value()` before `get_or_create`
      (`app/server/services/importing.py:1547`), so a rotation still means a repair pass.*
      The security identity
      rotated again by 2026-08-31 and every exit on the desktop went `auth_failed` at once — the
      second total outage from the same cause. `SECURITY.md` says the security pass "is
      substituted at runtime and is never written back", but `importing._upsert_proxy` resolves
      both halves *before* storing and `proxies.get_or_create` encrypts the **resolved** password
      into `proxies.password_enc`; the dial path (`proxies._as_value`) then reads it back
      verbatim. So `.env` alone fixes nothing for accounts already imported, and recovery needs
      `tgsell proxy-refresh <folder> --apply` — which is **CLI-only, with no UI at all**. Store
      the sidecar's *template* and resolve in `_as_value` at dial time, and the documented
      behaviour becomes the real one. Details:
      [`kookeey/SECURITY.md`](kookeey/SECURITY.md#editing-env-is-not-enough).

- [ ] **The current kookeey name and pass are two different strings** (the 08-29 pair, where one
      half revealed the other, is dead). `D:\Projects\Kookey\kookey.txt` still carries an old
      identity; update it by hand or stop trusting it. Every rotation still means editing `.env`
      on **both** machines.

> **The machine state below was reset on 2026-09-01** (SESSION §94, OPERATIONS §5). Items that
> were counts of rows on this laptop — seven unconfirmed sales, 31 dead accounts, five dead proxy
> rows, four stale `+972` price alerts — went with the database and are struck from this list.
> What survives is the *gap each one exposed*, which a fresh import will meet again.

- [ ] **Nothing reads a buyer's confirmation back into `sales`.** Six hand-sales settled on
      2026-08-31 and exactly **one** was ever marked verified by anything other than the operator
      clicking it. TG GET credits within the hour and TG-Lion within 18, and both say so in
      writing — the lines arrive in the buyer record and stop there. Until reconciliation reads
      them (below), `verified_at` means *a person looked*, not *the money landed*, and the Sales
      page cannot tell the two apart.

- [x] **A stored `event_kind` is a snapshot of a parser that keeps changing** — closed
      2026-09-10 (§207), on the fourth occurrence, which is the one that cost a sale.
      `buyer_messages.event_kind` was written once, by `_annotate`, at the moment a message was
      stored — and `reconcile_from_record` selects on it — so a pattern added later reached
      nothing already on record. Corrected by hand three times (`a2c5e81b4d90`,
      `e9c4d7f21a58`, `d6a2f04b8e15`) and back each time. **The operator found the fourth on
      the running app**: `+584146320674`, sold to TG-Lion for $0.90 on 08 Sept, reading
      *pending · overdue 27h 53m* while `🔴 Deleted +584146320674 No Add` sat on the record
      from the morning of the 9th; the pattern for that sentence shipped after the message was
      stored. `reconciliation.reread_unparsed` now re-derives the blanks **on every pass**
      rather than once per migration, keeping `d6a2f04b8e15`'s rule — *only ever fill a blank*,
      so a pattern later narrowed can never erase a kind a message already has. Measured on the
      operator's record: 692 blanks, 188 ms for TG-Lion's 435, ~320 ms for all four buyers.
      **Watch the cost**: the blank set is every message the parser cannot read, it only
      shrinks when a pattern is added, and the record grows by ninety days per connected
      account. If it stops being cheap, the next move is a parser fingerprint on the row.

- [x] **`deleted` was a verdict nothing acted on** — closed 2026-09-10 (§207), found beside the
      item above and independent of it. `EventKind.DELETED` was in the parser and in
      `outcomes`, and in neither `reconciliation._RECORD_KINDS` nor `_apply` — so even a
      *freshly parsed* deletion moved nothing at all. It joins `rejected`/`frozen`: the sale is
      void, the offer closed on the buyer's word.

- [ ] **A refusal that is not spam leaves the account where it was.** `refusals.apply` files the
      *account* only for a spam refusal, which is what **D62** was written about. TG-Lion's
      other two per-number verdicts now reach the books — a freeze and a deletion void the sale
      — but the number itself stays in whatever bucket it was in, while `outcomes._BY_KIND`
      already says where each belongs (`FROZEN` → frozen, `DELETED` → deleted). Widening D62 is
      a deliberate decision about stock, not a bug fix, so it is filed rather than taken: on
      this machine all four affected numbers are already out of the pool. *Small, once decided.*

- [~] **BOT - STAR's old sales have no price — the new ones do.** Its confirmation names no
      amount: the offer lives on an inline button, which is not message text and never reached
      `buyer_messages`. **§191 fixed that** — button labels are captured into the record and the
      price on the button reaches the books, and it is working: on the second machine one
      BOT - STAR sale now carries $0.35 while **144 older ones still read $0.00** (§194). The
      remaining 144 fill in as their receipts come back, or all at once with one
      `sync_seller_history(rescan="botstar")` — **which nothing runs automatically**. It is one
      deliberate read per buyer, and it is the operator's to start.

- [ ] **A marker is not an event, and nothing checks that they agree.** §100 gave TG GET's
      "Number verification expired.. Nothing was added to your balance.." a *marker*, which
      serves `classify` and therefore only ever sees a run's own dialogue. That sentence arrives
      unprompted hours later and is read by `reconciliation`, which works on `parse_event`
      alone — so the marker reached nothing at all until §101 added the pattern beside it. Every
      buyer sentence that matters *after* a run needs both halves, and the two vocabularies can
      drift apart silently: `DEFAULT_MARKERS` and the `parse_event` patterns are written in
      different files, in different shapes, with no test that either covers what the other does.
      (§101 closed the *refused sale is chased for ever* half of this: `rejected_at` is written
      now, and the Sales page shows *refused* as its own state.)

- [x] **The first automated live run** (done §115–§117). Live runs are on for all four buyers,
      and **17 accounts have been offered, handed over, signed out and settled by live runs**
      against real buyers, worth **$8.20** at their own quoted prices — recounted from
      `data/app.db` in §130, where it had been written as "23 · $15.30".
      **None of the seventeen is confirmed paid**: TG-Lion credits eighteen hours later and no
      account has been connected since, so reconciliation has not been able to look. What stood in the way was
      not the gate: it was the login code, which the run read with a live update listener alone
      while the hand-sale beside it had always asked the account's own service chat first.

---

## 🟠 The Sales toolbar (SESSION §136)

- [x] **A 24-hour window, the account on the left and the period on the right** (done §136, on
      request). The shortest range was 7d and TG-Lion credits eighteen hours after the receipt,
      so *"did last night's batch get paid"* had no window that fitted. The chart needed a floor
      of two buckets with it: buckets are *calendar* days and the window is *rolling*, so at one
      bucket a sale from sixteen hours ago was counted in every tile and drawn nowhere. The
      *"N sales name this account"* line came out; what it said that a control cannot is on the
      select's `title`. A second pass added **3d** and removed both texts beside the control:
      *Window* said what the pressed segment says, and `8/27/2026 → today` was a fixed start
      printed beside six rolling ranges, so it read as a calendar boundary the page has not
      got. `Segmented` grew an `ariaLabel` so the group keeps its name without the visible
      one, and each segment carries its span as a hover. A third opened the page on **3d** and
      rebuilt the first column as `Date & time` — day, clock and relative age on two lines, the
      cell the Imports history has used since §119 — because *1d ago* alone cannot tell two
      sales twenty hours apart apart, or be matched against the buyer's chat. `dayLabel` and
      `timeLabel` moved into `components/ui` on the way, out of a feature folder Sales would
      otherwise have had to reach into. A fourth removed the **Filters** button, by taking the
      five `filter:` declarations off the columns rather than the button off the shared table —
      every column it reached is sortable and searchable already, and a panel offering to
      narrow a three-day window was a fifth way to hide rows on a screen that exists to show
      them.

- [x] **The Actions column offered to mark a *refused* sale paid** (fixed §136). It branched on
      `verified_at` alone — two answers to a three-state fact — so a refused sale fell into the
      else and got a green tick reading *"Mark verified — you have seen the buyer credit this"*
      beside a number the buyer had said `Freeze … No Add` about. §101's bug in the action
      rather than the column it fixed, unreachable until §135 made reconciliation read refusals
      and live on two rows the moment it did. A refusal now gets no button at all: `rejected_at`
      is the buyer's word, `unverify` already refuses to touch it, and recovering a refused
      number means offering it again (**[Q16]**), not editing the ledger.

      This also closes *"the `refused` pill has never been rendered"* below — it renders now,
      on two rows, which is how the defect beside it was found.

- [x] **The action icon is the state, in the state's colour** (done §136, on request). It drew
      the *opposite* action before — an amber clock on a verified row — which reads as the
      status being the other thing on the one column whose colour is scanned for what still
      owes money. Verified/pending/refused now take `Verify`/`Pending`/`Fail` in
      good/warn/bad, matching the pill three cells left.

- [x] **The Window column reads in clock units, and on the buyer's own scale** (done §136, on
      request). It printed tenths of an hour — `6.8h`, `13.5h` — which is arithmetic asked of
      someone chasing money; it reads `6h 48m` now. And `overdue 8h` said nothing about how
      late that is: eight hours past TG-Lion's eighteen and past TG GET's one are different
      situations that printed the same six characters, so a 3px bar carries the proportion from
      `sold_at` to the buyer's own deadline. The six state branches are untouched — each had a
      reason written beside it.

- [ ] **The Window countdown has never been rendered.** Every pending sale on this machine is
      overdue, so the in-window branch — the filling bar, and amber inside the last hour — has
      not been seen with real data, and cannot be without making a sale. Its colour utilities
      were checked against the built CSS, which is the failure that would be silent; the look
      is not confirmed. Same family as the `refused` pill, which sat unrendered for weeks and
      had a defect behind it when it finally drew.

- [x] **`IconButton` would not take `text-good`** (fixed §136). Its default branch applies
      `text-muted`, and **Tailwind resolves competing utilities by stylesheet order, not
      attribute order** — so `text-good` (alphabetically before `text-muted`) silently lost
      while `text-warn` (after it) won, and a green tick rendered `#4f6156` beside an amber
      clock that was correct. It takes a `tone` now (`good | warn | bad | danger`) and sets the
      colour where `text-muted` would have been, so nothing competes. **Any component that
      hard-codes a colour in a default branch has this bug for half the palette** — `Button`,
      `Pill` and `Badge` are worth the same read before someone passes them a class.

---

## 🔴 The reconciler had lost its place (SESSION §135)

- [x] **`reconcile_from_record` matched nothing, for every buyer, since 2026-09-01** (fixed
      §135). It read incrementally with a cursor in `settings` holding the last
      `buyer_messages.id` applied; the previous Telegram account was deleted (§108), its
      messages cascaded, SQLite reused the id space, and the cursor was left at **9065 against
      a table whose highest id is 2,927**. `id > since` matched nothing, on every six-hourly
      run, and the job reported *nothing new*. Unread when found: **11 paid credits** showing
      *pending · overdue*, **3 refusals** counted as pending revenue, and **130 sales worth
      $85.28 never booked at all** — the ninety days pulled in when the two accounts were
      connected had never once been read. `buyer_messages.reconciled_at` replaces the cursor:
      a fact about the message, not about our reading, so it cannot point past the end of
      anything and a re-synced message is unapplied again. Migration `d3f81a6c05b7` leaves
      every message unapplied on purpose — the first pass afterwards *is* the repair. Proven on
      a copy of the operator's live database: 659 → 789 sales, $374.54 → $459.82.

- [x] **Nothing notices when a background job stops doing anything.** Done 2026-09-06
      (**D61**): the scheduler writes a heartbeat every tick, `/health` reports it, and a
      critical *worker has gone quiet* notice fires when it is five minutes old. This one ran on time,
      returned cleanly and did nothing, for two days. `job.last_run.*` records *that* a job
      ran, never *whether it moved anything*, so a job that has silently become a no-op is
      indistinguishable from a quiet week. `reconciliation.unreconciled()` now gives one job a
      backlog figure it could complain about; the general shape — a job that reports it is
      making no progress against work it can see — does not exist.

---

## 🟠 Screens and features the operator asked for by hand (SESSION §132–§134)

- [x] **One account is the default, and the app follows it** (done §134). There has always
      been a default — `sellers_for` ordered by `created_at`, so the *oldest* connected account
      read the prices, mirrored the books and sent the offers, decided by the order the
      operator happened to sign in. `seller_accounts.is_default` makes it a choice.
      **Ordering, not permission**: a paused, signed-out or flood-waiting default is skipped by
      exactly the same rules as before and the others still answer, because a default that can
      stop the app working is a foot-gun on the path to money. Migration `c6a4d9b21e08` writes
      down the default that was already in force rather than resetting it. The Buyers filter now
      starts on it — which closes the §131 finding that a card showed one account's books
      without saying whose — and the sell dialog marks it. The Sales page is deliberately left
      alone: its scope is *sold through any account still held*, a different question from
      *whose account*.

- [x] **Sales answers "what did this account earn"** (done §134, on the operator's second
      ask). `earned_by(phone)` beside `earned_here()`, and `/sales` + `/sales/summary` take
      `seller` as omitted / `here` / a phone number. The account select follows the default and
      the Scope segments hide while one is named, because picking an account *is* a scope and a
      narrower one. An unattributed sale still belongs to neither.

- [ ] **A default is still not visible on the Dashboard or the Prices matrix.** Both are
      account-agnostic. That is right for the ledger
      (a sale is a sale whoever made it) and arguably wrong for *Prices*, which are read
      through one account and could differ per account if a buyer ever prices per customer.
      No evidence it does. Watch for it before building anything.

---

## 🟠 Screens the operator asked for by hand (SESSION §132–§133)

- [x] **The Buyers toolbar is one control** (done §133). At the operator's request the name
      search, *active only* and the *Reachable through* label came out; the account picker
      stays. Four buyers, all on screen at once: the search could only hide cards already in
      view, *active only* filtered a list where every row is active, and the label named a
      control whose own options say *Any account* / *Md. Rakib*. §128 added that label for a
      good reason that has since expired — nothing else is in the toolbar to confuse it with.
      The two filters were removed with their inputs rather than left as state nothing could
      set.

---

## 🟠 The Telegram accounts page, measured (SESSION §132)

Every number here came off `getBoundingClientRect` on the running app, not from reading the
classes. **The layout is sound** — no overflow, nothing clipped, and the card's min-content
width is 454px against 636px rendered, which is the first hard evidence against the standing
*"the narrow layout is unverified"* item. The feature set is complete: every seller endpoint
the API exposes has a control. Four smaller things were wrong and are fixed.

- [x] **A time in the future read as "just now"** (done §132). `RelativeTime` tested
      `now - then < 1 minute`, true for every future moment however distant, so a health check
      thirteen minutes out read *"next just now"* on the card and *"Next check: just now"* on
      the account page. Both now say *in 15m*. Only these two call sites pass a future value —
      Sales does its own deadline arithmetic, which is why it survived.

- [x] **Six pixels between the tabs and the panels they label** (done §132). The tab strip is
      *outside* the scroll container and the content inside it, with `px-2` against `p-3`; the
      scrollbar then narrowed the inner box and `mx-auto` re-centred the content 6px left.
      `.scroll-area` already reserved a stable gutter — the gutter was never the cause. Both
      `px-3` now, measured `misalignment: 0`.

- [x] **Three page widths across seven screens** (done §132). Profile capped at 1200px, the
      account page at 1100px, the other five at nothing — so *View* shifted the content 50px
      and narrowed it by 100. Buyers settled it: the other card page has no cap. Both removed.

- [x] **The card grid asked the viewport how wide the cards were** (done §132). A Tailwind
      breakpoint measures the window; these cards sit in a box 216px narrower because of the
      rail. `2xl:grid-cols-3` proved the point by putting three **420px** cards on a 1536px
      screen — under the 454px the card needs — wrapping the chips and truncating the history
      line. `grid-cols-[repeat(auto-fill,minmax(460px,1fr))]` asks the container instead.

- [x] **Profile's stat-tile row** (done §132). All four figures either restated the cards
      (`Connected 2` over two countable cards) or summed them (`Conversations 136` = 88 + 48).
      They are one line in the page header now, which is §121's own rule — facts live where
      they are used — on a page with no tabs to hang them on. **Sales and Buyers still carry
      theirs**; see the §131 entry below, which is still the operator's call.

---

## 🟠 From the running app, screen by screen (SESSION §131)

Nine screens driven in Chrome against the live database on 2026-09-03. **The app works** — no
console errors, no clipped layout at 1536px, every headline figure reconciles. What follows is
what the screens could not say, and six of them are now fixed.

- [x] **BOT - STAR publishes a price list in a fifth format, and nothing could read it**
      (done §131). `-Croatia: 🇭🇷 - $0.80 - +385` — thirty-five lines, re-read and re-failed
      once a minute since the channel was attached. One pattern (`_BOTSTAR_CHANNEL`) reads all
      thirty-five; the flag decides the country, because `+7` is Kazakhstan and Russia both and
      this list prices Kazakhstan. It was costing an empty matrix column, a buyer routing could
      never rank, a permanent *"prices have gone stale"* about a feed that was never late, and
      real money: five Thai accounts went to TG-Lion at $0.20 while BOT - STAR publishes
      **$0.32**, and Croatia would gain **$0.30** an account.

- [x] **A poll that changed nothing wrote two rows anyway** (done §131). `pricing.py` recorded
      an *attempt* where the record holds a *fact*: an `audit_events` row on every pass, so the
      sixteen most recent entries in the Activity log were sixteen copies of
      `parsed: 0 · updated: 0`; and a `PriceAlert` per unreadable line **per pass** — 972 rows
      from 35 lines in thirty-four minutes, heading for 41,000 a day. Now: one row per distinct
      unreadable shape, and an audit row only when something moved. Migration `a2c5e81b4d90`
      collapses what is already there. The audit flood is deliberately **not** deleted.

- [x] **The Dashboard printed "0/1 sold" over a sale** (done §131). `booked` / `booked_cents`
      are computed on the server now, one aggregate per list, so the Dashboard and the console
      answer the question in one place. `sold` is untouched — it is right about what it counts.

- [x] **One country had two names** (done §131). `phonenumbers` ships a CLDR snapshot saying
      *Swaziland*; the browser says *Eswatini*, and the price matrix uses the browser because a
      price row carries only an ISO code. Five genuine renames corrected at the source
      (SZ · MK · TR · CZ · CV) and `CountryCell` now leads with the browser's name.

- [x] **Seven imports looked like one** (done §131). The Source column printed the full path
      and truncated it, which put `Batch01`…`Batch07` past the ellipsis — seven identical rows
      of `D:\projects\SB Pro\Telegram Accounts\Activ…`. The folder's own name leads now.

- [x] **"Is this still the previous account's data?"** — yes, and now the page says so
      (§131). **642 of 659 sales** were reconstructed from the chat history of the account
      deleted on 2026-09-01. It **cannot be back-attributed**: the messages went with the
      account, and the overlap between the 810 numbers in those offers and the 195 still on
      record is **seven**. `elsewhere_count` could not distinguish them from a hand sale — both
      have a NULL seller, for different reasons — so the scope line now states the composition
      from `sales.source`: *15 sold by this app · 642 read from a buyer's chat · 1 recorded by
      hand*. No inference, one typed column.

- [!] **The stat-tile rows on Sales, Buyers and Profile — the operator's call.** There is a
      recorded preference against them (*"remove all i don't want this section"*, 2026-09-02,
      about a four-tile row on Imports) and `UI-UX.md` §1.1 backs it: *"no card grids where a
      table belongs"*. But the destination that replaced them — the `PageHeader` subtitle — was
      itself removed in §121 as a second title, so the principle stands and its home does not.
      On Sales, *Net $374.54* is the one figure that exists nowhere else on the page. Three
      options, none of them a defect to fix silently: put the money back in the header bar
      beside the scope control; keep one tile and drop the other three; or leave them. Ask
      before moving them.

- [ ] **Two words for one thing on the Sales page.** *Window* is the date-range control at the
      top **and** the verification-deadline column at the right, and the tile under the first
      one says *"0 inside the window · 17 overdue"* about the second. Both are correct and the
      collision is in the vocabulary, not the arithmetic. Rename the column, probably to
      *Deadline*.

- [ ] **"Earned today" is a rolling 24 hours.** `reporting.dashboard` uses `utcnow() - 1 day`,
      so at 07:40 it includes yesterday afternoon; *"This week"* is the same for 7×24h. The
      figures are right and the words are not, and a number labelled *today* on a money screen
      will never reconcile with a buyer's own daily statement. Either say *last 24 hours* or
      count calendar days in the operator's timezone.

- [ ] **The Buyers card shows one account's books without naming whose.** With *Reachable
      through: Any account* selected, the balance and account id on the card belong to whichever
      row the query returned — on this machine `#8852742842`, *Adip Mahmud* — while the runs
      sold through *Md. Rakib*. A buyer keeps separate books per account, which is the whole
      point of `sync_buyer_books`, so the card must name the account its figures came from.

- [x] **The Prices matrix renders all 232 countries at once, and $0.00 is drawn as a price.**
      Done 2026-09-05 (**D58**): the matrix opens on the countries we hold stock in with *All*
      one click away, a zero reads *unreadable* and takes no part in best or spread, and the
      table gained a Trend column, ▲ / ▼ marks and a per-country chart on click.

---

## 🟠 From the full read of the tree (SESSION §130)

Nothing here was found by a failure. It was found by reading the build against the documents
and against this machine's own database on 2026-09-03, which is the pass **N26** says a run of
shipped sessions always owes.

- [!] **$8.20 is sold, signed out, and unconfirmed, and nothing can look until an account is
      reconnected.** Seventeen sales came out of a run — the sixteen in the item below plus
      run 5's $0.65, which is the one the app scored correctly — and **all seventeen carry
      `verified_at = NULL`**. TG-Lion credits
      eighteen hours after the receipt, so the sales made at 09:19–12:57 on 2026-09-02 were due
      to be credited between 03:19 and 06:57 this morning — and both Telegram accounts were
      disconnected at 15:03 yesterday, so `reconcile_all` has had nothing to read the buyer's
      chat *through*. **First action of the day**: reconnect one account, let the first sync
      run, and read the Sales page. If a credit did not land, that is the first real test of
      **[Q16]** (TG-Lion's 7-day spam-recovery window) on money this app itself earned.
      Everything else in this section is code and can wait; this one is on a clock.

- [ ] **87% of yesterday's delivery was dead, and no screen says so.** Seven batches went in on
      2026-09-02: **210 pairs taken into custody, 182 numbers refused by Telegram** as dead
      sessions, 28 admitted. **D41** is working exactly as designed — a refused pair never
      becomes inventory — which is precisely why the number is invisible: it has no account row,
      and the Quarantine tab counts *files*. This is the largest commercial fact in the database
      and the strongest case yet for the **dead-stock report** below, and for **[Q1]**, which is
      the one number that turns 87% into dollars. Whoever supplied `Batch01`–`Batch07` sold
      mostly revoked sessions, and nothing in this app can say that to them with a figure.

- [x] **A run that sells reports that it sold nothing** (done §131 — `booked` / `booked_cents`
      on the run rows, computed server-side so the Dashboard and the console share one rule).
      The original finding, kept because it is the evidence: Runs 6–14 handed over sixteen
      accounts, signed every one of them out and booked sixteen `sales` rows worth **$7.55**.
      All nine of those runs store `sold = 0`, `unknown = N`, `earned_cents = 0`, and every
      one of those offers stores `verdict = 'unknown'` with `price_cents = NULL`. The receipt is
      not ambiguous — *"Account Received completed-[ 🇵🇭 ] · Number: +639953995576 · Sell price:
      0.20 USD ✓"* — and `parse_event` reads both the number and the price out of it
      (`_TGLION_RECEIVED`, `domain/buyer_messages.py:94`). `classify()` cannot: TG-Lion's only
      `sold` marker is `\bcongrats\b.*\badd\b`, which is the **credit**, eighteen hours later.
      `_handover_acknowledged` rescued all sixteen, which is the only reason the money is on the
      books. Run 5 is the only run on this machine whose row agrees with its takings, because
      TG GET's `has been verified and .* has been added` says *paid* in the same breath as
      *received*. TG-Lion never does, and eight runs pay for it.

      This is the *marker ≠ event* item below, measured: the two vocabularies live in different
      files and the sentence they disagree about is the most important one a run ever receives.
      Deciding what `sold` means on a run row is the first question — the ledger is right that a
      receipt is not payment (migration `f1c9a4e7b382`), so the answer is probably a third
      count, *handed over*, rather than widening `sold`.

- [x] **The Dashboard says "0/1 sold" about a sale** (done §131). `DashboardPage.tsx:404` renders
      `{lastRun.sold}/{lastRun.candidate_count}`. `RunConsole.tsx:182` already refuses to read
      `run.sold` and counts the offers that produced a `sale` instead, with a comment saying
      why; the Dashboard was never given the same treatment. Whatever the item above decides,
      these two screens must answer to one rule.

- [ ] **Three endpoints are built, documented, and reachable from nothing.**
      `GET /reports/decay` — *"how fast stock rots. The one metric that changes what is worth
      buying"* (`ops.py:54`, **M9**) — `GET /reports/otp` (login-code success per country,
      **R3**) and `GET /sales/{id}/receipt` have no caller anywhere in `app/web/src/`.
      `test_docs_match_the_build.py` passes on all three: it checks that a documented endpoint
      exists, never that a built one can be reached. Either give them a home (the decay report
      is the one with a business case) or move them to `API.md` §7b with the rest of the
      unreachable design.

- [~] **Readiness has seven checks and none of them is "could anything sell it".**
      `credentials · exit · alive · other_sessions · twofa · country · buyer` are all facts about
      the account. With no Telegram account connected an account can be `ready`, and the rail
      badge counts it, while no run could start. **Half closed in §138**: Inventory now carries
      `AccountStats.sellers_ready` (from `seller_choices`, the rule the run itself resolves
      through), ticks nothing while it is zero, and says so in a banner. What is still open is
      the *check*: `ready` and the rail badge still mean "the account is fine". Adding an eighth
      check changes what the word means for every account and is a decision, not a bug fix.
      This is the forward half of the §129 audit, with a name.

- [ ] **A blocked preview still mints a confirmation token.** `routes/selling.py:275` decides
      on the token from `blockers`, and the seller blocker is appended twenty lines *below* it.
      Nothing is exploitable — `run_offers` refuses on its own account with `run.no_seller` —
      but a token is a signed permission slip over a named set of accounts and should not be
      issued for a run the same response is calling impossible. Move the seller resolution above
      the token.

- [ ] **`check_proxies` learns the fact that would clear an account, and nothing carries it
      back.** Three sellable accounts read `verify_result = 'unreachable'` from dials at
      09:47–10:07, which is what blocks all three on `alive` and puts a **critical** in the
      bell. Their exits were dialled at 14:50 by the hourly sweep and every one *reached
      Telegram* — `check_all` writes that verdict onto the `proxies` row and stops there.
      Nothing re-asks the account: `verify_sweep` is 12-hourly and *Fresh exit* is a manual
      click, so an inventory can sit blocked on a fact the app has already disproved. An exit
      whose probe succeeds while accounts behind it read `unreachable` should re-queue those
      accounts — bounded, and once, the way **D43** bounds the import's own retry.

- [x] **The Runs menu was removed and three documents still promise it.** `7d90e19` took the
      run list out of the Inventory header; its own replacement comment is honest about the cost
      — *"what went with the menu is the way back into a console that was closed"*. README:120
      and this file both still said **Runs** in the Inventory header reopens any run's console.
      Corrected in the documents (§130). **What is still open is the capability**: the Dashboard
      footer carries the newest run and nothing carries the rest, so a console closed on run 11
      can only be reached by typing `/inventory?run=11`.

- [x] **Every number the documents quote about themselves was wrong again** (fixed §130).
      1,083 tests across 89 files → **1,098 across 92**; 35 migrations at head `d1c8b47e6a92`
      → **36 at `e4b7a2c19f36`**; the machine table above described two accounts and one seller
      on a machine holding thirty-one and two. §118 squared all fifteen documents on 2026-09-02
      and four sessions shipped after it. The standing fix is below — *generate the status block
      instead of writing it* — and it is now the item with the most evidence behind it.

---

## 🟠 The connected-account → sales audit (SESSION §125)

Opened 2026-09-02 from the operator's report *"the Sales page is empty after I disconnected the
previous Telegram accounts and connected new ones"*. It is not a Sales-page bug and it is not
about disconnecting: `offers.seller_account_id` was read by two features and written by none of
the selling paths, so **856 of 856 offers were NULL** and both readers were a silent zero.

- [x] **An offer never recorded whose account sent it.** Fixed in §125: `services/selling.py`
      writes it at creation from the seller the run already resolved, and migration
      `e4b7a2c19f36` fills in what the runs recorded. 21 offers / 15 sales recovered on the
      operator's machine; the remaining 827 are hand sales the app was never part of and are
      left for `reconcile_from_record` rather than guessed at.

- [x] **The Sales page defaulted to a scope that is nearly always empty.** Fixed in §126: the
      default is *Every sale*, and both populations are counted on the control itself —
      `Every sale 659` / `Sold by this app 15` — rather than one of them being an 11px note.
      The scope is kept; only the default and the labelling changed.

- [x] **A run could not be pointed at a connected account from the UI.** Fixed in §127:
      `seller_phone` is on both run requests, the preview names the account it resolved and
      lists every connected one with a reason where it cannot sell, and *Sell through* appears
      in the dialog once there is more than one to choose between. Confirmed live with two
      accounts: the default named *Md. Rakib* — the silent pick — and *Adip Mahmud* could be
      chosen instead.

- [x] **The Buyers page led with a figure that is always zero, and a $0.00 that was true.**
      Fixed in §128: the account filter is labelled and 190px instead of the width of the page
      (`selectClass` carries `w-full`, so the override beside it lost the cascade); the cards
      lead with the real total and follow it with the app's share; and a buyer that has never
      stated a price reads *never priced* rather than `$0.00`, which on a money card claims it
      earned nothing.

- [ ] **BOT-STAR has never stated a price.** 140 sales, all `price_source="unstated"`, so its
      gross is $0.00 and always will be. The card says *never priced* now rather than showing a
      zero, but the underlying question stands: is this buyer worth selling to at a price nobody
      records, and should routing rank a buyer it cannot price at all?

- [x] **Inventory pre-selects the accounts that can genuinely sell** (done §138, asked for by
      the operator). `readiness.evaluate` has answered "can this be sold right now" per row
      since P7 and the operator still ticked the green ones by hand. They are ticked on arrival
      now — seeded once per view and only from rows that belong to it, so a twenty-second poll
      cannot tick back a row that was just unticked and `placeholderData` cannot tick numbers
      from a page nobody is on. *Per-account sellable counts* is read as the counts that make
      the ticking legible: the selection bar says what the ticks have in common (*ready to
      sell*, or *N cannot be sold yet*), and the footer carries the split beside the paging —
      each blocked account against its **first** blocker, so the leading entry is the one fix
      that frees the most stock. **Ready for nobody** is said too: with no connected account
      the page ticks nothing and a banner names the reason.

- [ ] **The sales ledger follows whichever account is connected.** §131 found that 642 of 659
      sales were reconstructed from the chat history of an account deleted on 2026-09-01 and
      made the Sales page state its composition. The composition is not the whole problem: on
      2026-09-05 the ledger reads **733 sales / $429.14** where §136 counted **789 / $459.82**
      two days earlier, because 708 of the 733 are `source = "buyer_history"` and the two
      accounts of §134 were replaced by one on 2026-09-04. So the *population* moves when the
      operator changes account, silently, and every total on Sales, Buyers and the Dashboard
      moves with it. The app's own 24 sales are stable; nothing else is. Decide what a
      reconstructed sale belongs to — the installation or the account that read it — and say so
      on screen either way.

- [ ] **Audit the rest of the chain against the same question.** Profile → sync → inventory →
      buyers → sales was audited from Sales backwards; the forward direction (does a newly
      connected account become sellable, and does a disconnected one stop being) is not yet
      checked end to end.

## 🟠 Next code work

### From the Imports page, 2026-09-15 — the 2FA number that never reached 2FA Waiting

- [x] **A cloud password Telegram named at verification parked nothing** — closed 2026-09-15
      (**§236**, **D84**). `verify_account` asked `has_cloud_password` on every alive dial
      since D59 and wrote the answer to the flag only; the row went to `sellable`, where the
      hourly reset sweep (`locked_2fa` only), the 2FA Waiting tab and the Imports Health scan
      could not see it, and the run's pre-flight was gated on a buyer flag no seed ever set.
      Laptop: 2,789 verifications, 0 `needs_2fa`, 29 flagged accounts all filed sellable, 5
      offers spent on TG GET, 5 resets clicked by hand. Now: parked as `locked_2fa` on the
      dial, note on the row, reset queued at once; the sweep also moves any sellable gap row;
      pre-flight and the Sell dialog refuse the gap for every buyer; the Health scan files it
      under *cloud password*; the Review step says which pairs carry one before the import; a
      migration repairs rows already written that way (0 here).
- [x] **An import against a locked vault reported the delivery as broken** — closed
      2026-09-15 (§236). The per-pair catch-all swallowed the `LockedError` the worker's own
      deferral was written for; import #28 filed 15 good pairs *broken*. The importer refuses
      a locked vault before a run row exists, the route answers `import.vault_locked`, the
      wizard says *Waiting for the vault to be unlocked*.
- [x] **The folder is typed by hand** — closed 2026-09-15 (§237). `GET /imports/folders` lists
      the deliveries' own neighbours, newest first, marked where already imported; choosing one
      pre-scans it. The wizard also hands the panel back, emptied, when a run settles, with the
      verdict as a strip over the box.

### From the Imports page, 2026-09-10 — asked for by the operator

- [x] **A `.session` with no `.json` is shelved instead of repaired** — done 2026-09-10
      (**§209**). Import #11 admitted 12 and quarantined one — `+584149155064`, *broken ·
      sidecar missing* — and **297 numbers were sitting in `orphan_session` on this machine**,
      each a good 28 KB Telethon session waiting for a registrator JSON that is never coming.
      A lone session is rebuilt now: phone from the filename, country from E.164 (**B4**),
      `api_id`/`api_hash` **borrowed from the delivery's own readable sidecars** — measured
      across all ten folders here, api_id `6` is ~90% of every one. **Nothing is invented**: a
      delivery with nothing to learn from keeps today's quarantine, which is also what leaves
      **B2**'s waiting room intact. The file is staged in `data/inbox/rebuilt/<import_id>/` so `store_pair`
      puts a real sidecar in the vault, marked `rebuilt_by_tgsell`, with a note on the row; then
      the ordinary path, where **Telegram decides** (**D41**, **D69**) — a rebuilt sidecar
      admits nothing, it only gets the number as far as being asked. The cloud password is the
      one thing knowingly lost; `verification` already corrects `twofa_present` from Telegram's
      own answer, so the flag self-heals and the password does not, which parks such a number as
      `locked_2fa` with D59's reset as the way out. Rehearsed read-only on the operator's own
      delivery: **13 new** where it previewed 12 new and 1 orphan. A review before it was
      committed found two faults on the path it creates — a lone session that cannot be read —
      and both are fixed: it no longer quarantines the sidecar *it wrote* as though the operator
      had supplied it, and the staging file is swept by one `finally` on the run rather than
      leaking out of four of the five exits (`inbox/rebuilt/<import_id>/`, per run).

- [ ] **The 297 already in quarantine are not reached by this.** §209 repairs a lone session
      *at import*; the numbers shelved before it exist as `QuarantineItem` rows with their
      session files in `data/quarantine/orphan_session/`. Re-importing the original folders
      would pick them up — the ordinary way — but nothing sweeps the quarantine itself. Worth
      one action on the *Refused* tab, or a line in the runbook saying to point the importer at
      the delivery again. **Small, and the operator's call which.**

- [x] **The shared numbers cannot be sold** — 2026-09-10. **Nothing to build: it is a switch**,
      *Settings → Site Settings → Selling → "Hand over an account that is still shared"*
      (`offer_shared_accounts`), off by default and the operator's call by design. Rehearsed on
      a snapshot of the real database: **6 ready / 10 blocked** with it off, every one of them
      first-blocked on `other_sessions`; **16 ready / 0 blocked** with it on. Selling **by
      hand** was never blocked — `manual_sales` lists only *already sold* and *this
      availability cannot be sold*, and other devices are a warning on the drawer. What it
      costs: TG GET and TG-Lion both refuse to credit a number that still has another device
      and wait a day, which is exactly why the setting exists. The free alternative is hours
      away — a session may sign the others out once it is a day old and the app does it right
      before the hand-over (**D57**); all ten clear themselves between 11 Sep 00:09 and 12:55
      local.

### From the first real *Clear all data*, 2026-09-10

- [x] **A username that is already empty reports the clear as incomplete** — done
      2026-09-11. The adapter's `username` step looks first (`get_me().username`) and returns
      early when there is nothing to clear — the shape `photos()` already had — and treats
      `UsernameNotModifiedError` itself as the account already being where the step leaves it.
      Three tests drive the real adapter's `scrub` with a stub client that answers the way
      Telegram does (`test_a_clear_with_no_username_is_not_a_failure.py`), because the fake
      never modelled the error, which is why 1,795 green tests did not have this.

### The record of this build has two §201s

- [x] **`SESSION.md`'s numbering collided on 2026-09-10** — settled 2026-09-11. The second
      series `## §199` … `## §202` is now **§203a–§203d**, between `## 203` and `## §204` where
      it belongs in time; nothing after it moved, so every §204+ reference in the commits and
      in this file still holds. The three `docs/UI-UX.md` references to the second series
      (§200 → §203b, §201 → §203c) and the one inside `SESSION.md` were updated, and a note
      above `## §203a` says which is which for anything that still cites the old numbers.
      The first series (197–203, dated 2026-09-08 to 10) keeps its numbers.

### From the first live run (SESSION §105)

- [ ] **A failed offer burns the number at that buyer, for ever.** `preflight` counts any offer
      that is not `aborted` and whose verdict is not `country_full`/`stopped` as spent — so
      offer 814, `settled/unknown`, where nothing was acknowledged and nothing handed over,
      permanently closed TG GET (**$1.10**, the best price) to `+4915905471498`. A verdict of
      `unknown` means we do not know that anything happened; it should not read as a sale
      attempt the buyer remembers.

- [x] **The operator's re-offer has a control** (done §138). A checkbox under the skipped
      numbers in the sell dialog, shown when any of them is `already_offered` — read off a new
      `SkipReason.kind` rather than the sentence, which carries the buyer's display name. Off by
      default and reset with the buyer. **The flag could not have worked as it stood**:
      `RunPreviewRequest` had no `retry_tried` and `preview_run` called `eligible()` without it,
      so a re-offer would have been minted a confirm token over the un-retried set and refused
      by the run as a different set of accounts (**B15**). The preview applies it now. This is
      what recovers offer 814 and `+4915905471498` — the item above.

- [ ] **There is no standalone sign-out.** The row menu offers Verify / Fresh exit / Hold back /
      Move to Banned·Frozen·Dead·Deleted; the drawer offers Verify now / Sell by hand. The only
      path that signs an account out runs through *recording a hand sale*
      (`accounts.py:578`), so an account whose number reached a buyer without selling cannot be
      closed out without booking a sale that did not happen.

- [ ] **BOT - STAR and NewOne still rehearse nothing.** Both dialogues open at `submit_account`,
      which `dry_run` skips, so their dry runs transmit nothing while the console promises "The
      buyer is greeted" and "read the transcript". TG GET was fixed with its own `/start`
      opener (§105); these two need their own openers observed, not guessed (**D17**). Less
      urgent since §115 removed the *Dry run* button from the selling dialog — a rehearsal is
      no longer a step in the operator's flow — but the API still takes `dry_run` and the
      console still renders one, so the promise is still made where it is still reachable.

- [x] **A rehearsal reports the buyer "Answered"** — done 2026-09-10 (§208). The BUYER
      dimension now reads *"Not contacted"* for a `rehearsed` verdict, which is what a dry run
      is: `dry_run` skips `submit_account`, where both remaining buyer dialogues open, so
      nothing was ever transmitted. VERIFICATION had been reading "Rehearsed" correctly off the
      same field two branches down.

- [x] **Safe mode says one thing** (done §106). The banner is gone — a standing state is not an
      event — and safe mode is an indicator in the header, one click from the switch that moves
      it on the Site Settings page. The sell dialog no longer footnotes it at all.

- [~] **One buyer message can bury a whole run.** TG GET's `/cap` reply is ~200 country lines and
      renders as a single timeline entry. §116 bounded the timeline — it is boxed, capped and
      scrolled inside itself, so it can no longer push the table and the stop control off the
      window — but a single 200-line entry still fills that box. Clamping the *entry* is the
      part still open. The console
      needs to fold a long message behind a summary line.

- [x] **`serve.lock` refuses a restart for a few seconds after a hard stop** (done 2026-11-25,
      **D238**). The lock was decided by `_pid_alive`, whose `OpenProcess` still succeeds while a
      killed process is being torn down, so an immediate restart was told *"Another Saba Center instance is already
      running (pid …)"* when nothing was. The lock is the system's now, held on the open file,
      and goes when the process does; the pid in the file is only for the message.

### The buyer record is stored; nothing reads it yet (SESSION §66)

- [x] **Point reconciliation at the record** (done §96). `reconcile_all` reads `buyer_messages`
      incrementally per buyer — each message with its own timestamp, so a credit verifies the
      sale *when it landed* and a sale nobody recorded is booked on the day the buyer paid —
      and runs six-hourly plus once after every history sync. What to watch on the first pass
      over a freshly connected account: ninety days of `Congrats` lines will book every sale
      the buyer ever paid this account for, including ones the reset wiped, as
      `source = buyer_history`. That is **D24** working, not a bug — read the Sales page once
      afterwards.

- [x] **Other sessions are counted but nothing can clear them (D46).** Done 2026-09-05
      (**D57**): the safe moment is *before* the hand-over, from the account's own connection,
      and both paths take it — a run before its first message, a hand-sale with its
      reservation. Telegram's day-old rule parks the rest as *Waiting* with the date, and the
      hourly `possession_sweep` brings them back. Two settings under *Selling*.

- [x] **A blocked sale has no sign-out action (SESSION §81).** Closed 2026-09-05 as the wrong
      ask: every blocked sale on record was already signed out (**D57**), and the words *sign
      out* named the wrong actor. The row now reads **blocked · another device** with the
      buyer's retry time. When TG GET answers a hand-sale
      with *"active session … Please wait 24 hours"*, the Sales row used to read **blocked · sign
      out** — but there was nowhere on the page to *do* it. The account was marked `sold` by the
      hand-sale, so it is not sellable-by-hand, and `settlement.settle` refuses a non-destructive
      verdict (the reconcile set the offer to `blocked`). The clean fix is a **Sign out** action
      on a blocked sale that resumes settlement for that offer through the one-way door — but that
      touches the safety-critical `log_out` path and wants its own careful session. Until then the
      operator signs out by other means; the Window at least says the sign-out is what is owed.

- [ ] **BOT-STAR is not "connected, never used".** The connected account had **1,500 messages**
      with `@STTAR1_BOT` since 10 Aug — real traffic with a buyer the seeds mark inactive and
      the docs call dormant. Read its replies out of the record, write its markers and
      dialogue, and decide whether it joins the active three (**D23**: a form, a marker set, a
      dry run). *The stored copy went with the 2026-09-01 reset; the chat itself is still in
      Telegram, and `sync_buyer_history` pulls ninety days back on connect.*

- [ ] **A support channel is attached to NewOne as a price feed.** `buyer_channels` row 2
      (peer `4389208643`, the same title as the real price channel, three posts, one of them
      *"This is a support channel. Join this channel to use the bot"*) is `joined · active` and
      has never parsed a price. The profile's Buyer history lists it as *prices for NewOne · 3
      posts*. Detach it on the Buyers page, or mark it inactive; nothing reads a price off it.

- [ ] **The Sales page loads every row of its window into the browser.** Pages of 200 in a
      loop, so the tiles and charts are computed from all of them (§141's fix). Right at 905
      rows; at ten thousand the page will take seconds to open. The summary endpoint already
      carries the tiles' figures — the table could page on the server and the charts read a
      per-day endpoint.

- [ ] **[Q17] What TG GET's `🔓` code unlocks.** Every spam refusal carries six characters
      (`🔓 : TGX0gQ`) — seventeen on this record — and none has ever been sent back to the bot or
      named in its menu. Kept verbatim on the account's note since **D62**; whether it is a cloud
      password, a release token or a support reference is unknown. Ask the buyer.

- [ ] **Two numbers carry two pending sales each.** A sign-out that failed left its offer
      waiting; the number was re-offered and the second attempt settled, and each attempt had
      booked a sale — `447507994891` (2 × $0.40) and `26879265312` ($0.45 verified, $0.60
      pending). **D62** supersedes the first offers; the phantom sales are a person's call, and
      settlement should reuse a pending sale for the same number and buyer rather than book
      another.

- [ ] **Other refusals after the hand-over leave the account `sold`.** *Number verification
      expired … Number deleted or withdrawn* voids the sale (§101) but files nothing; only a spam
      refusal is a fate (**D62**). Decide whether *withdrawn* is `dead` or `deleted`.

- [ ] **Three sign-outs failed on 2026-09-05 on the same 45-second connect timeout** as two
      pre-flight failures — the exit answers, Telegram does not finish the sign-in. Settlement
      retries nothing and the offer waits for a person. A second attempt inside settlement, or a
      longer timeout for the door than for a dial, would have finished all three.

- [ ] **[Q15] NewOne's status words, from the record.** *Open*, *Open again*, *Risk control
      active for this country* and *Time 2h* now sit in `buyer_channel_posts.text` under the
      price they qualify. Read them: a country NewOne has closed still shows a price today, and
      routing can send stock to a buyer that will refuse it.

- [ ] **[Q16] TG-LioN's 7-day spam recovery.** Its channel says an account rejected as spam can
      be recovered from *More → Record buy and sell* within 7 days. Our `rejected` verdict is
      terminal and tracks no such window — recoverable money discarded on a timer nobody is
      watching. The record now carries the dates to watch it by.

- [ ] **A bare-integer price without a `$`.** `+964 | Iraq | 3 | 🇮🇶` is left unread on purpose
      (a bare integer is also what a dial code looks like — `62 | 🇮🇩 | Indonesia`). If NewOne
      keeps dropping the mark on whole-dollar prices, a flag beside the number is enough
      context to allow it. Wait for one real case.

- [ ] **Watch the first heavy top-up.** `sync_buyer_history` runs every 6 hours with a
      500-message page per chat; a chat that produces more than that between passes would lose
      the middle. The busiest chat here runs ~170 messages a day, so there is headroom — but
      confirm it on the logs (`buyer_history.synced`, `pages`) before trusting it.

- [x] **A sighted check of the new screens.** Done 2026-09-01 (SESSION §95): every screen in
      both themes, driven headlessly against a seeded throwaway instance — `scripts/serve_demo.py`
      plus Playwright on the installed Chrome, which is the way round the browser extension not
      rendering `127.0.0.1`. The profile card's buyers and history rows and the *on record*
      panel were among them.

### Fresh exit for unreachable accounts (SESSION §82)

- [x] **The header "Fresh exit · N" acts on every unreachable account** (done §138), exactly as
      this item prescribed: `POST /accounts/reproxy:unreachable`, no phone list, because the
      query is the set — so the count on the button (`AccountStats.unreachable`, over the whole
      inventory) and the action can no longer describe different accounts. A number already
      waiting for a re-proxy is not queued twice, guarded on the **pending queue** rather than an
      idempotency key: a key here lasts for ever and would refuse the next honest attempt.

- [x] **An import retries its own unreachable accounts** (done §84). The import's proofs carry
      `retry_unreachable`, so an `unreachable` verdict queues exactly one `reproxy_and_verify` —
      bounded by an idempotency key per (import, phone) *and* by the retry calling verification
      directly, so its result cannot queue another. A manual *Verify now* and the nightly sweep
      deliberately do not, to keep a provider outage from becoming a stampede.

- [ ] **Dead stock is still on no screen as a number.** Since **D41** an account Telegram refused
      has no inventory row — its pair is in `quarantine_items` — so `/inventory?liveness=dead`
      is empty *by design*, and the operator asking "where are my 53 dead accounts?" is asking a
      fair question with no good answer today. The quarantine tab lists the *files*. What is
      wanted is a **dead-stock view**: a query over `quarantine_items` (`dead_session`,
      `banned_account`) joined to the import, grouped by provider/batch/registration date with
      the verdict Telegram gave, exportable, and counted in dollars once `cost_cents` exists
      (**[Q1]**). Decide at the same time whether the *inventory* should keep a tombstone row for
      a refused account — reversing part of D41 — or whether the report is the right home.

### Found by the first real import of 40 accounts (SESSION §74)

- [x] **The worker runs one task at a time; the docs promise 4–8.** `run_once` claims and
      runs exactly one task, so a 40-account import verified serially at ~20s each — about
      thirteen minutes. `WORKFLOWS.md:59` and `:503` both say "concurrency 4–8", and
      `schedule_scan`'s own docstring implies it. Either make it true or stop claiming it;
      per-account leases (**B23**) already make concurrency safe.
      **Done twice.** §148 made verification four wide, and **D74** (§204) replaced the
      batch it used with lanes, because a batch fixed the throughput and left the thing
      that was actually costing the operator: an import and a run could not overlap in
      either direction. Both documents now name the setting rather than a range.

- [x] **`check_proxies` queues behind every verification.** It is the cheap diagnostic that
      *explains* the verifications — 40 exits dialled in seconds — and it is claimed last,
      so for the whole scan every screen said "exit not working" about exits the preview had
      just proved reachable. Put it ahead of the batch it belongs to, or run it before the
      verify tasks are enqueued.
      **Done by the lanes (D74)**, and not by an ordering: `check_proxies` is housekeeping
      and verification is its own lane, so the probe has a slot of its own and never
      queues behind the work it is meant to explain.

### Left open by the Imports rebuild (SESSION §119)

- [ ] **No way to take delivery of an upload.** `POST /imports` takes a server-side
      `source_path` and `validate_source` confines it to `import_allowed_roots`, so a folder
      that is not already on this machine cannot be imported at all. A real one needs a
      multipart endpoint, archive extraction, a path-traversal guard, a size limit and temp
      cleanup — a backend change with a security review, not a front-end control. The screen
      deliberately does not pretend to offer it.

- [ ] **Cancel does not stop a copy that has started.** `cancel_task` refuses anything past
      `LEASED` and the worker "never starts a DEAD task", so cancelling mid-copy marks the row
      and lets the pairs keep landing. With one worker and no queue the window in which cancel
      does anything is a fraction of a second. Either give the importer a cancellation check
      between pairs, or say plainly in the UI that cancel only un-queues.

- [ ] **A *queued* import cannot be recovered after a reload.** `/imports/active` lists
      unfinished **runs**, and a task the worker has not leased yet has no run row — so an
      import asked for while the queue is busy is invisible to the refresh-recovery hook, and
      a reload drops the operator back on an empty Folder step while their task waits. Seen
      2026-09-02 with eight verifications outstanding. Either have `/imports/active` also
      report `import_path` tasks in `PENDING` with no run of their own, or accept it and say
      so. Browser storage is not the answer: the hook exists precisely so recovery does not
      depend on transient browser state.

- [ ] **The narrow layout is unverified.** Chrome would not accept a width resize while
      maximised, so everything below ~1024px was checked by reading the classes rather than by
      rendering it. Worth one manual pass at tablet and laptop widths.

### Found by the first real *live* run against TG-Lion (SESSION §77)

- [!] **Safe mode is off on the office desktop.** `TGSELL_SAFE_MODE=false` was added to its
      `.env` for the first live run (§77); the laptop's went back to `true` in §78. Since
      **D48** it is never needed to sell — off now only means the guard is gone for
      everything, which is the opposite of what it was set for.

      **Now a click, not an edit** (§106). Settings → Site Settings → Safety has the switch,
      and the answer is stored in the database, so it no longer matters that `.env` is
      machine-local or that the value is read at startup. Still `[!]`: the desktop's own
      `.env` says `false` and no override has been set *there*, so that machine is still
      unguarded until somebody throws the switch on it. This laptop's `.env` was set back to
      `true` when it was copied across.

- [x] **Make the guard dynamic instead of a session-wide switch** (done §96, **D48**). A live
      run defuses exactly the account it is offering, for as long as it is offering it, and
      relocks it after — and every window it opened is shut when the run ends, crash or no
      crash. No `.env` edit, no restart, and never off for an account nobody asked to sell.

- [x] **A run that stops says which numbers are mid-conversation** (done §96). An offer that
      fails *after* the number went over is parked `held` with the reason on the row and
      `needs_attention` on the offer — never quietly back to `sellable`, where the next run
      would offer it again. The three Suriname numbers from §77 pre-date this and were
      released by hand.

### Found by the first real dry run against TG-Lion (SESSION §76)

- [x] **A dry run always ended `unknown`** — done in §76 (`Verdict.REHEARSED`); this entry
      had outlived its fix.

- [x] **`expects_otp` was a dead column** — done in §76 (derived from the dialogue's
      `read_otp` step at seed time); likewise outlived its fix.

- [~] **The transcripts a dry run produces have somewhere to be read** (done §96, *half undone
      by `7d90e19`*). The console still reads the timeline of any account in a run, and *Mark as
      read* still calls `api.reviewOffer` for a reply the classifier could not place — so
      *Replies unread* can go down. What went is the **Runs** menu in the Inventory header: the
      Dashboard's footer carries the newest run and nothing carries the rest, so a console
      closed on an older run is reachable only by typing `/inventory?run=<id>`. See §130.

- [ ] **The seller connection reconnect-loops during a run.** `run.logs` fills with "Server
      closed the connection: 0 bytes read" / "Closing current connection to begin reconnect"
      against `149.154.175.58:443` while a run is in flight. It recovers and the run
      completes, so it is noise rather than failure — but it is the only unexplained network
      behaviour in the selling path, and worth understanding before a long live run leans on
      it.

### Opened 2026-08-28 — the Sell page removal left two things without a UI (SESSION §57)

- [x] **Run monitoring has a home** (done §83). Starting a run opens the **console**
      (`RunConsole`), which polls `GET /sell/runs/{id}/live`: a row per account with its live
      stage, the account it is on with its four dimensions and elapsed time, the timeline from
      the transcript, and **Stop after this account** wired to `POST /sell/runs/{id}/stop`.

- [x] **The console can be re-opened** (done §96). The run it watches lives in the URL
      (`/inventory?run=<id>`), so a reload mid-run comes straight back to it; **Runs** in the
      Inventory header lists every run newest first with a live dot while one is going; and
      the Dashboard's *last run* line opens it.

- [x] **The transcript-review gate has a home** (done §96): the console, reached from Runs,
      with *Mark as read* on any reply the classifier could not place. What is still true is
      that nothing *enforces* reading before `live_runs_enabled` is switched on — the
      Buyers page asks for the buyer's name and says to read first; it does not check.

### Open from the account page (SESSION §50, §55)

- [!] **Click one conversation row on the real account.** The live reader
      (`GET /sellers/{phone}/conversations/{id}/messages`) is proven through the fake gateway;
      the Telethon `read()` has met real Telegram only through the history backfill, which uses
      the same call for bots and channels. A *person* chat has not been opened yet. One click
      settles it; a failure there is a mapping bug (`_peer_for`), not a design one.

- [ ] **A scan stops at 500 dialogs (`DIALOG_LIMIT`), and the export inherits it.** Both
      connected accounts are under a hundred chats, so nothing is missing today; an account past
      five hundred would export a truncated list with no warning. The 500 is a cost decision for
      *inventory* verification (`DIALOG_SCAN_LIMIT`), not for the operator's own accounts — raise
      it for the seller scan, and say on the scan row when the bound was hit. (§67)

- [ ] **The account-side conversations endpoint is still limit-only.** The seller side has the
      paged/searchable/type-filtered `GET /sellers/{phone}/conversations`;
      `GET /accounts/{phone}/conversations` should get the same `Page[T]` + `q` + `type`.

- [ ] **The inventory-side conversations table has `member_count` / `unread_count` and no UI
      for them.** `AccountConversation` is shared; the inventory drawer still draws the old row.

- [ ] **`serve --reload` orphans its child on Windows.** Uvicorn's reloader runs the server as a
      multiprocessing child; kill the parent and the child keeps the port with the *old* code.
      Either drop `--reload` from every launcher and the docs, or make the CLI's single-instance
      check kill a stale child instead of refusing to start.

### Operating the thing

- [ ] **The DEAD *reason* is not persisted.** `verify.done` records the outcome, not the detail
      — so `run.logs` reads `dead` where the gateway said *"auth key is not registered"* or
      *"Telegram holds no authorisation"*. The distinction is commercial: a revoked `.session`
      is **not** a dead phone number, and nothing on any screen lets the operator tell them
      apart. Surface it as a log field and in the account drawer. (31 accounts on this laptop
      are exactly this case.)

- [ ] **A dead-stock report.** Since **D41** a refused account has no row, so this is a query
      over `quarantine_items` (`dead_session`, `banned_account`) joined to the import it came
      from: group by provider, batch and registration date with the verdict Telegram actually
      gave, and export it. The Quarantine tab lists the files but says nothing about *stock* —
      31 of 50 dead on the laptop still appears on no screen as a number. Pair it with filling
      in `cost_cents` (**[Q1]**) so the loss can be stated in dollars.

- [ ] **A rejected account's own history goes with its row.** `account_events` cascades on
      delete (**D41**), so what remains is the audit trail keyed by phone and the quarantined
      pair. Enough to explain *why* a number left, not enough to reconstruct its life. If the
      dead-stock report needs more, copy the events onto the quarantine row before deleting.

- [ ] **Price staleness that cannot be missed.** Readiness already knows. Surface it: a banner
      on Dashboard and Prices — *"prices last seen 2 days ago · 9 accounts waiting"* — one
      button to refresh, and a plain reason when it cannot.

- [ ] **The account drawer shows no offer history.** What an operator wants when an account
      looks wrong is *which buyers have seen this number and what they said*. `offers`,
      `transcripts` and now `buyer_messages` are all keyed by phone.

- [ ] **A machine check on the dashboard.** `tgsell doctor` exists and nothing surfaces it in
      the UI. Widen it — every pin in `requirements.txt`, whether `dist/` is older than `src/`,
      whether `.env` holds what the code reads, schema against models, the Telethon *"no
      library called ssl"* warning — and put it on the dashboard as a strip that goes amber.
      The project moves between machines, and every move has cost a session so far.

- [ ] **Generate the status block instead of writing it.** `tgsell status --markdown`, printing
      the "Where this stands" table straight from the database. It is hand-written today and
      has been wrong for a day more than once — describing another machine's data.

- [ ] **`run.logs` is JSON.** It mirrors `app.jsonl` line for line — right for machines, wrong
      for the person the file exists for. A formatter, not a second pipeline.

- [ ] **Channel prices in the *table* are still stamped when read.** The record now carries the
      posted date (`buyer_price_history`, `source = channel_post`); carrying it through to
      `buyer_country_prices.observed_at` would make a country last posted in July read as July.
      Defensible either way (**D26**); decide before the freshness banner above is built.

- [ ] **TG-LioN's HTTP API is real, and D25 still says no.** The bot's `APIKEY` menu carries a
      key, `Change key` and `Documents API` against `www.TG-Lion.net`. The operator's report
      that it does not work stands — but every price bug so far was a chat-parsing bug an API
      would have avoided. Worth one read of those documents before the next parser is written.

### The CI file

- [ ] **The dependency audit cannot fail.** `.github/workflows/ci.yml` runs
      `pip install pip-audit && pip-audit --strict || true`. The `|| true` swallows every
      finding. Either let it fail, or make it honestly a reporting step that surfaces what it
      found.

- [ ] **No `concurrency` group, so superseded runs keep going.** Add
      `concurrency: { group: ${{ github.workflow }}-${{ github.ref }}, cancel-in-progress: true }`.

- [ ] **No wall on the suite.** `pytest-timeout` is not installed and the job has no
      `timeout-minutes`; the suite runs about five minutes and has wedged for ten once. A wedge
      should fail in ninety seconds **with a traceback**: `pytest-timeout` in
      `requirements.txt`, `timeout = 90` in `pytest.ini`, `timeout-minutes:` on the job.

---

## 🟡 Smaller, and the known-unproven

- [ ] **Dead & broken lists one row per file, so every number appears twice.** A refused pair
      puts its `.session` and its `.json` in quarantine, so eleven dead accounts fill
      twenty-two rows and the same masked number repeats down the table. The badge counts
      numbers (§104) and the list counts files, which is defensible — resolving works per file
      — but it reads as duplication. Grouping by number, with "2 files" on the row and the
      actions folded in, is the obvious next step and changes what those actions mean, so it
      was not done in passing.

- [ ] **The Dead & broken columns truncate to nothing at narrow widths** — `File` renders as
      "9…" and `Note` as "Te…", which is worse than not showing them. Either give them room,
      drop `File` (the number and reason carry the meaning), or move both into a details row.

- [ ] **A delivery folder of sub-folders imports nothing, and says nothing.**
      `D:\projects\SB Pro\Telegram Accounts\Active\` holds **209 sessions across seven
      batches**, and `importing.scan()` does `if entry.is_dir(): continue` — so pointing the box
      at it reports *"Scanned 0 items"* with no hint that the stock is one level down. Recursing
      changes what an import *is* (one folder, one run, one history row), so this is a product
      decision rather than a bug to quietly fix. The cheap half is honest: when a folder has no
      pairs but has sub-folders that do, say so and name them.

- [ ] **The Import button announces itself as its own help text.** The accessibility tree read
      its name as *"You can import without previewing; the same checks run either way"* rather
      than "Import" — the `title` attribute, which is also the tooltip. Observed once (§103) and
      the cause is unconfirmed, so it is written down rather than patched blind. Worth a pass
      over every `title` on a button while someone is in there.

- [ ] **"None of the 0 can be sold yet."** The import report says this when nothing was
      admitted; it should name the number that was taken in.

- [ ] **The import crash paths have never been fault-injected.** The code reads correctly — each
      pair commits inside its own `try/except`, the archive precedes the destructive step, and
      `_mark_failed` finishes the run row — but "the process dies at pair 24", "the row is
      written and the copy fails" and "the copy lands and the row does not" were reviewed and
      not *tested* (§103). The suite has fault-injection for settlement; imports have none.

- [ ] **Five Sales columns have never been seen carrying anything.** `Country`, `Quoted`,
      `Verified`'s pending branch, `Window` and `Source` are all constant across the 456 sales
      on this machine, because every one of them was reconstructed from a buyer's credit message
      rather than sold through a run. They were deliberately kept (§101) — each becomes
      informative the moment the app sells something — but that means the page's own layout is
      unproven against real selling. Look again after the first automated run.

- [ ] **The `refused` pill has never been rendered.** Its logic is tested; no sale on this
      machine is refused, so nothing has drawn it. Same for a `Quoted` that differs from `Paid`,
      which is what the *Paid under quote* tile exists for.

- [ ] **BOT - STAR has never had a dry run.** Everything about it was read from a transcript
      and the live chat, not watched happening through this app: the dialogue, the markers,
      the `/cap` prices and the confirm press are all *configured* and none is *proven*.
      `live_runs_enabled` is off and stays off until a dry run against one or two accounts has
      been read (**C1**). The first live sale to it is the thing to watch, in this order —
      does the receipt arrive, does settlement sign out, does the prefix press find
      `You will get …$`, and does the confirmation land.

- [ ] **What makes BOT - STAR ask for a code instead of a sign-out?** It answers most numbers
      with the receipt and some with *"Enter the code sent to the number …"*. The dialogue
      handles only the common path, deliberately: a `read_otp` step would fire on both and
      spend three rate-limited code requests and 120s on the majority case (**§77**). The code
      branch is a hand-sale until somebody can say what decides it — probably whether the bot
      already holds a session for that number, but that is a guess.

- [ ] **`signout_on_duplicate` is off for all three buyers that can name a duplicate**, so
      those verdicts are recorded and nothing is destroyed on them. What the sentence actually
      means is still unknown: "already registered" / "Number already exists" says the number is
      spent for that buyer, not that the buyer holds the account. Watch one, then decide. The
      flag is one edit on the Buyers page, and `danger_report` says 107 historical replies turn
      on it.

- [ ] **A buyer's *dialogue* is the only part with no UI.** Markers have a good one — the
      Buyers card opens *Markers*, which lists them with their evaluation order, adds one with
      a regex toggle, retires one, and runs **Test against every transcript**, which is
      `danger_report` wired to a button (`GET|POST|DELETE /buyers/{key}/markers`,
      `POST …/markers:test` in `app/server/api/routes/selling.py`). The dialogue has none:
      `PATCH /buyers/{key}` takes `active`, `live_runs_enabled`, `requires_sign_out` and
      `notes` and nothing else, so a workflow can still only be changed by editing the seed and
      writing a migration — which is what §100 had to do for BOT - STAR. For a system whose
      premise is *buyers are data, not code* (**D17**), the dialogue is the half still missing.
      (§100 first recorded this as "no UI for markers either", which was simply wrong: the
      search had only looked in `routes/buyers.py`, and the marker endpoints live next door.)

- [ ] **TG GET's `🔄 Processing, please wait...` is a spinner**, sent 303 times and followed by
      another copy of itself 298 of those. Harmless today because `_handover_acknowledged`
      searches the whole exchange rather than the last line — but an `await` window that closes
      on nothing but spinners leaves `final` as the spinner and the verdict as *unknown*. Worth
      skipping when picking the reply a verdict is read from.

- [ ] **`OperationalError` on `/sellers/{phone}/conversations/{id}/messages`, three times on
      2026-09-01.** Not reproduced, and the cause is now *recordable* rather than guessed:
      §99 made `api.unhandled` log the message and traceback, which it never did. The
      hypothesis to check against the next occurrence is **Telethon's own session file**:
      `_connect_seller` builds a fresh `TelegramClient` per request, every one of them opening
      the same `data/vault/sellers/<phone>.session` — a SQLite database — so an export, a
      drawer read and the five-minute `seller_health` sweep can hold it at once. Both
      SQLAlchemy and `sqlite3` raise a class called `OperationalError`, which is exactly why
      the old one-word log could not settle it. Every logged instance sat beside a Telegram
      `GetHistoryRequest flood wait`, so a long read is at least the trigger. If confirmed, the
      fix is one shared seller client per phone, not one per request.

- [ ] **A failed download is invisible.** `downloadFile` (`app/web/src/components/ui.tsx`) saves
      by clicking a synthetic anchor, which is right for cookies and leaves no blank tab — but a
      500 then lands in a navigation nobody watches: no toast, no console error, nothing. That is
      why §99's export bug read to the operator as a button that did nothing, and why it survived
      long enough to be reported as "failing" rather than "erroring". Fetch the file, check the
      status, and surface a real error before saving the blob.

- [ ] **Two timestamp shapes in one export document.** `chat_export.to_json` writes
      `window.since`/`until` through `iso_utc` (`2026-06-03T08:57:22.181Z`) while each message's
      `at` is whatever `telethon_gateway` put there — `str(raw.date)`, i.e.
      `2026-08-10 09:04:14+00:00`, space-separated and `+00:00`. Both name the same instant and
      both parse, so nothing is wrong today; a consumer that assumes one shape will be surprised.
      One `iso_utc(...)` at the gateway would settle it — check the drawer's rendering first,
      since `at` reaches the frontend too.

- [ ] **`chat_export.to_text` filters its header with `line is head[-1]`** — an identity test on
      a string, kept true only by CPython interning `""`. A chat with no `@username` therefore
      keeps that blank line as well as the trailing one and the file gains a stray gap. Cosmetic
      today; the construct changes behaviour on an implementation detail, which is not a thing to
      leave in a file-format writer. Compare by index.

- [ ] **README quotes the test count four times, and disagrees with itself.** Lines 16, 299 and
      317 say **777** ("across 72 files"); line 134's technology table says **727**. The real
      number is **806 across 76 files** (`pytest --collect-only -q`) as of §99. Three of the four
      have drifted and one was never updated with the others, which is what a hand-maintained
      count always does. Either stop quoting it or have `test_docs_match_the_build.py` assert
      it — it already reads README for other claims.

- [ ] **`FROZEN` at *verification* still reads as `ALIVE`.** `VerifyOutcome` has no
      representation for Telegram's frozen-but-not-banned state, so a `whoami` against a frozen
      session does not flag it. Needs one real observation before the error class is guessed at —
      a wrong guess mislabels healthy stock. *Partly closed by §79:* an operator who meets the
      freeze while selling (TG GET's *"frozen by the company"*, which is parsed) can now mark the
      account **frozen** by hand — a reversible `disposition` (**D42**). What is still open is
      *automatic* detection at verification time, so a frozen number is caught without a sale
      attempt.

- [ ] **[Q17] The seven "key not registered" scan failures (2026-08-27).** Accounts that
      answered `whoami` seconds earlier, through the same exit, in the same process. The scan
      now returns terminally on a revoked session instead of retrying three times, so the
      symptom is cheap. §168 explained one sighting end to end: the error is Telegram's
      `AUTH_KEY_UNREGISTERED` — *our session was terminated from another device* — and the
      device was the buyer's, still signed in to a number that had been handed over nine days
      earlier and came back in an old folder. The seven are not in the database any more (the
      tasks were dismissed); the next one should be read against the record first —
      `buyer_messages.event_phone`, and the row's *other sessions* — before it is called
      unexplained.

- [ ] **[Q18] Should a re-imported number the record knows as handed over be set aside?** §168
      writes the history on its note and leaves it in stock. A number a buyer refused as spam —
      and may still be signed in to — will fail the next run's pre-flight the same way, and one
      a buyer *credited* is theirs to keep. The choices: import it *frozen* with the note; refuse
      the pair at import as `sold_before`, beside `dead_session`; or leave it as now and let the
      note speak. The folder that taught this (`D:\Deepseek\AC files`, 2026-09-06) was old stock:
      seventeen files, thirteen dead at verification, one handed over before. Ask the operator.

- [~] **The Windows P6 flakes — now three sightings.**
      §135 saw `test_the_sign_out_window_is_renewed_for_the_operation_itself` fail once in a
      full run and pass in isolation, while a `vite` build was competing for the machine. It is
      a timing assertion about a defuse window, so load is a plausible cause and the test may
      simply need a budget rather than a wall-clock margin. §27 added a bounded retry to `vault._replace`
      (`WinError 32`). Not confirmed fixed: consecutive clean runs rule one cause out; they are
      not the same as a clean run seen *after* a failure. Leave open.

- [ ] **The Telethon adapter's `dialogs()` against real Telegram** has the 27 Aug run's 10 real
      scans and this laptop's 8 seller scans behind it, and **[Q17]** against it.

- [ ] **Probe duplicates too.** Preview skips the exit probe for pairs already in inventory, so
      a folder of known numbers reports nothing about their exits. Arguably it should.

- [ ] **Three orphan `.session` halves sit in quarantine** on this laptop, each waiting for its
      `.json`. Working as designed; recorded so it is not rediscovered as a bug.

- [ ] **Re-open per machine:** the venv against CI's Python (this laptop: **3.12.10**, matching
      CI and `ruff`'s `py312`; the desktop ran 3.14.3), and `.env` — it is machine-local by
      design, so both `TGSELL_KOOKEEY_*` values return as `[!]` on every fresh clone. Since
      §106, also `git config core.hooksPath .githooks` — without it the pre-commit hook does
      not exist on that clone, and the formatter gate is only CI again.

---

## 🔵 Open questions — need observation, not code

- [~] **[Q13] The NewOne mini app. Read on 2026-09-09 — and it cost nothing.** Their app is a
      Vite build that ships its whole API in one bundle, so the backend, the auth exchange,
      all thirty-three endpoints, the order book and their words for a refusal were readable
      from the operator's own browser **with no account submitted and no sale spent**. Written
      up in [`capture/newone-miniapp.md`](capture/newone-miniapp.md).

      **The reading half is live.** `infra/miniapp/` is a transport beside `bot_chat`, and
      `GET /orders` has been this buyer's price source since that day: **194 countries where
      the channel gave 44**, with capacity, per-country delays and their `high_freeze_risk`
      flag (which closes **[Q15]**).

      **The selling half is built (2026-09-23).** `services/miniapp_selling.py` drives the
      buyer's own HTTP backend — membership → permissions → `send-code (login)` → the code
      from the account's own Telegram → `sign-in` → *"Your account has been added"*. The
      verdict comes from the buyer's `error_code`, and the offer shares pre-flight, possession
      and settlement with the chat path. `supports_automated_settlement` and
      `live_runs_enabled` stay off until a rehearsal has been read (**D53**) — their sell
      screen is why: *"Rejected accounts are deleted right away and can't be returned."*

      **Both switches are on (2026-10-04, §275).** They could not be turned on before: the
      second of them, `supports_automated_settlement`, had **no handle anywhere in the
      product** — no field on `BuyerPatch`, no route, a read-only tag on the Buyers page — so
      **D20** had quietly become self-enforcing. That is fixed and generalised as **D93**, and
      the operator threw the switch from the page (audit `buyer.automated_settlement`). A live
      preview for NewOne now returns `live_blockers: []`.

      **What is left:** one watched live sale to observe the exact wire shape of the success
      response and the refusal envelopes (`capture/newone-miniapp.md` §7); the event stream's
      frame contents, for push-based pending→accepted/rejected transitions only. Nothing has
      been sold to this buyer by a run yet.

- [ ] **[Q19] What counts as *not old* and *not limited* for NewOne?** The buyer publishes four
      order requirements and we enforce one. `require_phone_prefix` is enforced at pre-flight
      (**D92**); `require_not_limited` (*"Account must not be restricted or flagged as spam"*),
      `require_not_old` (*"Account must be newly created"*) and `require_not_used` (*"Account
      must be fresh and unused"*) are parsed into `Order` by the gateway and then dropped by
      `price_sync._quote_from_order` — they reach no column and no check. Read off the live
      bundle on 2026-10-04, `capture/newone-miniapp.md` §7d.

      `require_not_used` is implementable now: *previously sold* is recorded exactly. The other
      two are not answerable from here. **Not old** needs an age threshold the buyer never
      publishes. **Not limited** needs to know whether Telegram has spam-restricted an account,
      which nothing here asks — and it is the expensive one: the four UK numbers TG-Lion
      refused on 2026-09-24 came back `🔴 Spam … No Add`, and at *this* buyer a refusal
      **deletes** the account instead of returning it.

      Needs the operator, or an observation: too lax deletes accounts, too strict closes whole
      countries quietly.

      *Superseded below: the paragraphs about a Chrome HAR were the plan until the bundle
      turned out to answer the same question for free. `scripts/read_miniapp_capture.py`
      still reads a HAR, and a HAR of one real sale is still the way to get the last three.*

      **Confirmed 2026-09-02 (§123), and it is the blocker on selling to the best-paying buyer
      for Eswatini and the Philippines.** Ninety days of conversation with
      `@Virtual_Nuumberr_bot` is two messages — `/start` and *"Choose an app below"* — with 0
      sold and 0 received. There is no chat protocol to script and no dialogue to write; the
      next step is the capture, not code. What it needs is one session with the mini app open
      through `requestWebView` and the requests recorded, after which the `MiniAppAdapter` is
      ordinary work. Marked blocked-on-the-operator because only a real sale produces the
      traffic to observe.

      **The reading half is built (§124).** `docs/OPERATIONS.md` §8 is the procedure and
      `scripts/read_miniapp_capture.py` turns the HAR into a reviewable document with every
      value redacted. What is left is one recorded sale — and, if the app refuses a number, a
      second capture of *that*, because "already sold", "country full" and "active session" are
      the replies a rulebook is mostly made of and a happy path cannot supply them.

- [ ] **[Q2] TG-LioN's withdrawal flow past the network choice.** `/withdraw` answers *Select
      the network to pull:* with TRC-20 | TRX and BEP-20 | USDT. What it asks for next —
      address, amount, minimum, confirmation — is not captured, and nothing should be built
      against a guess. One observed payout settles it. **You cannot take money out through the
      app until this is known.**

- [ ] **[Q1] What an account cost.** `cost_cents` is `NULL` on every account ever imported, so
      no loss and no margin can be stated in dollars. One number per batch from the registrator
      would do.

---

## 🔵 Permanent Account Archive Database and Automated 7-Day Cleanup System

- [x] **Phase A — Read-Only System Audit**:
  - Live database state: SQLite WAL at `data/app.db`, Alembic head `e7a3c9f15b20`, 32 tables.
  - Vault accounts on disk: 1,381 folders, all 1,381 match `accounts` rows.
  - Authoritative payment confirmation rule established: `Sale.verified_at IS NOT NULL` AND `Sale.rejected_at IS NULL` AND `Sale.blocked_at IS NULL`.
  - Audited 102 sold accounts in DB: 94 confirmed paid >= 7 days ago; 8 pending unverified payment; 4 rejected.
  - Identified flaws in existing `retention.py`: only shreds `.session` based on `sold_at`, ignores `verified_at`, leaves folders and sidecars, writes no archive DB record.

- [x] **Phase B — Design & Migration Plan**:
  - Schema specification in [`docs/ARCHIVE_CLEANUP_SYSTEM.md`](ARCHIVE_CLEANUP_SYSTEM.md).
  - 4 normalized models: `AccountArchive`, `ArchiveFile`, `CleanupJob`, `CleanupLog`.
  - Cryptographic file preservation: SHA-256 integrity + AES-256-GCM encryption of sensitive session/credential payloads via `secret_box`.
  - Precise 7-day eligibility policy requiring positive payment confirmation and pre-deletion verification.
  - Full future research queryability for cohorts, sales, revenue, decay times, and audit logs.

- [x] **Phase C — Implementation**:
  - [x] Alembic migration `a8e4c1f92b70` creating `account_archives`, `archive_files`, `cleanup_jobs`, `cleanup_logs`.
  - [x] SQLAlchemy models in `app/server/infra/models.py` (`AccountArchive`, `ArchiveFile`, `CleanupJob`, `CleanupLog`).
  - [x] Archival service `app/server/services/archive.py` (`archive_account`, `restore_account` with SHA-256 + AES-256-GCM encryption via `secret_box`).
  - [x] Cleanup service `app/server/services/cleanup.py` (`evaluate_account_eligibility`, `run_cleanup_job` with dry-run support, safety assertions, and audit logs).
  - [x] Scheduler registration in `app/server/jobs.py` (`cleanup_sold_accounts` every 7 days) & handler in `app/server/worker.py`.
  - [x] REST API routes in `app/server/api/routes/cleanup.py` (`/api/v1/cleanup/status`, `/preview`, `/run`, `/archives/{phone}`, `/archives/{phone}/restore`).

- [x] **Phase D — Verification & Tests**:
  - [x] Automated tests in `tests/test_archive_cleanup.py` (5/5 passed):
    - `test_ineligible_accounts_are_never_deleted` (unpaid, rejected, blocked, recent sales skipped).
    - `test_dry_run_reports_without_deleting_files` (simulation reporting without disk alteration).
    - `test_eligible_account_is_archived_verified_and_cleaned` (strict pre-archive hash check and atomic deletion).
    - `test_restore_reconstitutes_exact_original_folder` (byte-for-byte lossless decryption and recovery).
    - `test_historical_research_queries_work_after_folder_deletion` (full cohort and revenue queries via SQL).
  - [x] Live DB dry-run verified against 102 sold accounts in `data/app.db`: exactly 94 eligible, 8 skipped (unverified payment), 0 failed, 3.91 MB reclaimable space simulated, 0 files deleted.
  - [x] Linter & gates: `ruff check` passed with 0 errors across server and tests.

