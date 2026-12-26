# Bugs

Found on 2026-10-07 on a fresh clone, on a new machine (Windows 11, Python 3.12.10, Node 24.21 /
npm 11.19), by running `start.bat`, reading everything it printed, and tracing each line to its
cause. Branch `dev`.

**Every entry was reproduced or confirmed before it was written down** — the *Evidence* line says
how. Nothing here is a guess from reading code alone. The scope is what that first run exercised,
what tracing it uncovered, and one thing that turned up while verifying the fixes (§10); it is
not an audit of the whole application.

**§12 onward were found on 2026-10-08**, reading the running app — its `run.logs`, its database
opened read-only, and the code those led to — after the operator connected a Telegram account
and sold through it on this machine. The same rule holds: each one was reproduced before it was
written down.

Status marks: `[x]` fixed · `[~]` fixing now · `[ ]` open · `[-]` not a bug (explained below)

| # | Severity | Bug | Status |
|---|---|---|---|
| 1 | High | Ctrl+C cannot stop the app while a browser tab is open | `[x]` |
| 2 | Medium | A second Ctrl+C prints `ERROR: Traceback … CancelledError` and skips the app's own shutdown | `[x]` |
| 3 | Medium | `task.skipped` is logged with an empty reason, and passes that ran are logged as skipped | `[x]` |
| 4 | Low | The page's pre-paint theme script is blocked by the app's own CSP | `[x]` |
| 5 | Low | `/favicon.ico` is answered with the HTML shell, so the browser asks again on every load | `[x]` |
| 6 | Low | The live stream outlives the session that opened it | `[x]` |
| 7 | Low | `npm audit`: one high-severity advisory in a build tool (`source-map-js`) | `[x]` |
| 8 | Low | npm 11.19+ silently skips esbuild's install script, and warns on every install | `[x]` |
| 9 | Low | `serve --host` is accepted and ignored | `[x]` |
| 10 | Medium | A first run refused on one owner field can never be finished from its own form | `[x]` |
| 11 | Medium | The suite — and CI on `main` — has been red since 2026-10-04: one test kept the old wording | `[x]` |
| 12 | Medium | A fifteen-second flood wait on a price channel stops it being read for an hour | `[x]` |
| 13 | High | Inventory: every poll takes the checkboxes and the selection bar away and unticks the Sell dialog; loading breaks the layout | `[x]` |
| 14 | Critical | The 7-day cleanup permanently deletes sold accounts the archive never preserved, whenever the vault is locked | `[x]` |
| 15 | High | Emergency Stop crashes with `AttributeError` and, once past that, the run never halts | `[x]` |
| 16 | High | *Trigger 7-Day Reset* and *Recover Frozen* are refused 422 by the request schema; both buttons are dead | `[x]` |
| 17 | Medium | The sign-out and duplicate safety suites assert nothing when safe mode is on — 19 of 78 fail here | `[x]` |
| 18 | Critical | `UNKNOWN` was added to the verdicts that forbid a sign-out, and a receipt is always `unknown` — so no automated sale could complete at all | `[x]` |
| 19 | Critical | A `sold` reply raises `AttributeError` in the run loop, between the buyer's word and `settle()` | `[x]` |

**How the fixes were proved.** Each new test was watched **fail** with its fix taken back out
(one fix at a time, at runtime, nothing edited on disk) and pass with it in. The reproductions
above were run again against the fixed tree — the same harness, the same Ctrl+C presses — and the
page was loaded again in Chrome. The existing suite was run before and after; see the end of this
file.

---

## 1. Ctrl+C cannot stop the app while a browser tab is open — High

**What you see.** With the app open in a browser — the normal way to use it — pressing Ctrl+C in
the `start.bat` window prints `Waiting for connections to close. (CTRL+C to force quit)` and then
nothing happens. Pressing it again changes nothing. The only ways out are closing every tab or
killing the window, and killing the window skips the app's own shutdown entirely.

**Evidence.** Reproduced against the real app on a throwaway data directory: signed in, opened
`GET /api/v1/events` as the browser does, pressed Ctrl+C once, then again eight seconds later.
**The server was still running 40 seconds after the second press**, the stream still sending its
fifteen-second pings — and the worker still working: a backup ran while the app was "shutting
down".

**Cause.** `GET /api/v1/events` (server-sent events, `app/server/services/live.py`, `stream()`)
loops until the *browser* hangs up. uvicorn's graceful shutdown waits for every open connection
to finish and `serve` set no limit on that wait (`timeout_graceful_shutdown` was unset), so it
waits for ever. The force-quit does not escape it either: it still awaits
`asyncio.Server.wait_closed()`, which since Python 3.12.1 also waits for every connection to drop.

**Fix.** The stream ends the moment shutdown begins: `serve` runs its own `uvicorn.Server` whose
`shutdown()` first calls `live.close_streams()`, and the stream's quiet time wakes on that flag
rather than sleeping blind. A five-second `timeout_graceful_shutdown` bounds everything else (an
export still downloading, a client that never hangs up), so Ctrl+C always ends.

**Fixed in** [app/server/serving.py](app/server/serving.py) (new), `app/server/services/live.py`,
`app/server/cli.py`, `app/server/main.py`. `scripts/serve_demo.py` serves through the same server.

**After.** The same reproduction, one Ctrl+C with a tab open: the stream ended 0.06 s later, then
`Waiting for application shutdown.`, `worker.stopped`, `Application shutdown complete.`, and
`serve` returned 0 — 0.14 s from the key press to the end.

**Tests.** [tests/test_ctrl_c_stops_the_app_with_a_tab_open.py](tests/test_ctrl_c_stops_the_app_with_a_tab_open.py)
serves the real app on a real socket with a signed-in stream open, and asserts it stops before the
five-second backstop could have been what stopped it.

## 2. A second Ctrl+C prints a traceback and skips the app's own shutdown — Medium

**What you see.** The end of the pasted log:

```
INFO:     Shutting down
INFO:     Finished server process [20316]
{"event": "shutdown.complete", ...}
ERROR:    Traceback (most recent call last):
  ...
KeyboardInterrupt
During handling of the above exception, another exception occurred:
  ...
asyncio.exceptions.CancelledError
```

**Evidence.** Reproduced exactly — the same traceback, line for line — by pressing Ctrl+C twice
50 ms apart with no tab open. Compared with a single press on the same build: the single press
logs `Waiting for application shutdown.`, `worker.stopped` and `Application shutdown complete.`;
the double press logs **none of the three**.

**Cause.** A second Ctrl+C is uvicorn's *force exit*, and a forced exit skips the application's
lifespan shutdown. uvicorn then re-raises both captured signals; the second becomes a
`KeyboardInterrupt`, `asyncio.run` cancels every task still pending — including the lifespan task
that was never told to shut down — and Starlette reports that cancellation as
`lifespan.shutdown.failed`, which uvicorn prints as the traceback. The app is not crashing, but it
is not shutting down properly either: the worker is **cancelled rather than stopped**, so its
eight-second grace for in-flight work (`SHUTDOWN_GRACE_SECONDS`) never runs. Work already in a
thread still finishes — the executor is drained before the process exits — so nothing is lost;
the harm is a shutdown path that is skipped and a log that reads like a crash.

**Fix.** The same `uvicorn.Server` runs the application's shutdown even after a forced exit, when
uvicorn skipped it. The lifespan is bounded by its own ten-second wait for the worker, so a forced
exit is still quick, and nothing is left pending for `asyncio.run` to cancel.

**After.** Two presses with no gap between them — the shape of the pasted log — and two 50 ms
apart: no traceback either way; `Waiting for application shutdown.`, `worker.stopped`,
`Application shutdown complete.`, exit 0.

**Tests.** `test_a_second_ctrl_c_still_runs_the_apps_own_shutdown` in the same file.

## 3. `task.skipped` with an empty reason, and passes that ran logged as skipped — Medium

**What you see.** In the pasted log:

```
{"task_id": 4, "kind": "sync_prices_all", "reason": "", "event": "task.skipped", "level": "warning"}
{"task_id": 5, "kind": "sync_price_channels", "reason": "", "event": "task.skipped", ...}
{"task_id": 6, "kind": "sync_buyer_books", "reason": "", "event": "task.skipped", ...}
{"task_id": 18, "kind": "clear_sweep", "reason": "", "event": "task.skipped", ...}
```

**Evidence.** Read off the run, then traced in `app/server/worker.py` (`_execute`) and in the
handlers' return values; the tests in the fix pin each shape.

**Cause.** `task.skipped` was added on 2026-08-28 for the backup's contract,
`{"skipped": True, "reason": "…"}`, and reads `result["reason"]` whenever `result["skipped"]` is
truthy. Two other shapes use the same key and mean different things:

- The sweeps (`clear_sweep`, `twofa_sweep`, `unreachable_sweep`) put **the reason itself** in the
  key — `"skipped": "switched off"`, and `""` when they ran. There is no `reason` key, so the
  reason was dropped.
- The price and books passes (`sync_price_channels` every minute, `sync_prices_all`,
  `sync_buyer_books`) return a report whose `skipped` is a **list of notes** — buyers or channels
  passed over *while the pass worked* (*"no reply to /list — its price channel is carrying the
  prices"*, *"they flag freeze risk on …"*, a channel waiting out a failure). Any one note turned
  a pass that did its work into a `task.skipped` warning with an empty reason. On an installation
  with a connected account that is a warning every minute that says nothing — the opposite of
  what `task.skipped` was built for.

**Fix.** One reading of a handler's result, `worker.declined_because()`, that understands all
three: the backup's `True` + `reason`, the sweeps' reason-in-the-key, and an explicit `declined`
reason that a pass's report now sets only when **the whole pass did not happen** (no account
connected, every account busy, none reachable, nothing reachable from the account). Notes stay
notes and the pass logs `task.done`. The report's `skipped` list and the API responses built from
it are unchanged — `declined` is added only when it is set.

**Fixed in** `app/server/worker.py` (`declined_because`), `app/server/services/price_sync.py` and
`app/server/services/buyer_history.py` (`decline`, at each place a pass gives up before it starts).

**Tests.** [tests/test_a_skipped_task_says_why.py](tests/test_a_skipped_task_says_why.py) — every
shape a handler answers in, and the four lines from the pasted log run through the worker for
real: each now says `switched off`, or the sentence its pass wrote.

*Not changed, deliberately:* `clear_sweep` and `unreachable_sweep` are scheduled while switched
off, decline, and now say `switched off`. Taking them out of the schedule instead (adding them to
`jobs.SWITCHES`) would turn their *Last run* red on Settings → Scheduled work, which colours an
ageing run as a fault whether or not the job is switched on.

## 4. The pre-paint theme script is blocked by the app's own CSP — Low

**What you see.** For anyone using the dark theme, the page flashes white on every load and
reload — the exact thing the script in `app/web/index.html` exists to prevent (*"a white flash on
every reload of a dark app is a real annoyance"*).

**Evidence.** Confirmed in Chrome against the built app: on page load the browser recorded a
`csp-violation` — directive `script-src-elem`, blocked `inline`, **line 9 of `index.html`**, which
is that script. A probe inserting any inline script confirmed none can run.

**Cause.** The script is inline. It was added on 2026-08-24; on 2026-09-15 (§226) the server began
sending `Content-Security-Policy: … script-src 'self'`, which forbids inline scripts — correctly,
and on purpose (*"scripts do not get the same licence"*). From that day the script has been
refused on every load.

**Fix.** The script moves, unchanged, to its own file served from the app's origin
(`app/web/public/theme.js`), loaded by a plain `<script src>` in the head. It still runs before the
first paint, and the policy stays exactly as strict as it is. `app/server/preflight.py` now
watches `public/` too, so `run.cmd` rebuilds the interface when either new file changes.

**After.** Chrome, the rebuilt page: no CSP violation on load, `theme.js` fetched before the
bundle, the stored dark theme on the page, no inline script left.

**Tests.** [tests/test_the_page_keeps_to_its_own_policy.py](tests/test_the_page_keeps_to_its_own_policy.py)
— no inline script while the policy refuses it, every file the page names exists, and the early
script reads the key the React theme writes.

## 5. `/favicon.ico` is answered with the HTML shell — Low

**What you see.** `GET /favicon.ico … 200 OK` after nearly every page in the pasted log.

**Evidence.** `curl` against the running app: `200`, `content-type: text/html`,
`cache-control: no-cache`, and the body is `index.html`. Each page load in Chrome produced another
request.

**Cause.** The app has no icon (`app/web/public/` did not exist). `/favicon.ico` falls through to
the single-page-app route, which answers any unknown path with the shell — marked `no-cache`, as
the shell must be. A browser cannot use HTML as an icon, so it never keeps it and asks again.

**Fix.** A real icon, `app/web/public/favicon.svg` — the rail's own `№` mark in the theme's
accent — declared in `index.html` with `<link rel="icon">`. The browser asks for that file
instead, gets an image, and caches it.

**After.** Chrome asks for `/favicon.svg` (`200`, `image/svg+xml`) and no longer asks for
`/favicon.ico` at all. Same test file as §4.

## 6. The live stream outlives the session that opened it — Low

**What you see.** Nothing, in normal use — which is why it is Low.

**Evidence.** `GET /api/v1/events` is authorised once, when it connects (`require_operator`), and
`live.stream()` then runs until the client disconnects. A sign-out elsewhere, an idle expiry, a
deactivated user, a revoked API key or a screen lock does not end a stream that is already open.

**Cause and exposure.** The browser closes its own stream when it notices — the shell unmounts on
sign-out or screen lock, within the thirty-second session poll — so a person at the screen is not
exposed. A *program* holding a stream with a key or cookie that has since been revoked keeps
receiving events for as long as it stays connected. That contradicts **D80** (*"one check, and the
whole API is behind the curtain"*) and `auth.principal_for`'s own rule that a session must not
outlive its authority.

**Fix.** The stream asks again on every poll, through the same rules as the request that opened
it, and ends when the answer changes: `auth.principal_for(…, slide=False)` plus the screen lock for
a cookie, and the read-only `api_keys.actor_for` for a key. Neither check slides the session's idle
expiry or counts as a use of the key — an open tab must not keep a session alive.

**Fixed in** `app/server/api/deps.py` (`still_signed_in`), `app/server/api/routes/ops.py`,
`app/server/services/live.py`.

**Tests.** [tests/test_the_live_stream_ends_with_its_session.py](tests/test_the_live_stream_ends_with_its_session.py)
— a sign-out, a locked screen, a revoked key; a check that cannot be answered ends the stream;
and asking neither slides the idle expiry nor counts as a use of the key.

## 7. `npm audit`: high-severity advisory in `source-map-js` — Low

**What you see.** `1 high severity vulnerability` during the interface build.

**Evidence.** `npm audit` in `app/web`: `source-map-js` 1.2.1, advisory
[GHSA-68fv-2mgg-jv7q](https://github.com/advisories/GHSA-68fv-2mgg-jv7q) (CVSS 7.5 — a crafted
source map can stall the build's event loop). Pulled in by `postcss` (through `vite`) and
`@tailwindcss/node`.

**Exposure.** Build time only. It is a development dependency and nothing of it ships in the
bundle the app serves.

**Fix.** `source-map-js` 1.2.2 — a patch release inside the range both dependents already accept,
so only `package-lock.json` changes.

**After.** `npm audit`: *found 0 vulnerabilities*. The lockfile changed by exactly three lines —
the version, the tarball and the integrity of `source-map-js` — and `npm ci` installs from it.

**And reaching other machines** (found at the close-out, `todo.md` §6). `run.cmd` installed
`node_modules` only when it was absent, so this fix would have reached no machine that had
installed once already. `preflight modules` now compares `node_modules` with the lockfile package
by package and `run.cmd` installs when they differ, before it decides whether to build
([tests/test_a_pull_that_moves_a_web_package_installs_it.py](tests/test_a_pull_that_moves_a_web_package_installs_it.py)).

## 8. npm 11.19+ silently skips esbuild's install script — Low

**What you see.**

```
npm warn install-scripts 1 package has install scripts not yet covered by allowScripts:
npm warn install-scripts   esbuild@0.25.12 (postinstall: node install.js)
```

**Cause.** From npm 11.19, dependency install scripts are **blocked by default** unless the
project's `package.json` lists them under `allowScripts`. So on this machine esbuild's own install
check never ran, while CI (Node 22, npm 10) and every earlier machine run it. The build still
works — esbuild finds its binary through its platform package — but two machines now install the
same lockfile differently.

**Fix.** Approve exactly the version the lockfile pins — `"allowScripts": {"esbuild@0.25.12":
true}` — as `npm install-scripts approve esbuild` writes it. Pinned, so a future esbuild asks to
be reviewed again. Older npm ignores the field.

**After.** `npm install-scripts ls`: *no packages with unreviewed install scripts*; `npm ci` and
`npm run build` run without the warning.

*Found on the way:* `npm install-scripts approve --dry-run` **ignored `--dry-run` and wrote
`package.json`**. Worth knowing before trusting it to preview.

## 9. `serve --host` is accepted and ignored — Low

**What you see.** `python -m app.server.cli serve --host 0.0.0.0` starts on `127.0.0.1` without a
word.

**Cause.** `serve` declares `--host` and never reads it: `cmd_serve` binds `settings.host`
(`TGSELL_HOST`, default `127.0.0.1`). Found while tracing `serve` for §1.

**Why it is not fixed here.** It is harmless as it stands — the loopback guard refuses every
request whose `Host` is not this machine whatever the bind (`LoopbackOnly`; *"Remote access is a
different product, not a boolean"*) — and both fixes are a decision rather than a correction:
honour the flag (a bind the guard then refuses anyway), or drop it (and break any script that
passes it). Dropping it, or refusing it with a message that names `TGSELL_HOST`, is the smaller
surprise.

**Fix (2026-10-21).** Refused with a message. `--host` no longer has a default; when it is given
and differs from `TGSELL_HOST`, `serve` prints that the address comes from `TGSELL_HOST`, names the
current value, and exits 2 without starting. Passing the address the app binds anyway is accepted,
so nothing that worked before breaks. No launcher in the repository passes the flag.

**Tests.** [tests/test_serve_host_and_banner_port.py](tests/test_serve_host_and_banner_port.py),
red before the fix.

## 10. A first run refused on one owner field can never be finished from its own form — Medium

**What you see.** On the first-run screen, an owner field the server refuses — an obvious PIN such
as `12345` (*"That is a straight run of digits. Choose something else."*), a phone it cannot read
— sends the form back to its first step with that message. Fix the field, send it again, and the
answer is **"This vault already has a key."** — on every try. The screen had just said *"Nothing
has been written yet."*

**Evidence.** Found by accident while setting up the throwaway instances used to verify §1–§5, then
reproduced against a fresh app: the first try with PIN `12345` → `422`, after which the session
reads `initialised: true, users_exist: false`; the corrected retry → `409`, and still no owner.

**Cause.** `POST /auth/setup` creates the vault key and **commits it** before `claim_installation`
and `set_screen_pin` judge the owner fields. When they refuse, the owner is rolled back but the
vault stays, and `auth.setup()` refuses any installation that already has a key. A way out did
exist, and nothing pointed to it: within thirty seconds the screen became the passphrase screen,
to be opened with the key typed into the attempt that had "written nothing", and then a claim.

**Fix.** While nobody has claimed the installation, sending the form again finishes it: the same
passphrase opens the vault the first try made, and the claim goes ahead. That grants nothing new —
`/unlock` then `/claim` already allow exactly this — and a wrong passphrase counts against the same
lockout as `/unlock`. An installation that has an owner, and a passphrase-only setup sent twice,
are refused exactly as before.

**Fixed in** `app/server/api/routes/auth.py`.

**Tests.** [tests/test_a_first_run_that_fails_can_be_sent_again.py](tests/test_a_first_run_that_fails_can_be_sent_again.py)
— the obvious PIN and the unreadable phone, each fixed and sent again (both watched fail with
`409` against the old route), the retry still needing the first try's vault key, and the two
refusals that must not change.

## 11. The suite has been red since 2026-10-04: one test kept the old wording — Medium

**What you see.** CI on `main` failed on its last three pushes — `0c88fec`, `afc8785` and today's
`aa2e7b3` — on both Python versions, every time with the same single failure:

```
FAILED tests/test_p3_settlement.py::TestTheDoor::test_the_mini_app_buyer_cannot_settle_automatically
  Regex pattern did not match.  Expected regex: 'manually'
  Actual message: 'NewOne Receiver is set to settle by hand, so a run may not sign this account
  out. Let runs settle it from the Buyers page.'
```

**Evidence.** The same one failure in this machine's own run of the whole suite on `dev` *before*
any change here, and in the logs of the failed CI runs (`gh run view`).

**Cause.** §275 deliberately rewrote this refusal to name the switch and the page; `afc8785`
(2026-10-04) changed the last two places, and this test — last touched on 2026-09-18 — still
asserted the old word, *manually*. TODO-NOW's full-suite run for §275 came before that commit. The
product is right and the test was stale. Medium, not for the operator's sake but the gate's: a
suite that is always red is one nobody reads, and a real regression lands in the same red.

**Fix.** The test asserts the current words and the refusal's code,
`buyer.settlement_not_automated`, which does not move when the wording does.

**Fixed in** `tests/test_p3_settlement.py`.

## 12. A fifteen-second flood wait on a price channel stops it being read for an hour — Medium

**What you see.** Prices from the buyers' channels — the every-minute, *near-real-time* source —
stop changing for an hour after the account connects. Every pass in that hour logs the same two
skips:

```
"skipped": ["tglion channel TG-Liои We buy frом you: waiting until 07:16 before trying again",
            "newone channel NewOne Receiver News | …: waiting until 07:16 before trying again"]
```

**Evidence.** This machine, 2026-10-08. The account was connected at 06:16 UTC and its first
sync read the buyers' history and both channels at once. Telegram answered the channel reads
with `A wait of 15 seconds is required (caused by GetHistoryRequest)` and `A wait of 12 seconds`.
The database, opened read-only: both channels' `retry_after_at` is `07:16`, an hour on, and all
19 `sync_price_channels` passes logged by 06:31 skipped them.

**Cause.** `price_sync._channel_failed` backs off every failed channel read for
`CHANNEL_BACKOFF`, an hour. The hour is right for what it was written for, a channel the account
has been removed from (`test_a_dead_channel_backs_off_instead_of_failing_the_run.py`), which will
not answer however often it is asked. A flood wait is the opposite case: Telegram names the
moment the read will work again, usually seconds away. The seller's client runs with
`flood_sleep_threshold=0`, so Telethon raises the wait instead of sleeping through it, and
`history()` passes Telethon's `FloodWaitError` through as it is. The back-off kept the error's
words and ignored the seconds it carried.

**Fix.** A flood wait is backed off for exactly Telegram's figure, read off the error. That is
the gateway's `FloodWait.retry_after_s`, or `seconds` on Telethon's own `FloodWaitError` and its
slow-mode kin (`_wait_asked_for`; services do not import Telethon). Every other failure keeps the
hour. `history()` itself is unchanged: five other callers, the selling dialogue among them,
depend on what it raises.

**Fixed in** `app/server/services/price_sync.py`.

**Tests.** Five cases in a scratch worktree at `HEAD` (`tests/` is deleted in this checkout, so
they are not committed): Telethon's `FloodWaitError(15)`, the gateway's `FloodWait(40)` and a
5,400-second wait are each backed off for their own seconds. All three were watched fail on the
old code, each backed off 3,600 s. A removed channel still waits the hour, and a flooded channel
is read again once its wait is over. With the 19 existing test files that exercise price sync:
**198 passed**.

## 13. Inventory: every poll takes the checkboxes and the selection bar away and unticks the Sell dialog; loading breaks the layout — High

**What you see.** On Inventory, every 20 seconds (every 3 seconds after any action) a blue
*"Refreshing inventory rows and counts…"* banner pushes the page down, the checkbox column and
the selection bar vanish, and both come back half a second later. A click in that moment is
lost. In the Sell dialog, the confirmation tick clears itself at every poll, so *Sell* goes dead
unless it is pressed between two polls. While the page first loads, the operator reported the
whole layout looking broken: a banner, the table drawn as a block of grey bars with no column
headings and no checkboxes, no page stepper, no footer, tabs with no counts, and then everything
jumps into place at once.

**Evidence.** On the running app, 2026-10-08, a page observer counted the banner and the
checkboxes through one poll: `0 ms` no banner, 15 checkboxes; `10,150 ms` banner, **0**
checkboxes; `10,607 ms` no banner, 15 checkboxes. A reload captured mid-load shows the broken
layout described above.

**Cause.** `0dab74f` (*keep counts truthful until snapshot loads*, written with another agent)
made `inventorySnapshotState` call a view *refreshing*, and therefore not actionable, whenever
either query was fetching. But the page polls on a timer (`refetchInterval: beat`), so that is
every poll, not only a first load. The page then tied the selection UI to `canBulkAct`:
`onSelectedChange={canBulkAct ? setSelected : undefined}` removes the table's whole checkbox
column, `SellSelectionModal` clears its tick whenever `canSubmit` is false, and the *refreshing*
state shows a banner. The same commit dropped the page stepper, the footer and the tab counts
while loading. And the shared table, which predates it, swapped itself for seven generic
skeleton bars with no heading. `docs/UI-UX.md` §7 asks for the opposite: *"Skeletons matching
the final layout; no layout shift"* and *"The table renders while counters still load"*.

Two smaller faults in the same logic. A pair of answers taken a moment apart while the worker
moves stock, reconciled before both had landed, read as *"totals do not reconcile"* and **wiped
the operator's ticks**. And `?stale=true` could never reconcile: `stats.stale` counts sellable
and held accounts only, while the list's filter counts every state.

**Fix.**
- A poll of the view already on screen stays actionable. Only placeholder rows from the
  previous view (a tab or page change) are *refreshing*. The pair is compared once both answers
  have landed, and a disagreement pauses the actions without wiping the ticks.
  `?stale=true` and a lone `undispositioned` are not compared, since no stats bucket counts
  what they list (`inventorySnapshot.js`).
- The table is always selectable, so the checkbox column never comes and goes. The selection
  bar's *Verify*, *Sell* and *More* are disabled, with the reason on hover, until the snapshot
  is actionable. Every dialog and mutation keeps its own `canSubmit` /
  `runIfInventoryActionable` check.
- Loading draws **skeleton rows on the table's own grid**: the real heading, the checkbox column,
  each column at its width, and the real row height (`DataTable`, so every table in the app gets
  it). Tab counts still on their way are a breathing pill the size of a count (`Segmented`
  `count: null`), never a zero. The page stepper reads `1 / –` (`PageStepper`), the footer reads
  `Worth —`, and the header's state bar keeps its place.
- A tab or page change fades the previous rows in place, unclickable, until the new ones land
  (`DataTable` `replacing`). The loading and change-of-view notices are announced to screen
  readers instead of drawn as banners. Failures and disagreements still get their banner.

**Fixed in** `app/web/src/features/inventory/inventorySnapshot.js`, `InventoryPage.tsx`,
`app/web/src/components/table.tsx`, `app/web/src/components/ui.tsx`.

**Tests.** `inventorySnapshot.test.mjs` (`npm test`): 16 passed, of which 4 are new or
rewritten and were watched fail against `HEAD`'s `inventorySnapshot.js`. `tsc -b` clean. The
build was checked in a scratch worktree on the demo instance (`scripts/serve_demo.py`, port
8766) with the account endpoints slowed to 3 s, *not* in the running app's `dist/`:
- mid-load, every element was already in its final place;
- a tab change faded the old rows in place;
- three refetches changed nothing but the spinning refresh icon, with 26 of 26 checkboxes
  throughout.

`test_inventory_snapshot_ui_contract.py` still runs in CI, because `tests/` is deleted only in
this checkout. One of its assertions pinned
`selected={inventorySnapshot.canBulkAct ? selected : new Set()}`, the line that made the column
vanish. It now holds the selection bar's actions to a good snapshot instead, and a new case
holds the selection itself in place. All 8 pass, and the two changed cases were watched fail
against `0dab74f`'s page.

---

## 14. The 7-day cleanup permanently deletes sold accounts the archive never preserved — Critical

**§14 onward were found on 2026-10-12**, reviewing everything merged since 2026-10-08 (PRs #30–#33:
the permanent archive and 7-day cleanup, the Inventory overhaul, the buyers redesign, the duplicate
and sign-out safety work). Same rule as above: each one was reproduced on a scratch data directory
before it was written down. The live `data/` was opened by nothing here.

**What you see.** Nothing, until the account is needed again. `cleanup_sold_accounts` reports a
clean sweep — `cleaned=1 failed=0` — and the folder under `data/vault/accounts/<phone>` is gone.
The permanent archive has a row for it, with a size and a SHA-256 for every file. Restoring it
answers *"Plaintext storage not supported for account.session"*, and there is no second copy: the
`.session` file holds the auth key, and the auth key **is** the account.

**Evidence.** Scratch data directory, 2026-10-12, vault locked:

```
vault unlocked? -> False
ArchiveFile rows in DB: 2
  account.session    size=32   is_encrypted=False payload=None sha=269b563a69f7
  sidecar.json       size=15   is_encrypted=False payload=None sha=c763f99e9a7e
```

`archive_account` returned without raising, and `cleanup.run_cleanup_job` reads a clean return as
permission to `shutil.rmtree` the folder.

**Cause.** Three things lining up. The payload is sealed with the vault key, and `archive.py` wrote
`if secret_box.unlocked:` around the encryption — so a locked vault produced rows carrying a size
and a checksum and **no content at all**. Its own step-9 verification could not catch it: it hashed
the file on disk and compared it with the hash taken from that same file moments earlier, which is
true of any file that has not changed while being read, archived or not. And `needs_vault=True` on
the job only governs *scheduling* — `jobs.py` says so in its own docstring, "such a job then runs,
correctly declines to do anything" — while the worker defers only on `LockedError`, which this path
never raised. The scheduler fires at startup, which is the one moment the vault is guaranteed
locked.

**Fix.** A locked vault cannot preserve anything and must not pretend to: `archive_account` raises
`LockedError` when there are files to seal and the box is shut, so the worker defers the task and
retries once the passphrase is in. Step 9 now proves the round trip — decrypt what was stored and
check it hashes to the file on disk — rather than comparing a file with itself. And `run_cleanup_job`
asks the same question again from the other side, immediately before the irreversible step: every
file still in the folder has a sealed row, with a payload, under the checksum it has right now
(`_files_not_preserved`). A locked vault now lets the whole job out rather than marking every
account failed and moving the 7-day clock on as though the sweep had happened.

**Fixed in** `app/server/services/archive.py`, `app/server/services/cleanup.py`.

**Tests.** `tests/test_archive_cleanup.py`: a locked vault raises and the credential is still on
disk afterwards; an archive step that returns successfully while preserving nothing is refused and
logged `failed_archive_incomplete`. Both were watched fail on the old code — the first deleted the
folder. The full happy path was proved end to end on a scratch vault as well: archive, cleanup,
delete, restore, and the restored `account.session` compares byte-for-byte with the original.

---

## 15. Emergency Stop crashes, and once past that the run never halts — High

**What you see.** *Emergency stop* on a live run answers 500. The run carries on selling.

**Evidence.** Scratch database, 2026-10-12:

```
--- calling request_stop(emergency=True) ---
RESULT: AttributeError: 'SellRun' object has no attribute 'offers'
```

**Cause.** Four faults in one twenty-line branch, none of which the suite would have caught,
because nothing exercised it:

- `for offer in run.offers` — there is no `offers` relationship on `SellRun`. `models.py` declares
  eleven relationships and this is not one of them. The endpoint raised before anything was stopped.
- `offer.verdict = "aborted"` — `Verdict` has no such member, and the column is built with
  `validate_strings=True`, so the flush would have raised next.
- `offer.stop_reason = …` — `Offer` has no such column. A declarative class takes the attribute
  silently and never writes it.
- `run.state = RunState.STOPPED`, while `_stop_requested` — the flag the run loop reads between
  accounts — tested `is RunState.STOPPING` only. So even with the three above fixed, the operator
  would press the button, the row would read *stopped*, and every remaining account would still be
  handed over. This is the one that matters: the other three fail loudly.

**Fix.** The offers come from a query. The aborted ones take `Verdict.STOPPED` — which exists, and
is not destructive — with `error_code`/`error_detail` carrying the reason, which is what the console
already reads. `_stop_requested` recognises `stopped` as well as `stopping` and returns the *reason*
rather than a bare flag, so the run also closes under the reason it was actually stopped for instead
of having `emergency_stopped` overwritten with `stopped_by_operator`. Accounts whose turn had not
come are handed back to stock.

**What it deliberately does not do.** Stop mid-settlement. The loop still reads the flag between
accounts, so the number currently in the door finishes going through it — OPERATIONS §3 promises
exactly that, and abandoning an account half-way through a hand-over is worse than selling one more.
An offer past pre-flight is left untouched for the same reason: its row is the only record that the
number went over.

**Fixed in** `app/server/services/selling.py`.

**Tests.** `tests/test_emergency_stop.py`, four cases: the run stops and untouched stock is freed
while a mid-handover offer is left alone; the loop's own flag answers with the reason; an ordinary
stop still only *asks*; a second press is a no-op. All four were watched fail on the old code.

---

## 16. *Trigger 7-Day Reset* and *Recover Frozen* are refused before they are reached — High

**What you see.** On Inventory's *2FA waiting* tab, *Trigger 7-Day Reset (n)* does nothing. On the
*Frozen* tab, *Recover Frozen to Active Stock (n)* does nothing. Both answer 422.

**Evidence.** `BulkAction` validated directly, 2026-10-12:

```
  release          ACCEPTED
  verify           ACCEPTED
  reset_2fa        REJECTED -> ValidationError
  recover_frozen   REJECTED -> ValidationError
```

**Cause.** Both workflows were written end to end — a button on each tab, a `BulkActionKind` in
`client.ts`, a branch in `routes/accounts.py` — and the `pattern` on `BulkAction.action` was left
listing neither. FastAPI validates before the route body runs, so the implemented handlers were
unreachable from the application that shipped them. The two features are the headline items of
todo §17.

**Fix.** Both added to the allowlist, which stays an allowlist — an unknown action is still refused.

**Fixed in** `app/server/api/schemas.py`.

**Tests.** `tests/test_bulk_action_contract.py` reads the `BulkActionKind` and `AccountFate` unions
out of `client.ts` and asserts the API accepts every one of them. Restating the list in the test
would have drifted the same way the pattern did, which is the whole bug; it is checked against the
source the frontend actually compiles. Watched fail on the old pattern.

---

## 17. The sign-out and duplicate safety suites assert nothing when safe mode is on — Medium

**What you see.** `pytest tests/` on this machine: **19 failed, 59 passed**, every failure reading
`assert 'duplicate' in 'telegram.safe_mode'` or its like. The commit that added them records
*"pytest passed 68/68 tests cleanly"*.

**Evidence.** 2026-10-12, this checkout, with the repo `.env` as it stands (`TGSELL_SAFE_MODE=true`).

**Cause.** `settle()` refuses on safe mode *before* it reaches the eligibility reasoning these
suites exist to prove. Their `test_env` fixture isolates the database, the settings, the vault and
the gateway, but `safety.active()` reads `app_settings.safe_mode()`, which falls through to the
live `.env`. So the tests passed or failed on whether safe mode happened to be off on the machine
running them, and where they passed, the invariant was never exercised.

Production behaviour is not affected, and errs safe: safe mode refusing first is the more
conservative outcome. It is the *proof* that was missing — and these are the suites standing behind
"a duplicate never signs an account out".

**Fix.** The fixtures pin safe mode off, so the tests assert the sign-out rules themselves. Safe
mode is an orthogonal operator guard with its own coverage.

**Fixed in** `tests/test_selling_duplicate_safety.py`, `tests/test_sign_out_eligibility_and_safety.py`.

---

## 18. `UNKNOWN` forbids a sign-out, and a receipt is always `unknown` — Critical

**What you see.** The buyer takes the account, says so, and nothing else happens. Two hours later
TG GET answers:

```
Cannot verify the account with number +5354852174, you have an active session
you haven't logged out from. Please wait 24 hours to verify the number
```

No credit, and the account is still ours and still signed in.

**Evidence.** The operator's own TG GET chat, read live on 2026-10-12: `+5354852174` and
`+5351592101` sent at 11:41, both acknowledged at 11:41 with *"- Account received … Price ( 0.40 )
! Account will be automatically verified after 7200 seconds"*, and both refused at 13:41 — exactly
7200 seconds later — with the line above. Balance unchanged at `1.6$`, *Verified accounts: 84,
Unverified accounts: 0*.

**Cause.** `15834df` added `Verdict.UNKNOWN` to the list of verdicts that make `owed_sign_out`
false in `_offer_one` and `_offer_one_miniapp`. **A receipt is always `unknown`.** The `sold`
markers match the buyer's later *credit* — TG GET's *"has been verified and … has been added"*,
TG-LioN's *"Congrats … Add"* — and never the acknowledgement that arrives hours before it.
`classify` reads a receipt as *no marker matched*, which is correct, and is the whole reason
`Offer.handover_ack_at` exists as a fact rather than a verdict: its own docstring says *"no marker
sets it, and no classification can"*.

So `owed_sign_out` was false for every receipt there is, `settle()` was never called, the account
was never signed out — and both chat buyers refuse to credit while our session is live (**B7b**,
**N16**). `settlement.check_sign_out_eligibility` was written for the opposite rule and admits
exactly this case; the two halves of the same decision disagreed, and this was the half that was
wrong.

**Fix.** `UNKNOWN` comes out of both lists. What holds the door is the four conditions around it,
unchanged: an explicit receipt naming **this** number, a standing sign-out requirement, no refusal
after the acknowledgement, and a positive price with a real timeframe.

**Reproduced with mocks.** `tests/test_run_offers_end_to_end.py`, in-memory Telegram, scratch
`TGSELL_DATA_DIR`, no live account touched: seed one sellable number and one buyer with its own
shipped markers, script the buyer to answer with the operator's verbatim receipt, and run
`run_offers`. With `Verdict.UNKNOWN` put back in the list, **six** of that file's tests fail — every
one that depends on a receipt reaching the door.

**Fixed in** `app/server/services/selling.py` — `_offer_one` and `_offer_one_miniapp`, the
`owed_sign_out` expression in each.

**Pinned by** two files, and it takes both:

* `tests/test_receipt_handover.py` — the operator's two real receipts parse into a price and a
  window, they classify as `unknown`, and an offer in exactly that shape settles; a receipt naming
  a different number still settles nothing.
* `tests/test_run_offers_end_to_end.py` — the hand-over driven through the **run**, for each
  buyer's wording, with the receipt's own window (7200 s / 64800 s) winning over the buyer's
  standing one, the sale written *pending*, and the archive and purge recorded either side of the
  sign-out.

The second one is not a luxury. Putting the bug back leaves `test_receipt_handover.py` **green**:
it exercises `check_sign_out_eligibility` and `settle`, which were always on the right side of this
rule. Only a test that drives `_offer_one` sees the half that was wrong.

---

## 19. A `sold` reply kills the run before settlement — Critical

**What you see.** The buyer pays, the run is marked **failed**, the account is never signed out,
and every number left in the batch goes unoffered. `run.logs`:

```
run.failed  error="'OfferOutcome' object has no attribute 'verification_seconds'"  run_id=1
run.finished  counts="{'sold': 1}"  earned_cents=45  state=failed
```

**Evidence.** Reproduced on 2026-10-12 by driving `run_offers` end to end against the in-memory
Telegram, with TG-LioN's own two replies scripted: the receipt, then `Congrats +52… Add 0.45$`.

**Cause.** The same commit as §18 added the settle gate's `has_sale_reqs`:

```python
has_sale_reqs = (result.price_cents is not None and result.price_cents > 0) and (
    (result.verification_seconds is not None and result.verification_seconds > 0)
    or (buyer.verification_seconds is not None and buyer.verification_seconds > 0)
)
```

`result` is an `OfferOutcome`, which had no `verification_seconds` — the field of that name lives
on `Classification`, which is a different object. `and` short-circuits, so the attribute was only
ever reached when `price_cents` was positive, and `OfferOutcome.price_cents` is set **only on a
`sold` verdict**: the one case the check exists for. The raise lands between the buyer's word and
`settle()`, inside the per-account `try` whose only clause is `finally`, so it unwinds the whole
loop. TG-LioN credits instantly on most countries, which makes this the common happy path.

Nothing in the suite drove `run_offers`; every other test exercises the pieces around it.

**Reproduced with mocks.** Same rig as §18, scripting TG-LioN's two replies — the receipt, then
`Congrats +52… Add 0.45$`. With the fix taken back out, **four** tests fail and the log carries the
`AttributeError` verbatim with `state=failed`.

**Fix.** `OfferOutcome` carries the window it was judged on — the same one that set
`offer.verification_deadline_at` — and both offer paths fill it in.

**Fixed in** `app/server/services/selling.py` — the `OfferOutcome` dataclass and the return of
`_offer_one` and `_offer_one_miniapp`.

**Pinned by** `tests/test_run_offers_end_to_end.py`: the instant credit, the receipt whose credit
lands hours later, and a two-number batch whose second number is only reached because the first
one's sale did not take the loop down.

---

## How §18 and §19 were proved, and what is still unproven

**The rig.** `tests/test_run_offers_end_to_end.py` drives the real `run_offers` against
`FakeGateway` and a scratch data directory: a real buyer row with its own shipped markers, a real
confirm token over the exact numbers, real pre-flight, real possession handling, real settlement,
real reconciliation — and **safe mode on**, as it is in production, so what carries each sign-out
is the run's own per-account defuse window (**D48**) rather than a setting the test turned off.
`data/`, the live vault and the production `.env` were opened by nothing; no Telegram account was
signed out, submitted or revoked.

**Each fix was watched fail.** One fix taken back out at a time, nothing else changed: §18 → 6
failures, §19 → 4 failures, each with the fix restored immediately afterwards.

**The door was proved shut as well as open.** The same file asserts that a duplicate, a refusal, a
two-step demand, a reply nobody can read, silence, a receipt with no price, a receipt with no
window anywhere, and a persistence failure mid-settlement each leave the credential on disk, the
offer `signed_out = False` and no `Sale` row — and that a stop between accounts leaves the next
number unoffered while the one in the door finishes going through it.

**Gates.** `pytest tests/` **110 passed** · `ruff check` clean · `ruff format --check` 122 files
clean. No frontend file and no shared schema changed, so the frontend gates were not required.

**What remains unproven.** The fixed code has not completed a **live** sale. Everything above is
the in-memory Telegram, which ends an authorisation without touching the vault and never makes a
buyer wait — so timing, flood waits, and the real `log_out` are outside what these tests can say.
The first live run should be a single number, watched.

**Also outstanding, and not fixed here.** The two numbers TG GET acknowledged on 2026-10-12 are not
in inventory — they were handed over outside the app — so nothing in the app can sign them out.
They are recoverable only by hand, before TG GET's 24-hour re-check.

---

## Not bugs

Things the first run printed that look wrong and are not, so nobody spends time on them again.

- `[-]` **`(!) Some chunks are larger than 500 kB`** (Vite). A size advisory, not an error: one
  347 kB (gzip) bundle served from this machine to this machine. Splitting it is an optimisation
  with its own risks, not a fix.
- `[-]` **`backup.skipped_locked` / `task.skipped` for `backup` at start-up and after signing
  out.** By design: the vault is locked, a backup could only be plaintext, so it declines and says
  why; unlocking re-arms it (`jobs.rearm_vault_jobs`).
- `[-]` **`tz_offset=360` on `/reports/dashboard`.** Correct: the client sends
  `-getTimezoneOffset()`, minutes *east* of UTC, which is what `reporting.dashboard` documents
  (*"Dhaka is +360"*).
- `[-]` **The exit code after Ctrl+C.** `serve` swallows the `KeyboardInterrupt` — as
  `uvicorn.run` did, and `serving.run` still does — so it exits 0 and `run.cmd` does not show its
  *"another instance is already running"* message.
- `[-]` **`app/package-lock.json`** (untracked, 82 bytes, empty) was made by an `npm` command run
  in `app/`, which has no `package.json`. Not committed; deleted at the close-out. `main`'s latest commit
  (`aa2e7b3`, *update*) committed the same kind of empty stub at the root, `package-lock.json`;
  it does nothing, and `dev` does not have it.

---

## The suite

- **Before** — `dev` at `afc8785`, this machine, before any change here, in a worktree of its own:
  **2,245 passed, 5 skipped, 1 failed** — the failure is §11. (The runner process was ended from
  outside during its last group — exit 1, no traceback, no summary — so those 29 files were run
  again on their own: 260 passed.)
- **After** — the whole suite on `3aae27f` (every fix but §10 and §11): **2,285 passed, 5
  skipped, 1 failed** — the baseline's 2,245 plus the 40 new tests, and the one failure is §11's
  stale test, fixed in the commit after (its file then ran 26 of 26). §10's route change was
  covered by every test file that exercises first-run setup (27 + 25 passed).
- **New tests** — 45 across five files, each watched fail with its own fix taken back out and
  pass with it in; the existing test files nearest every change were run after each fix.
- **CI** — green on the pushed branch, every job (secret scan, server on Python 3.12 and 3.14,
  web build), for both `a950c59` and `d286e53` — the first green run since `main` went red on
  2026-10-04.

---

## 2026-10-19 — pre-merge review, batch sign-out, proxy protocol, TG Lab (PRs #36–#39)

Full detail and proofs are in `SESSION.md` (this date) and `lessons.md` §18–§20. In brief, the
bugs this session found and fixed, each with a test that fails on the old code:

- **Critical — path traversal to `rmtree`.** `DELETE /api/v1/imports/incoming/{id}` joined the id
  to a path and deleted it; on Windows `..%5C..%5Cdata` escaped to the data folder, reachable with
  a friend's `imports.run` key. Ids are now validated to the minted shape.
  (`tests/test_network_and_remote_imports.py`)
- **Critical — a failed sign-out was written as a sale.** `log_out()` swallowed every error, so a
  timed-out sign-out settled the account **sold** with our session still live. Only Telegram's 401
  counts as signed out now. (`tests/test_dial_refusals_and_sign_out.py`)
- **High — the whole app was reachable off-machine.** Binding `0.0.0.0` plus a `key=`-anywhere
  bypass exposed the unauthenticated window/stop, sign-in and health routes to the WiFi, a
  DNS-rebinding page, and the tunnel. Other devices now reach only the delivery routes, with a key.
- **High — live accounts filed banned+dead.** `"ban" in str(exc)` matched Telegram's spam-limit
  text; dial refusals are classified by typed error now. (`test_dial_refusals_and_sign_out.py`)
- **High — SOCKS5 accounts refused at import.** Three copies of the proxy-protocol rule overrode the
  sidecar (a declared SOCKS5 exit on :8080 dialled as HTTP; `socks5h` dialled **direct** from the
  operator's IP). One rule now (`domain/proxy_kind.py`); unknown kinds refuse rather than dial direct.
  (`tests/test_proxy_kind_rule.py`)
- **Medium — the test suite wrote to the live `data/app.db`** (no isolation) and **killed itself**
  (a stop test SIGTERM'd pytest at test 45, so prior "all passed" counts were single-file runs). An
  autouse `tests/conftest.py` isolates every test; the stop is mocked.
- **Medium — the cleanup sweep re-archived every sold account on every run** once sessions were
  kept; it now skips the already-cleaned. **The model indexes were never in a real database**
  (migration `b3d9e2f47a61`). The upload portal's inline script was blocked by the app's own CSP
  (per-response nonce). `tunnel.bat` crashed on every run (a `)` inside an `if` block).

Added **TG Lab's real exit-routed client** (#39): "Open through exit" launches a real Telegram
behind the account's own exit via a loopback SOCKS5 bridge that refuses to run without an exit.

**The suite — after:** **188 passed**, 0 failed (the whole suite now runs to the end). CI green on
`#36`–`#39` (secret scan, server on Python 3.12 and 3.14, web build).

**Still outstanding (the operator's):** rotate the NodeMaven proxy password (in git history);
run the first live import of `AC files/Battch01` and a TG Lab open (both need the vault unlocked);
`opentele`/PyQt5 were trialled for a session export and removed (unused, not exit-routable, ~149 MB).


---

## 2026-10-20 — one number, one sale, per buyer (the whole-project read, finding 1)

Read from `docs/TODO.md`, where it had led the backlog since 2026-09-23 as *reproduced, not fixed*,
and reproduced again here before anything was changed.

- **Critical — a re-sale to the same buyer failed the run after the hand-over.** `sales` is unique on
  `(buyer_id, account_phone)` (migration `b8d4f6a20c37`); `settlement.settle()` and
  `manual_sales.record()` looked a sale up by `offer_id` alone and inserted. A number the buyer refused
  after the hand-over (sale voided) or whose sign-out failed (sale pending), released and offered again
  with *Offer again*, met the index as `IntegrityError` **after** the number and its login code had
  gone over: the run `failed` with the SQL string as its reason, the rest of the batch was never
  offered, and the account sat *held · awaiting sign-out* with no retry that could pass. The hand-sale
  panel answered the same case with a 500. **Fixed:** `services/ledger.py` books every pair's sale —
  a refused or pending row is re-opened for the offer that sold the number (a price difference is a
  `SaleAdjustment`, **B19**); a paid row is refused in words, and pre-flight and the preview refuse it
  before a byte is sent, even under *Offer again*. A write race is asked again once, then refused in
  words. (`tests/test_one_sale_per_number_per_buyer.py` — 8, 6 watched red; the log line was the
  finding's own: `UNIQUE constraint failed: sales.buyer_id, sales.account_phone`.)
- **High — a credit that differed from its receipt was counted twice.** `_finalize_sale` booked the
  difference as a `SaleAdjustment` *and* overwrote `sale.price_cents` with the credit, so every
  B19 reader (`price + adjustments`: the Sales row and net, the Dashboard's *earned*) read 0.55 for
  a 0.45 receipt credited at 0.50. Those that ignored adjustments (Sales *received*/*pending*, the
  run's *booked*, the buyer card, the bell, `/health`, `tgsell sales`) never saw an operator's own
  correction. **Fixed:** `ledger.restate` keeps the booked figure and books the difference once,
  against the net; every money reader sums `ledger.net_sql()`. (`tests/test_a_credit_is_counted_once.py`
  — 4, all red before.)

---

## 2026-10-20 — TG Lab: one exit, the account's own (the TG Lab review, T1)

- **High — TG Lab's Telegram and its *Live OTP* signed one account in from two IPs.** The exit
  bridge read the exit from the sidecar — the exit the account was *imported* with. Every dial
  reads the account's row (`account.proxy_id`), and *Change proxy*, *Fresh exit* and a move to a
  proxy account change the row and leave the file alone. After any of them the GUI left through
  the old exit (dead, often) while the code was read through the new one. **Fixed:**
  `proxies.current_exit()` is the one answer — `build_credential` and the bridge both ask it; an
  account whose exit was cleared is refused, never given its old one back; a running bridge
  follows a changed exit on the same port.
- **High — *Fresh exit* moved NodeMaven accounts back onto kookeey, on its own.** The same root:
  `reproxy` composed its fresh sessions from the sidecar. An account moved to NodeMaven was
  rotated from its old kookeey template, so the hourly unreachable ladder — automatic — undid the
  operator's move; an account on a saved exit chosen by hand was taken off it the same way.
  **Fixed:** it rotates the exit the account is on now; the sidecar's template is used only while
  the account is still on the provider it was imported with (it resolves with today's kookeey
  password, where a row a past rotation stored keeps the password of its day).
  (`tests/test_tglab_uses_the_current_exit.py` — 7; 4 watched red, the other 3 pin what must not
  change.)
- **High — four ways to a Telegram that skipped the exit were still on TG Lab's page** (T2): the
  Telegram Web panel was the mock sign-in lessons.md §20 says was replaced — it drew *Live Session
  Active* and a made-up user id, and its *Launch .exe* opened Portable with no bridge;
  `POST /tglab/launch/portable` opened the **shared** profile with no proxy by default; Android's
  *open blank* installed and launched the app with no exit; *Launch Desktop* opened the operator's
  own Telegram. **Fixed:** all four removed (route, function and panel); a Portable launch now
  always takes the account's phone and its own profile; Android's emulator is started on its own
  (*Start emulator*), never the app.
- **Medium — *Kill Telegram* ended every Telegram on the machine** (T3) — `taskkill /F /IM
  Telegram.exe`, the operator's own included. **Fixed:** *Close* ends only the process whose
  `-workdir` is this account's profile (`softwares.close_portable`), and closes its bridge.
  (`tests/test_tglab_no_way_around_the_exit.py` — 4, all red before.)
- **Not a bug, corrected:** the review said the shared Portable profile looked signed in. It is
  not — no `D877F783D5D3EF8C/maps`, and its log has no traffic past the start-up lines.
- **Found with T2, gone with it:** the bundled APK is `org.telegram.messenger.web` (12.9.0, read from
  its manifest); Android's *open blank* launched `org.telegram.messenger` — the Play Store build — so
  on an emulator with only the bundle it installed Telegram and then failed to open it.

---

## 2026-11-01 — the selling path, the worker and the door (the repository review, PR #44)

Found by reading `worker.py`, `settlement.py`, `selling.py` and the selling routes against the
rules in `docs/PRODUCT.md` §6, and confirmed in the tree before being written down
(`docs/REVIEW-2026-11-01.md` §5 has the evidence line by line). Each fix has a test that was
watched **red** on the old code and **green** on the new — the same rule as every entry above.

- **High — `GET /sell/recovery` was a mutating endpoint.** It ran `settlement.recover()` on every
  request: every offer in flight aborted, their accounts back to stock, every running run paused.
  A browser prefetch or a probe during run #30 aborted the account the run was mid-offer on, and
  the balancer then read the seller as free — two scripts in one buyer chat. The GET now reads
  what the last pass found; the pass is `POST /sell/recovery`, refused while a run is going.
  (`tests/test_the_recovery_endpoint_only_reads.py`)
- **High — a confirmed live run died if it queued more than five minutes.** The token's TTL was
  checked when the *worker* started the run, and the balancer holds `sell_run` back while every
  connected account is mid-run; `max_attempts = 1`. Confirmed at 10:00 behind run #24, admitted
  at 10:12: *"That confirmation has expired"*, no run row, one dead task. The token is verified
  and spent at the click; the queue carries the set's fingerprint, never the raw token.
  (`tests/test_a_confirmation_is_spent_at_the_click.py`)
- **High — a due exclusive task drained every lane for the length of a live run.** Settlement
  enqueued `purge_sessions` (exclusive) on every sign-out, so the first sale of a batch stopped
  the login-code read for an open hand sale, the settlements, the verifies and the price passes
  until the last number had been offered. `purge_sessions` is ordinary maintenance (it prunes
  rows; session files are kept), and a drain never begins while the sell lane is carrying a run.
  (`tests/test_a_backup_does_not_drain_the_lanes_under_a_run.py`)
- **High — leases were shorter than the work they guard and never renewed.** A fixed 300 s task
  lease and a 120 s account lease, against a scrub `claim_one`'s own docstring records at nine
  minutes: past the expiry the number left `busy_accounts` and a verify, a login-code read or a
  run's pre-flight could open the same session file mid-clear (**I6**). A heartbeat renews both
  leases for as long as the handler runs. (`tests/test_a_lease_outlives_a_long_dial.py`)
- **High — `synchronous=NORMAL` under WAL made "the sale before the sign-out" non-durable.** A
  power cut could roll back the sale commit *after* `log_out()` had run. `synchronous=FULL`.
  (`tests/test_the_sale_commit_is_durable.py`)
- **Important — no breaker on consecutive settlement refusals.** The vault gone read-only or the
  sign-out exit dead refuses every account the same way, after each has been handed over; a run
  walked all 300 into the buyer's hands, live and unpaid. Two refusals in a row with the same
  code stop the run (`stop_reason = "settlement"`).
  (`tests/test_two_refused_sign_outs_stop_the_run.py`)
- **Important — `enqueue` returned any row carrying an idempotency key, whatever its state.**
  Once a settlement had died, *Settle* answered 202 with the dead task for the life of the
  database; a hand-sale's `watch:<offer>` chain never restarted. A key deduplicates what has not
  run yet; a finished row keeps a key of its own (`key#id`). The settle task now names its account
  so the per-account guard can see it. (`tests/test_a_spent_key_does_not_block_new_work.py`)
- **Important — the scheduler failed silently and all-or-nothing.** One job whose switch or
  enqueue raised rolled back every other job's turn, every tick, and the tick's exception vanished
  into `contextlib.suppress`. Each job runs in its own savepoint and is logged by name; a failing
  tick is logged once and then every 120th. (`tests/test_the_scheduler_fails_one_job_at_a_time.py`)
- **Important — a cancelled task was rewritten as a success.** `cancel_task` marks a running
  import DEAD; when its thread returned, `_execute` wrote DONE over the operator's decision.
  (`tests/test_a_cancelled_task_stays_cancelled.py`)
- **Medium — `claim_one` re-leased an expired lease without an attempts ceiling**, so a handler
  that took the process down came back on every restart (attempts 4/3, 5/3, …), and startup gave
  back only *expired* leases although the PID lock had proved every lease dead. The claim is a
  compare-and-set now. (`tests/test_a_lost_lease_is_not_another_attempt.py`)
- **Medium — a blocked preview still minted a confirmation** (`docs/TODO.md`, 2160): the token was
  issued above the seller check, so *"no connected account can sell"* came with a token for exactly
  those accounts. Minted last, after every blocker is known.
  (`tests/test_a_blocked_preview_mints_no_confirmation.py`)
- **Medium — four indexes the worker reads did not exist**: `accounts.lease_until` (the busy-account
  scan, up to six times a second), `tasks(account_id, state)` (the sweeps), `tasks(state,
  updated_at)` (the Lanes panel), `sell_runs.state`. Migration `5d1c2e9f7a3b`.
  (`tests/test_the_indexes_the_worker_reads.py`)
- **Low — the batch 2FA summary read one account per row per poll** (up to 500 every two seconds).
  One query.

**Looked at and left alone, with the reason:** a crash between `log_out()` and finalise — the
review's §5.7 — is recoverable as the code stands, because the session file is preserved since
2026-10-19 and the adapter already treats Telegram's 401 at the next `log_out()` as *already
gone*; only a connect-time refusal on a revoked key is unproven, and that needs a live check.
The PID lock released while lane threads still run (§5.5) needs a Windows runtime check before
it is changed.

## 2026-11-04 — found by watching a real import, not by reading code

The operator imported three folders in one sitting and asked for the workflow to be tracked
live. The first two behaved. The third — `F:\SABA MoBeLa V0.1\sessions\2fa`, 377 pairs, 310
of them sessions the registrator had saved at the cloud-password wall and never signed in
(§240) — did not, and the evidence was in the queue rather than in any screen.

- **High — a session stopped *at* the password was asked to list its chats, 876 times.**
  `worker.py`'s post-verify hook queued a conversation scan on `report.liveness == "alive"`.
  `OUTCOME_MAP` sends `NEEDS_2FA` to `(ALIVE, LOCKED_2FA)`, and rightly so: the *number* is
  alive, only the password is missing. But a wall session's sign-in **stopped** at the
  password, so `GetDialogsRequest` cannot complete — it answers *"Two-steps verification is
  enabled and a password is required"*, by construction, for ever. The liveness test could
  not tell *signed in, has two-step* (scans fine, verifies `ALIVE`) from *never finished
  signing in* (`NEEDS_2FA`). The handler's own comment had reasoned the case through and
  landed on the first, noting that "an imported session, already signed in, never produces
  it" — true until 310 wall sessions arrived at once.
  *Evidence:* 292 scans queued, every one against a `twofa_wall=1` account; all 292 ended
  `DEAD` having spent **876 attempts** between them (`max_attempts=3` apiece, exhausted),
  288 of them recording that same sentence in `last_error`. Each attempt is a real dial
  through a paid exit, and all of them ran in the **verify** lane — the width-4 lane every
  genuine proof of stock also has to pass through, so work that could not succeed was
  throttling work that could. The batch yielded **0 sellable**.
  *Fixed:* the hook excludes `NEEDS_2FA` and nothing else — a proved sign-in is still
  scanned, dead and unreachable are still skipped, all three pinned by
  `tests/test_a_session_stopped_at_the_password_is_not_asked_for_its_chats.py`, watched red
  first. The 292 already queued were not cancelled: they had exhausted themselves before the
  fix was committed, which is the cost this measures.

**Four things that were already right**, checked because they looked like the same class of
fault and were not. Recorded so the next reader does not spend the time twice: the hourly
reset sweep already excludes wall sessions (`twofa_wall.is_(False)`, commented that leaving
them in "would buy one refused call per account per hour"); a dead session is already
terminal and not retried (`attempts: 1` of 3); the Imports history row already derives its
outcome live from the accounts rather than from the import's own counters; and `refuse_dial`
already refuses to move a live account to a new exit, from the 2026-10-20 loss.

## 2026-11-03 — the whole-app alignment pass: frontend ↔ backend, every workflow, both sides

Found by reading every screen's calls against the routes, request models and response models
they reach, one feature area at a time — inventory, selling, sales/prices/buyers, imports,
the connected accounts, auth/settings/shell, TG Lab — and then the logic on each side, with
`docs/REVIEW-2026-11-01.md` re-checked line by line. The wire contract itself was sound: every
path the browser calls is a registered route, every body field is read, every field the UI
reads is set, every string the UI switches on is one the server emits. The defects were in
what the two sides *did* with the same facts. Each fix below carries the test that was
watched red first; a UI-only fix says so.

**The database**

- **Critical — a batch migration could empty the tables that reference the one it rebuilt.**
  The app's engine turns `PRAGMA foreign_keys=ON` on for every connection and `ensure_schema`
  migrated through one of them. Alembic's batch mode rebuilds a table by copy → drop → rename,
  and SQLite with enforcement on runs an implicit `DELETE FROM` before the drop, which fires
  every `ON DELETE CASCADE` pointing at the table: an `alter_column` on `accounts` would have
  removed its offers, tasks, scans and conversations at startup, silently. Reproduced with a
  parent/child pair (both children gone with enforcement on, both kept with it off).
  `migrations/env.py` switches enforcement off for the run and `schema.run_upgrade` switches
  it back on before the connection returns to the pool.
  (`tests/test_a_migration_keeps_the_children.py`)
- **Medium — the models and the migrations had drifted in nine places** and nothing compared
  them: a foreign key the model declared that no migration created (`buyer_balances →
  seller_accounts`, migration `e1f6a9c3b7d2`), a unique constraint a migration created that the
  model did not name, two `NOT NULL`s the migrations never made, five columns created as
  `DATETIME` while the models say `UtcDateTime`. Alembic's own autogenerate comparison is a
  test now. (`tests/test_the_models_and_the_migrations_agree.py`)

**Security (the review's §4, re-checked)**

- **High — the two remote delivery routes read the whole body before any key was checked**
  (§4.1). FastAPI reads the form before it resolves dependencies, so anyone on the WiFi or
  holding the tunnel URL could spool gigabytes into `%TEMP%` with no credential. A pure-ASGI
  `DeliveryGuard` ahead of routing demands a key-shaped header, a numeric `Content-Length`
  under the ceiling, and cuts a body that passes it.
  (`tests/test_a_remote_delivery_is_refused_before_its_body_is_read.py`)
- **Medium — an API key was accepted in the query string** on every route (§4.4); a key in a
  URL ends up in browser history, link previews, ngrok's inspector and the access log. Headers
  only. (`tests/test_a_key_in_the_query_string_is_not_a_key.py`)
- **Low — the tunnel test fetched any URL, followed redirects and returned the exception
  text** (§4.8), and a tunnel could be saved as `http://` (§4.10). Public https names only, no
  redirects, no exception text, and `settings.manage`.
  (`tests/test_the_tunnel_test_reaches_only_public_names.py`)
- **Low — the vault lock was reachable from a locked screen.** `POST /auth/lock` resolved the
  principal itself and never asked whether the curtain was drawn.
  (`tests/test_a_locked_screen_cannot_lock_the_vault.py`)
- **Low — a refused request left no trace** (§4.9): one `request.refused` line a minute per
  host now. **The proxy-header options locality rests on are pinned** in `serving.py` (§4.7).
- **Low — TG Lab's close and open-profile-folder took any string as a phone**, and
  `prune_portable_cache` deleted under it. Digits only, and the row is looked up.
  (`tests/test_tglab_close_takes_only_an_accounts_number.py`)
- **Medium — what TG Lab handed `adb shell` was not quoted.** The device's `sh` read the `&`
  in `tg://socks?server=…&port=…` as a background operator, so Telegram Android got a proxy
  link with no port and offered nothing; and a 2FA password like `Ab$9;x(1` typed through
  `input text` was expanded and split. One POSIX quoting helper for every argument.
  (`tests/test_tglab_quotes_what_it_hands_the_device_shell.py`)

**Selling**

- **High — after *Start*, the Sell modal opened the console on the wrong run** whenever another
  run for the same buyer was live or any run had started in the last minute. It matches the
  run this click queued — same buyer, same account when one was named, started after the
  click. (UI)
- **Medium — a run asked to stop read as no longer holding its connected account**, so the
  preview offered the account, the balancer admitted the new run, and it failed thirty seconds
  later on the seller lock with its confirmation spent. A run with no `ended_at` holds its
  account, whatever its state. (`tests/test_a_stopping_run_still_holds_its_account.py`)
- **Medium — an emergency stop that landed during the batch sign-out was finalised as
  *completed*** ("Ran to the end of the list" over the accounts the sign-out never reached), and
  the console stopped reading the moment the row said `stopped`, minutes before the account in
  the door had finished. The operator's stop stands; the console reads until `ended_at`. (UI +
  `selling.py`)
- **Medium — a hand sale's watch on the buyer's chat could not be started twice.** The first
  task of the chain finishes within seconds and keeps the key on a `done` row; the second
  *I copied the number* found it and queued nothing, and the drawer spun on *Watching the
  buyer's chat*. (`tests/test_the_hand_sale_watch_can_start_again.py`)
- **Medium — the confirmation's five minutes were never tracked**: a dialog left open pressed
  *Start* into "That confirmation has expired" with nothing re-previewing. The preview re-mints
  before the token lapses and again when a start is refused for it. (UI)
- **Low** — a named connected account that was mid-run previewed clean (the run then died on
  `run.seller_busy`); a failed preview showed "Working out what can be sold" for ever; the runs
  board was asked for ten cards by one screen and twenty-four by two others under one query
  key; `stop_requested`, `emergency_stopped`, `settlement` and `process_restart` printed as bare
  column values. (UI, `routes/selling.py`)

**Inventory**

- **High — *Fresh exit*, *Change exit* and *From a proxy account* refused every alive account,
  including the unreachable ones they exist for**, while the header's *Fresh exit · N* button
  queued the very same accounts. Verification never demotes liveness on a network failure, so
  "alive and unreachable" is the state a fresh exit is the recovery for.
  (`tests/test_a_fresh_exit_reaches_an_alive_but_unreachable_account.py`)
- **Medium — *Verify now* on a row a hand sale had reserved wrote `sellable` over the
  reservation**, so a run's pre-flight could take a number that was in a buyer's hands. A
  reserved account stays reserved. (`verification.py`)
- **Medium — any login-code read advanced an open hand sale to *the buyer asked for the code*
  and ended its watch** — the row drawer's and TG Lab's reads included. Only the sale drawer's
  own read says so now (`hand_sale` on the request). (`routes/accounts.py`, UI)
- **Medium — *Recheck session* announced "queued" when the server had skipped the account**
  (banned, not frozen, a verify already pending): the reason is shown. (UI)
- **Low** — `DELETE /accounts/{phone}/exit` had no guard against an account mid-offer; the
  login-code route queued a task for a row nothing can dial (three failures into a dead task);
  the 7-day 2FA reset was offered on every row of the 2FA tab and on sold and sellable rows,
  then refused for all of them; the Health filter's `proxy_alive` matched nothing and
  `pending` never occurred. (`routes/accounts.py`, UI)

**Sales, prices, buyers**

- **High — the Sales page's *Verified* tile and the Dashboard's revenue hint counted every
  correction twice** (`verified_cents` is already net of them). A $0.60 sale corrected +$0.40
  read $1.40. (UI)
- **Medium — *Received today* absorbed corrections on pending and refused sales**, and *Earned*
  the corrections on refused ones. Each total nets the corrections of the sales it counts.
  (`tests/test_the_dashboard_nets_only_its_own_corrections.py`)
- **Medium — `GET /prices` returned delisted countries as live quotes** while `/prices/best`,
  routing and the run pre-flight all leave them out: the matrix named a buyer *best* at a
  price it no longer publishes. Excluded by default; `?include_delisted=true` asks for them,
  and the row carries `delisted_at`. (`tests/test_a_delisted_price_is_not_listed.py`)
- **Medium — the buyer card's per-account *Sales* summed refused money** that the card's own
  total leaves out, so picking an account changed what the word meant. (`routes/buyers.py`)
- **Medium — the Sales table stopped at 200 rows under tiles that counted 905**, titled "200
  sales", with column totals over the 200 and nothing saying more existed. It pages, says
  "200 of 905", and offers the next 200. (UI)
- **Low** — a pasted price list was recorded as the bot's own `command` answer and outranked
  the live channel feed for an hour (`manual` now); the day-bucket labels were local dates
  over UTC buckets; the *Revenue by day* panel reported the table query's state. (UI)

**The connected accounts and the profile**

- **High — the conversation drawer re-dialled Telegram every 2.5 s** for every page loaded,
  holding the account's lock (a hand-sale watch or a price pass queued behind it failed as
  *busy*) and writing an audit row per read. Following a chat is opt-in and every 15 s. (UI)
- **Medium — a live read that found the session dead answered *connect it again* but left the
  row `authorized`**, so the reconnect it pointed at was refused with *already connected* until
  the fifteen-minute sweep. The read writes the row as the sweep does; a network failure is
  answered as one (503 `seller.unreachable`) and changes nothing.
  (`tests/test_a_dead_read_is_written_on_the_row.py`)
- **Medium — a cancelled, expired or repeated sign-in left its Telethon client open on the
  session file** while the next attempt opened a second one on the same file (**B23**). Every
  discarded login session is closed. (`tests/test_a_discarded_login_is_closed.py`)
- **Medium — the NodeMaven test answered "verified" for any exception once the key was sixteen
  characters long**, and *Connect* sealed a key the API had refused outright.
  (`tests/test_the_nodemaven_probe_does_not_invent_a_pass.py`)
- **Medium — the composer's `send_chat_message` was not part of the Telegram port**, so the fake
  gateway answered it with a 500. (`tests/test_the_fake_seller_can_send.py`)
- **Low** — the kookeey card invented a $24.50 balance; *Open buyer chat* opened a drawer on
  conversation id 0 that could only 404; the first-sync screen toasted "prices are up to date"
  over a sync that had not started and polled for ever on an empty answer; the diagnostics
  form pre-filled the *masked* security name as the username; *Disconnect* was offered for an
  `.env` identity the route 404s; the NodeMaven *Done* step reported kookeey's numbers; *Test
  selected* tested everything; the stored chat list did not follow the live stream. (UI)

**Auth, settings, the shell**

- **Medium — a fresh install that pressed *Continue* on the first-run screen withheld every
  device capability.** The server treated "no record" as "nothing withheld" but reported an
  empty grant; the screen adopted it and saved `[]`, after which Site Settings, imports and
  network info all 403. (`tests/test_first_run_withholds_nothing.py`)
- **Medium — the lane widths, the retry ladder and the backup interval were defined on the
  server and linked to from the Lanes tab, and drawn on no page.** A *Workers* section, with
  the anchors those links name, and the backup row now says the real cadence. (UI)
- **Medium — during a worker claim-stall the banner said "not running" while Diagnostics said
  "ticking" in green**, and the server's one-line reason was shown nowhere. (UI)
- **Medium — a server that did not answer reached 82 toasts with no message** (§6.2): `fetch`'s
  bare `TypeError` has no `.problem`. It is an `ApiError` (`network.unreachable`) now. (UI)
- **Low** — a 422 said "One or more fields are invalid" and named nothing
  (`tests/test_a_422_names_the_field.py`); the fifth PIN digit and Enter submitted the same PIN
  twice; a job switched off read as both fine and overdue; the revoke dialog's dangling
  "most recently —"; "Safe Mode ON" over a dead server; one error boundary for the whole shell
  (now one per page). (UI)

**Imports and deliveries**

- **Medium — *Cancel* during an import could not stop it, and every cancelled row in History
  read "stopped before the worker started it."** The importer checks its task between pairs
  and stops, the run row says "cancelled by the operator after N of M pairs", and the three
  screens say what was copied stays. (`tests/test_a_cancelled_import_stops_at_the_next_pair.py`)
- **Medium — a queued import vanished on refresh**: `GET /imports/active` reported run rows,
  which exist only once the worker has started. Pending tasks are listed with `import_id:
  null`. (`tests/test_a_queued_import_is_visible_before_it_starts.py`)
- **Medium — accepting a delivery marked it accepted before the source was validated**, and
  with `import_allowed_roots` set the app's own staging folders were refused, stranding every
  delivery and ZIP. Validated first; the staging folders are always the app's.
  (`tests/test_a_delivery_is_accepted_whatever_the_import_roots.py`)
- **Low** — the one-import-per-folder guard looked only at the newest task
  (`tests/test_one_import_of_a_folder_at_a_time_sees_every_queued_task.py`); cancelling or
  retrying an import needed `inventory.write` although starting one needs `imports.run`
  (`tests/test_an_importer_may_stop_and_requeue_an_import.py`); two ZIPs or a ZIP among loose
  files were refused or silently dropped (`tests/test_two_zips_and_loose_files_become_one_delivery.py`);
  staged plaintext deliveries were never cleaned (§4.3 —
  `tests/test_a_finished_delivery_leaves_only_its_manifest.py`); two polls ran every 3 s for
  ever. (UI)

**TG Lab**

- **Medium — *Install / Launch LDPlayer 9* could never succeed**: it wanted an installer nothing
  produces, and after `tools_emulator=False` it was the only path left. The button downloads
  and installs, reporting progress through the page's own poll.
  (`tests/test_the_emulator_button_does_the_real_thing.py`)
- **Medium — *Open* and *Send the proxy again* launched a second Telegram on the same profile**
  (`-many` disables the single-instance guard). The one running that profile is closed and
  relaunched with the link. (`tests/test_tglab_opens_one_telegram_per_profile.py`)
- **Low** — the 7-day retention deleted a profile whose Telegram was running and counted bytes
  it had not reclaimed (`tests/test_cleanup_leaves_a_running_profile_alone.py`); the exit
  bridge was gated on *Remote Access*, the tunnel-deliveries capability
  (`tests/test_the_bridge_asks_for_network_access.py`); clipboard toasts asserted before the
  result; sold rows were offered to a listener that refuses them; two messages still sent the
  operator to a `start.bat` step that no longer happens. (UI)

**Also found on the way:** `scripts/serve_demo.py` — the throwaway instance the design reviews
are run against — crashed on start: the four price fixtures it reads
(`tests/fixtures/prices/*.txt`) and the six transcripts beside them went with the test-suite
purge of 2026-10-08 (`1d0ddbb`). Restored from that commit's parent; the demo seeds and serves
again, and the dashboard and Settings changes above were looked at through it. Its second
start then sat on *Unlock workspace* for a browser that still held the first process's
cookie: sessions are in memory, the demo minted a token only when the cookie was *missing*,
and it set that cookie at `/` while the app signs out at `/api`. It replaces an unknown
token now, at the app's own path.

**Looked at and left alone, with the reason:** the `0.0.0.0` bind and the plaintext LAN
upload link (§4.2) are the operator's own decision for WiFi deliveries and are a product
change, not a fix; the Administrator launch (§4.5/§4.6) needs a Windows runtime check; the
same-origin download digests (§4.11) have no cheap improvement (the privileged binaries are
Authenticode-checked); ESLint, memoisation and request cancellation (§6.5/§6.6/§6.8) are
tooling and performance work, not defects; §5.5 and §5.7 stand as recorded on 2026-11-01.

## 2026-11-09 — found by reading the documents against the code

A fresh clone of `main`, the whole gate run first (463 passed, 2 skipped; 94 node tests; every
check clean), then every claim in `README.md`, `SESSION.md`, `docs/` and the task files checked
against the tree. None of these is a code defect; each was measured before it was written down,
and each is fixed in the same pass unless the line says otherwise.

- **Medium — `.env.example` did not exist, and six places said to copy it.** `b8cbf50`
  (2026-10-13, *"add multi-proxy provider support …"*, 40 files) deleted it along with the
  feature work; `.gitignore` still whitelisted it, `config.py`, `lanes.py` and
  `scan_secrets.py` still cited it, README said *"every value in `.env.example` is commented
  out"*, and `docs/env.md` linked to it. *Evidence:* `git log --diff-filter=D -- .env.example`;
  `test -f .env.example` → absent. *Fixed:* rebuilt from `config.py` — 55 settings plus the two
  launcher-only ones; a script diffs it against the settings class (0 missing, 0 extra).
- **Medium — 22 routes were not in `docs/API.md`.** The NodeMaven provider (`POST|DELETE
  /proxy-provider/nodemaven`, `POST …/test`), the archive (`GET /archive/{phone}`, `POST
  …/restore`), the cleanup (`POST /cleanup/run`, `GET /cleanup/jobs`, `GET …/{id}/logs`),
  `POST /sell/runs/{id}/emergency-stop`, `GET /buyers/templates`, `GET /buyers/{key}/health`,
  the six `/system/window/*` routes and the four `/system/network/*` routes. *Evidence:* every
  `@router.<verb>("…")` in `api/routes/*.py` (258) matched, with path parameters normalised,
  against every path in the document: 22 absent. *Fixed:* documented, under Buyers, Selling,
  Operations and a new *The window and the network*; the same script now finds 0.
- **Medium — five tables were not in `docs/DATABASE.md`**: `account_archives`,
  `archive_files`, `cleanup_jobs`, `cleanup_logs`, `twofa_recovery_batches`. §5 also named a
  head (`f3a8b2c9d4e1`, 46 revisions) from 2026-09-06 and a *nightly* backup with `backup_keep`
  14, where the job is hourly and the default 72. *Evidence:* `__tablename__` in `models.py`
  (36) against the document; the migration chain (72, head `e1f6a9c3b7d2`); `config.py`.
  *Fixed:* §3.29–3.33 and §5.
- **Medium — the counts the documents led with were wrong in every one of them.** README:
  *300 tests* and *1,806 tests* on the same page, *162 files*; TECHNOLOGY: *188 tests*;
  ROADMAP: *1,098 now*; SESSION's standing block: *276 passed, 69 revisions*; DECISIONS and
  ARCHITECTURE: *62 revisions*. *Evidence:* `pytest` 465 collected / 463 passed / 2 skipped,
  81 files; 72 revisions. *Fixed* everywhere but the two historical sentences that quote the old
  figures as history.
- **Low — the versions.** README *Vite 6*, *Telethon 1.43*; TECHNOLOGY `telethon==1.43.2`
  and no TypeScript version; the 2026-11-04 plan *Vite 6* (left: a dated plan). *Evidence:*
  `requirements.txt` 1.45.0, `app/web/package.json` vite ^8.3.5, typescript ^7.0.2 after #58/#59.
  *Fixed.*
- **Low — README contradicted itself about `start.bat`**: *"offers to fetch it, and waits for a
  keypress"* two paragraphs above *"nothing asked, since 2026-11-03"*. *Fixed:* one account.
- **Low — `docs/TECHNOLOGY.md` §4 ruled Electron out while `desktop/` is an Electron
  wrapper** with its own workflow and a Dependabot stream. *Fixed:* the table says what exists
  and that the workflow has never produced a release (REVIEW §7.5).
- **Low — `docs/SECURITY.md` §10 and T7 said `pip-audit` was non-blocking and `npm audit`
  triaged by hand**; both have been blocking CI steps since 2026-11-01 and Dependabot has run
  since the same day. *Fixed*, in both SECURITY files.
- **Low — two documents in `docs/nodemaven-Proxy Provider/` describe another codebase.**
  `PROJECT_INTEGRATION.md` (*"NodeMaven integration in saba-mobela"*, `src/proxy/`,
  `geo-proxy.db`) and `PROXY_WORKFLOW.md` are the registrator's; two links in the folder
  pointed at `../kookeey - Proxy Provider/`, a folder that never existed in this repository,
  and one at `../../src/proxy/nodemaven.py`. *Evidence:* the link checker (15 broken relative
  links in the set, 4 here); `git grep src/proxy -- app` → nothing. *Fixed:* folder renamed to
  `docs/nodemaven/` (six references updated), provenance banners on both files and the README,
  links repaired. The other eleven broken links — six in this file's §1–§10 to tests the
  2026-10-08 purge deleted, five `file:///` links in SESSION to the operator's old checkout path
  — are left: they are the record of where things were.
- **Low — `gitcommits.md` was a 534 KB snapshot of 475 commits as of 2026-10-13** (the tree
  has 657), regenerated by hand twice and never again; REVIEW §8.4 had said to delete it.
  *Fixed:* deleted. `app/web/public/saba_logo.svg` was byte-identical to `favicon.svg` and
  loaded by nothing — *Evidence:* `git ls-files -s` blob hashes equal; `git grep saba_logo --
  app` → two comments. *Fixed:* deleted, comments corrected.
- **Low — `docs/env.md` lacked `TGSELL_SOFTWARES_DIR`, said `TGSELL_BACKUP_KEEP` defaults to
  14 (72), and *seven* settings were on Site Settings (most are).** `docs/OPERATIONS.md` had two
  *§8*s. `docs/ARCHIVE_CLEANUP_SYSTEM.md` still read *Awaiting User Review Before
  Implementation* a month after it shipped. *Fixed.*

## 2026-11-09 (cont.) — `start.bat` on a machine whose Windows PowerShell cannot load

The operator asked whether a click on `start.bat` would download, install and run everything on
this machine. It was read end to end, its harmless verbs were run, and the routines it hands the
first run to were exercised in isolation before the real click. Windows PowerShell 5.1 does not
load here (*"Internal Windows PowerShell error. Loading managed Windows PowerShell failed with
error 80070002"*, exit code **-65536**) while PowerShell 7 (`pwsh` 7.6.6) runs — and `start.bat`
called `powershell` in seven places and assumed it ran.

- **High — a crashed PowerShell was read as success everywhere it was called.** Every check
  after a `powershell …` line was `if not errorlevel 1`, which is *true for every negative exit
  code*. So `:probe_port` reported a listening port, `:verify_sha256` and `:verify_signature`
  reported a good digest and a valid signature without checking anything, and `:run_as_admin`
  reported the Administrator hand-off done without a window to hand off to.
  *Evidence:* `start.bat status` printed **"TG Sell Automations is running: http://127.0.0.1:8765"**
  with nothing listening (`curl` → connection refused); a probe `.cmd` showed `powershell …
  "exit 0"` exiting **-65536** and `pwsh` exiting 0/3 as asked. A click here would therefore have
  printed *already running*, opened a Chrome window onto a dead port, and started nothing.
  *Fixed:* `:find_powershell` chooses the shell once — `pwsh` if it runs, else `powershell` if
  it runs, else none — proved by `if %errorlevel% EQU 0`; every call goes through `%PS%`, every
  exit code is compared as a number (`EQU 0` / `NEQ 0`), and each routine says what it cannot do
  without a shell. The Node digest is checked with `certutil -hashfile` first, which needs no
  PowerShell at all (the archive accepted, a corrupted copy and an unknown name refused, in a
  probe against the real nodejs.org files); the PowerShell line stays as the fallback. `run.cmd`'s
  `:probe_port` got the same treatment. `tools_setup._signed_by` and the two PowerShell calls in
  `services/softwares.py` pick the shell the same way (`infra/shell.py`), so a signed tool is no
  longer refused as *"not validly signed (Windows did not say)"* on such a machine.
  (`tests/test_the_launcher_uses_a_powershell_that_runs.py`, watched red first.)
- **Medium — a header comment ran as a command.** Line 28 read `ode; then the` with no `REM`:
  the comment *"unpacked into .tools\node; then the"* had been cut at `\n` by the tool that wrote
  it in `1d34fbd` (2026-11-03). Every start printed *"'ode' is not recognized as an internal or
  external command"*. *Evidence:* the dry run of `status` and `help`; `grep -n '^ode' start.bat`.
  *Fixed:* the comment is whole; the test refuses a line that starts with `ode;`.
- **Medium — any `node` was accepted, while the interface build needs 20.19+ or 22.12+.** Vite 8
  (since PR #59) refuses older Node; `:try_node` took whatever answered `v…` and `run.cmd`'s
  `npm run build` would have failed with the log on screen. *Fixed:* `:try_node` reads the
  version, takes 20.19+, 22.12+ or 23+, remembers an older one as `NODESEEN`, and `:offer_node`
  names it before unpacking the portable 22.20.0 beside it. Probed with nine fake versions.
- **Low — the `for /f` that reads certutil began with a quote.** cmd strips the outer pair of a
  command string that starts with one, so the first version of the fix failed with *"The
  filename, directory name, or volume label syntax is incorrect."* — caught by the same probe.
  *Fixed:* the two executables go unquoted (`%SystemRoot%` carries no space).

- **Low — a test failed in the first five minutes after midnight UTC.**
  `test_the_dashboard_nets_only_its_own_corrections` sold its accounts at `utcnow() − 5 min`
  against a *today* window that starts at midnight. *Evidence:* red at 00:04 UTC, green at 00:11
  with no change. *Fixed:* the test pins `reporting.utcnow` to noon and sells at noon − 5 min.

**Also measured, and fine:** `curl.exe`, `tar.exe`, `certutil.exe` and `whoami.exe` present;
Python 3.14.10 found on PATH (and every pin has a 3.14 wheel, `cryptg` and `PyYAML` included);
no Node on the machine (the portable one is fetched); Chrome and Edge present (Chromium not
downloaded); the python.org, nodejs.org, telegram.org and dl.google.com download addresses all
answer 200; `NoDefaultCurrentDirectoryInExePath=1` is set here, which is why `run.cmd` is called
by full path. The real first run is recorded in `SESSION.md` → *Session 2026-11-09 (cont.)*.

## 2026-11-09 (cont.) — the proxy accounts verified, and `start.bat` after an update

The operator connected a kookeey and a NodeMaven account on Connects → Proxy and asked for them
to be verified, for the cards to show what each account has left, and for the proxy connect
flow to share the Telegram account's components. Then: *"also update start.bat"*. Found on the
way, each reproduced before it was written down.

- **High — `start.bat` reopened the old version after an update.** With the app running, a click
  on `start.bat` (and `run.cmd`, `desktop.bat`) asked `GET /health`, printed *already running* and
  called `POST /system/window/open` — nothing else. After a pull, or files changed in place, that
  window was the old server: the new routes answered 404 and the new screens were never built,
  and the only way to the update was to stop the app by hand first. *Evidence:* the code path
  (`:normal_running_check` — `if defined SERVER_UP ( … call :open_window / exit /b 0 )`, no other
  question asked); the demo instance on 8766, started before this session's last edits, answered
  the new question with the two files changed after it started — the state the old launcher
  never asked about. *Fixed:* `GET /system/code` (`services/code_freshness.py`, local-only like
  the window routes) says whether the server is the code in its folder — `up_to_date` ·
  `update_ready` (a file it runs, or `requirements.txt`, changed after it started, or since then
  the interface's source moved past its build) · `update_busy` (the same while a sell run is
  live). `start.bat :check_code` reads it with `findstr`; a 404 from a server whose health
  answers is a TG Sell older than the route, and is restarted too. *update* stops the server,
  waits for the port to close and starts again; *busy* asks (`choice`, No in 30 seconds and with
  no console); no clear answer opens the window as before. `start.bat restart` stops and starts on
  request (for `.env`, which the server reads once); `start.bat status` names a waiting update;
  `run.cmd` hands a running app to `start.bat` instead of opening its window. Driven under real
  `cmd.exe` against a stand-in server in all four states, plus a server that refused to stop and
  nothing running; the live demo answered the real route; 13 tests
  (`tests/test_start_bat_loads_the_code_in_its_folder.py`). One detour: the first `:check_code`
  read curl's status code with `set /p`, which the install-gate test counts as a prompt — it is a
  `for /f` now, as `:resolve_port` reads `.env`.
- **Medium — the NodeMaven connect test passed a gateway that never answered.** `try_nodemaven`
  proved the API key, then dialled the gateway; a dial that failed for any reason other than a
  refused login — a timeout, a SOCKS reply, an exception — fell through to `reachable`, so *Test
  connection* said the gateway was fine when only the key was. *Evidence:*
  `test_the_nodemaven_test_says_when_the_gateway_did_not_answer` run against the committed
  `proxy_provider.py` — `assert 'reachable' == 'api_only'`, red; green with the fix. The
  operator's own NodeMaven connect at 00:26 UTC passed this way: the key proven (traffic allowed,
  about 1.0 GB left), the gateway dial not. *Fixed:* that case answers `ProxyProbe(ok=True,
  code="api_only", detail="API key OK …; the gateway did not answer: …")` — the connect still
  completes, the dialog shows it as a warning, and the card's *Check gateway* dials for real
  (`POST /proxy-provider/{provider}/check`). Dialled from here afterwards, both gateways
  answered: kookeey in about 102 ms, NodeMaven in about 382 ms, both SOCKS5 asking for a login.
- **Not a bug, noted — the kookeey balance is untried against the live API.** The developer
  token is sealed, so the read (`/package?t=2`, `/info`) is pinned to the documentation's shapes
  and its own signing example; it tries kookeey's three base spellings in turn and shows the
  API's own message on the card when one answers with a code (`docs/kookeey/API_REFERENCE.md`,
  *Not verified*). The first real read on the operator's machine settles it.
- **Low — the HTTP client wrote kookeey's signed request URLs into the app log.** `httpx`
  narrates every request at INFO (*HTTP Request: GET https://www.kookeey.com/clientapi/package
  ?u=…&ts=…&accessid=…&signature=…*), and `configure_logging` quieted Telethon and Alembic but
  not it — so the first live balance read put two signed URLs in `data/logs/app.jsonl`. The
  signature is an HMAC over the request keyed by the developer token: bound to its timestamp
  and not the token itself, but a log is no place for it (SECURITY.md **T4**, *secrets leak
  into logs*). The buyer-API cursors it also logged were harmless. *Evidence:* the live log
  after the operator's click at 01:27 UTC. *Fixed:* `httpx` and `httpcore` join the quiet
  list — their warnings stay (`tests/test_the_log_keeps_no_signed_urls.py`). The two lines
  already written are in a log only the operator can read, and kookeey refuses their
  timestamps already.

## 2026-11-09 (cont.) — the import read the registrator's 2FA state, and stopped making noise

The operator pointed at `F:\SABA MoBeLa V0.1\sessions\active` and `\2fa` and asked for a
faster, clearer import. Reading both folders against the importer turned up two things, each
reproduced before it was written down.

- **Medium — a mid-reset account read as plain *new*, and nothing said the reset was already
  running.** The 2FA folder's 1326 pairs split three ways by the registrator's `twofa_state`:
  `wall_only` (830), `timer_running` (412), `needs_recreate` (84). The importer recognised the
  wall and the held/protected password, but `timer_running` fell through to *None* — so 412
  pairs the registrator had already started Telegram's seven-day reset on previewed as ordinary
  *new* stock, and the registrator's own completion date (`twofa_wait_until`/`loginable_at`,
  335 of them already elapsed) was discarded. *Evidence:* every 2FA sidecar classified through
  the code — 830 wall, 412 returning *None*, 84 free. *Fixed:* a fourth state, `timer`
  (`domain/sidecar.py` `twofa_timer` + `twofa_reset_at`), counted in the pre-scan
  (`twofa_timer`), shown as a *reset running* pill and a callout with the date, and written on
  the row at import (`services/importing.py` `timer_note`). The operator now sees the split —
  830 at the wall, 412 mid-reset, 84 free — before a byte is copied.
  `tests/test_the_registrator_reset_timer_is_read_at_import.py`.
- **Medium — the first fix promised that a mid-reset number *verifies, then sells*. It does
  not, and dialling it would have parked it anyway.** Written from the sidecar's words; the
  registrator's own source (`src/local/twofa_recovery.py`) says what `timer_running` is: the
  reset is started *from the session at the password wall* — `account.resetPassword`, or
  `account.deleteAccount` where Telegram refuses the first on a session at the password step —
  and on the date `complete_reset` wipes the old account, retires the session to
  `.dead_session` and writes `needs_recreate`: *"free to re-register"*, with one SMS, by the
  registrator. So the session is never signed in, before the date or after it, and a dial would
  have met `SESSION_PASSWORD_NEEDED` and parked it as a wall an hour later — 412 dials for a
  verdict the file already gave. *Fixed, same session:* `timer_running` is a `WALL_STATES`
  member — 2FA Waiting from the moment it lands, undialled, `twofa_wall` on the row and not
  `twofa_present`, the registrator's date in the note; `needs_recreate` is its own word,
  `reregister` — dialled, Telegram says *dead* (**D41**), the row says the number is the
  registrator's to register again. The Review's callouts say *not sellable from here* for both.
  Same test file.
- **Medium — a number the registrator had finished with could never come back.** A wall row
  is `locked_2fa`, and `_reimportable` admitted only `quarantined · dead/banned` — so when the
  registrator's path ends (old account wiped, number registered again, a fresh pair shipped in
  `active/`), the pre-scan read the fresh pair as *already in inventory as locked_2fa* and the
  import skipped it. 1,242 numbers in the 2FA batch would have been parked for good on the day
  they were imported. *Fixed:* a wall row with no password held is re-importable by a fresh pair
  that is *not itself at the wall* — copied over, reset to `unverified`, verified like any new
  pair, with the note saying which session it replaced; the same wall pair pre-scanned again is
  still *already held* (**B1**). Same test file.
- **Low — 1027 `.code_hash` files became 1027 quarantine rows.** The registrator ships a
  `.code_hash` beside every 2FA pair; the importer filed each as a `legacy_marker` quarantine
  row (evidence of a predecessor state), so importing the folder created ~1027 rows of pure
  noise for the operator to mark as seen. *Fixed:* a `.code_hash`/`.dead_session` *beside a
  live pair* is the registrator's own working metadata and is dropped like a `._*` stub; only
  an orphan marker with no pair is still kept as evidence (docs/MIGRATION.md §3 unchanged for
  that case). Same test file.
- **Not a bug after all — the 84 `needs_recreate` numbers.** The first reading here proposed
  re-establishing their session from the `.code_hash` with a fresh login code. The registrator's
  source closes that: the old account is *wiped* on completion, so there is no session to
  re-establish — the number is registered again from scratch, which needs the SMS the
  registrator receives and this app does not. Their fate here is the right one: dialled, dead,
  and replaced by the registrator's fresh pair through the re-import above.

## 2026-11-09 (cont.) — Stop importing: one button over both halves of a run

The operator: *"in import page workflows add stop importing button and add this button
workflows also"*. Read against the wizard and the worker, the button existed for one half of
the run and the workflow behind it undid the stop.

- **High — *Cancel* stopped the copy and then started the health scan anyway.** The worker's
  `import_path` handler scheduled the scan for every pair the importer took in, cancelled or
  not (*"a run the operator stopped part-way still has the pairs it took, and they are asked
  the same"*). On a 1,326-pair folder a stop at pair 400 meant 400 dials queued the moment the
  copy ended — through the verify lane, four at a time, for the rest of the hour — with the
  page showing *Files in — proving every account signs in* and nothing to press. *Evidence:*
  `tests/test_a_cancelled_import_stops_at_the_next_pair.py` asserted the copy stopped and said
  nothing about the scan; `worker._import_path` read `report.imported`, never
  `report.cancelled`. *Fixed:* no scan is scheduled behind a stop; the rows sit `unverified`,
  the stopped callout offers *Scan what was copied* (the run's id now rides on the task's
  progress payload, `import_id`), and `POST /imports/{id}/rescan` dials them when the operator
  is ready. `tests/test_an_import_can_be_stopped_at_any_stage.py`.
- **High — the health scan had no stop at all.** Once the copy was over the only controls were
  *Scan again* and *Import another folder*; the queued `verify_account` tasks could only be
  cancelled one by one from the task list, which `_CANCELLABLE_KINDS` did not even allow.
  *Fixed:* `POST /imports/{id}/stop` (`importing.stop_scan`): every `PENDING` dial of the
  import's accounts — the first proof, the fresh-exit retry, the provider-exit retry — goes
  `DEAD` with *stopped by the operator* on it, the `check_proxies` queued with them too (its
  payload now carries `import_id`), and a dial already leased finishes and records its verdict
  (a thread cannot be interrupted mid-dial, **B23**). `scan_status` counts the withdrawn rows
  under `stopped` — neither checked nor waiting — so `done` can turn true; the panel caption
  and the verdict say *not dialled — stopped*; idempotent, so a second press answers zeros. The
  same words sit on both steps: **Stop importing**. Same test file; `scanWords.test.mjs` holds
  the caption and the toast to their exact words.

## 2026-11-09 (cont.) — the Selling dialog, and the mini-app sale read against a run of 57

The operator pasted the dialog of a run to NewOne Receiver — *18 of 57 · 1 sold · 17 refused*,
every refused row reading *Done · Refused* and the number in flight reading *Sending number ·
Nothing said yet* — and asked for the real conversation in the dialog and a faster, safer
automatic sale. The run itself happened on the operator's other machine (this one holds no
stock yet), so the path was read against the code and the in-memory buyer, and each finding
reproduced in `tests/test_a_mini_app_sale_keeps_the_number_until_it_is_handed_over.py` —
the first tests this transport has had: nothing in the suite drove `_offer_one_miniapp` or
`run_exchange` before.

- **High — a number the buyer refused *before any code* was filed deleted.**
  `_file_miniapp_outcome` read `Verdict.REJECTED` and filed the account *rejected and deleted
  by the buyer* — the buyer's sell screen says rejected accounts are deleted — without asking
  whether the buyer had ever received the login code. `product_rejected` at `send-code` is the
  buyer declining a number it never signed in as; it holds nothing and can delete nothing. On
  that run, 17 refusals in 18 would each have left Inventory as `quarantined · deleted` while
  still ours and sellable to the other three buyers. *Fixed:* `MiniAppExchange.code_sent` marks
  the moment the code goes over; a refusal before it keeps the number where it was, with the
  buyer's own words on the row (*refused the number before any code — it stays ours*); after
  it, the filing is what it was. `phone_number_banned` is Telegram's word whenever it comes and
  files the number banned, as the dial would.
- **Medium — the dialog read *Nothing said yet* over a number mid-exchange.** The mini-app
  exchange published its transcript only when the stage changed, and the lines between two
  stages — the number going over, the buyer's answer to it — reached the row only when the
  offer closed; the chat dialogue's `_log` did the same. *Fixed:* every line is published as it
  is written, for both transports, with the preparation's own notes opening the transcript so
  each publication carries them.
- **Medium — eighteen rows read *Done · Refused* and the reason was one click away each.**
  The account list showed the stage word; the buyer's reason lived on the Facts of the one row
  picked. *Fixed:* a finished account without a sale shows the buyer's reason, cut to its fact
  (`reasonOf`), in place of *Done*; the whole sentence is on the row's Facts and in the chat.
- **Medium — the buyer's words were on the hover, not in the bubble.** §270 clipped every line
  to a short reading at the operator's own request then; the operator now asks the opposite.
  *Fixed:* the bubble is the whole line as written (numbers masked as the list masks them, the
  login code never), with the short reading as its caption.
- **Medium — four round trips per account before the number went over.** Each mini-app offer
  minted a fresh `initData` blob through Telegram, authenticated, read the membership and read
  the permissions — for a token the buyer says is good for 300 s and for facts about the
  seller that do not change between accounts. *Fixed:* `MiniAppSessionCache` — one session per
  run, reopened before the token expires or when the buyer refuses it (the refused call is made
  once more under a fresh token), the membership and the permissions read once per session,
  closed when the run ends. Three sales now sign in once.
- **Not changed, recorded for the backlog.** The run is sequential by design (one seller
  chat): the next account's dial and possession step could overlap the current account's
  login-code wait (up to `code_attempts × code_wait_seconds`), which is the largest remaining
  cost per account; and `_read_back` reads the seller's chat with the buyer after every account
  even for a mini-app buyer whose verdicts come over HTTP. Both are in `docs/TODO.md`.

## 2026-11-09 (evening, machine *Combosoft*) — BOT - STAR's price list read as nothing

Found by reading this installation's own `run.logs` during a whole-project exploration, then
proved with the real parser and the real lines. This machine is its own installation
(`D:\Software\SBpro\TG_Sell_Automation`, its own `data/`), not the one *Where this stands*
describes.

- **High — every line of BOT - STAR's `/cap` was unreadable, so routing could not see the
  buyer.** The reply changed shape by 2026-11-05 to `🇫🇰+500 FK → $8`: TG GET's arrow with the
  two codes the other way round. No pattern in `domain/price_parsers.py` took a dial code
  followed by ISO letters and an arrow, so `parse_line` returned `None` for all of them and
  each pass reported the whole list unreadable. *Evidence:* `run.logs` 2026-11-05 13:37 and
  2026-11-09 12:40 — `prices.ingested buyer=botstar summary='0 prices · 0 changed · 0 full ·
  214 unreadable'` and `price_sync.unreadable first='🇫🇰+500 FK → $8'`. Read-only from
  `data/app.db`: 245 open `parse_failed` alerts for the buyer, **0** `buyer_country_prices`
  rows. Read off those lines, BOT - STAR paid more than every other buyer in **16** countries
  (Iraq $1.70 against TG-Lion's $1.20; Switzerland $1.85 / $1.70; Kosovo $1.10 / TG GET's $1.00;
  Northern Marianas $1.00 / $0.80) and matched the best price in 62. It is a real buyer: 145
  sales on the operator's ledger. *Fixed:* `_BOTSTAR_ARROW` beside `_TGGET_CAP`, read by the
  same branch with the same dial-and-letters agreement. Israel's line carries `💩` where the
  flag goes (as TG GET's does), and `_strip_leading_junk` already takes that off. All 245
  stored lines now read. `tests/test_every_buyers_price_list_is_read.py`, watched red first.
- **Medium — no test read a price line.** Nothing in the suite had imported `price_parsers`
  since the 2026-10-08 purge, and the four captured fixtures were read only by
  `scripts/serve_demo.py`. Routing ranks buyers on nothing else, so a format a buyer changes
  under us fails in silence. *Fixed:* the same file reads every captured list whole (TG-Lion
  184 prices, TG GET 19, TG-Lion's channel 4, NewOne's channel 25, BOT - STAR 212). It also
  pins the older BOT - STAR forms and the refusal of a line whose two codes disagree.
  `botstar_cap.txt` joins the fixtures: the 212 lines verbatim from the stored alerts.
- **Low — an unreadable alert about a line whose price moved on could never retire.**
  `pricing._retire_learned` acknowledged an alert only when its exact line came back in the
  next pass. A line the buyer has since repriced never comes back verbatim: 33 of BOT - STAR's
  245, each about a shape the parser now reads, would have stayed in the bell for good.
  *Evidence:* the same test, red on the moved-on line with only the parser fixed. *Fixed:* an
  alert also retires when the parser reads its line on its own; a line still unreadable keeps
  its alert.

## 2026-11-09 (evening, machine *Combosoft*) — NodeMaven: a protocol the operator had to pick

The operator, connecting NodeMaven on Connects → Proxy: *"that modal need select — SOCKS5 · 1080 /
HTTP · 8080 — why … remove … our system must be capable both ports … when account will imports
… if there have both ports accounts files then our system must be capable to handle both"*.

- **Medium — the connect dialog asked for a protocol the app can find out for itself, and the
  answer bound everything after it.** NodeMaven's two doors, SOCKS5 1080 and HTTP 8080, take
  the same login into the same pool; the exit's country and sticky IP are in the username. The
  dialog's `Segmented` choice was sealed as `gateway_scheme`/`gateway_port`. It decided the
  connect test (one door dialled), the card's *Check gateway* (the same door) and the
  transport of every exit the app composes (*Change proxy → From a proxy account*). A door
  shut on this machine's network meant a failed test, a red card and moves that never
  worked, with nothing to say the other door was open. *Evidence:* `ProxyModals.tsx` (the
  `Protocol` field), `proxy_provider.try_nodemaven` / `connect_nodemaven` (one dial on the
  chosen port), `provider_accounts.check_gateway`, `provider_exits._gateway`. *Fixed:*
  - The field is gone. `NodeMavenIn` drops both keys; an older client that still sends them
    is ignored, not refused.
  - `proxy_provider.NODEMAVEN_DOORS`: the test and the connect dial both doors at once. The
    door used is the first that answers, SOCKS5 before HTTP, and SOCKS5 when neither does. Each
    door's answer is kept as `gateways`.
  - *Check gateway* dials both and moves to the door that answers when the one in use did
    not. Both answering moves nothing.
  - When every fresh exit of a move misses and the login was not refused, the move looks at
    both doors. If the door in use is shut and the other answers, it moves and composes once
    more. If the door answers, the misses were the country's, and nothing is dialled again.
  - The card says the doors that answer (*SOCKS5 + HTTP*). Code and wording are in
    `tests/test_a_nodemaven_account_uses_either_gateway.py` (16; 11 red first) and
    `providerCardState.test.mjs`.
  - Two older tests changed on purpose (`test_proxy_accounts_show_their_balance.py`: two doors
    dialled, the new wording); their files' other 57 neighbours passed unchanged.
- **Low — a NodeMaven test that passed read *0 ms* in the dialog.** `try_nodemaven` never set
  `ms` on its *reachable* answer, and the dialog prints `{gateway} · {ms} ms`. *Fixed:* the
  door that will be used reports its own time.
- **Not a bug — imports were never part of the choice.** An imported account dials through
  its own exit, and for a NodeMaven host the port is the protocol at the parse, the probe and
  the dial alike (`domain/proxy_kind.kind_for`; registrators write `proxy_type: 2` on 8080
  regardless). A folder holding both ports was already handled. A guard in the same test file
  now pins it for the array and the object sidecar forms.

## 2026-11-09 (evening, machine *Combosoft*) — a proxy account that ran dry said nothing

The operator: *"some accounts files are kookey proxy and some are nodemaven and also nodemaven
have both ports, user selected as default kookey proxy then when accounts will be imports … our
system use both proxy accounts based on accounts files … if don't have balance then also notify
to add balance in proxy account"*.

- **Medium — a proxy account's balance was read only while its card was on screen.**
  `provider_accounts.account` asks the provider on demand and keeps the answer two minutes,
  and only the Connects → Proxy cards asked. An account that ran dry overnight therefore said
  nothing in the bell, on the Dashboard or at an import. Every dial through it was refused,
  and at the import's probe and the health scan the refusal read like a bad password
  (*"the exit rejected the credentials"*). *Evidence:* `notifications.collect` had
  `no_proxy_account` and the exit outages, and nothing about a balance; the only caller of
  `account()` was `GET /proxy-provider/accounts`. *Fixed:*
  - A scheduled job, `read_proxy_balances`: every thirty minutes in *Housekeeping*, and
    re-armed as the vault opens. It asks each connected account afresh, reads only, and dials
    nothing.
  - `provider_accounts.balance_state`, on the card's own line: *empty* when it cannot carry
    traffic or has none left, *low* under 200 MB.
  - A bell notice per account, `proxy_balance_<provider>`: *critical* "NodeMaven has no balance
    left" with the provider's reason, or *warning* "Kookeey is running low". Both say "add
    balance" and point at Connects → Proxy. The bell reads memory only; a balance never read
    is not news, and a disconnected account's last read is not said.
- **Medium — the import's Review said nothing about the proxy accounts the folder needs.**
  *Fixed:* `importing._say_proxy_accounts` counts the folder by provider and adds a warning
  per account that has no balance left, is running low, or is not connected here when the
  exits need it. Every kookeey exit needs it; a NodeMaven exit needs it when it carries the
  password template rather than its own.
- **Not a bug — each account imports on its own file's proxy account.** With kookeey made the
  default, a folder of kookeey, NodeMaven 1080 and NodeMaven 8080 pairs imported each onto its
  own provider and port, NodeMaven's port deciding its protocol, and queued no move. The
  default is an ordering (**D97**). Pinned as a guard.
- Tests: `tests/test_a_proxy_account_with_no_balance_is_said.py` (5) and
  `tests/test_an_import_keeps_each_files_own_proxy_account.py` (5). 6 were red first; the 4
  guards were already true.

## 2026-11-11 (machine *Combosoft*) — CI red on `main` for three merges, green on every Windows gate

Found while reading GitHub's CI for a status report the operator asked for. The operator then
said: *"yes fix the CI first"*.

- **Medium — three launcher tests failed on CI's Linux runner, and only there.** The
  `server (py3.12)` and `server (py3.14)` jobs failed on the merges of #61, #62 and #63
  (2026-11-09). Each time, the same three tests in
  `tests/test_the_launcher_uses_a_powershell_that_runs.py` raised a `KeyError` on `C:\fake\pwsh`.
  The test's fake machine names its shells with Windows paths (`C:\fake\pwsh.exe`) and read them
  back with `Path(argv[0]).stem`. On Linux, `Path` is a `PosixPath`, which does not split on `\`,
  so the stem was the whole path without `.exe`. The app's code was not involved:
  `infra/shell.py` runs only on Windows, and the failing line was in the fake.
  *Evidence:* the three runs' logs (`gh run view --log-failed`). On this machine, the same three
  failures with the same `KeyError` at line 153, first under Linux's path rules (a throwaway
  pytest plugin that gives the module `PurePosixPath`), then on real Linux: a clean clone of
  `900f3d7` in `python:3.12-slim` and `python:3.14-slim` containers.
  *Fixed:* the fake reads its paths with `PureWindowsPath`, which splits on `\` on every host. A
  guard, `test_the_fake_machine_works_on_a_linux_runner_too`, gives the fake Linux's rules on
  whatever host runs it. It was red first on Windows with CI's `KeyError`, green after the fix,
  and red again with the fix reverted. The file passes on both Linux containers. *Confirmed by
  CI:* PR #64 was green on all four checks, and `main` is green at its merge, `362b2ff`.
- **Medium — the job's last step had not run since #61 either.** `pip-audit` comes after `Test`
  in the `server` job, so a red `Test` skipped it on all three merges. The 2026-11-09 records
  left the audit to CI (*"CI runs it"*), and it had not run. `requirements.txt` is unchanged
  since the last green run (`af0691e`, 2026-11-08). *Evidence:* GitHub's step list for the
  three runs shows `Test` failed and `Dependency audit` skipped on both `server` jobs.
  *Checked now:* `pip-audit==2.10.1 --strict --desc -r requirements.txt` in both containers
  found no known vulnerabilities, exit 0.
- **Low — every record said *every gate clean*.** `scripts/check.py` runs on the operator's
  Windows PCs, where the three tests passed, and no session read CI. #61–#63 were merged 12–19
  seconds after they were opened, before CI had finished; `scripts/merge_when_green.py` would
  have refused all three. *Fixed in the routine:* `lessons.md` §33. A session reads the PR's
  checks or `gh run list` before it writes that the gates are clean.
- **Not fixed here:** `app/server/tools_setup.py:24` has an invalid escape in its docstring
  (``tools\`` followed by a backtick). Python 3.12+ prints a `SyntaxWarning` when it compiles
  the file without a cache, as the containers did. It is left open in `docs/TODO.md`.

## 2026-11-11 (cont.) — a number the buyer may hold went back on sale (review S1, S2)

From `docs/REVIEW-2026-11-11.md`. The operator: *"push it, then start with S2 and S1"*. Three
paths answered *can the buyer be holding this account?* three ways, and only one was right.

- **Critical — a reply that settled nothing, after the login code, put the number back in
  stock.** `_offer_one` held the account only when a sign-out was owed: a receipt, a price and
  a window. Every other ending was filed *settled* with the account *sellable* — an unread
  reply, silence, a receipt with no price or no window, a *sold* with no price — whether or not
  the login code had gone over. One offer per buyer (**B6**) stops only the same buyer, and the
  next run hands a shared number over as it is (**D83**).
  *Evidence:* a run against the in-memory Telegram with the login-code round trip in its
  dialogue. After TG-LioN answered the code with a line no marker reads, a run for TG GET sent
  it `['+526862462272', '12345']`: the same number, and its login code.
  *Fixed:* `selling._hold_an_unconfirmed_handover`, called by both filing blocks. When the code
  was sent, no sign-out is owed and the verdict is not one of the buyer's own refusals
  (`BUYER_DID_NOT_TAKE_IT`), the offer is `needs_attention` with `handover.unconfirmed` and the
  account is `held` with the sentence. Nothing is signed out on it. A code that never went
  changes nothing.
- **Critical — a power cut mid-sale did the same.** A run's offer is `precheck` from its first
  message to its filing; only the stage moves. `settlement.recover()` read the state, wrote
  *aborted*, and set the account back to *sellable*. An aborted offer is not counted by **B6**,
  so the number could go back to the buyer that held it. `HANDED_OVER_STAGES` existed for this
  and nothing read it.
  *Evidence:* a real run killed with a `BaseException` after the code was sent left the offer
  `precheck` at a handed-over stage with the account `offered`; `recover()` returned it under
  `aborted`.
  *Fixed:* `settlement._may_be_with_the_buyer` — a handed-over stage, or the number in something
  we sent (`selling._was_submitted`). Such an offer is `needs_attention` with
  `run.interrupted_after_handover` and its account is `held`. A number that had not gone out is
  aborted and released, as before. A dry run is never held.
- **How a held number leaves.** The buyer's later credit marks it sold (reconciliation does not
  read availability); *Sell by hand* completes it; a person releases it. No new screen.
- Tests: `tests/test_a_handed_over_number_is_never_put_back_on_sale.py` (13: 8 red first, 5
  guards that were already true) and one in the mini-app file. Four mutations of the fix were
  each caught: the hold removed, *the code was sent* dropped, the refusals list dropped, and
  recovery's new branch removed.
- **Left open:** an exception that escapes `run_exchange` still loses *submitted*, because the
  caller builds a fresh `MiniAppExchange` (`selling._offer_one_miniapp`). Next.
- **Noticed, not changed:** `owed_sign_out` never asks whether the login code went. A receipt
  that arrives *before* the code, followed by a code that never comes, would be signed out.
  Whether any buyer orders it that way is a question for the operator.

## 2026-11-11 (cont. 2, a cloud session) — a mini-app exchange that threw forgot what it had sent (review S1, the last path)

The step the entry above left open. Found by reading; proved by runs against the in-memory
Telegram and the in-memory buyer app. Nothing here was seen in the running app.

- **Critical — an exception out of the mini-app exchange put the number back in stock, and
  wiped the conversation.** `run_exchange` turns every answer of the buyer's app into a
  verdict. A call that dies under it leaves as an exception: the HTTP client, the account's own
  connection while the login code is read, a request for a fresh code. `_offer_one_miniapp`
  caught it and built a **fresh** `MiniAppExchange` to file. That one had submitted nothing, so
  the branch written to hold a submitted number could not fire. The offer was `aborted`, the
  account `sellable`, and the row's transcript was overwritten with the preparation's notes.
  *Evidence:* NewOne's `sign-in` call broken after the code had gone left the account
  `sellable`, and a run for TG-LioN then sent it `['+5215512340091', '12345']`. The same
  happened with a fresh code that could not be asked for, and with the login-code read throwing
  after the number was submitted.
  *Fixed:* the caller makes the exchange and hands it in (`run_exchange(exchange=…)`), so
  *submitted*, *code sent* and every line are still in hand. The offer is `needs_attention`
  (`run.offer_error`), the account is `held` with *"the run failed after the number was sent
  to …"*, and the row keeps the conversation. A call that dies before the number still
  releases the account. This is **D98**'s second line, kept on the path that had missed it.
- **Checked, and already right: a power cut inside the exchange.** A mini-app exchange reaches
  no handed-over *stage* until its last call returns, so recovery has only the conversation to
  go on. The line that says the number was submitted is written before the call that carries
  it, and `recover()` reads it. Three guards now hold that: a cut as the number went, or as the
  code went, is held at the next start; a cut before the number is released.
- Tests: eight in `tests/test_a_mini_app_sale_keeps_the_number_until_it_is_handed_over.py` (4
  red first, 4 guards). Seven mutations were each caught: `run_exchange` ignoring the exchange
  it was handed, the caller filing a fresh one, the hold removed, the hold made unconditional,
  recovery reading the stage alone, the *submitted* line not written, and recovery holding
  everything.
- **Found on the way, open — S6.** A mini-app answer about the *seller* (not a member, no
  permission to add accounts, `submit_throttled`) sets `buyer_unavailable`, and nothing reads
  the flag unless the exchange also carries an error. The run does not stop, and a number that
  was never sent is filed `settled`, which counts as offered (**B6**). It is the next task.

## 2026-11-11 (cont. 3, a cloud session) — a mini-app buyer that refused the seller did not stop the run (review S6)

Found while closing S1, by listing every way a mini-app offer can end, and then measured on
three numbers per case. It is not from the review's five readers. Nothing here was seen in the
running app.

- **Medium-High — the run went on after the buyer's app refused the seller.** Four answers are
  about the seller and not the number: not a member of the buyer's channel, no permission to
  add accounts, `submit_throttled` and `account_action_not_allowed`. `run_exchange` set
  `buyer_unavailable` for each, and its own comment said *the run stops, as D70 does*.
  `_offer_one_miniapp` read the flag only inside `if exchange.error:`, and these answers carry
  no error. The outcome that reached the run never had the flag set.
  *Evidence, three numbers each:* not a member → nothing sent, three offers filed `settled /
  unknown` (*"nothing happened"*), `stop_reason = completed`. `submit_throttled` at
  `send-code` → three `send_code` calls. At `sign-in` → three numbers and three login codes.
- **Medium-High — a number that never left was written down as offered.** A `settled` offer
  counts as *already offered to this buyer* (**B6**). After the seller had joined the channel,
  a second run for the same three numbers sold none of them. They were no longer in the set a
  run can be confirmed for.
  *Fixed, both:* the two before-the-number answers are an `error` beside the flag. That is the
  pair the caller already files as *nothing was sent* — the offer `aborted`, the account
  `sellable`, the buyer's sentence on the row — and carries to the run. A filed offer passes
  the flag on too, so a throttle stops the run at the number that met it; that number's offer
  stands as the buyer answered it. The run's sentence and the console's words say *not taking
  numbers* instead of *under maintenance*.
- Tests: five in the mini-app file, all red first. Five mutations, each caught.
- **Decided, not a defect:** the one number that meets a throttle stays *offered* (**B6**). It
  did go over. Offering it again is the operator's tick, as for any failed offer.

## 2026-11-11 (cont. 4, a cloud session) — the buyer's own sign-in could be ended after a hand-over (review S3)

From `docs/REVIEW-2026-11-11.md`. `possession` signs the other devices out of an account so
that it is ours alone before it goes to a buyer (**D57**), and its first rule is *before, never
after*: after a hand-over the buyer's login is one of the "others". Nothing asked which side
of the hand-over an account was on. Proved by real runs against the in-memory Telegram, with
the buyer's device added to the account after each hand-over. Nothing here was seen in the
running app.

- **High — the hourly sweep queued the reset for a number a buyer had.** It selected every
  *sellable* **and held** account another device was on. *Held* is also where a handed-over
  number waits: for its sign-out, for a person to read an answer nobody could (**D98**), or
  after a power cut. The count of other devices is written when a run looks at the account
  before the hand-over, so such a number already carries it.
  *Evidence:* in all three states the sweep queued the task, and the task ended the buyer's
  device: `"the buyer's server / Telegram Desktop / 203.0.113.9" in []`.
- **High — the task itself refused a sold account and nothing else.** One queued while the
  number was in stock ran after it had been handed over.
- **High — *Clear all data* did the same.** Its last step is the same call, and it refused only
  *sold* and *offered*. It would also have emptied an account the buyer was signed in to.
- **Medium — the drawer's button and the bulk action queued it without asking.**
  *Fixed, all four:* one question, `possession.with_a_buyer`. A number is with a buyer when it
  is `offered` (except a hand-sale that has not got past its number, which is the moment the
  drawer's own step is for), or `held` with its last standing offer waiting for a person. The
  sweep lists it under `left_alone` and queues nothing. A task that reaches it late dials
  nothing and answers `left_alone`, with who has it. The button and the clear refuse with the
  same sentence (`account.with_a_buyer`, 409). A release is the person's word that the buyer
  does not have the number, and the sweep takes it.
- **Found by breaking the first version of the fix, and closed:**
  - An aborted offer written after the hand-over hid the offer that left. A hand-sale opened on
    the number and closed again leaves one; so does a pre-flight stop. The question now reads
    the newest offer that was *not* aborted.
  - A hand-sale opened on a held number signed its buyer out. *Sell by hand* is how such a sale
    is finished (**D98**), and its reservation queues the reset with itself. The reservation is
    now set aside, and what stood before it decides.
- Tests: `tests/test_the_buyers_own_sign_in_is_never_ended.py`, 20. Thirteen red against the
  unchanged code and four guards; two more red against the first version of the fix, and one
  more guard. Eleven mutations, each caught.

## 2026-11-11 (cont. 5, a cloud session) — the hourly ladder gave a working account a new IP (review T1)

From `docs/REVIEW-2026-11-11.md`. Proved against the in-memory Telegram with the probe as a
seam. Nothing here was seen in the running app.

- **High — an exit that still answered was replaced.** Verification files three misses as
  *unreachable*: the exit did not answer, Telegram named a flood wait, or Telegram went quiet
  after the exit had connected. Each starts the same streak. The hourly ladder queued
  `reproxy_and_verify` for all of them, and that function composed fresh exits, probed *them*,
  and wrote the first that answered onto the account. It never probed the exit the account was
  on. Its own docstring said *"it never rotates a working exit"*.
  *Evidence:* an account on its own NodeMaven exit, one verification that missed on a flood
  wait, then the ladder's task: the account was on a new exit row (`(3, …) == (2, …)`) and the
  trail said `account.exit_refreshed`. The same after a slow Telegram.
  *What it risks:* a new IP under a session that is signed in. `lessons.md` §28 records that
  move as what made Telegram revoke about 8 of 63 sessions on 2026-10-20, and *Change proxy*
  and *Fresh exit* have refused it at their door for a working account since 2026-10-21. The
  ladder and the task were not behind that door.
  *Fixed:* `reproxy_and_verify` probes the exit the account is on before it composes anything.
  An exit that carries a connection to Telegram is kept, the account is verified again through
  it, and the trail says `account.exit_kept`. A fresh session is composed only when the current
  exit does not answer. The rule is inside the function, so the ladder, the import's one retry
  and the *Fresh exit* button all keep it.
- **Low — three sentences promised *fresh exits* for every retry.** The bell's notice, the
  review dialog's subtitle and the note *marked dead* writes on an account. They say *retries*.
- **Two tests had passed for the wrong reason.** In `test_tglab_uses_the_current_exit.py` two
  cases scripted *every exit answers* and expected a move. They passed only because the
  current exit was never asked. Each now says why that exit does not answer.
- Tests: `tests/test_a_working_exit_is_not_changed.py`, 6 (4 red first, 2 guards). Four
  mutations, each caught.
- **The cost, accepted** (**D43**, amended): an exit that answers the probe while Telegram
  stays silent through it is no longer replaced by the app. *Change proxy* is the person's way.
- **Left open:** `tgsell proxy-refresh` is a second writer of exits with no such guard (the
  review's report, not read again here). The cause of a miss is still not written on the
  account; T3 starts that.

## 2026-11-11 (cont. 6, a cloud session) — the guard for the buyer's sign-in read too little (the second read of S3)

From a second reader of `c423a4e`, who was given the diff and not the reasoning. Each finding
was read in the code again and then proved against the in-memory Telegram. Nothing here was
seen in the running app.

- **High — an offer stopped inside the sign-out door was read as "nobody has it".**
  `with_a_buyer` asked whether the number's last standing offer was *waiting for a person*.
  The door moves an offer to `settling` before it writes the sale. A refusal after that — the
  archive copy does not verify, the ledger refuses the write — leaves it there, with the
  account `held`. Recovery leaves it there too, because the money is safe and the door can be
  entered again.
  *Evidence:* a run, a receipt, an archive that did not verify; then the hourly sweep. The
  buyer's device was gone (`THE_BUYER in []`). The task did the same, and the button and the
  clear did not refuse.
  *Fixed:* a held number is with a buyer when **any** offer of it is still open: neither
  `settled` nor `aborted`.
- **High — another buyer's history hid the offer that was waiting.** The history sync writes
  an offer for every number a buyer's chat mentions. For a number that buyer has no offer of,
  it is a new row: `settled`, with a newer id. The guard read the newest offer that was not
  aborted, found that row, and answered "nobody".
  *Evidence:* the number with TG-LioN, and an old TG GET receipt for it read from the record.
  The sweep queued the reset and the task ended the buyer's device.
  *Fixed:* by the same rule. Any open offer decides, whatever was written after it.
- **Medium — a hand-sale was refused its own step once the buyer asked.** The guard read the
  reservation's stage. *The buyer asked for the code* is the buyer asking; it has nothing to
  sign in with yet. The reset the reservation queues may not have run by then, and the
  drawer's button is still on screen. Both answered *left alone*, and the number would have
  gone over with the registrator still on it.
- **High — and a code read from anywhere but the drawer's button was not seen at all.** The
  row's *Read login code* and TG Lab read codes without moving the reservation's stage. After
  one, the buyer signs in, and the button still queued the reset.
  *Evidence:* a reservation, a code read through `verification.read_login_code`, the buyer's
  device added. The button did not raise.
  *Fixed, both:* what says the buyer may be on the account is a login code **read** for the
  number since the hand-sale began (`manual_sales.code_was_read`, from the line the reader
  writes on the trail). Until then the hand-sale's step is allowed, the buyer asking or not.
- Tests: `tests/test_the_buyers_own_sign_in_is_never_ended.py`, 20 → 33. Against `c423a4e`:
  7 red, 26 green. Eleven mutations, each caught by the test meant for it.
- **The cost, accepted** (**D57**, amended again): a number released, offered again, and then
  held with its old offer never closed is left alone until that offer is closed or the number
  released. The first version let the newer offer decide.
- **Found by the same read, not fixed here** (the next commit): at start-up, recovery aborts
  an open hand-sale and sets its account `sellable`, whatever it was before and whether or
  not the buyer had the code. Closing the drawer after the code does the same (review **S5**).
- **Read, not tested:** a refusal at the archive, in the `settle_offer` task, leaves the
  account's release window and the task's hold to run out by themselves. The comment above
  them says both exits relock at once.

## 2026-11-11 (cont. 7, a cloud session) — a number sold by hand went back on sale (the second read of S3, and review S5)

From the second reader of S3, and from the review's own S5, which it had reported and not
checked. Each was read in the code and then proved against the in-memory Telegram, with the
login code read by the real reader. Nothing here was seen in the running app.

- **High — a restart put a hand-sold number on sale.** A hand-sale is a reservation: an offer
  with `source="manual"`, no verdict, in the state a run's offer starts in. Start-up recovery
  selects offers by state. It read the reservation as a run's offer the process had died on,
  wrote `aborted`, and set the account `sellable`.
  *Evidence:* a hand-sale opened on an `unverified`, a `held` and a `locked_2fa` number, then
  `settlement.recover()`. Each was `sellable`. So was one whose login code had been read.
  *What it risks:* a number no run would take is offered by the next run; and after the code,
  the buyer is signed in to a number that is back in stock.
  *Fixed:* recovery leaves a hand-sale's reservation alone. The sale is the operator's, in
  the operator's own Telegram; the app stopping does not interrupt it. Once it is recorded it
  has a verdict and is recovered as any other offer is.
- **High — closing the drawer after the login code put the number back in stock.** `cancel`
  restored what the account had been, whatever stage the sale had reached. The drawer calls
  it on every close that is not a record: the button, Escape, a click on the scrim. The
  60-minute job calls it for a drawer left open (review **S5**).
  *Evidence:* a reservation, a code read through `verification.read_login_code`, then
  `cancel`: the account was `sellable` and the offer `aborted`. The same from the job.
  *Fixed:* once a login code has been read for the sale, closing **holds** the number. The
  offer waits for a person (`manual_sale.closed_after_code`), the row says why, and the
  drawer's close shows the sentence. Before any code, closing gives the number back as before.
- **Medium — a number one buyer may have could be sold by hand to another** (review **S5**).
  The drawer's door takes a `held` number, and the already-sold check is per buyer. *Held* is
  also where a number waits when a buyer may have it (**D98**).
  *Evidence:* a number held after TG-LioN's unread answer: `start` for TG GET did not raise.
  *Fixed:* the door, the preview and *Record* say who has the number
  (`account.with_another_buyer`) and write nothing. The buyer that has it can still be sold
  it, which is how **D98** says such a sale is finished. A release is the person's word, and
  after one the number can be sold to anybody.
- **Low — a held number opened by hand and closed again lost its reason.** The reservation
  writes *hand-sale to … in progress* over `held_reason`, and closing left nothing there. The
  offer that is still open carries the sentence, and closing now puts it back.
- Tests: `tests/test_a_hand_sale_keeps_the_number_once_its_code_has_been_read.py`, 21.
  Against `b3dab18`: 10 red, 11 green. Seventeen mutations. Fifteen were caught at once. Two
  survived and each showed a missing test: a kept number opened for one buyer and recorded
  for another, and a released number given back with no old reason. With those, all
  seventeen are caught.
- **Not changed:** the bell's notice for such an offer is still titled *Offers flagged during
  a run*.

## 2026-11-11 (cont. 8, a cloud session) — an account with no exit was dialled from this machine's own IP (review T2)

From `docs/REVIEW-2026-11-11.md`. Proved against the in-memory Telegram and, for the gateway's
own refusal, against the real adapter without a network. Nothing here was seen in the running
app.

- **High — every dial but a run's built an empty proxy and dialled.**
  `verification.build_credential` left the proxy empty when the account had no exit and refused
  nothing, and Telethon reads `proxy=None` as *no proxy*. A run's pre-flight refused such an
  account, and TG Lab's bridge refused it; nothing else asked.
  *Evidence:* an account in stock with its exit cleared. A verify called `whoami` on it. The
  login-code reader read its code. The sign-out of other devices ended the registrator's
  device. A hand-sale recorded with a sign-out signed it out. A queued `read_login_code` task
  finished *done*, having read the code. All through the in-memory Telegram, with no exit.
  *What it risks:* Telegram seeing one IP sign many accounts in, which every exit in the stock
  exists to prevent (**R5**). On the operator's stock machine 276 accounts had no exit.
  *Fixed* (**D99**): `build_credential` raises `NoExitError` (`account.no_exit`), and both
  gateways refuse an empty proxy. A verify answers `no_exit` without dialling and writes it on
  the row. A task that meets the refusal is filed done and skipped, not retried. The doors
  refuse in words; the sign-out door answers `settlement.no_exit` before writing anything. The
  re-verify, possession and 2FA sweeps leave such an account out.
- **Medium — a working account with no exit could not be given one.** *Change proxy* and
  *Fresh exit* refuse to move an alive account off the exit it has (§28). An account verified
  from this machine's own IP is alive and has no exit, and was refused as "working on the exit
  it has". *Fixed:* an account with no exit is *in doubt* (`inventory.exit_in_doubt`).
- **Five test rigs had dialled accounts with no exit** and passed only because nothing refused:
  the sign-out tests in `test_receipt_handover.py`, `test_selling_duplicate_safety.py` and
  `test_sign_out_eligibility_and_safety.py`, the frozen recheck, the 2FA batch, and the test
  that a working account keeps its exit, which had no exit to keep. Each now has one.
- Tests: `tests/test_nothing_dials_an_account_without_an_exit.py`, 14 (10 red first, 4 guards).
  Thirteen mutations, each caught.
- **Left open:** an account filed *unreachable* before **D99**, with no exit, is still picked by
  the ladder and by *Fresh exit · N*, and given a composed exit (`docs/TODO.md`).

## 2026-11-12 (a cloud session) — the backups could not be opened after the failure they exist for (review W1)

From `docs/REVIEW-2026-11-11.md`. Proved against a real SQLite database and the real cipher, in
temporary folders; the commands were then run by hand, end to end, in a scratch folder. Nothing
here was seen in the running app, on Windows, or against real stock.

- **High — the key that opens a backup was kept only inside the database it is a backup of.**
  Both artefacts are sealed with the vault's data key, and the only stored copy of that key was
  the wrapped key in the `vault.key` settings row of `app.db`. A set was two files in
  `data/backups`, on the disk they copied.
  *Evidence:* a backup taken; then the data folder deleted, the vault locked and the keyring's
  pepper changed, which is a replacement PC. Nothing left on the disk could produce the key:
  the report had no `key_file`, and `restore_file` had no way to be given one.
  *What it risks:* the disk dies, or a power cut corrupts `app.db`, and every `.enc` ever
  written — copied off the machine or not — cannot be opened. The session files in the vault
  are the stock, and the ledger is the one thing here that cannot be rebuilt.
  *Fixed* (**D100**): each set has a third file, `key-<stamp>.json`, the same wrapped key,
  written first. `restore_file(..., key_file=, passphrase=)` opens a backup from it in a box
  of its own, with no database and without opening the live vault.
- **High — on an old installation the key file would have opened nowhere but at home.** A key
  minted before the recovery wrap existed (§186) is wrapped with this machine's keyring pepper
  only.
  *Evidence:* a `vault.key` row with its `recovery` removed still had none after an unlock.
  *Fixed:* the passphrase-only wrap is added when the vault is opened (`auth._open_vault`, and
  the development unlock), opened once before it is stored, and never allowed to stop the
  unlock. *What that gives up* is in **D100**: such a key was bound to its machine until now.
- **High — `tgsell backup --restore` on an empty data folder made a new vault key and a new
  database.** `main()` ran `ensure_schema()` before every command, and the restore shared
  `_unlock_or_exit()`, which on a vault with no key asks for a passphrase and mints one.
  *Evidence:* run with the real command on the code as it was (`b1175fb`). A backup taken on
  one data folder, copied, and restored into an empty one. The command said *This vault has no
  passphrase yet. Choose one*; the **same** passphrase was typed; it answered *Vault
  initialised*, then `error [vault.error]: A stored secret could not be decrypted — wrong key,
  or the row moved`, exit 2. No file was restored, and the empty folder now held a new
  `app.db` whose wrapped key was not the old one.
  *Fixed:* a restore takes its key from `--key-file`, else from the key file beside the backup
  (its own stamp, else the newest), and then opens no database. With no key file and no
  database it refuses before anything is made; with a database that has no vault key it
  refuses rather than giving it one. It also refuses to be laid under another database's
  `-wal`, `-shm` or `-journal`, which is what `--to data\app.db --force` after one start of
  the app would have done.
- **Medium — a backup was written in place and never opened.** `_seal` wrote the `.enc` under
  its final name with `write_bytes`.
  *Evidence:* with the cipher swapped for one that returns bytes that are not a ciphertext,
  `run_backup` reported success. With the folder watched at each write, the file had its
  trusted name while it was still being written, which is what a power cut finds.
  *Fixed:* `.part`, forced to the disk, read back, proved (an artefact is decrypted under the
  name it is about to take; a key file is compared), renamed last. A disk that kept seven
  bytes of the key file, or of the database, is refused.
- **Medium — the plain copies were made in the system's temporary folder and mostly left
  there.** `tempfile.mkdtemp()` with no folder is `%TEMP%`; `_shred` overwrote the first
  mebibyte and unlinked the rest as it stood; a run that died left both for ever.
  *Evidence:* the scratch path was outside the data folder; a 3 MiB file of zeros still held
  zeros after `_shred`.
  *Fixed:* `data/backup-scratch`, overwritten whole, and the next backup sweeps what a dead
  run left once it is an hour old.
- **Medium — nothing said a backup had stopped arriving.** The age was a date on a Settings
  panel. A backup is skipped while the vault is locked, which is the state after every
  restart.
  *Evidence:* nine hours after the newest backup, on an hourly schedule, the bell had no line
  about it; nor with no backup at all.
  *Fixed:* four notices read off the folder — old (three missed intervals), none at all,
  folder not there, disk with room for fewer than three sets.
- **Medium — the prune kept "the newest N of each kind" by file time.** With a key file that
  is three kinds, and a database kept without its key is not kept. *Fixed:* by stamp, a set
  whole; a key file with nothing to open is never counted as a set, so strays cannot push the
  real ones out; at least the set just written is always kept.
- **Found in the fix itself, each as a test first.** A folder setting means a folder that can
  be missing: `ensure_dirs()` made it at every start, so an unplugged disk would have been an
  app that does not open. `TGSELL_BACKUPS_DIR=` set to nothing would have been `.`. A disk
  that stays full would have left one key file an hour. The plain copy's path now goes into
  `VACUUM INTO '…'` from under the data folder, where an apostrophe in a folder name broke the
  statement.
- **Found, not fixed — the server does not read `.env`** (review W8, added today). `b8cbf50`
  (2026-10-13) deleted `env_file=".env"` from `Settings.model_config` in the same commit that
  deleted `.env.example`. *Evidence:* `TGSELL_PORT=9999` in `<repo>/.env`; `Settings().port`
  is 8765. The launchers still read three keys from the file. Not put back here: it would
  make a file ignored for a month decide the passphrase, the data folder and the proxy
  identity at the next start. `docs/TODO.md`, `[!]`.
- **Documents that were wrong before this, corrected with it.** SECURITY §9 said *nightly* and
  *14 of each*. Its pepper row, and the header of `infra/secrets.py`, said a copied `app.db`
  is useless on another machine, which has not been so since §186. OPERATIONS §5's drill
  named `--vault` and `--safe-mode`, flags the command line does not have. UI-UX said the
  restore command is shown beside the copies. TECHNOLOGY said `backup_keep` is settable
  1–365; it is 1–2000.
- Tests: `tests/test_a_backup_opens_without_the_database.py`, 73 tests. First run, against the
  code with only the error class added: 48 tests, **37 red, 11 guards green**.
  Ninety clauses broken on purpose, on copies of the tree so the working tree was never touched. 87 caught at once. Three survived: a lock check `SecretBox.decrypt` already makes, and a clause for an installation with no vault, which no session can see — both were removed; and the notice's wording while the switch is on, which no test had read — an assertion was added. A first, serial pass had already found two tests that were owed (a file that has its name *while* it is being written; a key file the disk cut short) and one mutation that changed nothing and was rewritten. The list was brought up to the final code (88) and started again before the commit; its result is in the next entry.
- **Left open:** the restore has not been run on a second Windows PC; W8; `data/quarantine`
  and four other folders are not in a set; two documents describe a key rotation that does
  not exist; a restore with no `--to` writes a plain file into the backup folder
  (`docs/TODO.md`).

## 2026-11-12 (cont., a cloud session) — a settings file that decided nothing, and three places that said it did (review W8, D101)

Found while giving the backup folder a setting, and closed the same day on the operator's
word: *"don't keep any env, make automatically handle all the things — you can use db file"*.
Proved by tests and by running the app in a browser against a scratch folder, on Linux. The
two batch files were edited and **not run**: there is no `cmd.exe` here.

- **Medium-High — the server did not read `.env`, and everything said it did.** `b8cbf50`
  (2026-10-13) deleted `env_file=".env"` and `env_file_encoding` from `Settings.model_config`
  in the commit that deleted `.env.example`. The template was missed and rebuilt on
  2026-11-09; this half was not.
  *Evidence:* `TGSELL_PORT=9999` written into `<repo>/.env`; `Settings().port` → 8765.
  `Settings.model_config.get("env_file")` → `None`. No loader anywhere else in the tree.
  *What it risked:* nothing loud. Whatever an operator believed was set in the file, and was
  not also a Site Settings row or a connected proxy account, was the code's default. The
  defaults are the safe ones (`safe_mode` on), and the proxy identity has been connected in
  the app since 2026-10-07, which is probably why a month passed.
  *Closed* (**D101**), not by putting the file back: nothing reads a file of settings now, on
  purpose, and a test holds it there. `.env.example` is deleted.
- **Medium — the launchers read a port the server did not.** `start.bat` and `tunnel.bat`
  took `TGSELL_PORT`, `TGSELL_RUN_AS_ADMIN` and `TGSELL_AUTO_INSTALL` from `.env` themselves.
  A port written there sent the launcher to one port and the server to another: the launcher
  would call a running app *not running* and start a second one, which refuses with *another
  instance is already running* — the very fault `:resolve_port` was written to end.
  *Evidence:* read in the two files against `config.py`. Not run.
  *Fixed:* no launcher reads a file. The port is the window's or 8765; the download question
  is the window's or yes; the Administrator question is the window's, else the operator's
  choice in the app, else yes.
- **The two things that lived in the file have a place in the app.** *Backup folder*
  (`backups_dir`, a new `path` kind on Site Settings: a whole path, made and written to once
  before it is accepted, the owner's alone to change — at the route, not only in a helper)
  and *Start with Administrator rights* (`run_as_admin`), which `start.bat` reads before the
  app runs through `python -m app.server.preflight launcher`: the one row, out of
  `data/app.db`, read-only, standard library, 47 ms.
  *Seen in the running app:* a bare folder name refused in a toast in the server's words; a
  real folder taken, *Back up now* naming it, three files written there and listed under
  *Copies on disk*; the switch turned off, and `preflight launcher` printing
  `RUN_AS_ADMIN=false`.
- **A `.env` that is still in the folder is said, not read and not imported.** The start and
  the bell (`settings_file_not_read`, which replaces `settings_file_misnamed` — a notice
  that told people to rename a file to `.env` so that it would be read) name the file and
  the settings in it, never a value.
- **Low — a setting changed just before the cache's two seconds ran out was read back as the
  old value.** `app_settings.set_value` writes through the cache and meant to stamp it fresh;
  it assigned a local `_cache_at`. *Evidence:* a cache 1.95 s old, a change, a read 0.1 s
  later inside the same transaction: 72, where 5 had just been set. *Fixed:* `global`.
- **Low — what one test chose on Site Settings could be the next test's setting.** The
  override cache outlived the test's database by up to two seconds; a backup folder chosen
  in one test was where the next one backed up to. `tests/conftest.py` forgets it between
  tests. It showed only once the stamp above was real.
- **Documents that were wrong before this, corrected with it.** `docs/DESKTOP_BUILD.md` said
  settings can be supplied in `%LOCALAPPDATA%\TG Sell Automations\.env`. `docs/SECURITY.md`
  said ten settings have a route; thirty do. `docs/env.md` said `tests/conftest.py` sets
  `env_file` to `None`; it never did in this tree. `scripts/scan_secrets.py` exempted
  `.env.example`'s content from the scan.
- Tests: `tests/test_there_is_no_env_file.py`, 42. First run, against the unchanged code: 40
  tests, **31 red, 9 guards green**. Thirty-nine clauses broken on purpose: 37 caught at
  once. Two survived — a second refusal for a number where one already covers it, folded
  away; and a test that could not have seen a database being made, because the folder it
  would have been made in was not there. With the folder there, the mutation is caught.
- **Recorded here because the W1 entry was closed first:** W1's list, brought up to its
  final code, was run again after that commit — **88 of 88 caught** (87 by the harness; one
  whose line had been rewritten, re-expressed by hand against `a220912`).
- **Left open:** `start.bat` and `tunnel.bat` have not been run since they were edited; a
  `.env` on each machine still holds the proxy account's password in the plain until it is
  deleted; the port has no row in the app (`docs/TODO.md`).

## 2026-11-12 (cont. 2, a cloud session) — work no screen could reach, and a report that counted to one (5c-2, 5c-3, D102)

**Asked** (the operator, twice the same day): *"frontend backend fully align each of them? if
frontend … have any gap then update"*, and *"Backend + Frontend all updated??"*.

**Found, by reading every route against every call** (263 routes, 238 client methods):

1. **Twenty-two client methods nothing called.** Each was a button that came off a page and
   left its half of `client.ts` behind — *Add a proxy*, *Export CSV*, the fresh-exit button
   for every unreachable account, three window buttons.
2. **Forty-two routes no screen reached**, of two kinds nothing told apart. Thirty are
   somebody else's or kept on purpose (`start.bat`, the upload page, a script with a key).
   **Twelve were finished work with nowhere to reach it from:** a sale's receipt and its
   correction, the recovery pass (read and run), the weekly clean-up of sold accounts (run,
   past runs, decisions, the archive of one number, restore), the decay and login-code
   reports — and *Cancel scan* for a connected account's chats, which the stock drawer had and
   the account page did not.
3. **Four fields that did not agree.** `delisted_at` (prices) and `seller_account_id`
   (conversations, scans) were sent and typed nowhere. `provider` (an exit) and `balance_cents`
   (the kookeey account) were typed and never sent — and the *Change proxy* picker branched on
   `row.provider` for as long as it existed without the branch once being taken.
4. **A word nobody wrote.** The account drawer's *Activity* printed `event.kind` with the
   underscores taken out.
5. **The login-code report was wrong, and had been since it was written.** Found by drawing it
   for the first time: *Stock health by country* read **17%** for a country whose six login
   codes had all arrived.

**The confirmed cause of 5.** `reporting.otp_success` summed `Offer.otp_received`, a Boolean.
SQLAlchemy types the sum of a Boolean as a Boolean, so the database's `6` came back through the
column's own converter as `True`, and `int(True)` is one. Every country with a code arrived was
reported as *one* arrived and its rate as `1 / asked`: **a country looked worse the more it was
asked**, the opposite of what the figure is for (**R3**). No other query in the server sums a
Boolean; the decay report beside it already used a `case`.

**The fix.**
- `app/server/api/callers.py`: every route no screen calls, whose it is (`launcher`, `portal`,
  `program`, `kept`, `alias`) and why (**D102**). Data; nothing at run time reads it.
- `client.ts`: nineteen dead methods and the eight types only they used are deleted; the four
  fields are typed as sent; the picker reads the provider off the host.
- `accountEvents.ts`: words for all twelve `AccountEventKind` values, used by the drawer.
- The screens: Sales — a row opens the sale (the buyer's words with numbers masked, the price
  line it was priced from, *Correct this sale*). Live runs — *Recovery* (what the last start
  found, in three kinds with what each means, and *Run the pass now*). Dashboard — *Stock
  health by country*. Settings → Scheduled work — *Clean-up of sold accounts* (*Preview*, *Run
  now* behind a confirmation, each run's decisions in words, a number looked up in the archive
  and its files put back). The account page — *Cancel scan*.
- `reporting.otp_success` counts with a `case`, in a fixed order.
- Seen on the way, and fixed because it was on the tab being added to: the *What it does*
  column of Scheduled work had no width and no `grow`, so every description wrapped two words
  to a line beside half a screen of nothing.

**Verification.**
- **Red first.** `tests/test_the_screens_and_the_server_agree.py`: 8 tests; against the
  unchanged code 5 red, 3 guards green. `tests/test_the_login_code_report_counts.py`: 4 tests,
  all 4 red against the unchanged report (`DE: 6 codes arrived and the report says 1`).
- **In the running app** (scratch data, the in-memory Telegram, a browser): a sale opened and
  its exchange read with the number masked; a correction of −0.30 recorded and the sale's net
  read back as 90 cents, a second one as 60; *Recovery* opened and the pass run; *Stock health*
  read 100% and 33% where it had read 17% and 11%; the clean-up previewed, a run opened to its
  decisions, a number found in the archive and one that is not there said so. No page error.
- Thirteen node tests for the logic that was pulled out to be testable: the amount typed into
  a correction (`0.29` is 29 cents, not 28), the report's thresholds and order, the clean-up's
  words against the decisions `cleanup.py` writes.

**Not done, and said.** The top bar's *Minimise* and *Maximise* (asked for 2026-10-18) are not
drawn and were not put back: which the operator wants is theirs to say, and a frameless window
cannot be tried here. The internal reconciliation has no screen on purpose (**D102**).

## 2026-11-12 (cont. 3, a cloud session) — the cloud-password reset never made its second ask (review I1, task 6)

**The symptom.** An account stuck behind a cloud password nobody holds is sent through
Telegram's reset: *Reset the cloud password* (or the hourly 2FA sweep) asks, Telegram names a
date seven days out, and the account waits as *Waiting · twofa_reset* until then (**D59**). On
the date, the hourly possession sweep is meant to ask again and finish it. It never did. Every
such account waited past its date for ever — the one state that is supposed to end on its own
instead never ended.

**The confirmed cause.** The possession sweep's due path calls `cloud_password.queue_reset`,
which asks `reset_eligibility`. That function answered `already_active` — *"a timer is already
running; do not start another"* — for **every** account whose `waiting_kind` was `twofa_reset`,
the running timer and the expired one alike. So the day-seven ask was refused as a duplicate of
the very wait it was meant to end. `queue_reset` returned False, nothing was queued, and the row
sat on. The guard arrived with `cedfe75` (2026-10-24); no test covered the day-seven path, so
nothing caught it.

**The fix.** `reset_eligibility` now tells the two situations apart. While `waiting_until` is in
the future the timer is running and the answer is still `already_active` (left strictly alone —
`test_existing_reset_timer_is_never_requested_again` still passes). Once `waiting_until` has
passed the account is *due*, and that is the second ask: it is eligible once it clears the
dial-safety gate every reset passes (`_due_reask_decision`: no reset already in flight, a
session to dial, an exit to dial through per review T2, a free lease, no conflicting task). The
first-request preconditions (LOCKED_2FA, the cloud-password gap) are skipped, because a waiting
account is quarantined, not locked, and has long since passed them. The worker's `reset_task`
already handled a quarantined waiter — `ok` re-verifies, `wait`/`retry` re-parks with the new
date — so no handler change was needed.

**Red first.** `tests/test_the_cloud_password_reset_asks_again_on_day_seven.py`: 6 tests, 3 red
against the unchanged code (the day-seven sweep queues nothing; a due waiter reads
`already_active`; a due waiter with no exit reads `already_active` rather than the exit refusal)
and 3 guards green (a running timer left alone; no double-queue when a reset is in flight; a
frozen waiter blocked). Green after.

**Verification.** `ruff` clean; the three neighbouring suites (twofa recovery, no-exit dials,
account-recovery guards) green; the full suite 817 passed, 2 skipped.

**Not done, and said.** The three `[reported]` items under I1 in the review are untouched:
sidecars marked *password set, not handed over* never dialled; the sweep taking the 25 lowest
ids before it checks eligibility; a reset found during verification refused by its own task row.

## 2026-11-12 (cont. 4, a cloud session) — a price list in two messages was half read (review P1, task 7)

**The symptom, days away not hypothetical.** A buyer's price *command* returns its whole list,
so a country absent from the answer is delisted as *no longer bought*. BOT - STAR's `/cap` reply
was measured at 94% of Telegram's one-message cap on 2026-11-09 and climbing ~11 characters a
day. Once it passed the cap the list would arrive as two messages, the app would read only the
first, and every country on the second would be delisted with a false *no longer in the list* —
BOT - STAR out-pays the other three in sixteen countries.

**Two causes.**
- `await_reply` set its future on the **first** message and `wait_for` returned there, so a
  two-message list was read as one (`infra/telegram/telethon_gateway.py`).
- `_ask` filed whatever it got as the buyer's **whole** list (`full_list=True`), which runs the
  delisting sweep (`services/price_sync.py`).

**The fix, both halves.**
- `await_reply` takes `quiet_s`. Unset (the sale path) it is unchanged — the first message is the
  answer and it returns at once. Set (the price path, `REPLY_QUIET_S = 2s`) it keeps collecting
  until the bot has been quiet that long, bounded by the timeout, so the continuation is
  gathered. The parameter runs through the gateway Protocol and the fake (which already drains
  every queued message at once, so it models the collected result).
- `_ask` skips the delisting sweep (`full_list=False`) when the last message reaches the cap,
  measured in UTF-16 units — the unit Telegram counts, and the one a list of flag emojis reaches
  first (`_utf16_units`, `_looks_truncated`, `TELEGRAM_MESSAGE_CAP = 4096`, `NEAR_CAP_MARGIN =
  128`). The prices that were read are still ingested; only the sweep is held back, because a
  country missing from half a list is not evidence of anything.

**Red first.** `tests/test_a_price_list_in_two_messages_is_read_whole.py`: 7 tests. Against the
unchanged code 6 are red — the cap helpers do not exist, `_ask` does not pass `quiet_s`, and a
near-cap answer is ingested with `full_list=True` — and the 7th (a short list still delists) is
the guard, green on both. Proved by reverting the four source files to HEAD, running (6 failed),
and restoring. Green after.

**Verification.** `ruff` clean; the price and routing suites (`test_every_buyers_price_list_is_read`,
`test_a_delisted_price_is_not_listed`, `test_routing_is_about_price_not_the_switch`,
`test_run_offers_end_to_end`) green; the full suite run. No web change.

**Not done.** The gateway's real quiet-period collection is live-network behaviour and is not
unit-covered (the rest of that method is marked the same). P2 — surfacing a dead feed on the
bell — is a separate `[reported]` item, not this task.

## 2026-11-12 (cont. 5, a cloud session) — a dead price command behind a live channel never reached the bell (review P2, task 8)

**The symptom.** A price *command* (`/cap`, `/list`) returns the buyer's whole list, and routing
runs on it. When BOT - STAR's `/cap` changed shape around 5 Nov 2026 the parser read **0** of its
212 lines, and it stayed that way until the 9th — four days — while its price *channel* kept
posting. Nothing on the bell said so, and routing worked from four-day-old numbers. BOT - STAR
out-pays the other three in sixteen countries.

**Why the bell was blind.** The `stale_prices` notice reads `max(observed_at)` across *all* of a
buyer's prices, and a channel is stamped on every pass, so the newest price stayed fresh and the
notice never fired. "Answered, but no line was a price" was written to the sync run only, which
the bell does not read. So a command that is being asked and returning nothing was invisible.

**The fix (the first and decisive bullet of P2: per-source health).**
- New table `price_feed_health` — one row per buyer and *asked* source (`command`). `last_parsed`
  is the most recent pass, `last_ok_at` the last pass that read anything, `best_count` the largest
  list ever read (the "212"). Migration `c3e7a1f45b92`; model and migration agree.
- `pricing.record_feed_health(session, buyer, source, parsed)` upserts it. Called from inside
  `_ingest` for a `command` answer (same transaction as the ingest), and from
  `_note_command_silent` on the no-reply path (its own session). A channel/paste is passive and
  is not tracked.
- `notifications._dead_feeds` + the `price_feed_dead` notice: a feed checked within the window,
  `last_parsed == 0`, `best_count > 0`, buyer active — named as *"BOTSTAR (0 of 212 since 05
  Nov)"*, worst (longest-silent) first. Distinct from `stale_prices`, which it sits beside.

**A design turn worth recording.** The health write first lived in its own `session_scope`
helper called from `_ask`. That broke the P1 unit tests, which drive `_ask` with a stub client
and a monkeypatched `_ingest` and never build the schema — the helper's `select(Buyer)` hit a
missing `buyers` table. Moving the answered-case write *inside* `_ingest` (which the P1 tests
replace, so it never runs there) fixed that and made it transactional; only the rarer no-reply
write keeps a session of its own, and no unit test exercises that path.

**Red first.** `tests/test_a_dead_price_feed_reaches_the_bell.py`: 11 tests — the recorder
(count, last-good time held on an empty pass, `best_count` only climbs), `_dead_feeds` and its
guards (healthy, never-read, no-longer-asked, paused, worst-first), and the notice end to end
through `collect()`. Red against HEAD by construction: `PriceFeedHealth`,
`pricing.record_feed_health` and `notifications._dead_feeds` did not exist.

**Verification.** `ruff` clean; models-and-migrations agree; the price, delist and proxy-balance
suites green; the full suite run. No web change — the bell is data the Dashboard already draws.

**Not done.** The other three P2 bullets: a line with a price but no `$` (`0.40 USD`); NewOne's
empty `capacity` read as 0; health for the mini-app `orders` feed. Each is separate from the
dead-command case this closes.


## 2026-11-12 (cont. 6, a cloud session) — a wait Telegram asked of a stock account was forgotten, and the exit was blamed (review T3, task 9)

**The bug.** Telegram answers too many requests with a wait: *do not use this account for N
seconds*. The operator's own accounts write it down (`seller_accounts.cooldown_until`, since
2026-09-08). A stock account had no column, so the wait was known for one call and then gone:

- A **verify** filed it `unreachable` — the word for an exit that did not answer.
- A **run** caught it with `except Exception`, wrote *"could not connect through its exit:
  Telegram is asking us to wait 517s…"* on the offer, aborted it and put the number back to
  sellable. An aborted offer is not one the buyer has seen (**B6**), so the next run took the
  same number and dialled into the same wait.
- The **row** then read *"the last dial never reached Telegram — fix the exit, then re-verify"*.
- `inventory.exit_in_doubt` passed the account, so *Fresh exit*, *Change proxy* and the
  header's *Fresh exit · N* offered a new IP for a signed-in account whose exit had just
  carried Telegram's answer (`lessons.md` §28: what made Telegram revoke sessions).
- The hourly **ladder** asked again on its own clock (one hour), not Telegram's. T1's fix kept
  the exit only when one probe of it answered.

**Evidence.** Read in the code first, since the finding was `[reported]`: every sentence of
T3 held, and the last three bullets above were found on the way. Then 34 tests red against the
unchanged source (below).

**The fix (D103).**
- `accounts.flood_until` — migration `d5f1b8e42a70`, `ALTER TABLE … ADD COLUMN`, no rebuild.
- `verification.note_flood_wait` writes it (never shortens; `account.flood_wait` in the audit
  trail). **One door**, `verification.open_account`, opens every stock account's connection and
  writes the wait before the error travels on. The eight callers that asked the gateway
  themselves — verify, the run, the login-code reader, settlement's sign-out, the sign-out of
  other devices, the clear, the cloud-password reset, the chat scan — ask the door.
- A verify also writes the wait that arrives one call later, on `who am I?`, and clears the
  column on any dialled answer that is not a wait.
- **Nothing that only dials goes out inside the wait:** `worker.claim_one` leaves out the kinds
  in `WAITS_OUT_A_FLOOD_WAIT` for such an account, in the statement, not the loop;
  `verify_account` answers `flood_wait` without dialling; `selling.preflight` refuses for free
  and `selling.eligible` skips it as `flood_wait`; `unreachable.due` waits for Telegram's time.
- **The exit is not blamed:** while the column is set (during the wait and after it, until
  Telegram answers) `exit_in_doubt` is false, `refuse_dial(new_exit=True)` answers
  `account.flood_wait`, `fresh_exit_can_reach` leaves the account out, and
  `reproxy_and_verify` asks no exit and changes none.
- **Said:** readiness has a `flood` check, only while a wait runs; the *Signs in* line no
  longer says *fix the exit* for this miss. Inventory draws *Telegram wait* / *wait over*
  where it drew *unreachable*. The offer's own sentence names Telegram, not the exit.

**Left through on purpose.** `settle_offer` and `read_login_code` are not held at the claim and
the door refuses nothing: the first writes the sale before it dials and owes a sign-out inside
a buyer's window, the second is read for a buyer who is waiting.

**Red first.** `tests/test_a_flood_wait_is_written_on_the_account.py` (31) and three new tests
in `tests/test_a_working_exit_is_not_changed.py`. With `app/server` stashed back to HEAD:
**34 failed, 6 passed** across the two files; the six are guards for what must not change (a
wait that has run out stops nothing; what a buyer is waiting on is not held; a dead exit still
gets a fresh one). Three existing T1 tests were changed, not weakened: they said *an hour
later* and ran at once, which is now inside the wait, so their rig moves the date into the past
first — and the flood case now expects **no** exit asked, where it expected one probe.

**Found by running it.** Started on scratch data with four accounts: the row inside its wait
listed *Signs in — …a wait Telegram asked for, which is over now* under the blocker saying it
was still running, and the health cell said *Telegram wait* for a wait that had passed. Both
fixed, and the first has a test.

**Verification.** `ruff check` and `ruff format` clean; secret scan clean; models and
migrations agree; the full suite; `npm test` 131; `tsc`; the style gate; `vite build`. In the
app: `blocker: flood` for both shapes of wait, *Fresh exit · N* counting only the ordinary
miss, *Verify now* answering 409 `account.flood_wait`.

**Not done.** A wait still counts as one of the streak's *attempts*, which the proposal to mark
an account dead reads. Telethon's own `FloodWaitError` from a call *after* the connect is not
the gateway's `FloodWait`, so it is not written and the worker treats it as a failure. The rest
of T7 (the proxy of each open, an open count, scripted hangs). A real Telegram wait has not
been met with this build: the connect's wait and the fake's are the same class and sentence,
and that is the whole of the evidence.

## 2026-11-12 (cont. 7, a cloud session) — a call that was never answered held its slot until the app was restarted (review T4, task 10)

**The bug.** The connect to a stock account has a time limit, and a verify bounds its own
three steps. No other call on that connection had one: the sign-out a sale is owed, the
sign-out of other devices, a clear, the cloud-password reset and its cancel, a chat scan, the
login-code read. An exit that stops carrying a connection *after* it has opened sends no
answer and no error, and Telethon reconnects through the same exit by itself, so the call
waited for ever. The worker renews a running task's leases for as long as its handler runs,
so the wait held the task's slot — one of the two a person is standing over — and the
account, until the app was restarted.

**Evidence.** T4 was `[reported]`, so it was read first, and it held for more calls than it
named. Then the first run of its tests **hung**, which is the finding from the other side: a
call with no deadline cannot be cancelled, because the adapter puts the connection down in a
`finally`, and `disconnect()` through a dead exit waits as well. So a ceiling around the task
alone would never have given the slot back. The harness now abandons an overstaying call on
a thread of its own, and says so.

**The fix (D104).**
- **A deadline per call, inside the adapter.** `TelethonAccountSession` never awaits its
  client directly: `_ask` (a request), `_answer` (any other call), `_each` (a paged read,
  each page bounded). The figure is `verify_timeout_s`; no new setting. A call that is not
  answered raises `CallTimedOut` — a `TelegramError` with a sentence (*"…did not answer the
  sign-out within 45s after the exit had connected — the exit may have stopped carrying the
  connection"*) and a `TimeoutError` for the callers that already catch one. A timeout the
  call raised by itself, and any answer from Telegram, pass through as they came.
- **Putting the connection down has ten seconds** (`CLOSE_DEADLINE_S`) and never raises.
- **What silence means to each call:** *who am I?* → unreachable; the service chat →
  unreadable, not empty; the picture and counts → whatever was gathered; a sign-out → raises;
  **a clear ends at the first silence and raises**. Each chat's delete is guarded on its own
  against a refusal — with a deadline on each, a dead exit would otherwise have cost a
  deadline *per chat*.
- **A ceiling per task kind** (`worker.CEILING_SECONDS`): every async kind is named, with its
  ceiling or with `None` and why. A handler past it is cancelled, its `finally` runs, and the
  task fails with words (`TaskRanTooLong`: *"stopped after 10 minutes without finishing…"*).
  Ten kinds that dial a stock account have one, ten minutes to an hour.

- **Afterwards.** The hourly triage gives a dead task one later try when what killed it was
  passing, and tells by the words. *did not answer* is one of them now, so a scan or a verify
  that died of silence gets its try (`task_triage.TRANSIENT_MARKERS`).

**Red first.** `tests/test_every_call_after_the_connect_has_a_time_limit.py`, 31 tests, on
the real adapter over a client that accepts everything and answers nothing. With `app/server`
stashed back to HEAD: **26 failed, 5 passed**. The five are what must not change: the wait
for a login code has always had its own limit, a call answered in time is untouched,
Telegram's own refusal arrives as itself, a refused step is still only that step, and the
table of calls is complete. One test fails for any public call added to the adapter without
a line in that table.

**Verification.** `ruff check` and `ruff format` clean; secret scan clean; the existing
sign-out tests on the same adapter green (a timeout the client raises itself is still a
`TimeoutError`); the full suite. No web change: a task's error is drawn where it always was.

**Not done.** The operator's own connected account's calls have no deadline, and its task
kinds no ceiling — named in `docs/TODO.md`, and why in **D104**. A synchronous handler (an
import, a backup, a sweep) cannot be stopped; none of them dials. **A real dead exit has not
been met with this build**, and this was not run in the app: the in-memory Telegram never
hangs, so there is nothing there to see.

## 2026-11-12 (cont. 8, a cloud session) — a task that takes the app down was started again at every start (review W2, task 11)

**The bug.** A task has three attempts. One whose handler takes the whole app down never
reaches the code that counts the third as the last, because the process is gone. The
2026-11-01 review closed that in `claim_one`: an expired lease on a spent task is dead. In the
same change it made startup (`recover_stale_leases`) give back *every* lease, as pending,
without reading `attempts`. After a start there was no leased row left for `claim_one`'s rule
to see, so the task was handed out again — 4 of 3, 5 of 3 — at every start, for ever. One fix
undid the other, and the test for the first built its row by hand and never went through a
start.

**Evidence.** `[reported]`, read first: true as written. Then 9 tests red against the
unchanged source.

**The fix (D105).**
- `recover_stale_leases` files a lease lost on the task's last attempt as **dead**, with a
  sentence, unacknowledged, so it is on the bell: *"The app stopped, without being asked to,
  during this task's last try (3 of 3). It was not started again, in case it is what stops
  the app. If it was a power cut or a forced close, try it again."*
- **A stop is told from a crash.** The finding's own second sentence — every stop ends the
  process within three seconds — is why that rule alone would have been wrong: three evenings
  of closing the app during an import would have been three attempts. A stop the app was
  *asked* for leaves a mark, `worker.stop-asked`, in the data folder; the next start reads it
  once, removes it, and gives each interrupted task its attempt back. The worker's loop writes
  it when it is told to stop, before the wait the window's fallback may cut short.
  `desktop/main.cjs` writes it before it ends the service, which on Windows hears nothing —
  and only if the service is still alive.
- The gate that counts the places allowed to write `dead` went from four to five, with the
  reason beside the number.

**Red first.** Nine new tests in `tests/test_a_lost_lease_is_not_another_attempt.py`; with
`app/server` and `desktop` stashed back to HEAD, **9 failed, 3 passed** (the three that were
there).

**Run, with real processes** (scratch data, simulated Telegram). A task leased on its third
try and no mark: the next start filed it dead, logged `task.dead_after_lost_lease`, and the
bell counted it under *Background work gave up* with the sentence on Settings → Lanes. A task
leased on its third try and the server stopped with Ctrl+C: the mark was in the data folder,
the next start removed it, gave the try back, and the task ran to *done*.

**Verification.** `ruff check` and `ruff format`; secret scan; `node --check desktop/main.cjs`;
the full suite. No web change.

**Not done.** The desktop wrapper was not run: Electron is not in this container
(`docs/TODO.md`, `[!]`). A power cut during a long task is still one of its three attempts.

## 2026-11-12 (cont. 9, a cloud session) — the installation's own snapshot answered 500 from the first backup on (review W3, task 12)

**The bug.** `GET /api/v1/state` is the one machine-readable snapshot of the installation,
the first thing a program would call. It read the newest backup's date as
`backups[0].taken_at`; the row's field is `at`. With no backup in the folder the line is
never reached, so the route answered 200 on a new installation and 500 from its first backup
on. No screen calls it and no test did.

**Evidence.** `AttributeError: 'BackupFileOut' object has no attribute 'taken_at'`, from a
test that puts a backup set in the folder and asks.

**The fix.** The field by its name. Two things found beside it, in the same four lines:
- `durability.backups` was `len()` of the folder's listing, which is *files*: one backup
  read as two, and as three since **D100** put the key file there. It counts sets now (one
  database copy each), and `backup_files` is the other number.
- The route's two dates (`newest_backup_at`, a live run's `started_at`) left as
  `.isoformat()` — `…21.221458+00:00` — where `/backups` sends the same file's date as
  `…21.221Z`. They use `iso_utc`, like every other route. A test compares the two strings.

**Red first.** `tests/test_the_state_snapshot_answers.py`, 4 tests; all 4 failed with
`app/server` stashed back to HEAD (the empty-installation one on the new `backup_files`).

**Verification.** ruff, secret scan, the full suite (913 passed, 2 skipped). No screen reads
this route (`api/callers.py`: *program*), so there is nothing to look at in the app.

## 2026-11-12 (cont. 10, a cloud session) — a locked app's window asked for the live stream every five seconds (review L1, task 13)

**The bug.** The live stream (`GET /api/v1/events`) was reopened five seconds after every
failure, for ever. When the failure is a refusal — the vault has locked — the screen's own
answer is to re-read the session every thirty seconds and draw the gate, which takes the
stream down with the signed-in screens. That timer does not run while the window is in the
background. On 2026-11-04 the app locked itself at 11:27 UTC and `run.logs` holds 301
`auth.locked` warnings on `/api/v1/events` for the next half hour, about a third of the file.

**Evidence, in the running app** (scratch data, simulated Telegram). A signed-in window, told
it is hidden; the vault locked from a second window. In the 32 seconds after the lock the
first window asked for the stream **six times** — at 6, 11, 16, 21, 26 and 31 s — and went on
drawing the signed-in screens over a locked app.

**The fix.** The connection's loop moved out of the hook into `app/web/src/api/liveStream.ts`
(`followStream`), where it can be tested without a browser:
- every failure is reported, and `useLiveEvents` answers by re-reading the session at once —
  in the background too. A locked app draws its gate, the shell goes, and the stream stops;
- the wait doubles, five seconds to a minute, and starts over once the stream is live — for
  the failure that is not a refusal, which the session cannot explain;
- a timer that fires after the stream was stopped opens nothing, and a second error from a
  connection already closed does not start a second wait.

**Red first.** `app/web/src/api/liveStream.test.mjs`, eight tests, red by construction (the
module did not exist) — and the measurement above, repeated on the new build: **no** request
after the lock, and the signed-in screens gone.

**Verification.** `npm test` 139; `tsc`; the style gate; `vite build`; the Python suite (which
reads the client's text). 

**A consequence, noticed:** when the server itself is down, the session read fails too and
the screen says *The app is not answering* a few seconds after the stream drops, where it
used to say so at the next thirty-second look. That is the screen the app has for it.

## 2026-11-12 (cont. 11, a cloud session) — a stopped run still sent the number it was preparing (review S4, task 14)

**The bug.** A run asks whether it has been stopped between accounts, and while it holds a
login code. Opening a number's own connection and signing its other devices out takes
seconds, and a stop pressed in that time was not seen until the number had been sent. The
emergency stop made it worse in appearance: it found that offer still at pre-flight, aborted
the row and put the account back to *sellable* — while the run carried on with it.

**Evidence.** `[reported]`, so a test pressed the button while the account was being dialled:
- the buyer was sent `+526862462272` after the stop;
- the run filed *"no marker matched"* over the emergency stop's own record;
- `selling.eligible` then skipped the number as **already offered** to that buyer (**B6**).
  A number the operator had stopped was spent with the buyer it was stopped in front of.
- Mini-app: `send-code` went out the same way; and a stop pressed while the code was being
  read was not seen before `sign_in`, because the check stood before the read.

**The fix.** The stop is asked just before the number goes: at `submit_account` in
`DialogueInterpreter.run`, and before `send-code` in `miniapp_selling.run_exchange`, which
also asks again with the code in hand. `_offer_stopped_before_contact` files the offer —
aborted, verdict `stopped`, account back in stock, the conversation kept — and leaves an
emergency stop's own words where it wrote them.

**Red first.** `tests/test_a_stopped_run_sends_nothing_more.py` (6) and three in
`tests/test_a_mini_app_sale_keeps_the_number_until_it_is_handed_over.py`; with `app/server`
stashed back to HEAD, **8 failed** (the ninth is the guard that the rig does send numbers).

**Two tests changed.** `test_sign_out_at_end_of_batch.py` simulated *a stop arrives during
the first account* with `_stop_requested` always answering yes — which only meant that
while nothing asked before sending. They press it once the first number has gone.

**Verification.** ruff; the full suite (922 passed, 2 skipped). No web change: the offer's
row is drawn as any stopped offer is.

## 2026-11-12 (cont. 12, a cloud session) — the test double could not fail the way Telegram does (review T7, task 14)

**The gap.** Every finding in the review's Telegram section is about a dial: through which
exit, into what answer, how many at once. `FakeGateway.account_session` never raised, ignored
the exit it was handed and counted no connection. The fixes for T1 to T4 each built a seam of
their own to say what the double could not.

**Done.** In `app/server/infra/telegram/fake.py`:
- every connection asked for is recorded with its exit (`opens`, `opened_through`), and the
  connections open on a number are counted (`open_now`, `most_open_at_once`);
- a second connection on a number that already has one is **refused** with the real one's
  *database is locked* (**B23**, **I6**). The whole suite passed with that on: no tested path
  opens two. A sale from offer to sign-out is asserted to open the number twice, in turn;
- `connect_error` fails the connect as scripted; `unanswered` names calls nobody answers,
  which raise `CallTimedOut` (or answer *unreachable* / *unreadable* / an empty picture, as
  the real adapter does for those calls).

**Red first.** `tests/test_the_in_memory_telegram_can_fail.py`, 9 tests, all 9 red with
`app/server` stashed back to HEAD. Full suite 931 passed, 2 skipped.

## 2026-11-12 (cont. 13, a cloud session) — a key revoked at the connect was blamed on the exit (review T6), and reconnects could not be counted (review T5)

**T6, the bug.** `AUTH_KEY_DUPLICATED` at the connect is raised by the adapter as the
gateway's `SessionEnded`. `possession.session_revoked`, which every caller asks, knew
Telethon's class names only. A run wrote *"could not connect through its exit"*, filed nothing
and put the number back to **sellable**; the sign-out of other devices, a clear, the
cloud-password reset and a chat scan raised it three times into a dead task.

**The fix.** `session_revoked` knows `SessionEnded`. The run now files the number dead and
queues the verification. The sign-out of other devices has its connect inside the guard; the
reset answers `revoked` and queues the verification; the chat scan asks `session_revoked`
first. Found on the way: the reset kept its lease for two minutes after any failed connect —
it gives it back now, and only when it is its own.

**Red first.** `tests/test_a_revoked_key_at_the_connect_is_not_a_bad_exit.py`, 11 tests;
6 failed with `app/server` stashed back to HEAD, 5 guards green (an exit that does not answer
is still a failure to try again; somebody else's lease is left alone).

**T5, read.** `[inferred]`: Telethon redials by itself through the same proxy session, and
the provider may answer from a new IP. The code is as described; the rest is a fact about the
live exits. No behaviour changed. What the finding asks for — *count reconnects* — was not
possible: Telethon announces one at INFO and its INFO is quieted. `infra/logging.ReconnectsOnly`
lets that one sentence through as `telegram.reconnecting`, counted
(`tests/test_a_reconnect_is_in_the_log.py`, 4 tests).

**Verification.** ruff; the full suite (946 passed, 2 skipped).

**Not done.** T5 itself (the live machine). A sale's sign-out still reads a key revoked at
its connect as a failed sign-out (`docs/TODO.md`).

## 2026-11-12 (cont. 14, a cloud session) — a verification set aside a number that was with a buyer (review I2, task 14)

**The bug.** A refusal must never touch an account with an offer on it
(`inventory.NEVER_REJECT`), and verification skipped the refusal for one — the note, the fate,
the trail. The line after that was not guarded, and wrote the verdict's own availability onto
the row: *quarantined*. In a hand sale that is the ordinary case: the buyer signs in with the
login code, which ends our session, and *Verify now* or *Scan again* then hears *dead*.

**Evidence.** A test opened a hand sale, had Telegram answer *dead*, and verified: the
account went to `quarantined`, and `manual_sales.record` then raised *"A quarantined account
cannot be recorded as sold."* — for a sale the buyer had paid for.

**The fix.** `verify_account` leaves the availability of an account in `NEVER_REJECT` where
the offer put it, whatever the outcome; liveness and `verify_result` are still written.
`manual_sales.cancel` queues a `verify_account` when a hand sale is closed with no sale and
the last result was *dead* or *banned*, so the verdict is applied by the door that files it.

**Red first.** `tests/test_a_dead_verdict_does_not_take_an_offered_number.py`, 9 tests; 4
failed with `app/server` as it was, 5 guards green (a number in stock is still set aside).
Full suite 955 passed, 2 skipped.

## 2026-11-12 (cont. 15, a cloud session) — an import run twice was two imports, and half its accounts were never proved (review I3, task 14)

**The bug.** Every attempt at an import opened a new run. When a task ran twice — a power
cut, or the vault locked under it — the pairs the first attempt had copied were *duplicates*
to the second. The first run never wrote its ending and read **running** for ever. And the
health scan, which is queued per run, covered the second run's accounts only: the ones the
first attempt had created sat *unverified* with nothing queued.

**Evidence.** A test cut the power at the third of five pairs and started again: two imports
for one delivery, `['running']` among their states, the accounts' `import_id` in `{1, 2}`,
and a proof queued for three of the five numbers.

**The fix.** One task, one run. `worker._run_this_task_was_writing` reads the run id out of
the task's own progress snapshot (written when the folder has been scanned, before the first
pair), and `Importer.run(resume_import_id=…)` opens that run again instead of a new one: its
error and ending are cleared, the answers it already holds are loaded, and a candidate with
an answer on record is counted from it and not read. A pair and its answer are written in one
transaction, so an answer on record is a pair that is in. `import.resumed` in the trail.

**Red first.** `tests/test_an_import_run_again_carries_on_with_its_own_run.py`, 7 tests; 6
failed with `app/server` as it was. The seventh is the guard: the same folder imported again
by a second task is still a second run, all duplicates (**B1**).

**Verification.** ruff; the full suite (962 passed, 2 skipped). *Retry* after *Stop
importing* now continues the stopped run — pinned by a test, and said in `docs/API.md`,
which described the old behaviour.

**Not done.** Runs already left *running* before this are not closed (`docs/TODO.md`).

## 2026-11-12 (cont. 16, a cloud session) — Stop importing removed the pairs it had not imported (review I4, task 14)

**The bug.** A delivery sent to the app is an archive it keeps until the operator accepts it,
and a tree of plaintext sessions it unpacks for the import. When the import was *over*, both
were removed — and *over* included stopped. *Stop importing* at pair 40 of 500 removed the
460 pairs nobody had imported, under a toast that said *"the folder is untouched"*. The same
for an import cancelled before it started (the whole delivery, nothing imported) and for one
that gave up after three attempts.

**Evidence.** A test stopped an import of a five-pair delivery at the third pair: two
accounts in, the archive gone, and accepting the card again answered *"has already been
accepted"*.

**The fix.** `incoming_deliveries.tidy_staged_source(path, finished=…)`. The tree goes in
every case. The archive goes only when the import finished; otherwise the delivery's manifest
goes back to `pending` with `stopped_at`, and its card on the Imports page says *"Its import
stopped before the end… Accept imports the rest — what is already in is skipped."* The three
callers pass what happened: the importer's ending (`not report.cancelled`), the cancel of a
task that never started, and the last failed attempt. `POST /imports/{id}/stop` answers
`source` — `folder`, `delivery` or `archive` — and the toast says where the rest is.

**Red first.** `tests/test_a_delivery_that_was_not_finished_is_kept.py`, 6 tests, 5 red with
`app/server` as it was; the guard is that a finished import still leaves neither tree nor
archive. One node test for the toast's three sentences.

**Two tests changed.** `test_a_delivery_cancelled_before_it_started_is_tidied_too` asserted
the archive gone (`tidied_at`); it asserts the delivery kept and pending. Two exact answers
of the stop route gained `source`.

**Verification.** ruff; the full suite (968 passed, 2 skipped); `npm test` 140, `tsc`, the
style gate, `vite build`. In the app on scratch data: the card with its new line and *Accept*.

**What this costs.** A delivery whose import was stopped and never accepted again stays in
`incoming/` as an archive of plaintext sessions, as any delivery nobody has accepted does.
*Dismiss* on its card removes it.

## 2026-11-12 (cont. 17, a cloud session) — importing a folder again brought its dead numbers back (review I5, task 14)

**The bug.** A number Telegram refused is set aside and kept, and a *fresh* pair for it — the
registrator has made the session again — takes it back through the workflow. Nothing asked
whether the pair was fresh. Importing a folder a second time is the documented way to work
(**B1**), and every dead number in it came with the same file Telegram had refused: copied
over itself, its verdict wiped, back to *unverified*, and queued to be dialled again.

**Evidence.** A test imported a folder, filed one number dead the way verification does, and
imported the folder again: `imported`, not `duplicate`.

**The fix.** `Importer._same_session` compares the auth key of the session in hand with the
one stored for the number (`domain.credential.read_credential`, read-only). The same key on a
number filed dead or banned is *already held*. **Not a hash of the file**, which the review
suggested: the stored copy is a SQLite database every dial writes to, so its bytes differ
from the delivery's after the first verification. A stored copy that cannot be read compares
as different.

**Red first.** `tests/test_the_same_dead_session_is_not_imported_twice.py`, 5 tests, 2 red
with `app/server` as it was; the guards say a session made again still comes back, a number
in stock is a duplicate as before, and an unreadable stored copy does not block the pair.

**Verification.** ruff; the full suite (973 passed, 2 skipped).

## 2026-11-12 (cont. 18, a cloud session) — a registrator's own sidecar, arriving late, was shelved and its password lost (review I6, task 14)

**The bug.** Half a pair is held in quarantine to wait for its other half. That was decided
before *do we already hold this number?* was asked, so half a pair for an account in stock
waited for a half that was already in the vault. For one case that loses something: a number
admitted on a **built** sidecar (the registrator wrote none) has no cloud password on
record, and when the registrator's own `.json` arrived later with the password, it was filed
`orphan_sidecar` and the account went on without it — in 2FA Waiting, behind a seven-day
reset, for a password that was sitting in quarantine.

**Evidence.** A test did exactly that: `orphan_sidecar`, and `twofa_password_enc` still
`NULL`.

**The fix.** `Importer._half_for_a_number_in_stock`, asked before the orphan is filed:
- the registrator's own sidecar for an account whose stored one carries the built mark is
  copied into the vault and written onto the row (`_complete_with_own_sidecar`): the
  password, the device fingerprint, its api credentials, its registration record. The item
  reads *completed a pair*; the account joins this run, so its scan asks Telegram again; a
  number in 2FA Waiting for that password goes back to *unverified*;
- any other half for a number in stock is *already held*;
- left alone: a number nobody holds; a dead or banned one (its fresh half still waits to be
  completed); a sold or offered one; the exit an account already has; names Telegram has
  already given.

**Red first.** `tests/test_half_a_pair_for_a_number_in_stock.py`, 9 tests, 7 red with
`app/server` as it was.

**Verification.** ruff; the full suite (982 passed, 2 skipped).

## 2026-11-12 (cont. 19, a cloud session) — a session that signs in as another number was sold under its file's name (review I7, task 14)

**The bug.** An account's number is the name of its file (**B1**). Nothing asked Telegram
whether that is the number the session signs in as — and *who am I?* says it on every
verification. The answer was dropped. A pair saved under another number's name is a live
session, so it verified *alive*, went *sellable*, and would be offered as the number in its
name. The buyer asks Telegram for that number's login code; the code goes to that number's
own devices; the session here never sees it.

**Evidence.** A test did exactly that with the in-memory Telegram answering as another
number: outcome `alive`, availability `sellable`, and `selling.eligible` took it.

**The fix.** In `verification.verify_account`, after an *alive* answer:
- the number Telegram reports is compared with the account's (`phones.same_number`);
- a different one sets the row aside with no fate — the session signs in, it is only not
  this number's — writes `verify_result = wrong_number`, both numbers in the note, and one
  `account.wrong_number` line in the trail. Asked again, nothing is added;
- a held row stays held, and a row with an offer stays with its offer (I2); what Telegram
  said is still written;
- no conversation scan is queued for it; the Health scan counts it as *another number's
  session*, and the stock table's health cell says *another number*.

**The comparison is lenient on purpose.** One number is written more than one way — Mexico's
mobile `1` after the `52`, Argentina's `9`, Brazil's ninth digit — and Telegram writes
whichever the account was made with. The stock here is Mexican. Two spellings are one number
when their closing eight digits agree; a number Telegram does not say is nothing to conclude
from. Calling one number two would set good stock aside, which costs more than this check
saves.

**Not done.** The import does not compare the sidecar's `phone` with the file name. No
"sell it anyway" for a row released by hand (`docs/TODO.md`).

**Red first.** `tests/test_a_session_that_is_another_numbers_is_not_stock.py`, 20 tests, 5
red with `app/server/services` as it was (the other 15 are the guards: the same number
however it is written, and the comparison itself).

**Verification.** ruff; secret scan; the full suite (1002 passed, 2 skipped); `npm test`
140; `tsc`; style gate; contrast; `vite build`. Not seen on a real mislabelled pair — none
is known to exist in the stock.

## 2026-11-12 (cont. 20, a cloud session) — two imports holding one number: the loser's clean-up removed the winner's files (review I8, task 14)

**The bug.** With the *Imports* lane set wider than one, two folders are taken delivery of at
once. A number in both was processed by both: each asked *do we already hold this?* before
the other had answered, and each copied its pair into the same vault folder. One of them
then stumbled, and its clean-up — *undo the copy* — was a `rmtree` of that folder. The
account the other import had just written was left with a row and no session, sidecar or
credential.

**Evidence.** A test arranged the meeting (the first import held between its copy and its
row until the second had copied): the vault folder was gone, and the second import's item
read *unexpected failure: No such file or directory … credential.enc.tmp*. That is a second
door to the same end — the two imports share the temp file's name — a step before the
`UNIQUE constraint failed` the review names.

**The fix.**
- `importing.one_import_at_a_time(number)`: a lock per number, held from the duplicate
  question to the commit. The second import waits and then finds the number *already held*.
  Different numbers are not held up by each other.
- `StoredPair.created`: the undo removes the folder only when its own copy made it.
- The *Imports* setting, the lane's description, `config.py` and `docs/env.md` no longer say
  a wider lane quarantines good accounts. The default stays one.

**Red first.** `tests/test_two_imports_of_one_number_do_not_undo_each_other.py`, 6 tests, 4
red with `app/server` as it was.

**Verification.** ruff; secret scan; the full suite (1008 passed, 2 skipped). The lock is in
this process only — where the lanes are.

## 2026-11-12 (cont. 21, a cloud session) — a five-day-old channel post replaced the bot's answer of an hour ago (review P3, task 14)

**The bug.** Every hour the price pass replays seven days of a buyer's channel, then asks the
buyer's bot. The replay did not carry each post's date, so every post was an observation
made *now*. The one rule that puts the bot's answer above a headline is a one-hour window —
the same hour that passes between two passes. So at the next pass the window had just closed
and an old post replaced the answer: the country went to a price the buyer had since changed,
with a history row and sometimes a *price cut* notice, until the bot's reply put it back
seconds later. When the bot was silent that pass, the old price stayed.

**Evidence.** A test: an answer 61 minutes old at 90c, a post five days old at 45c, one
channel read — 45c, source `channel`, and a history row for a move that never happened.

**The fix.** `price_sync._when_each_country_was_posted` gives, per country, the date of the
newest post that prices it. It travels beside the list as `said_at`, and `pricing._supersedes`
has a third rule: a headline does not replace a direct answer it is older than.

**What was not done, on purpose.** The review suggested stamping the price with the post's
date. `observed_at` is what routing measures freshness by (six hours), and a country only
the channel prices is fresh because it is read every pass (D26). Stamped with a four-day-old
post, every such country would leave the board. A test holds that.

**Red first.** `tests/test_an_old_channel_post_does_not_replace_the_bots_answer.py`, 9
tests, 3 red with `app/server` as it was; the other 6 are the rules that must not move.

**Verification.** ruff; secret scan; the full suite (1017 passed, 2 skipped). Not looked for
in the operator's own price history (`docs/TODO.md`).

## 2026-11-12 (cont. 22, a cloud session) — a country whose line could not be read was delisted (review P4, task 14)

**The bug.** A price command's answer is the buyer's whole list, so a country absent from it
is delisted. *Absent* was decided from the lines that parsed. A line the parser could not
read — a new word after the price, a range where a number was — left its country out, and
the country was delisted while its line was in the answer. The same pass raised *cannot read
this line* about it: two notices about one country, one of them false.

**Evidence.** A test: twelve countries on record, the same list back with Mexico's line
changed to `+52 | 🇲🇽 | Mexico | from 0.45$ to 0.50$` — Mexico delisted, with a *delisted*
alert.

**The fix.** `price_parsers.countries_named(line)`: the flags on a line, and every region
its calling codes belong to. In a whole list, `pricing._sweep_delisted` leaves those
countries as they are — not delisted, not relisted. Generous on purpose: `+7` keeps Russia
and Kazakhstan, `+1787` keeps all of `+1`; a quantity like `+300000` is not a code.

**Left as it was.** A country really absent is delisted in the same answer; a fragment
delists nothing; the short-list guard counts only what was read; the old price is not
touched and goes stale after six hours.

**Red first.** `tests/test_an_unreadable_line_is_not_a_withdrawal.py`, 17 tests, 3 red with
`pricing.py` as it was (8 of the rest are the new helper's own).

**Verification.** ruff; secret scan; the full suite (1034 passed, 2 skipped).

## 2026-11-12 (cont. 23, a cloud session) — one hand-over, two paid sales (review P5, task 14)

**The bug.** A hand sale filed under the wrong buyer is moved to the buyer whose own chat
proves it took the number (D77) — while the sale is open. Once *Mark paid* had been pressed
it was passed over, and nothing else was done about it: the right buyer's credit found no
sale under its own name and booked one. Two paid sales for one number; the money twice.

**Evidence.** A test: sold by hand under NewOne at $1.20, marked paid, then TG-LioN's credit
of $0.90 — two verified sales, $2.10.

**The fix.** `reconciliation._mistaken_hand_sale` takes a paid hand sale as a candidate
**when the message in hand is the credit** (`EventKind.SOLD`), and only then. All the other
rules still hold. They are also why it is safe: a paid sale that passes them was marked paid
by hand, because a buyer that had credited it would have mentioned the number. The figure
typed by hand is kept; the difference is one adjustment (B19); the audit says
`sale.buyer_corrected`.

**Also.** `consistency.check` reports *One number, paid for by two buyers* (two paid sales,
two buyers, within a day, one by hand) — for pairs written before the fix, and for a number
both buyers name, which is still nobody's to move by rule.

**Left as it was.** A receipt, a code request or a refusal does not move a paid sale. Two
buyers that both name the number: nothing moves.

**Red first.** `tests/test_a_paid_hand_sale_under_the_wrong_buyer_is_not_booked_twice.py`,
9 tests, 6 red with `app/server` as it was (two more were red on the rig and are guards).

**Verification.** ruff; secret scan; the full suite (1043 passed, 2 skipped).

## 2026-11-12 (cont. 24, a cloud session) — a full order hid an open one for the same country (review P6, task 14)

**The bug.** A mini-app buyer's order book can hold two orders for one country and the price
table holds one row, so one is picked — on price first. An order at $0.50 with nothing left
beat one at $0.40 wanting fifty; the country was written *Full* and routing stopped sending
stock to a buyer with an open order for it.

**The fix.** `price_sync._best_per_country` ranks an order that still wants something first,
then price, then how much is left. A country reads *Full* only when every order for it is.

**Red first.** `tests/test_an_open_order_beats_a_full_one.py`, 5 tests, 2 red.

**Verification.** ruff; secret scan; the full suite (1048 passed, 2 skipped).

## 2026-11-12 (cont. 25, a cloud session) — a login-code read waited for an import and then the backup (review W4, task 14)

**The bug.** When a backup falls due while anything but a run is going, the worker drains:
nothing new is admitted in any lane until what is running has finished, and then the backup
runs alone. A login-code read queued a minute into a twenty-minute import waited for the
import and the backup. A login code is good for minutes.

**Evidence.** A test: a due backup, an import in flight, a `read_login_code` pending —
`_fill` admitted nothing.

**The fix.** `worker.NOT_HELD_BY_A_DRAIN = {read_login_code, settle_offer}`. While the
lanes empty, those two are still claimed, inside their own lane's width; the backup starts
when they have finished too. `_exclusive_is_running`: once the backup has the machine,
nothing at all is admitted — it is copying the data folder.

**Left as it was.** Every other kind waits, including the rest of the interactive lane
(scrubs, sign-outs of other devices, password resets) and a run pressed during the drain.

**Red first.** `tests/test_a_login_code_does_not_wait_for_the_backup.py`, 7 tests, 3 red.

**Verification.** ruff; secret scan; the full suite (1055 passed, 2 skipped).

## 2026-11-12 (cont. 26, a cloud session) — the sixteenth connection waited thirty seconds and failed (review W7, tasks 14 and 15)

**The bug.** The database engine kept the library's default pool: five connections and ten
on demand. Every task in flight, its heartbeat, every request and every open tab's live
stream take one. The worker's threads are sized from the lanes (D74, up to 128); the pool
was not. The sixteenth to ask waits thirty seconds and raises a timeout that names none of
this.

**Evidence.** A test opened sessions one after another: *QueuePool limit of size 5 overflow
10 reached, connection timed out, timeout 30.00* at the sixteenth. Whether a real day gets
there was not measured — the review's own "to confirm" needs four runs and an import.

**The fix.** `infra/db.py`: `POOL_KEPT_OPEN = 5` (unchanged — each open connection has its
own page cache), `POOL_ON_DEMAND = 195`. `pool_status()` and a checkout listener keep the
most that were out at once; `GET /state` carries it as `work.db_pool`, and the log gets
`db.pool_most_in_use` at each new record from twelve up.

**Red first.** `tests/test_the_connection_pool_has_room_for_the_lanes.py`, 5 tests, 5 red.

**Verification.** ruff; secret scan; the full suite (1060 passed, 2 skipped).

## 2026-11-12 (cont. 27, a cloud session) — three things nobody could see (review W6, tasks 14 and 15)

**A task had no start and no finish.** A row carried when it was queued and when it was last
touched, and a running task's heartbeat touches it every few seconds. *How long did the
import take* had no answer. → `tasks.started_at`, `tasks.finished_at` (migration
`e6a2c9f17b34`). The claim writes the start. The end is written by a listener on
`Task.state`, whenever a row stops being `leased` — there are a dozen places a task moves
on, and a time one of them forgot would be a task that never ends. A try lost with the app
has no end. `GET /state` → `work.timing`: per kind, the last day.

**A job that failed every time looked fresh.** The Jobs panel's clock is when the job was
*queued*. → `jobs.last_outcome`: what the job's newest task did, when it last finished
well, and `failing` (gave up, and nobody has dismissed it). The panel says **failed** in red.

**`/health` said `"ok"` whatever was true.** → `ok` or `degraded`, with `problems`
(`work_report.health_problems`): the worker not taking work, under 500 MB on the data disk,
a job whose last run gave up. Still HTTP 200, because that is how `start.bat` and the
desktop app know the server is up. The strip at the foot of the window goes red and counts.

**Red first.** `tests/test_what_the_work_did_can_be_seen.py`, 21 tests, 15 red with the
server as it was (the other 6 are the new rules on their own); 2 node tests red.

**Verification.** ruff; secret scan; the full suite (1081 passed, 2 skipped); `npm test`
143; `tsc`; style gate (three native `title=` hovers of mine, two from T3 and one from I7,
are the app's Tooltip now); contrast; `vite build`. On the scratch server: the migration
applied to an existing database, and a job made to fail showed on the Jobs panel and on the
strip.

## 2026-11-12 (cont. 28, a cloud session) — every open tab read three tables whole, every two seconds (review W5, tasks 14 and 15)

**The bug.** Each open tab holds a live stream that asks the database what is new every two
seconds. Three of its questions read a whole table: the count of buyer messages "waiting to
be applied" (every incoming message without `reconciled_at` — and ordinary chat never gets
one), the count of all channel posts, and *which accounts changed* (`accounts.updated_at`
had no index). And nothing removed a finished task: 1,440 rows a day from the sixty-second
price pass alone.

**Evidence.** A test explained every statement of one poll: `SCAN buyer_messages`, `SCAN
buyer_channel_posts`, `SCAN accounts`.

**The fix.**
- Migration `f7b3d0a28c45`: `ix_accounts_updated_at`, and a partial index
  `ix_buyer_messages_to_apply` over messages that are classified and not yet applied.
- `live._record_mark` counts the classified ones; the post count is gone (a new or edited
  post already moves the mark); a month of sales is read as columns.
- `worker.prune_finished_tasks`, run by the daily clean-up: done, or dead and dismissed, and
  over fourteen days old — in pieces of 2,000, each its own transaction. Kept: work to run,
  a dead task nobody has looked at, the newest of each kind and the newest that worked.
- `GET /state` → `size`: rows per growing table, and the database's size.

**Not done, on purpose.** The audit trail, the buyers' messages and posts, account events
and the price history are not pruned: they are the record, and the keeping time is the
operator's decision (`docs/TODO.md`).

**Red first.** `tests/test_the_live_stream_does_not_read_whole_tables.py`, 6 tests, 3 red;
`tests/test_finished_tasks_are_pruned.py`, 9 tests (the function is new).

**Verification.** ruff; secret scan; the full suite (1096 passed, 2 skipped). On the
scratch database the migration applied and both queries use the new indexes.

## 2026-11-12 (cont. 30, a cloud session) — the API document described a refusal this API never sends (review §7 item 2, task 16)

**What was wrong.** `GET /api/openapi.json` is what a program reads first. Three things in
it could not be trusted:
- an operation's name was its function, its path and its verb glued together
  (`system_state_api_v1_state_get`), so it changed whenever a route moved;
- every 422 was described as FastAPI's own validation error — a shape `errors.install`
  replaces, so it is never sent — and no other failure was described at all;
- nothing said what a route needs: which permission, whether a key may call it, whether it
  answers only to this machine.

**The fix.** `app/server/api/openapi.py`. The name is the function's own
(`generate_unique_id_function`); the two `export_csv` functions became
`export_accounts_csv` and `export_sales_csv`. Each operation describes the `Problem`
document for 422 and as its `default`. `x-permissions`, `x-person-only` and `x-local-only`
are read from the route's own dependencies (`require_permission` now names its keys on the
function it returns), so the document cannot drift from the door. The reference page shows
them.

**Not done.** 56 operations answer an object with no named keys and 18 answer a file and
are called JSON. Counted, listed in the test, and held: the lists can only shrink.

**Found by doing it.** 36 routes that change something name no permission, so a key with no
scopes can call them — `docs/API.md` says it cannot. In `docs/TODO.md` as `[!]`; next task.

**Red first.** `tests/test_the_api_document_can_be_trusted.py`, 16 tests, 12 red.

**Verification.** ruff; secret scan; the full suite (1119 passed, 2 skipped).

## 2026-11-12 (cont. 31, a cloud session) — a "read-only" key could type into the phone plugged into this machine (D106, task 16)

**The bug.** D75 says a key with no scopes is read-only *because every route that changes
something names a permission*. Thirty-six do not. The ones that did not decide inside let in
anybody authenticated, and a key is: `POST /tglab/clipboard`, `/tglab/android/input-text`,
`/tglab/android/connect`, `/tglab/android/install-apk`, `/tglab/prepare/portable`,
`/tglab/launch/apk` and the rest of TG Lab, and `POST /imports/{id}/open-folder`. A friend's
delivery key (`imports.run`) could open a file-manager window on the operator's desktop —
an existing test did exactly that, as a convenience.

**Evidence.** With a key holding no scopes: 422 from four TG Lab routes and 404 from *open
folder* — the door open, and only a missing field or a missing row in the way.

**The fix.** One rule, in `require_operator`, where a key becomes a caller: a request that
changes something on a route whose dependencies name no permission is refused for a key,
whatever its scopes (`deps._a_key_changes_only_what_a_permission_names`). `asks_only` marks
the two `POST`s that only ask (the sell matrix, the marker test).
`require_any_permission("inventory.write", "imports.run")` names the choices on a task's
*Cancel* and *Retry*, so an importer's key still stops its own import. The API document
reads the same facts (`deps.what_a_route_asks`): `x-person-only` is now *a key is refused
here*, with `x-permissions-any` and `x-asks-only` beside it.

**Changed test.** `test_an_accepted_delivery_is_tidied_when_its_import_ends` asked *open
folder* with the friend's key. It asks the route's own function now, and asserts the key is
refused.

**Red first.** `tests/test_a_key_changes_only_what_a_permission_lets_it.py`, 16 tests, 11
red with `app/server` as it was.

**Verification.** ruff; secret scan; the full suite (1134 passed, 2 skipped).

## 2026-11-12 (cont. 32, a cloud session) — a request a program had to send twice was carried out twice (D107, task 16)

**What was missing.** A program that does not hear back from a change can only ask again,
and the second ask was a second change: two backups queued, two adjustments booked.
`docs/API.md` listed an `Idempotency-Key` header as *required* on two routes. Nothing read
it.

**Built.**
- `idempotency_keys` (migration `a8c4e1f39d52`) and `services/idempotency.py`.
- `require_operator` honours the header for every change behind a sign-in: it reserves the
  name, or raises the stored answer. Scoped to the caller.
- `db_session` writes *done* in the request's own transaction, and gives the name back when
  the request fails.
- `api/idempotent.py`, a wrapper around the app: hashes the body as it is read, keeps the
  answer once the request is over, and frees any name still only *started*.
- The API document lists the header on exactly the operations it works on; the daily
  clean-up forgets names a day old.

**What decided the shape.** FastAPI commits a `yield` dependency **after** the response is
sent (measured). So *done* cannot be the wrapper's word — a commit that failed afterwards
would leave a success on record. It is the transaction's.

**Red first.** `tests/test_a_request_sent_twice_is_done_once.py`, 16 tests; with the table
and the service present and nothing wired, 5 red.

**Verification.** ruff; secret scan; the full suite (1150 passed, 2 skipped). Through the
real server on the scratch data: one named `POST /backup` sent twice gave one task and the
same answer, the second with `Idempotency-Replayed: true`; the name on another request, 422.

## 2026-11-12 (cont. 33, a cloud session) — a live stream that dropped lost what happened meanwhile (review §7 item 4, task 16)

**What was missing.** A frame of `GET /events` carried no `id:` and a stream began at *now*.
A program that lost its connection for ten seconds reconnected to a stream that knew nothing
of them: a price change, a sale, a finished run, gone, with nothing to say so. A browser does
not mind — every screen also refetches on a timer. A program following prices has no timer.

**Built.** `live.token` writes the cursor's counters out as the frame's `id:`; `live.resume`
stands a cursor where a position says, with each price as it stood there (so a move reports
what it moved *from*). `GET /events` takes the position as `Last-Event-ID` or
`?last_event_id=`. Every frame of a look but the last carries the position from before the
look, so a caller cut off part-way gets the look again: at least once.

**Refused, and said.** A position that is not one, is over a day old, or is ahead of this
database starts at now; `hello.resumed` is false.

**Not replayed, and said.** `sale.updated` and `seller.updated` are found by comparing. The
hello of a resumed stream names them (`not_replayed`), and a test holds that sentence to the
behaviour.

**Red first.** `tests/test_the_live_stream_can_be_resumed.py`, 18 tests, 18 red.

**Verification.** ruff; secret scan; the full suite (1168 passed, 2 skipped). Through the
real server: a stream's position was held, an account was touched with nobody listening, and
a stream opened with that position said `resumed: true` and sent `account.updated` first.

## 2026-11-12 (cont. 34, a cloud session) — a program could give itself the yes a live run asks a person for (D108, task 16)

**The bug.** A live run needs the confirmation its preview issues, for exactly those
accounts. A key holding `sell.run` could call the preview, take the token and start the live
run with it — the app's most destructive action, with nobody having looked. A hand sale's
sign-out was the same. And a key could be given `vault.reveal` and read any stored password
back; with `sell.run` alone it could ask for a stock account's login code.

**Evidence.** With the routes as they were, a key's live start got as far as *that
confirmation is not readable* — the token check, past the door; `vault.reveal` was minted;
both reveal routes answered *no such account*, not *not allowed*.

**The fix.**
- `preview_run` and `manual_sale_preview` issue a token to a person only.
- `start_run` (live) and `manual_sale` (with sign-out) refuse a key with
  `approval.required`, before the token is read, so a person's token is not spent.
- `api_keys.NEVER_A_KEYS = {vault.reveal}`: refused at minting, not offered by
  `GET /api-keys/scopes`, stripped when a key's principal is built.
- `require_a_person` on `POST /accounts/{phone}/reveal/{field}` and `/login-code/reveal`.

**Changed tests.** Seven calls in four files handed the two run routes `_="operator"`. The
routes need to know who is calling now; they pass `a_person()` (`tests/people.py`).

**Red first.** `tests/test_a_confirmation_is_a_persons.py`, 11 tests, 11 red with the routes
as they were.

**Verification.** ruff; secret scan; the full suite (1179 passed, 2 skipped).

## 2026-11-12 (cont. 35, a cloud session) — a program can ask for a live run, and a person answers (D109, task 16)

**What was missing.** After D108 a key could not start a live run at all. Right, and no use
to a program that knows when to sell.

**Built.**
- `approvals` (migration `b9d5f2a40e63`), `services/approvals.py`, `api/routes/approvals.py`.
- A key with `sell.run` asks (`POST /approvals/live-run`). The ask records the numbers that
  can be offered now and their fingerprint; it starts nothing.
- The bell: *A program is waiting for your answer*, to Settings → API keys.
- **Asked by a program**, a panel above the keys: the request in one sentence, *Approve…*
  (the buyer's name is typed, as for a live run) and *Refuse* (with an optional reason).
- A person's yes queues the run through `services/run_queue.py` — the steps `start_run`
  walks, moved there so both are refused the same things — bound to the fingerprint of the
  ask. Stock that changed since fails the approval, with the sentence on the row.
- A key can neither approve nor refuse. An ask lapses after thirty minutes.

**Red first.** `tests/test_a_program_asks_and_a_person_answers.py`, 21 tests (the feature is
new: none could run before it); 7 node tests for the panel's words.

**Verification.** ruff; secret scan; the full suite (1198 passed, 2 skipped); `npm test`
150; `tsc`; style gate; contrast; `vite build`. On the scratch server: a key's direct live
start was refused with where to ask; its ask appeared on the bell and in the panel; the
approve dialog kept its button disabled until the buyer's name was typed; a refusal with a
reason came back to the key as `refused`, by whom, and why.

## 2026-11-12 (cont. 36, a cloud session) — an agent can read the app, through the same door as any program (D110, task 16)

**Built.** `app/mcp/` — `python -m app.mcp`, an MCP server over stdio, standard library
only. It holds an API key and calls the app's HTTP API on this machine, so every guard the
app has applies to it. Its tools are the API document's own read operations: an operation
is offered when the document says it changes nothing, a key may call it, and its answer has
a shape. Thirty first; all 96 with `TGSELL_MCP_TOOLS=all`. One tool is not a read and is off
unless `TGSELL_MCP_ALLOW_ASK=1`: *ask a person for a live run*.

**Found in it before it was committed**, by reading it as whoever it must be safe from, and
as a client that checks what it is given. Each has a test that was watched fail first.

| What the first version did | What it does now |
|---|---|
| **Sent the key through a proxy.** `urllib` uses `HTTP_PROXY`, and Windows' own proxy settings. The request for `127.0.0.1` went to the proxy, key and all — and never reached the app | Its own opener, with no proxy at all |
| **Followed a redirect, with the key.** `urllib` copies every header to wherever a redirect points | No redirect is followed; one is an error |
| Took `http://elsewhere@127.0.0.1` as an address | Refused: an address is an address |
| Answered `tools/list` with something shaped like a tool's answer when the app was down. A client checks that answer for a list, and would have reported a broken server | The protocol's own error, with the sentence in it. A tool that was *called* still answers as a tool: failed |
| **Ended the session on one bad message**: arguments by position, another program answering on the port, bytes that are not text, anything it did not expect | Each is one error to one request, and the next line is answered |
| Wrote a sentence for a person as `\u2014` on a console without the character; wrote JSON in whatever the console's code page allowed | UTF-8 on all three streams; the JSON itself plain ASCII |

**And one thing this is the first to make possible: a key in a file.** A client is given the
key in its settings. `scripts/scan_secrets.py` knew a GitHub token and an AWS key id and not
this app's own key: one pasted into `.mcp.json`, a note or a script went through. It is a
rule now, and `.mcp.json` is ignored by git. `tests/test_secret_scan.py` — the file the
scanner has exempted by name since before it existed — holds it.

**A test of mine that failed one run in twenty.** `test_the_key_is_in_nothing_it_says`
looked for the last `_`-separated piece of the key in what was said. The secret is
URL-safe base64 and has `_` of its own: in 4.6% of keys that piece was three characters or
fewer, and three characters are in any JSON. It failed once in the full suite. It looks for
the whole secret now.

**Tests.** `tests/test_the_mcp_server_only_reads.py`, 43; `tests/test_secret_scan.py`, 5.

**Verification.** ruff; secret scan; the full suite (1246 passed, 2 skipped). No web file
changed, so the web gates were not run again. Against the running scratch app, with a key
holding no scopes:
- as a real process under Python 3.11, 3.12 and 3.13, from another folder, with a dead
  proxy in the environment: thirty tools, `system_state` and `list_accounts` answered, a
  missing task and an unoffered tool refused in the app's and the server's own words, the
  key in neither stdout nor stderr;
- **with the official MCP client libraries** — Python SDK 2.3.0 (in its default mode, which
  looks for the newest revision first and falls back, and in its handshake mode) and
  TypeScript SDK 1.32.2: connected, listed, called, were given the errors; with the app
  not running, `tools/list` was the protocol's error and a called tool a failed answer.

**Not done.** Not opened inside a desktop application; nothing run on Windows; the
specification site could not be reached, so what is known of revisions `2025-11-25` and
`2026-07-28` is what the SDKs' own code says (`docs/TODO.md`, `docs/MCP.md`).

## 2026-11-12 (cont. 37, a cloud session) — the first start on a new PC printed a SyntaxWarning

**Found** by cloning `dev` from GitHub into an empty folder and starting it the way
`start.bat` does — the virtualenv, `requirements.txt`, the four `preflight` checks, `npm ci`,
the build, `serve`, then every call `start.bat` makes — on Linux with Python 3.12, since the
Windows parts cannot run here. All of it answered as `start.bat` expects. One line did not
belong: ``tools_setup.py:1: SyntaxWarning: invalid escape sequence '\`'``. A backslash before
a backtick in the module's docstring, ``tools\`` written with one backslash. It is printed
whenever the file is compiled afresh — on a new PC, the first start — and `start.bat` runs
that module on every start.

**Fixed:** the backslash doubled, as the same docstring already does it twice. The text it
reads is unchanged. It was the only one: every Python file of the project was compiled with
the warning made an error.

**Held by** `tests/test_no_source_file_warns_when_it_is_compiled.py`, which does exactly that.
Red first, at that line.

**It was known.** The session of 2026-11-11 found it in CI's containers and left it open in
`docs/TODO.md`, as low: it changes nothing the app does. Closed there now. What made it worth
the fix today is where it is printed — in the start window, on the first start, on the new PC
the operator is about to set up.

## 2026-11-18 — two refusals and three activity notes still called the sign-in server "Saba Center" (D116)

**Found** by reading the sign-in path end to end on a new PC, before its first real sign-in,
and holding every sentence a person can be shown against **D116**: the app is *Saba Center*,
so the gateway is *the sign-in server* — *"Saba Center cannot be reached"* is the very example
that decision gives of the app seeming to talk about itself. The error's title had been changed
(`CenterUnavailableError.title`). Its two sentences had not:

- *Saba Center cannot be reached, and this account has not signed in on this PC before.* — what
  a new PC with no network says at the first sign-in, under a window titled Saba Center;
- *Saba Center cannot be reached, and this PC last reached it for you more than 7 days ago.*

And three notes in the activity log said the same of the gateway: *the password Saba Center
accepted is the one kept here now*, *signed in through Saba Center for the first time on this
PC*, *signed out: Saba Center no longer allows this sign-in*.

**Evidence:** the assertions were written first and failed on all five, each printing the
sentence above (`_names_the_sign_in_server`, and the note check in the keep-alive test).

**Fixed:** the five say *the sign-in server* (`services/auth.py`, `services/center_keepalive.py`).
Nothing else changes: the codes, the statuses and what is counted are as they were. The
interface was read too and names only the app.

**Held by** `tests/test_signing_in_through_saba_center.py` (the two refusals, the two notes of
an account from before the gateway) and `tests/test_saba_center_keeps_a_sign_in_true.py` (the
sign-out note).

**Why it was missed:** the rename of 2026-11-13 went by the names a person reads on screens;
these five are only read when something is wrong, or afterwards in the log, and no test pinned
their wording.

## 2026-11-18 — the first sign-in on a new PC signed the person straight out again, and shut the vault

**Severity: high.** It is the first thing a new PC does, and it looks like the app refusing a
person the gateway has just accepted.

**Found** at the first real sign-in through the gateway, by the operator, on a new PC. The
sign-in was accepted, the recovery key was shown — and the next screen was the sign-in page.
Read afterwards, the three records disagreed:

- the app's log: `POST /api/v1/auth/login` `200`, then `GET /api/v1/auth/session` `200` on the
  same connection;
- the database: `user.created`, `vault.initialised`, `vault.copy_written`, `auth.login`, and a
  login event that says *success* and has **no sign-out**;
- the running process: no session at all, and the vault shut.

**Cause.** The framework sends a route's response and only then runs what follows the `yield`
of its dependencies — which is where the request's transaction is committed
(`fastapi/routing.py`, `request_response`; `api/deps.py`, `db_session`). So the browser held
its session cookie a moment before the person it belonged to was in the database. Its next
request asked who it was. `principal_for` looked the person up on a second connection, did not
see a row that was not committed yet, and `_principal_from_row` treated them as it treats a
deleted person: the session ended, and being the last one, the vault's key went with it. The
sign-out could not even be written down, because the login event it would have closed was not
visible either. Only somebody **made by the sign-in itself** is exposed: the first person on a
PC, and each new member's first sign-in there. A second try works, which is why it reads as a
glitch.

**Evidence:** the race written as a test, with no timing in it: the sign-in's transaction is
held open and the question is asked on a second connection
(`test_a_new_person_is_still_signed_in_when_the_next_request_beats_the_commit`). Red on the old
code — *the person just signed in was taken for a deleted one* — every run.

**Fixed:** `_complete_login` commits what the sign-in wrote **before** it makes the session's
token. A token exists only for a person the database already holds.

**Why it was missed:** the test client runs a request to its end before it returns, so in
every test the commit had already happened; and on the PC the app was written on, the disk is
fast enough that the commit won there too. `principal_for`'s own docstring names the hazard
for a read *inside* the sign-in's request. The read that lost was the *next* request.

**Not changed:** `_principal_from_row` still ends a session whose person is gone. That is right
for a person who is gone.

## 2026-11-18 — a verification that could not finish its connect redialled about three times a second, for forty-five seconds, twice (review T5, measured)

**Severity: high.** Not for what it filed — nothing was filed wrongly — but for what it did:
hundreds of connections a minute under one account's key, through the exit that account lives
on. That is the behaviour `lessons.md` §28 says costs sessions, and here it was the app's own.

**Found** in the log of the first real import on the operator's PC (2026-11-17, 21:18–21:48
UTC: 204 accounts, three imports), read afterwards. Nobody saw it happen. The verifications
ended *unreachable*, which is what they were.

**Evidence.**

- **1,169 `telegram.reconnecting` lines** in the twenty-eight minutes the app ran (381 in the
  first run, 788 in the second) — the count review T5 asked for, and could not have until
  `ReconnectsOnly` let that one sentence through (2026-11-12). Up to 247 in a minute.
- **They are not spread over the stock.** The first import — eleven accounts, none of them
  unreachable — logged **one**. The rest fall in the minutes when the four accounts filed
  *unreachable* were being dialled (three Eswatini numbers, one Cape Verde), and go on through
  minutes in which almost nothing else finished: 123 lines at 21:32 beside one verdict, 246
  at 21:45 beside one.
- **Telethon's own warnings beside them:** *"Server closed the connection: 0 bytes read on a
  total of 8 expected bytes"* 816 times; *"199 bytes read on a total of 1347703872 expected
  bytes"* 314 times; `[WinError 64]` 39 times. 1347703872 is not a length. It is the four
  letters `HTTP` read as one, less the eight bytes of header the transport had already taken:
  the exit was answering in HTTP inside what should have been the tunnel to Telegram.
- **The row said** *"the exit is fine (… answered in 172 ms) — Telegram did not finish the
  sign-in within 45s"*. True, and it hid the rest: in those forty-five seconds the exit had
  been dialled some hundred and thirty times.

**Cause.** `MTProtoSender._reconnect` (Telethon 1.45.0). When a connection drops, the sender
redials. Its `retries` and its `delay` are for a redial that *fails*. One that connects ends
the loop at once, the request that was waiting is queued again, and when the far end closes
again the same thing happens: no pause, and nothing counts. An exit that accepts a connection
and closes it is dialled as fast as the network answers. The only bound was the adapter's own
`wait_for(client.connect(), verify_timeout_s)`, and a verification makes two attempts. The
adapter passed no `auto_reconnect`, so the library's default — on — stood.

Review **T5** read exactly that on 2026-11-12 and left it, with a reason: *"switching the
reconnect off moves the redial from Telethon to the task's own retry, through the same exit,
which is the same question."* Counted, it is not the same question. The task's retry is one
dial. The library's was a hundred and thirty.

**Fixed, for the verification.** One parameter through the one door:
`verification.open_account(…, redial=False)` → `TelegramGateway.account_session(…,
redial=False)` → `auto_reconnect=False`. A drop ends the attempt at once, and the
verification's own second attempt is the only retry there is: two dials where there were some
two hundred and sixty. It is still *unreachable* and never *dead* — nothing about the account
was learned. And the row says what the far end did, in words: *"the connection through its
exit (host:port) was closed as soon as it opened, before Telegram answered"*, or *"its exit
(host:port) answered with a web page (HTTP 502 Bad Gateway) instead of carrying the connection
to Telegram — a provider does that when it has no address to give this account, often none in
its country"*. The status is the exit's own first line; nothing after it is repeated.

**Found on the way, and closed with it.** With its redial off, the library gives a connection
up without an error of its own when a second keep-alive goes unanswered — and *cancels* the
call that was still waiting. A `CancelledError` is not an `Exception`. It would have passed
every `except Exception` between the call and the worker, and the task would have kept its
lease and its account until the app was restarted: the review's own T4, by a new road.
`_within`, the one deadline every call on an open connection passes, now tells a call that
was cancelled under it from a task that is itself being cancelled, and raises the first as
what it is — a connection that ended.

**Red first.** `tests/test_a_verification_does_not_redial_by_itself.py`, 20 tests. 13 failed on
the old code. 7 held already: the guards, and the two that ask **the installed library** what
it does with a dropped connection when its redial is off (dials nothing more, and tells the
waiting call at once) and when it is on (dials). An upgrade that changes either fails there,
before it changes anything on the operator's stock.

**Not changed, on purpose.** Every other dial — a run, the login-code reader, the sign-out a
sale is owed, the sign-out of other devices, a clear, the cloud-password reset, a chat scan —
keeps the library's redial exactly as it was. They hold a connection while a buyer is
waiting, nothing about them was measured that night, and a sale is not where to learn what a
changed default costs (`docs/TODO.md`, T5). `test_only_the_verification_asks_for_it` holds the
line, the way the one door is held.

**Not fixed.** The four accounts are still unreachable, and will be until their exit carries a
connection. Which of the two answers each one met cannot be told from a log whose lines do
not name the account. One line
a drop is still written as `telegram.reconnecting` — the library says its sentence before it
looks at whether it may redial — so the line's words were changed to say no more than that.
And Telethon's warnings go into `data/logs/app.jsonl` as plain text, 1,183 lines of it that
night, so the file is not the JSON Lines its name says (`docs/TODO.md`).

## 2026-11-18 — every import's own screen was told its task did not exist (the answer left before the commit, at every route: D126)

**Severity: medium as it showed, high for what it is.** What the operator could meet was one
failed question at the start of an import, on a screen that asks again every 700 ms. What it is:
every route's answer left before what it described was in the database — the fault that
signed a person out two hours earlier the same evening, mended then for the sign-in alone.

**Found** in the same log as the entry above. `api.app_error`, `resource.not_found`, three
times, each at the start of an import:

| the question | asked at (UTC) | that task then |
|---|---|---|
| `GET /api/v1/tasks/245` → *No task with id 245.* | 21:23:51.252 | `task.done` at 21:23:52.883 |
| `GET /api/v1/tasks/268` → *No task with id 268.* | 21:29:11 | its import finished at 21:29:22 |
| `GET /api/v1/tasks/383` → *No task with id 383.* | 21:40:25 | its import finished at 21:40:41 |

Three imports, three of three.

**Cause.** The one the second 2026-11-18 entry describes, at the door it was not mended at.
`deps.db_session` was a dependency with `yield`, its commit after the `yield`, and FastAPI
runs what follows a `yield` after it has sent the response. `POST` queued the import and
answered with the task's id; `useImportRun` asks for a task the moment it has an id; the
commit had not happened. The sign-in's fix was a commit inside `_complete_login`. Nothing
made the same true of the twenty-four places where a route queues a task, of the two other
screens that ask at once (`SellSelection`, `useLoginCode` — the second is a buyer waiting on
a code), or of any route whose answer names something.

**Evidence, as tests** (`tests/test_an_answer_leaves_after_its_transaction_is_committed.py`,
no sleeps: the app is called as a server calls it, and the question is asked from inside the
first request's own answer):

- handed a task's id, the next request asks for it → `404 resource.not_found`, the sentence
  in the log;
- at the first byte of the answer, a second connection counts the rows it can read → `0`;
- a commit made to fail → the caller had been told `200`; and through the whole app, on a
  route of its own, `202`;
- every route asked what it leaves to be finished after its answer → **205 of them**.

Five red on the old code. Two guards green on both: a route that fails leaves nothing
behind, and a route and its own dependency are handed one session, not two.

**Fixed, at the one door** (**D126**). `db_session` is now a plain dependency that takes the
generator — `request_transaction` — with `scope="function"`: the framework finishes it when
the route's function has returned and the answer is built, and sends the answer afterwards
(`fastapi/routing.py`: the function's stack closes before `await response(...)`). No route
changed; all 205 have the new order and so does the next one. A commit that fails is now the
request's answer (`500 internal.error`) rather than a success followed by nothing.

**Checked before it was changed.** Nothing else in the app has a `yield` dependency, and
nothing overrides this one. The framework keys a dependency by its scope as well as its
function, so a session asked for in two ways could have been two sessions: it is asked for in
one way, by everybody. The four routes that return a `StreamingResponse` build their whole
answer first — the three CSV exports — or take no session at all (the live stream).
`api/idempotent.py` keeps a named request's answer after the app has finished with it, which
is after the commit in either order; *done* is still the transaction's own word (**D107**).

**Why it was missed, again.** The reason the sign-in's was: a test client runs a request to
its end before it returns, so the commit always won; and a fast disk wins the race outside a
test. And one more, which is this entry's own: the first fix was sized to the report. *A
sign-in signs you out* was fixed; *an answer leaves before its commit* was written down as a
lesson and left true everywhere else.

**Not changed.** `_complete_login` still commits before it makes a session. With the door
mended it is no longer what keeps that sign-in safe, and it stays: a token must not exist for
a person the database does not hold, whatever order a framework sends things in.

## 2026-11-18 — the second person on the server was asked for a vault key nobody had given them, and nothing said who could open the vault

**Severity: medium.** Nobody was let in who should not have been, and nothing was lost. A
person who should have been let in could not find out how, typed five wrong keys, and was
one more wrong guess from waiting out a lockout for it.

**What happened** (the server copy, 2026-11-17, read from its own tables; counts only). At
21:42 UTC the first person signed in: the vault was made, they became the owner and were
shown the recovery key once. Their copy of the vault's key was the only one. Their session
ended, and the vault shut with the last session (`auth._drop_token`), as it does on a PC. At
22:09 a second person signed in. The sign-in server accepted them — password, code, the
project switch — and this installation made their row. The vault was shut and they held no
copy, so the answer was the vault step (`vault_required`). The step asked for *Recovery key
or previous password*. They had neither: `bad_passphrase`, five times, in five minutes.

**The fault** is what the screen did not say. Three things open a shut vault: the recovery
key, the person's own copy, **or anybody else's sign-in** — after which the next sign-in
finds it open and is given a copy on the way in (`auth._open_for`). The third is the one a
second person can use, and the step named only the first two. The app knew who held a copy
(`settings[vault.key].people`) and kept it to itself.

**The fix.** A sign-in stopped at the vault step is told who can open the vault
(`auth.who_can_open_the_vault`, `vault_openers` in the session answer): the names of the
active people, other than themself, who hold a copy made under the password they have now
(`vault_keys.opens_with_their_password` — the same test a sign-in makes before it tries a
copy). The step then says it in two sentences (`gateFace.vaultHelp`): *Pat can open the
vault. Ask them to sign in here first, then sign in again.* and *Otherwise it takes the
vault's recovery key: the one shown once, when the vault was made.* With nobody to ask it
says that only the recovery key opens it.

**Who is told, and what** (`docs/SECURITY.md` §3). Only the holder of the waiting sign-in:
an id made a moment ago for somebody the sign-in server has just accepted. A browser without
one is told nothing, which on a server is every stranger at the public address (**D125**
unchanged). A name, never an address: the full name, or the part of the address before the
`@` for a person the sign-in server has no name for.

**Red first.** `tests/test_the_vault_step_says_who_can_open_it.py`, 8 tests, all 8 failing
before the change: the evening itself in order; no address in either answer; the person
themself not named; nobody named whose sign-in would open nothing (switched off, deleted, a
copy behind their password); nobody but the waiting sign-in told, a made-up id included;
nothing told when there is no step; nothing left once the step is abandoned; and on a server,
the waiting sign-in told and a stranger not. `gateFace.test.mjs`: three tests of the words.

**Not changed.** When the vault shuts. It still shuts with the last session, on a server as
on a PC; whether a server should keep it open is a decision with a second edge — the
scheduled work would then run with nobody signed in — and it is the operator's (`todo.md`,
V11). The lead of the step still says *once on this PC* on a server (V2b).

## 2026-11-18 — the gate's words for a hand-off's reason could be a function, for `?signin=toString`

**Severity: low; never shipped.** Found while finishing one sign-in for both sites (**D128**),
in the half-built worktree, before any of it was committed.

**The fault.** `gateFace.signinNotice` turns `/?signin=<reason>` into words and was written to
show nothing from the address bar as it came: an unknown reason gets the plain sentence. It
looked the reason up with `reason in {...}` and `refused[reason] ?? …`, and both find what
every object has: `?signin=toString` and `?signin=constructor` gave back a *function* as the
text, `?signin=__proto__` an object. Nothing a stranger types reached the screen as words, but
a value that is not a string was handed to React as a callout's child.

**The fix.** Own keys only (`Object.hasOwn`), for both lists. **Red first:** a node test of the
four names every object has, and the output before the change, `typeof … === "function"`.
## 2026-11-18 — closing the app during a run started the run again, by itself, at the next start (D150)

**Severity: high.** A live sale, with nobody there to watch it.

**Found** by an audit of how a run is run on the server side, read against the code; not
seen on a machine. `recover_stale_leases` gives every leased task its attempt back when the
last stop was asked for (**D105**: being closed is not an attempt) — `attempts 1 → 0`, and
`0 < max_attempts` puts it back on the queue. A `sell_run` has one attempt
(`run_queue.put_on_the_queue`), so the attempt given back was its only one, and the next
start ran it with the payload it was queued with:

- **a live run** closed during its first number, before the number went out, met a set that
  had not changed — recovery aborts that offer and gives the number back — so the fingerprint
  the person confirmed still matched, and the run sold by itself;
- **a dry run** carries no fingerprint and always ran again;
- a run started with *offer again* (`retry_tried`) skips **B6** in `eligible()`, so it would
  re-offer what it had offered before the close.

**Red first.** Four tests in `tests/test_a_lost_lease_is_not_another_attempt.py`, all four
red on the old code — `assert <TaskState.PENDING: 'pending'> is <TaskState.DEAD: 'dead'>`,
*"the run was queued to start again by itself"* (live and dry), the crash's sentence without
*Start it again from Inventory*, and an import beside the run.

**The fix (D150).** Work that is tried once — `worker.TRIED_ONCE`, `sell_run`, and any task
with one attempt — is not given its attempt back. A start that finds it on a lease files it
dead, mark or no mark, unacknowledged so the bell shows it: *"The app closed during this
run; it is not started again. Start it again from Inventory if you still want it."* Every
other task keeps D105: an import closed half-way still carries on. Still one place that
writes `dead` at a start, so the count in `test_the_bell_sends_you_where_it_can_be_fixed`
stands.

**Not changed.** What a start does with the run's row and its offers: `settlement.recover`
aborts an offer whose number had not gone out and holds one whose number had, and
`recover_abandoned_runs` closes the row. Nothing is ever re-sent.

## 2026-11-18 — an emergency-stopped run whose process died held its connected account for ever

**Severity: medium.** Nothing was sold or lost. One connected account could not sell again
until somebody edited the database.

**Found** by the same audit, read against the code. An emergency stop marks the run
`stopped` at once (`request_stop`) and leaves `ended_at` to the run's own closing block, so
that the account stays held while the thread finishes the number in the door —
`sellers_running` and `runs_in_flight` read *no ending yet* as *still holding*. A process
that died in that window (the window closed, a power cut) left the row `stopped` with no
ending, and the start-up's `recover_abandoned_runs` selected only `LIVE_RUN_STATES` —
`queued`, `running`, `paused`, `stopping` — so nothing ever wrote it. From then on the
account read *already selling — run #N*: `run_offers` refused it (`run.seller_busy`),
*whichever is free* passed it over, the balancer counted it busy, and `POST /sell/recovery`
refused while the run was "in flight".

**Red first.** `tests/test_a_stopping_run_still_holds_its_account.py` — `assert None is not
None`, *"the row still says a process is selling through it"*, on the old code.

**The fix.** `recover_abandoned_runs` also closes a `stopped` row with no `ended_at`: its
counters from its offers, `ended_at` the last thing the run did, and its own reason kept —
`emergency_stopped` is what the operator did, and the console names the ending by it. Every
other run a dead process left is closed as before (`interrupted`).

**Not changed.** `LIVE_RUN_STATES`. A stopped run is not live for the board or the badge;
what needed an ending was its hold on the account.

## 2026-11-18 — with two connected accounts, a second run waited for the first: the balancer counted each run twice (D151)

**Severity: medium.** Nothing went wrong; a batch that could have run beside another ran
after it, against WORKFLOWS §4's *one per connected Telegram account*.

**Found** by the same audit. `balancer.admit` capped `sell_run` at the accounts that are free,
and `_free_sellers` already leaves out the accounts mid-run (`sellers_running`). The fill then
compared that cap with the runs in flight (`Admission.room_for`) — the same runs, counted a
second time. Two accounts, one run going: *free* 1, in flight 1, no room.

**And under it, a race.** Counted once, two runs can be claimed in one pass, and each
`run_offers` chose *whichever is free* by itself, before either had written its row: both
chose the same account. The second waited on the account's lock and failed, its confirmation
spent at the click. That was already possible with two runs queued and nothing going.

**Red first.** `tests/test_two_connected_accounts_sell_two_runs_at_once.py` — `assert [] ==
[(2, 'sell_run')]`, *"the second run waited for the first, with a connected account free"*;
two runs claimed in one pass gave `[None, None]`, *"both runs would pick the same account"*;
a run naming a busy account with another run beside it, `[] == [(3, …)]`.

**The fix (D151).** The cap is the free accounts plus the runs already going. The fill gives
each run it claims its account, on the run's own task (`seller_phone`, the first free one in
`sellers_for`'s order), and counts it as taken for the next claim; a run whose operator named
an account that is taken stays queued until it is free. With no account able to sell, a run
is still let through to be refused by name. `GET /lanes` reports the cap the fill uses.

## 2026-11-18 — a mini-app buyer that refused a login code was sent the same code again

**Severity: medium.** A number the buyer could have taken ended *refused*, with the fresh code
unread in the account's chat — and the offer counts as made (**B6**), so the number is not
offered to that buyer again without *Offer again*.

**Found** by the same audit. NewOne Receiver answers a code it cannot use with
`phone_code_invalid` or `phone_code_expired`; `run_exchange` asks for a fresh one
(`resend-code`) and reads the account's chat again. `_read_login_code` takes the newest code
in the chat that is up to `login_code_recent_seconds` old — five minutes — and until the
fresh code lands, the newest is the one just refused. So it was read again, sent again and
refused again, up to `code_attempts` times, and the offer ended *the buyer refused 2 login
code(s)*.

**Red first.** `tests/test_a_refused_login_code_is_not_sent_again.py`, against the in-memory
buyer app and a stand-in chat that answers by the age it is asked for — `assert ['11111',
'11111'] == ['11111', '22222']`, *"the refused code was sent again"*. Two more: a code that
reached the chat before the fresh one was asked for, which the refused list alone would also
have sent (`['11111', '33333']`); and with no fresh code at all, the refused one sent twice.

**The fix.** `run_exchange` keeps every code the buyer refused and the moment a fresh one was
asked for, marked before the call. `_read_login_code` never takes a refused code — the
transcript says so once, without the digits — and after the ask reads the chat only as far
back as the ask, with the allowance a run already makes for Telegram's clock and ours
(`selling.SERVICE_CHAT_CLOCK_SLACK_S`). The first read, before any refusal, is unchanged.

**Not changed.** How the buyer's answers are read, the number of attempts, the waits.

## 2026-11-18 — one database error in one account's offer, or in the read-back after it, failed the whole run

**Severity: high.** With *sign out at the end of the batch*, every account the buyer had
already received stayed held and signed in — the buyers that pay only once our session is
gone waited for nothing — and every number after the error went unoffered.

**Found** by the same audit. WORKFLOWS §4.3: *an exception inside one account is that
account's failure, on its offer row … nothing escapes.* True of the conversation, whose own
exceptions `_offer_one` files on the offer. Not true of two steps around it:

- the **read-back** after each account (`refusals.read_back`): the history read was guarded,
  and the record pass behind it — under a docstring that says *a run must never fail because
  a read-back did* — was not;
- the offer's **database steps**: the pre-flight and the row, the filing of the verdict, and
  the filing helpers' own writes.

An error in either left the loop: the run failed, and `run_offers`' clean-up wrote *sign it
out by hand* on every account held for the end of the batch.

**Red first.** `tests/test_one_account_failing_does_not_fail_the_run.py`, four tests, all red
on the old code: the record pass raising in a two-number sign-out-at-end run — `assert [A]
== [A, C]`, *"the second number was never offered"*; the offer's row that could not be
written, and the verdict that could not be filed — `[] == [A, C]`; and two in a row.

**The fix.**
- The record pass is guarded as the history read is. What it did not apply then, the next
  read-back, the end of the run or the six-hourly pass applies from the chat.
- An exception out of `_offer_one` is filed by `_offer_raised`, through
  `_offer_failed_mid_dialogue`, from what the run wrote as it went: no row — the failing
  transaction took it, nothing was sent, the number is where it was; a row not yet filed —
  held for a person if the number is in what we sent, aborted and back to stock if not; a row
  already filed is left as it says. It never raises. The run goes on.

**Not changed.** Two errors in a row still stop a run (**D82**) — now with the batch's
sign-out done. A failure in the door, after the offer — a sale that cannot be written — still
stops the run, as `test_a_write_that_fails_never_falls_through_to_a_sign_out` pins. When a
sale is settled, what is signed out, the prices.
## 2026-11-18 — the wait for the buyer's receipt was one five-second look, and the code request was read twice

**Severity: high.** Real money and real stock: a buyer that took more than five seconds to
say it had the account was not heard, the account was not signed out, and the buyer — which
pays only once our session is gone (**D29**) — did not pay. The number was then held for a
person (**D98**), `handover.unconfirmed`, with the receipt sitting in the buyer's chat.

**Found** by reading the conversation and the money end to end (the audit of 2026-11-18,
finding 1). TG-LioN's script gives the receipt 180 s and TG GET's 120 s (`services/buyers.py`,
`await kind=received`).

**Cause.** The two waits that listen past a bot's small talk, `await kind=code_requested` and
`await kind=received`, shared one exit: `buyer_acknowledged`. The code request sets it — it has
to, the login code is read on its strength — so when the wait for the receipt began, its own
exit was already true, and it ended after its first `_EDIT_POLL_SECONDS` slice, receipt or
not. Two more faults rode on it. What the real `await_reply` hands back when a slice runs out
is the chat as it stands, and the words already read were remembered per wait, not per offer:
the code-request bubble was read a second time, written on the transcript again, and moved the
live stage back from *code sent* to *the buyer asked for the code*. And a slice that heard
only old lines back was not charged, because only an *empty* answer was — so on a live run the
clock alone ended such a wait. The receipt then had only `await_final`, 45–60 s, which ends on
the first message of any kind.

**Why it was missed.** The in-memory seller drains its whole script at once and has no clock,
so every receipt in the suite arrived inside the first slice.

**Evidence, as tests** (`tests/test_a_wait_for_the_receipt_waits_for_the_receipt.py`, written
by the engineer before and finished here). The seller in them keeps time the way Telegram
does: a line scripted to come late is not in hand before then, and a listen that hears nothing
new answers with what the chat already holds. Seven red on the old code, each on its
assertion: a receipt twelve seconds late is waited for (`handover_ack` was `False`); the code
request is on the transcript once (it was there three times); the stage does not go back after
*code sent*; a thirty-second wait with nothing in it lasts thirty seconds (it lasted five); a
refusal twelve seconds late ends the wait — TG-LioN's *Freeze … No Add* and TG GET's *Error,
the entered code is incorrect*, which only its marker reads (both read `unknown`); and someone
else's receipt does not end the wait for this one's. Two guards green on both: a receipt at
once is taken at once, and a code that never came is still one look (§241).

**Fixed** (`services/selling.py`, `DialogueInterpreter`). A patient wait ends on the answer its
own kind names — the buyer acknowledging the number for `code_requested`, a receipt naming
**this** number for `received` — or on the buyer's own refusal (a parsed refusal, or any verdict
its markers read about this number), or on its timeout. The interpreter carries the buyer's
markers for that. The words already read are kept for the whole offer, so a line is written
once and moves the stage once; *code sent* is not followed by *the buyer asked for the code*;
and a slice with nothing new in it is charged as spent. A wait for the receipt after a code
that was due and never went still takes one look, and so does one whose receipt is already in
hand. BOT - STAR, which has no code step, still ends that wait on a request for a code its
script never sends, as it did.

**Not changed.** `await_final` still ends on the first message: it is the window for the
buyer's verdict, not for the receipt. No price, no message sent, no sign-out rule changed:
what the run sends and when it signs out are as they were, only heard later.

## 2026-11-18 — a sign-out the buyer was owed was refused because its last line was about another number

**Severity: high.** The buyer acknowledged this number and is holding it; our session stayed
live, which is the one state TG-LioN, TG GET and BOT - STAR will not pay under (**D29**). The
offer waited for a person, *settlement refused*, and the same refusal met the person who
pressed *Settle*.

**Found** by the audit of 2026-11-18 (finding 2), reading the door against the transcript.

**Cause.** Before it opens, the door re-reads the stored reply and refuses when it names a
different number (`settlement._refuse_on_a_reply_about_someone_else`, **D31**). The stored
reply is only the last line the buyer said (`selling.py` keeps the last fresh line as the
reply and stores it on the transcript). Both chat buyers post one line per account,
unprompted, and they do it after our receipt as readily as before it — so a receipt for B
followed by a credit for A left A's line on file, and the door refused B's sign-out on it. The
sale, when there was one, carried A's line as what the buyer said about B.

**Evidence, as tests** (`tests/test_run_offers_end_to_end.py`): B's receipt and then A's credit
— the run's door refused (`settlement.reply_is_about_another_account` where `None` was
asserted); the same offer through the task behind *Settle* — refused again (`signed_out`
`False`). Both red on the old code, on their assertions. A guard green on both: with B's
receipt taken off the transcript, a line about A still refuses.

**Fixed** (`services/settlement.py`). The re-read refuses only when the offer's own transcript
holds no receipt naming this number (`selling._handover_acknowledged`, the reading the run
makes before it says a sign-out is owed). With one, the door stands on it; the sale's *Buyer
said* is that receipt, not the other number's line. **D31** amended.

**Not changed.** A line about another number still changes no verdict; nothing that was not
owed is signed out — the door still asks for a receipt naming this number, a price and a
window.

## 2026-11-18 — a maintenance line after the number or the code was filed as "nothing was sent", and the number put back on sale

**Severity: high.** A number whose login code had gone to the buyer — who could be signed in
with it — went straight back to `sellable`, where the next run hands it to somebody else: the
double sale **D98** exists to prevent. The offer was also taken out of **B6**'s count, and
its row said *the number was not sent*.

**Found** by the audit of 2026-11-18 (finding 3), reading `EventKind.UNAVAILABLE` from the
parser to the filing.

**Cause.** **D70** reads the buyer's maintenance line before the number goes out and stops
the run there, filing the offer as a pre-flight stop (`_offer_failed_before_contact`:
aborted, back in stock). The interpreter set the same flag wherever the line landed — after
`submit_account`, after `read_otp` — and `_offer_one` filed every such offer the same way,
without asking whether the number or the code had gone (`interpreter.otp_submitted` was not
read). The transcript line said *the number was not sent* in both cases.

**Evidence, as tests** (`tests/test_a_handed_over_number_is_never_put_back_on_sale.py`): the
line after the code — the account was `sellable` where `held` was asserted; the line after
the number, before the code — the offer was `aborted`. Both red on the old code, on their
assertions. A guard green on both: the line in answer to the opener still sends nothing,
aborts the offer and stops the run.

**Fixed** (`services/selling.py`). Only a line before the number is filed as a pre-flight
stop. After it, the offer goes through the ordinary filing as the buyer answered it: **B6**
counts it; with the code gone the number is held for a person, `handover.unconfirmed`
(**D98**); without, it stays for sale and its row says the buyer went down after the number.
The run still stops on it (`buyer_unavailable`), and the transcript says which it was. **D70**
amended.

**Not changed.** The maintenance pattern, what a run sends, and the stop itself.

## 2026-11-18 — a line that was not this number's answer decided it: an old bubble's edit, and a late line naming nobody

**Severity: high.** A number whose login code went to the buyer, and whose receipt the buyer
sent, could be put back on sale — or filed to the Duplicate tab or the 2FA bucket, one
*Release* away from a second buyer — on a line that was not about it.

**Found** by the audit of 2026-11-18 (finding 4), reading where a line comes from and what the
filing does with the last one.

**Cause, in two halves.**

- *Where the line comes from.* The real `await_reply` listens for new messages and for
  **edits** from the bot, because TG GET answers by editing its *Processing* placeholder. The
  listener had no bound: every edit of every bubble was this wait's answer. The bot edits old
  bubbles — the receipt of the number before this one becomes its spam refusal a minute later
  (**D62**). The history fallback beside it has always kept `m.id >= after_id`; the listener
  did not.
- *What the filing does with it.* The verdict is read from the last line. **D98**'s hold
  leaves alone a verdict that is *the buyer's own refusal* (`rejected`, `duplicate`,
  `country_full`, `needs_2fa`, `failed`). After the code and a receipt naming this number, a
  later line naming no number at all — *Number already exists*, *This country is full*, a
  password prompt — counted as that refusal: the number went to `sellable`, Duplicate or 2FA.

**Evidence, as tests.** `tests/test_the_listener_hears_only_this_waits_bubbles.py` drives the
real `TelethonSellerSession.await_reply` with only Telethon's client replaced: an edit of a
bubble older than the number, then the code request — the wait answered `[90, 101]` where
`[101]` was asserted. `tests/test_a_handed_over_number_is_never_put_back_on_sale.py`: TG-LioN's
receipt for this number and then *Number already exists*, *This country is full*, *Send
Password* — the account was `quarantined`, `sellable`, `locked_2fa` where `held` was asserted.
Four red on the old code, on their assertions. Guards green on both: an edit of this offer's
own bubble is heard; a refusal that names this number after its receipt is still filed as the
buyer said.

**Fixed.** The listener drops an edit of a bubble older than the message the wait answers
(`infra/telegram/telethon_gateway.py`); this offer's own bubbles are newer and heard as before.
And the filing (`services/selling.py`): when the code went and a receipt names this number, a
`BUYER_DID_NOT_TAKE_IT` verdict read off a line that names no number holds the number for a
person (`handover.unconfirmed`, its sentence naming the receipt and the line) and files it
nowhere else. **D98** amended.

**Not changed.** Nothing is signed out on such a line: the door still refuses on those
verdicts. A line naming another number still says nothing about this one (**D31**).

## 2026-11-18 — BOT - STAR's price is on a button the transcript did not keep, and the confirm press took another number's button

**Severity: high.** Every automated sale to BOT - STAR stopped at the door: the receipt read
back with no price, so the sign-out it owes was skipped (*Buyer accepted but payment amount is
missing*) — and BOT - STAR pays only once our session is gone and its button is pressed
(**D29**). The number was then held for a person. When a press did happen, it could confirm
another number.

**Found** by the audit of 2026-11-18 (finding 9), following BOT - STAR's price from its
message to the sale.

**Cause.** BOT - STAR's receipt names no amount in its words; the offer is the label of the
inline button under it, `[ You will get 0.32$ ]`, and `parse_event` reads it there when it is
given the buttons (`button_price_cents`). The run never gave it them: the interpreter logged
each line's words and dropped its buttons, and `_handover_acknowledged` read the transcript
back with words alone. Separately, `_confirm_after_sign_out` pressed the first matching button
in the last twenty messages, oldest first — another number's whenever an older receipt was
still there, and this number's own older receipt when it had been offered before.

**Evidence, as tests** (`tests/test_bot_star_is_paid_on_its_buttons_price.py`): a run against
BOT - STAR's seeded script and real markers — the quote was `None` where 32 was asserted; the
press with another number's receipt above this one's, and with this number's older receipt
above its newer one — the older button was pressed; only another number's button on screen —
it was pressed where nothing was asserted. Four red on the old code, on their assertions; one
case green on both (another number's receipt *after* this one's).

**Fixed** (`services/selling.py`). The transcript keeps an incoming line's buttons (only where
there are any), and `_handover_acknowledged` reads them, so the receipt carries its price and
the door opens as for the other buyers: a receipt naming this number, a price, a window. The
confirm press reads the chat newest first and takes a bubble only if its words name this
number; with none it presses nothing and the row says so.

**Not changed.** No price is computed or rounded differently — the button's own figure is
the quote, as `button_price_cents` already read it in reconciliation. Nothing is sent that a
run did not send before, apart from the confirm press now being made on the right bubble.

## 2026-11-18 — a run walked every number into a buyer that had stopped answering after the code (D135)

**Severity: medium.** Nothing was lost by the run itself — each number was held for a person
(**D98**) — but every one of them could be signed in at the buyer, and a run of three hundred
made three hundred chats to read. The missing guard was named in **D98**'s own *Reconsider
if*, and the audit of 2026-11-18 asked for it; the owner decided it the same day.

**Evidence, as tests** (`tests/test_two_unconfirmed_handovers_stop_the_run.py`, the real run
rig with the login-code round trip): three numbers handed over into silence — the run read
`completed` where `handovers_unconfirmed` was asserted; the same with a number between them
whose code never arrived — `completed` again. Both red on the old code; a guard green on both:
a confirmed hand-over between two silent ones starts the count again.
`app/web/src/components/stopReasonWords.test.mjs`: the console read *handovers unconfirmed*.

**Built** (**D135**): two hand-overs in a row with the code sent and no receipt stop the run,
`handovers_unconfirmed`, with its words on the console and the runs board. Counted over
hand-overs only; a hand-over the buyer answered resets it. Nothing is sent, priced or signed
out by it.

## 2026-11-18 — a login code from an earlier sign-in, up to five minutes old, was handed to the next buyer

**Severity: high.** The number is spent with this buyer (**B6**) and held as unconfirmed
(**D98**) for nothing: the buyer was given a dead code, and this sale's real one was kept back.

**Found** by the third audit of 2026-11-18 (the run, server side).

**Cause.** `read_otp` looks in the account's own chat before it listens, and again after every
miss (§ *the same two calls the hand-sale makes*). It bounded that read by the hand-sale's
setting, `login_code_recent_seconds`, 300 s. A number given back after an earlier sign-in — a
previous buyer, a sale by hand, Account Lab — and offered again inside those five minutes found
that earlier code the moment this buyer acknowledged it, and sent it; the one-code rule
(`otp_submitted`) then refused to send the real one. The comment above the read and WORKFLOWS
§4.3 said a stale code could never be handed over; the moment of acknowledgement was recorded
and not used for this.

**Evidence, as tests** (`tests/test_a_handed_over_number_is_never_put_back_on_sale.py`): a code
200 s old in the chat before the buyer acknowledges — it was sent to the buyer. Red on the old
code, on its assertion. A guard green on both: a code 3 s old (after the number) is sent.

**Fixed** (`services/selling.py`). The interpreter notes when this number first went out, and
the chat read accepts only a code younger than that, plus the clock slack the §241 check
already allows (`SERVICE_CHAT_CLOCK_SLACK_S`), never more than the setting. This sale's code is
caused by the buyer's sign-in, which follows the number.

**Not changed.** The hand-sale's own read (`verification.read_login_code`), which has no
number-sent moment to start from; the listen for a pushed code, which hears only what arrives
while it listens.

## 2026-11-18 — a dry run could close a country for a day

**Severity: medium.** A rehearsal is the documented way to try a buyer before a live run, and
it could shut a country for that buyer for twenty-four hours: every live run's pre-flight obeys
the row it wrote.

**Found** by the third audit of 2026-11-18.

**Cause.** At the end of every offer, a `country_full` verdict writes the buyer's
`CountryCapacity` row (`_offer_one`), with no `dry_run` gate — unlike the outcome filing and the
refusal beside it. A dry run sends the buyer's opener, and *This country is full* in answer to
it is read and classified like any other line. WORKFLOWS §5b: *a dry run files nothing*.

**Evidence, as a test** (`tests/test_run_offers_end_to_end.py`): a dry run whose opener is
answered *This country is full* — a capacity row was written where none was asserted. Red on
the old code, on its assertion.

**Fixed** (`services/selling.py`): the row is written for a live offer only. The rehearsal's
verdict still reads `country_full` on its own offer, which is what it heard.
## 2026-11-18 — a refused sale that was later paid read as both, and a refusal read late voided a newer sale (the money audit, finding 1)

**Severity: high.** Money that came in was left out of the Dashboard, and a sale that stood
could be voided by a message about one that did not.

**Found** by the audit of how the app books and reports money (2026-11-18), and proved here
as tests (`tests/test_one_sale_per_number_per_buyer.py`, the last section).

- **A credit after a refusal.** `reconciliation._finalize_sale` set `verified_at` and never
  cleared `rejected_at` — only `ledger._reopen` did. A buyer that refused and then paid left a
  row reading *verified* **and** *refused*: the Sales page counted it in both tiles, and the
  Dashboard, which leaves refused sales out, left its money out. *Mark verified*
  (`POST /sales/{id}/verify`) did the same by hand. Red: `AssertionError: paid and refused at
  once` — `assert datetime(…) is None`; and for the hand path `assert datetime(…) is None`.
- **An old refusal on a newer sale.** `refusals.apply` voided the pair's one row with no date
  check. A number refused, released and sold again to the same buyer re-opens that row for the
  later offer; the earlier refusal, read late — a sentence the parser learned since
  (`reread_unparsed`), a first sync paging ninety days back — voided the sale standing now
  and set aside the account sold since. Red: `AssertionError: the earlier hand-over's refusal
  voided this sale`.

**Fixed.** A credit — the buyer's, or a person's *Mark verified* — clears a refusal read
before it, with what was overruled on an audit line (`sale.refusal_overruled_by_credit`,
`sale.verified` with `before.rejected_at`). A refusal written before the offer the sale now
stands on began (`refusals.about_an_earlier_hand_over`, fifteen seconds' allowance for the
two clocks) touches neither that sale nor the account; the earlier offer it was about still
records it. Measured against the **offer's start**, not the booking: TG GET refuses by editing
its receipt, the edit keeps the receipt's date, and that is before the sale is written — the
guard test `…still_voids_it_though_it_predates_the_booking` holds that (**D62** unchanged).

## 2026-11-18 — TG GET's *capacity for this country is full* was filed `failed`, so the rest of the country was offered into it (the money audit, finding 2)

**Severity: high.** Every further number of a full country in the batch was sent to TG GET
and spent its one offer to that buyer (**B6**) for a reply that could not have been anything
else.

**Found** by the audit (2026-11-18). The markers seeded for TG GET
(`domain.classifier.DEFAULT_MARKERS`, and on every installation by `b2e6d90a5c31`'s guard
set) filed the sentence `failed`; BOT - STAR's same sentence and TG-LioN's *this country is
full* were `country_full`. Only a `country_full` verdict writes the buyer's *Full* on
`country_capacity` (`selling._offer_one`), and that row is what stops the rest of the
country at pre-flight.

**Proved** (`tests/test_tg_gets_full_country_is_country_full.py`, TG GET's own line from runs
30 and 36): the shipped markers read it `failed` — `assert <Verdict.FAILED: 'failed'> is
<Verdict.COUNTRY_FULL: 'country_full'>`; a run of two numbers of one country sent the second
— `AssertionError: the second number went into a full country`; an installation's row stayed
`failed` — `assert ('country_full', 'capacity for this country is full') in {…('failed', …)}`.

**Fixed.** The seed says `country_full`. Migration **`d4e7a1c90b35`** (after `c1d5e8a2f0b7`)
retires the installation's row and writes the `country_full` one beside it, only while the row
is still exactly the seeded one (live, enabled, plain, `captured` by `system`), and restamps the
rules hash; a row the operator wrote is left alone (a guard test). Markers are retired, never
edited (**D11**).

## 2026-11-18 — a number stopped once at pre-flight read *every buyer has seen it*, and a rebuilt sale was missed (the money audit, finding 3)

**Severity: medium.** Stock dropped out of *Ready* and out of the Duplicate note's *buyers
left to try* for good, and a number a buyer already had was named as that buyer's to buy.

**Found** by the audit (2026-11-18). **B6** — one number, one offer, per buyer — is decided by
the run's pre-flight, which counts an offer only when it reached the buyer (not an `aborted`
pre-flight stop) and finds it by the **number**. `readiness._spent_index` and
`outcomes.buyers_left_for` / `duplicate_outcome` counted every non-dry offer, aborted ones
included, and found them by `account_id`.

**Proved** (`tests/test_a_stop_before_contact_is_not_an_offer.py`): a number with one
pre-flight stop to TG-LioN read `Check(key='buyer', …, ok=False, detail='every buyer that pays
for this country has already been offered it')`; a sale rebuilt from TG-LioN's chat, whose
offer names no account row, left the row reading `best_buyer == 'tglion'` (`assert 'tglion'
is None`); the Duplicate note said `'already sent — every buyer for this country has seen
it'` about a buyer only ever stopped at pre-flight.

**Fixed, as one rule.** `selling.spent_on_the_buyer()` is the pre-flight's own condition and
`selling.buyers_that_saw()` asks it by number for a list; the pre-flight, `eligible`,
`readiness` and both `outcomes` readers all call them, so the four cannot drift apart again.

## 2026-11-18 — the Sales page counted refused sales as money, its bars left corrections out, and the Verified ▲/▼ counted a correction twice (the money audit, finding 4)

**Severity: medium.** The Sales page's money disagreed with the Dashboard, the Buyers page and
the bell, and with its own *Refused* tile.

**Found** by the audit (2026-11-18). `/sales/summary` built `gross`, `net`, the `daily` line,
`per_buyer` and `per_country` with no `rejected_at IS NULL`, so money a buyer had given back
was revenue there and nowhere else; `per_buyer` and `per_country` summed the booked figure
alone, so a correction moved the tiles and not the bars beside them. In the page,
`before.verified_cents + before.adjustments_cents` added the previous window's corrections to a
figure the server already nets (`ledger.net_sql()`), so the ▲/▼ under *Verified* counted
each correction twice and one on a waiting sale as money confirmed.

**Proved.** `tests/test_the_dashboard_nets_only_its_own_corrections.py` — a verified, a waiting
and a refused sale, each corrected: `AssertionError: a refused sale is not revenue` —
`assert 180 == 120`. `saleMoney.test.mjs` — `expected: 100, actual: 140`.

**Fixed.** The summary's money reads only sales not refused (`earning`): `gross`, the
corrections that make `net`, the daily line and both breakdowns; a refused sale is still a
sale in `count` and the four status tiles. `per_buyer` and `per_country` carry `net_cents`
(`ledger.net_sql()`) beside `gross_cents`, and the bars draw it. The page reads both windows'
*Verified* through one function, `confirmedCents`, which adds nothing to a net figure.

## 2026-11-18 — a number buyer A had paid for was offered to buyer B (the owner's decision B, **D140**)

**Severity: high.** The same number sold twice, to two buyers, neither of which pays for it.

**What happened.** *Sold before* at import wrote a note and an audit row and nothing else: the
number was dialled for verification, became sellable, and the preview and the pre-flight asked
only whether *this* buyer had bought it (`selling.eligible`, the paid-sale check). `todo.md` I3
recorded 38 such numbers dialled on 2026-11-17.

**Proved** (`tests/test_a_number_already_sold_is_held_back.py`, five red first):
`AssertionError: it went into stock to be sold` (`assert <Availability.UNVERIFIED> is
<Availability.QUARANTINED>`), the same for an open receipt and for a re-import over a dead
row, `AssertionError: a number TG-LioN has was offered to TG GET`, and `AssertionError: nothing
named the number a buyer has` from the nightly pass. Three guards green before and after: a
refused sale holds nothing back, nor does no sale, nor does a refused sale in the preview.

**Built** as **D140** decides: at import such a pair is taken in, set aside with the buyer and
the date on the row, and not dialled (`importing._hold_back_if_sold`, `schedule_scan`,
`scan_status`); the preview and the pre-flight skip it with kind `sold_before`; the nightly pass
names an unsold account a standing sale is for (`unsold_with_a_standing_sale`). One question,
`ledger.sold_before`, for all of them.

## 2026-11-18 — the price the operator was shown was stored nowhere, and a receipt at half of it raised nothing (the owner's decision C, **D141**)

**Severity: medium.** Money a buyer underpaid against its own list went unnoticed: TG GET and
TG-LioN quote only on the receipt, after the login code has gone, and any positive figure is
accepted.

**Proved** (`tests/test_a_receipt_under_the_list_raises_an_alert.py`, beside
`test_run_offers_end_to_end.py`, red first with the column in place and the behaviour not):
`AssertionError: the price shown was stored nowhere` (`assert None == 80`) and `AssertionError:
a receipt at half the list raised nothing` (`assert 0 == 1`). A guard: no listed price, no
alert.

**Built** as **D141** decides: `offers.listed_price_cents` at pre-flight
(`selling.listed_price`, migration `e8b2c6f41d07`); `pricing.receipt_below_list` from
`ledger.book`, with the price-drop threshold; the bell's `receipts_below_list` notice and a
news line, and *unreadable* no longer swallows every code but `price_drop`.

## 2026-11-18 — the bell said *mark them refused* and nothing could; a blocked sale was never overdue (the owner's decision D, **D142**)

**Severity: medium.** A sale a buyer would not pay stayed *waiting* for ever, was chased by the
bell daily, and since **D140** held its number back from every other buyer.

**Proved** (`tests/test_a_person_can_mark_a_sale_refused.py`, beside
`test_the_bell_sends_you_where_it_can_be_fixed.py`, all seven red first, each on an
assertion): `AssertionError: nothing can mark a sale refused: there is no `refuse_sale``, the
same for the request shape, and the notice's own `AssertionError: the blocked sale past its
deadline was not counted` (`assert 1 == 2`).

**Built** as **D142** decides: `POST /sales/{id}/refuse` and `/unrefuse`
(`refusals.refuse_by_hand`, `unrefuse_by_hand`, `void_sale` shared with the buyer's refusal);
*Mark refused* in the sale's dialog behind a confirmation, *Take the refusal back* for a
person's own; the overdue notice names the action, lists the numbers and counts a blocked sale
past its deadline; the Sales page's overdue figure counts it too (`overdue_blocked_count`).

## 2026-11-18 — the Sell preview counted, priced and confirmed numbers the run's pre-flight then stopped (the owner's decision, **D143**)

**Severity: medium.** What the operator confirmed was not what the run offered, and every such
number became an aborted offer on the console.

**Proved** (`tests/test_the_preview_and_the_pre_flight_ask_one_check.py`, red first): of seven
numbers — one ready and one each never verified, verified sixty days ago, with no exit, whose
last dial never reached Telegram, outside the buyer's prefix rule, and owed a clear — the preview
took all seven (`AssertionError: the preview admitted free stops`), the dialog counted seven
(`assert 7 == 1`) and minted its confirmation over them, and the run offered all seven
(`assert [seven numbers] == ['526862462272']`) and stopped six at its own pre-flight.

**Fixed** as **D143** decides: one check, `selling.stop_for`, for the preview and the
pre-flight; each skipped number is named with the pre-flight's own words.
## 2026-11-18 — the run console called a received account *no sale*, and a refused sale *pending* (the audit's F3 and F10)

**Severity: high.** Nothing was lost by it; the operator was told the opposite of what was
true about the two accounts on a run that most need a person.

**Found** by the audit of how a sale run is shown to the operator (2026-11-18), read in
`RunConsole.tsx` and the route behind it, and written as tests before anything changed.

- **A received account read *No marker matched · No sale*, grey.** The buyer had sent its
  receipt, the account was the buyer's, and our session was still on it: a run started with
  *Sign out at the end of the batch* holds every sign-out until the last number, and a sign-out
  that did not go through leaves the account there too. The offer is `done`, its verdict
  `unknown` (a receipt is always *no marker matched* to the classifier, bug #18), `handover_ack`
  true, not signed out, no sale yet. The sticker read neither `handover_ack` nor the sign-out,
  so it fell through to *No sale*; the tally counted it under *no sale*; the header said
  *0 sold · $0.00*.
- **A sale the buyer refused read *Money: Pending $0.40*.** `refusals.apply` stamps the sale
  `rejected_at` (**D62**). `GET /sell/runs/{id}/live` sent the sale's deadline, credit and
  block, and not `rejected_at`, so the console could not tell a refused sale from one inside
  its window.

**Evidence, as tests.** `runFaces.test.mjs` (the console's faces, moved out of the component
unchanged and then asked): *a received account says the sign-out is still owed* → actual
`{ tone: 'neutral', word: 'No sale' }`; its row → `'No marker matched'`; its chip → none, and
two accounts under *no sale*; *a sale the buyer refused* → `{ cents: 40, word: 'Pending' }`.
`tests/test_the_console_is_told_the_buyer_refused.py` → the live answer's sale had no
`rejected_at` at all.

**Fixed.** The console's sticker, tally, money and reason are one pure module,
`features/inventory/runFaces.ts`. A received account still signed in, with no sale yet, reads
**Received — sign-out owed** in amber, has a tally chip of its own, and is counted in the
header (*0 sold · $0.00 · 1 received — sign-out owed*); its row no longer says *no marker
matched* about a receipt (a failed sign-out's own sentence is still shown). The live answer's
sale carries `rejected_at`, and the *Money* fact reads **Refused — nothing will be paid** before
anything else; a sale stamped refused is neither *sold* nor counted in the header, which is the
rule the server's `booked` already counted by.

**Not changed.** What a run does with a received account, when it signs out, and what is
booked: only the words and the one field sent.

## 2026-11-18 — the Sell dialog found its run by comparing two machines' clocks (the audit's F7)

**Severity: medium.** On a PC the two clocks are one and it worked; on the hosted copy they are
two machines, and the console could open on the wrong run or on none.

**Found** by the audit of how a sale run is shown to the operator (2026-11-18), read in
`SellSelection.tsx`. `POST /sell/runs` answers with a task, and the worker makes the run row
when it claims the task, so the dialog searched the run list for "its" run: the newest for this
buyer whose `started_at` — stamped by the server — was no earlier than five seconds before the
browser's own click. A browser clock a few seconds behind the server's matched nothing, and the
dialog waited out its 25 seconds; one ahead matched an earlier run; and a hand sale to the same
buyer inside that window matched as well. The confirmation's refresh made the same comparison
(the server's expiry less the browser's `Date.now()`): a browser a few minutes ahead read a
fresh confirmation as lapsed and re-asked the preview every second.

**Evidence, as tests.** `tests/test_a_running_run_names_itself_on_its_task.py`: mid-run, with
the task leased and the run row there, `GET /tasks/{id}` → `result` `{}` — `assert None == 1`.
`sellQueue.test.mjs` (the dialog's two decisions, moved out unchanged and asked): a run that
began and then died → `{ kind: 'failed', … }` instead of its console; with the browser ten
minutes ahead → re-previewed after `1000` ms instead of `240000`.

**Fixed.** `run_offers` writes `{"run_id": …}` onto the `sell_run` task it runs under, in the
transaction that makes the run row (`selling._name_the_run_on_its_task`; the worker says which
task it is running, `worker.current_task_id`). The dialog follows the task alone
(`sellQueue.followTask`): a task that names a run opens that console in whatever state the task
is in, a task that died before any run existed says why, and nothing else is read. The preview
is asked again four minutes after it arrived, on the browser's own clock
(`sellQueue.TOKEN_REFRESH_MS`, held inside `settlement.CONFIRM_TTL` by a test).

**Not changed.** What the run does, the token's five minutes, and when it is spent (at the
click).

## 2026-11-18 — a run still queued was called *continuing in the background*, and could not be cancelled (the audit's F6)

**Severity: medium.** Nothing was sent wrongly; a run the operator could not see, and could not
take back, started by itself whenever an account came free.

**Found** by the audit of how a sale run is shown to the operator (2026-11-18). When every
connected account is mid-run, the balancer holds a new `sell_run` back until one is free
(`balancer.admit`, *whichever is free*). The Sell dialog said *Starting…*, and at 25 seconds
closed itself with a toast: *"The run continues in the background — its progress is on the Live
runs board."* There was no run: the board showed nothing. Inventory's waiting strip, which was
meant to carry exactly this, was keyed on `watchSince`, and nothing had set it since the dialog
and the console were merged (`97d7da1`), so it never showed. And `POST /tasks/{id}/cancel` took
an import or a chat scan and nothing else: *"A sell_run task cannot be cancelled."*

**Evidence, as tests.** `tests/test_a_queued_run_can_be_withdrawn_until_it_starts.py`, five
tests, all red: a pending run → `409` *"A sell_run task cannot be cancelled."* (`assert 409 ==
200`); a leased one → refused without a word about its console; a person holding only `sell.run`
→ `403` at the door; an importer → let through the door to a `409`. `sellQueue.test.mjs`: a run
still pending at 26 seconds → *"The run continues in the background — its progress is on the
Live runs board"*.

**Fixed.**
- `POST /tasks/{id}/cancel` withdraws a `sell_run` **while it is pending, and only then**
  (`_CANCELLABLE_WHILE_PENDING`, compare-and-set like the worker's own claim, seen so the bell
  does not count it). A leased one is refused, `run.already_started`, with where it is stopped
  instead: its console. `sell.run` may withdraw a run, as `imports.run` may an import; `retry`
  still never takes one.
- The dialog's words come from the task (`sellQueue.queuedRunWords`): *Starting…*; past 25
  seconds *Waiting for a free connected account — the run starts as soon as one is free*; the
  worker's own reason at once when it put the run back. *Cancel the run* stands while it is
  pending; the dialog no longer closes itself.
- Putting the dialog away hands the task to Inventory's strip (`QueuedRunStrip`), which says the
  same, offers the same cancel, and opens the console when the run names itself on the task.

**Not changed.** When a run is held back, and by what (the balancer is another engineer's), and
what an ordinary or emergency stop does.

## 2026-11-18 — a run that found its selling account in use failed after 30 s, said "It will be tried again", and was not (the audit's K)

**Severity: high.** A confirmed run offered nothing, read *failed* on the board, and spent the
operator's confirmation; the sentence on it promised a retry that nothing made.

**Found** by a third read of the lines the audit's F7 fix touches (2026-11-18). `run_offers`
wrote its run row and only then opened the connected account it speaks through, inside the
`try` whose `except Exception` files a run as failed. The hourly price pass, the buyers' books
and a conversation rescan each hold that account for as long as a reply takes — up to
forty-five seconds (`price_sync`) — and the balancer, which counts the accounts *runs* are
using, cannot see those holds. So a run claimed in such a moment waited thirty seconds in
`open_seller` and met `SellerBusyError`: *"… is being used by something else right now. It will
be tried again."* The worker defers exactly that error and gives the attempt back
(`worker._execute`), but `run_offers` caught it first: the run row ended `failed`, the task
`done`.

**Evidence, as a test.** `tests/test_a_run_that_finds_its_account_in_use_waits_for_it.py`, the
account's lock held from another thread and the wait lowered: the run rows → one, `failed`,
*"… It will be tried again."* (`assert [(1, …FAILED…)] == []`); the same task once the account
was free → nothing left to run (`assert False`). A third test, green before and after, holds the
other half: an account that will not open for any other reason still fails its run, in words.

**Fixed.** The run opens its account before it writes its row
(`selling._open_the_selling_account`). `SellerBusyError` goes to the worker: no row, nothing
sent, the task back in the queue with the attempt given back and *the connected account was in
use; waiting for it* on it — which the Sell dialog and Inventory's strip now say (F6). The
confirmation is the confirmed set's fingerprint on the task, so it survives the wait, and the
same task runs the run it was confirmed for once the account is free. Every other failure to
open still writes the row and fails it with the reason, as before. A row written after the
account was opened gives the account back if the write fails.

**Not changed.** What the balancer can see (another engineer's, with the worker's stale
leases), how long `open_seller` waits, and what any run does once it has begun.

## 2026-11-18 — a console for a run that is not there read it every 1.5 s for ever, and a silent server looked current (the audit's F9)

**Severity: low.** Nothing was done wrongly; the screen said *reading* about something it
would never read, and showed old figures as if they were live.

**Found** by the audit of how a sale run is shown to the operator (2026-11-18), read in
`RunConsole.tsx`. The console reads `GET /sell/runs/{id}/live` every 1.5 seconds while it has
no answer, and never looked at the query's error:

- **A run this installation does not have** — `/inventory?run=412` from another copy of the
  app, or a run since cleared — answered `404` every 1.5 seconds for ever, under *Reading the
  run…* and then *The run has not reached an account yet*.
- **A server that stopped answering** left the last figures on screen, the buyer still shown
  typing, and nothing to say how old they were.

**Evidence, as tests.** `liveRunRead.test.mjs` (the polling rule and the words, moved out of
the component unchanged and asked): a `404` → asked again in `1500` ms instead of not at all;
the header → *Reading the run…* instead of *No run #412 here*; figures read before the server
stopped → no *last read at*; a run never read because the server is not answering → *Reading
the run…*.

**Fixed** (`features/inventory/liveRunRead.ts`). A `404` (`resource.not_found`) stops the
polling and is not retried, and the console says **No run #N here** in its header and its list.
Any other failure keeps asking at the same pace; with a run already on screen the header adds
**last read at HH:MM:SS** and the buyer is not shown typing, and with none it says *The run
could not be read — trying again*.

**Not changed.** What the console shows from an answer, and how often a live run is read.

## 2026-11-18 — Inventory's Sold *Paid* left out the sale's corrections that the Sales page counts (the audit's F11)

**Severity: medium.** Two screens gave two sums for one sale, and neither looked wrong alone —
`lessons.md` §24's shape, at one more door.

**Found** by the audit of how a sale run is shown to the operator (2026-11-18). A correction is
a row of its own (**B19**: a credit that differs from the receipt, a figure put right by hand),
never an edit of the figure booked first. The Sales page draws *Paid* as `net_cents` — the booked
price plus its corrections (`routes/sales.py`, `ledger.net_sql`). Inventory's Sold tab and the
account drawer draw the account row's `sold_price_cents`, which `AccountSummary.from_account`
filled with `sale.price_cents` and `accounts._sales_for` never netted.

**Evidence, as a test.** `tests/test_the_sold_tab_and_the_sales_page_say_the_same_money.py`: a
sale booked at $0.40 and corrected by +$0.25 and −$0.05 → `/sales` `net_cents` 60, `/accounts`
`sold_price_cents` 40 (`assert 40 == 60`), and the same from `/accounts/{phone}`.

**Fixed.** `_sales_for` reads the net in the query it already makes, by the one definition every
money screen reads (`ledger.net_sql()`, a correlated sum per sale — no query per row), and
`sold_price_cents` is that net. An uncorrected sale reads as it did.

**Not changed.** Any price, any correction, or how either is booked; the Sales page.

## 2026-11-18 — the code reader said *Listening for the code… Ns* before it had started (the audit's F12)

**Severity: medium.** A buyer is waiting on the other side of this line; it told the operator
the reader was listening, and counting, when it had not begun.

**Found** by the audit of how a sale run is shown to the operator (2026-11-18), read in
`useLoginCode.ts` and the two screens that draw it (the hand-sale drawer's step 2, the account
drawer's *Session* tab). From the click, the line read *Listening for the code…* with a clock
counting from the click. The read task may not have started at all: the worker does not claim a
task whose account another task holds (a verification, a run dialling it), so it stays
`pending` with no `started_at`; or the worker put it back with a reason in `last_error` —
Telegram's wait, a locked vault. The hook never read the task's `started_at` or `last_error`.

**Evidence, as a test.** `readerWords.test.mjs` (the line's words, moved out of the hook as they
were and asked): a read not yet started → *Listening for the code…*, with the clock; one put back
with *Telegram asked us to wait 517s before trying again.* → *Listening for the code…*; before
the first answer → *Listening…* as well.

**Fixed** (`features/inventory/readerWords.ts`, `useLoginCode.ts`). Pending and never started:
**Waiting for its turn — the reader has not started yet**, no clock. Pending with a reason: the
reason, in amber, no clock. Running: **Listening for the code…**, and the clock counts from when
the task was first seen running, on the browser's own clock. The action button reads *Waiting…*
until then.

**Not changed.** How a code is read, held or revealed, and when the reader is asked.
## 2026-11-18 — a click from the list moved a number a run was selling, and *Release* gave a buyer's number back to stock (the selling audit, F2 and F8: the server)

**Severity: high.** Real stock: a number set aside or released under a run, or released while
a buyer is signed in to it, is a number the next run can give to a second buyer.

**Found** by the 2026-11-18 read of what the operator sees and does when selling from
Inventory (findings F2 and F8). The bulk door — `POST /accounts/bulk`, which a row's `⋯` menu
and the bar over a selection both use for *Hold back*, *Put back to sellable*, *Set aside* and
the fates — changed whatever it was handed, and refused one state only: *sold*
(`inventory.set_availability`).

- **A number a run is selling** (`offered`). A fate or a release changed the row under the
  run: set aside while the buyer was being sent its login code, or back in stock while the run
  was still waiting for the buyer's answer. The screen made it easy, because a tick outlives
  its row when a poll takes the row off the tab (F8, the screen's half — the next entry).
- **A number a buyer has** (`held` with an offer still open: a sign-out that is owed, an answer
  nobody could read — **D98**). *Release* was one click, the same click as for a number the
  operator had merely held back, and for this one it put a number a buyer is signed in to back
  on sale. `possession.with_a_buyer` already knew the difference; the bulk door never asked.

**Evidence, red first** (`tests/test_a_bulk_click_does_not_take_a_number_from_a_buyer.py`,
written by the engineer before and finished here; the states are made by real runs against
the in-memory Telegram, and the door is the route's own function). On the old code:

- a click made while the buyer is being asked for its answer — *Dead or deleted*, *Hold
  back*, *Put back to sellable*, *Set aside*: `assert <Availability.QUARANTINED> is
  <Availability.OFFERED>` (and `HELD`, `SELLABLE`, `QUARANTINED` for the other three);
- *Hold back* and *Put back to sellable* on a hand-sale in progress: `assert 1 == 0` (changed);
- *Release* of a number whose sign-out failed, and of one whose answer nobody could read:
  `assert <Availability.SELLABLE> is <Availability.HELD>`;
- the same release after a fate filed first: `assert <Availability.SELLABLE> is
  <Availability.QUARANTINED>`.

**Fixed** (`services/possession.py`, `api/routes/accounts.py`, `BulkAction`):

- An `offered` number a **run** is selling is skipped by every move, with the code
  `account.in_a_sale` and a sentence naming the buyer. The run files it where the buyer's
  answer puts it; a stop is how a person ends the sale.
- A **hand-sale** in progress keeps its fates — the drawer's five buttons go through this same
  door, *Set aside* among them (**D42**) — and skips *Hold back* and *Put back to sellable*:
  closing its drawer is how it ends, and the drawer decides what the number goes back to.
- A **release** of a number with an open offer — held, or set aside after it — is skipped with
  `account.with_a_buyer` and the buyer's name, unless the request carries
  `buyer_does_not_have_it`: a person's word, which the trail keeps
  (`account.released_from_a_buyer`, with the offer). The offer itself is left as it was.
  Release stays possible; it is how a number comes back once a person has read the chat.
- A skip that carries a refusal's code now carries it under `skipped[].code`.

**Not changed.** What a fate does to a number a buyer has (it is the operator's record, and
filing one does not get round the question at the release). Settlement, the run, and what a
stop does.

## 2026-11-18 — a tick outlived its row, *Release* on a buyer's number did not ask, and the held reason could not be read (the selling audit, F2 and F8: the screen)

**Severity: high, with the entry above.** The server now refuses the two moves; this is the
screen that made them easy, and the question the server leaves for a person.

**Found** with the entry above (findings F2 and F8).

- **A tick outlived its row.** Inventory cleared the selection when the view changed
  (`viewKey`) and never when a poll took a row off the tab. A run that took a ticked number
  moved it to `offered` and off *Sellable*; its tick stayed, the bar went on counting it
  (`selectionNote` counted the rows it could see, the menu acted on `[...chosen]`), and the
  next *Set aside* or *Put back to sellable* acted on a number nobody could see.
- ***Release* did not ask.** On a held number a buyer may be signed in to it was the same one
  click as on a number the operator had merely held back. With the server's refusal in place
  it would have become a toast — *1 skipped: …* — and nothing the person could answer.
- **The held reason was cut at 140px with no way to read the rest**, and on a held number it
  is often the one line that says a buyer has it.

**Evidence, red first.** The page's logic moved to a pure module,
`features/inventory/bulkAnswer.ts`, first as the page had it (ticks never pruned, a release
never asked, every skip in the toast), with `bulkAnswer.test.mjs`:

- *a tick goes with its row when a poll takes the row off the tab*: `Expected values to be
  strictly deep-equal: [ + '526862462272', '526862462273' ]` — the tick of the row that had
  gone was still there;
- *a release the server left for a person is asked, not folded into the toast*: `+ []` against
  the skip it should have asked about.

And the server's half, in `tests/test_a_bulk_click_does_not_take_a_number_from_a_buyer.py`: the
skip carries who may have the number and the offer, so the screen asks by name without reading
a sentence — `assert None == 'TG-LioN | API'` before.

**Fixed.** Each fresh answer prunes the ticks to its rows (never the last view's rows kept on
screen while the next loads), and the bar's moves act on the ticked rows it can see. A release
the server leaves for a person opens a question: the number, the buyer, the offer that is not
closed, what releasing means — back on sale, and the next run can give it to another buyer —
and a button that says the answer, *The buyer does not have it — release*, against *Keep it
held*. Only the answer sends the release again, with `buyer_does_not_have_it`. The held reason
is whole under the pointer. The skip carries `buyer` and `offer_id` (`possession.refuse_a_release`).

**Not changed.** A number the operator merely held back is released with one click.

## 2026-11-18 — a sign-out that failed once could not be finished from the app while safe mode was on (the read of the run, G)

**Severity: high.** A buyer that will not pay while our session is live waits for this
sign-out, and the app's only way to give it said *Sign-out queued* and then did nothing.

**Found** by the 2026-11-18 read of the run, server side (finding G). Safe mode is on by
default and the one-way door asks it first (`settlement.settle`). The account's own window
(**D48**) was opened in three places: a hand-sale recorded with its sign-out
(`manual_sales.record`), and a run, around each account and around its end-of-batch sign-out.
The resume, `POST /offers/{id}/settle`, opened none. So Inventory's *Sign out* — one row, or
*SIGN OUT* typed over many — queued a task that was refused three times on
`telegram.safe_mode` and died. The same root under two more doors: a hand-sale whose sign-out
failed relocks the window, so the worker's retries met safe mode; and the window lives in
memory, so a resume queued before a restart found none. **D71**, WORKFLOWS §13 and the
gateway's own refusal (*a manual sign-out opens a short release window*) all said it worked.

**Evidence, red first** (`tests/test_a_failed_sign_out_can_be_finished_with_safe_mode_on.py`;
safe mode **on**, nothing pinned off): a live run, the receipt, the sale written, the first
sign-out dropped by the exit; then the resume and one turn of the worker. On the old code:
`AssertionError: the resume was refused: Safe mode is on. A manual sign-out opens a short
release window around the operation and re-locks it afterwards; one is not open for this
account right now.` — for the resume, for the resume after a restart, and for a hand-sale's
retry.

**Fixed** (**D131**). A person's resume opens the account's window for an offer the door would
take (`check_sign_out_eligibility`), and the task carries `by_a_person`; the worker's
`settle_offer` opens the window again for such a task before the door, so a retry after a
failed sign-out and a resume that outlived a restart go through. The door shuts it the moment
it is done, as before. No extra typed confirmation for one row (the owner's word); the bulk
form keeps *SIGN OUT*.

**Not changed.** A program's key may still queue the resume and opens nothing — two tests hold
that, and that a resume the door would refuse opens nothing either. Everything the door asks,
and when a run settles.

## 2026-11-18 — a run shut the safety window of a number sold by hand meanwhile (the read of the run, H)

**Severity: medium.** A number sold by hand while a run was going could be left signed in with
its sale on the books, the sign-out the hand-sale queued refused on safe mode.

**Found** by the 2026-11-18 read of the run, server side (finding H). Each sign-out goes
through inside a window opened for that one number (**D48**). A run opens one around each of
its numbers and shuts it when the number's turn is over, and again, for every number it was
confirmed for, when the run ends (`selling.py`, the loop's `finally` and the closing block).
`safety.relock` removed the number's window *whoever had opened it*. A number the operator sold
by hand while the run was on another — recorded with its sign-out, which opens a window and
queues the door (`manual_sales.record`) — lost that window at its turn in the run, or at the
run's end, and the queued sign-out met safe mode. The run's own comment said its relocks were
*owner-checked no-ops*; they were not.

**Evidence, red first** (`tests/test_a_run_shuts_only_the_windows_it_opened.py`): a run over
`[P]`, and on its way to P the operator reserves P by hand and its window is opened as
`record_sold` opens it. On the old code: `AssertionError: the run shut a window it had not
opened` (`assert not True`).

**Fixed.** A window belongs to whoever opened it (`safety.defuse(phone, owner=…)`); a run opens
and shuts its own, `run:<id>`, around each number and around its end-of-batch sign-out. The
door still shuts every window on a number once a sign-out has happened or failed
(`relock(phone)` with no owner): done is done. `active(phone)` is open while anybody's window
is.

**Not changed.** Where windows are opened, for how long, and what the door asks.

## 2026-11-18 — an emergency stop of a *sign out at the end of the batch* run left every received account held and signed in, said they were back in stock, and gave no way to sign them out (the selling audit, F1)

**Severity: high.** The buyers that pay only once our session is gone wait for these
sign-outs, and nothing on any screen said so or could do it.

**Found** by the 2026-11-18 read of what the operator sees and does when selling from
Inventory (finding F1). With *Sign out at the end of the batch* on, a received account is held,
still signed in, until the last account has been offered. An emergency stop halts that pass
(`selling._sign_out_the_batch`), and each account it did not reach stays held with *"the buyer
has it and it is still signed in; sign it out by hand"* on its row — which is right: the stop
says stop, and `test_sign_out_at_end_of_batch.py` pins it. Everything around it was wrong.

- **The words.** The console's dialog: *the account in front of the buyer finishes its
  settlement; the rest go back in stock*. Its toast: *accounts not yet handed over are back in
  stock*. The board's: *Halt Immediately*, then *the selling workflow was halted immediately*.
  The received accounts are none of those. And the console could not have said better: the
  run's live view did not carry the mode it was started in.
- **There was no by hand.** Inventory drew *Sign out* only for a sold row, from its sale
  (`sold_offer_id`), and a received account left held has no sale yet: the sign-out is what
  writes it (`accounts._sales_for` reads sold rows only).

**Evidence, red first.** `tests/test_a_received_account_left_held_can_be_signed_out_from_the_list.py`,
the end-to-end rig, the routes' own functions: the run's live view and its card carry no mode
(`assert None is True`); the held row names no offer to sign it out with (`assert None == 1`);
and pressing the row's *Sign out* — the resume — was refused on safe mode until **G**. In the
interface, `stopWords.test.mjs`: *The input did not match the regular expression /stays? held
and (still )?signed in/. Input: 'The account in front of the buyer finishes its settlement; the
rest go back in stock. Accounts not yet handed over are back in stock.'*, and a held account the
buyer received got `null` for its sign-out.

**Fixed.**

- The run's live view and its card carry `sign_out_at_end`.
- The stop's words come from one place for the console and the board (`stopWords.ts`): nothing
  more is offered and the numbers still waiting go back in stock; the account in front of the
  buyer is kept back unless its login code has gone; and, for a run that signs out at the end,
  every account the buyer received stays held and signed in, to be signed out from Inventory's
  Held tab. The board's *Halt Immediately* and *halted immediately* went with it (half of F13).
- A held row whose open offer carries the buyer's receipt names it (`owed_sign_out_offer_id`,
  `owed_sign_out_to`; `possession.owed_sign_outs`, one query a page), and the row and the bar
  offer *Sign out* for it: the same resume a sold row uses, behind the same confirmation, which
  now says the buyer received it and the run stopped before signing it out.

**Not changed.** What an emergency stop does, and when a run signs out.

## 2026-11-18 — the Sell tick, the Stop button and the board said what does not happen, and the pill drew a failed run as done (the selling audit, F5, F4 and F13)

**Severity: medium.** Words the operator acts on at the two moments a run is decided: when it
is started and when it is stopped.

**Found** by the 2026-11-18 read of what the operator sees and does when selling (F5, F4, F13).

- **F5.** The Sell dialog's tick read *Sell 9 accounts to TG-LioN | API · each is signed out on
  the buyer's receipt* whatever the switch above it said. With *Sign out at the end of the
  batch* on, nothing is signed out until the last account has been offered.
- **F4.** *Stop after this account* was described as finishing the account in flight —
  *"Finishes the account it is on, then stops"*, *"Never mid-settlement"*, *"It finishes the
  account it is on — never mid-settlement — then halts"*. The run reads a stop just before a
  number goes out and again while it holds the login code (review S4), and keeps back what it
  has not sent: the account in front of the buyer finished only if its code had gone. Words
  only here; what a stop does is the owner's decision **D130**, the next entry but one.
- **F13.** The board dropped to a twenty-second poll the moment no card was in a live state,
  so a run an emergency stop had marked *stopped* — whose account in the door, sign-out and end
  land minutes later — went quiet just when the operator was watching it; the minimised pill on
  Inventory did the same, and drew one green tick for every run that was no longer live, a
  failed one too. (The board's *Halt Immediately* went with F1.)

**Evidence, red first** — the rules moved to pure modules and tested as the screens had them:
`sellWarnings.test.mjs` (*The input was expected to not match the regular expression /on the
buyer's receipt/. Input: "Sell 1 account to TG-LioN | API · each is signed out on the buyer's
receipt"*), `stopWords.test.mjs` (*… not match /^Finishes the account it is on/. Input:
'Finishes the account it is on, then stops'*), `runLife.test.mjs` (a stopped run that has not
ended: `false !== true`; a failed run's mark: `+ 'finished' - 'failed'`).

**Fixed.** The tick's sentence follows the switch (`confirmSentence`). The Stop button's tip
and the toast, on the console and the board, say what a stop keeps back
(`ordinaryStopWords`). The board and the pill keep asking while any run is still moving, a
stopped one until it has ended, and the pill marks a run by how it ended (`runLife.ts`).

## 2026-11-18 — copy that promised a deletion, *in due now*, *set aside by hand* on every fate, and a price box that read "12abc" as $12.00 (the selling audit, F14)

**Severity: low, one of them medium.** Words that were not true, and one box that put a figure
on the books nobody typed.

**Found** by the 2026-11-18 read of what the operator sees (F14).

- **A sign-out deletes nothing.** Since 2026-10-19 (`c812f31`) a sign-out ends our session at
  Telegram and keeps the `.session` file; the archived copy is kept too, and retention no longer
  shreds either. Inventory's dialogs said *its credential deleted* and *shredded after the
  retention window*, its toasts *archived, signed out and deleted*, its menu *deletes the
  credential*; the hand-sale's box *Deletes the session for good* and its confirmation *That
  deletes its session file permanently*; the drawer *the session file is gone*.
- **The Waiting pill read *in due now*** once its date had passed: `in ${countdown}`, and the
  countdown's word for a past date is *due now*.
- **Every fate's pill said *set aside by hand*.** A verification files *dead* and *banned*, a
  buyer's refusal *frozen*, a run *duplicate*, the possession sweep *waiting*.
- **The hand-sale's price box was read with `parseFloat`** (medium): *12abc* recorded $12.00
  and *1,50* recorded $1.00 — the sale on the books at a figure nobody meant. *Correct this
  sale* already read money strictly (`centsOf`).
- **`docs/UI-UX.md` said the tab title shows live progress.** Nothing writes `document.title`.

**Evidence, red first** (`accountWords.test.mjs`, the copy and the rules as the screens had
them): the deletion line itself, *"is signed out of Telegram and its credential deleted. This
cannot be undone."*; `+ 'in due now' - 'due now'`; *… not match /by hand/. Input: 'set aside by
hand'*; and the price box, `0 !== 120` for *$1.2*, with *12abc* and *1,50* next in line.

**Fixed.** One module (`accountWords.ts`) says what a sign-out ends — our session at Telegram,
for good — and what it keeps, and every screen above uses it; the Waiting pill says *due now*;
a fate's tip says what the fate is and that the drawer says who filed it; the hand-sale price
is read by `centsOf` and must be above zero, and the footer says *Not a price* when it is not
one. The UI-UX line says the tab title is not built.

**Not changed.** What a sign-out does.

## 2026-11-18 — an ordinary stop held back the login code of a number the buyer had already been shown (the owner's decision E, D130)

**Severity: medium.** One account per ordinary stop, burnt with that buyer and sold to nobody.

**Found** with F4 (two entries up): *Stop after this account* said it finished the account in
flight, and the server cancelled it once its number had gone — the login code was held back
(`DialogueInterpreter`, the code hold; `miniapp_selling.run_exchange`, the same two checks),
because the run asked the same question for both stops. The buyer had been shown the number,
and a buyer that has seen a number answers *already exists* when it is offered again (**B6**).
The owner decided what a stop should do (**D130**): the words had been right, the server wrong.

**Evidence, red first.** `tests/test_an_ordinary_stop_finishes_the_account_in_front_of_the_buyer.py`
(the bulk-click rig: TG-LioN asks for the code, the account's own Telegram has it, the receipt
follows): an ordinary stop pressed while the buyer asks for the code — `AssertionError: the login
code was held back after the number had gone`. The mini-app half, in
`test_a_mini_app_sale_keeps_the_number_until_it_is_handed_over.py`: `the login code was held
back: ['send_code']`.

**Fixed.** Once the number has gone, only the emergency stop cancels inside an offer
(`selling._reaches_inside_an_offer`; `run_exchange(cancels_inside=…)`). An ordinary stop lets the
account finish — the code, the receipt, the sign-out — and the run stops before the next number.
Before the number goes out either stop keeps it back, as review S4 made it. The Stop button's
tip and toast now say exactly that (`stopWords.ts`).

**Changed with it, on purpose.** The mini-app test that pinned the old rule —
`test_a_stop_while_the_code_is_read_keeps_the_code_back`, an *ordinary* stop — is now two: the
emergency stop keeps the code back, an ordinary one lets the account finish.

**Not changed.** What the emergency stop does, when a sale is settled, and how a buyer's reply
is read.

## 2026-11-18 — Inventory's *Worth* added up prices a run would not route on (the owner's decision F, the browser half, D132)

**Severity: medium.** A total the operator decides a run by, made of money that will not be
asked for at that figure.

**Found** by the 2026-11-18 read of selling from Inventory. The *Worth* column, its footer and
the selection's total took every price the list held, however old
(`InventoryPage.tsx`, the `best` map), while readiness — and the run — refuse one older than
six hours. One country could read *blocked, no live price* in the Ready column and $0.90 in the
Worth column beside it.

**Evidence, red first** — the rule moved to `features/inventory/worth.ts` and tested as the page
had it (`worth.test.mjs`): a seven-hour-old price was worth 45 cents (`+ { buyer: 'tglion',
cents: 45, … }` where nothing was expected), and a stale 90 beat a fresh 40 (`90 !== 40`).

**Fixed** (**D132**). A price older than six hours is left out of the worth, the column says
*stale price* with when it was read, the selection's total says how many ticked accounts are on
a stale price, and the column's filter has a tier for them. The page recomputes it each minute.

**Not changed.** Readiness, routing, and every price.

## 2026-11-18 — a run that waited in the queue was refused whole when one of its numbers went stale or met a wait (the review of the merge, finding 1)

**Severity: high.** The operator's confirmation was spent at the click, the run never
started, and nothing was offered.

**Found** by an independent review of the merge of the five fix branches (`merge-fixes`,
`ef309b3`). **D143** made `selling.eligible` ask every question of the pre-flight, and
`eligible`, asked afresh, is also what a run held its fingerprint against when it started.
Several of those questions change by themselves — a verification goes stale, Telegram's wait
begins or runs out, a sale is read from another buyer's chat — and waiting in the queue is now
an expected path: for a free connected account (**D151**), and ninety seconds at a time behind
a price pass holding the account (the audit's K). Such a run met *"The accounts changed since
you confirmed. Preview the run again."*

**Proved** (`tests/test_a_queued_run_skips_what_changed_by_itself.py`, the preview and the
click through the routes' own functions, the run through the worker's door; red first, each
on its assertion): a number that went stale in the queue — `AssertionError: the run was
refused: The accounts changed since you confirmed. Preview the run again.`; the same for a
number the preview had left out whose wait then ran out, and for a sale another buyer's chat
booked meanwhile; and a person's yes to a program's ask, after one asked-for number went
stale — `AssertionError: The accounts changed since this was asked …` (`assert 'failed' ==
'approved'`). A guard, green before and after: a number sold meanwhile still refuses the run.

**Fixed** as **D143**, amended, decides: two tiers. The **stable** tier
(`selling.STABLE_KINDS`: in inventory; in stock — not sold, held, set aside, in another sale
or locked for 2FA; not paid for by this buyer; not already offered to it) is what a queued
run's confirmed numbers are held against when it starts; the rest is each number's turn. The
click and a person's approval put the confirmed numbers on the task (`confirmed_phones`,
`run_queue.put_on_the_queue`), so the run offers those and only those
(`selling.held_to_what_was_confirmed`): a number the preview left out is listed on the console
as `not_confirmed` and never offered, whatever has changed about it. **Chosen:** a number sold,
held, set aside or offered meanwhile still refuses the run, as **B15** always did — rare, and
the stock changed under the person's word; another buyer's sale read from a record meanwhile is
skipped at the turn, as **D140**'s own text already had the pre-flight do. Either way nothing
outside the yes is offered and nothing sold is.

**Not changed.** The preview — its count, *Worth*, names and token; a dry run; the per-turn
pre-flight; a run queued before the numbers were carried, which is checked as before.

## 2026-11-18 — *Mark verified* on a refused sale left the offer *rejected* at $0 and the number set aside as spam (the review of the merge, finding 2)

**Severity: medium.** A paid sale that read paid on the Sales page read refused, at $0, on its
offer and the run's console, its run's figures still counted it as failed, and its number sat
on the frozen pile as a spam refusal.

**Found** by the review of the merge (`ef309b3`). The money audit's finding 1 made *Mark
verified* clear a refusal read before the money (`/sales/{id}/verify`), and it cleared
`rejected_at` and nothing else. A buyer's refusal after the hand-over (`refusals.apply`,
**D62**) writes three things: the sale's `rejected_at`; the offer's verdict and price —
*rejected*, $0 — and its code; and, for a number handed back as spam, the account set aside as
*frozen*. The buyer's own later credit (`reconciliation._finalize_sale`, then the record pass)
put the verdict back and took the account off the frozen pile; the person's path did neither.
And the credit had a gap of its own: a credit at the booked figure left the offer at the
refusal's $0.

**Proved** (`tests/test_mark_verified_undoes_a_refusal_as_a_credit_does.py`: a real run and
its receipt, the buyer's spam refusal and credit through the record pass; red first, each on
its assertion): *Mark verified* — `AssertionError: the offer still reads refused` (`assert
<Verdict.REJECTED: 'rejected'> is <Verdict.SOLD: 'sold'>`); the credit — `AssertionError: the
offer still reads the refusal's $0` (`assert 0 == 45`). A guard green throughout: a number a
person filed under another fate since the refusal stays where they put it.

**Fixed.** One step for both, `refusals.overrule`: the sale neither refused nor blocked; the
offer *sold*, at what the sale is worth where the refusal zeroed it, without the refusal's
code; and the account **where the refusal set it** — frozen by that offer's refusal, its last
move — sold through the record pass's own door, now `inventory.mark_sold_on_the_books`.
*Mark verified* also tells the run (`selling.follow_late_verdicts`), as the record pass does.
**D142**, amended.

**Not changed.** *Unverify*, *Unrefuse*, and what a refusal does; `sold` is still reached only
by the doors that reach it.

## 2026-11-18 — *Mark refused* promised the number was free for another buyer; a sold number stays sold (the review of the merge, finding 3)

**Severity: low.** Words: nothing was offered or sold because of them, but a person deciding
whether to mark a sale refused was told it would put the number back on sale.

**Found** by the review of the merge (`ef309b3`). The sale's dialog on the Sales page said
*"Mark it refused: … and the number is free for another buyer"*, and its confirmation *"the
number can go to another buyer"*. `refusals.refuse_by_hand` deliberately leaves the account
where it is (**D142**: *the account stays where it is*): a sold number stays `sold` — terminal,
reached only by settlement — and no run or preview offers it again. What the refusal does lift
is **D140**'s hold: a number set aside because this sale stood is no longer kept back for it,
and stays set aside until a person releases it.

**Proved** (`features/sales/refuseWords.test.mjs`, the words moved unchanged into
`refuseWords.ts` and tested as the page had them; red first): `The input was expected to not
match the regular expression /free for another buyer|can go to another buyer|is free/` and
`The input did not match the regular expression /stays where it is/`.

**Fixed.** The section beside *Mark refused* and its confirmation say what is true: the sale
stops counting as money owed and leaves the overdue list, nothing is sent or signed out, and the
number stays where it is — a sold number stays sold, one held back or set aside goes back on sale
only when a person releases it in Inventory. The route's docstring, `docs/API.md`, `WORKFLOWS`
and **D142** (amended) say the same. `sold` is not made reversible.

## 2026-11-18 — a run the queue gave an account stayed held to it after a wait (the review of the merge, finding 4)

**Severity: medium.** A run waited for one account with another free, and failed outright —
its confirmation spent at the click — if that account went into a flood-wait cooldown.

**Found** by the review of the merge (`ef309b3`). **D151** has the queue choose the account a
run left to *whichever is free* sells through, and writes it on the run's task as
`seller_phone`, *exactly as though the operator had named it* (`balancer.give_a_run_its_account`).
It stayed written there. A run put back on the queue — its account found in use
(`SellerBusyError`, the audit's K, ninety seconds at a time), Telegram's wait, a locked vault —
was then a run named to that account: `runs_waiting_for_their_account` held it back while the
account was taken, whatever else was free, and once the account went into a cooldown it was
claimed into *"… is not a connected, active account able to sell"*. **D151**'s own *Reconsider
if* had named this.

**Proved** (`tests/test_a_run_the_queue_gave_an_account_is_not_held_to_it.py`, the D151 rig and
the worker's own `_fill` and `_execute`; red first, each on its assertion): put back, then the
default account taken by another run — `AssertionError: the run waited for the account the queue
had given it, with another free` (`assert [] == [(1, '8801700000002')]`); put back, then the
default account in a cooldown — `AssertionError: the run was sent to the account the queue had
given it, in a cooldown now`. A guard green throughout: a run whose operator named the account
still waits for it.

**Fixed** (**D151**, amended): the task says the queue chose the account
(`balancer.GIVEN_BY_THE_QUEUE`), every wait in `worker._execute` gives the choice back
(`take_back_the_account_it_was_given`), the next claim chooses afresh, and only an account the
operator named is waited for.

**Not changed.** An operator's named account; how the first claim chooses; how many runs the
lane admits.

## 2026-11-18 — the nightly pass named every number D140 set aside on purpose, and told the person to leave it so (the review of the merge, finding 5)

**Severity: low.** A money finding that could not clear: every number held back on purpose
was named again each night, for as long as its sale stood, and buried the ones that needed a
person.

**Found** by the review of the merge (`ef309b3`). **D140**'s import takes in a number a buyer
already has and sets it aside — `quarantined`, no fate — and the nightly pass names an account
that is not `sold` while a sale stands for its number (`consistency`,
`unsold_with_a_standing_sale`). Those are the same numbers, and the finding's own advice was
*"otherwise it is the buyer's — leave it set aside"*.

**Proved** (`tests/test_the_nightly_pass_leaves_a_number_set_aside_on_purpose.py`, the D140
import rig; red first): `AssertionError: the nightly pass named a number set aside on purpose`
(`assert '19998887771' not in ['19998887771']`). Two guards green throughout: one released
while the sale stands is still named, and so is one filed under a fate.

**Fixed.** A number set aside with no fate is left out — the state the import leaves it in and
the advice asks for; a fated row (dead, frozen: a statement a standing sale contradicts) and a
row back in stock are still named. The advice now says *set it aside in Inventory with no fate,
as an import does* rather than *leave it set aside*, and no longer calls the number free once
the sale is refused (finding 3). **D140**, amended.

## 2026-11-18 — the reason on a number held back named the oldest open receipt, not the newest hand-over (the review of the merge, finding 6)

**Severity: low.** Nothing was offered because of it; the reason an import writes on a number
it sets aside (**D140**), and its note, could name a buyer the number had moved on from.

**Found** by the review of the merge (`ef309b3`). `ledger.sold_before` says *"The newest one
names the number."* Its sales were read oldest first and each later one replaced the one before;
its open receipts were read oldest first too, but kept with `setdefault` — so the **oldest**
receipt named the number, and any sale, however old, beat a receipt that came after it.

**Proved** (`tests/test_the_newest_hand_over_names_a_number_held_back.py`; red first, each on
its assertion): two open receipts — `AssertionError: the oldest receipt named the number:
handed to TG-LioN on 09 Nov 2026 and not settled (offer #1) (not offer #2; #1 is the older)`;
a receipt newer than a sale — `AssertionError: sold to TG-LioN on 09 Nov 2026 (sale #1)`
(`assert None == 1`). A guard green throughout: a sale newer than a receipt names the number.

**Fixed.** The latest of the sales and the receipts together names the number, by when each
happened. Which numbers are held back does not change — only the buyer and the date the reason
gives.

## 2026-11-18 — a refusal of a hand sale recorded after its receipt never voided the sale (the review of the merge, finding 7)

`refusals.about_an_earlier_hand_over` measured from the sale's offer's `queued_at`, which for an offer written after its hand-over (a hand sale recorded without the drawer, an offer rebuilt from the chat) is later than the receipt TG GET edits its refusal over; such an offer is now judged by the offer the record matched the refusal to (`tests/test_a_refusal_of_a_hand_over_recorded_later_voids_its_sale.py`, red first: `AssertionError: the buyer's refusal of this hand-over was taken for an earlier one's`, `assert None is not None`).

## 2026-11-18 — the sell lane's cap could pass the accounts there were to carry the runs (the review of the merge, finding 8)

`balancer.admit` capped `sell_run` at `free + running`, reckoning every run going holds an account; a run let through with none, and the guess of one free account when the read of who is mid-run fails, let a second run in for the one account the first would take — the cap is now never more than the accounts able to sell plus any held mid-run (`tests/test_the_sell_lane_never_admits_more_runs_than_accounts.py`, red first: `AssertionError: a second run was admitted for one account: cap 2` and `AssertionError: a second run was admitted on a guess: cap 2`).
## 2026-11-18 — every verification of a NodeMaven account dialled NodeMaven with the password *placeholder*, because no NodeMaven account was connected (the 81-account import)

**Severity: high.** Dozens of failed logins on a provider's books from the operator's own
address — the pattern a provider rate-limits or blocks — and 49 accounts filed *unreachable* in
the provider's raw HTTP text, with nothing on them saying what to do.

**What happened** (the operator's PC, counts only). 81 accounts were imported from a
registration tool's folder. Each file's `proxy` carries a placeholder where the password goes —
`KOOKEEY_AUTHPWD-…` on 32 Kookeey exits, `NODEMAVEN_PROXYPWD` on 49 NodeMaven ones — for the app
to fill in from the proxy account connected on *Connects → Proxy*. Kookeey was connected and its
32 verified. NodeMaven was not; the preview said so (*"49 accounts dial through NodeMaven, which
is not connected here … every dial through it is refused"*). It was not refused:
`proxies.resolve_password` handed a placeholder back unchanged when nothing could fill it in,
"so the failure stays visible" — and it was visible as `407 Proxy Authentication Required /
Basic realm="Invalid credentials"` from NodeMaven, for every verification, its in-place retry,
the preview's probe and the post-import exit check. The proxy check then wrote `auth_failed`
and called each exit dead.

**Proved** (`tests/test_nothing_dials_a_provider_with_a_placeholder.py`, 25 red first, each on
its assertion; the socket and both gateways are doubles that record): `AssertionError: the
placeholder was handed back to be dialled: 'NODEMAVEN_PROXYPWD'`; `AssertionError: the provider
was dialled with its placeholder` for a verification (both providers), a verification task, the
proxy check (`check_one`, `check_ids`, `check_all`, both providers), the import preview, the
*Test* button and the probe itself; `assert ['526862462272'] == []` for the account's own
connection; `AssertionError: a fresh exit probed the provider with its placeholder`;
`AssertionError: the run dialled the provider with its placeholder`; `AssertionError: an exit
nothing can dial read as ready`; `DID NOT RAISE` for the login-code reader, the sign-out of other
devices, a hand sale's sign-out (it signed out) and TG Lab's bridge (it opened);
`AssertionError: a Telegram client was built to dial a placeholder` and `DID NOT RAISE
TelegramError` for the two gateways. Seven guards green before and after: with the account
connected the placeholder is filled in and dialled — verification and check, both providers —
the environment's Kookeey pass still fills it in, an import still takes the pair in, and the fake
gateway still dials a real password.

**Fixed** — refused at the one place every dial resolves its credential.

- `proxies.resolve_password` raises `ProxyAccountMissing` (`domain/errors.py`, a `NoExitError`
  with its own code `proxy.account_not_connected` and the `provider`) instead of returning a
  placeholder: *"This account's proxy is NodeMaven, and no NodeMaven account is connected here.
  Connect it on Connects → Proxy and it is checked again."* An account connected but without a
  password this app can open is told so in words that do not deny the connection; one connected
  behind a shut vault gets the vault's own `LockedError`.
- **A verification** answers before the lease, the dial and its retry
  (`verification._waits_for_proxy_account`): `verify_result = unreachable`, never dead,
  liveness and availability untouched, the words on the row's history
  (`account.proxy_account_missing`) — and **no attempt spent**: the unreachable streak is ended,
  not extended, so the ladder neither counts it nor queues it, and a week of misses that were the
  provider turning a placeholder away is not proposed dead. Connecting the account is what asks
  again (the next entry).
- **The proxy check** answers `not_connected` in the same words without dialling, at health
  `unknown` — not dead, so it no longer trips the breaker; readiness's *Exit* line and the bell
  (`exits_wait_for_<provider>`) say what it waits for instead of *unlock the app*.
- **Every other dial** meets the same refusal before connecting: the run, the login-code reader,
  both sign-outs, a clear, the cloud-password reset, a chat scan (`build_credential`), TG Lab's
  bridge, *Fresh exit* and the ladder that queues it (`reproxy`), the import preview and the
  *Test* button. A task that meets it is an answer, not three failures (the worker's
  `NoExitError` path).
- **A second lock**: the probe and both gateways refuse a placeholder they are handed
  (`domain.sidecar.placeholder_provider`, `gateway.refuse_placeholder`).
- **Keeping is not dialling**: the importer and `proxy-refresh` store the placeholder when it
  cannot be filled in (`proxies.storable_value`), so a pair is taken in either way.

**Left as it is.** An import's own verify that answers *unreachable* still queues its one
`reproxy_and_verify` (the worker's `retry_unreachable`, which this branch may not touch); that
task now answers in the same words without a dial. The 12-hourly verification sweep still asks
such an account when its proof is stale — it is off by default, and each ask is answered
without a dial.

## 2026-11-18 — connecting NodeMaven re-checked none of the accounts it had been missing for (the 81-account import, continued)

**Severity: medium.** After the entry above, connecting NodeMaven is what makes its 49 stranded
accounts dialable — and nothing then asked them again, so they read *unreachable* until somebody
verified each by hand or a sweep that is off by default came round.

**What happened.** `proxy_provider.unreachable_accounts` selected Kookeey's exits alone
(`func.lower(Proxy.host).like("%kookeey%")`), so `reverify` — *Verify them now*, the connect
dialog's last step — queued Kookeey's stranded accounts whichever account had been connected; the
NodeMaven card's `unreachable_accounts` was a literal `0`, and the dialog hid the button for
NodeMaven. And it was only a button: a connect asked nothing by itself.

**Proved** (`tests/test_connecting_a_proxy_account_checks_its_accounts_again.py`, seven red
first, each on its assertion): `AssertionError: connecting NodeMaven checked nothing it was missing
for` and the same for Kookeey; `AssertionError: the button can only check Kookeey's accounts
again` (the button, the same door, the refusal) and `…the route can only…`; `assert 0 == 2` (the
NodeMaven card's count). A guard green before and after: a NodeMaven connect whose gateway refused
the password queues nothing. The dialog's words, `recheckWords.test.mjs`, red first: `the dialog
has no words for waitingWords` and `…recheckedWords`.

**Fixed.** `unreachable_accounts(session, provider)` and `reverify(session, actor=…, provider=…)`
are each provider's own — a NodeMaven connect leaves Kookeey's accounts alone, and the other way
round. **A connect asks by itself**: Kookeey's once the gateway accepts its identity, NodeMaven's
once a gateway door has carried a dial with its login (not when the doors refused it — every
verification would then be a failed login at NodeMaven); the answer carries what it queued
(`reverified`). The button asks for the vendor just connected (`POST
/proxy-provider/reverify?provider=nodemaven`; Kookeey when none is named). Through the same door
as before (`inventory.refuse_dial`), and a number already being verified is not queued twice. A
provider that cannot fill an exit in here is refused (`proxy_provider.not_connected`), nothing
queued. The card counts each provider's own, and the dialog's last step names the vendor:
*"49 NodeMaven accounts are being checked again · Inventory shows each verdict"*.

## 2026-11-18 — *Fresh exit* kept exits that could not carry Telegram, and named Kookeey for every account

Its first question (review T1) was a TCP connect to `api.telegram.org` — the Bot API's web front — which reached two Kookeey exits in about 370 ms while they closed every connection to the accounts' data centres, so both were kept and missed every verification; and its *no fresh exit* / *auth_failed* words said *kookeey* for a NodeMaven account too. Now `reproxy` asks the gateway (`exit_carries_telegram`): a plain `req_pq_multi` → `res_pq` to the account's own data centre through the exit; a closed line, web page, reset (`[WinError 64]`), refusal or timeout is the exit's miss and the first fresh exit that answers takes the account; the words name the account's own provider and the data centre asked; no attempt is charged; the T3 wait path asks nothing. Red first: `tests/test_a_fresh_exit_asks_the_accounts_own_data_centre.py`.

## 2026-11-18 — A refusal "rejected due to" another reason was read as nothing: the account was signed out on it

**Seen.** A live run of ten Syrian numbers to TG GET on the operator's PC. Twice the receipt —
*"Account received … Price ( 0.80 ) … verified after 1800 seconds"* — was followed three to four
seconds later, before the sign-out, by *"🚧 | The number +963… is rejected due to contact address
restrictions! 🔓 : ho4Acp"*. The parser (`_SPAM_REFUSAL`) and TG GET's and BOT - STAR's shipped
markers knew one reason only, spam, so the line was stored with no kind: the offer stayed a
receipt, **the account was signed out on a refusal** — against the owner's rule that nothing is
signed out unless the buyer confirms — and the sale read *pending $0.80*, money that will never
come, with the number never set aside. The same run's *"📵 | Number … rejected due to spam!"* was
read, refused and left signed in, as it should be. The operator saw the wrong status on the
console as well.

**Red first** (`tests/test_a_refusal_for_any_reason_is_a_refusal.py`, each on its assertion):
`AssertionError: the line was stored with no kind at all`; `assert <Verdict.UNKNOWN> is
<Verdict.REJECTED>` for both buyers' shipped markers; `AssertionError: an account the buyer refused
was signed out` (`assert ['963900000615'] == []`) in a run scripted receipt-then-refusal;
`AssertionError: the sale still reads pending: money that will never come` in the record pass; and
`AssertionError: an installation seeded before today still reads the line as nothing` for both
buyers. Guards green before and after: a spam refusal keeps its words (*refused as spam; 🔓 …*),
and the migration leaves a buyer it does not know alone.

**Fixed.** Any reason after *rejected due to* is a refusal: the parser keeps the buyer's reason
(*refused: contact address restrictions; 🔓 ho4Acp*; spam keeps *refused as spam*, which is what
files the number as spam), and TG GET and BOT - STAR seed a `rejected` marker for any reason
(`classifier.REJECTED_DUE_TO`). Migration `f3a9c2d7e1b4` adds that marker to an installation
seeded before it — added beside the others, never edited (**D11**), `rules_version` recomputed.
With the verdict `rejected`, a refusal read before the sign-out signs nothing out, and one read
after it voids the sale and sets the number aside. **The two sales of that run are corrected by
themselves**: the record pass re-reads every stored line that had no kind
(`reconciliation.reread_unparsed`), so after the update they read refused.
`test_tg_gets_full_country_is_country_full.py` now migrates to its own revision rather than the
head, since the head adds a marker of its own to TG GET.

## 2026-11-18 — Ten buyer answers in the record were read as nothing, and their numbers held for a person

**Seen.** A read of both connected accounts' chats with the buyers (24,810 lines, from
2026-08-20), grouped by shape: of the incoming lines no parser or marker read, most were price
lists, menus and withdrawals — and ten were answers that decide an offer. TG GET: *"❌ | The
number you sent is not a phone number…"* (61×), *"⚠️ | Login timeout, please try again later!"*
(8×), *"❌ Invalid number"* (6×), *"- ❌ Error, the sent number is banned"* (2×). TG-LioN:
*"✖️Code is incorrect or expired"* (11×), *"👎 Number is incorrect"* (9×), *"👎 Number is not
working"* (2×), *"🔴 Reset +… No Add"* (1×), *"✖️Password is incorrect try again"* (1×). BOT -
STAR: *"❌ The number is incorrect"*, *"- ❌ Error, the sent number is banned"*. Each classified
`unknown`, so a number the buyer had refused, or never taken, was left *held for a person*.

**Red first** (`tests/test_a_refusal_for_any_reason_is_a_refusal.py`, each line as the record
holds it): `assert <Verdict.UNKNOWN> is <Verdict.FAILED>` (and `REJECTED`, `NEEDS_2FA`) for every
one, and the migration test for each buyer seeded before today.

**Fixed.** The seed reads them: the number refused before any hand-over is `failed` (back to
stock), a banned, broken or reset account is `rejected`, a refused cloud password is
`needs_2fa`; the parser reads *Reset +… No Add* as the account gone, beside *Deleted*. Migration
`f3a9c2d7e1b4` adds them all to an installation seeded before it (added, never edited, **D11**).

## 2026-11-18 — The wait after a receipt ended at 4.5 seconds and called it sixty: a later refusal was signed out

**Seen.** In the same live run, every transcript read *"no reply within 60s"* about 4.5 seconds
after the receipt. TG GET's script ends with `await_final` (60 s), the window its verdict comes
in; it ended on the first thing the transport handed back — a repeat with nothing new — and that
answer was charged as the whole sixty seconds. The refusals of that run came 2.7 to 4.2 seconds
after the receipt and were heard; one later than about five seconds would have been signed out.

**Red first** (`tests/test_a_wait_for_the_receipt_waits_for_the_receipt.py`): TG GET's own
script, its receipt edited into a refusal ten seconds later — `AssertionError: the account was
signed out on a refusal` (`assert ['526862462272'] == []`).

**Fixed.** After a receipt the final wait listens in five-second looks, past repeats, until the
buyer's word on this number or for at most 15 seconds (`_REFUSAL_WATCH_SECONDS`, **D176**); the
transcript says how long was listened to.

## 2026-11-18 — On the server, a folder on the PC was "could not be opened", and nothing said to upload it

**Seen.** On center.sabamobela.com the operator typed the PC app's import folder (a D: path, then
one under C:\Users): *"That path could not be opened"*, twice (`import.path_invalid` in the
server's log). The copy on the server runs on Linux and cannot see the PC's folders; the upload
box on the same page was the way in.

**Red first** (`tests/test_an_import_path_on_the_server_says_to_upload.py`): `AssertionError: the
way in was not named: That path could not be opened: D:\…`.

**Fixed.** On a server a folder that cannot be opened says why and names *Choose folder* /
*Choose ZIP/files*; the Imports page there offers only the upload, with one line saying why.
On a PC nothing changed.

## 2026-11-18 — The Sold view's *Paid* counted refused sales: "Paid $15.20" with $1.60 that will never come

**Seen.** On the operator's PC after the day's runs: 22 sales on the Sold tab, footer *Quoted
$15.20 · Paid $15.20*. Two were the Syrian numbers TG GET refused (*rejected due to contact address
restrictions*, $0.80 each), still in the total, their rows reading *REFUSED* beside *$0.80*. The
Sales summary has left a refused sale's money out since the money audit that morning; the Sales
table's own *Paid* total had not either.

**Red first** (`app/web/src/features/sales/saleMoney.test.mjs`): `paidCents` / `paidTotal` did not
exist.

**Fixed.** One rule, `paidCents`: a refused sale (`rejected_at` set) stays a row, its figure struck
through with a tooltip, and its money leaves the total — the Sold view's column and footer, and the
Sales table's column. *Quoted* is unchanged: it is what was advertised.

## 2026-11-18 — An empty state in an inventory link was a 500, every twenty seconds

**Seen.** `/inventory?availability=&q=416`, a link typed by hand while following a run, sent
`availability=''` to `GET /accounts`. The database refused it (*LookupError: '' is not among the
defined enum values*): `api.unhandled` in the log every twenty seconds while the page re-asked, and
*Inventory could not be loaded* on screen. `liveness` and `disposition` took the same road.

**Red first** (`tests/test_a_blank_state_in_an_inventory_link_is_no_filter.py`): the operator's
link raised the `LookupError`.

**Fixed.** A blank is no filter; a value that is not a state is a 422 that names the real ones.

## 2026-11-18 — A price pass on the second account asked buyers that account had never talked to

**Seen.** At 05:16, while a run to TG-LioN held the default account, the hourly pass fell back to
the second one (**D74**) and asked all four buyers through it: `price_sync.ask_failed` for BOT - STAR
(*"Could not find the input entity for PeerUser(…)"* — no chat with it, so no access hash for its
id), `price_sync.miniapp_failed` for NewOne (`referral_required` — not registered with their app),
and a red row on Sync runs. The default account had read all four at 02:33.

**Red first** (`tests/test_a_price_pass_on_the_second_account_asks_only_its_buyers.py`): the
fallback asked the buyer only the first account knows; an app that does not know the account was
an error.

**Fixed** (**D177**). A fallback pass asks only the buyers its account has an observed route to —
the books pass's rule — and reads `referral_required` there as *not asked*. A skipped buyer is
asked through the first account on the next pass. The first account asks every buyer as before;
with no route known anywhere nothing changes; through the first account `referral_required` is
still an error.

## 2026-11-18 — A chat scan that found its account busy was written down as failed

**Seen.** At 05:18:47, during a run: `ERROR conversation_scan.failed … is being used by something
else right now. It will be tried again.` The worker deferred the scan (`task.deferred_busy`) and it
ran moments later — but the scan row read *failed*, and the log had an ERROR for a wait.

**Red first** (`tests/test_a_seller_scan_that_finds_its_account_busy_waits.py`): the scan was
*failed* and the error logged.

**Fixed.** A busy account puts the scan back in the queue (*pending*) and logs at info; the worker
defers it as before. A real failure is still a failure.

## 2026-11-18 — *Keep asking about accounts Telegram could not be reached for* did nothing from 2026-10-18: the ladder was off whatever it said (D175)

**Severity: medium.** A switch on the settings page that was a lie either way. On, no stuck
account was asked again and the ladder's one proposal (**D88**) never came: a broken exit stayed
broken until a person pressed *Try a fresh exit* or *Change proxy*. Off, there was nothing to stop.

**Found** reading the scheduler for the owner's decision of 2026-11-18 (**D175**). On 2026-10-18
(`c50751c`) `jobs.AUTO_DISABLED_JOBS` switched off the four jobs that check accounts and proxies
by themselves, the ladder among them: `jobs.enabled("unreachable_sweep")` answered `False`
whatever `retry_unreachable_accounts` said, so `due()` never offered it, `rearm_vault_jobs` never
made it due when the vault opened, and every start took any pass still queued out of the queue.
App settings → Workers kept the switch, on by default, with a description of a ladder that did
not run; WORKFLOWS §3, UI-UX §4.7 and **D88** described it running.

**Red first** — `tests/test_the_unreachable_ladder_follows_its_switch.py`, six of its eight
tests red on the old code, each on its assertion: `AssertionError: the switch reads on, so the
ladder runs` (`assert False is True`); `AssertionError: a new installation has never run it, so
it is due`; opening the vault made it due nowhere (`assert 'unreachable_sweep' in [...]`); a pass
queued before a restart was withdrawn by the start, `AssertionError: withdrawn at the start:
Automated background health check disabled; operator handles manually from UI.` (`assert
<TaskState.DEAD: 'dead'> is <TaskState.PENDING: 'pending'>`); and the pin on the three that stay
off, twice, `Extra items in the left set: 'unreachable_sweep'`. Two guards green before and
after: a queued pass is withdrawn at a start while the switch is off, and the pass and the dials
it queues each have their lane.

**The fix (D175).** `unreachable_sweep` leaves `AUTO_DISABLED_JOBS` and joins `jobs.SWITCHES`
under `retry_unreachable_accounts`; `unreachable.sweep` still asks the switch when it runs, so a
pass queued just before it went off queues nothing. A start withdraws the automatic checks that
are off **now** (`jobs.checks_off_now`): the three always, the ladder only while its switch is
off — so a pass queued before a restart runs after it while the switch is on. A switch that
cannot be read counts as off there, as it does in `due()`, and does not stop the start.
`rearm_vault_jobs` needed nothing: it already asked `enabled`. The lanes are as they were — the
pass in *Housekeeping*, each account's `reproxy_and_verify` in *Proving stock*.
`test_the_bell_sends_you_where_it_can_be_fixed` reads the start's bulk update by its source; its
anchor names `checks_off_now()` now.

**Not changed.** Re-checking working stock every twelve hours (`verify_sweep`), the hourly exit
probe (`check_proxies`) and the connected accounts' whoami (`seller_health`) stay off whatever
the settings say: the owner's choice of 2026-10-18, which he kept. The test pins it with every
switch on the settings page turned on, then off. §3's reason for not putting a sweep in
`SWITCHES` — a switched-off job's ageing *Last run* read as a fault — no longer holds: Settings →
Scheduled work draws a switched-off job as *off*.

## 2026-11-18 — Inventory promised *the app asks again on its own* for a month in which nothing did

**Seen.** Reading the Inventory row for **D175**'s state on the screen. A row whose last miss was
a wait Telegram named reads *Telegram wait*, then *wait over*, and its two tips said *"the app
asks again on its own"* and *"It is verified again on its own within the hour, through the exit
it has"*.

**Cause.** What asks again is the hourly unreachable ladder, and it sat in
`jobs.AUTO_DISABLED_JOBS` from 2026-10-18 to 2026-11-18 (the entry above). For that month the
two sentences were true on no installation, and on one with the switch off they are not true
now. The words were written into the cell; nothing told the screen whether anything would ask.

**Fix.** The row carries `retry_at` — when the account's wait on the ladder is up, or null when
nothing asks by itself (`unreachable.next_try_at`, the rules `unreachable.due` reads, and a test
that holds the two to the same accounts). The cell's words are one module
(`features/inventory/stuckWords.ts`): they promise the app only when `retry_at` says so, and
otherwise say *Verify now*. A plain *unreachable* row says when it is tried again, or that it is
not and which two buttons are a person's.

**Tests.** `tests/test_a_stuck_row_says_when_the_app_asks_again.py` (19, red first: no
`next_try_at`, no `retry_at` on the row); `stuckWords.test.mjs` (7).

## 2026-11-19 — On the server, the upload link and the push address were the container's own

**Seen.** Reading `routes/network.py` for D178, before moving API keys to a page of its own. The
page's *Copy upload link*, and the addresses a new key's dialog gives a partner, come from
`GET /system/network/info`.

**Cause.** That answer was worked out the same way everywhere: the machine's LAN address and the
app's port, or a tunnel if one was saved. On a PC that is right. On the copy at
`center.sabamobela.com` the machine is a container, so the answer was an address on Docker's own
network (`http://172.x.x.x:8765/upload`), which nobody outside the server can reach. The route
also asked the *Network Diagnostics* device permission, a Windows setting the server has no
screen for.

**Fix.** On a server the answer is the site's own public address (`settings.public_url`): the
upload link, the push address, no LAN and no tunnel (`network._on_a_server`). A tunnel is
refused there in one sentence (`pc_only("A tunnel")`), and its panel is left off the page.

**Tests.** `tests/test_the_windows_parts_on_a_server.py`:
`test_on_a_server_the_network_answer_is_the_sites_own_address`, and the tunnel's three routes
among the parts refused.

## 2026-11-19 — D178's first commit would have left a new person at *Choose a PIN* for good (caught before any deploy)

**Seen.** By the whole check on the server, minutes after `f83abe5` was pushed to `dev`: three
tests red.

**Cause.** The owner asked for the screen lock to go from the website. The commit refused
locking and choosing a PIN on a server, and hid the controls. It did not touch the two rules
that make a PIN more than a control: a person with no PIN chooses one before the app opens
(D113), and a sign-in ends on the lock screen for a person who has one (§217). So on a server a
new person would have been sent to a step the server refused, and everybody with a PIN would
still have met the curtain after every sign-in.

**Fix.** On a server a sign-in never draws the curtain (`auth._complete_login`), and the gate never
sends anybody to choose a PIN (`gateFace.ts`, read from `on_a_server`). The notice about
programs waiting for an answer leads to `/api-keys`, where they are listed now.

**Tests.** `test_on_a_server_no_pin_stands_after_the_hand_off`,
`test_what_asks_for_a_password_says_to_sign_in_on_the_form_once` (rewritten: the newcomer is in
the app at once), `test_on_a_server_a_sign_in_never_ends_on_the_lock_screen`, and
`gateFace.test.mjs`.

## 2026-11-19 — The installed app forgot the theme, the folded rail and every table's columns each time it was opened

**Seen.** Reading `desktop/main.cjs` before building the installer (D180). Not reported: the
installer has had few users, and each of them would have put it down to the app.

**Cause.** The window asked the system for any free port at every start (`reservePort`, a
listen on port 0). The interface keeps what a person chose -- dark or light, the rail folded,
each table's columns and order, which notices were read, the tour already taken -- in the
browser's storage, and a browser files that under the page's address, port included. So every
start was a new address, with nothing stored under it. `start.bat` never had this: its port is
fixed.

**Fix.** `desktop/port.cjs`: the port that was free the first time is written to `desktop-port`
beside the data folder and asked for again. Only when something else holds it is another found,
and that one remembered.

**Tests.** `desktop/port.test.cjs` (six, run by `scripts/build_installer.py` before anything is
wrapped): the same port twice, a taken port left, nonsense in the file not asked for.
`tests/test_the_installer_is_built_the_same_way_twice.py` holds that the window uses it and
that every module the window asks for is among the files the installer packs.

## 2026-11-19 — In the installed app, *API reference* and a chat scan's *Download CSV* did nothing

**Seen.** The same reading. The window refused every request for a new window
(`setWindowOpenHandler(() => ({ action: "deny" }))`), which is right for other people's sites
and wrong for the app's own.

**Cause.** Two things asked for a window: *API reference* (Help, and the API keys page), and
*Download CSV* on an account's chat scan, the one export still written as `window.open` when
every other went through `downloadFile` (an anchor). In a browser the second left an empty tab
behind; in the installed app both did nothing, with no message.

**Fix.** `desktop/main.cjs`: the app's own address may open in a window of its own, with the
same guards; another site is handed to the person's own browser, as http or https only;
anything else is refused as before. The guards are set for every page as it is made
(`web-contents-created`), so a window opened later cannot be without them.
`AccountDrawer.tsx`: *Download CSV* goes through `downloadFile`.

**Tests.** `tests/test_the_installer_is_built_the_same_way_twice.py`,
`test_a_page_opens_only_what_it_is_meant_to`. **Not seen working in the installed app**: both
are behind a sign-in, and nobody's password was typed to get there. The window was seen to
start, and its server to answer.

## 2026-11-19 — The installer had Electron's icon, and its guide named a file that had not existed for a week

**Seen.** `desktop/package.json` named no icon, and there was none in the repository: the
installed app, its shortcut and its taskbar button were Electron's atom. `docs/DESKTOP_BUILD.md`
still told a person to download and run `TG-Sell-Setup-0.1.0.exe`; the installer has been
`Saba-Center-Setup-<version>.exe` since 2026-11-13 (D116).

**Fix.** `desktop/build/icon.ico`, drawn by `scripts/make_desktop_icon.py` from the mark on the
website; the guide rewritten around the one command that builds an installer on a PC.

**Tests.** The same file: the icon is the one the script draws, at every size, and the guide
does not name the old installer.

## 2026-11-19 — On the server, *Backup folder* would have taken `/tmp` and called it saved

**Seen.** Deciding what the hosted copy's Settings should keep (D179). Not done by anybody: the
live copy's table had no row for it.

**Cause.** *Backup folder* is checked when it is chosen: the folder is made and a file written
into it. On a PC that proves a second disk is there. The copy on a server is a container that
writes to its one volume and to `/tmp`, which is memory. So the only folder besides the default
that passes the check there is one whose contents are gone at the next start -- every backup
after that would have been written, counted and reported, and lost with the restart it was
meant to survive.

**Fix.** The setting is a PC's own (`pc_only`): not listed on a server, not changed there, and
its default there whatever a row says. So is *Start with Administrator rights*.

**Tests.** `tests/test_the_windows_parts_on_a_server.py`: neither is listed nor changed, by the
service or over HTTP, and a row left from before is not followed.

---

## 2026-11-29 — Price-line alerts counted delistings, zero-cent Morocco price, history FloodWait, Imports loop, hub jobs without lanes, held 2FA & duplicate offers (`a6409b33`, `11f5e43e`, `bbd2c4d5`, `7f22c555`, `380aad73`)

Summary of defects found and addressed on 2026-11-29 (full evidence in `SESSION.md`):

- **Price alerts & zero-cent prices (`a6409b33`, resolved):** Bell *Price lines that could not be read* counted delisting posts (`not_buying`) alongside `parse_failed`, and BOT-STAR Morocco was stored at `0` cents. *Fix:* bell counts `parse_failed` only; prices `<= 0` are ignored.
- **90-day buyer history FloodWait & live-run collision (`11f5e43e`, resolved):** A single Telegram `FloodWaitError` during `sync_buyer_history` failed remaining chats or stamped account `cooldown_until`; concurrent buyer access during live sell runs failed instead of deferring. *Fix:* `FloodWait` returns `wait_s` and defers cleanly without marking account cooldown; busy accounts defer (`busy`).
- **Imports scan/settle loop (`11f5e43e`, resolved):** `GET /api/v1/imports/{id}/scan` reported `done` while the background copy task was still running, causing `Maximum update depth exceeded` in `ImportsPage.tsx`. *Fix:* `importing._still_being_copied` + `runFollow.ts` hold scan status while copy runs.
- **Hub jobs without lanes & 1-minute `hub_handoff` spam (`11f5e43e`, resolved):** `hub_sync`, `hub_alerts_check`, and `hub_anchor_copy` had no registered lane in `lanes.py`, so desktop imports never reached the hub, while `hub_handoff` ran unconditionally on desktop PCs once a minute. *Fix:* wired all hub jobs into the `maintenance` lane and gated them with `jobs.ONLY_WHERE` + `_has_a_turn`; enforced via `tests/test_every_task_kind_has_a_lane.py`.
- **`reveal_secret` AAD mismatch & held 2FA blocking runs (`bbd2c4d5`, resolved):** Held cloud passwords (`twofa_held`) were treated as ready until buyers asked for 2FA mid-run, and `reveal_secret` mismatched AAD `"twofa"` vs `"twofa_password"`. *Fix:* fixed `reveal_secret` AAD fallback, added `remove_cloud_password` + `twofa_held` readiness/pre-flight guard + wrong-password fallback to 7-day reset + drawer **Remove 2FA** button.
- **Cross-computer duplicate offers (`bbd2c4d5`, resolved):** Multiple PCs sharing the hub could offer the same number independently (`Number already exists`). *Fix:* hub `offer_marks` (`h014`) + local `hub_offer_marks` cache (`a8c4e9f1b2d3`) + `offered_elsewhere`/`sold_elsewhere` readiness & preview/pre-flight stops.
- **Accidental deletion of `tests/` (`7a810199`, resolved in `7f22c555`):** Restored all 292 files under `tests/` and fixed hub-off delivery expectation.
- **CI test skip (`380aad73`, 2026-11-29) — open when this was written, RESOLVED that afternoon (`a648b248`, the next entry):** `.github/workflows/ci.yml` and `deploy/ci-on-server.sh` skipped Python `pytest`, `postgres:18`, `nsis`, `ruff` on `tests/`, and `client-desktop` unit tests to unblock server deploys. Tracked in `todo.md §29` to restore.

---

## 2026-11-29 (afternoon) — the gate's tests back, and what had gone in while they were out (0.2.4)

`380aad73` took the server's tests out of the release gate at 09:50; `bbd2c4d5`, `734ade45`,
`56f83cf1` and four dependency updates were merged after it. The suite, run whole on a PC that
afternoon, failed 13 times in 2,890. Each is fixed, and the gate runs the tests again.

- **RESOLVED — the release gate ran no server tests (`380aad73`).** Reverted whole: `pytest`,
  the hub's PostgreSQL, NSIS, `ruff` over `tests/` and the clients' app's unit tests are back in
  `ci.yml` and `deploy/ci-on-server.sh`. What had made the gate fail was mine: `11f5e43e` was
  pushed before its own full run had finished, and five tests still held what `hub_mode`
  answered before it.
- **The reset and the removal of a cloud password refused themselves at verification.** Both
  are queued by the verification that finds the password, and both first ask whether another
  task is queued or running for the account: the verification asking *is* one. So nothing was
  queued until the hourly sweep, and the row read *found at verification; a reset is already
  queued* over no reset at all (fifty rows on the owner's PC that morning). The same from
  inside a removal whose password Telegram refuses: the seven-day reset it falls back to was
  refused by the removal asking for it. *Fix:* the task asking is not *another*
  (`cloud_password._another_task`, by `worker.current_task_id`); the note says the check's own
  reason. `tests/test_a_held_cloud_password_is_removed_before_the_number_is_sold.py` — the
  first tests the held-password removal of `bbd2c4d5` has.
- **A new Telegram call with no place in the table of calls.** `remove_cloud_password` was not
  in `tests/test_every_call_after_the_connect_has_a_time_limit.py`, which fails for a call it
  does not list. It has a deadline on both of its questions, and is listed.
- **The Assistant's old half.** The page streams its answer since `734ade45`; `api.aiAsk` had no
  caller and `POST /ai/ask` no screen. The method is gone, and the route says whose it is
  (`api/callers.py`, *kept*).
- **Inventory's export is a screen's.** Its footer exports the list on screen, so
  `GET /accounts/export.csv` came off the list of routes no screen calls.
- **The bell's Inventory filter.** `?has_2fa=` is read in `inventoryFilters.ts` since the
  filters moved into the column headers; the test that holds a notice's link to a filter the
  page reads looked in the page alone.
- **Electron's install-script pin.** Dependabot moved the lock to 45.5.0 and `allowScripts`
  still named 45.4.1, an approval of nothing.
- **Two that only a Windows virtualenv shows (`todo.md` §28), both closed.** The lock tests read
  the launcher's pid from `Popen` where the server's own was meant: the stand-in server says its
  pid now. `deploy/release.sh` looked for a Python on PATH and never in `.venv`.

---

## 2026-11-29 (evening) — a delivery key with no client, found by the sender after choosing 618 accounts (D252)

Reported by the owner on center.sabamobela.com, signed in as an Admin: `/upload`, key
`tgs_9c8615fe796f_…`, 618 pairs (24 MB, note *Batch-01-618AC*), **Deliver accounts** →
*"This key is not tied to a client yet, so there is nobody for its files to belong to."*
The refusal is D234's and right; the path to it was the bug.

- **RESOLVED — a delivery key could be made without its client.** The client field was
  optional in the dialog and on the server, so the *Import preset* minted a key that the site
  refuses on every upload. *Fix:* where a hub is connected `POST /api-keys` with `imports.run`
  and no client is 422 `key.no_client`, and the dialog keeps *Create* off and says why.
  `tests/test_center_reads_the_hub.py::test_a_delivery_key_is_not_made_without_its_client`.
- **RESOLVED — setting a client meant pasting a UUID from another site.** *Fix:* `GET
  /api-keys/clients` (the hub's clients, never the house, named by the labels keys gave them)
  and a picker; pasting stays for a client the hub has not met, checked as an ID first.
- **RESOLVED — "needs a client: Edit" showed on every server and fixed nothing in place.** It
  showed whether or not a hub was connected. *Fix:* the server says which keys need one
  (`needs_client`); the list leads with a warning and each such row has *Set client*, one step,
  the same secret.
- **RESOLVED — `/upload` checked the key only on *Deliver*, and promised Imports for a delivery
  that goes to the hub.** *Fix:* `GET /api/v1/imports/key` is asked as soon as a key is typed
  or remembered; *Deliver* stays off while it cannot deliver; the done page and `finish`'s
  message say where the delivery goes (`to_the_hub`).
- **For the owner's key now:** *API keys* → *Set client* on `tgs_9c8615fe796f_…` → choose the
  client → send again with the same key. Nothing on the site was changed by this session; the
  fix ships with the next deploy of `main`. *(2026-12-22: it has shipped; center is closed since
  that day, so the step waits for the new server.)*

---

## 2026-12-22 (evening) — a new PC, a closed server, and a start that looked dead (D261)

A PC cloned from `dev` that day and started by its own `start.bat`, watched from the click to the
sign-in screen: about 32 minutes. The server behind the sign-in was closed over a bill the same
day. Nine defects, each found on that PC or in what was built to mend the one before it.

- **RESOLVED — nobody could sign in on a new PC while the sign-in server was closed.** D115's
  seven days are for somebody who signed in on that PC before; on a new one the screen said *the
  sign-in server cannot be reached* and there was no way on. *Fix:* local mode (**D261**): a PC
  started from source checks its own sign-ins while the server gives no answer.
  `tests/test_local_mode_while_the_sign_in_server_is_closed.py`.
- **RESOLVED — a first start said "starting project very soon" and then nothing, for most of
  half an hour.** Every long step ran with its output thrown away. The window looked dead and
  was clicked to see whether it was. *Fix:* each long step runs under `app.server.launch_step`:
  what it is doing, how long that usually takes, the time counted, its newest line, a log in
  `%TEMP%`, and the end of that log when it fails.
  `tests/test_a_long_start_shows_it_is_alive.py`.
- **RESOLVED — a click in the window stopped the start, with no word of it.** A console window
  holds every program that writes to it while something in it is selected (the title read
  *Select npm ci*), until Esc or Enter. *Fix:* the long steps, the tools' download and the app
  switch that off for as long as they run (`app/server/console.py`), and put it back. `cmd.exe`
  puts the mode back after every program it runs, so the batch file cannot do it once for all.
- **RESOLVED — a start closed half-way could never start again.** It left `.venv` with a Python
  and no pip: every later start said *check your internet connection* and stopped at `No module
  named sqlalchemy`. Reproduced on a scratch copy. *Fix:* `:install_deps` asks the environment
  for its pip first and `:remake_venv` makes it again, with another Python than its own.
  Besides: an environment that works is used without the search for Python, which cost about
  twenty seconds on every start. `tests/test_a_start_that_was_cut_short_is_mended.py`.
- **RESOLVED — an update while the app ran left its window running the new file from the old
  place.** `cmd.exe` reads a batch file as it goes, by a byte offset it remembers. With today's
  lines and the real `cmd.exe`, a window whose file was replaced under it ran thousands of lines
  it was never meant to when the app stopped. *Fix:* `:ready` and the serve line are one
  statement each, read whole before the app starts. Found on the way: `call :engine & exit /b`
  ends the file with 0 whatever the app's code was; `call exit /b %%errorlevel%%` keeps it (20
  forms tried against the real `cmd.exe`). Same test file, with 0, 3 and -65536.
- **RESOLVED — another program on port 8765 was taken for the app.** Seen live: a small web
  server of another program held the port for a few minutes; `start.bat status` said *Saba Center
  is running*, and a click would have opened the app's window onto that program's page. *Fix:* a
  listener that gives the health route an HTTP answer of its own is another program
  (`:whose_port`), said so by name and process id, and nothing is opened or stopped.
  `tests/test_another_program_on_the_apps_port_is_not_the_app.py`.
- **RESOLVED — a start with standard rights could not install after one as Administrator.**
  Found by running the new `start.bat` on a fresh copy without the Administrator prompt: it
  stopped after sixteen seconds at `[Errno 13] Permission denied` on a file in pip's own cache.
  The PC's first start had run as Administrator and built the one package with no ready-made
  build (`pyaes`); pip keeps such a build in the user's cache with rights for administrators
  only. *Fix:* that failure, and no other, is tried once more with `--no-cache-dir`
  (`launch_step --again-if`), in one line of the window, and both tries are kept in the log.
  The scratch copy then installed in 2:55 and started. Six tests in
  `tests/test_a_long_start_shows_it_is_alive.py`.
- **RESOLVED — a token made in local mode could have been shown to the sign-in server.** D261
  said *never*; the five-minute check kept that, and six other calls did not (signing out, the
  update check and its download, the connections from center, `/me`). A test asking each of the
  seven showed the stand-in server receiving it. *Fix:* the rule stands where a token leaves
  from (`infra/center._theirs`): with local mode over, one of this PC's own making is refused
  there as `LOCAL_MODE_ENDED`, whoever asks.
  `tests/test_local_mode_while_the_sign_in_server_is_closed.py`.
- **RESOLVED — after a sign-in in local mode the setup said *Looking for the Telegram and proxy
  accounts you connected on center…* for as long as it was left open.** Seen in a browser on
  the scratch copy. Center is the server that is closed. *Fix:* in local mode the panel says
  that nothing can be brought from center now and to connect the accounts on this PC, and does
  not offer *Check center again* (`features/profile/fromCenterLead.ts`, six tests beside it).
- **OPEN, small — a program on the port that speaks no HTTP** is still taken for the app
  starting, and the first question to the health route has no time limit (`todo.md` §41).
  *2026-12-26:* both questions have five seconds now, so the window no longer hangs on such a program.
- **OPEN, by its nature — a window opened by a `start.bat` older than today's** still reads the
  new file from the old place, once. Nothing in the new file can reach back into it.
- **NOT OURS, seen again —** `tests/test_stored_paths_follow_the_renamed_data_folder.py::
  test_the_old_folder_is_matched_as_windows_matches_it` fails on this PC on the untouched code as
  well (a path compared by its letters' case); it is the one failure the records name for another
  PC on 2026-12-09.

---

## 2026-12-23 — a number a buyer has was dialled by *Verify*, and a slash read as a letter's case

Found on 2026-12-22 in the log of a real import on the owner's PC, and by reading the one test
that had been red on this PC and another since 2026-12-09.

- **RESOLVED, high — *Verify* dialled numbers a buyer already has (D140).** The import took in
  338 accounts at 15:10 UTC and held 117 back, undialled, as D140 decides. All 117 were
  dialled between 17:19 and 17:25: Telegram answered *no longer knows this session* for 113,
  and 4 were not reached. No harm is seen this time, because a key that is already gone can end
  nobody's session; one that still worked could have ended the buyer's. (The log masks the
  numbers, so the counts are of masked numbers, and it does not name the button. The timing and
  the tasks are those of *Verify* over a selection.) *Cause:* the import's scan asks the books
  (`importing.held_back_by_a_sale`); the door behind *Verify now*, *Fresh exit* and *Change
  proxy* (`inventory.refuse_dial`) read the row alone, where such a number is *set aside* like
  any other. *Fresh exit · N* acts on a query with no door behind it
  (`inventory.fresh_exit_can_reach`) and had the same hole. *Fix:*
  `inventory.refuse_a_buyers_number`, asked by that door and restated in that query: 409
  `account.sold_before`, naming the buyer and the date. A sale marked refused, or a release by
  hand, lets the number go as D140 says.
  `tests/test_verify_does_not_dial_a_number_a_buyer_has.py` (23 tests; the 7 that
  press a door are red on the old code; each of the fix's twelve conditions was taken out in turn
  on a scratch copy, and each time a test failed).
- **RESOLVED, low — a stored path written with `/` was not followed to the renamed data folder on
  Windows.** `data_folder._moved` compared the old folder's letters without regard to case and its
  separators exactly, so `C:/Users/…/TG Sell Automations/backups` was not *under*
  `C:\Users\…\TG Sell Automations`. The entry of 2026-12-22 (evening), and *Where this stands*,
  called this *a path compared by its letters' case* and NOT OURS. Both were wrong: the case was
  handled, the separator was not, and the fault was the code's. Linux never showed it, because
  both paths have `/` there. No row the app writes itself is known to have had it (imports and
  the *Backup folder* are written with Windows' own separator). *Fix:* both sides are compared in
  one spelling, and what is stored keeps the rest of the path as it was written. Thirteen tests
  more in `tests/test_stored_paths_follow_the_renamed_data_folder.py`, twelve of them with
  Windows' own spellings given as text, so that a Linux run asks them too.
- **RESOLVED, high — seven other ways still dialled a number a buyer has.** Measured on scratch
  data with the first fix in place, for a sale and for an open receipt alike. *Sign out other
  devices* and *Clear all data* ran to their end against the in-memory Telegram, and both end the
  other devices, the buyer's own sign-in among them: their guard, `possession.with_a_buyer`, knew
  *offered* and *held*, not *set aside*. *Read login code*, *Scan conversations again* and the
  frozen recheck were queued. By themselves, the hourly retry took such a number once it was filed
  *Dead* while unreachable, and the nightly pass once it was *Dead* and *alive*. *Fix:* the
  refusal is where every dial of a stock account is built (`verification.build_credential`, which
  raises `BuyersNumberError`), so a task queued before the hold opens nothing either, and ends as
  an answer instead of three failures. The doors say it earlier, with the buyer's name, and the
  two passes leave the number out. One dial still goes through, the sign-out that ends the buyer's
  own sale (`ends_the_sale`, `settlement`). `tests/test_no_door_dials_a_number_a_buyer_has.py`
  (75 tests with the next entry's; 42 of the first 44 red on the old code).
- **RESOLVED, high — what a review of that fix found before it was committed.** 30 of 32 new tests
  red on it.
  - *The end of a waiting period put the number back on sale.* The hourly pass
    (`possession.sweep`) released a set-aside number whose date had come and queued its *Verify*, or
    the sign-out of its other devices; on sale, the guard no longer asked about it. The pass leaves
    it where it is. A cloud-password reset due on such a number was queued every hour; it is
    refused, and the hourly reset passes leave the number out.
  - *Only a set-aside number was asked about.* One never verified, held for its sign-out, or locked
    behind a password was dialled. The books are asked about those too (`inventory.who_has_it`).
    A held one can still be given a new exit: its sign-out needs one that works.
  - *TG Lab opened it.* Telegram Portable or the Android one, signed in, connects as the number the
    moment it starts. Refused, and for a sold number too.
  - *A fresh exit queued before the hold* still looked for a new exit for it. It looks for none.
  - *The question was slow.* Its first form looked through all messages once per message: 8.6
    seconds for the count behind *Fresh exit · N*, which Inventory asks for every few seconds (1,500
    accounts and 20,000 messages, made up). It reads them once now: 0.3 seconds, on a busy PC.
    Never in a running app.
- **RESOLVED later the same day (the next entry), medium — a number that is for sale is not asked about.** A run dials what is for sale, and a
  person's release puts a number there, so the guard leaves that state alone. So a number that was
  in stock and *sellable* before its receipt was read is dialled, and can be offered to another
  buyer: the run's own check reads sales, not receipts (`sold_before(..., receipts=False)`).
  `todo.md` §44; it waits for the owner's word.
- **Two of the three RESOLVED later the same day (the next entry), low — three smaller ones from the same review.** No index serves *which buyer has this
  number* (about 0.1 seconds a question over 20,000 messages); one is a migration of the live
  database. `price_sync` does not close an account whose *who are you* raises, so it reads *in use*
  until a restart (older than this change). A set-aside number whose own sale still owes a sign-out
  and has no exit can only be released by hand.

**Found in the owner's imports of 2026-12-22 and 23, from the log (numbers masked) and the code.
The two high ones are fixed, the other two are open.**

- **RESOLVED, high — a receipt known only from a buyer's chat held no number back (D140).** The
  hold asked for a sale, or an offer with `handover_ack_at`. Only a selling run writes that moment
  (`selling.py`); a receipt read back from the chat (`reconciliation._apply`, *received*) makes a
  settled offer without it. Measured on scratch data with TG GET's own words: *Account
  received*, and *Account received* then *Please wait 24 hours*, both left `ledger.sold_before`
  empty, and the number was imported as ordinary stock with one dial queued. A new PC, whose books
  are rebuilt from the chats, is where it shows. *Fix:* `ledger.sold_before` also reads the
  buyer's newest word about the number in its own chat: it took it, waits for it or paid for it,
  and the number is held; it refused it, and the number is free. A sale a person marked refused
  since then frees it too. The hold outlives the messages, which go when their Telegram account is
  deleted. Nothing is written for it: `handover_ack_at` on such an offer would make it owe a
  sign-out. The same conditions serve the list and the SQL (`ledger.a_buyer_has`), where they
  were written twice. `tests/test_a_receipt_read_in_the_chat_holds_the_number_back.py` (24 tests).
  **What it does not reach:** a number that is for sale already (the open entry above). In the log
  82 numbers were noted *sold before* and not held, 45 of them dialled since 23:54, and 5 of those
  signed in, which puts a number on sale. The rest are asked about before any dial. How many are such receipts and how many are refusals, which rightly hold nothing,
  the log does not say: the account's note does (*took it*, *would not verify it*, *refused it*).
- **RESOLVED, high — a connected account that Telegram had signed out went on reading
  *connected*.** Its key stopped working between 17:10 and 17:16 UTC on 2026-12-22, for a reason
  the log does not give. The price pass met *no longer knows this session's key* every minute for
  hours and still counted it as an account to try (`price_sync.no_seller_reachable`, `tried: 1`),
  which only an authorised row is. The reconnect was refused with *already connected*, for a QR
  code after it had been scanned. *Cause:* the one job that files it, `seller_health`, is off
  whatever the settings say (D175); the price pass, the books, the history and the scan each read
  *dead* and wrote it nowhere but in their own report. *Fix:* the question itself files the answer
  (`sellers.open_seller`'s `whoami`), and so does a key that Telegram refuses at the connect. The
  scan asks no such question and files it from the key's own error. A reader that never asks (a
  run, a watched hand-sale) files nothing; the prices ask every minute. A network failure still
  changes nothing, and a database that is busy does not become the reader's answer. The bell
  names the account and the way back (`seller_signed_out`), also while another account still
  works. `tests/test_a_signed_out_account_does_not_read_connected.py` (24 tests).
- **RESOLVED later the same day (the next entry), medium — the proxy check passes an exit that cannot carry Telegram.** 972 of 973 checks said
  *ok*, and dials through the same gateway failed 48 times in the two sessions, nearly all with a
  reset (`[WinError 64]`) or a web page (*HTTP 400*). `proxies.probe` asks `api.telegram.org:443`,
  not the account's data centre. The same was found on 2026-11-18 and mended for *Fresh exit*
  alone (`exit_carries_telegram`). Most of those accounts were reached on a later try.
- **RESOLVED later the same day (the next entry), low — a test asks the real internet.** `tests/test_device_permissions.py` runs the *Device
  access* page's own check (`device_permissions._v_api_access`), which opens a bare connection to
  `api.telegram.org:443`, then to `8.8.8.8`, and closes it. No account and no data. Four other
  files point a socket at `8.8.8.8` to learn this PC's own address. All pass with both blocked, but
  no test should reach a real host. Seen by running the suite with every outside connection
  written down.
- **RESOLVED later the same day (the next entry), low — a test that can fail on a busy Windows PC.**
  `test_a_server_ended_outright_leaves_nothing_that_blocks` failed once in a rerun with three test
  runs side by side, and passed in the whole suite and three times alone. From a virtualenv it
  kills the launcher, and the server behind it lives 1 to 3 ms longer (8 of 8 measured), lock
  and all. The test starts the next one inside that gap. The app is not at fault.
- **RESOLVED later the same day (the next entry), low — jobs that cannot run in local mode are queued all the same.** `hub_sync` was queued
  and skipped 76 times, about once a minute, with a warning each time, and `bring_connections` 11
  times: *nobody here is signed in with this computer's key*. Nothing breaks; the log's real
  warnings are lost among them.

## 2026-12-23 (later) — the open ones of that day: numbers for sale that a buyer has, the proxy check, local mode's log, and four small ones

- **RESOLVED, medium — a number for sale that a buyer already has was put to nobody (D140, D263).** The
  app finds them now and asks: a banner on Inventory and a notice in the bell, *Set aside* or *Keep
  for sale*. It moves none by itself, and **until somebody answers a run can still offer those known
  from a receipt or a chat**.
  `tests/test_a_number_for_sale_that_a_buyer_has_is_put_to_a_person.py` (32 tests).
- **RESOLVED, medium — the proxy check passed an exit that cannot carry Telegram.** *Cause:*
  `proxies.probe` opened a connection to `api.telegram.org`, the Bot API's web front. *Fix:* it asks a
  data centre the first question of any sign-in (`req_pq_multi`, `domain/telegram_hello.py`) and takes
  only Telegram's answer. The data centre is the one in the session of an account on that exit, or
  Telegram's first. A new verdict, `no_telegram`: the exit connects and Telegram does not answer
  through it; *degraded*, and *dead* after three in a row. A proxy account whose login was taken is
  still connected when that one exit says `no_telegram`. *Change proxy* asks the account's own data
  centre too, open since 2026-11-18 in `docs/TODO.md`. The question is held to Telethon's own bytes by a
  test. **It was not tried against the real Telegram:** the exits of the tests are a SOCKS5 server on
  this PC. `tests/test_an_exit_is_healthy_only_when_telegram_answers_through_it.py`.
- **RESOLVED, low — jobs that cannot run in local mode were queued all the same.** `hub_sync`,
  `hub_lease_renew` and `bring_connections` are not queued while local mode is on, and are due again as
  soon as the server checks the sign-ins (`jobs._the_server_is_closed`). In the log of the owner's PC,
  60 of the 122 warnings of the hour after 02:25 were these.
  `tests/test_local_mode_queues_nothing_for_the_closed_server.py`.
- **RESOLVED, low — which buyer has a number was read out of every message.** A partial index on
  `buyer_messages.event_phone` (migration `d1a6f3c8b047`). Over 40,000 made-up messages: one number
  62 ms before and 5 after, 500 numbers 108 and 28.
  `tests/test_which_buyer_has_a_number_is_found_by_an_index.py` reads SQLite's plan, not a clock.
- **RESOLVED, low — a price pass kept an account it could not ask.** `price_sync.sync_all` gives back
  every account it opened and does not use, also when *who are you* raised. It read *in use* to
  everything until a restart. `tests/test_a_price_pass_gives_back_an_account_it_could_not_ask.py`.
- **RESOLVED, low — a test asked the real internet.** Every connection and name look-up out of the PC is
  refused in `tests/conftest.py`, and the test that tried fails, with the address. The five files
  known use a stand-in now (`a_network`). **It found a sixth nobody knew of:**
  `tests/test_a_members_connections_come_from_center.py` starts the whole app with an account
  connected, and the worker's price pass asked NewOne's own website. Which of its tests it reached was
  a matter of timing: two in one run, four in the next. No worker runs in that file now.
  `tests/test_no_test_reaches_a_real_host.py`.
- **RESOLVED, low — a test that could fail on a busy Windows PC.** It waits for the server's own process
  and not only for the launcher (`tests/test_a_stale_lock_never_blocks_a_start.py`). A second one
  failed once in the full run beside the owner's import: `tests/test_a_lease_outlives_a_long_dial.py`
  gave a background thread 0.3 seconds to renew a lease. It waits for the renewal now, 15 at most.
- **RESOLVED before the commit — what a review of these found.** Each was made a failing test first.
  - *High: an answer hid what nobody had read.* A person's word was compared with the time the buyer
    wrote. A receipt written before the answer and read after it never came back, and the owner's PC
    reads its receipts after its stock. *Keep* is filed with what the row said now, and a release is
    compared with when this PC learned of the receipt.
  - *Keep for sale* did nothing for a number held by a sale, which no run offers to anybody else, and
    took its notice away. It is refused, and says to mark the sale refused.
  - *Set aside* could overwrite a run's claim made in that moment. The row is taken for the write first.
  - *A dial that never finished* was explained by Telegram's first data centre and not the account's
    own, and a silent exit held that task for six seconds (`telethon_gateway._who_stalled`).
  - *One NodeMaven address without Telegram* moved the account to the other door. The door had
    answered, so it stays.
  - *A session file with no address, or an IPv6 one,* was asked about as it stood. Telethon replaces
    both, and the check does now.
  - *A new test failed on this PC 7 times of 8:* its exit reset the line before Windows had handed
    over what it had said. The exit reads first now.
- **OPEN, medium — a backup that falls due during a long import holds every other job until the import
  ends.** Seen in the log of the owner's PC: a backup was queued at 03:26 while an import ran, and no
  other task had run by 03:50, with 14 waiting. It is the drain of `worker._fill`, which is meant
  (nothing new starts, so that the backup finds the app quiet), and its comment takes an import for
  twenty minutes at most. This one brought more than 2,000 accounts and took longer. Nothing is lost
  and a login code and a sale's sign-out still pass, but checks, prices and buyers' chats wait. A drain
  already waits for a run and does not begin under one; the same for an import is the likely mend.
  **Mended the same day (D264):** a drain does not begin under an import, and while a backup waits
  the import lane takes no new folder and the sell lane no new run. See the next entry.
- **OPEN, seen once, cause not proved — a test process ended by itself after a Windows query failed.** In
  `tests/test_the_installed_app_keeps_its_own_window.py`, beside the owner's import: *Windows fatal
  exception: code 0xc0020043* inside Python 3.12.16's own `platform.platform()` (`_wmi_query`),
  which `device_permissions.get_real_device_info` calls for the *Device access* page. That test still
  passed, and the process was gone before the next one or two ended, with nothing in Windows' event
  log. Run again, and in both full runs, it did not happen. If the app ever closes by itself when that
  page is opened, look here first: the version can be read without the query (`sys.getwindowsversion`).
  **RESOLVED 2026-12-26,** without waiting for it to be seen again: nothing asks that query now
  (`tests/test_the_windows_version_is_read_without_a_query.py`).
- **OPEN, low — a set-aside number whose own sale still owes a sign-out, and has no exit, can only be
  released by hand.** Left from the review above; a decision, not a slip.

## 2026-12-23 (D264) — the app stopped answering after 40,000 accounts were imported, and twelve folders could not be handed over together

**Seen** by the owner: more than 40,000 account files imported, then the app stuck and Inventory did
not answer. **Reproduced** not on that data, which was not at hand, but on a scratch database of 40,000
made-up accounts and 40,000 exits: every request the pages make by themselves was timed through the
app's own routes, before and after. The times are this PC's (four cores, little free memory) and are
for comparing. Each line is held by the test named in it; each test was seen to fail first, except
where the line says otherwise.

- **RESOLVED, high — past 32,766 accounts the stock's count raised an error, on every page.**
  `GET /accounts/stats` named every account in one statement (*too many SQL variables*). The footer
  asks it every 30 seconds on every page; Inventory's header and the *Ready* tab raised the same.
  *Fix:* readiness is counted by groups, in the database. 0.3 s as a service, 0.5 to 0.8 s as a request.
  `tests/test_a_large_inventory_is_counted_by_groups.py`,
  `tests/test_the_readiness_groups_know_what_the_checks_read.py`.
- **RESOLVED, high — the list of exits took 62 seconds.** `GET /proxies` asked one count for each exit:
  40,004 statements. Connects → Proxy asks it every 30 seconds, the badge on every tab of Connects
  asked it, and so did *Change proxy* on Inventory. *Check exits* dialled every exit inside one
  request. *Fix:* the accounts of the exits are counted together; the filters are the database's; the
  answer is 500 rows, the failing first, and `GET /proxies/counts` says how many there are and how
  many match; a check of more than 100 exits is queued in parts. 239 ms and 6 statements.
  `tests/test_the_list_of_exits_is_read_in_a_few_questions.py`. *This test was written and passed
  without a red run; the one-count-an-exit code was then put back, the test failed, and the fix was
  restored.*
- **RESOLVED, high — the proxy account card took 17 seconds,** 50 ms of them in the database:
  `proxy_provider.state` built every exit five times and every unreachable account three times.
  *Fix:* counted by groups. 258 ms.
  `tests/test_the_proxy_account_card_counts_its_exits_and_loads_none.py`.
- **RESOLVED, high — the bell took 2 to 9 seconds, every minute, on every page.** It built every dead
  and every untested exit in order to count them: 4 seconds, 134 ms of them in the database. *Fix:*
  the counts in one statement. 279 ms. `tests/test_the_bell_counts_the_exits_and_loads_none.py`.
- **RESOLVED, high — a page of Inventory took 1.4 to 1.9 seconds.** The list built every exit, and for
  the *Ready* tab every account; the filter panel built every account for sale. *Fix:* the page reads
  its own rows, and the sold filters are the database's. Newest first 129 ms, for sale 3 ms, ready
  6 ms, by number 24 ms; the filter panel 0.5 to 0.6 s, from 1.2.
  `tests/test_the_inventory_page_reads_its_own_page.py`,
  `tests/test_the_sold_filters_are_answered_by_the_database.py`.
- **RESOLVED, medium — the health scan asked a question for each account** when it was polled, and
  queueing it after an import took 3.7 to 5.7 seconds for 3,334 accounts (6,669 statements).
  *Fix:* read by groups; queued in one statement (0.5 s, 14 statements).
  `tests/test_the_health_scan_is_read_by_groups.py`,
  `tests/test_the_health_scan_of_a_large_import_is_queued_at_once.py`.
- **RESOLVED, medium — with 36,670 tasks waiting, one claim took 66 to 93 ms** and one pass of the
  worker 0.6 to 0.8 s: no index gave the claim its order. *Fix:* migration `e7b2c4a9d615`. 12 to 16 ms
  and 74 to 95 ms. `tests/test_a_long_queue_does_not_slow_the_claim.py`.
- **RESOLVED, medium — a pre-scan was one request for the whole folder.** Nothing said how far it
  was, closing the page did not stop it, every sidecar was opened twice, every exit was dialled and
  the answer had a row for each pair. *Fix:* asked for, then asked about (D264).
  `tests/test_a_pre_scan_of_a_large_folder_is_asked_for_and_then_asked_about.py`.
- **RESOLVED, medium — an import took one pair at a time:** 3,425.7 s for 40,000 pairs in twelve
  folders, most of it waiting for the disk. *Fix:* four pairs in hand, the rows still written one pair
  at a time; about three times as fast, measured on a smaller delivery and not on the 40,000 again.
  `tests/test_a_large_delivery_is_taken_several_pairs_at_a_time.py`.
- **RESOLVED, medium — several folders could not be handed over together.** The wizard held one
  folder and one run, and took the panel back for whatever was importing. *Fix:* a folder a line, one
  table, one request, a queue (D264). `tests/test_several_folders_are_queued_in_one_request.py`,
  `app/web/src/features/imports/manyFolders.test.mjs`, `runFollow.test.mjs`.
- **RESOLVED, medium — the report of an import built a row for each file,** and the dialog drew them
  all: 3.6 MB for 40,000. The page asks for it by itself the moment an import ends. *Fix:* 1,000 rows,
  those that need a person first, the counts of everything, the spreadsheet for the rest.
  `tests/test_the_report_of_a_large_import_answers_with_the_rows_that_fit.py`.
- **RESOLVED, medium — other statements named every account, exit or number of a set** (the sale's
  hold, the hub's offers and upload, the scrub, the unreachable sweep, a provider just connected).
  Each would have raised at the same size. *Fix:* asked in parts (`infra/db.in_parts`, 19 calls).
  `tests/test_a_question_about_many_accounts_is_asked_in_parts.py`, and the tests of each place.
- **RESOLVED, medium — a backup that fell due during a long import held every other job** (the open
  entry above; with 40,000 pairs, for the better part of an hour). *Fix:* a drain does not begin under
  an import; the next folder waits for the backup, and so does a run asked for meanwhile (the
  second half is the review's, below).
  `tests/test_a_backup_waits_for_an_import_and_holds_only_the_next_folder_and_run.py`;
  `tests/test_a_login_code_does_not_wait_for_the_backup.py` now drains under a check of exits.
- **Made and mended in this work — the scan's poll took 68 seconds** in one build of it: the new
  question had no index to answer it. Found by timing it on the scratch database before anything was
  built on it. `ix_tasks_account_kind` mends it (117 ms).
- **Made and mended in this work — `dict(result)` on a SQLAlchemy `Result`** raised *object is not
  subscriptable* in the report, and one other test failed with it. A `Result` has `.keys()`, so `dict()`
  takes it for a mapping. ruff's C416 proposes that very rewrite. `dict(result.all())`.
- **Made and mended in this work, seen in a browser — twelve folders read alike in the table.** The
  folder column cut a long path at its end, which is where one delivery differs from the next.
  *Fix:* a folder is written by its own name, with where it is under it and the whole path on
  hover (`folderParts`, `FolderName`), in the table of pre-scans and in the queue.
  `app/web/src/features/imports/manyFolders.test.mjs`.
- **Made and mended in this work, seen in a browser — a page opened again drew the review of a folder
  that was being imported.** A folder was pre-scanned and its import started; the page was left and
  opened again while it ran, and the panel read *1300 accounts ready to import · nothing copied
  yet*. The tab keeps a pre-scan to find it again, and went on keeping it after the import had
  begun. *Fix:* it keeps none once an import was started from it (`prescansKept`), so a page opened
  again follows the import. Same test file; seen again in the browser after it.
- **Made and mended in this work, found by the whole suite — the screens and the server no longer
  agreed in three places.** `POST /imports/preview` had no screen left and no entry saying whose it
  is; the client still carried `importPreview`, which nothing called; and the report's spreadsheet
  (`/imports/{id}/report.csv`) was listed as a program's while the report's own dialog now links to
  it. *Fix:* the one-request pre-scan is named as a program's in `api/callers.py`, with the reason;
  the client method is gone; the spreadsheet is off the list.
  `tests/test_the_screens_and_the_server_agree.py` (three tests failed, and pass). The tests run
  while the work was being written did not include that file: only the whole suite did.

**Found in review, the same day** (the project's `code-reviewer`, which read the whole change and
edited nothing). Each was reproduced by a test that failed first, then mended; where a line says
*open*, it was looked at and left, and `todo.md` §50 carries it.

- **RESOLVED, medium — the request that queues several folders held the database's one writer while
  it looked at each later folder.** Queuing the first folder began the request's write, and the next
  folder was looked at with it held: a `.zip` is unpacked whole there and a share is waited for, and
  every other write in the app waited for it or failed. *Fix:* every folder is looked at first, then
  they are queued. `tests/test_several_folders_are_queued_in_one_request.py`
  (`test_no_folder_is_looked_at_while_the_database_is_held`; it failed with
  `[True, False, False] == [True, True, True]`).
- **RESOLVED, medium — a backup that waited for a folder lost its turn to a run begun meanwhile.** Only
  the import lane was held. A run asked for in that wait began; the folder ended; the backup found a
  run going, under which a drain never begins, and the next folder began under that run. A backup
  could wait for hours behind folder, run, folder. *Fix:* while a backup waits for a folder, the sell
  lane takes nothing new either (`worker.HELD_WHILE_A_FOLDER_ENDS`). Under a run that is already going
  nothing is held, the folders included, and that is a decision (D264): a backup is due hourly and a
  run lasts several. `tests/test_a_backup_waits_for_an_import_and_holds_only_the_next_folder_and_run.py`
  (three tests; the file was renamed for the rule it now holds).
- **RESOLVED, medium — nothing counted the pre-scans asked for at once.** Each is a thread that waits
  its turn and an entry in memory, and a page pressed again and again, or a script, could ask for any
  number. *Fix:* fifty unfinished at most, one request's worth of folders; one more is refused with
  409 `import.too_many_prescans`. The table kept for the page holds fifty too (it held 24).
- **RESOLVED, low — a pre-scan could say it was done before its answer was there.** `done` was written
  before the report, and the page reads without the lock: a poll between the two drew a finished row
  with no numbers. *Fix:* the stage is written last.
- **RESOLVED, low — a pre-scan's answer was given without *File Read*.** Starting one asks for that
  permission; reading its answer, which is what the files say, did not. *Fix:* the answer asks too
  (403). Giving one up never asks, on purpose: it is the request to read no further.
- **RESOLVED, low — a reader of a pre-scan did not read as whoever asked.** Each reader was run in a
  copy of its own thread's context, which is empty, so who was acting and what the log lines are
  bound to did not reach the reading. *Fix:* the copy is made in the thread that asked.
  These four: `tests/test_a_pre_scan_of_a_large_folder_is_asked_for_and_then_asked_about.py`.
- **RESOLVED, medium — the table of exits put in order, and filtered, five hundred rows of forty
  thousand.** The list answers 500 rows since this work, and the table still sorted by *Accounts* and
  *Checked* in the browser and still had a filter on two columns: the largest of 500 read as the
  largest, and an exit that exists read as *no match*. A tick also stayed on a row the list no longer
  showed, and the bar acted on it. *Fix:* the column filters are gone (the search box and the tiles
  ask the database); a column sorts only when every matching row is on the screen; a tick leaves
  with its row. `app/web/src/features/profile/exitList.test.mjs`.
- **Made and mended in this work — the first mend of that left an order behind.** A heading that can
  no longer be clicked does not undo the order it was clicked into: sorted by *Accounts* over sixty
  exits, then a filter cleared, and the table went on ordering the 500 that arrived, with nothing
  left to clear it by. Found by reading the mend again before the commit. *Fix:* the panel keeps
  the order and gives the table none over a cut list (`orderOfExits`). Same test file.
- **RESOLVED, low — an import's report counted *Refused* by the page it had fetched.** 200 at most, so
  an import with more read 200 refused and too many taken in. *Fix:* the count is the server's.
- **RESOLVED, low — *Watch* left pre-scans being read with nobody to read the answer.** The panel was
  replaced and the folders went on being read, one at a time, ahead of whatever was asked next.
  *Fix:* *Watch* gives them up first.
- **RESOLVED, low — one failed question ended a pre-scan's row.** One request that did not arrive, of
  a pre-scan that takes minutes, drew the folder as failed while it was still being read. *Fix:* it
  is asked again four times, further apart each time; *not known here* and *not allowed* are final.
  Pre-scans found again on a page opened later are dropped when all are unknown, not when one is.
- **RESOLVED, low — more than fifty folders were read first and refused afterwards.** The box took any
  number, pre-scanned them all, and the request to import then refused the list. *Fix:* past fifty
  the page says so before anything is read. The page's fifty is held to the server's by a test.
- **RESOLVED, low — a group of thousands opened empty.** *Imported 38,000*, and under it *Nothing in
  this group*: the answer carries a thousand rows, the ones that need a person first. *Fix:* it says
  that none of them is among the rows shown, and where every row is.
  These five: `app/web/src/features/imports/manyFolders.test.mjs`.
- **RESOLVED, low — a pre-scan said of exits it did not name that *each row says which*,** of a folder
  most of whose rows the answer does not carry. *Fix:* it says where they are found after the import.
- **RESOLVED — a test that could not fail.** The test that two files for one number are never in hand
  together passed with the guard taken out: its two files were never side by side. A new one puts
  them side by side and slows the first; with the guard out it fails (`[1, 2] == [1, 1]`).
  `tests/test_a_large_delivery_is_taken_several_pairs_at_a_time.py`. And the test of the claim's plan
  read one SQLite's wording (`SCAN tasks`); it reads both now.
- **OPEN, low — the picker of saved exits lists 500 at most,** the failing first
  (`AccountActions.tsx`). With more saved exits than that, one is found by typing it, not by the list.
- **OPEN, low — giving a pre-scan up frees the page at once and the turn later.** While a folder is
  being listed, or a file read stalls on a share, the one-folder-at-a-time turn is held until that
  step returns. A `.zip` is also unpacked inside the request that starts its pre-scan, before there is
  anything to follow or to stop.
- **OPEN, low — an unfinished pre-scan is one for everybody.** Two tabs, or two operators, who ask
  about the same folder share it, and *Stop* in one ends the other's row. *Stop* pressed while the
  page is still sending its start requests is not acted on.
  *2026-12-26:* the second half is mended (`manyFolders.startEach`); the shared reading is left on purpose.
- **RESOLVED — comments that said more than is true,** mended in place: who writes alone during an
  import, and the check of every exit being *the hourly job*, which is switched off as a schedule.

**Seen while the work was run, and not this work's.**

- **OPEN, medium — Inventory says *Totals do not reconcile; bulk actions paused* for as long as the
  stock moves.** Seen in a browser while 3,334 pairs were imported. The page asks for the list and
  for the counts in two requests and compares them once both have landed; while an import adds
  accounts, or a health scan moves them between groups, the two are of different moments and
  disagree. It mends itself at the next answer that agrees. With a small stock that is seconds, and
  with 40,000 accounts being scanned it is most of the time. The rule is older than this work
  (`inventorySnapshot.js`). The likely mend is one answer that carries both, read in one transaction.
  **RESOLVED 2026-12-26,** that way: `tests/test_the_stock_and_its_counts_are_of_one_moment.py`.
- **OPEN, low — a queue whose folders have gone *completes* with nothing.** Seen when the files of
  ten queued folders were deleted under it: each import ended *completed*, 0 found, and History
  shows ten quiet rows. An import that finds none where its pre-scan found thousands could say so.
  **RESOLVED 2026-12-26:** a folder that has gone fails its import and is named
  (`tests/test_an_import_whose_folder_has_gone_says_so.py`).
- **NOT OURS — the live run of 40,000 made-up pairs was cut short at 5,598.** The PC's own daily
  clean-up (`C:\clean_temp.bat`, started at 19:52 and not by this work) empties the temp folder,
  and the made-up deliveries, the scratch copy and its database were in it. 1,070 pairs of the second
  folder failed with *the system cannot find the file*, and folders 3 to 12 found nothing. The
  repository was not touched. A scratch run that lasts is kept out of the temp folder since.
- **Made and mended in this work — a write that failed emptied a test file.** A script of mine opened
  `manyFolders.test.mjs` for writing with a `newline` argument Python refuses; the file was already
  cut to nothing when the error was raised, and it was not in git yet. It was put back from this
  session's own record of the edits (15 tests, as before, and the whole web suite at 518 again). A
  file is written beside the old one and moved over it since.

## 2026-12-25 — the sales CSV could not be added up, and a read-only look at the database can leave two files

Found while the export of the books was written (**D265**). The two in the sales CSV were mended the
same day, at the owner's word; the other two are open.

- **RESOLVED, medium — `GET /sales/export.csv` overstated the money.** *Reproduced* in a test, with one
  sale of every kind: the file's `paid_cents` came to 300 and the page's net to 275. *Cause:*
  `export_sales_csv` (`api/routes/sales.py`) wrote the booked figure of every sale. A correction
  (**B19**) was not in it, and a refused sale was, with no column that said so. *Fix:* `paid_cents` is
  `ledger.net_sql()`, the page's own sum, and 0 for a refused sale; `status`, `booked_cents`,
  `corrections_cents` and `rejected_at` are new, after the columns that were there.
  `tests/test_the_sales_csv_adds_up_to_the_sales_page.py`.
- **RESOLVED, medium — the same file hid a number in one column and printed it in another.** The phone
  column was masked; `raw_line`, the buyer's own sentence, carried the number in full. *Fix:*
  `phones.mask_in` hides the sale's number in the sentence too, however it is spaced, and
  `reveal=true` still gives both whole. The same test file.
- **OPEN, low — `scripts/check_vault_key.py` can leave `app.db-shm` and an empty `app.db-wal` in the
  data folder,** when it is run with the app closed. It opens the database with `mode=ro`, which did
  that in the first version of `export_books.py`, where the test saw it. Here it is inferred, not
  run. Nothing is lost by it.
  **RESOLVED 2026-12-26:** it was seen to leave them, and leaves nothing now
  (`tests/test_the_vault_key_check_leaves_nothing_behind.py`).
- **RESOLVED 2026-12-26, medium — a test fails on `dev` since the Electron update was merged (#167).**
  `tests/test_the_installer_is_built_the_same_way_twice.py::test_an_install_script_is_allowed_at_the_version_the_lock_installs`:
  the lock installs `electron` 45.8.1 and the list of allowed install scripts names 45.5.0. It fails
  the same way on a clean copy of `240d3312`, so a merge to `main` would stop at it. *Fix:* the list names 45.8.1.
  Looked at first, as the pin asks: npm's registry gives the same dependencies as for 45.5.0, no script of its
  own, and the checksum the lock has.

## 2026-12-26 — the Inventory page: a number a buyer may have went back on sale, and two wrong counts

Found by going through the page on a copy of the app with made-up accounts. Each has a test that failed
first. The whole list, with what is still open, is `todo.md` §53; the reasons are **D98**, amended twice.

- **RESOLVED, high — *Waiting* put a number a buyer may have back on sale.** Its login code had gone to a
  buyer and no answer was read. *Cause:* *Waiting* is a release with a date, and neither the click nor the
  pass that ends the wait asked about the open offer; the sale window closed the offer for *Waiting*,
  *Duplicate* and *Set aside*. *Fix:* the click asks what *Put back to sellable* asks, and a wait that ends
  unanswered puts the number in *Held* (`api/routes/accounts.py`, `services/possession.py`,
  `services/manual_sales.py`).
  `tests/test_a_wait_that_ends_does_not_sell_a_number_a_buyer_may_have.py`.
- **RESOLVED, high — two background jobs did the same with nobody asked:** the daily check of numbers filed
  dead or banned, and the cloud-password removal and reset. *Cause:* every automatic way back into stock
  ends in one check of the account, and that check asked Telegram only. *Fix:* it asks about the open offer
  too, and the password jobs ask again when their turn comes (`services/verification.py`,
  `services/cloud_password.py`).
  `tests/test_a_background_job_does_not_sell_a_number_a_buyer_may_have.py`.
- **RESOLVED, medium — *Totals do not reconcile; bulk actions paused* for as long as a newer filter was
  on.** *Cause:* `filtersFor()` (`inventorySnapshot.js`) knew the older filters by name only, and held a
  filtered list against the count of the whole tab. *Fix:* whatever is not the page, its length or its order
  is a filter. `inventorySnapshot.test.mjs`. The same words while the stock moves are another cause, OPEN
  (`todo.md` §50).
- **RESOLVED, low — the date filters and *Imported today* counted days in UTC,** and the table shows the
  PC's own day. *Fix:* the page sends the first and the last moment of the PC's day (`edgeOfDay`, `daysAgo`,
  `inventoryFilters.ts`). `inventoryFilters.test.mjs`.

## 2026-12-26 (later) — the Inventory page: a note saved when it was thrown away, and lost when it was kept

`todo.md` §53, 2. Every way out of a note was clicked through on a copy of the app with made-up accounts, before
the change and after it. The rules are one hook now, `useNoteDraft.ts`, and `useNoteDraft.test.mjs` runs it with
the real React (23 tests; of the first thirteen, nine failed on the rules as they were).

- **RESOLVED, medium — Escape in the table's *Note* cell saved the half-typed text over the old note.** *Cause:*
  Escape put the old note back and then took the focus out of the box. Both happen before anything is drawn
  again, so the save on blur still read the typed words. *Fix:* the words are held where the second event sees
  what the first one did.
- **RESOLVED, medium — a note typed in the side panel and not saved was gone without a word:** another tab, the
  ✕, a click outside, Escape outside the box. *Cause:* when *Save* and *Cancel* were added to it, the save on
  blur was taken out, and nothing took its place (`3d0a107f`). Its comment still said *saved on blur*. *Fix:* the
  editor saves what is in it when it goes away.
- **RESOLVED, medium — saving a note deleted a line the app had written in it since the box was opened.** Found
  while mending the two. A buyer's answer comes about an hour after the hand-over, and is such a line (**D73**).
  In the table it took no typing: a click into the note and out of it was enough. *Cause:* the box was sent as
  the whole note. *Fix:* a save says which note it was typed over, and the server keeps every line added since
  (`domain/notes.py`, `tests/test_a_saved_note_keeps_the_line_the_app_wrote_meanwhile.py`). An unchanged box is
  not saved. *The first fix was in the page and was wrong:* a check that comes back dead writes its line and takes
  the row away in one step, so the box was saved before the page had read the line, and deleted it.
- **RESOLVED, low — a save that was refused threw the typed words away.** *Fix:* they stay in the box, or for the
  number's next editor until the page is reloaded, and the message says so.
- **RESOLVED, low — the pencil opened the box without the cursor in it,** so what was typed next went nowhere. In
  the table the cursor stood before the first word. *Cause:* `autoFocus` acts once, when the box is first drawn.
  *Fix:* `cursorAtTheEnd`, for both.
- **OPEN, low — a press inside the side panel that is let go outside it closes the panel** (`todo.md` §53, 24).
- **RESOLVED, low — with the network off, a note stood in a grey box and was never sent.** *Cause:* react-query
  holds a request back while the browser says there is no network, and the server is on this PC. *Fix:*
  `networkMode: "always"` for every request of the page (`api/queryDefaults.ts`).
- **RESOLVED 2026-12-26 here, medium — four tests fail on GitHub, and a merge to `main` stops at them.** The first two
  were a lock another test had left (mended that evening). The third: the made-up exit asked Linux for a reset in
  Windows' form, was refused, and stayed silent (`tests/an_exit.py`); shown on Linux, both ways. The fourth is
  the Electron list. **GitHub itself has not run them again:** it does so for `main` only. Read from the pipeline of
  pull request #174 (run `51891969951`, `a02d2120`), the same four on Python 3.12 and 3.14; 3,748 passed and 16
  were skipped.
  *That night:* pull request #175 (run `51958744671`, `2e10106b`) was `dev` as it stood before the last two of the four were
  mended, and it failed at those two only, on both Pythons; 3,799 passed and 16 were skipped. Their mend is in the commit
  after it, so **the next merge to `main` is the first that can pass**.
  The last had been open since #167 (2026-12-25):
  - `tests/test_a_dead_read_is_written_on_the_row.py::test_a_dead_session_is_written_down_and_the_reconnect_is_not_refused`
  - `tests/test_a_dead_read_is_written_on_the_row.py::test_a_network_failure_changes_nothing`
  - `tests/test_an_exit_is_healthy_only_when_telegram_answers_through_it.py::test_an_exit_that_only_opens_a_connection_is_not[resets-the connection broke]`
  - `tests/test_the_installer_is_built_the_same_way_twice.py::test_an_install_script_is_allowed_at_the_version_the_lock_installs`

## 2026-12-26 (evening) — the buyers: three bots the app had wrong, and a price list taken for cut

The owner asked for three new buyers, connected three accounts and asked for the data to be checked. The bots were
read in the owner's own Telegram, the rest in `data/logs/app.jsonl`. `app.db` was not opened.

- **RESOLVED, high — a bot that wants its channel joined first was sent the number all the same.** ELITE and
  SuperReceiver answer `/start` with *You must subscribe …* or *You must joined this channels …*. No marker and no
  event knew the sentence, and any answer ends the wait for the prompt. *Fix:* it is read as *the buyer is taking
  nothing* (`EventKind.UNAVAILABLE`), so the run stops before the number. Not one was lost: neither had been sold to.
- **RESOLVED, medium — the price channels of both were unreadable.** SuperReceiver's posts gave no price and no
  complaint either. *Fix:* both shapes (`tests/test_the_prices_of_elite_and_super_receiver_are_read.py`).
- **RESOLVED, medium — *Add buyer* set all three up wrongly.** Written in October, before anybody had opened them:
  Cheetah without a price command and *not signed out*, which TG-LioN's kind does not pay for; the other two as
  BOT - STAR, with a `/coin` neither has. *Cause:* two of the templates were copies that had drifted from the
  buyers they copy, as BOT - STAR's had (2026-12-09). *Fix:* a template is made from its buyer's seed, and a known
  bot is set up from its own, whichever way it is added.
- **RESOLVED, medium — TG-LioN's price list was taken for cut off, at every pass.** 11 times in the log. A list that
  is cut proves nothing about a country that is not in it, so a country TG-LioN had stopped buying kept its last
  price. *Cause:* Telegram's limit was counted in UTF-16 units, where a flag is four and not two characters. One
  message of 4,228 units shows that the limit of 4,096 is not in those. *Fix:* characters are counted
  (`tests/test_a_price_list_in_two_messages_is_read_whole.py`).
- **RESOLVED, low — a known buyer that was deleted was back at the next start.** *Fix:* the deletion is in the audit
  trail, and is asked.
- **RESOLVED, low — a buyer the chosen account does not reach was hidden** behind *N hidden* in small print. *Fix:* it
  stands under the others, and says what to do.
- **RESOLVED, medium — a buyer added from the page had no price command.** The request filled in *no commands* and
  *no sign-out* for whatever was not said, and those won over the template's. A known bot could be saved as one
  that needs no sign-out, and it pays only after one. *Fix:* only what was said is passed on, and for a known bot the
  policies are the app's own.
- **RESOLVED, medium — a post that was not read gave its quantity to the country of the post before.** The posts are
  joined, and the memory of the parser crossed from one to the next: *Stock: 0* closed a country that is open for 24
  hours, and a header without a price took the next post's. *Fix:* `as_one_list`, and whatever is not read ends the
  memory. Found by a review; no post seen so far has the shape.
- **RESOLVED, medium — found before it was shipped: three new buyers would have turned every price pass red.** One
  error marks a pass FAILED, and these answer nothing until their channel is joined. The bell would have called their
  prices stale from the first start, over a buyer whose prices really are. *Fix:* a buyer that never gave a price is
  a skip.
- **RESOLVED, low — with seven buyers, *Best* on the Prices page was off the screen at 1500 px.** New with this change.
  *Fix:* the columns are headed with the short names, which are there for narrow columns. Held by `buyerWords.test.mjs`.
- **RESOLVED, low — `live_runs_enabled: true` with `supports_automated_settlement: false` ended with both on.** The
  *no* is the leave to sign accounts out. *Fix:* the request is refused.
- **RESOLVED, low — two tests failed or passed by which file ran before them.** `test_a_dead_read_is_written_on_the_row.py`
  after `test_a_price_pass_gives_back_an_account_it_could_not_ask.py`, in one process: *in use by something else*. The
  second replaced the whole `close` with one that only fails, so the account's lock was never given back. The app's own
  `close` gives it back when it fails. *Fix:* the test calls the real one first, and checks the lock.
- **RESOLVED 2026-12-26, low — one *database is locked* gave 22 lines of `jobs.due_failed` in one second** (2026-12-25
  16:41). The next minute was fine. *Cause:* the pass went on with a session that was already broken. *Fix:* it
  ends there, and the worker's loop says it once.
- **NOT OURS — the proxy provider refused five times because the PC's clock was wrong.** It has been put right.

## 2026-12-26, night -- the rest of the Inventory page (`todo.md` §53)

Found on a copy of the app with made-up accounts, listed that morning, and mended one after another. Each has a test
that failed first. The page was opened again afterwards on the demo copy (`scripts/serve_demo.py`).

- **RESOLVED, high -- *Ready* for a number that every run skips.** Last checked over a week ago it was green and
  counted. *Fix:* the age is one of the checks (**D267**).
- **RESOLVED, high -- a number the hub had taken went back on sale with nobody asked.** Its lease ended while it was
  being offered, and the new lease put it on sale; the buyer may have had its login code. *Fix:* the open offer is
  asked first. Read before, run now, in a test; the hub is closed.
- **RESOLVED, medium -- only the page in hand was counted, sorted and filtered** (**D268**).
- **RESOLVED, medium -- a link opened on *Active* and hid what it was for**; a tab kept filters that mean nothing on
  it; a tab clicked while a search was being typed was undone.
- **RESOLVED, medium -- more than 500 ticked rows: refused whole, and nothing done.** *Fix:* sent in parts.
- **RESOLVED, medium -- the side panel said *ready* for a held number, and *never verified* after a check had passed.**
- **RESOLVED, medium -- a wait kept its first date.** Telegram's new one was thrown away, and a refused number still
  said on which day it would be sellable.
- **RESOLVED, medium -- the search** found nothing for a first and last name together or a number with 00 before it,
  and took `%`, `_` and the digits inside a word for something else.
- **RESOLVED, medium -- a sale paid after the buyer had said *wait* stood under *Blocked by buyer*,** and *Paid* was
  sorted without its corrections.
- **RESOLVED, low -- *Try a fresh exit* and *Change proxy* were offered for numbers that work,** which are always
  refused (**D175**), and the answer was a green tick over *0 accounts queued*.
- **RESOLVED, low -- choosing text with the mouse closed the side panel** when the button was let go past its edge.
- **RESOLVED, low -- Enter on a button opened a table row** after *j*, and a second click on a heading did nothing.
- **RESOLVED, low -- words that were not so:** *no buyer wants it* when the prices were only old, *never proved* and
  *it would dial from this machine* for an account that nothing dials, a buyer's internal name, three ways to write
  one moment and one of them in UTC.
- **RESOLVED, low -- the CSV** had no note, buyer, price or date, left the *Worth* filter out, and did not say that
  it is UTF-8.
- **RESOLVED, low -- a row was 69 px high** for two copy buttons that nobody could see, and the fixed cells stayed
  white under the mouse.
- **RESOLVED, low -- a test of this very work was green by mistake.** Its made-up buyer had no script, so the run
  stopped for that reason and not for the one asked about. The command that ran it ended in `| tail`, whose exit
  code is always 0, and that 0 was taken for the test's.

## 2026-12-26, night -- what the first import showed (`todo.md` §52)

Found by following the owner's first import in the log and trying the same on made-up accounts. The reasons are **D269**.

- **RESOLVED, high -- one account could be taken in twice, under two numbers.** `<number> (1).session`, Windows' own
  copy, was an account with one digit more. *Cause:* the number was every digit in the name, and the `.json` was not
  asked. *Fix:* marks of a copy are dropped, and a pair that names two numbers is held aside.
- **RESOLVED, high -- an account that arrived without a proxy was never dialled.** Its check said `no_exit` and nothing
  followed. *Fix:* the import gives it one from a connected proxy account.
- **RESOLVED, medium -- a `.zip` that was pre-scanned and not imported stayed unpacked**, its sessions readable. *Fix:* the
  job `tidy_unpacked` removes it after half an hour, unless it is being read or an import waits for it.
- **RESOLVED, medium -- proxies read wrongly:** a password with `:` in it was cut, `%3A` in an address was kept as written,
  *no proxy* written as six nulls sent the pair to quarantine, and an exit with no address was kept.
- **RESOLVED, medium -- the pre-scan and the import counted differently**: one number in two folders, a dead session sent
  again, a `.json` that came late.
- **RESOLVED, medium -- folders more than four down, or that could not be opened, were skipped in silence.**
- **RESOLVED, medium -- *Scan again* pressed three times queued three checks for every account.** *Fix:* what is queued
  already is counted, and not queued again.
- **RESOLVED, low -- a session that could not be read stayed in quarantine** after a good pair for its number had come, and
  the same half pair sent three times was three rows and three copies.
- **RESOLVED, low -- a pair whose name holds no number was held aside** although its `.json` has it.
- **RESOLVED, low -- 3,000 unrelated files were 3,000 warnings.**
- **RESOLVED, low -- the two halves of one pair in two folders were counted as two taken in.** Found while mending.
- **RESOLVED, low -- *Future exception was never retrieved* in the log** for a line that dropped while it opened. *Cause:*
  Telethon keeps the reason for whoever waits on the line, and nobody does. *Fix:* it is looked at once on closing.
- **RESOLVED, low -- words that were not so:** *your own IP* for an account nothing dials, *right before the hand-over* for
  what an hourly pass does, and nothing at all about accounts another device is signed in to.
- **OPEN, the owner's -- the hourly pass signs other devices out** with nobody watching, and *Clear all data* does it
  whatever the setting says (§52, 1).
- **RESOLVED the same night, high -- a lone `.session` with no `.json`, copied under another name that looks like a number.**
  It was written here as open and low, and was neither: see *what two reviews found* below.

## 2026-12-26, night -- what the reviews of 24 and 25 November had left (`todo.md` §27)

The setup, sign-in, recovery key, window and desktop shell reviews left a list of small points. Each was read again
first: a few were mended already or are right as they are, and `todo.md` says which. The rest are mended. The ones that mattered:

- **RESOLVED, high -- a new recovery key could be made and never shown.** The key was committed, then the backups were
  wrapped again and an audit line written. When that second commit failed, the answer was an error and the new key was
  lost, with the old one no longer valid. *Fix:* the key is always given back, and what failed is said beside it.
- **RESOLVED, high -- an update could destroy the copy it keeps to go back to.** `schema.py` overwrote the old copy first
  and then failed to delete it when a program held it open. *Fix:* it is moved aside first.
- **RESOLVED, medium -- a wait asked for by Telegram was filed as one buyer's error,** and the price pass asked the next buyer
  through the same account. *Fix:* the pass ends, the wait is written on the account, and the worker waits it out.
- **RESOLVED, medium -- five wrong passwords forgot this PC's sign-in, but not with a second window open.**
- **RESOLVED, medium -- a sign-in that stood at the vault step for half an hour went on with keys that had run out.**
- **RESOLVED, medium -- the first sync stayed amber for good** for an account whose buyers tell no balance, and each *Try again*
  read its chats once more.
- **RESOLVED, medium -- an hourly price pass was held back** by a first sync that was itself waiting for a scan.
- **RESOLVED, medium -- a finished setup could be drawn again** when the first read failed, or when a connection dropped while
  *Ready* was on the screen.
- **RESOLVED, medium -- a banned Telegram account was told to reconnect,** which cannot work. It says *banned* now.
- **RESOLVED, medium -- a browser tab with the app's address could be taken for the app's own window,** and lost its frame.
- **RESOLVED, low -- a phone number and raw arguments** could be read on the console of the installed program. Both are masked.
- **RESOLVED, low -- words:** one key with three names, *Insert* that reset the zoom with NumLock off, a wrong last answer
  when a start ran out of time, and documents that promised more than is so.

## 2026-12-26, night -- a large stock, and the small ones beside it (`todo.md` §50, §41, §49, §51)

- **RESOLVED, medium -- *Totals do not reconcile* for as long as the stock moved.** The list and its counts were two
  requests, of two moments. *Fix:* one answer, read in one snapshot.
- **RESOLVED, medium -- two imports that met the same new exit: one of them lost the account.** *Cause:* find, then make, with
  nothing between. *Fix:* the second takes the row the first one made.
- **RESOLVED, medium -- seven more places failed past 32,766 rows,** the number of values one SQLite question takes: the work
  that gave up, files set aside, numbers a buyer has, the bell, the Sell overview, a first sync's late answers, the live
  stream. *Fix:* asked in parts.
- **RESOLVED, medium -- *Check exits* on a large stock held every hourly pass** (**D271**).
- **RESOLVED, medium -- a queued folder that had been moved or deleted *completed* with nothing.**
- **RESOLVED, low -- *Stop*, pressed while the page was still asking, was lost,** and *Watch* threw away what was typed in the folder box.
- **RESOLVED, low -- the log was not JSON Lines.** A library's warning was written as plain text, 1,183 of them in one night, and its
  numbers were not masked. Every line is JSON now, and masked.
- **RESOLVED, low -- a window waited for ever** on a program that holds the app's port and says nothing.

## 2026-12-26, night -- the Imports page (`todo.md` §55, D270)

Found while the page was drawn again. The first is what the owner saw.

- **RESOLVED, medium -- the figures of a batch did not add up.** *41 admitted · 30 sellable now · 5 cloud password · 9 refused*
  over 50: two are inside the first, and six accounts were in none. *Fix:* parts of one total. `batchWords.test.mjs`.
- **RESOLVED, medium -- a batch had no name of its own.** `#2` was the row's number, in eight places and two files. *Fix:* the
  Batch ID. `tests/test_a_batch_is_named_by_five_digits_everywhere.py`.
- **RESOLVED, low -- of several folders, an empty one was offered as an import,** and would have been a batch of nothing.
- **RESOLVED, low -- the button that imports was under the list,** past the fold on a laptop.
- **RESOLVED, low -- the *Change proxy…* switcher's highlight lay over two choices** (`todo.md`, AF4). Measured frame by frame: 15 frames
  off its button. *Cause:* the dialog chooses its tab again as each of two answers comes in, and the highlight slid after it. *Fix:*
  it slides for a person's press and is simply there for everything else. 0 frames. `segmentThumb.test.mjs`.
- **RESOLVED, low -- *going to the hub* on every import while the hub is closed.** It *waits for the hub*, and stands in the history only when
  the hub refused it.
- **RESOLVED the same day, made by this work -- *1 set aside* opened an empty list.** The account was frozen, and the new link asked for
  the ones set aside for no reason. Found by pressing every figure of a batch in a browser. *Fix:* the link names every kind
  the figure counts, and the server counts *2FA Waiting* by the tab's own rule.
  `tests/test_a_batchs_figure_opens_as_many_accounts_as_it_says.py`.
- **RESOLVED the same day, made by this work -- *sold* had the colour of *dead*** in the light theme, where the accent is red.
- **RESOLVED the same day, made by this work -- the page's types did not know `batch_id`,** which the server now sends with a batch and
  its report. Nothing was wrong on the screen: the page makes the same ID from the row's number. The whole suite found it
  (`tests/test_the_screens_and_the_server_agree.py`).
- **RESOLVED -- two older tests still held what had been changed on purpose** (a banned account told to reconnect, a wait filed as a
  buyer's error). The whole suite found them; the files run by hand had not. Both say the new rule now.
- **RESOLVED -- the demo copy (`scripts/serve_demo.py`) could not pre-scan.** Its stand-in for the exit check had not followed the
  real one's arguments.

## 2026-12-26, night -- what two reviews found before the push (`todo.md` §56)

Two readers who had not written it: one read the whole change, one read sign-in, the vault and the log. 19 findings, each tried on
made-up accounts first. 16 are mended, each with a test that failed first; what is left stands at the end.

**The import and the stock**

- **RESOLVED, high, made by this change -- a copy of a session became a second account and was dialled while the first was open.**
  `<number>_1.session` beside its pair, with no `.json`, was a number with one digit more. Until this change it had no exit, so
  nothing dialled it; now it was given one. Telegram revokes a session it sees in use from two places. **D269** said that a
  session is held once, and nothing did it. *Fix:* the key is asked. `tests/test_a_copy_of_a_session_is_never_a_second_account.py`.
- **RESOLVED, high, made by this change -- the copy took the pair's place.** `<number> (1).session` comes before
  `<number>.session` in a list of names, and both are one number now. The copy was taken in and the pair was *already in
  inventory*: its cloud password and its exit were dropped, and Telegram was asked for a seven-day reset of a password
  that lay in the folder. *Fix:* whole pairs first.
- **RESOLVED, medium -- a lone copy of a number in 2FA Waiting took it out of there,** as if it had been registered anew.
- **RESOLVED, medium -- a pair held aside was closed by another account's session.** Its row went when any good pair came for the
  number, and its session was nowhere in stock. *Fix:* only the same key closes it.
- **RESOLVED, medium -- the report promised a 7-day reset to every number in 2FA Waiting,** and *Every account signs in* over
  accounts nobody had asked. *Fix:* `twofa_reset` counts those a reset is coming for.
- **RESOLVED, medium, older; found on the way -- numbers no reset can be asked for held up all the others.** The hourly pass takes the 25
  oldest in 2FA Waiting. Those never proved to sign in, or with no exit, are refused and stay, so 25 of them were every pass. *Fix:* they
  come last. `tests/test_numbers_no_reset_can_be_asked_for_do_not_hold_up_the_others.py`.
- **RESOLVED, low -- the chats of an account that the import gave its exit were never read.**
- **RESOLVED, low -- *Refresh* beside one buyer's prices met Telegram's wait and did not write it on the account.**
- **RESOLVED, low -- *no longer here* in the history for pairs that wait for a person.** They are *held aside* now.
- **RESOLVED, low -- one press of a key was taken by two lists** on a page that has two.
- **RESOLVED, low -- of two proxies for one number in a file, the pre-scan and the refresh took different ones.**

**Sign-in, the vault and the log**

- **RESOLVED, high -- five wrong PINs at a locked screen cost the session and nothing else.** The fifth is to take this PC's copy of the
  vault's key too, and each is to be written down. Both were done in the request's transaction, and a wrong PIN ends in an
  error, which takes the transaction back. One click on *Allow* in the browser bought five more, again and again, and no row
  said that anybody had tried. *Fix:* committed before it is refused, and the window's kept sign-in goes too.
  `tests/test_what_five_wrong_pins_cost_is_not_taken_back.py`.
- **RESOLVED, medium -- *the old key's row is gone* was said while it was still in the file.** A read that began before the rebuild holds the
  old pages in place, and only a writer was asked about. *Fix:* the dialog says so then too.
- **RESOLVED, medium -- a new recovery key could be kept in plain letters for a day.** A request sent with an `Idempotency-Key` had its
  answer written down for a repeat, this one among them, and into each backup of that day. The app's own page does not send
  that header. *Fix:* an answer marked `no-store` is not kept, and the repeat is told that it was done.
- **RESOLVED, medium -- a copy of the database that a stopped update left (`app.pre-….db.part`) was passed over by a new recovery key**
  in silence, and still opened with the old one. *Fix:* it is brought under the new key, or named.
- **RESOLVED, medium -- a phone number was whole in the log** when a letter or `_` stood beside it, or when it was written with spaces.
  `tests/test_a_number_in_the_log_is_masked_however_it_is_written.py`.
- **RESOLVED, low -- the old recovery key, typed while a new one was being made, marked the new one as saved.**
- **RESOLVED, low -- *five minutes* in the security notes for a sign-in that waits half an hour.**

**Left**

- **OPEN, high, the owner's; older, found on the way -- numbers the registrator marked *protected* wait in 2FA Waiting for a reset that nothing
  starts.** They are not dialled, by the owner's rule of 2026-10-07, and a reset is asked for only where the session has proved
  itself. Pressing *Check* on each is the way out today. Only the report's words are mended (`todo.md` §56.1).
- **OPEN, medium, the owner's -- PINs are counted per session.** Four wrong ones, *Sign out*, *Allow* in the browser, four more: the fifth
  never comes. Each round needs a click in a browser that is signed in at the website, and now leaves its rows. Counted on the
  person, somebody else's wrong PINs could shut the owner out, so it is a decision first (§56.2).
- **OPEN, medium; the same before this change -- two whole pairs with one session, each with a `.json` that names a number of its own,** are two
  accounts, and both can be open at once. Nothing in the names shows it: it needs a mark of the key on each account (§56.3).
- **OPEN, low -- a folder imported again takes its open quarantine rows along to the newer batch,** and the older one counts them no more.
- **OPEN, low -- a sign-in given up at the vault step stays signed in at the website** until it runs out. Ending it means asking the
  server, which is closed.
