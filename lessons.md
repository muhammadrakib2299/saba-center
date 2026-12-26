# lessons — what each fix taught

One section per item in `todo.md`, written when the item is done: what was true, what was
assumed, and what to do differently next time.

## 1. Chrome cleanup

- **Check the premise before building the fix.** The report asked to replace "continuously
  spawning Chrome instances, one per account" with headless Chromium. Watching the process tree
  through a real import and health scan showed the app starts **no process at all**; the 24
  `chrome.exe` on the machine were **one** Chrome window the operator opened from the taskbar.
  Building the asked-for per-account browser would have added a heavy dependency to fix nothing,
  against a deliberate decision (TECHNOLOGY.md: *headless-browser automation — not used*).
- **One Chrome window is twenty-odd processes.** Renderers per site, GPU, network, utilities,
  crash handler. In Task Manager that reads as a leak; it is how Chrome is built.
- **Find the parent before blaming a process.** The useful question about a running `chrome.exe`
  is who started it — here `explorer.exe`, i.e. a person. A browser the app launched would have
  had the app's Python as its parent.
- **`wmic` is gone on this Windows 11 build.** A check written as `wmic … 2>/dev/null | grep …`
  prints nothing and *looks* like "nothing found". Use PowerShell's `Get-CimInstance` or the
  Toolhelp32 API, and never hide the error of the tool doing the checking.
- **Mirror a deletion; do not edit what the other branch deleted.** `main` had already removed
  `.design-sync/`. Removing the same files on `dev` merges cleanly; fixing them on `dev` instead
  (the obvious "add a `finally`") would have been a modify/delete conflict for nothing.
- **For the record, should UI checks come back:** a Playwright script must close its browser in a
  `finally`. The deleted checks called `browser.close()` only on the success path.

## 2. Dead-status fixes (a–d)

- **Read the library, not its name.** `is_user_authorized()` sounds like a yes/no about the
  session; in Telethon 1.43 it catches **every** `RPCError` and answers `False`, and `get_me()`
  quietly returns `None` on any 401. The app's `except SessionPasswordNeededError →` branch could
  never run — dead code that looked like coverage. Ten minutes in the installed source settled what
  months of notes ("2,214 of 2,258 rows say *no authorisation*") could only hint at.
- **Verify a claim in the source before acting on it — including my own.** My first diagnosis said
  a flood wait could file a live account dead. Reading `connect()` showed it cannot: an authorised
  session is proven inside `connect()`, and a flood wait comes out as *unreachable*. The real damage
  was narrower (every 401 → dead) and different (connections left open). Saying "I was wrong"
  before coding cost a message; coding the wrong fix would have cost the stock.
- **Test against the real library with only the network stubbed.** Every earlier test ran on the
  fake gateway, which returns verdicts directly — it cannot exhibit a third-party library's
  swallowing. A real `TelegramClient` with `_call` replaced reproduced the collapse exactly
  (16 red), and stays a guard if Telethon changes underneath.
- **A verdict nothing re-checks must come only from explicit evidence.** *Dead* is never looked
  at again automatically, so a wrong one is permanent. Only Telegram's own finality
  (`AUTH_KEY_UNREGISTERED`, `SESSION_REVOKED`, `SESSION_EXPIRED`, `USER_DEACTIVATED`,
  `AUTH_KEY_DUPLICATED`) may write it; everything uncertain is *unreachable* — retried, cheap to be
  wrong about.
- **Close in every failure path, before any retry.** `except BaseException: close(); raise` — not
  a list of the exceptions someone thought of. The open connection behind a flood wait is exactly
  the "same key, two places" that makes Telegram revoke a live key.
- **A retry must respect why it is retrying.** A hang is worth one more try; a flood wait is
  Telegram saying *when*, and retrying sooner — or from a fresh exit, a new IP — only adds risk.
- **Making a dormant path real wakes its consumers.** `NEEDS_2FA` had never been produced, so three
  places had never met it: the wall flag was *cleared* by it, a reset Telegram cannot grant would
  have been queued, and the connected-account health check fell through and left the account
  "connected". When an enum value goes live, check every reader of it.

## 3. 2FA handling

- **Do not ask what you were already told.** The registrator's file says when a password stands
  and was not handed over, or when the session was saved at the password wall. Dialling such a
  number to find out spent a connection on an answer already in hand — and, before §2a, filed the
  wall sessions dead (23 of 36 in one import).
- **Removing a step changes everything that counted it.** The Health scan counted *no task and no
  verdict* as **pending**: a row parked without a dial would have read "pending" for ever and the
  scan would never have finished. The re-scan's answer is a documented whole answer (`API.md` plus
  a test that asserts it entire) and had to change with it. Three UI texts promised the old
  behaviour — a refusal, the Dead tab — and would have lied the day this shipped.
- **One tab, two futures.** A password that stands and a wall both wait in 2FA Waiting, but only
  the first can be freed by Telegram's reset — the wall's session was never signed in to ask. The
  sweep already knew; the tooltip now says why a wall will not move on its own.
- **Keep the operator's exception explicit.** "2FA goes straight to Waiting" would have swept up
  pairs that *carry* their password; the operator said those sell as before, so a guard test
  holds that line.
- **A new sentence on a row needs a reader too.** The Inventory note cell shortens every line
  the app writes (`components/notes.ts`), and `test_a_note_is_read_short.py` holds the list. The
  two lines added in §2a and §3 were on no list: the import one read as a buyer called *Import*
  (*"Import: 2FA in the way"*) and the password-step one was clipped mid-word. Both now have a
  reading and an anchor — found by reading the neighbouring tests, not by any of them failing.

## 5. Connects / Proxy

- **Ask what "saved" means before building the button.** "Connect proxies using user-provided
  details" could have meant a proxy for the operator's own accounts, a pool, or a list. Three
  of those touch different code and carry different risk; the operator chose a pool for imported
  accounts in one question, and nothing was built twice.
- **A new member of a set changes every question asked of the set.** Saved exits are in service
  but carry nothing — and *"every exit in service is dead"* is how the breaker and the bell
  decide an outage. One healthy spare would have hidden a total outage (R5, again); one dead
  spare would have cried wolf. The fix was a name for the set they mean (`IN_USE`), not a
  special case in each reader.
- **Move a screen with its links.** The list had already moved once (Settings → Activity) and
  left a redirect behind; this move updated that redirect to point straight at the new home
  instead of chaining two, and the bell's two notices with it.
- **A pure helper earns a test across the boundary.** The paste reader lives in the browser and
  the rules it must agree with live in Python; running it under Node and feeding its output to
  `typed_exit` is the only check that holds the two halves together.
- **Write the edit script to a file when the shell fights the heredoc.** A long JSX replacement
  inside `python - <<'EOF'` broke bash's quote parsing; the same script from a file ran first
  time.

## 4. The full suite

- **Run the suite where you are not working.** A worktree at the commit under test, with the
  built interface copied in (`dist/` is gitignored), let the 70-minute run proceed while the
  close-out was written in the main checkout — and no half-made edit could be what it tested.
- **A total that does not add up is a finding until it is explained.** 2,391 collected, 2,382
  run, nothing failed or skipped to account for it. Collecting group by group found the one file
  whose case count depends on import order; running it alone proved the 9 were never cases that
  went unrun.
- **A neighbour sweep the size of half the suite is the suite's job.** Run the closest files
  before the commit, then the whole suite straight after — not both at full size.

## 6. Close-out

- **"Update start.bat" was a question: would a pull reach a machine that already ran it?**
  Migrations: yes, `serve` runs them. The interface: yes, rebuilt when the source is newer. The
  interface's packages: **no** — installed only when the folder was absent, so today's lockfile
  security fix would have reached nobody who had installed once. No test had looked; reading the
  scripts against the day's diff did.
- **Compare contents, not timestamps, when the other side may not write.** npm need not rewrite
  its record when nothing changed; an mtime check would have asked for an install on every start
  that the install could never satisfy.
- **Prove a start script by starting through it** — by full path, on a scratch data folder and a
  spare port, with the browser switch off, so the operator's data is never the test bed. By bare
  name it found nothing: `NoDefaultCurrentDirectoryInExePath` is set on this machine, which is
  exactly the trap `start.bat`'s own comments warn about.
- **Stop retrying a login form before it becomes a lockout.** Every failed attempt is counted.
  Three refusals while the API accepted the same credentials said the tool, not the app; the look
  was recorded as not done rather than forced.

## 7. The `.env`, and the proxy account in the app

- **A settings file under the wrong name fails in silence — make the miss loud.** `env` without
  its dot was read by nobody, and nothing said so; the symptom (`auth_failed` on every exit)
  pointed at kookeey, not at a file name. Now `run.cmd`, the bell and `.gitignore` all know the
  near-misses Windows editors produce.
- **Read the database before explaining it.** Two accounts were *dead* — but both had no proxy
  and Telegram had named the reason itself. The twelve *unreachable* were all one cause. Telling
  the two apart is what made the advice short.
- **Move a source of truth without breaking its contract.** Eighty-seven tests set the identity
  by patching `proxies.get_settings`; keeping `.env` read there and putting the app's half in
  front kept every one of them meaningful, instead of passing them against something else.
- **A resolver must not read the operator's database lazily.** Pure tests call it without a data
  folder, and a lazy read would open the live `data/app.db`. Load at startup, hold it sealed,
  open per use.
- **Don't swap a running app's build out from under it.** Prove the bundle in a scratch folder;
  `run.cmd` already rebuilds a stale build at the next start.
- **One sentence, two features: ask.** "Connect proxy account profile" could mean the provider's
  identity or each proxy. One question — answered "both" — saved building the wrong one.

## 8. Connects → Proxy: the Saved proxies panel goes

- **Remove the door, keep the room.** The operator wanted the panel gone, not the data model.
  Taking out every way *in* (panel, header button, modal, palette entry, `?add=1`, the hint in
  *Change proxy*) while keeping the endpoints, the column and the conditional picker means a
  proxy saved on another installation is still honoured, and no migration was needed.
- **Read the database before deleting a feature's UI.** Zero saved rows here (read-only) said
  nothing would be stranded on this machine; the picker staying conditional covers the other.
- **A removal still gets a failing check first.** Asserting the absence of each entry point —
  and the presence of what must stay — caught the palette entry and the `?add=1` handler, which
  a look at the page alone would not have shown.
- **A test for a deleted file fails for the right reason.** The paste reader's Node test now
  fails because the file is gone with its only caller — expected, and said so in `todo.md`
  rather than left for someone to rediscover.

## 9. The first run asks for the proxy account

- **"Like the Telegram account" is a list of places, so find the list.** The Telegram account
  is asked for by a checklist step, a bell notice (which the Dashboard also shows) and the
  tour. Matching that, place by place, is what "like" meant — not a new banner.
- **One definition of *connected*.** The card, the checklist and the bell each had or needed an
  answer to "is there a proxy identity"; `proxy_provider.source()` is the one they all read,
  so they cannot disagree about `.env` versus the app.
- **A checklist step must mean what the next screen will accept.** `live` counted one of the two
  switches a live run needs, so it could read done while *Start selling* stayed dead. A step is
  only as true as the gate it summarises.
- **When a change breaks old tests on purpose, prove that is the only reason.** The three that
  pinned five steps, a complete list without an identity and a one-notice fresh install were
  each given the new fact in a scratch copy and passed: nothing else they checked moved.

## 10. Help, brought up to the project as it is

- **Help text is a set of claims; check each against the code.** Every stale line here was a
  decision recorded elsewhere (D53, D90, §275) that nobody carried back into Help. Reading the
  seeds, the job table and the key handlers took an hour and found nine.
- **A tour anchor is a contract with a page.** `profile-accounts` was named by the tour and drawn
  by nothing; the tour's own fallback hid it as a centred card after three seconds. A test that
  every target is drawn somewhere costs four lines.
- **Generate the checkable parts, or test them against their source.** The `g` shortcuts are the
  rail's letters, the bot names are the seeds', the step count is the server's — each now
  asserted against the thing it copies.
- **A menu item that fixes a stored flag must reach a mounted page.** Clearing localStorage did
  nothing to a Dashboard already on screen; a URL the page reads works whether it mounts or not.

## 11. An API reference that renders

- **A security header is a promise about every page — including the ones a framework adds.**
  §226 wrote "this app has no third-party anything" and was right about the SPA; FastAPI's own
  docs pages were the third party, and the policy blanked them silently for three weeks.
- **Click every link a help menu offers.** *API reference* had never been opened since the policy
  went in; one GET showed the CDN tags beside `script-src 'self'`.
- **Fix the page, not the policy.** Allowing a CDN on the origin that holds the operator's session
  would trade a blank page for a supply-chain door. Rendering the same OpenAPI document as plain
  HTML kept every link working and needs no network at all.

## 14. The 2FA wall accounts, and the safe first step

- **Read the data before designing the workflow.** The request was a 7-day reset for "2FA
  accounts"; the live DB showed all 208 are the *never-signed-in wall* shape, which the existing
  reset explicitly cannot touch — a different problem from the one the code already solves.
- **Trace every path a claim depends on before asserting feasibility.** "Can we get the OTP"
  turned on one fact: every OTP reader in the app needs a signed-in session (777000), and there
  is no SMS/SIM integration — so a never-signed-in number's code has nowhere to land. Grep, not
  guess.
- **A feature can be built and still be wrong to run.** Starting a reset needs a login OTP the
  app can't receive; building the timer without that would produce 208 reset requests that go
  nowhere. The honest step was to label the dead end and stop, not to ship motion.
- **Fix the latent version of the rule you were handed.** The operator's "completion alone must
  not sell" already had a hole in the *signed-in* path (sellable set before verify). Closing it
  there was free and in scope.
- **A row that says the opposite of the truth is the worst status.** The drawer read "2FA: not
  set" for an account stuck behind a password, because `twofa_present` is only Telegram's answer
  and we never asked. The wall is a third state, and the line now says so.

## 13. This machine's `.env`

- **Compare a settings file with the code, not with its example.** `.env.example` was itself 17
  settings short and had a wrong default; `config.py` is the only authority, and listing its
  fields is one line.
- **A dead setting in a settings file is worse than a missing one.** `TGSELL_ALLOW_REMOTE` read
  as supported and, with `extra="ignore"`, would have done nothing at all if uncommented.
- **Edit a file of secrets without seeing them.** Masked reads, values carried over line for
  line, and proof by comparison — the reader's values and the app's loaded settings, before and
  after — so nothing secret entered the session's output and nothing changed by accident.

## 15. Chromium Desktop Application Mode & Streamlined Operator Confirmations

- **Chromium standalone `--app` mode bridges web and desktop without heavy runtimes.** Electron adds
  150MB+ bundle overhead and runtime complexity. On Windows 10/11, Google Chrome or Microsoft Edge
  is already present. Launching with `--app=http://127.0.0.1:8765` provides a native, frameless
  window with no browser omnibox or tabs, retaining PWA branding with custom icons.
- **Support both workflows when operators work across tools.** Opening both the dedicated Chromium
  Desktop App window and the standard browser tab simultaneously gives immediate multi-display
  convenience. `TGSELL_OPEN_DESKTOP_APP` and `TGSELL_OPEN_BROWSER` ensure each is individually toggleable.
- **Streamline confirmation modals when intent is already clear.** Forcing operators to manually
  type long names (e.g. "TG-LioN | API") on routine switches creates unnecessary friction. A clear
  "Yes, enable" vs "Cancel" dialog provides full confirmation safety without repetitive fatigue.
- **Always provide a detached shortcut.** Adding `desktop.bat` in the root folder allows operators
  to re-open the desktop app window instantly if closed, without restarting or disturbing the
  background server process.

## 16. Proxy Port Rotations vs. Session IP Rotations & Windows Execution Policies

- **Port rotation does not rotate exit IPs.** In residential proxy gateways like NodeMaven,
  ports `1080–2080` (SOCKS5) and `8080–9080` (HTTP CONNECT) provide alternate transport paths to
  bypass local firewall or ISP throttling. They all route into the same cluster. Exit IP stickiness
  and rotation are strictly governed by the `-sid-<hex13>` parameter embedded within the proxy
  username. To rotate an IP, generate a new `sid`; to rotate every dial, omit `sid`.
- **Match proxy client protocol to gateway port.** Sending a SOCKS5 binary greeting to an HTTP CONNECT
  port (e.g. 8080) results in an immediate connection drop or socket timeout. Always auto-detect and
  bind the correct protocol (`http` for 8080, `socks5` for 1080).
- **Distinguish OS system runtimes from repository code.** A PowerShell warning referencing
  `C:\Program Files\nodejs\npm.ps1` points to a global Windows script, not a file in the project.
  Resolving it via `Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned` removes the
  developer friction without modifying project code or compromising security.

## 17. Cloudflare Tunnel vs. ngrok & Host Header Security in Loopback Architectures

- **Cloudflare Quick Tunnels outclass ngrok for free, zero-config distribution.** Cloudflare (`cloudflared tunnel --url ...`) requires no account, no authtoken, imposes no monthly bandwidth cap (vs ngrok's 1GB/month limit), and crucially serves zero interstitial warning pages to visitors accessing the account upload portal.
- **Support ngrok as a zero-setup fallback.** ngrok has a standard local inspection API (`http://127.0.0.1:4040/api/tunnels`) that allows automated detection without parsing console output. Offering both options in UI and CLI guarantees reachability in any network environment.
- **Host header validation must account for configured reverse tunnels.** Loopback protections like `LoopbackOnly` middleware protect against CSRF and DNS rebinding attacks by verifying incoming `Host` headers. Exposing endpoints through a reverse tunnel changes the Host header to `*.trycloudflare.com` or `*.ngrok-free.app`. Without integrating `get_configured_tunnel_host()` into `host_allowed()`, every tunnel request is rejected with 403 Forbidden.
- **Smart URL substitution improves usability.** When a public tunnel is active, minted API keys and upload portal links should automatically use the public HTTPS domain (`https://.../upload?key=...`) rather than internal loopback (`http://127.0.0.1:8765`), allowing 1-click sharing with remote partners without manual link editing.

## 18. Review before merge: what eighteen commits had not been asked

- **A suite that stops is not a suite that passes.** Every note said "N/N passed"; each was one file. The
  whole run ended at test 45 because a test pressed the real *Stop* — whose thread sends SIGTERM to the
  process, which under pytest is pytest. Run the whole suite before believing any count.
- **A test without a data folder of its own is a test on the operator's data.** No `conftest.py` meant
  `get_settings()` opened `data/app.db`; every run minted live keys there. Isolation belongs in one
  autouse fixture, not in each test's good intentions.
- **Opening a port is a decision about every route, not the one you wanted.** Binding `0.0.0.0` for one
  upload form exposed the unauthenticated window routes, the sign-in routes and `/health` to the WiFi and,
  through a tunnel, to the world. Name what remote callers may reach (`REMOTE_ROUTES`) and refuse the rest.
- **"Local" is two facts.** A WiFi device can claim `Host: 127.0.0.1`; a tunnel arrives *from* 127.0.0.1.
  Only the address and the name together say "this machine".
- **A path built from a URL is an attack until proven otherwise** — and on Windows `%5C` is a separator.
- **Never catch what your caller needs to see.** `log_out` swallowing errors turned "sign-out failed, roll
  back" into "sold" — the one outcome the settlement code was written to prevent.
- **Classify Telegram by its types, not its words.** `"ban" in text` matched "banned from sending messages
  in supergroups", a spam limit. The codebase already had `session_revoked` and `account_frozen`; reuse
  the classifiers that exist before writing a looser one beside them.
- **A security header is a promise to every page you add later** (§11 again): the portal's inline script
  met `script-src 'self'` and did nothing, and its HTML test could not see it.
- **A model change is not a schema change** when production builds its schema from migrations.
- **Edit scripts go to files** (§5): a heredoc turned `\b` into backspace bytes in a regex.

## 19. A protocol is declared, not guessed

- **When three files decide the same thing, they will disagree.** The sidecar parser, the probe
  and the dial each had a protocol rule; two overrode the sidecar. One pure function, called by
  all three, is the only shape that cannot drift.
- **A guess must never outrank a declaration.** "Port 8080 is almost universally HTTP" turned
  every declared SOCKS5 exit on 8080 into a refused one. Guess only when nothing was said.
- **"No proxy" is not a safe default for "unknown proxy".** Telethon reads `proxy=None` as a
  direct dial; returning `None` for `socks5h` dialled from the operator's own IP. Refuse instead.
- **A timeout is not a refusal.** PySocks wraps it as a `ProxyError`; read the innermost
  exception — through `args` *and* `__context__` — before choosing the word the operator sees.

## 20. TG Lab: a real client, honestly, through the exit

- **A convincing mock is a liability, not a feature.** TG Lab's "Web" sign-in looked real and did
  nothing; the launchers opened a blank app and called it "launched". The honest version does less
  and says what it does.
- **Check the library against the requirement before adopting it.** opentele logs an account into
  Telegram Desktop but cannot route the result through a proxy and needs an authorised client to
  convert — so it could not meet "exit-only" at all. Found by reading its API, not after wiring it.
  It was kept pinned at first, then removed once it was clear nothing imported it: an unused 149 MB
  dependency (dragging a `tests`-shadowing `tgcrypto`) is a liability, not an option held open.
- **The safe primitive fell out of the constraints.** SOCKS5-only deep links + http-and-socks5 exits
  + never displaying credentials (I7) → a loopback SOCKS5 bridge that hides the creds and speaks the
  one protocol Telegram's deep link understands. The constraints designed it.
- **No exit, no launch.** A GUI client with no proxy dials from the operator's IP; the bridge refuses
  to exist without an exit, the same stance the dialer takes — there is no "just this once" direct path.
- **A dependency can poison the test namespace.** `tgcrypto` ships a top-level `tests` package into
  site-packages; it shadowed the project's `tests/`. Cross-test imports should use the top-level module
  name pytest loads, never `from tests.…`.

## 21. A permission screen that enforces nothing is worse than none

- **A granted toggle that changes nothing is a lie the UI tells.** 40 capabilities were stored and
  enforced nowhere (`require_capability` had no callers), while the screen drew green "Active" ticks.
  Real means two things: the status reflects the device (detect), and the toggle changes behaviour
  (enforce). Either alone is theatre.
- **An app cannot grant itself OS access.** Writing a JSON (or ticking a box) never gives a process
  admin, camera, or registry rights — only Windows does. "Make it real" is *detect what the OS allows
  and gate what the app does*, not *acquire*.
- **Decline to build the RAT, even on the owner's machine.** Camera + mic + host input + screen capture
  + process control + remote access + elevation + security changes is spyware by construction, and this
  app has no use for any of it. Trimming the list to what the app actually does is the honest fix; adding
  the powers to satisfy a checkbox is the dishonest one.
- **Trust the ground truth, not the label.** The device *info* was real (verified field-by-field against
  the live OS); the *permissions* were not. Check which half of a claim is backed before defending it.

## 22. Enforce at the feature boundary, not the syscall; elevate through the OS, never around it

- **Gate where a choice exists, verify the rest once.** Discretionary features (launch, dial, delete,
  import) get a `require_capability` at their entry point, so denying the toggle refuses that feature.
  Load-bearing capabilities (file, database, config) are verified once at startup — wrapping them
  around every low-level call would block boot, which is not "enforcement", just breakage.
- **A standard-user app asks to elevate; it does not elevate itself.** The honest Run-as-Administrator
  is `ShellExecuteW runas` — Windows shows its own UAC prompt, the operator accepts, a fresh elevated
  instance starts. `ElevationRequired` (granted-but-not-elevated) is a different answer from
  `CapabilityDenied` (not granted): one points at a prompt, the other at the grant screen.
- **Hand over only after the handshake.** The server steps aside for the elevated instance only once
  the elevated launch actually started (`rc > 32`); a cancelled UAC prompt must leave the running app
  untouched, not kill it and leave nothing.
- **Elevation is not a licence to change security settings.** Even elevated, the app changes no
  firewall/registry/security setting by code — Windows prompts for the LAN firewall allow itself. The
  elevation exists so the operator can grant rights, not so the app can take them.

## 23. One number, one sale, per buyer: a constraint is a question the writers must ask first

- **An index is a promise the writers keep, not a net that catches them.** `b8d4f6a20c37` made
  `(buyer_id, account_phone)` unique; both writers still looked a sale up by its *offer*. The index
  did its job — refused the second row — at the worst moment there is, after the hand-over. Whoever
  adds a constraint owns every `INSERT` it can refuse.
- **Where a refusal lands decides what it costs.** The same "already sold" in pre-flight costs
  nothing; at the door, after the login code has gone over, it costs the account. Ask the expensive
  question as early as the facts allow, and make the late one a refusal in words.
- **A failed flush expires the whole session.** Reading an already-loaded attribute inside the
  `except IntegrityError` handler tried to reload it through the dead transaction and raised
  `PendingRollbackError` instead. Capture what the handler needs *before* the write. The guard test
  found it; reading the code had not.
- **Move a test's injection point with the code it injects into.** The failed-write test patched
  `settlement.Sale`; once the write moved to the ledger the patch injected nothing and the test
  "found" a sign-out. Patching `ledger.Sale` then broke a read-only lookup. Inject at the write
  (`ledger.book`), never at a name the reads share.
- **A finding that says "the fix is a decision" still has a default.** The backlog offered
  *re-open* or *refuse*. At the door only one of them leaves the account recoverable, so the door
  re-opens what can be re-opened and refuses only what is already paid — the refusal moved to where
  it is free.

## 24. One money figure, said once

- **Two designs half-applied is worse than either.** `_finalize_sale` both overwrote the price and
  wrote the difference as a correction; each half alone was a coherent design. Together they
  counted the difference twice wherever the corrections were added, and nowhere else — so the
  screens disagreed and none of them looked wrong on its own.
- **A test can pin a bug as a feature.** The late-credit test asserted the overwritten price *and*
  the adjustment row, with a comment calling that B19. Read a test's assertions against the rule
  it cites, not against the code it was written beside.
- **When ten queries compute "the money", give it a name.** `ledger.net_sql()` is the arithmetic
  the Sales page always had; the other nine screens summed the booked figure alone. A correction
  that reaches one screen and not the next is a figure nobody can trust.

## 25. A proxy account is the right to compose exits, not an exit

- **"Change the proxy for these rows" had a manual answer already, and it was the wrong shape.**
  One exit for a whole selection is one address for every account — the thing residential exits
  exist to avoid. The request was really "give each account its own exit from that provider".
- **Read the data before designing the switch.** The live database said NodeMaven connected,
  kookeey not, and which states the kookeey stock sat in — that decided the default (preselect the
  one usable provider) and surfaced the password-wall stock, which must not be dialled to "prove" a
  move.
- **Store the template, resolve per dial.** The importer's sidecars already do this for kookeey;
  doing it for composed exits makes a provider password rotation one re-connect instead of a
  repair over every row.
- **A new task kind is three edits, not one.** Handler, lane, and the request schema's allow-list —
  each was the missing piece in an earlier outage (`cleanup_sold_accounts`, `reset_2fa`). The test
  asserts all three.

## 26. The whole-project read, findings 2–6: a column nothing writes is a silent zero

- **Calibrate a statistic on the data before defining it.** "Offers that reached a buyer" sounded like
  `sent_at IS NOT NULL` — which would have excluded most of the history (rebuilt from buyers' chats,
  no `sent_at`). The old report's own numbers (145/175) pinned the real definition in one query.
- **A tie-break needs a prior.** Six offers kept out of six is not better than five hundred of five
  hundred and fifty; shrinking toward the pooled rate says so in one line of arithmetic.
- **Pin the whole answer before a performance rewrite.** The decay test passed on the old code on
  purpose: a rewrite that changes no answer is proved by a test that never had to change.
- **A screen that does not ask the gate shows a door that will not open.** The preview offered runs
  the breaker would refuse; the warning the breaker computed for exactly this moment was dropped.
- **An estimate is a promise about money.** `price × every account` ignored what the buyer said it
  wants and a country the buyer had stopped listing — both were on the row the estimate read.
- **A test rig's convention is not the data's.** `"MX"` in the rig, `"mx"` in all 1,623 live rows —
  check the live shape before calling a mismatch a bug.

## 27. TG Lab: a port a client has saved is a promise

- **The exit is the row; a file written at import is history.** The bridge read the sidecar, every
  dial read the row — and after any change of exit, one sign-in left through two IPs. *Fresh exit*
  had the same root and quietly undid a move to NodeMaven every hour. Two readers of "the account's
  exit" must be one function, or they drift the first time anything moves.
- **A port saved in a client is a promise.** Telegram keeps the proxy it was handed. A random port
  broke it on every open; a reassigned one would carry one account's Telegram out through another
  account's exit. So the port is written down, and a port an account moves off is retired for good.
- **A loop stopped from inside a coroutine never hands back its result.** `loop.stop()` at the end of
  the shutdown coroutine exited before the callback that reports *done* could run, so every stop
  waited out its whole timeout — 25 bridges made a test look hung. Stop the loop after the result.
- **Read the file before trusting your own sentence.** The review said the shared profile "looked
  signed in". `D877F783D5D3EF8C/maps` — what a signed-in Telegram Desktop writes — was not there.
- **A page in the background cannot write the clipboard.** The code arrives while the operator is in
  Telegram; the browser refuses an unfocused document. The server is on the same machine — it can.
- **A bundled binary names itself.** The APK is `org.telegram.messenger.web`; the removed *open
  blank* launched `org.telegram.messenger`, so it never opened the app it had just installed. Its own
  manifest says the package and version — read them rather than assume them.

## 28. A live session's exit is not yours to change — Telegram revokes it

- **Moving a working account to a new proxy can kill it, and that is Telegram, not a bug.** A bulk
  kookeey → NodeMaven move (2026-10-20) revoked ~8 of 63 sessions: `AUTH_KEY_UNREGISTERED` /
  `SESSION_REVOKED`, same country throughout. An established, signed-in session re-pointed at a cold
  new IP/ASN is exactly what Telegram's security ends. The app read it right — dead is only ever
  Telegram's own verdict — so the fix is not in the classifier; it is in **not making the move**.
- **Diagnose from the data before blaming the code.** The audit trail (`account.exit_moved`), the
  composed usernames (`-country-xx-`), and the `account_events` timeline together said: country
  targeting was correct, most of the batch was `locked_2fa` (recoverable, not dead), and 6 of the 14
  "dead" were `USER_DEACTIVATED` — already deleted, nothing to do with the proxy. "The accounts are
  dead" was ~8 of 63, not 63.
- **Guard at the one shared door.** *Change proxy* (provider-move and typed line), *Try a fresh exit*
  all pass through `inventory.refuse_dial(new_exit=True)`; the `ALIVE` block lives there once, not in
  each caller. A working account proved its current exit works — a new one fixes nothing it needs.

## 29. The UI redesign: a rule the build enforces is a rule that stays

- **A gate beats a guideline.** The redesign's colour rules held across 30 tasks because
  `npm run gate` fails a build that writes a hex literal or a palette name, and its allow-list
  could only shrink. Rules that lived only in prose — "every fill opaque" — drifted, and needed a
  one-off script to pull them back.
- **A shell heredoc can rewrite your code.** A `\b` inside a heredoc became a literal backspace,
  so a filter matched nothing and a duplicate warning kept showing. Write files with a file tool
  and check for the defect the test was meant to catch, not only for green.
- **Windows does not tell `statusStrip.ts` from `StatusStrip.tsx`.** With TypeScript resolving
  `.ts` before `.tsx`, `./StatusStrip` imported the wrong module. A pure helper beside a
  component gets a different base name (`statusStripText.ts`, `stepperState.ts`).
- **Two classes for one property: the stylesheet decides, not the order you wrote them.**
  `cx(selectClass, "w-auto")` still drew full width, because `w-full` comes later in Tailwind's
  output. Make a variant constant (`selectSmClass`) instead of appending an override.
- **Two queries on one key are one cache entry.** Sales' tiles and its paged table shared a key,
  so the tile's one-page answer reached the infinite query and broke it. Keys come from one
  function per screen now (`salesKeys.ts`), pinned by a test.
- **One worktree, one session.** Two sessions resumed this plan in the same worktree and edited
  the same files minutes apart. Before resuming someone's run, check `git log` and the ledger's
  last write time, and ask the other session before touching its tree.

## 30. The documents against the code

- **Measure before you edit a number.** Six documents quoted six different test counts, three
  different migration heads and two Vite versions, all once true. A script that reads the tree
  (routes, tables, settings, migrations) and diffs it against the document finds every drift in
  a minute and leaves a check that can be re-run; reading the documents finds only the ones you
  happen to notice.
- **A deletion inside a feature commit is invisible.** `.env.example` went in a 40-file
  *"add multi-proxy provider support"* commit and nothing noticed for four weeks because nothing
  loads it — only people and documents do. When a commit's `--stat` shows a deletion in a file
  the commit message does not mention, ask why.
- **A quoted path with a colon splits `PATH` in Git Bash.** `export PATH="C:/…/node:$PATH"`
  silently yields `node: command not found`; the entry has to be `/c/…/node`. The first
  background run reported every web check as *exit 127* and looked like a broken toolchain.
- **`-q` twice hides the summary line.** `pytest.ini` already passes `-q`; adding another on the
  command line made the run print dots and no *N passed*. Count the dots, or drop the flag.
- **A docs folder can belong to another repository.** The NodeMaven folder's integration and
  workflow documents described the registrator's `src/proxy/` — a path that exists nowhere
  here — and had been read as this app's for seven weeks. When a document names a file, check
  the file exists before trusting the document.
- **Delete what a review already sentenced.** REVIEW §8.4 said to delete `gitcommits.md` on
  2026-11-01; it survived eight more days and two more regenerations. A finding with a verb in
  it is work, not commentary.

## 31. `start.bat` on a machine whose PowerShell does not load

- **A negative exit code passes `if not errorlevel 1`.** cmd's `errorlevel N` means *at least
  N*; a process that crashes with -65536 is below 1, so every "did it fail?" written that way
  read the crash as success — a running server, a valid signature, a matching digest, a window
  handed to Administrator. Compare `%errorlevel%` as a number (`EQU 0`, `NEQ 0`) after anything
  that can die, and prove a helper runs before trusting what it says.
- **Click the file before saying the file works.** Reading `start.bat` found nothing; running
  its harmless `status` verb found the false *running* verdict and the stray `ode` command in
  one second. Everything a launcher does on a machine is the machine's business, not the file's.
- **Test cmd routines in isolation.** The `:try_node` and `:verify_sha256` blocks were cut out of
  the file with the tests' own section regex, given a driver and run against nine fake Node
  versions and the real nodejs.org archive, a corrupted copy and an unknown name. That is what
  caught the `for /f` quoting fault the first fix had — not the suite, which reads the file.
- **A batch file called from another batch file without `call` never returns.** The first
  probe used a fake `node.cmd`; cmd transferred control to it and the probe ended silently. Fake
  an executable with `cmd /c echo …`, or `call` it.
- **This Bash tool collapses `\\` to `\` inside heredocs.** A Python edit whose anchor held a
  backslash matched nothing (`AssertionError: 0`). Write edit scripts to a file first when a
  string carries a backslash; the Write tool keeps them.

## 32. A feed that changed its shape, and a choice the app could make itself

- **Read the run log before the documents.** The README said *five price formats parsed*; the
  log said `botstar: 0 prices · 214 unreadable` on every pass since 2026-11-05. A warning that
  repeats every hour and that nobody has filed is a finding.
- **A counterparty's format changes without notice, so its parser needs a test.** No test had
  imported `price_parsers` since the 2026-10-08 purge, and BOT - STAR moved its dial code in
  front of the letters. The app had already kept the evidence: the unreadable lines sat
  verbatim in `price_alerts`, one row per shape, and they became the fixture.
- **Quantify before recommending.** "BOT - STAR is unread" is a bug report. "It out-pays the
  other three in sixteen countries, Iraq $1.70 against $1.20" is a reason to do it first. The
  same read-only query that found the lines also measured what they cost.
- **"Retire the alert when its line comes back" assumes the feed repeats itself.** Prices
  change. A line repriced since it was reported never comes back verbatim (33 of 245). Ask the
  question the alert is about: does the parser read this line now?
- **Don't ask the operator for what the app can measure.** NodeMaven has two doors into one
  pool, with one login. A dialog that made the operator pick one turned a network fact into a
  setting, so a shut door looked like a broken account. Dial both, use the one that answers,
  keep what each said, and move when the one in use stops answering.
- **Before a second round, ask whether it can help.** A move whose exits all missed could have
  hit a shut door, or a country with no IPs left. One cheap dial of the two doors tells which:
  a shut door is worth the other door, while an empty pool behind it is the same pool, and a
  second round would only repeat the misses.
- **Check which machine the documents mean.** SESSION.md's *this machine* was
  `D:\09-11-2026\…`; this session ran on another PC with its own `data/`, no `.env` and no
  stock. Hostname and path first, then the facts.
- **A subagent's summary is a lead, not a finding.** One said NodeMaven `credentials.txt` was in
  this repository's history. `git log --diff-filter=A` found no such file: the note was about
  the registrator's repository. Check names and dates against git before repeating them.
- **When a new word could move stock, find every place it would act before deciding what it
  means.** "Default proxy account" could have meant *put every account on it*. Reading the code
  found one place that picks a proxy account and none that moves accounts by itself. A standing
  instruction from 2026-10-20 (*"the operator chooses — never the app"*) settled it: a default
  the operator sets is that choice made in advance. The operator's next message ("our system use
  both proxy accounts based on accounts files") confirmed the reading, and nothing had been built
  the other way.
- **A balance read on demand is a balance nobody reads.** The card asked every two minutes while
  open, so an account that ran dry overnight said nothing anywhere. A cheap scheduled read that
  fills a memory cache gives the bell and the import something to say, and neither waits on a
  provider's API.
- **A batch file is CRLF, and Git Bash hides it.** `grep -c $'\r$' start.bat` answered 0 on a file
  in which all 1,208 lines end in CRLF. `git ls-files --eol` and a byte count told the truth. An
  edit to a `.bat` goes through a script that reads bytes, asserts CRLF in, and asserts CRLF out.
- **A launcher that installs on someone else's machine uses `npm ci`.** `npm install` resolves and
  *writes* the lockfile, so the operator's first start left `package-lock.json` modified. `ci`
  installs the lock as it is. Keep `install` as the fallback, so a lock that drifted from
  `package.json` slows a start down rather than stopping it.
- **A gate's log does not live where something else can sweep it.** The scratch folder holding
  the final gate's log vanished mid-run, and the background task reported the exit code of the
  `tail` that read it, not the gate's. Run the gate so its own exit code is the task's, and
  re-run rather than guess.

## 33. Green on Windows, red in CI

- **The local gate is not CI.** `scripts/check.py` runs on the operator's Windows PCs; CI runs
  Linux. Three tests passed on every Windows gate and failed on every CI run for three merges,
  and each record said *every gate clean*, because no session read CI. Before writing that the
  gates are clean, read the PR's checks or `gh run list --branch main` as well.
- **A red step hides the steps after it.** `pip-audit` comes after `Test` in the `server` job, so
  three merges went without a dependency audit while the records said *CI runs it*. When a job
  is red, list what it skipped as well as what failed.
- **A test that fakes Windows must not use the host's path rules.** `pathlib.Path` is a
  `WindowsPath` on Windows and a `PosixPath` on Linux, and only the first splits
  `C:\fake\pwsh.exe` on its backslashes. A fake that builds Windows paths reads them back with
  `PureWindowsPath`, which parses the same on every host.
- **A Linux-only failure can be reproduced on Windows in seconds.** Give the test module
  `PurePosixPath` in place of `Path` (a throwaway pytest plugin, or
  `monkeypatch.setitem(globals(), "Path", PurePosixPath)` in a guard) and CI's failure shows on
  the Windows gate. For CI's real steps before a push: Docker, `python:3.12-slim` and
  `3.14-slim`, the repo mounted read-only and `git clone`d inside, so the run sees only what a
  push would carry. Run the failing file and the lint there. In Docker on this PC the whole
  suite reached only a quarter in about fifteen minutes, while GitHub runs all of it in about
  two, so leave the suite to the pull request's CI.
- **Merging seconds after opening is merging before CI.** #61–#63 were merged 12–19 seconds
  after they were opened; CI's `server` jobs take two to three minutes. `scripts/merge_when_green.py` exists for
  exactly this, and would have refused all three.

## 34. One question, asked on every path that can end an offer

- **A rule that lives on one path is not a rule.** *Had the number gone over?* was asked when a
  conversation threw, and held the account. The conversation that ended properly and the one a
  power cut ended never asked it, and both sent the number back to stock. When a guard is
  found, list every way the same thing can end and check each one.
- **A coarse state hides the fact that matters.** The offer's state stayed `precheck` for the
  whole conversation while its stage moved, so recovery read *nothing was sent* off a row that
  said *code sent* one column over. A list written for exactly this (`HANDED_OVER_STAGES`) had
  no reader. A constant nothing imports is a decision that was never wired.
- **Make the crash with the real code.** The recovery tests kill a real run with a
  `BaseException` and assert what it left behind before they call `recover()`. Rows built by
  hand would have encoded what the test's author believed a crash leaves.
- **Assert the symptom, not the door.** The first version of the second-buyer test expected the
  run to be refused, and failed with *did not raise*. What the operator loses is what reached
  the second buyer, and that is the assertion: `['+526862462272', '12345'] == []`.
- **Test the dialogue the buyers use.** Every end-to-end sale test ran a script without the
  login code, because the fake had nothing to answer with. It did: the fake hands out `12345`,
  and a reply can be keyed on it. The untested half of the script was the half that hands the
  account over.
- **After a fix, break it on purpose.** A guard that was green before the fix proves nothing
  about the fix. Each condition in the new helper was removed in turn, and a test had to fail.

## 35. A record made after the failure knows nothing

- **Make the record before the call that can die, and hand it in.** What the mini-app exchange
  had done lived in an object the exchange made for itself. When a call threw, that object went
  with the stack, and the caller built an empty one to file. A function that can leave by an
  exception must not be the only holder of what it did.
- **A guard whose input cannot be true is not a guard.** The branch *if the number was
  submitted, hold the account* stood a few lines under the code that built a record in which
  nothing was submitted. It read correctly and could not run. When a check is found, ask what
  must be true for it to fire on this path, and whether anything sets that. §2 met the same
  shape: an `except` for an error the library never raised.
- **The same mistake took the evidence.** The fresh record also overwrote the row's
  conversation. A person told to *check the buyer's app* would have opened a transcript with
  nothing in it. Assert on what is left for the person, not only on the state.
- **List the endings, then run each one.** Writing down every way a mini-app offer can end, to
  place the new tests, turned up four endings that set a flag nothing reads (S6). Each of the
  review's readers had followed a path; the list crossed them.
- **A total that differs is explained before it is trusted.** The first full run in the cloud
  session said 572 passed and 2 skipped, where the record says 573 and 1. The second skip
  wants `Telegram.apk`, which the first start downloads. A fresh clone is a third kind of
  machine, and its numbers are its own.
- **A flag is a promise to whoever reads it, so find the reader.** `buyer_unavailable` was set
  in five places and read in one, under a condition four of the five never met. The comment
  beside the setter said *the run stops*. Follow a flag from where it is set to the line that
  acts on it, on that same path, before believing the comment.
- **Words on a shared code say what its causes have in common.** One stop reason had one
  sentence, *the buyer is under maintenance*. A second cause arrived — a seller who had not
  joined a channel — and the sentence became untrue of it. The code's words now say *not
  taking numbers*, and the row carries the cause.
- **When the door refuses, assert what was lost behind it.** The test for *these numbers can
  still be sold to this buyer* first died on the run's own refusal (*the accounts changed since
  you confirmed*). That is the door. The loss is three numbers with no sale, and the test now
  says so: `[] == [three numbers]` (§34 again).
- **A record of where `main` stands is true until the next merge, so read GitHub first.** The
  record said `main` at `362b2ff`. PR #65 had merged `dev` eight minutes after that line was
  written, and this session copied the line into two commits before looking. One call to
  GitHub at the start (the pull requests, newest first) would have shown it. §33 already said
  so about CI; it holds for the branch too. Read the remote before the records, and before the
  first push.
- **Once commits are pushed, bring `main` in by a merge.** A rebase gives a cleaner line and
  needs a force-push. This session's was refused, rightly: `dev` is the branch every machine
  pulls. The merge changed no file and rewrote nothing. Ask whether the push a plan ends in
  is allowed before starting the plan.

## 36. A rule written in a docstring is asked at every door, or it is a hope

- **Count the doors before fixing one.** The review named the hourly sweep and its task. The
  same call — end the other devices — is also behind a button, a bulk action, a hand-sale's
  reservation and the last step of *Clear all data*. A fix at two of six doors is a fix until
  somebody uses the third. Search for the act (`end_other_sessions`), not for the caller the
  finding happened to name.
- **One state with two meanings needs a second fact.** *Held* is a number the operator is
  keeping and also a number a buyer has. The module could not tell them apart from the account
  alone, so the question reads the offer too. When a state answers two questions, find the row
  that separates them before adding a special case to each reader.
- **Break the fix before a reviewer does.** The first version read *the newest offer*. Two
  ordinary things write a newer one after a hand-over: a pre-flight stop (an aborted row) and a
  hand-sale opened on the number. Both were found by asking of each condition *what else writes
  this?*, and each was a red test before it was a change.
- **A condition no test can tell from its absence comes out.** The first version skipped
  rehearsals when it looked for the last offer. No sequence of real steps made that matter: a
  held number cannot be rehearsed, so a rehearsal after the hand-over means a release came
  first. An unkillable mutation is either a missing test or a line that does nothing. This was
  the second.
- **Late work answers; it does not fail.** A task queued while the number was in stock and
  reached after it had gone says *left alone* and why. Raising would have been retried into the
  same answer and filed as a dead task for a person to triage (§258's lesson, again).
- **Make the state with the real code, then add the one thing the fake cannot know.** Each
  hand-over here is a real run. The fake does not sign a buyer in, so the test adds the buyer's
  device to the account afterwards and asserts it is still there. The assertion is the loss:
  `"the buyer's server …" in []`.

## 37. One word for three failures hides which one a cure is for

- **Ask what the cure mends before applying it to a label.** *Unreachable* meant the exit did
  not answer, or Telegram named a wait, or Telegram went quiet. A fresh exit mends the first
  and harms the other two. The ladder read the label and applied the cure. When one status
  covers several causes, the code that acts on it has to ask which cause it has, or test the
  thing it is about to replace.
- **Test the thing you are about to replace.** The function probed four new exits and never the
  one in use. One probe of the current exit is the whole fix, and it is cheaper than the four.
- **A sentence in a docstring is a claim, and a claim wants a test.** *"It never rotates a
  working exit"* stood at the top of the module. Nothing checked it and the code did not do
  it. Read a module's own promises as a list of tests to look for.
- **A guard at the door does not cover the back of the house.** §28's rule lived in
  `inventory.refuse_dial`, which the routes call. The ladder queues the same task with no
  route in between. When a rule is put at a door, list who else can start the same work, the
  scheduler first (§36 said this about possession, two tasks ago).
- **A test that scripts "everything answers" proves nothing about what is asked.** Two tests
  expected a move and returned *reachable* for every probe. They went red the moment the code
  asked the current exit too. A stand-in should answer by what it is asked about.
- **Write a duration from the clock.** The S3 record said *half an hour* and *40 minutes*. The
  clock said 14 and 32. Minutes spent waiting feel longer than they are, and a record is read
  by somebody who was not there. `git log --date` and `date -u` take a second (§30: measure
  before you edit a number).

## 38. A guard reads every state the thing can be in, not the ones you built

- **List the states from the type, not from your tests.** The guard asked for an offer
  *waiting for a person* because the three hand-overs I had built all ended there.
  `OfferState` has eleven values and two of them close an offer. *Everything else is open*
  needed no knowledge of which run leaves which state. When a guard names one state, write
  down what it answers for each of the others.
- **"The newest row" is a claim about every writer of the table.** Reconciliation writes
  offers too, hours later, for another buyer. A rule about the latest row has to hold for
  writers that do not know the rule exists. Ask the whole set instead: is there any row that
  says so?
- **A stage a person can move is not evidence of what happened.** *The buyer asked* is set by
  a click and by a watcher. The reader writes a line on the trail when it finds a code. Prefer
  the record the act itself makes.
- **All the mutations died, and the fix still had three holes.** A mutation breaks code that
  is there. It cannot find the question that was never written. The second reader got the
  diff without the reasoning and asked what the code did in the states I had not built. Give
  a reviewer the code, not the conclusion (§36 said to list the doors; this is the list of
  states behind each door).
- **Where the app cannot know, it errs toward what can be undone.** Leaving a number alone
  costs a click. Signing a buyer out costs the sale. The guard leaves alone, and says which
  offer it read so a person can close it.

## 39. A pass that selects by state takes every row in that state

- **Ask who else writes the state you select on.** Recovery asked for offers in `precheck`.
  A run's offer starts there, and so does a hand-sale's reservation. The query had no way to
  tell them apart and nobody had asked it to. Before a pass acts on "every row in state X",
  list every writer of X.
- **"Give it back" needs to know how far it got.** `cancel` was written for a drawer opened
  and closed. The same function ran after the login code, on Escape, and from an hourly job.
  An undo is safe only up to the first step that cannot be undone. Find that step, and ask
  for it by its own evidence.
- **One meaning added to a state reaches every door that reads it.** **D98** made *held* mean
  *a buyer may have it* as well as *kept by a person*. The hand-sale door read *held* as it
  always had. When a state gains a meaning, read every `in` and `is` on it again (§36 said
  this of doors; this is the same list, kept per state).
- **A surviving mutation is a question about a state, not always dead code.** Two survived.
  I first took one for a redundant argument. Asking "in which state would this differ?"
  found a real one, a kept number opened for one buyer and recorded for another, and it
  needed a test. Remove a clause only after that question has no answer.
- **Check a sentence in a docstring before it is committed.** I wrote that the drawer closes
  on Escape and on a click outside it, from memory of how drawers work. Then I read
  `ui.tsx`. It was true. It could have been false, and the next reader would have built on it
  (§37: a claim wants a test).

## 40. Put the refusal where every path has to pass, then count the paths that passed it

- **One choke point beats a guard at every door.** Eight services dial a stock account. Each had
  its own idea of what to check, and only the selling run checked for an exit. All eight build
  their connection through one function. One refusal there covered every path, including the
  ones nobody listed, and the door checks became the courtesy they should be: the same sentence,
  said earlier.
- **A second lock where the danger is, not where the code is.** The gateway is the last thing
  before Telegram. A refusal there catches a path that builds a credential by hand, and the
  fake gateway carrying the same refusal makes every test enforce the rule.
- **The tests that break are a list of places that did the thing.** Five rigs had dialled
  accounts with no exit for months and passed, because nothing refused. Read each failure as a
  path, not as a fixture to patch: here each one needed an exit to mean what it said.
- **A refusal that no retry can change is an answer.** Raised into the worker it is three
  failures and a dead task (§258). Filed as *done, skipped*, it is one line that says why.
- **A guard about moving something must ask whether there is anything to move.** *A working
  account keeps its exit* refused an exit to an account that had none.

## 41. Test the restore from nothing, on a machine that never held the original

- **The key to a copy must not be inside the original.** Ask of every backup: *what do I need
  besides this folder to open it, and where is that kept?* Here the answer was "the
  database", which was the thing being backed up. The question takes a minute and nobody had
  asked it, because every restore that was ever tried ran on the machine that still had the
  key.
- **A restore test that runs at home proves nothing about the day it is needed.** Delete the
  data folder, lock the vault and change the keyring *in the test*. Three separate faults
  appeared only then: no key outside the database, a key that only this machine's keyring
  could open, and a command that minted a new key on an empty folder.
- **A command that is asked to open must never create.** The restore went through the same
  set-up as every other command: make the folders, migrate the schema, unlock or set a
  passphrase. Each step is a kindness everywhere else and made this one worse. Decide what a
  command needs before the shared set-up runs, not after.
- **A test that injects a failure and watches the clean-up proves the clean-up.** *A torn
  write keeps no trusted name* passed with the file written straight under its own name,
  because the `except` removed it afterwards. A power cut runs no `except`. The invariant had
  to be read while the write was in flight: the folder, at the moment each file is forced to
  the disk.
- **A survivor is a test that is owed, or a line that is not.** Ninety clauses were broken on
  purpose, over two passes. Three survivors were tests that were owed — a file that had its
  name while it was still being written, a key file the disk cut short, a notice whose
  wording nobody read — and the first two were real holes in the proof. Two were lines that
  were not needed: a check the next call already makes, and a clause for a case no session
  can reach. Both were removed. One was a mutation that changed nothing, which is a lesson of
  its own: read what a mutation does before believing that it was caught, or that it was not.
- **A setting for a path brings the day the path is not there.** Making the backup folder
  configurable was one line. The unplugged disk, the blank value and the folder made at
  every start were the task.
- **Following a new setting to where it is read found that an old one is not.** The backup
  folder needed a way in, and tracing it showed the server has not read `.env` for a month.
  When a value's path matters, walk it end to end instead of trusting the sentence that
  describes it.
- **A change that fixes something and would start something is two decisions.** Putting
  `env_file` back is two lines and plainly what was meant. It would also hand the next start
  a passphrase, a data folder and a proxy identity from a file nobody has read in a month.
  The first is a fix; the second is the operator's.
- **Write what was run, and where.** The restore steps were tested in code and then typed by
  hand, in a container, on Linux, on an empty installation. The runbook says exactly that,
  and names what was not run: Windows, `setx`, real stock, a second PC.

## 42. What is true by accident has still to be decided

- **An accident that happens to match what someone wants is not yet their decision.** The
  server had read no `.env` for a month, because two lines were deleted in a commit about
  something else. When the operator asked for no `.env`, most of it was already so — and none
  of it was safe to leave as it was: three documents, two launchers and a bell notice still
  acted on the old belief, and nothing would have stopped the next tidy-up from putting the
  lines back. Deciding it meant a test that holds it, the launchers cut loose from the file,
  and every sentence that described the other world rewritten.
- **Do not import what you cannot vouch for.** The kind migration — read the old file once,
  write it into the database — would have handed the next start a vault passphrase, a data
  folder and a proxy identity from a file nobody had read since October. Name the file, list
  what is in it by name, and let the person whose settings they were choose.
- **A launcher that must know something before the app runs asks the app's own store.** Not
  a second file with the same value in it. The reader is as small as it can be — the standard
  library, read-only, one row — because it runs on a machine that may have nothing installed,
  and it prints only what somebody chose, so that its silence is the launcher's default.
- **For what cannot be run here, change little and say so.** `cmd.exe` is not in a Linux
  container. The three resolvers were edited to idioms already working in the same file, the
  tests read the text, the Python half was run as the launcher runs it — and the records say
  the batch files were not run, where the next person to click one will look.
- **A cache of a database has to be forgotten when the database is.** Fixing the cache's
  stamp made the cache believed, and at once a setting chosen in one test was the next
  test's. The bug had been there all along; it had been hidden by another.
- **A survivor can be the fixture's fault.** *Asking makes no database* passed with the
  read-only open removed, because the folder the database would have been made in did not
  exist either. A test of "nothing was created" needs a place where something could be.

## 43. A request that carries a key is told where it may not go

- **An ordinary HTTP request goes where the machine sends it.** The MCP server's first
  version asked `127.0.0.1` with `urllib`, which takes its proxy from `HTTP_PROXY` — and on
  Windows from the system's own settings — and follows a redirect with every header it was
  given. Its key would have gone to the proxy, or wherever a redirect pointed, and the app on
  this machine would not have been reached at all. The address was checked; the path was
  not. A request with a credential in it names its door, opts out of the proxy, and follows
  nothing.
- **Read a program as the client that will hold it.** Every rule had a test, and the server
  still answered `tools/list` with a shape a client would reject, and ended the session on
  one malformed line. Reading it as the client found those; the official client libraries,
  run afterwards, found nothing more.
- **A random value in a test is a fixture nobody chose.** `token.split("_")[-1]` was taken as
  the secret — and the secret has `_` of its own, so one key in twenty left three characters
  or fewer, which are in any JSON. It failed once in a full run. Take a value apart by the
  format that made it, not by how it usually looks.
- **Rank a known blemish by where it is seen, not only by what it does.** A `SyntaxWarning`
  in `tools_setup.py` was noted a day earlier and left open as low: it changes nothing the app
  does. Starting a fresh clone the way `start.bat` starts it showed where it is printed — in
  the start window, on the first start of a new PC, as one of the first lines a person reads
  there, looking like a fault. What should never happen is a failing test
  (`tests/test_no_source_file_warns_when_it_is_compiled.py`), not a line among the warnings.

## 44. An answer leaves before its transaction is committed

- **The response goes out first, the commit second.** A route's database session is a
  dependency with `yield`, and the framework runs what follows the `yield` after it has sent
  the response (`fastapi/routing.py`: `await response(...)` sits inside the request's exit
  stack). For a few milliseconds the browser knows something the database does not say yet.
  Almost nothing notices. A sign-in that makes the person it signs in does: the next request
  asked who it was, on a second connection, found no row, and `_principal_from_row` did what
  it does for a deleted person. With the last session went the vault.
- **Whatever hands out a credential commits first.** A token, a cookie, a link: once it has
  left, a request carrying it can arrive before the code that follows. The rows it stands on
  are committed before it exists (`_complete_login`), not when the request tidies up.
- **The test client cannot show this.** It runs a request to its very end before it returns,
  so the commit always won. 66 tests of the sign-in passed, and the first real one on a new
  PC failed. The race is written as a test by holding the first transaction open and asking
  on a second connection — no sleeps, and it fails every time on the old code.
- **A fast disk hides it.** The office PC never showed this; the commit there is over before
  the browser asks. The new PC's data is on a slower drive. "It worked on the PC it was written
  on" was true, and proved nothing about the order of two things that are not ordered.
- **When memory and the database disagree, believe both and ask what joins them.** The log
  said *signed in*, the database said *signed in, never signed out*, the process said *nobody
  is signed in and the vault is shut*. None was wrong. The sign-out was real and could not be
  written down, for the same reason it happened: the row it wanted to close was not visible yet.
- **A fix the size of the report leaves the fault where it was** (added 2026-11-18, the same
  evening). The first bullet above says it of *every* route, and what was mended was the
  sign-in. Two hours later the same log held three more: each import's own screen asked for
  the task it had just been handed and was told there was none. The lesson had been written
  down and not acted on. When the cause is a property of a door every request passes, the
  fix belongs at the door — and it was one function (`deps.db_session`, **D126**), not 205
  routes. *Whatever hands out a credential commits first* still stands, for its own reason.
- **Ask the framework before building round it.** It already had the switch: a `yield`
  dependency asked for with `scope="function"` is finished before the response is sent. The
  first fix did by hand, in one place, what one argument does for all of them.
- **A race can be asked without waiting for it.** Call the app as a server does and put the
  question inside the first request's own answer: the second request is made from the
  `send` the first one is handed. No sleep, no thread, and red every time on the old code —
  with the very sentence the log had.

## 45. Count it before calling two things the same

- **"The same question" was a guess with a reason attached.** A review found that the
  Telegram library redials a dropped connection by itself (T5). It was read, found true, and
  left: *switching it off moves the redial to the task's own retry, through the same exit,
  which is the same question.* Nobody had a number. The first real import gave one: the
  task's retry is one dial; the library's was a hundred and thirty, in forty-five seconds,
  under one account's key. The reasoning was sound and the premise was not measured.
- **What makes a count possible is worth more than the count.** The fix that mattered on
  2026-11-12 was not a fix: one sentence of the library's let through as a line of the app's
  own. Five days later it was the only reason a log read after the fact could say what had
  happened, how often, and beside which accounts.
- **Read the library's limit for what it limits.** `connection_retries=5` reads as *at most
  five*. It is five *failed* redials. One that connects starts again from nothing, with no
  pause — so the limit never applies to the one case that loops. A bound is a bound on a
  named thing; find the name before leaning on it.
- **A number that makes no sense as a number may be text.** *"1347703872 expected bytes"* is
  `HTTP`, less a header. A length, a port or an id far outside its range is worth one line
  of `int.from_bytes` before it is called corruption: it said who was really answering.
- **A row that says what happened can still hide what was done.** *"The exit is fine —
  Telegram did not finish the sign-in within 45s"* was true. So was *the exit was dialled a
  hundred and thirty times while we waited*, and only one of them was on the row.
- **Scope a fix to what was measured, and write the rest down as open.** The redial is off
  for a verification, where it was counted. It is on for a sale, where it was not, and where
  being wrong costs a buyer. That is not finished, and the note says so in those words.
- **And 190 of 204 dead was Telegram's answer, not the app's** — but that had to be shown,
  not assumed, on a project that has lost sessions to its own dials (§28). Time the first
  contact against the import; count the redials before it; read the data centre from the file
  itself; match the dead against the ledger. Then say it.


## 46. A wait ends on its own answer, not on a flag the step before it set

- **An exit test that is already true when the wait begins is not a wait.** The wait for the
  receipt ended on `buyer_acknowledged`, which the code request had set a minute earlier. It
  read as *wait until the buyer says it has the account*; it ran as *look once*. When two
  steps share one flag, ask what each step would do if the other had already run.
- **A double with no clock cannot be late, so nothing late is ever tested.** The in-memory
  seller drained its whole script at once; every receipt in the suite arrived inside the first
  five-second slice, and the fault lived for months beside green tests. A seller that keeps
  time — a line scripted to come twelve seconds on is not in hand before then — made it fail
  on the first run.
- **"Nothing new" and "nothing" are different answers.** A listen that times out hands back
  the chat as it stands. Charging only an empty answer as time spent, and remembering what was
  read only inside one wait, turned the same old bubble into a new line, a second transcript
  entry and a stage that walked backwards.

## 47. A stash belongs to the repository, not to the worktree

- **Every worktree of one clone shares one stash list.** On 2026-11-18 five worktrees of this
  repository were busy at once. A `git stash push -- <one test file>` in one of them, taken to
  set a test aside for a minute, was `stash@{0}` when it was made and `stash@{1}` ten minutes
  later: another worktree had stashed its own work in between. The bare `git stash pop` that
  followed reached for *that* — another branch's five changed services — and was stopped only
  because a file it touched had local changes here.
- **Name the entry, or do not stash.** Read the entry's message and hash first, apply it by
  hash (`git diff <base> <stash-sha> -- <path> | git apply`), drop it by the same hash. Better
  still, set a file aside as a copy outside the tree, or stage what is to be committed and
  leave the rest in the working tree: `git commit` takes the index, nothing else.

## 48. Read the design as its builder before planning it

- **A design that reads well can still ask for what the code cannot do.** On 2026-11-23 the
  browser sign-in (D210) was designed, shown to the owner and approved: one click in the exe, the
  website's *Allow*, and the app open. A fresh reader, told only to plan it from the document and
  to name what it would otherwise have to guess, read `services/auth.py` and found that nothing on a
  PC opens the vault without the password — the existing password-less way in
  (`_admit_by_handoff`) refuses a fresh installation and opens nothing when the vault is shut. The
  headline was not buildable as written.
- **It cost one question.** The owner chose *the password once per PC, then the browser* before any
  code existed; found during the build, it would have meant redoing slices already reviewed. The
  same read caught four protocol details — a `jti` in every proof, `DPoP` or `Bearer` per token,
  `ath` on the bound reads, a pending window that outlives the website's — each of which would have
  failed against the live gateway.
- **And the green baseline needs its own room.** The first full run in the new worktree shared the
  machine with an implementer's test runs, and ended in setup errors that the same file did not
  show alone. A suite runs with a temp root of its own (`--basetemp`), or alone.

## 49. Never run the whole suite in a worktree an implementer is editing

- **A test that reads the tree at run time reads whatever is there.** On 2026-11-23 the full run for
  D210 shared a worktree with the implementer of Task 5. One test
  (`test_a_route_hidden_from_the_schema_is_named`) failed on the half-written draft, passed 8 of 8 on
  the clean commit, and the run then never exited — over forty minutes after 100%, its summary
  unflushed — and had to be killed.
- **Run it somewhere nobody writes.** A separate detached worktree at the commit under test, with a
  temp root of its own. The result then names the commit, not the minute.

## 50. The release gate runs the web style gate too

- **A merge while CI is off is not checked, and the server checks it anyway.** PR #117's
  `text-[34px]` in `JourneyFrame.tsx` passed because nothing ran on `dev` (D209). The server's
  release gate runs `npm run gate` (`deploy/ci-on-server.sh`), so the deploy would have stopped there.
  It was found by chance, by Task 6's implementer, and fixed in `4b74131`.
- **Run `npm run gate` locally before merging a change under `app/web`.** The unit tests, the
  typecheck and the build do not catch an arbitrary `text-[…]`; the style gate does.

## 51. Typing into a server console over VNC: force the capitals

- **`vncdotool` sends a shifted symbol unshifted** unless it is given `--force-caps`: the symbols
  that need Shift arrive as their unshifted keys.
- **Check the result from outside** — here, an SSH login with the new key — rather than trusting what
  was typed on a console nobody can copy from.

## 52. The hub's phases 3 to 6 (2026-11-24 and 25)

- **pg8000 reports a CHECK violation as `ProgrammingError`, not `IntegrityError`.** A test that
  expects the database to refuse a row catches `DBAPIError` and matches the constraint's name.
- **A parametrized time is fixed when the module is collected.** "A minute from now" written in
  `@pytest.mark.parametrize` was in the past by the time a long run reached the test; times are
  computed inside the test, relative to when it runs.
- **A check that reads tables under row-level security must ask as staff itself.** Called without
  it, the anchors check saw no entries and reported every anchor broken. A function whose answer
  depends on seeing every tenant sets that up itself rather than trusting its caller.
- **A stand-in that always does the right thing cannot test the wrong one.** The fake hub sealed
  each file to the desktop's current key, so the branch for a file sealed to an old key was never
  reached until the fake was given a knob for it.
- **A killed remote test run can leave its database container behind, and the next run hangs on
  it.** Remove it before starting (`docker rm -f hubtest-pg`), and give the run a timeout inside
  the container so a stall prints where it stopped.
- **Electron 45 downloads its binary on first use.** `npm install` alone leaves no `dist/`; run
  `node node_modules/electron/install.js` (checked against the package's checksums) once.
- **Git Bash will not take a heredoc holding some non-ASCII characters** (and a long one may fail
  to parse at all): the script goes into a file, and the file is run.

## 53. Lanes, copy completion, AAD names & door keys (2026-11-29)

- **Every handler and job must belong to a lane by test, not memory.** `hub_sync`,
  `hub_alerts_check`, and `hub_anchor_copy` sat in `worker.py` with no lane in `lanes.py`, so
  the worker never claimed them. `tests/test_every_task_kind_has_a_lane.py` (`11f5e43e`) fails
  whenever a handler or scheduled job lacks a lane.
- **Polling an endpoint must not say `done` while its copy task is still queued.** `GET
  /imports/{id}/scan` returned `done` before the copy task finished, causing React to loop
  (`11f5e43e`). Report active copy work cleanly via `_still_being_copied` and `runFollow.ts`.
- **Keep vault AAD field names backward-compatible.** Older rows sealed under `"twofa"` vs
  `"twofa_password"` raised decryption errors when read (`bbd2c4d5`); keep fallback AAD decoding in
  `reveal_secret`.
- **Do not pass worker-only sealing keys to edge hub containers.** `hub-worker`'s `blind_key` must
  stay inside the no-egress worker; derive a domain-separated `offer_key` (`SABA_HUB_OFFER_KEY`
  or HKDF/HMAC from `SABA_HUB_SIGNING_KEY`) for `offer_marks` on `hub` (`h014`, `bbd2c4d5`).
- **Windows virtualenv launchers spawn a child `python.exe` (`todo.md §28`).** On Windows `.venv`,
  `subprocess.Popen.pid` is the launcher PID, while `serve.lock` records the child interpreter's
  PID (`os.getpid()` inside the server process). Tests asserting the lock PID must read it from
  `serve.lock`.

## 54. A gate without its tests, a task that refuses itself, a folder that moves (2026-11-29)

- **Push after the whole suite, not after the tests you wrote.** `11f5e43e` went out on its own
  hundred tests while the full run was at 12%; five tests elsewhere held the old answer, the
  gate failed on `main`, and the way through that was found was to take the tests out of the
  gate. Thirteen failures went in behind that in three hours.
- **A gate that fails is repaired, not narrowed.** The tests were right each time. Cutting them
  hid a new Telegram call with no deadline entry, a route with no caller, and a pin that
  approved nothing, until somebody ran the suite by hand.
- **"Is another task on this account?" must not count the task that asks.** Work queued from
  inside a task is queued by a task on that account, every time. `worker.current_task_id` says
  which one is asking.
- **A note must say what happened, not what usually does.** *a reset is already queued* was
  written for every reason a reset was not queued.
- **Renaming a data folder is moving it.** One rename by the file system before anything opens
  a file; the old place used as it is when the rename is refused; the absolute paths the
  database holds rewritten at the next start; and the keyring's name left alone, because that
  is not the folder's name and a pepper filed under a new one opens nothing.
- **A tool call's text is JSON first.** A backslash meant for a file is written twice in the
  call. A script written through a heredoc lost half of its backslashes that way, and its
  patterns matched nothing.
- **The repository the website builds from is part of every PC's trust chain.** The website's
  build watcher reads one repository's releases, and every installed PC updates from what it
  publishes. Pointing it at another name (`cdf1e8a`) would have sent updates from wherever that
  name led; a change to it is checked end to end (watcher, release, a PC that updates) before it
  is merged.

## 55. A server that closed, and a start that looked dead (2026-12-22)

- **Backups that share a bill with what they back up are not backups.** The server was switched
  off over a bill, and every copy of its data was on its own disk; taking them off it (H-03) had
  been open for a month. The first thing a new server gets is a backup that leaves it.
- **Something that takes minutes says so, and keeps saying it.** *Starting project very soon*
  over eleven silent minutes reads as a hang, and a person who thinks a window has hung clicks
  it — which, in a console, is what hangs it.
- **`cmd.exe` reads a batch file while it runs it.** Whatever comes after a command that runs for
  hours is read hours later, from whatever file is there by then. The last thing a launcher
  does is one statement.
- **`call :x & exit /b` returns 0.** After `&`, a bare `exit /b` on a file's own level forgets
  the code; `call exit /b %%errorlevel%%` keeps it. Measured, not reasoned: each of five endings
  under each of four callers, against the real `cmd.exe`.
- **"Something listens on the port" is not "the app is running".** Ask it the app's own question
  and read what kind of answer comes back.
- **Ask the thing, not the folder.** `.venv\Scripts\python.exe` being there said nothing about
  pip; a file's presence is not the answer to *does it work*.
- **One door out is one place to stand in.** Every call to the sign-in server went through one
  function (`infra/center._client`), so answering in its place was one transport, with nothing
  to hunt down. The same is why a sign-in in local mode keeps its lockout and its audit trail:
  nothing above that door knows.
- **Where a rule protects somebody, the easy way keeps it.** A click turns local mode on only
  where the server has vouched for nobody; where it has, the seven days stand and the other way
  must be asked for by name.
- **A test of a child process sets the child's environment.** The test for unbuffered output
  would have passed wherever the shell already had `PYTHONUNBUFFERED`; it takes the variable out
  first.
- **A sentence in a decision record is a test not yet written.** D261 said a token made in local
  mode is *never shown to the server*. One call of seven kept that. The rule moved to the one
  place a token leaves from, and the test asks every call.
- **Run it as a stranger would.** The new `start.bat`, started for real on a fresh copy without
  Administrator, failed in sixteen seconds on something no test had: a file the PC's first
  start left in pip's cache. Three of today's nine defects were found by that one run.
- **Two names that differ by a capital are one name on Windows.** `fromCenter.ts` beside
  `FromCenter.tsx` was read in its place by the type checker here, and would have been two
  files on the server that builds the release.

## 56. A rule kept at one door, and a red test with the wrong name on it (2026-12-23)

- **When a rule says *not*, list everything that could do it.** D140 said *not dialled* and was
  built where the dial of that day came from, the import. Three buttons dialled the same number
  through another door for five weeks (§36, once more). The list was made this time by pressing
  every door on a scratch copy, and it found two worse than the one reported.
- **Seven doors are closed at the one place they lead to.** The refusal at each door is for the
  person who presses it. What makes the rule hold is the refusal where the dial is built, which a
  door written next year meets as well (§40).
- **A guard that asks about a state is passed by whatever changes the state.** The refusal asked
  about set-aside numbers, and an hourly pass took them out of that state by itself. List what
  *leaves* the state as well as what dials.
- **Measure a query at the size it will meet.** It answered at once over a test's three messages and
  took 8.6 seconds over 20,000. The test that holds it now reads SQLite's plan, not a clock.
- **Have it read by somebody who did not write it, before the commit.** 90 tests were green and 37
  sabotaged conditions caught, and all of them asked only what their author had thought of.
- **The place that asks a question can file its answer.** Five passes learned that an account was
  signed out, and one of them wrote it down: the one that was switched off.
- **A red test can be red for nothing.** Three of a new file's tests failed on the old code because
  the pass they press had stopped earlier for want of a chat, not because of the defect. They
  went on failing on the new code, which is what gave them away.
- **A query that acts is a door.** *Fresh exit · N* takes its rows from a `WHERE` and asks no
  function about them. A rule given to the function alone would have left it open.
- **One rule in Python and in SQL is written once, or a test asks both.** It was written twice, with
  every shape a hand-over leaves put to the two. A day later the rule grew, and the conditions
  were made one list that both read. The test stayed.
- **"Fails on untouched code too" is not a diagnosis.** A red test was carried for two weeks as a
  known failure of the PC, under a cause nobody had checked. Three calls with three spellings
  showed another one, in our code.
- **A test of Windows' paths gives them as text.** Built from `tmp_path`, both sides are written in
  the machine's own way, and Linux could not see what Windows failed on.

## 57. A connection is not an answer, and a check with nobody to answer it (2026-12-23)

- **Ask the thing you need, not its neighbour.** The proxy check connected to Telegram's web page and
  said *ok* 972 times of 973, on a day when Telegram itself was not reached 48 times through the same
  gateway. A connection that opens shows that something accepted it.
- **Mend every caller of the wrong question.** It was found on 2026-11-18 and mended for one button. The
  health check, the import's review, *Test*, the connect and *Change proxy* went on asking it for five
  weeks. *Change proxy* was written down as open and forgotten; a search for the old address found it.
- **When the app is not sure, it asks, and it keeps the answer.** A list that comes back every minute
  after *no* is one people learn to close. The answer is a person's, with a name and a day, and only
  something nobody had read opens the question again.
- **A person answers what they were shown.** *Is it newer than the click?* was the wrong question: what
  was written yesterday can arrive a minute after the answer. Send back what was shown and compare
  that; no clock is in it.
- **A test that fails by itself makes every sabotage look caught.** One flaky test stood in the file that
  a dozen sabotages were judged by, and later a scratch copy without the web and hub files kept two
  more files red. Run the unbroken copy first, and count nothing that a red file has caught.
- **A refusal nobody sees is not a guard.** *No network* is an answer the app takes and goes on with, so
  a test that asked a real host passed for months. The guard refuses, and also fails the test. In the
  first full run it named a file nobody had suspected, whose app asked a buyer's website for prices.
- **Look at the screen.** Types, tests and gates were green while the reason beside each number was
  squeezed to one word a line and a floating bar covered a row.
- **A sabotage that survives names the test that is missing.** Several of the 63 did. The code was right
  each time, and nothing held it: a deleted account, a stock larger than one question, a note that was
  already there, a person's other actions, a permission; then the column of an index (its name alone
  was asked for), two of Telegram's answers, and that the guard fails a test and does not only refuse.

## 58. Forty thousand rows: count them, do not build them, and give every answer a size (2026-12-23)

- **A statement's time is not a request's time.** The bell spent 134 ms in the database and 4 seconds
  in Python, building an object for each of 40,000 exits to count them. Time the request, and in the
  test count the objects built (a `load` listener), not only the statements.
- **Count the questions, then look at how each is answered.** The list of exits asked 40,004 questions:
  3 seconds in the database, 62 in all. And a count of questions does not show a bad plan. Inside a
  question that is asked again for each account, `ORDER BY … LIMIT 1` walks whichever index is
  already in that order: every sale, for every account. Say it as *none later* and read the plan in
  the test (`EXPLAIN QUERY PLAN`).
- **A limit of the engine is a day on the calendar.** SQLite takes 32,766 names in a statement. A list
  with one name for each account is answered until the stock passes that, and stops on the day the
  stock is largest. Such a list is a subquery, or is asked in parts.
- **Measure at the size that hurts, with made-up data.** Every test passed on thirty rows. A scratch
  database the size of the owner's, and a script that asks what each page asks by itself, found
  thirteen things in an afternoon, the costliest first.
- **What a page asks on a timer is asked for ever.** The costly ones were not clicks: the footer every
  30 seconds, the bell every minute, the exits every 30 seconds. Read the timers of a page before its
  buttons.
- **A fix is a guess until it is timed.** The new poll of the health scan took 68 seconds, more than
  what it replaced, for want of one index. It was found because it was timed before anything was
  built on it.
- **Every list has a size, and says what it left out.** What fits, the rows that need a person
  first, the counts of everything, how many were left out. Once a list is cut, its filters must be
  the database's: a filter over the rows that arrived says *none* about the rows that did not.
- **A request that takes long is two that do not.** Asked for, then asked about. The page can show
  how far it is, and can stop it.
- **Put the threads where the waiting is.** A pair's time was the disk confirming three files, so
  four pairs wait there side by side and their rows are still written one at a time. Twelve imports at
  once would have queued at the one writer and gained nothing.
- **What needs the machine to itself waits for the long thing.** A drain that stops every lane for
  as long as an import runs is paid by everything else. It waits, and holds only what would make it
  wait longer.
- **A linter's "unsafe fix" is unsafe.** `dict(result)` on a SQLAlchemy `Result` reads it as a
  mapping, because it has `.keys()`, and fails. `dict(result.all())`.
- **A test written after the code is proved by breaking the code.** The exits test passed at once.
  The old code was put back for a minute, the test failed, and only then did it count.
- **A test of *never together* must first bring them together.** The test that two files for one
  number are never in hand at once passed with the guard taken out: its two files were never next
  to each other in the folder. Put the two side by side, slow the first, take the guard out and see
  the test fail. Then it holds something.
- **A request's first write takes the writer until the request ends.** The request that queues
  twelve folders queued the first and then looked at the second, with a `.zip` to unpack. Look at
  everything first, write last, and say so in a test that asks for the writer from outside.
- **Holding one thing back hands its place to the neighbour.** The backup held the next folder, and
  a selling run took the gap; the backup then waited for the run, and the next folder went in under
  it. When something waits, list what else can begin in that wait and would make it wait longer.
- **A list that is cut cannot be put in order by the table that shows it.** The filters were moved
  to the database and the table went on sorting 500 rows of 40,000 by itself. Whatever the browser
  used to do over every row is a question for the database once the rows are not all there: the
  filter, the order, the count on a tab, the words for an empty group.
- **One number in two languages needs a test between them.** The page's fifty folders and the
  server's fifty were two constants. A test reads the page's file and holds them to each other.
- **`copy_context()` copies the context of the thread that calls it.** Called inside the function a
  pool runs, it copies the worker's own, which is empty. Copy where the work is handed out.
- **The gates that read every file only run with every file.** The test that the screens and the
  server agree failed in three places and was not in any run made while the work was written. Run
  the whole suite before saying a change is done, however long it takes.
- **Opening a file to write it empties it first.** A write that failed on a bad argument left a
  test file of this work at nothing, and git had never seen the file. Write beside the old file and
  move the new one over it; and what is not in git yet has no second copy.
- **The machine's own housekeeping is part of the bench.** This PC empties its temp folder once a
  day, by a script of the owner's. A run that lasts an hour, and the files it reads, do not live
  there; and what a long run measured is written down while it runs, not at its end.
- **A review after the work reads what the tests took for granted.** Every test passed, and a
  reader that had not written the change found the writer held across a disk, the backup that lost
  its turn and the table that sorted a part. It reports; the mending is still test first.

## 59. Reading can leave files behind, and a credit is not a withdrawal (2026-12-25)

- **`mode=ro` on a database in WAL mode makes files.** With the app closed, a read-only connection made
  `app.db-shm` and `app.db-wal` and left both in the data folder. With no `-wal` file there is nothing
  to merge, and `immutable=1` reads the database and makes nothing. With one there, `immutable` misses
  the newest rows: `mode=ro` alone is right then. Compare the folder before and after in the test.
- **Ask what a word means before it is the name of a column.** *Verified* reads as money received. In
  the code it is a buyer's word that a balance went up, and nothing records the money leaving it.
- **What is hidden in one column is looked for in the others.** The sales CSV masked its phone column and
  gave the same number in the buyer's sentence beside it. The test asks the whole file for the number,
  not the column.

## 60. Two editors of one text, and one key that is two events (2026-12-26)

- **One key press can be two events, and the second one reads the past.** Escape closed the box, and closing it
  fired blur. Both ran before React drew anything, so the save on blur read the words Escape had just thrown
  away. What the next event must see lives in a ref, not only in the state.
- **A text with two editors needs one set of rules.** The cell and the panel each had their own, and each was
  wrong in its own way. A rule that is one hook under two layouts can be tested once, and cannot drift.
- **When a control is replaced, write down what the old one did.** *Save* and *Cancel* took the place of a save on
  blur. Nobody asked what now happens on the other ways out, and the comment went on describing the old one.
- **A box over a text that others write too must not send the whole text back as it was.** Send what it was
  typed over as well, and let the server, which has the text of this moment, keep what was added since. The page
  cannot do it: it has not always read the line yet. The first fix was in the page, and a review found the case.
- **What is held for later belongs to one holder.** Refused words were copied from the cell to the panel, saved
  there, and written back by the cell when its row went away. They are moved now, not copied.
- **Click through every way out, before the change and after it.** One script went through them all in a minute.
  The run before the change is what shows that the script can see the defect at all.
- **Look at the frames, not only at the end.** The saved note was right, and for 70 ms the old one was back on
  screen. A script that wrote down what the cell showed, frame by frame, found it; every other check had passed.
- **An object that two holders share is replaced, never changed.** A refused draft was handed from the cell to the
  panel. The panel marked it *sent*, and the cell's own box could not be typed in or closed again.
- **`pytest -q` here is `-qq`.** `pytest.ini` has one already, and the second takes away the line with the count.
  Leave it out when the count is what you want to read.

## 61. A buyer is what its bot says, not what its name suggests (2026-12-26)

- **Open the bot before writing down how it works.** Three presets had been written from guesses, and all three were
  wrong. The menu Telegram shows beside the message box settled it in a minute: two bots with the same menu are
  one program under two names.
- **A copy of a configuration drifts, and nobody is told.** The same thing was found on 2026-12-09, for one template of
  three, and only that one was mended. When one copy has drifted, look at the others that day.
- **A greeting can be a refusal.** The run waited for *an answer* to `/start` and took any answer for a yes.
- **A warning at every pass is a wrong measure or a real fault, never noise.** *Near the message limit* stood in the log
  twelve times. The number beside it was over the limit, which cannot be.
- **What a program adds by itself must not ring its own alarms.** Three buyers nobody has sold to would have made
  every pass FAILED. Ask of each new row: which warnings read *nothing yet* as *something has broken*?
- **"It was the load" is a guess until the second run.** Two tests passed alone and were put down to a busy PC. They failed
  again on a quiet one: another test had left a lock. A small plugin that names the locks held after each test found it
  in one run.
- **A default in a request is an answer.** *No commands* from a model's default and *no commands* from a person look the
  same to the service. Pass on what was said (`exclude_unset`).
- **Two switches that only work together are one switch.** The second is only ever the reason why the first does
  nothing. And the question before it must name what both allow.

## 62. What the page works out from fifty rows is not about the list (2026-12-26)

- **A total, an order or a filter made in the browser is about the page in hand.** It is right until the stock is
  longer than a page, so it passes every try on a small copy. Ask of each figure: of what is this the count?
- **Two answers to one question part sooner or later.** *Ready* and the run's own refusal, the row's state of a sale
  and the filter's. One function, or a test that asks both and compares.
- **A button that is always refused is a wrong sentence.** Let the row carry the server's reason, from the rule that
  refuses, and the button can say it.
- **`pytest … | tail` ends with tail's exit code.** Write pytest's own (`echo "rc=$?"` right after it, with the output
  in a file), and read the lines that say FAILED. A 0 from a pipe is no result.
- **A test that compares two answers has to reach the question.** With no script on its buyer, the run gave another
  reason first. Check which reason was given, not only that there was one.
- **Something nobody can see still takes room.** An invisible button held two lines at 28 px each. Measure the
  tallest thing in the cell before looking for padding.
- **A click goes to what holds both ends of the press.** Text chosen in a panel and let go outside it is a click on
  the ground behind it. Remember where the press began.

## 63. A preview that has its own rules is a second program (2026-12-26)

- **Let the preview ask the function that does the work.** The pre-scan and the import had each their own answer to
  *is this number new?*, and they parted in three cases. Neither was wrong by itself.
- **A file's name is what somebody called it.** Windows adds ` (1)` to a copy, and the digits of that are digits. When the
  file says inside who it is, hold the two against each other.
- **A state that nothing leaves is a defect, also when the state is right.** *No exit, so not dialled* was correct, and
  nothing ever gave it one. Ask of each refusal: what ends it?
- **What a program skips, it has to say.** A folder too deep and a folder that could not be opened looked like an empty one.
- **A test that fails on the other system only may be a test that never did its work there.** `SO_LINGER` takes two
  shorts on Windows and two ints on Linux. The call was refused, the helper's thread ended without a word, and the
  line that should have been reset was silent. A helper on a thread must not fail in silence.
- **A test that needs a package the PC does not have should say so** (`importorskip`). Four red lines at every run teach
  people to read past red lines.

## 64. Figures side by side are read as a sum (2026-12-26)

- **Numbers in a row are added up by whoever reads them.** *41 · 30 · 5 · 9* over 50 was right four times and wrong together. Show
  parts of one total, let one part be *the rest*, and test that they add up.
- **A figure that is a link has to open that many.** The count was the server's and the link was the page's, and they were two
  questions. Ask both in one test, with one row in every state there is.
- **Press everything once.** 660 tests were green with a link that opened an empty list. A script that pressed each figure and read the
  answer found it in two minutes.
- **An animation says that somebody moved something.** Let it run for a press and not for an answer that comes in.
- **A colour has a meaning in each theme.** The accent is orange in one and red in the other, and red is *dead*.
- **An ID that follows from the row needs no column,** as long as no row is ever deleted. Say so where the rule is, or somebody will
  add a delete.
- **A proposed fix is a guess until it is measured.** A review named `locationbar.visible` to tell the app's own window from a tab.
  It is true in both, in Chrome and in Edge, and the fix would have taken the close button away for good.
- **After a behaviour is changed on purpose, the older tests of it are found by the whole suite only.** Two still asked for the
  old words, and the files run by hand beside each change had not shown it.

## 65. What a refusal writes is taken back with it (2026-12-26)

- **An error takes the transaction back, and what the error was meant to cost goes with it.** Five wrong PINs forgot the key's copy and
  wrote five rows, and the 401 that said so undid all of it. Commit what a refusal takes before it is raised.
- **A test with a session of its own does not see that.** It calls the service, looks in the same session, and finds the row. For
  anything that is refused, go through the route and look from outside.
- **A rule in a decision is not code.** *A session is held once* was decided, written down and ticked, and nothing did it. For each
  sentence of a decision, name the test.
- **What made a defect harmless can be the next thing mended.** A copied session was an account that nothing could dial, until every
  account was given an exit. Ask of each mend: who was safe because this did not work?
- **Made-up things that are all alike hide what tells the real ones apart.** Every session in two test files had the same key, so no
  test about copies could have failed. Give each what the real one has of its own.
- **3,726 green tests, and two faults that would have cost accounts.** Readers who had not written the change found both, by trying it:
  names nobody had thought of, a second window, a read held open. Let them read before the push, not after.
- **A pass with a limit, and rows it can only refuse, stops at the first 25 of those.** Take first what can be done.
- **Look for every place that keeps an answer.** *Shown once* was true of the screen, and a table for repeated requests kept it for a day.
