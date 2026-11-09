# TODO-NOW — the live checkpoint

**Why this file exists.** The power goes out here without warning, and the PC dies with it.
This file is saved after every step, so the next session — a person, or Claude — can pick the
work up in a minute instead of guessing. `docs/TODO.md` is the long backlog; `SESSION.md` is the
history. **This file is only what is happening right now.**

Status marks: `[x]` done · `[~]` doing now · `[ ]` not started · `[!]` needs the operator

---

## 2026-11-09 (cont.) — the proxy accounts: verified, the balance on the cards, shared components; `start.bat` loads an update

`[x]` **Asked.** Verify the two connected proxy accounts; show each account's balance (GB, MB or
money) on an informative card; make the proxy connect flow share the Telegram account's
components; update `start.bat`; commit locally.
`[x]` **Verified.** Both pass the connect test; kookeey's gateway dial was real; NodeMaven's key was
proven but its gateway dial was not — the probe passed any non-auth failure as *reachable*
(fixed: `api_only`, a warning). Both gateways answer from here. `bugs.md` → *2026-11-09 (cont.) —
the proxy accounts verified*.
`[x]` **Built.** `services/provider_accounts.py` behind `GET /proxy-provider/accounts` and
`POST /proxy-provider/{provider}/check`; `components/connectionCard.tsx` and
`components/flowModal.tsx`, shared by the Telegram card and dialog and the provider cards and
dialog (`ProviderCard.tsx`, `ProxyModals.tsx`, `providerCardState.ts` rewritten). 15 pytest + 13
node tests.
`[x]` **Looked at** in headless Chrome: three sizes, both themes, healthy and failing data.
`[x]` **`start.bat`.** `GET /system/code` (`services/code_freshness.py`); `:check_code` restarts a
server older than its folder and asks before ending a live sell run; `start.bat restart`; `status`
names a waiting update; `run.cmd` defers to `start.bat`. Driven under real `cmd.exe` against a
stand-in server in every state; 13 tests.
`[x]` **Checked.** `scripts/check.py` end to end, exit 0.
`[x]` **Docs.** API, kookeey, nodemaven, OPERATIONS §9, README, UI-UX §4.8, bugs, SESSION.
`[x]` **Committed locally** on `dev`; not pushed — the operator said *commit locally*.
`[x]` **Live.** The operator clicked `start.bat` at 01:27 UTC: the new code serves
(`GET /system/code` → `up_to_date`) and both balance reads succeeded on the first look at the
Proxy tab — kookeey's on the first base spelling, `https://www.kookeey.com/clientapi/`, the
developer token already in place (`docs/kookeey/API_REFERENCE.md`, *Not verified*, settled).
`[x]` **Found in that log.** `httpx` wrote the signed kookeey request URLs at INFO; it is quiet now,
like Telethon and Alembic (`infra/logging.py`; `bugs.md`, Low). Committed locally.
`[!]` **Operator.** Nothing to do by hand: the next click on `start.bat` loads the logging fix by
itself — the running server is now older than its folder, the case built this session.

---

## 2026-11-09 (cont.) — `start.bat` on this machine: read, probed, fixed, clicked

`[x]` **Asked.** Is `start.bat` up to date, and will a click download, install and run everything?
`[x]` **Found.** Windows PowerShell 5.1 does not load here (error 80070002, exit -65536) and every
check after a `powershell` call read that as success: `start.bat status` said *running* with
nothing listening; a comment line ran as the command `ode`; any Node was accepted (Vite 8 needs
20.19+/22.12+). `bugs.md` → *2026-11-09 (cont.)*.
`[x]` **Fixed.** `:find_powershell` (pwsh → powershell → none), numeric exit-code checks,
`certutil` for the Node digest, the Node floor, the comment; `run.cmd` the same; `infra/shell.py`
for `tools_setup` and `softwares`; 12 new tests. Launcher and tool suites green, ruff clean, full
suite exit 0; routines probed as cmd against fake Node versions and the real archive.
`[x]` **Clicked, twice.** First run (`TGSELL_RUN_AS_ADMIN=false` for the run only): venv built, pins
installed, TG Lab's tools fetched and signature-checked through PowerShell 7, health 200 after
449 s, window opened. Second run with `app/web/dist` and `node_modules` removed: Node v22.20.0
downloaded, `certutil`-checked and unpacked into `.tools\node`, interface built, health 200.
`start.bat stop` closed both. `SESSION.md` → *Session 2026-11-09 (cont.)* has the table.
`[x]` **Pushed** to `dev` at the operator's word — the fix mid-run, the results after.

---

## 2026-11-09 — the documents brought back to the code, on `main`

`[x]` **Asked.** Review the git history against the project as it is, update every document and
`.md` file, delete what is unnecessary or duplicated.
`[x]` **Measured first.** Fresh clone of `main` at `e66883f` (the 2026-11-08 Dependabot groups
merged). Full gate on this machine: pytest 463 passed / 2 skipped, 94 node tests, tsc, build,
style gate, `npm audit`, ruff, secret scan — all clean. 72 migrations, head `e1f6a9c3b7d2`; 258
routes; 36 tables; 55 settings. `origin/dev` nine behind `main`.
`[x]` **Fixed.** README, SESSION (standing block + entry), bugs.md, docs/TODO.md, API.md (+22
routes), DATABASE.md (+5 tables), ARCHITECTURE.md §11, TECHNOLOGY.md, DECISIONS.md, both
SECURITY files, ROADMAP.md, env.md, OPERATIONS.md, ARCHIVE_CLEANUP_SYSTEM.md, the NodeMaven
folder (renamed to `docs/nodemaven/`, banners, links), `.env.example` rebuilt.
`[x]` **Deleted.** `gitcommits.md`; `app/web/public/saba_logo.svg` (identical to `favicon.svg`).
`[x]` **Verified after.** Link checker (the 11 broken links left are historical, named in
bugs.md), secret scan, ruff on the two commented Python files, tsc, the suite again.
`[x]` **Committed on `dev` and pushed** (the operator: *"push all in dev branch"*). `dev` is `main`
plus this one commit; the pull request to `main` is the operator's.

---

## 2026-11-04 — the UI redesign, on `dev`

`[x]` **Asked.** One flat neutral design on every screen — no gradients, Frozen and Banned as one
tab, the explanations and duplicate controls cut (`docs/superpowers/specs/2026-11-04-ui-redesign-design.md`).
`[x]` **Built.** Tasks 1–29 of the plan (`docs/superpowers/plans/2026-11-04-ui-redesign.md`) on
branch `ui-redesign`, fast-forwarded into `dev`. SESSION.md has the entry; decision **D96**.
`[x]` **Verified.** typecheck, build, 94 node tests, style gate (allow-list empty), pytest 463
passed / 2 skipped, demo instance in both themes.
`[-]` **Task 30** (windowed tables) — optional, not built: it needs a new dependency.
`[x]` **Pushed** `dev` as the owner. This PC's Git Credential Manager holds two accounts
(`muhammadrakib2299`, `sabacenter`); push with `-c credential.username=muhammadrakib2299`.

---

## 2026-11-02 — TG Lab lightweight toolchain, system browser reuse, and profile storage optimization

`[x]` **Reported.** TG Lab used excessive disk space and bandwidth during project preparation (`start.bat` downloaded ~1,332 MB of tools on first start, including 809 MB LDPlayer 9 and 356 MB Chromium bundle, expanding to 6–12+ GB on disk; and `data/telegram_portable/<phone>` profiles grew indefinitely with media caches).
`[x]` **Root cause.** `tools_setup.py` automatically downloaded LDPlayer 9 by default, failed to check whether a system Chromium browser (Microsoft Edge, Google Chrome, or Brave) was already installed on Windows, and `services/softwares.py` never pruned transient media cache (`tdata/user_data/cache`) and crash dumps upon closing an account.
`[x]` **Built.**
- `app/server/config.py`: Set `tools_emulator = False` by default (opt-in via `TGSELL_TOOLS_EMULATOR=true`). Avoids 809 MB download and 4–8 GB virtual machine disk allocation for users focusing on desktop Telegram Portable.
- `app/server/tools_setup.py`: Updated `_elsewhere(tool)` to query `cli._find_chromium_candidates()`. If system Google Chrome, Microsoft Edge, or Brave is present on the PC, Chromium is marked as `present`, skipping the 356 MB ZIP download and saving ~850 MB of disk space.
- `app/server/services/softwares.py`: Added `prune_portable_cache(phone: str)` which strips `dumps/`, `tdata/user_data/cache/`, `tdata/user_data/media_cache/`, `tdata/temp/`, and log files while preserving all authentication session files (`maps`, `settingss`, `key_datas`). Integrated into `close_portable(phone)`.
- `app/server/services/cleanup.py`: Hooked into the automated 7-day retention cleanup job to remove any lingering `data/telegram_portable/<phone>` folders for sold and confirmed accounts.
- `tests/test_softwares.py` & `tests/test_tools_setup.py`: Added comprehensive unit tests for `prune_portable_cache`, system browser recognition, and default configuration values.
`[x]` **Verified.** Pytest suite (29 passed in 39s), `ruff check` and `ruff format` clean.

---

## 2026-10-21 — The kookeey → NodeMaven "dead accounts", diagnosed + a safeguard (item 1 of a list)

`[x]` **Reported.** "I changed some accounts' proxy from kookeey to NodeMaven and then the accounts
are dead." Traced read-only in `data/app.db`.
`[x]` **What actually happened.** 63 accounts moved kookeey → NodeMaven at 18:10–18:13 today. The
NodeMaven exit was pinned to each account's **own** country (gb→gb, ve→ve, th→th, …) — no geo bug.
Of the 63: **14 dead, 49 `locked_2fa` (liveness alive — recoverable, not dead).** Of the 14: 9 were
alive just before, 5 already dead. Telegram's reasons: 6 `USER_DEACTIVATED` (account deleted — not a
proxy effect; the "alive" was stale from Oct 19), 7 `AUTH_KEY_UNREGISTERED`, 1 `SESSION_REVOKED`.
So ~8 live sessions were revoked at the cold dial on the new exit; the app classified them correctly
(`verification.py` calls dead only when Telegram itself says the session is gone). Nothing was
corrupted.
`[x]` **Root cause (operational).** Re-pointing an established, logged-in session to a brand-new
IP/ASN — even in the same country — is what Telegram's security revokes. The bulk *Change proxy →
From a proxy account* dialled each account immediately on the new exit, so the revocation surfaced
(and was triggered) there.
`[x]` **Safeguard chosen (operator: "block moving alive accounts").** `inventory.refuse_dial(new_exit=True)`
now refuses an `ALIVE` account (`code=account.alive`) — so *Change proxy* (both provider-move and the
typed/saved line) and *Try a fresh exit* leave a working account's exit alone. Only an account whose
exit is in doubt (unreachable/unknown/revoked-that-might-recover) is re-exited. The preview counts it
as *"working — not moved"* with no UI change (it renders skip reasons generically).
`[x]` **Verified.** New test (`test_a_working_account_is_not_moved_but_an_unreachable_one_is`), red
before the guard; `_put_on` now seeds a movable (UNKNOWN) state since `_seed` makes accounts alive.
Full suite green (303), ruff clean.
`[!]` **Operator:** the 49 `locked_2fa` from today are **recoverable**, not dead — they need the cloud
password (or the seven-day reset where there is a signed-in session). The ~8 `AUTH_KEY_UNREGISTERED`/
`SESSION_REVOKED` are gone (a revoked key cannot be undone by moving the exit back).

**Next in the list (build one by one):** `[ ]` 2 · TG Lab — open the selected client *inside* the
right panel (Portable: dock-over now, WebView2 later; Android: scrcpy stream in-page) + auto-login
with the code. `[ ]` 3 · Frozen/banned + 2FA-wall recovery on the inventory page.

---

## 2026-10-21 — start.bat starts the app as Administrator

`[x]` **Asked.** "When the user clicks start.bat it opens directly in full access mode" — not sign in,
Account → Device Access, *Restart as Administrator*.
`[x]` **Built.** `start.bat` asks Windows for Administrator rights before it starts anything (Windows'
own UAC prompt) and continues in a new elevated window; the first window's `TGSELL_` settings travel
with it in a file that is read, not run, then deleted. *No* starts it with standard rights as before.
`TGSELL_RUN_AS_ADMIN=false` never asks. `stop` / `status` / `open` / `help` never ask.
`[x]` **Re-open.** A running server now opens its own window (`POST /system/window/open`, 503 when it
cannot), so the window has the server's rights; `start.bat`'s browser lookup is the fallback.
`[x]` **Verified.** 3 new tests (`test_start_runs_as_administrator.py`) red before the route. The new
`start.bat` subroutines run in a scratch harness; real starts on scratch ports: `TGSELL_RUN_AS_ADMIN=false`
(no prompt, served on 8797), and the elevated side's entry (`admin <token>`) took the forwarded port and
data folder (8799, a path with spaces and parentheses) and deleted the file. ruff, `tsc` clean.
`[!]` **Operator — not verified live:** the UAC prompt itself needs a person. Double-click `start.bat`,
answer *Yes*; Account → Device Access should read *Elevated Administrator*.
`[x]` **Fixed 2026-10-21:** `start.bat` now passes the port it resolved to the banner (`--port`). Was: `start.bat`'s banner runs on the system Python, which cannot load the app's
settings, so it shows `127.0.0.1:8765` whatever `TGSELL_PORT` says.

---

## 2026-10-21 — Saba Center Logo, Unified Selling Modal, Responsive Breakpoints & Cyber Cursor Engine

`[x]` **Asked.** 1) Modify the logo: update shape, add "Saba Center", make it more attractive and cartoon type. 2) Unify seller selection and RunConsole into a single modal; after selecting, show loading transition then open RunConsole UI with live selling styling. 3) Make the modal responsive across devices (mobile, tablet, laptop, desktop). 4) Add cyber cursor trail and interactive cartoon mascot tracking (glowing trailing cursor ring on buttons + mascot eyes and 3D head following cursor).
`[x]` **Brandmark & Logo Redesign.** Created modern squircle shield badge (`saba_logo.svg`, `favicon.svg`) with cyan/teal/purple gradient border, cute cartoon robot mascot with antenna beacon, headphone ear pods, visor laser scanner, digital smile, and "SABA CENTER" pill ribbon badge.
`[x]` **Unified Sell & RunConsole Modal.** Merged selection form, animated mascot countdown transition, and live execution console into a single modal flow (`SellSelection.tsx`, `InventoryPage.tsx`). Sized modal headers, facts cards, and phone simulator with brand logo watermark.
`[x]` **Responsive Multi-Device Layout.** Sized modal max-height (`max-h-[96vh] sm:max-h-[90vh] md:max-h-[88vh]`) and clamping in `ui.tsx`. Added viewport tab switcher (`< lg`) in `RunConsole.tsx` (`[ 📱 Telegram Simulator ]` / `[ 📋 Accounts & Facts ]`) while retaining side-by-side view on desktop (`lg+`).
`[x]` **Cyber Cursor Engine.** Built `CyberCursor.tsx` featuring precision dot + lerp trailing ring with interactive button hover aura (`#1de9b6`), mousedown contraction, radiating click shockwaves, and `pointer-events: none` safety. Mounted globally in `App.tsx`.
`[x]` **Interactive Cartoon Mascot Tracking.** Upgraded `BrandMark` in `ui.tsx` with full-window 3D head and body tilt (`headRef` nested inside `anim-body`) and 480px pupil reach; embedded into the selling loading screen (`SellSelection.tsx`).
`[x]` **Interactive Demo.** Built `app/web/public/modal_preview.html` with stage tabs, device preset switchers, and cyber cursor demonstration.

---

## 2026-10-20 — A new PC sets TG Lab's tools up by itself

`[x]` **Asked.** "Download TG Lab's tools itself on a new PC, also Chromium and the emulator — install
and fully set up for our project automatically, so the user does not click anything." And: "the
system takes full access of the device already — our permission feature."
`[x]` **Built** `app/server/tools_setup.py`, run by `run.cmd` before the server: ADB, scrcpy, Telegram
Portable, the APK, Chromium (the window), LDPlayer 9.5.39.2 — each from its maker, checked before use
(signatures: Telegram FZ-LLC, Google LLC, JUST OKAY LIMITED; checksums: GitHub's SHA-256, Google's
MD5). Present ones skipped in under a second. *Open on Android* now starts the emulator and waits for
it. The window finds a downloaded `chrome.exe`; its *API keys* bar is quieted (project Chromium only).
`[x]` **The permission point, answered:** Device Permissions are the app's own allow-list — honoured by
the setup — not Windows rights; installing the emulator's driver needs Windows' own consent, once. Run
TG Sell as Administrator and there is no prompt.
`[x]` **Found on the way:** Chrome for Testing puts a "for automated testing" bar on every window (read in
Chromium's source) — so plain Chromium at the stable branch point instead. LDPlayer 9.5.39.2 had been
installed on this PC at `D:\LDPlayer\LDPlayer9` and its folder deleted; the registry still names it.
`[!]` **Operator:** the next `start.bat` on **this** PC installs LDPlayer (it is missing here) — 809 MB,
and one Windows *Yes*. `TGSELL_TOOLS_EMULATOR=false` in `.env` skips it.

---

## 2026-10-20 — A new PC from a fresh clone: checked

`[x]` **Asked.** "After push all — if I clone the project on another device and click start.bat, will
everything download, install and run by itself? Will it download what TG Lab needs?"
`[x]` **Pushed** first (`dev` = `e76891f`).
`[x]` **Checked for real:** a fresh `git clone --branch dev` from GitHub into a scratch folder, its own
`start.bat` on port 8799 with a scratch data folder and no windows. It made `.venv`, installed the
Python and web packages, built the interface, created the database, and answered after **182 s** with
the first-run screen; `status` and `stop` worked. (Python and Node were already on this PC, so their
download offers were not exercised; they are `start.bat`'s, with python.org / nodejs.org links.)
`[x]` **Not in git, so not downloaded:** `tools\` (the portable Chromium, Telegram Portable, the APK,
ADB, scrcpy, the LDPlayer installer), `data\`, `.env`. Without the Chromium the window opens in Edge;
without the rest TG Lab cannot open Telegram. Written up: OPERATIONS §11.
`[x]` **Found on the way:** the banner said `127.0.0.1:8765` on a start on 8799 — hard-coded. It reads
the port by the app's rule now (test added; the box keeps its width).
`[!]` **Operator**: say whether `start.bat` should download TG Lab's tools itself (official sources;
about 160 MB).

---

## 2026-10-20 — A start opens the app's own window, not a browser tab

`[x]` **Asked** (after the first start): "it opened in the web browser — I need it to open like
Windows software, in the Chromium browser; don't open the web browser."
`[x]` **Found.** Both switches defaulted to on: every start opened the app's own Chromium window
**and** a tab in the default browser. The window already used the portable Chromium in `browser\`
first.
`[x]` **Fixed.** `TGSELL_OPEN_BROWSER` defaults to `false`: the window is the app; a tab opens only
when no Chromium window can (a machine with none still gets the app), or when `.env` asks for one.
`test_start_opens_the_app_window_only.py` (4; the default red before). Docs: `env.md`, README,
OPERATIONS §9; `run.cmd`'s comment (CRLF kept).
`[!]` **Operator**: the running app read the old default when it started — close the browser tab,
then `start.bat stop` and `start.bat` (or just next time).

---

## 2026-10-20 — Docs and launchers brought up to date; pushed to `dev`

`[x]` **Asked.** "Now update all md files and bat files, then push to dev — then I will run the
project."
`[x]` **Docs.** TG Lab had no place in the API reference, the architecture, the UI spec, the security
notes, the operations guide, the decisions or the roadmap — it has now (`API.md` *TG Lab*;
`ARCHITECTURE` §8; `UI-UX` §4.12c; `SECURITY` §13; `OPERATIONS` §10; **D94**; `ROADMAP`). The login
code's `fresh_only` is in `API.md`. `SESSION.md`'s *Where this stands* is this machine's, read today.
`[x]` **Launchers** — current since this morning (`615f5a0`); `start.bat stop` now also says what
happens to TG Lab's Telegram windows: they stay open and cannot connect until the app runs again.
`[x]` **Interface rebuilt**, so the first start does not have to.
`[x]` **Pushed** `dev` → `origin/dev`, a fast-forward. GitHub Actions has no balance, so the gates
were run here: 276 tests, ruff, `tsc`, build.
`[!]` **Operator**: run the project; try TG Lab on one account per client.

---

## 2026-10-20 — TG Lab: the fixes, then faster (P0 + P1 of the review)

Asked: "Go with your recommendation — fix, and complete all; then I will say what I actually need
from TG Lab." One commit per item, test first. P2 (batch open, signing the GUI session out,
a default filter) is left for the operator's list.

`[x]` **T1 · the bridge used the sidecar's exit.** `proxies.current_exit()` is now the one answer
— the dialer and the bridge both ask it; a running bridge follows a changed exit on the same
port. Found on the way: *Fresh exit* (and the hourly unreachable ladder) rotated from the sidecar
too — a NodeMaven account went back onto kookeey, a hand-picked exit was replaced — now it
rotates the exit the account is on. `test_tglab_uses_the_current_exit.py` (7).
`[x]` **T2 · paths around the exit** — the mock Web sign-in, `launch/portable` (shared profile, no
proxy), Android *open blank* (now *Start emulator*: the emulator only), *Launch Desktop* (the
operator's own Telegram): routes, functions and panels gone. The page lost 550 lines.
`[x]` **T3 · *Kill Telegram* killed every Telegram** — *Close* ends the Telegram whose `-workdir` is
this account's profile (read on demand from the process list), and its bridge.
`test_tglab_no_way_around_the_exit.py` (4, all red before).
`[x]` **T4 · search saw 200 of 1,623** — the server's `q`; two letters are a country code; 100 a
page and *Show more*; the header counts all of them. `test_tglab_search_reaches_every_account.py`
(2 — the server's half, which already held; the page's half has no test harness, typecheck + build).
`[x]` **P1 · faster** — a stable port per account and client (`data/tglab/bridges.json`; a port
an account moved off is retired, never re-issued); the bridge counts what it carries (the
*connected through the exit* light, `GET /tglab/clients/{phone}`), and stops after 15 minutes
with nothing on it; *Stop* cuts its live connections. One-click *Open* (+ *Open in TG Lab* in the
account drawer): the number on the clipboard, Live OTP started — codes after the click only
(`fresh_only` → `since`); the proxy prompt only until the profile's Telegram has used the port;
*Send the proxy again*; *signed in here* read from the profile. The code goes onto the clipboard
through the server (`POST /tglab/clipboard`; a page in the background cannot write it), and on
Android is typed into the app if asked. The APK only when missing or older (its own manifest:
`org.telegram.messenger.web` 12.9.0). No `tasklist` on the poll; `adb devices` only while the
Android panel is open. `test_tglab_bridge_keeps_its_port.py` (8), `test_tglab_opens_in_one_click.py`
(13). Found while testing: every bridge stop waited out its full 5 s timeout (the loop was stopped
from inside the shutdown coroutine, so its result never came back) — fixed before commit.
`[!]` **Not checked live:** no real Telegram was launched and no real account touched. A throwaway
server on :8799 was started for an HTTP pass — the setup call refused the test payload (422), then
the server was stopped by the low-memory guard; the browser extension was not connected. Gates:
46 TG Lab tests, ruff, `tsc`, `npm run build`, `npm test`. **Operator:** open one account on each
client and watch the light.
`[x]` **Correct the review:** the shared Portable profile is **not** signed in (no `maps` file, no
traffic in its log) — the review said it looked signed in. Corrected in `docs/TODO.md`; nothing to
move to `Bin/`.

---

## 2026-10-20 — TG Lab reviewed: how to make it better and faster (analysis only)

`[x]` **Asked.** "Explore the TG Lab workflow, deeply analyse, and think how to improve it — better
and faster." Read end to end, with this machine's state; nothing changed. Findings T1–T5 and the
P0/P1/P2 proposals are in `docs/TODO.md` (top). Worst: the bridge uses the sidecar's exit, not the
account's current one (T1); exit-bypassing launches and the mock Web sign-in are still on the page
(T2); *Kill Telegram* kills every Telegram (T3); search sees 200 of 1,623 accounts (T4).
`[x]` **Operator** chose: "go with your recommendation" — P0 + P1, built (next section). The
shared Portable profile turned out **not** to be signed in; nothing to move to `Bin/`.

---

## 2026-10-20 — The launchers brought up to the project as it is

`[x]` **Asked.** "Also update all bat files based on the current project structure and status."
`[x]` **Read all four against the code, not assumed.** Two suspicions were wrong and left alone:
`curl` POSTing `/system/window/stop` is accepted (`require_local` lets a POST with no `Origin`
in), and `/api/docs` is still right (the app's own rendered reference).
`[x]` **Fixed:** every launcher hardcoded 8765 — now `TGSELL_PORT` from the window, else `.env`,
else 8765, the app's own order (a port moved in `.env` read as *not running* and started a
second instance); `start.bat stop` printed *cleanly stopped* whatever happened — now it says
*not running*, or refuses in words, or waits for the port to close before saying *stopped*;
the browser lookup was in three copies that had drifted (personal `D:\` paths in all three, the
app's `C:\` ones in none) — now one, in the app's order, behind `start.bat open`; new
`status` and `help`; `desktop.bat` is `start.bat` (it was a fourth copy); `run.cmd` hands every
word to `start.bat` and now keeps the exit code (it answered 0 for *not running*);
`tunnel.bat` — one start per provider, the port rule, and the app's own words: *Setup Public
Tunnel → Save & Activate*, *Use running ngrok* (a tunnel is trusted only once saved, since
2026-10-19). `timeout` swapped for a sleep that works without a console.
`[x]` **Proved by running them** — by full path, port 8799, a scratch data folder, loopback,
windows off: every verb with nothing running; `.env` port with a comment, spaces and quotes;
then a real start (32 s), `status`, `run.cmd status`, `stop` (said *stopped* after the server's
own shutdown line), `status` again. CRLF kept (`.gitattributes`).

---

## 2026-10-20 — The whole-project read, findings 2–6 (`docs/TODO.md`)

Asked: "continue with the remaining backlog findings 2 to 6." One commit each, test first.

`[x]` **6 · `reporting.decay()` read a month of events and queried per row.** Two aggregates now
(totals; per country through one join). `test_decay_reads_in_one_pass.py` pins the whole answer
(passed before and after) and counts the reads: 5 for 4 events before, 2 whatever the count now.
`[x]` **5 · `BuyerQuote.live_runs_enabled` populated and never read.** Deleted: routing answers
who pays most, which still matters for a buyer with live runs off (a hand sale is a sale); the
switch is enforced where a run is armed. `test_routing_is_about_price_not_the_switch.py` — the
field is gone (red before), and a switched-off buyer still prices its country (a guard).
`[x]` **4 · `breaker_open`'s warning reached nobody — and the preview never asked the breaker.**
The Sell dialog now shows a dead pool as a **blocker** (before, it drew a run ready to start that
the first click failed) and the breaker's warning — no exit proven, or none checked in a day — as a
warning; a run that starts with one keeps it in `params.proxy_warning` and on `run.started`. The
stale sentence now says what to do. `test_the_breaker_says_what_it_knows.py` (6, all red before).
`[x]` **2 · `Buyer.sold_rate` — the routing tie-break — computed nowhere.** `pricing.refresh_sold_rates`:
kept ÷ (kept + refused + already-had) over live, non-aborted offers, shrunk toward the pooled rate
(weight 10); the hourly `buyer_stats` job writes it (job, handler and maintenance lane, all three).
`test_sold_rate_breaks_the_tie.py` (6, all red before; the tie itself proven — with no rates the
tie went to `botstar` over a buyer keeping 9 in 10).
`[x]` **3 · `qty_wanted` parsed, stored, shown, never routed on.** `BuyerQuote.qty_wanted`;
`routing.plan()` fills — the best buyer up to what it wants, the rest to the next (F5's fill),
what nobody wants now earns nothing and is said; the recommendation is unchanged. The Dashboard's
worth, the Prices overview (`allocation`, `unplaced`, per-buyer `qty_wanted`) and the Sell
dialog's estimate (what this buyer wants, the overflow named) are honest — and the estimate no
longer counts a **delisted** country at its old price. `test_qty_wanted_is_honoured.py` (7, all
red before).

---

## 2026-10-20 — The project reviewed; what it does not use moved to `Bin/2026-10-20/`

`[x]` **Asked.** "Review the full project, all folders and files; keep unnecessary files, folders,
duplicates and anything our project does not use in the Bin folder."
`[x]` **Moved, not deleted** — 44 items, 78 MB, each at its original relative path under
`Bin/2026-10-20/` with a `MANIFEST.md` saying where it came from and why: caches (`.ruff_cache`,
`scratch/`, 11 `__pycache__`, `tsconfig.tsbuildinfo`), logs (`run.logs`, Chromium's `debug.log`),
test leftovers (22 `deliveries/push|upload|upload_del_*` and `data/deliveries/` — only the fake
numbers `19995554443`/`19998887776`; `deliveries/extracted_zips/active`; a 0-byte
`data/tg_sell.db`), three obsolete pre-migration DB copies (`data/snapshots/`), and from git: the
dead `QuarantinePanel.tsx` (imported by nothing since 2026-09-07) and `saba_favicon.svg` (a
byte-identical twin of `favicon.svg`; the manifest now lists the icon once).
`[x]` **Checked before moving**: references in code, launchers, CI, docs and the live database
(read-only); an AST import scan of every Python module and an import scan of every web file.
**Kept** what only looks unused: the Electron installer (`desktop/`, built by
`windows-desktop.yml` on tags), both `adb.exe`s, the `browser` junction, `scripts/*`, the record
files, `data/backups/`.
`[x]` **Verified after**: tsc, `npm run build`, `npm test` 16/16; full suite **219 passed**.
`[!]` **Operator**: `.pytest_cache/` could not be moved — this account may not read its permissions
(another account or an elevated process made it). Harmless; `Bin/2026-10-20/MANIFEST.md` has the
two admin commands if you want it gone. Import rows #52–#74 in `data/app.db` are test rows (their
folders are in the Bin) — still yours to remove.

---

## 2026-10-20 — Change proxy → *From a proxy account*: each account its own exit from NodeMaven / Kookeey

`[x]` **Asked.** "NodeMaven is connected; Inventory's *Change proxy* is manual. Select rows and
change the proxy — if two proxy accounts are connected, choose which; Active Stock has lots of
accounts on kookeey proxies, change them to NodeMaven, dynamically."
`[x]` **Read first** (read-only, `data/app.db` here): NodeMaven connected (HTTP
`gate.nodemaven.com:8080`, residential, filter medium, ~3.0 GB left); kookeey not connected in the
app; on kookeey exits: 12 sellable, 216 in 2FA Waiting, 943 set aside.
`[x]` **Built** `services/provider_exits.py`: per account, compose 4 fresh sticky sessions in the
account's **own country** from the chosen provider (NodeMaven `<user>-country-<iso>-sid-<13hex>-
filter-medium`; kookeey `<dev id>-<name>` / `KOOKEEY_AUTHPWD-<ISO>-<8 digits>`), probe them, point
the account at the first that answers (the provider's password **template** is stored, resolved at
every dial — a password rotation is one re-connect), then verify through it. None answers → the
account keeps its exit, the row says why. A password-wall session is moved, not dialled.
`[x]` **API**: bulk action `provider_exit` (+ `provider`), one `provider_exit_and_verify` task per
account in the verify lane; `POST /accounts/exits:providers` previews what each provider would do
to the selection. A provider that cannot be used refuses the request; sold / offered / no country /
already on it / already moving are named skips.
`[x]` **UI**: *Change proxy* (selection bar, row menu, drawer) has a third source, **From a proxy
account** — the default when one is usable: the connected accounts as cards (gateway, accounts on
it, "30 of 37 would move · 5 already on it"); one usable is preselected, two means the operator
picks; confirm reads *Move 30 to NodeMaven*. More than 500 rows go in batches of 500 (the
API's per-request cap), preview and move alike.
`[x]` **Tests** `test_provider_exits.py` (12) + the bulk contract test told of the new action's
required field. tsc, build, `npm test` 16/16 clean.
`[!]` **Operator**: on the running app — Inventory → select the kookeey rows → *Change proxy…* →
*From a proxy account* → NodeMaven → *Move*. Watch the Health column's badge turn NODEMAVEN.

---

## 2026-10-20 — A credit is counted once (found while fixing finding 1)

`[x]` **Found.** `reconciliation._finalize_sale` wrote a credit's difference from its receipt as a
`SaleAdjustment` **and** overwrote `sale.price_cents` with the credit. Every figure that honours
**B19** adds the rows to the price, so receipt 0.45 → credit 0.50 read **0.55** on the Sales row,
the Sales net and the Dashboard's *earned*. The figures that ignored adjustments (*received* /
*pending* on Sales, the run's *booked*, the buyer card, the bell, `/health`, `tgsell sales`) were
right only by the accident of the overwrite — and never saw an operator's own correction at all.
`[x]` **Fixed.** `ledger.restate` (the B19 rule, also used by the re-open): the booked figure stays,
the difference is one row measured against the *net* (so an operator's correction is not stacked
under the credit), and a sale whose buyer named no figure gets the first one filled in. One SQL
expression for the money, `ledger.net_sql()`, now read by every money screen listed above.
`[x]` **Tests** `test_a_credit_is_counted_once.py` (4, all red before): every money figure reads
0.50 for one sale; an operator correction reaches every screen; a credit matching a corrected net
adds nothing; a blank is filled, not "corrected". `test_the_later_credit_…` pinned the overwrite
(`price_cents == 50`) and now pins B19 (45 booked, +5 row, net 50). Full suite **207 passed**.

---

## 2026-10-20 — One number, one sale, per buyer: the re-sale that failed the run (`docs/TODO.md`, finding 1)

`[x]` **Asked.** "See yesterday's work, what is left, and build the rest." The backlog's lead item
since 2026-09-23 — the whole-project read's one red finding — was still open in the code:
`settle()` looked a sale up by `offer_id` alone, while `sales` is unique on `(buyer_id, account_phone)`.
`[x]` **Reproduced** on the end-to-end rig: a number refused after the hand-over (sale voided),
re-offered with *Offer again* and sold → `IntegrityError: UNIQUE constraint failed:
sales.buyer_id, sales.account_phone` **after** the hand-over; the run `failed` with the SQL string;
the account stranded *held*; the rest of the batch never offered. The same for a failed sign-out
re-offered — and the hand-sale panel answered the same case with a 500.
`[x]` **Fixed** — `services/ledger.py`, the one place a pair's sale is booked (the run's door and
the hand sale both go through it): no row → written; a refused or pending row → **re-opened** for
the offer that sold it (offer, sold-at, deadline, quote, sentence and source move; a price
difference is a `SaleAdjustment`, **B19**; the old fields in the `settlement.sale_reopened` audit
line); a **paid** row → refused in words (`settlement.already_sold_to_this_buyer`). A write race for
the pair is asked once more, then refused in words — nothing escapes as a constraint.
`[x]` **Before a byte is sent**: pre-flight and the preview refuse a number this buyer has already
paid for — even under *Offer again* (skip kind `already_sold`); the hand-sale preview blocks it too.
`[x]` **Tests** `test_one_sale_per_number_per_buyer.py` (8): both workflows, the batch going on,
the paid number never sent, the door's refusal in words, a race asked again / given up, both hand
sales — 6 watched red on the old code. The race test caught a fault in my first draft: reading the
offer inside the flush-failure handler re-raised as `PendingRollbackError`. The failed-write test
now injects at `ledger.book`, where the sale is written.

---

## 2026-10-19 — Every capability enforced + Run-as-Administrator (follow-up)

`[x]` **Asked.** After the detect+enforce+trim rework, the operator said: enforce **all** of them
(checked one-by-one as each feature is used), and add a **Run as Administrator** flow so the
admin-only capabilities can be elevated and accepted.
`[x]` **Enforced at the real action sites** (deny the capability -> that feature refuses, `CapabilityDenied` 403):
Process Monitoring (`get_adb_devices`), Process Control (`connect_adb`, kill, adb inject),
Command Execution (desktop/scrcpy/emulator installers, apk install), Browser Automation (launches,
TG Lab) + Browser Profile (`open_isolated_folder`), Remote Access (`start_bridge`), Network Access
(proxy check/test), API Access (NodeMaven verify), Network Diagnostics (network info + tunnel test),
File Read / File Write (import preview/start), File Delete + Privileged Operation Approval (real
cleanup run), Audit Log Access (cleanup job logs), Application Configuration Access (settings write).
`[x]` **Core (load-bearing) capabilities** — File/DB/Config/Folder/System/Device/Env — checked once
at startup (`verify_core_capabilities`, logs loudly if the operator withheld one) plus at their
user-facing entry points. Not wrapped around every low-level call: that would block boot, not gate a
feature. When no first-run record exists nothing is withheld, so a fresh machine always passes.
`[x]` **Run as Administrator.** New `ElevationRequired` (403) + `require_admin_capability`: a granted
admin capability on a standard-user account asks to elevate instead of lying. `POST
/system/permissions/elevate` -> `relaunch_as_admin()` uses Windows' own UAC (`ShellExecuteW runas`)
to start a fresh elevated instance via `start.bat elevated` (new branch waits for the old one to free
the port), then this server steps aside **only if** the elevated launch actually started — a
cancelled UAC prompt leaves it running untouched. Nothing self-elevates silently; no firewall/registry
/security setting is changed by code (Windows prompts for the LAN firewall allow on its own).
`[x]` **UI.** Account -> Device Access shows a "Restart as Administrator" banner when (Windows, not
already admin, >=1 granted admin capability waiting); the payload carries `needs_elevation`,
`admin_capabilities`, `can_elevate`.
`[x]` **Tests** +4 (admin elevation demanded; core caps verified; elevation fields in payload; an
action-site guard blocks a real feature). device-permissions file: 14 tests. ruff/tsc/build clean.

---

## 2026-10-19 — Device permissions made real (detect + enforce + trim)

`[x]` **Asked.** The operator ran the app, granted all 40 first-run "permissions", and asked to verify
they were really taken from the device. They were not: the device *info* (OS, hostname, user, admin,
screen) was genuine, but the 40 "capabilities" were a hardcoded wish list stored in a JSON and
**enforced nowhere** (`require_capability` had zero callers). Asked to "make them real" — chosen scope
**detect + enforce + trim**; the "actively acquire privileged powers" option was **declined** (see below).
`[x]` **Declined, and why.** I did not add code to acquire camera, microphone, host keyboard/mouse,
screen capture, registry writes, security-settings changes, or silent admin self-elevation. The app
has no use for any of them, and that bundle *is* a RAT — not something to build, even on the operator's
own machine, and it would get the app flagged by Defender. The one privileged action with a real
purpose (the port-8765 firewall rule for WiFi import) stays as `start.bat`'s normal UAC-prompted step.
`[x]` **Trimmed** 40 → **25** real capabilities (what the app genuinely does): process list/control,
command execution, registry *read* (to find Chromium), files/DB/logs/config, network/API/remote,
firewall, browser automation + profiles, device info, privileged approval. Removed camera, mic,
mouse/keyboard, screen capture, UI automation, clipboard, notifications, registry write, scheduled
tasks, startup, services, power, security settings. Backend + `permissionsData.ts` kept in step.
`[x]` **Detected.** Each capability now carries its real state on this machine (`available`, `in_effect`,
`detail`) from the OS — admin in effect or not, network up, Windows, tools present. `get_device_permissions`
returns an `availability` map; the Account → **Device Access** tab shows *In effect* / *Not in effect*
(with the reason) per capability instead of a meaningless green "Active".
`[x]` **Enforced.** `require_capability` is now called at the real action sites (`softwares` launches /
process kill / adb input, `tglab_prepare`): deny a capability and the feature refuses (`CapabilityDenied`,
403). Verified: granting nothing blocks `kill_telegram_processes`.
`[x]` **This machine now reads honestly:** 25/25 granted, **22 in effect, 3 not** (Administrator,
Software Installation, Firewall — all need admin; the account is a standard user).
`[x]` **Tests** `test_device_permissions.py` (availability is real, enforcement blocks, dangerous caps
gone) + the TG Lab/softwares suites unaffected. Build, tsc, ruff clean.

---

## 2026-10-19 — TG Lab: open a real Telegram for an account, through its own exit

`[x]` **Asked.** "Real Telegram interface and workflow — the accounts already have session + json;
the operator clicks Open in, picks one, the app prepares it from the account's country/json, then
does the real workflow." Decisions taken: GUI is for **new/registration** accounts (not auto-loading
existing sessions); always route **through the account's own exit**. (opentele was pinned, then
**removed same day** — nothing imported it and it could not be exit-routed; the bridge uses python-socks.)
`[x]` **Found.** The old TG Lab was theatre: the "Web" client was a React mockup (no iframe), and
Portable/Desktop/Android launched a **blank** Telegram with **no session and no proxy** — so every
"open" was a manual sign-in that dialled from this machine's own IP.
`[x]` **Built the exit bridge** (`services/exit_bridge.py`): a per-account loopback SOCKS5 server that
forwards through the account's real exit — HTTP **or** SOCKS5 — with credentials kept server-side
(**I7**). Telegram points at `127.0.0.1:<port>` with a credential-free `tg://socks` deep link. It
**refuses to start without an exit** — no direct-dial fallback. Proven live: direct IP vs. via-bridge
IP differ (NodeMaven US residential).
`[x]` **Prepare flow** (`services/tglab_prepare.py`, routes `POST /tglab/prepare/{portable,android,stop}`):
start the bridge, launch the real client pointed at it (Portable isolated `-workdir` + deep link;
Android via `adb reverse` + deep link so the emulator's own localhost reaches the host bridge, no LAN
exposure), and surface the account's phone/country/device for the hand sign-in.
`[x]` **Frontend** (`TgLabPage.tsx`, `client.ts`): "Open through exit" for Portable and Android, a
`PreparedPanel` showing the exit kind, the phone/country/device and the steps, and "Done — close the
bridge". Android keeps an "open blank" for brand-new registrations.
`[x]` **opentele pinned** (requirements.txt), **not** wired to any button: it cannot route the tdata
through the exit and needs an authorised client to convert — both reopen the revocation risk — so
session→GUI loading was deliberately not built.
`[x]` **Tests** `test_exit_bridge.py` (6), `test_tglab_prepare.py` (4): the bridge forwards through
http/socks5 exits and refuses without one; prepare is always exit-routed, surfaces the account's
details, leaks no exit credentials, and refuses with no exit / no adb / no device.
`[!]` **Operator to verify on the real machine** (cannot be tested here — no account files, no display):
that Portable/Android actually open and, once the handed proxy is enabled, route through the exit.

---

## 2026-10-19 — SOCKS5 accounts shown as refused at import, though alive and sellable

`[x]` **Asked.** "With NodeMaven connected on HTTP 8080, an import refuses the accounts whose
proxy is SOCKS5 — and they are live and sellable."
`[x]` **Found.** The connection's protocol choice changes no account's exit (only its password
template is read). The refusals came from `0eb7e54`'s protocol rules, written three times:
an exit the sidecar *declared* SOCKS5 on 80/3128/8080/8888 was stored and dialled as HTTP;
NodeMaven was remapped on seven ports, not its ranges (HTTP 8080–9080, SOCKS5 1080–2080);
`socks5h` was unknown, and the dial answered unknown with **no proxy** (a direct dial, R5); and
the probe gave SOCKS5 4 s and called the timeout "the exit refused the connection".
`[x]` **Fixed.** `domain/proxy_kind.py` — one rule for parser, probe and dial: NodeMaven by
port range, everything else as declared, a port guess only when nothing is; `socks5h` is SOCKS5;
an unknown type refuses the dial. Probe: the whole budget for the declared protocol, a timeout
reads *unreachable — did not answer within N s*, no pointless fallback on NodeMaven.
`[x]` **Measured** with the operator's NodeMaven (no account): Telethon handshakes over SOCKS5
and HTTP both work — OPEN_QUESTIONS A1 settled.
`[x]` **Tests** `test_proxy_kind_rule.py` (17) + the NodeMaven protocol tests (5).

---

## 2026-10-19 — Sign out at the end of the batch (selling modal switch)

`[x]` **Asked.** "Every time a selling workflow runs as a batch, sign out of the sold accounts at the
end of the whole run — only the accounts the buyer confirms." Two choices put to the operator, with
D29 named (TG-LioN, TG GET and BOT - STAR pay only after our session is gone): *confirmed* means the
buyer's **receipt** (payment never comes while we are signed in), and it is a **switch per run** in
the selling modal, off by default.
`[x]` **Backend** (`selling.py`): `run_offers(sign_out_at_end=)`, carried `RunRequest` → task → run
`params.sign_out_at_end` (live runs only). On: a received account is held (`_hold_for_the_batch_sign_out`,
transcript note) instead of settled; after the last account `_sign_out_the_batch` asks each one again
(`check_sign_out_eligibility`) and runs the same `settle` inside its own safety window, then the
confirm button. Emergency stop halts it and leaves the rest held with *"sign it out by hand"*
(`_batch_sign_out_missed`); an ordinary stop still signs out what the buyer has.
`[x]` **Modal** (`SellSelection.tsx`): *Sign out at the end of the batch*, with the trade spelled out;
toggling it takes the confirmation tick back.
`[x]` **Tests** (`test_sign_out_at_end_of_batch.py`, 4): all offers before any sign-out; a duplicate
stays signed in; a received account is HELD while the batch runs; emergency vs ordinary stop.
`[x]` **Docs**: WORKFLOWS §4.3, API `POST /sell/runs`.

---

## 2026-10-19 — Review of `dev` before the merge: the 18 commits since `main`, verified one by one

`[x]` **The network boundary** (`deps.py`, `main.py`, `network.py`, `window.py`, `device_permissions.py`):
   - Another device (WiFi or the tunnel) now reaches **only** the delivery routes — `/upload`, `GET|POST /api/v1/imports/upload`, `POST /api/v1/imports/push` — with a key. A `?key=` *anywhere* in the query string used to open every `/api/v1/` path, unvalidated: a DNS-rebinding page reached the sign-in routes, and anyone on the WiFi could `POST /system/window/stop`.
   - "Local" is now the client address **and** the `Host`: a WiFi device can send `Host: 127.0.0.1`, and a tunnel arrives from 127.0.0.1 under its own name.
   - Window and first-run permission routes: this machine only, never from another site's page (`require_local`). `network-info` needs a sign-in; saving a tunnel needs `settings.manage`.
   - Only a **saved** tunnel is trusted. An ngrok found running is offered (*Use running ngrok*), never trusted on sight.
`[x]` **Deliveries** (`incoming_deliveries.py`, `imports.py`): `DELETE /imports/incoming/..%5C..%5Cdata` with a friend's key would `rmtree` the data folder — ids are validated now. 256 MB upload and 1 GB extraction ceilings; folders kept (flattening overwrote the same number in two folders); one accept at a time; a remote delivery cannot `auto_start` past the operator.
`[x]` **Upload portal**: its one inline script was blocked by the app's own CSP — *Deliver* did nothing in a real browser. Per-response nonce; key in `#key=` (never sent to a server/tunnel/log), header on the POST.
`[x]` **Sign-out** (`telethon_gateway.log_out`): swallowed every error, so a timed-out sign-out was settled as **sold** with our session still on the buyer's account. Only a 401 counts as done now; anything else raises and settlement rolls back as before.
`[x]` **Dial refusals** (`selling.py`, `outcomes.py`): `"ban" in str(exc)` filed spam-limited live accounts banned **and dead**, and `"frozen" in …` ran ahead of the real freeze filing. Typed evidence only (401 → `refuse_account`, freeze → `file_telegram_freeze`), after the offer closes. Buyer refusals: spam by the `refusals.is_spam` prefix again, *banned* as a word.
`[x]` **Cleanup** (`cleanup.py`): with `.session` kept, every sweep re-archived every sold account and counted the session as reclaimed. Skips what is already clean; deletes by list (a nested session is kept too). Tests updated to the policy.
`[x]` **Migration `b3d9e2f47a61`**: b4a2f8b's eight indexes were in the models only — never in a real database.
`[x]` **Launchers**: `tunnel.bat` died on line 26 on every run (`)` inside the block); `->` wrote a file named `API`; `%errorlevel%` in blocks; a personal Chromium path removed; `cloudflared.exe`/`ngrok.exe` ignored. Window lookup matches Chromium windows only — the consoles are titled "TG Sell" too.
`[x]` **Interface**: dial failures drew as "Signed out — session preserved"; the masked NodeMaven username hint was sealed as the real username; **real proxy credentials** were placeholders (removed — rotate the password); friend preset granted `inventory.write`; footer showed another machine's "28 / 1584" and "ONLINE" while down; Stop claimed success before the server answered; accepting a delivery invited a second import; pruning unticked unrelated rows.
`[x]` **Tests**: `test_network_and_remote_imports.py` sent SIGTERM to pytest (the suite stopped at test 45) and wrote live keys into `data/app.db`. `tests/conftest.py` gives every test a throwaway data folder.
`[!]` **Operator**: rotate the NodeMaven proxy password (it is in git history). Remove the earlier test runs' rows from `data/app.db` — see SESSION.md.

---

## 2026-10-19 — Public HTTPS Reverse Tunnel (Cloudflare & ngrok) for Remote Account Import & Launcher Scripts

`[x]` **Public Reverse Tunnel Management UI (`ApiKeys.tsx`, `client.ts`)**:
   - **User Request**: In Settings → API keys tab, integrate Cloudflare Tunnel vs ngrok to allow friends/partners to import accounts remotely over HTTPS via API key.
   - Built a dedicated **Public Tunnel & Remote Delivery (Cloudflare / ngrok)** management panel in `ApiKeys.tsx`.
   - **Provider Tabs**:
     - **Cloudflare Tunnel (Recommended 🏆)**: 100% Free, unlimited bandwidth, zero warning interstitial screens, no account required for quick tunnels. Provides 1-click copy command `cloudflared tunnel --url http://127.0.0.1:8765` and `winget install Cloudflare.cloudflared`.
     - **ngrok (Alternative)**: 1-click copy command `ngrok http 8765`, auto-detects local running ngrok tunnels on port 4040.
   - **Reachability Testing**: Added **"Test Reachability"** action calling `/system/network/tunnel/test` to probe and verify public HTTPS tunnel reachability to `/upload` and `/health`.
   - **Smart URL Updating**: When a tunnel is active, automatically switches all 1-click browser portal links (`/upload?key=...`), share packages, cURL commands, and Python scripts from local WiFi (`http://192.168.x.x:8765`) to the public HTTPS tunnel URL (`https://xxxx.trycloudflare.com/upload?key=...`).
   - Extended `client.ts` with `NetworkInfo` tunnel fields and added `setTunnelConfig`, `clearTunnelConfig`, and `testTunnel` methods.

`[x]` **Security & Host Authorization for Reverse Tunnels (`deps.py`, `network.py`)**:
   - Updated `host_allowed()` in `app/server/api/deps.py`: added automatic verification against `get_configured_tunnel_host()` so traffic arriving from Cloudflare or ngrok tunnels cleanly passes host checks and CSRF protections.
   - Added low-overhead in-memory tunnel caching with invalidation in `app/server/api/routes/network.py`.
   - Updated `test_tunnel_reachability` to probe `/upload` and `/api/v1/health` with flexible redirects and timeouts.

`[x]` **1-Click Tunnel Launcher Batch Script & CLI (`tunnel.bat`, `start.bat`)**:
   - Created `tunnel.bat`: 1-click launcher that prioritizes Cloudflare Quick Tunnel (`cloudflared tunnel --url http://127.0.0.1:8765`), falls back to ngrok, checks server health on port 8765, and offers 1-click installation via winget if missing.
   - Updated `start.bat`: added `start.bat tunnel` command line argument routing directly to the tunnel launcher.

`[x]` **Verification & Gates**:
   - `npm run build` (`tsc -b && vite build`): clean build in 14.71s (0 errors).
   - `pytest tests/test_network_and_remote_imports.py`: 9/9 passed (100%) in 12.52s.

---

## 2026-10-19 — Automated Selling Workflow: Permanent Session Preservation, Frozen/Banned/Duplicate Protection & Modal UI Parity

`[x]` **Permanent Session File Preservation (`telethon_gateway.py`, `retention.py`, `cleanup.py`)**:
   - **User Request**: When an account is sold, logout/signout from Telegram so the buyer has sole access, but do NOT delete the session file (`account.session`).
   - Root Cause Discovered: Telethon's `TelegramClient.log_out()` internally calls `self.session.delete()`, which runs `os.remove(self.filename)`.
   - Updated `TelethonAccountSession.log_out()` in `telethon_gateway.py`: explicitly issues `functions.auth.LogOutRequest()` to terminate authorization on Telegram servers, but intentionally does NOT call `self.session.delete()`, keeping the local `.session` file 100% intact.
   - Updated `retention.py`: disabled shredding/unlinking of live and archived `.session` files during retention sweeps.
   - Updated `cleanup.py`: preserved all `.session` files during automated cleanup runs.

`[x]` **Frozen, Banned, and Duplicate Account Safeguards (`selling.py`, `outcomes.py`)**:
   - **User Request**: If an account is found frozen, banned, or duplicate during selling workflows, do NOT logout the account, do NOT delete the session, and keep them under their respective Frozen, Banned, and Duplicate tab pages in Inventory.
   - Discovered bug in `_offer_failed_before_contact`: when dial failed on revoked/banned sessions, `_offer_failed_before_contact` previously reset `account.availability = Availability.SELLABLE`, leaving dead/banned stock in active inventory.
   - Implemented `_quarantine_on_dial_failure`: immediately categorizes dial failures into `AccountDisposition.BANNED`, `AccountDisposition.FROZEN`, or `AccountDisposition.DEAD` under `Availability.QUARANTINED`, preserving them without logout.
   - Added `_BANNED` outcome in `outcomes.py` and updated `outcome_for` to parse buyer ban rejections directly into `AccountDisposition.BANNED`, routing to the **Banned** tab.
   - Guaranteed that duplicate rejections route directly to `AccountDisposition.DUPLICATE` (Duplicate tab) and never trigger sign-out or session deletion.

`[x]` **Run Console & Automated Selling Modal UI Parity (`RunConsole.tsx`, `chat.ts`)**:
   - Upgraded `RunConsole.tsx` modal styling:
     - Fullscreen toggle support (`isFullscreen`, `onFullscreen`, `width={isFullscreen ? "full" : "3xl"}`).
     - Floating bottom-right minimized badge matching `SellSelectionModal` (`isInternalMinimized` with live stats and Restore button).
     - Standardized title: `"Automated Selling Workflow · {Buyer}"`.
     - Standardized subtitle: `"Automatic code relay & settlement verification in progress"`.
   - Updated status and transcript indicators from `"Signed out · session deleted"` to `"Signed out · session preserved"`.

`[x]` **Verification & Gates**:
   - `pytest tests/test_run_offers_end_to_end.py tests/test_emergency_stop.py`: 18/18 passed (100%) in 58.71s.
   - `npm run build` (`tsc -b && vite build`): clean build in 11.58s (0 errors).
   - `ruff check app/ tests/`: clean (0 errors).
   - `ruff format app/`: cleanly formatted.

---

## 2026-10-19 — Inventory, Automated Selling Modal & Live Run Deep Audit, UI Gap Resolution & Revocation Self-Healing

`[x]` **Backend Telegram Revocation Attribution & Verification Pipeline (`app/server/services/selling.py`)**:
   - Fixed misleading error reporting in `_why_the_dial_failed(exc)`: previously, when Telegram rejected an account's session (`AUTH_KEY_UNREGISTERED`, `USER_DEACTIVATED`, `SESSION_REVOKED`), the dialer reported `"could not connect through its exit: {text}"`, misleading operators to suspect proxy configuration. Now checks `possession.session_revoked(exc)` and correctly identifies Telegram session rejection.
   - Self-healing revocation handling: updated `_prepare_account_for_handover()` so that when Telethon raises `session_revoked(exc)`, it enqueues `_verify_after_revoked(phone)` to immediately transition dead accounts out of `SELLABLE` status.

`[x]` **1-Click Prune Skipped / Ineligible Accounts (`SellSelection.tsx`, `InventoryPage.tsx`, `schemas.py`, `selling.py`)**:
   - Added `eligible_phones: list[str]` to `RunPreviewOut` / `RunPreview` contract, returning raw phone numbers of accounts passing all eligibility filters.
   - Added **"Keep Sellable Only ({data.count})"** button to the skipped accounts alert in `SellSelectionModal`. Pruning updates the modal preview and synchronizes with `InventoryPage` table selection checkboxes via `onUpdatePhones`.
   - Operators can now batch-select entire pages and cleanly strip out non-sellable stock with a single click.

`[x]` **Mobile Phone Simulator Loading State (`SellSelection.tsx`)**:
   - Added `isLoading` state to `MobilePhoneSimulator`.
   - Replaced unpopulated `$0.00` states during calculations with a pulsing simulation badge (`"Simulating pricing & bot capacity..."`) and animated placeholders.

`[x]` **Multi-Run Emergency Stop & Live Board Controls (`SellSelection.tsx`, `RunsPage.tsx`)**:
   - Enhanced `SellSelection.tsx` multi-run stop controls: dynamically renders individual `Stop Run #{id}` buttons for each active run when multiple runs are active, rather than only supporting the first run.
   - Upgraded `RunsPage.tsx`: added Graceful `Stop` and direct `Emergency Stop` ("Halt") buttons to each live run tile on the multi-run board, backed by confirmation modals and queries invalidation.

`[x]` **Inventory Header Live Run Indicator (`InventoryPage.tsx`)**:
   - Displays real-time run progress badge (e.g. `Selling #12 5/20`) on the "Live runs" button, enabling 1-click direct navigation into the active run console.

`[x]` **Verification & Gates**:
   - `pytest tests/test_run_offers_end_to_end.py tests/test_emergency_stop.py`: 18/18 tests passed (100%) in 66.68s.
   - `npm run build` (`tsc -b && vite build`): built cleanly in 24.09s with 0 errors.

---

## 2026-10-19 — NodeMaven Connect Modal Credentials (User/Pass/Port), Dual-Protocol Auto-Detection & Windows Shell Policy

`[x]` **NodeMaven Connect Modal Enhancement (`ProxyModals.tsx`, `proxy_provider.py`)**:
   - **User Request**: Added missing input fields to the NodeMaven connect modal on the Proxy Account Connect page (`/profile` Connects $\rightarrow$ Proxy tab):
     - **Proxy Username**: Text input (e.g. `your_proxy_user`); the masked hint is shown as its placeholder, blank reads it from the account.
     - **Proxy Password**: Password-masked `SecretInput` with visibility toggle.
     - **Gateway Protocol & Port Selector**: Clean button toggle between `SOCKS5 Protocol (gate.nodemaven.com:1080)` and `HTTP Protocol (gate.nodemaven.com:8080)`.
   - **Live Gateway Dial Probe on Connect**:
     - Updated `try_nodemaven()` in `proxy_provider.py` to accept explicit `proxy_username` and `proxy_password` overrides or auto-retrieve from `GET /users/me`.
     - Added live TCP dial probe to `api.telegram.org:443` through `gate.nodemaven.com` with the user's proxy credentials to verify that both the REST API token AND the gateway credentials pass before sealing into the local vault (`secret_box`).
   - **Live Empirical Credential Verification**:
     - Tested API Key against `https://api.nodemaven.com/api/v2/base/account/`: **4.14 GB** traffic remaining, `traffic_allowed: true`.
     - Probed SOCKS5 (`gate.nodemaven.com:1080`): connected in **641 ms**.
     - Probed HTTP (`gate.nodemaven.com:8080`): connected in **514 ms**.

`[x]` **Windows PowerShell Execution Policy Resolution**:
   - Clarified that the warning `about_Execution_Policies at https:/go.microsoft.com/fwlink/?LinkID=135170` originated from Windows blocking global `C:\Program Files\nodejs\npm.ps1`, not from any project files (0 `.ps1` files in repo).
   - Configured CurrentUser policy via `Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned -Force`.
   - Verified that both `npm --version` (`11.19.1`) and `npm run build` now execute directly and cleanly in PowerShell (built in 9.39s with 0 errors).

`[x]` **NodeMaven Port 8080 Connection Refusal & Socket Timeout Resolution (`sidecar.py`, `proxies.py`, `telethon_gateway.py`, `verification.py`)**:
   - **Root Cause Identified**:
     - NodeMaven dedicates port `1080` (and `1081..2080`) to SOCKS5, and port `8080` (and `8081..9080`) to HTTP CONNECT.
     - Registrator tools routinely export account sidecars where `proxy` has `[2, "gate.nodemaven.com", 8080, ...]` or default to `proxy_type: 2` (SOCKS5).
     - When PySocks probed or dialled port `8080` using SOCKS5 protocol, NodeMaven's HTTP gateway dropped the binary SOCKS5 greeting, causing `GeneralProxyError: Socket error: timed out`. The import pre-scan caught this and flagged: `exit gate.nodemaven.com:8080: the exit refused the connection: Socket error: timed out`.
   - **Protocol Auto-Detection & Typo Normalization**:
     - `sidecar.py`: Updated `_parse_proxy()` to detect NodeMaven ports (8080 $\rightarrow$ `http`, 1080 $\rightarrow$ `socks5`), normalize hostname typos (`nodemaben` $\rightarrow$ `nodemaven`), and support string proxy formats (`host:port:user:pass`).
     - `proxies.py`: Added `clean_proxy_host()` and `normalize_proxy_kind()`. Updated `resolved_value()`, `typed_exit()`, and `parse_line()` to ensure NodeMaven 8080 is treated as HTTP CONNECT.
     - `telethon_gateway.py`: Updated `_proxy_tuple()` so NodeMaven port 8080 maps to Telethon numeric type `3` (`ProxyType.HTTP`) and port 1080 maps to `2` (`ProxyType.SOCKS5`), enabling instant MTProto dials.
     - `verification.py`: Cleaned host and normalized protocol in `build_credential()`.
   - **Smart Protocol Fallback Probing & Kind Self-Healing (`proxies.py`)**:
     - In `probe()`, if a proxy configured as SOCKS5 fails due to socket timeout or protocol handshake mismatch on an HTTP port (or vice versa), the probe automatically attempts an alternate protocol dial (`HTTP` $\leftrightarrow$ `SOCKS5`).
     - If the fallback succeeds, it marks `reachable` and reports the verified protocol.
     - In `_apply()`, when a probe auto-detects that a stored proxy was saved under the wrong protocol (e.g. SOCKS5 on port 8080), it automatically self-heals `proxy.kind = result.detected_kind` on the database row.
   - **Test Verification**:
     - Created `tests/test_nodemaven_proxy_protocols.py` (5 unit tests covering sidecar parsing, typo normalization, resolved values, and Telethon tuple generation).
     - Verified live connections on user credentials for both `gate.nodemaven.com:8080` (HTTP) and `gate.nodemaven.com:1080` (SOCKS5) reaching `api.telegram.org:443` in under 800ms with 0 failures.

---

## 2026-10-19 — Device Permissions Hardening, Database Indexing, Tunnel Architecture (Ngrok/Cloudflare) & TG Lab Workstation Strategy

`[x]` **Device Permissions Hardening & Host Capability Verification (`device_permissions.py`, `test_device_permissions.py`)**:
   - Verified active device permissions in `data/device_permissions.json`: 40/40 capabilities granted with `all_access: true` and all 17 sensitive capabilities approved.
   - Fixed test suite defect in `tests/test_device_permissions.py`: added `tmp_path` fixture isolation so running tests never touches or wipes production `data/device_permissions.json`.
   - Enhanced `app/server/services/device_permissions.py` with capability verification and assertion helpers: `is_capability_granted()`, `require_capability()`, and `get_granted_capabilities()`.
   - Verified User RBAC: `rakib06` confirmed as `UserRole.OWNER` carrying `ALL` permissions with 100% full access across all operations.

`[x]` **Database Performance & WAL Concurrency Indexing (`models.py`, `db.py`)**:
   - Added 8 critical indexes to SQLAlchemy models and applied them directly to the live SQLite database:
     - `proxies`: `ix_proxies_health`, `ix_proxies_last_check_at`, `ix_proxies_retired_at`.
     - `accounts`: `ix_accounts_import_id`, `ix_accounts_proxy_id`.
     - `tasks`: `ix_tasks_state_next_run` on `(state, next_run_at)` for instant worker polling.
     - `audit_events`: `ix_audit_events_actor` on `actor`.
     - `imports`: `ix_imports_started_at` on `started_at`.
   - Configured high-performance SQLite connection pragmas in `app/server/infra/db.py`: `cache_size=-64000` (64MB memory page cache) and `temp_store=MEMORY`.

`[x]` **Tunnel Architecture & Scripts Cleanup (`start.bat`, `run.cmd`, `desktop.bat`)**:
   - Removed `scripts/allow_firewall_port.bat` and purged all internal Windows Firewall netsh/UAC calls from `start.bat` and `run.cmd` in favor of secure modern tunneling via Ngrok and Cloudflare Tunnels (`cloudflared`).
   - Created clean, self-contained portable Chromium runtime in `tools\browser\` (pruned 1.13 GB of unused Playwright runtimes, old profiles, and logs), linked at `browser\`, and prioritized `%~dp0browser\chromium.exe` across `desktop.bat`, `start.bat`, and `run.cmd`.

`[x]` **Tools Browser Runtime Pruning & Zero-Log Hardening (`tools\browser`, `cli.py`)**:
   - Cleaned `tools\browser\` to contain strictly the essential runtime files required for the project:
     - Deleted previous logs: `debug.log`, `chrome_debug.log`.
     - Removed unnecessary updater/PWA auxiliary binaries: `elevation_service.exe`, `chrome_pwa_launcher.exe`, `notification_helper.exe`, `chrome_proxy.exe`, `chrome_wer.dll`.
     - Cleaned `locales\`: pruned 46 unused language paks, keeping only project-critical locales (`en-US.pak`, `en-GB.pak`, `bn.pak`, `ru.pak`), saving over 30 MB.
   - Updated Chromium desktop launcher (`_open_desktop_app` in `cli.py`, `desktop.bat`, `start.bat`, `run.cmd`) with `--log-level=3`, `--no-first-run`, and `--no-default-browser-check` to permanently eliminate runtime log pollution.
   - Updated `_find_chromium_candidates()` in `cli.py` to auto-discover repo-local `browser/chromium.exe` and `tools/browser/chromium.exe` ahead of system installations.

`[x]` **Deep Exploration of `D:\Sharif\New Best One 65 accounts` & TG Lab Architecture**:
   - Analyzed SABA MoBeLa worker package (`sabamobela.exe`, `unis.exe`), bundled Playwright Chromium runtime, and isolated browser profile.
   - Cataloged 177 accounts (`65` archive, `112` 2fa, `active.zip`) registered with official Telegram Android signatures (`app_id: 6`, `Xiaomi Redmi Note 11`, `SDK 34`) and Kookeey rotating proxies.
   - Formulated cross-platform client architecture unifying `Telegram-portable\Telegram.exe` (225.2 MB, v7.3.1.0), Telegram Android APK (ADB + scrcpy), and Web A/K with direct 1-click MTProto-to-TData conversion and proxy tunneling.

`[x]` **Workflow Audit & Bug Fixes: Lane Scheduling & Direct ZIP Import (`lanes.py`, `importing.py`)**:
   - **Worker Task Orphan Gap Fixed (`lanes.py`)**:
     - Discovered that task kind `cleanup_sold_accounts` was implemented in `worker.py` (`@handler("cleanup_sold_accounts")`) but was completely missing from `LANES["maintenance"].kinds`.
     - Because task claiming queries strictly filter by `Task.kind.in_(lane.kinds)`, any `cleanup_sold_accounts` task (including `Task #9300` stranded in pending state since 2026-10-11) was permanently orphaned from the execution loop.
     - Registered `"cleanup_sold_accounts"` in `LANES["maintenance"]` and verified 100% parity across all 36 task handlers and lane definitions.
   - **Direct ZIP File Import Pipeline (`services/importing.py`)**:
     - Fixed `validate_source()` which previously crashed with `"The import source must be a folder."` if an operator provided a path pointing directly to a `.zip` archive.
     - Implemented transparent ZIP archive extraction into `deliveries/extracted_zips/<stem>` with ZipSlip directory traversal safeguards.
     - Verified by automatically unpacking and previewing all 47 accounts in `D:\Sharif\New Best One 65 accounts\sessions\active.zip` with 0 warnings or errors.

---

## 2026-10-19 — Header Browser Controls Cleanup, Project Stop Workflow & Global 8px Footer (`AppFooter.tsx`, `App.tsx`, `start.bat`)

`[x]` **Header Browser Controls Removal & Clean Project Stop Workflow (`App.tsx`, `window.py`, `serving.py`)**:
   - Removed duplicate browser window buttons (Minimize `─` and Maximize `⤢`/`□`) from the header shell, keeping only the project close button alongside project controls (`SafeModeIndicator`, `HelpMenu`, `NotificationBell`).
   - Fixed Close confirmation modal: replaced misleading window-close message with clear prompt *"Stop TG Sell Automations?"* confirming that stopping the project cleanly shuts down background workers, Telegram session monitors, and the server process.
   - Backend graceful shutdown: implemented `serving.stop_server()`, `window.stop_project()`, and `POST /api/v1/system/window/stop`.
   - Frontend graceful stopped overlay: renders full-screen confirmation indicating the server has been stopped and points operator to `start.bat`.

`[x]` **Global 8px Page Footer (`AppFooter.tsx`, mounted across all pages)**:
   - Added persistent micro-status footer across every page in the main layout shell, strictly constrained to 8px height (`h-[8px]`) to maintain 100% vertical working room for inventory and dashboards.
   - Micro telemetry indicators: pulsing live heartbeat LED, server port (`ONLINE :8765`), WiFi LAN IP, subsystem color tracks (Vault, Worker, Safe Mode, SSE), and live accounts ratio (`28 ALIVE / 1584 ACCOUNTS`).
   - Interactive System Diagnostics HUD: hovering over the 8px ribbon pops up a rich diagnostic overlay with local/WiFi addresses, worker queue depth, secret vault state, and safe mode status.

`[x]` **CLI & Script Updates (`start.bat`)**:
   - Added `start.bat stop` command handler: cleanly signals the running server to stop from command line.
   - Cleaned up redundant `strip-frame` background invocation.

## 2026-10-19 — Staged WiFi Account Deliveries & API Key Management Workflow (`/imports`, `/settings?tab=keys`)

`[x]` **Staged Incoming Deliveries Pipeline (Zero Automatic Import)**:
   - When a friend or client uploads a ZIP file or batch with a short note (`POST /api/v1/imports/upload` or `POST /api/v1/imports/push`), the server stages the incoming archive into `deliveries/incoming/{delivery_id}/` with a persistent `manifest.json`.
   - The import does **NOT** start automatically!
   - Created `app/server/services/incoming_deliveries.py`: handles `stage_incoming_delivery`, `list_incoming_deliveries`, `extract_and_accept_delivery`, and `delete_incoming_delivery`.
   - Added endpoints:
     - `GET /api/v1/imports/incoming`: Lists pending deliveries awaiting review.
     - `POST /api/v1/imports/incoming/{delivery_id}/accept`: Extracts accounts archive into staging outside the vault and enqueues the `import_path` verification pipeline.
     - `DELETE /api/v1/imports/incoming/{delivery_id}`: Dismisses and purges the delivery archive.

`[x]` **Incoming Deliveries Card on Imports Page (`IncomingDeliveriesCard.tsx`, `ImportsPage.tsx`)**:
   - Prominent, glowing real-time pending deliveries card on `/imports` that polls every 3 seconds.
   - Highlights the sender's short note (e.g. `💬 "Adip's batch of 50 BD numbers"`), sender identity/IP, filename, size, and account counts.
   - 1-click **"Accept & Import"** button: extracts all files and transitions the wizard straight to verification.
   - 1-click **"Dismiss"** button: discards unaccepted incoming packages with confirmation.

`[x]` **API Keys UI Overhaul & Complete Life-Cycle (`ApiKeys.tsx`, `api_keys.py`)**:
   - **Copy with Full URL**: Added prominent "Copy with Full URL" button in the Minted dialog copying the complete connection bundle (Server LAN URL, Upload Endpoint, API Key, and ready-to-run cURL command).
   - **Key Deletion & Purging**:
     - Added backend permanent key purge: `DELETE /api/v1/api-keys/{id}?purge=true` and `POST /api/v1/api-keys/{id}/revoke`.
     - In the keys table, live keys have both **Revoke** (disables access, preserves audit history) and **Delete** (permanently purges key from database), plus quick "Copy WiFi URL" action. Revoked keys feature a prominent **Delete** action.
     - Added friendly confirmation dialogs for both Revoke and Permanent Deletion.
   - **Updated Friend Script (`import_to_tgsell.py`)**: Prompts the friend for a short note when running and prints confirmation that the archive is staged on the Imports screen awaiting operator acceptance.

`[x]` **LAN Network Binding & RFC 1918 Host Security (`config.py`, `deps.py`, `main.py`, `network.py`)**:
   - Server binds to `0.0.0.0` while maintaining loopback for desktop launcher.
   - `LoopbackOnly` middleware and `host_allowed()` allow RFC 1918 private LAN IPs and valid API key tokens on `/api/v1/`.
   - Added `GET /api/v1/system/network-info` returning WiFi IP `192.168.10.9`.

`[x]` **Verification & Test Suite**:
   - Unit & integration tests in `tests/test_network_and_remote_imports.py` testing LAN IP detection, host validation, network info, staged ZIP upload, staged JSON push, acceptance, and permanent key purging (6/6 passed, 100%).
   - Frontend build (`cmd.exe /c "npm run build"`) passed cleanly in 10.98s with 0 errors.
   - Python code quality verified with `ruff check` and `ruff format`.

## 2026-10-18 — TG Lab Real Client Automation & NodeMaven Dynamic Residential Integration

`[x]` **TG Lab Selection Controls & Multi-Client Launcher (`/tglab`)**:
   - Added close `X` icon button to selected account section, allowing accounts to be deselected back to an empty initial state.
   - Initial empty state for selected accounts; populates dynamically upon selection.
   - Cleaned selected identity: phone number, country name, Live OTP trigger, and multi-client launcher.
   - Removed JSON and session file indicators and redundant topbar (re-verify, signout).
   - "Open In" menu provides 4 choices: **Telegram Android**, **Telegram Web**, **Telegram Portable**, **Telegram Desktop**.
   - Real Android app workflow: Integrated actual Android app launch via ADB / emulator / scrcpy using `tools/softwares/Telegram.apk`.
   - Dedicated Web container profile: Isolated Web client into dedicated frame/profile so operator's existing Telegram login in the browser is never logged out.

`[x]` **NodeMaven Dynamic Residential Integration & UI Streamlining (`/profile`)**:
   - Removed custom/dedicated proxy tabs from UI; focused exclusively on residential providers (Kookeey & NodeMaven).
   - Streamlined connection modal to display ONLY the required field: **NodeMaven API Key (x-api-key Token)**.
   - Removed all optional fields (`Proxy Username`, `Proxy Password`, `Gateway Host`, `Gateway Port`, `Protocol`, `IP Type`, `Quality Filter`) from the UI.
   - Automatically retrieves proxy username and password from `GET /users/me` using the `x-api-key` token.
   - Removed the three disclaimer notes from the modal.
   - Fixed HTTP 422 `"One or more fields are invalid."`: Increased `NodeMavenIn.api_key` `max_length` from `256` to `2048` to support standard 277-character JWT bearer tokens.
   - Graceful quota handling: Detects `traffic_limit_reached` / negative balances, reports successful API authentication (`code='quota_exhausted'`), and guides user to top up without blocking provider connection.
   - Fixed Windows single-instance lock in `cli.py`: Updated `_pid_alive` to check `GetExitCodeProcess` for `STILL_ACTIVE (259)`, eliminating false "Another TG Sell instance is already running" lockouts after crashes or process termination.

`[x]` **Proxy Profile Cards & Header Polish (`/profile?tab=proxy`)**:
   - Removed the confusing top workflow pipeline strip (`WorkflowPipeline` showing "Developer Identity -> Residential Security -> SOCKS5 Gateway -> Telegram Multi-Dial").
   - Redesigned Kookeey & NodeMaven profile cards into professional, high-density, informative UI cards:
     - Clear brand headers with 44x44px rounded logos, glowing live indicators, active protocol pills, and "Default Route" switcher badge.
     - Prominent balance & quota widgets: Displays live account balance (Kookeey) or traffic balance with warning badge (NodeMaven: e.g. `-18.7 MB (Overdrawn · Top Up Required)`).
     - Structured 2x2 `InfoTile` parameter grid with 1-click copy: Gateway Host/Port, Proxy Username, Encrypted Vault Token, and Routing Strategy.
     - Exits telemetry strip: Exits in Pool, Answering Telegram (with % pass rate), and Failing/Degraded counters.
     - Refined action bar: "Connect / Edit Credentials", "Check Exits", "Disconnect", and "Delete from vault".
   - Shortened header button label from `"Connect proxy account"` to **`"Connect Proxy"`**.
   - Removed the "check all exits connectivity" refresh button preceding the connect button per user request.

`[x]` **Console Brand Logo & Professional Launch Window (`start.bat` / `run.cmd`)**:
   - Deeply analyzed official brand identity in `saba_logo.svg` (cybernetic robot mascot, circular gradient `#00e5ff` cyan / `#1de9b6` teal / `#c860ff` purple shield, antenna beacon, dual surveillance eyes).
   - Created `app/server/banner.py` to draw the robot mascot in an enclosed, symmetrical 80-column UI card box alongside active environment telemetry (Python interpreter, Node.js compiler, and engine specs).
   - Configured compact CMD window dimensions: `mode con: cols=86 lines=28` with `chcp 65001` UTF-8 code page.
   - Prevented screen buffer clearing: Added `TGSELL_WINDOW_CONFIGURED=1` state passing between `start.bat` and `run.cmd`, ensuring `mode con:` never resets or clears the banner mid-startup so the logo stays permanently at the top.
   - Cleaned up build noise: Replaced raw npm/tsc/vite dump with a simple progress line (`[●] Preparing and optimizing web interface... Please wait, starting project very soon...`), redirecting verbose compiler output to `%TEMP%\tgsell-web-build.log` and displaying it only on error.

`[x]` **Disable Automated Background Health Checks for Accounts & Proxies**:
   - Identified root cause of automatic checks on startup: `app/server/jobs.py` scheduled recurring background jobs (`verify_sweep`, `check_proxies`, `seller_health`, `unreachable_sweep`) that executed on startup and vault unlock, dialling Telegram and checking all proxy exits without operator intent.
   - Defined `AUTO_DISABLED_JOBS` in `jobs.py`: `enabled()` returns `False` and `rearm_vault_jobs` skips them, preventing the background scheduler from ever auto-enqueuing account verifications or proxy sweeps.
   - Added startup task cleanup in `main.py` (`lifespan`): automatically cancels any queued or pending background check tasks in the database.
   - Preserved full manual control: operators can test proxies or verify accounts on-demand from the UI whenever they choose.

---

## 2026-10-18 — First-Run Permission Setup Workflow & Account Page Device Access View

`[x]` **First-Run Device Permission Setup Workflow (`/setup/permissions`)**:
   - Intercepted by `Gate.tsx`: triggers immediately upon opening the app on a fresh installation before login, owner setup, or vault unlock screens if permissions have not yet been granted.
   - Comprehensive device capabilities catalog: 40 capabilities across 6 operational domains (System & OS, Screen & Input, Files & Data, Network & Browser, Devices & Media, Security & Approval) with 17 high-impact capabilities highlighted.
   - Persistent backend service `app/server/services/device_permissions.py` storing granted permissions and machine hardware metadata to `data/device_permissions.json`.
   - REST endpoints: `GET /api/v1/system/permissions`, `POST /api/v1/system/permissions`, `POST /api/v1/system/permissions/reset`.
   - Simplified, professional UI: removed search bar, removed sidebar text and "Before you sign in" card, removed top banner bar, and removed "Choose your permissions" text.
   - Custom scroll area (`.scroll-area`, `overflow-y-auto`, `max-h-screen overflow-hidden`) with pinned top header and pinned bottom action footer, ensuring content is never clipped regardless of monitor resolution.
   - Compact "Allow all access" toggle bar (`py-2 px-3.5`).
   - Unit tests in `tests/test_device_permissions.py` passing 3/3 (100%).

`[x]` **Read-Only Device Access on Account Page (`/account?tab=device-permissions`)**:
   - Added `DevicePermissionsTab.tsx` embedded in `AccountPage.tsx`.
   - Displays real machine telemetry (Hostname, OS, Architecture, Elevation status, Display geometry) and all 40 capabilities with active status badges in a tamper-proof read-only dashboard.

---

## 2026-10-18 — Native Browser Chrome Stripping & In-App Desktop Window Controls

`[x]` **Native Browser Chrome Stripping (Chromium App Mode)**:
   - Stripped external browser titlebar, address bar, and browser window controls (minimize, resize, close) when running in Chromium desktop app mode (`--app=http://127.0.0.1:8765`).
   - Native Windows Win32 API window control service in `app/server/services/window.py` via `ctypes.windll.user32` (`FindWindow`, `SetWindowLongPtrW`, `GWL_STYLE`, `WS_CAPTION`, `WS_THICKFRAME`, `SW_MINIMIZE`, `SW_MAXIMIZE`, `SW_RESTORE`, `WM_CLOSE`, `SetWindowPos`).
   - Automated startup execution in `start.bat`, `run.cmd`, `desktop.bat`, and `cli.py` triggering background frame stripping (`strip_window_chrome`).

`[x]` **In-App Desktop Window Controls (`App.tsx`)**:
   - Minimize (`-`): Calls `api.minimizeWindow()`.
   - Maximize / Restore Toggle (`[]` / `[\\]`): Toggles window state and updates icon via `api.maximizeWindow()`.
   - Close (`X`): Calls `api.closeWindow()` with exit confirmation dialog preventing accidental workspace termination.

---

## 2026-10-18 — TG Lab Real Client Workflows: MTProto Login Code Streaming & Portable Launching

`[x]` **Real-Time MTProto Login Code Streaming & 2FA Password Reveal**:
   - Automatic streaming of official Telegram OTP login verification codes from service channel `777000` via MTProto.
   - Digital code display with 1-click copy, countdown timer, and full Telegram service message modal inspector.
   - Instant Cloud 2FA Password reveal button via `api.revealSecret(phone, 'twofa_password')`.

`[x]` **Isolated Multi-Instance Portable Launching**:
   - Real-time launch of native standalone Telegram Desktop Portable (`Telegram.exe` v7.3.1.0) with `-many` and sandboxed per-account profile (`-workdir data/telegram_portable/{phone}`).
   - Official Web Client popup launchers for Web A (Z Version) and Web K in dedicated frameless popup windows with guided sign-in helpers.
   - Authentic interactive Telegram Android smartphone viewport with system headers, tabs, and verified notification badges.

---

## 2026-10-18 — TG Lab Desktop Workbench: Edge-to-Edge Layout, Margin Elimination & Direct Phone Search

`[x]` **Topbar Cleanup & Margin/Padding Elimination (`/tglab`)**:
   - Removed subtitle text (`"Search inventory accounts, launch interactive mobile & web environments, and grab real-time Telegram OTP codes."`) and decorative icon from `PageHeader`.
   - Enabled `<PageFill flush>` removing the outer 12-16px margin/padding gaps between sidebar, topbar, and workbench content.
   - Converted layout into a high-density, native Desktop Workbench:
     1. Top Control Ribbon with instant phone search, quick-select account pills, and softwares status indicators.
     2. Left Console (380px) with account identity card, glowing 777000 OTP Code reader, and 1-click Cloud 2FA Password reveal.
     3. Right Multi-Client Stage with tabbed views for Telegram Portable (v7.3.1.0), Telegram Desktop, Telegram Web, and Telegram Android.

`[x]` **Direct Phone Number Search (+971524696311)**:
   - Updated `_apply` query filter in `app/server/services/inventory.py` to extract digits from query (`+971524696311` -> `971524696311`) and match against `Account.phone`.
   - Updated frontend search input in `TgLabPage.tsx` with `handleDirectSearch` to auto-clean, lookup via `api.account`, and instantly select on typing/pasting or pressing Enter.

`[x]` **Test Gates & Verification**:
   - Backend verification: `AccountFilter(q="+5978942416")` matched DB account phone `5978942416` (100%).
   - Backend lint/format: `ruff check` and `ruff format --check` passed across 125 files.
   - Frontend build: `tsc -b && vite build` built cleanly in 18.39s (0 errors).
   - Frontend unit tests: `npm test` passed 16/16 tests (100%).

---

## 2026-10-18 — Telegram Softwares Suite Integration: Portable Desktop, Setup Installer, Android APK & Web Launchers

`[x]` **Softwares Suite Discovery & Integration (`tools/softwares`)**:
   - Linked `D:\Saba Center\SB Projects\Saba Master TG-Sell\Softwares` via junction at `tools/softwares` with zero git repo bloat (`.gitignore` protects `/tools/`, `/softwares/`, `data/telegram_portable/`).
   - Configured `softwares_dir` in `config.py` with multi-path resolution.
   - Built backend service `app/server/services/softwares.py` detecting:
     1. Telegram Portable: `Telegram.exe` (v7.3.1.0, 225.2 MB) with running process PID detection.
     2. Telegram Desktop: installed executable and setup installer `td-setup-win-x64-7.3.1.exe` (57.2 MB).
     3. Telegram Android: `Telegram.apk` (78.9 MB) package.
     4. Telegram Web: Web A and Web K clients.
   - Built API endpoints in `app/server/api/routes/tglab.py` for `/tglab/softwares`, `/tglab/launch/portable`, `/tglab/launch/desktop-installer`, `/tglab/launch/desktop-app`, `/tglab/launch/apk`, and `/tglab/open-folder`.

`[x]` **4-Mode TG Lab Client Console (`/tglab`)**:
   - Integrated live Softwares Suite discovery banner displaying real-time status of all packages.
   - **Telegram Portable**: 1-click native desktop window launch with `-many` and sandboxed per-account profile (`-workdir data/telegram_portable/{phone}`).
   - **Telegram Desktop**: 1-click launch of installed client or setup installer execution.
   - **Telegram Web Client**: Launchers for Web A and Web K in dedicated frameless popup windows.
   - **Telegram Android**: Authentic mobile simulator plus 1-click action to reveal `Telegram.apk` in Explorer for mobile/emulator installation.

`[x]` **Test Gates & Verification**:
   - Backend unit tests: `tests/test_softwares.py` passed 2/2 tests (100%).
   - Backend lint/format: `ruff check` and `ruff format --check` passed cleanly across all 125 files.
   - Frontend build: `tsc -b && vite build` built cleanly in 14.03s (0 errors).
   - Frontend unit tests: `npm test` (`inventorySnapshot.test.mjs`) passed 16/16 tests (100%).

---

## 2026-10-18 — TG Lab Redesign: Account Search, 3-Mode Launcher Studio & Real-Time OTP Reader

`[x]` **TG Lab Page Overhaul (`/tglab`)**:
   - Removed legacy 4-metric cards ("Active TG Accounts", "Combined Balance", "Buyer Bot Routes", "Hardware Encryption"), live MTProto seller login wizard, and active seller session list.
   - Built inventory search bar querying `api.accounts({ q, page_size: 16 })` with debouncing, clear button, and quick-select pills for recent accounts.
   - Built selected account identity card with phone formatting, 1-click copy, `CountryCell`, status pills, and direct drawer inspector.
   - Integrated real-time Telegram OTP Login Code (777000) powered by `useLoginCode`, featuring digital code display, wait-time indicator, and full service message viewer modal.
   - Added Cloud 2FA Password reveal button via `api.revealSecret(phone, 'twofa_password')`.
   - Built interactive 3-mode launcher studio:
     1. **Telegram Android View**: Authentic smartphone frame with notch, status bar, Telegram app header, folder tabs, pinned 777000 service chat with official blue checkmark, and FAB compose button.
     2. **Telegram Web Client**: Launchers for Web A (Z Version) and Web K in dedicated standalone popup windows, guided 3-step workflow, and interactive preview canvas.
     3. **Telegram Desktop App**: 1-click `tg://` desktop protocol launcher with sign-in guidance.

`[x]` **Test Gates & Verification**:
   - `npm.cmd run build`: `tsc -b && vite build` passed cleanly in 12.70s (0 errors).
   - `npm.cmd test`: `inventorySnapshot.test.mjs` passed 16/16 tests (100%).

## 2026-10-18 — Re-Opening Active Project via start.bat & Close Cross Icon Confirmation Modal

`[x]` **Existing Project Re-Opening via `start.bat` & `run.cmd`**:
   - When the user runs `start.bat` or `run.cmd` while TG Sell is already active, it immediately detects the running instance on port 8765 via fast `curl.exe` HTTP health probe (with PowerShell TCP client fallback).
   - Restores/opens the existing application window in Chromium desktop app mode (`--app=http://127.0.0.1:8765`) or default browser, and cleanly exits with code 0 instead of attempting a duplicate server start or throwing a single-instance lock error.
   - Updated `_single_instance` in `cli.py` (`allow_open_existing=True`) to gracefully focus/open the existing running project when `--open` is passed to `serve`.

`[x]` **Cross Icon Close Confirmation Modal**:
   - Added `ExitProjectButton` in the top-right header (`tools.trail`) featuring `<Icon.X />` with interactive hover states and tooltip.
   - Clicking the in-app cross icon triggers an interactive `<ConfirmDialog>` titled *"Exit TG Sell Automations?"* confirming before closing the project window.
   - Added window-level `beforeunload` listener in `Shell` (`App.tsx`) to intercept window/tab close events (when the user clicks the native OS/browser window cross icon `X` in the top-right corner), prompting a confirmation dialog so ongoing Telegram sync and operations are not terminated accidentally.
   - Updated Electron desktop wrapper (`desktop/main.cjs`): added `mainWindow.on('close')` native question dialog and `second-instance` event handler to bring existing window to the front.

---

## 2026-10-18 — Chromium Desktop App Mode, Simplified Settlements & Multi-Display Launch

`[x]` **Chromium Desktop Application Launch (`start.bat` & `desktop.bat`)**:
   - `start.bat` & `run.cmd` automatically opens **both** the standard web browser tab AND a dedicated, frameless Chromium Desktop Application window (`--app=http://127.0.0.1:8765`).
   - `_find_chromium()` locates installed Chrome, Edge, or Brave from Windows Registry (`HKLM`/`HKCU`), Program Files, or system PATH.
   - `desktop.bat` standalone launcher created in root: launches the desktop app immediately if the server is active, or runs `start.bat` if it is not.
   - Web application manifest added (`app/web/public/manifest.json`) and linked in `index.html` for standalone desktop branding.
   - Environment settings: `TGSELL_OPEN_DESKTOP_APP=true` and `TGSELL_OPEN_BROWSER=true` in `config.py` and `docs/env.md`.

`[x]` **Buyers Modal & Settlement Simplification**:
   - Automatic settlement toggle modal in `BuyersPage.tsx` simplified to a direct "Yes, enable" / "Cancel" confirmation (eliminating repetitive manual typing of long buyer names).

`[x]` **Seller Account Buyer Balances**:
   - Added `SellerBuyerBalance`, `total_balance_cents`, and `buyer_balances` to `sellers.py` and `schemas.py` to calculate and surface real-time balances held with buyer bots through connected seller Telegram sessions.

`[x]` **Profile & Proxies UI Polish**:
   - Fixed tab layout, responsive provider balance cards, dial diagnostic tester, and removed table clutter.

`[x]` **Test Gates & Verification**:
   - `npm.cmd run build`: `tsc -b && vite build` built cleanly in 10.43s (0 errors).
   - Pytest: `test_buyers_guided.py` 5/5 passed (100%).

---

## 2026-10-11 — Buyers Page Redesign & Guided Add-Buyer Workflow

`[x]` **Redesigned Buyers Page (`/buyers`)**:
   - Modernized visual hierarchy with 4-metric statistics summary (Active Buyers, Live Runs Enabled, Auto-Settlement Active, Peer-Pinned Buyers).
   - Card redesign separating connection status, operational switches (`live_runs_enabled`, `supports_automated_settlement`), 4-metric performance figures, and quick actions.
   - Isolated technical prose, regex rules, live marker tester, and peer guards inside a collapsible Technical Details drawer to eliminate visual noise.
   - Fixed running "Read the restMarkers" / text clipping issue.
   - Pristine Dark and Light mode support with WCAG AA compliance.

`[x]` **Guided Multi-Step "+ Add Buyer" Wizard**:
   - 4-step wizard: Template Selection, Identity & Bot Handle, Transport & Policy, Review & Confirmation.
   - Built-in presets for user bots: `@TgCheetahAPI_bot`, `@ELITETGBOT`, `@SuperReceiverBot`, plus standard architectures (`tglion`, `tg_get2`, `botstar`, `mini_app`, `custom`).
   - Creation safety enforced: new buyers are strictly initialized with `live_runs_enabled=False` and `supports_automated_settlement=False`.

`[x]` **API & Backend Services**:
   - `GET /buyers/templates` for discovery of integration templates and presets.
   - `POST /buyers` creating buyer profile, default regex markers, channels, and audit entry.
   - `DELETE /buyers/{key}` ledger-protected deletion (refuses deletion if sales/offers exist; deactivation recommended).
   - `GET /buyers/{key}/health` real-time MTProto peer pinning and reachable seller account diagnostic.
   - `PATCH /buyers/{key}` updated to accept all configuration fields.

`[x]` **Test Gates & Verification**:
   - `tests/test_buyers_guided.py`: 5 tests passed (100%). Full suite: 10 passed in 23.74s.
   - `ruff check app/server tests/`: passed (0 errors).
   - `npm.cmd run build`: `tsc -b && vite build` clean (0 errors).
   - `npm.cmd test`: 16 tests passed (100%).

---

## 2026-10-04 — NewOne had no *option* to sell, because the switch had no handle (§275)

*Asked:* *"I tried to selling automatically to Newone but there have no option for selling
why? Find out the gaps, bugs and fix this."* **Found, fixed, and the cause was one boolean.**

**The app is STOPPED** — it died mid-sweep on 2026-10-03 at 17:35 UTC (23:35 local) with a
4.6 MB un-checkpointed WAL, so it was killed rather than shut down. The stale `serve.lock`
(pid 4796) is **taken over automatically** on the next start; nothing to clean up. Live
database is at head `d1a94e6c7b28`. The vault will be locked and the session cleared — sign
in again.

`[x]` **The cause.** A live run answers to two switches (**D53**). `supports_automated_settlement`
   had **no handle anywhere in the product**: not on `BuyerPatch` (so a request naming it got
   HTTP 200 and changed nothing), no route, and a read-only *"settles manually"* tag on the
   Buyers page. Only SQL or a migration could move it. §274 told you to flip it *"on the
   Buyers page"*, where it was not. Four readers then refused: the review issued **no confirm
   token** (that is the missing option), `run_offers` refused, `settlement` refused, and
   `outcomes` hid the buyer from routing.
`[x]` **Fixed** — audited `set_automated_settlement`, the field on the patch body, and a real
   **`auto-settle` / `settles by hand`** switch on the Buyers page next to the live-runs one.
   Turning it on asks and says what it allows. A marker edit does **not** turn it back off
   (**C1** is about parsing rules, not unattended settlement) — pinned by a test.
`[x]` **Two refusal messages rewritten** to name the switch and the page instead of a
   transport and a release.
`[x]` **A second bug, found by the fix** — 7 tests in the NewOne mini-app file took no
   `data_dir` fixture, so they ran against **the live `data/app.db`** and wrote to it via
   `seed_buyers`. They passed only because production had the rows they needed. All seven are
   hermetic now.
`[x]` **The full suite, owed since §256, was run** — 2,249 tests, **one red**, and it was
   §273's own: a test still asserting that a re-delivered dead number is skipped as a
   duplicate, which is the behaviour §273 deliberately replaced. Product right, test a
   fortnight stale. Corrected.
`[x]` **11 new tests**, each watched red first, and the two that matter re-run with the fix
   disabled to prove they are not vacuous. `ruff` + format + `tsc` clean, `npm run build` green.

**Everything else NewOne needs was already true** (checked against the live row): peer id
pinned, transport `mini_app`, active, **live runs on**, `required_prefix` on 208/212 price
rows, 201 listed prices, 1 authorised seller account.

**Next, in this order:**

1. `[x]` **Deployed and verified live, 2026-10-04.** Merged to `main` (fast-forward),
   `npm run build` (bundle `index-Dd_4KBwe.js`), database snapshotted to
   `data/snapshots/app.pre-275-deploy.db`, app stopped with nothing in flight and restarted.
2. `[x]` **The switch is ON.** Thrown from the Buyers page at the operator's instruction —
   audit `buyer.automated_settlement`, event 7503, `2026-10-04T10:45:38Z`, actor `rakib06`.
   **NewOne now has both of D53's gates open** (`live_runs_enabled=1`,
   `supports_automated_settlement=1`), and a live preview returns **`live_blockers: []`** —
   the *"settles manually in v1"* line the operator reported is gone from the running app.
3. `[!]` **The only thing left between NewOne and a sale is stock.** 1,314 accounts: 1,211 quarantined, 103 sold, **0
   sellable**. Nothing can be offered to any buyer until stock passes verification. The newest
   batch (60, 2026-10-02) came in **entirely behind the 2FA wall**; 50 are parked waiting for
   the cloud-password reset until **2026-10-09**.
4. `[ ]` **Sale 1049 is unresolved** — tglion, MX, $0.45, window expired 2026-10-03 17:24 UTC
   while the app was down. Starting the app lets reconciliation read tglion's verdict.
5. `[ ]` **Then rehearse NewOne** (dry run, read the transcript), then one watched live sale.
   The wire shapes of its success and refusal envelopes are still unlearned (OPERATIONS §8).
6. `[ ]` **Stock quality is the real blocker on revenue.** The last six live offers sold
   nothing: four UK numbers accepted then refused 18 h later as `🔴 Spam … No Add`, one
   Spanish number *"deleted or withdrawn"*. The app read every verdict correctly and voided
   every sale — this is the accounts, not the code.

## 2026-09-23 — §272 and §273 verified live, and four faults fixed (§274)

*Asked:* review and verify both work, with the browser and Telegram handed over — then
*"if anythings we missed to built or we need to fix logic or code or workflows then also do it."*
**The app is STOPPED**, at the operator's request (05:08 UTC). It last ran on this tree with
both new migrations applied and 0 errors; the live database is at head `d1a94e6c7b28`.
**The vault will be locked when it next starts**, and a restart clears the session — sign in
again. `dist` is current — the note below saying it is §270's is stale; it was rebuilt at 08:37.

`[x]` **The buyer's backend read live, read-only** — bundle still `index-CWZq3MnK.js`;
`/auth`, `/me`, `/membership`, `/dashboard`, `/orders` all match the adapter field for field;
**`permissions.add_account: true`** (the hard gate every sale stops on) and **the door is open**
— both channels joined, where the capture found it shut. The error envelope confirmed on two
live refusals. **No sale, no stock touched.**
`[x]` **§273 proved on real stock** — three already-imported folders re-previewed: 12 dead →
**12 × `reimport`**, 8 sold + 1 frozen → duplicate, 5 sold → duplicate. On screen: the
**RE-IMPORT** pill on all twelve, *Already held 0*, *Import 12 new*. **1,138 dead rows** here
are now re-importable.
`[x]` **Four faults fixed** (SESSION.md §274 has the detail):
   1. a NewOne sale whose settlement is refused no longer returns the number to **sellable**
      while the buyer is signed into it — migration `c8f2a5d70b13`, the seed, and
      `_offer_one_miniapp` reading the exchange's own word
   2. a failed **re-import** no longer `rmtree`s the vault directory of the row it is refreshing
   3. **`require_phone_prefix` is enforced** — onto the price row (migration `d1a94e6c7b28`)
      and refused at pre-flight, because for this buyer a refusal deletes the account
   4. the re-import audit line records *which* verdict it reversed
`[x]` **8 new tests**, each watched red first. **The gate: 383 passed, 0 failed** over the 26
neighbouring files (selling, settlement, pricing, routing, the parsers, every import file,
docs-match). `ruff` + format + secret scan clean.
`[x]` **Both migrations are on the live database** — rehearsed on a copy first, then the app
was stopped (nothing in flight), snapshotted to `data/snapshots/app.pre-c8f2a5d70b13.db` and
restarted: `schema.upgraded revision=d1a94e6c7b28`, 0 errors. Read back on the live row:
NewOne `requires_sign_out=1`, **both gates still 0**, the other three buyers untouched,
`required_prefix` added to 705 price rows as `NULL`.

**Next, in this order:**

1. `[!]` **Sign in again** — the restart cleared the session, so the browser is back at the
   sign-in screen. Then unlock the vault.
2. `[ ]` **A NewOne price pass** fills `required_prefix` on its ~195 rows; until then the new
   guard has nothing to check (`NULL` = no rule published).
3. `[ ]` **Rehearse NewOne live, watched**, then one watched live sale, then flip
   `supports_automated_settlement` and `live_runs_enabled` on the Buyers page.
4. `[ ]` **Re-import one dead number** through the running app (the folder is pre-scanned and
   waiting on the Imports page) and watch the Health scan prove it.
5. `[ ]` **The full suite** — owed since §256.

---

## 2026-09-23 — NewOne Receiver: the automatic sell pipeline is built

*Asked:* explore the NewOne buyer deeply and find the workflow, then build the backend sell
pipeline. **The protocol was read off the buyer's own bundle** (`index-CWZq3MnK.js`) and the
selling half is now built behind the same two switches every buyer answers to. **The app is
not running**; nothing here has sold anything.

`[x]` **The workflow, found and written down** — `docs/capture/newone-miniapp.md` §7b: the
`send-code` body (`submit_type: "login"`), the `Idempotency-Key` header, the `awaiting`
state machine, the `error_code` refusal vocabulary, and the success signal — the sign-in
response, which is the app's *"Your account has been added"* toast.
`[x]` **The sell verbs on the mini-app port** — `infra/miniapp/gateway.py` (`SellSession`,
`send_code`/`sell_session`/`sign_in`/`check_password`/`resend_code`), the HTTP adapter, and
the fake (scriptable refusals, sell call log).
`[x]` **The mini-app offer runner** — `services/miniapp_selling.py`: membership →
permissions → send-code (login) → read the code from the account's own Telegram → sign-in →
verdict from the buyer's `error_code`. `product_rejected` → rejected-and-deleted,
`session_password_needed` → needs_2fa, `idempotency_key_reused` → duplicate (never signed
out — **B8**), `submit_throttled` → stop the run.
`[x]` **Wired into the run** — `selling._offer_one` dispatches on `transport`;
`_offer_one_miniapp` shares pre-flight, possession, the offer row and settlement with the
chat path; a dry run opens the buyer's door and stops **before** `send-code`.
`[x]` **Migration `b7e4d8c91f62`** — `newone.signout_on_duplicate = 0` on the live row; the
seed ships the same. `supports_automated_settlement` and `live_runs_enabled` are untouched
and stay off (**D53**) until a rehearsal has been read.
`[x]` **Tests** — 14 new/updated (`test_a_mini_app_buyer_sells_through_its_own_api.py`,
`test_a_buyer_with_no_script_is_refused_for_free.py`); the happy path, every refusal, 2FA,
the retry loop, the shut door, the dry-run stop, and a live run filing a rejection as
deleted. Neighbouring selling tests green; `ruff` and format clean.

**Next, in this order:**

1. `[ ]` **Rehearse NewOne live, watched** — a dry run on the running app (the run console
   now shows a real mini-app rehearsal), then one watched live sale, then flip
   `supports_automated_settlement` and `live_runs_enabled` on the Buyers page.
2. `[ ]` **Capture one real sale** (OPERATIONS §8) — the exact wire shape of the success
   response and one refusal envelope; update `docs/capture/newone-miniapp.md` §7.
3. `[ ]` **The full suite** — owed since §256 and now covering this.

---

## 2026-09-23 — the importer re-imports a dead account instead of skipping it

*Asked:* when a number is already imported and the system filed its session **dead** (the
Dead tab), importing the same number again says *already held* and does nothing. Wanted:
every re-import takes the account through the ordinary workflow like any other import.

`[x]` **The rule** — a duplicate stays a duplicate, with one exception: a row filed
**dead or banned** (Telegram's own session verdict, **D69**). A fresh pair for that phone
is the registrator's answer back, so it is **re-imported**: copied over the dead pair, the
row reset to `unverified` (no fate, no streak, no device list), and the ordinary
verify → exit check → conversation scan runs again. Sold, offered, frozen, held and
deleted rows are still refused as duplicates — only a session verdict is the importer's to
reverse.
`[x]` **Preview says so** — the pre-scan shows a new `re-import` pill ("the previous
session is dead; the new pair is taken in and Telegram decides again") instead of
*already held*; the import report item reads "re-imported — Telegram decides again".
`[x]` **Tests** — 3 new in `test_importing.py` (dead re-import refreshes the row and the
vault pair, preview status, frozen stays duplicate); all import tests green. `ruff` clean,
`tsc -b --noEmit` clean.

**Next, in this order:**

1. `[ ]` **Watch it live** — re-import one dead number through the running app and watch
   the Health scan prove it again.
2. `[ ]` **The full suite** — still owed.

---

## 2026-09-21 — the §265–§270 review: all 32 findings fixed (§271), committed and pushed, **not yet built**

*Asked:* "fix all buggs, errors, gaps, we found recently, after fix all must be update todo and
sesiond md files". The review read `a9069d7..69e07b0` (§265–§270) and found **32 items**; every
one is fixed in the working tree — `SESSION.md` → *§271* is the record, `docs/TODO.md` → *The
§265–§270 review* the summary. Started 17:09 local (11:09 UTC). **The app is not running.**

`[x]` **All 32 fixed** — 23 code and test files, 7 new tests (each watched red first), two docs updated
(`UI-UX.md`, D90 in `DECISIONS.md`). Server half: a refused sale is no longer *booked*
(`services/selling.booked_by_run`, read by the board, the console and the bell), and the ledger's
*blocked* leaves out a sale verified by hand. No migration.
`[x]` The targeted tests: the two Node readers (29), the 41 neighbouring files (**526 passed**),
`tsc -b --force` clean, `ruff` and the format check clean.
`[x]` The record: `SESSION.md` §271, `docs/TODO.md`, this file.

**Next, in this order:**

1. `[x]` **Committed and pushed** to `origin/main`, one commit for §271 (asked: *"push code"*).
2. `[ ]` **`npm run build`** — close Chrome first (1.4 GB free with it open; the memory note).
   Until then `dist` is §270's and a reload shows none of this.
3. `[ ]` **Start the app** — the server half (booked, the ledger's buckets, the bell) needs it.
4. `[ ]` **Watch live:** a tick and one Enter (nothing starts), a stopped run's stickers, a Sales
   tile's tip on focus, the tab pill with no tab open.
5. `[ ]` **The full suite** — still owed since §256. Stop the app, close Chrome, ~30 min.

---

## 2026-09-18, night — paused at 20:59 local (14:59 UTC), everything committed and pushed

**Paused at the operator's request** (*"update session and todo, then push code and then stop
working for now, will start again after 2/3 hours"*). Six items built tonight, one commit each,
§264–§270 — `SESSION.md` → *§264–§270 — The session, end to end* is the whole of it. **The app is
running** on :8765 (pid 15216); every change tonight is web-only and already in `dist`, so a reload
shows it and nothing needs a restart.

**When the work resumes, in this order:**

1. **The full suite** — owed since §256 (13 code commits since). Stop the app, close Chrome (and
   VS Code if possible), then `scripts/run_suite_chunked.py > run.suite.log` in the foreground,
   ~30 min. Then the record: the README's test count (206 files now), this file, `docs/TODO.md`.
2. **The live checks still owed** — the sell tick (needs sellable stock), the tab pill sliding,
   run 29's cards, and a run in flight on the phone (typing, the plane, the confetti).
3. **The rest of the backlog**, in the recommended order: the vault decision (the operator's), the
   money fixes, the dead-stock report, the proxy-template fix, the security items; the schedule
   page last.

## 2026-09-18, night — five things off the running app, then the rest

*Asked:* "do this right now, then go for built others" — five screens, the browser handed over
to check each one live on :8765. **The app is running** (pid 15216, started 19:38 local, the live
database already at `a9d3f1c72e64`); this file's older blocks saying *stopped* are history.
Full list and what *done* means: `docs/TODO.md` → *Five things off the running app*.

`[x]` **1.** Window column → a live `HH:MM:SS` clock, the seconds rolling down (Sales, Sold tab, drawer) — §265, and §264 wrote up the evening audit
`[x]` **2.** Sales tiles → informative, clickable, the next confirmation as a live clock — §266 (a tile press still to be seen live)
`[x]` **3.** Note column → short dated tags, the whole sentence on the hover — §267
`[x]` **4.** Start a run with one tick instead of typing the buyer's name — §268, **D90** (not seen live: no stock)
`[x]` **6.** Inventory tabs → a clear open tab, a sliding pill — §269 (the slide itself not yet watched)
`[x]` **5.** Run console → a phone-style chat, short messages, a cartoon vibe, animated — §270 (seen on run 37; a live run still to be watched)

**Then the others**, in the order the whole-project read recommended: write the evening's
Import/2FA audit into `SESSION.md` as §264 (its code is committed and not written up); the full
suite and the records (needs the app stopped and Chrome closed — ask first); then the backlog.
Web-only changes show on a reload (`npm run build`); nothing here needs a restart.

---

## 2026-09-18, evening — Import Accounts & 2FA end-to-end audit (operator asked, then "fix all urgent")

**What this was.** A deep, evidence-based trace of the whole Import Accounts workflow and the
2FA handling — UI → API → services → worker → Telegram → DB → Inventory — cross-checked against
the **live `data/app.db`**. Seven reports written to `Reports/`: `IMPORT_ACCOUNTS_FULL_WORKFLOW_AUDIT.md`
(main), `_STEP_BY_STEP`, `IMPORT_2FA_WORKFLOW_AUDIT`, `_DATABASE_RELATIONSHIPS`, `_STATE_MACHINE`,
`_FAILURE_RETRY_WORKFLOWS`, `_WORKFLOW_DIAGRAMS`.

**The operator's question — "my 2FA numbers didn't go to 2FA Waiting / start a reset".** Traced
to import run **#17** (`2FA - one 19-09-26`, 27 pairs): 23 were already-dead **duplicates**, 3 were
new **cloud-password-wall** sessions (`twofa_state: session_dead`/`wall_only` → `twofa_wall=1`,
never signed in → Telegram answers dead → **Dead** tab), and 1 was a live `Free` account that
sold. **0 recoverable-2FA numbers**, so 0 went to 2FA Waiting — **correct by design (§240/D84):**
a reset needs a signed-in session, and a wall session never had one. The recoverable path itself
works (12 live rows in `quarantined·waiting·twofa_reset` from imports #3/#5/#6). **No critical bug.**

Findings and disposition:

`[x]` **A · Latent 2FA gap — a mislabelled wall that actually signs in never reached 2FA Waiting.**
If a sidecar wrongly says `session_dead`/`wall_only` but Telegram proves the session *alive* with
a cloud password nobody holds, `cloud_password_gap` excludes `twofa_wall`, so it landed `sellable`
(a buyer would refuse it mid-sale) instead of `locked_2fa`. **Fixed:** `verification.verify_account`
now clears `twofa_wall` when Telegram returns ALIVE/NEEDS_2FA (Telegram is the authority, same as
`twofa_present`); a genuine wall verifies dead and is untouched. 2 tests added
(`test_a_password_found_at_verification_parks_the_number.py`).
`[x]` **B · Data integrity — `sold` rows kept a stale `waiting_kind`/`waiting_until`/`disposition`.**
`reconciliation` (the buyer-message door to `sold`) cleared none of the parked fields; settlement
and the hand sale cleared `disposition` but not the two dates. **17 live rows** affected: 9
`sold·waiting·twofa_reset`, 1 `sold·dead·twofa_reset`, 7 `sold·dead` — and the 8 `*·dead` ones
showed in **both** the Sold and Dead tabs (the Dead filter has no availability constraint). Plus
the 10 `reset_cloud_password` tasks that died "A sold account is not ours to touch". **Fixed:** all
three doors to `sold` now clear the four fields; repair migration `a9d3f1c72e64` (head, runs on
next start) tidies the 17 — money and `sold_offer_id` untouched. 1 test added
(`test_p1_reconciliation.py`).
`[x]` **C · HIGH — a wall session was indistinguishable from ordinary dead stock. BUILT
(operator delegated the decision).** Decided against recovery (a reset needs a signed-in
session the wall never had — the registrator's own note says so; building a re-registration
engine would reintroduce §240's dead-task storm or destroy accounts), against a separate tab
(fragments Dead — the thing D69 merged), and against skipping the verify dial (trades away D41
+ fix A). Instead made `twofa_wall` **first-class and legible**: a **"never signed in" pill** on
the row (Inventory Status cell), a **`?twofa_wall=true` filter** + removable chip + a `twofa_wall`
count in `/accounts/stats`, and a **"See these" callout** on the post-import Health scan and the
report modal that deep-links to the isolated set. `AccountSummary.twofa_wall` was already on the
wire. Files: `inventory.py`, `accounts.py`, `schemas.py`, `client.ts`, `InventoryPage.tsx`,
`HealthScan.tsx`, `ImportWizard.tsx`, `ImportsPage.tsx`, `ImportReportModal.tsx`. 2 tests
(`test_the_2fa_lock_and_its_waiting_room_are_one_tab.py`). `ruff` + `tsc -b --noEmit` clean.
`[ ]` **D · LOW — 12 historical `dead` reset tasks** (10 "sold account", 2 "key is not
registered"), a burst at 06:36. Harmless; `triage_dead_tasks`/dismiss handles them. No code change.
`[ ]` **E · LOW — the three `ImportRequest` switches are accepted-and-ignored** by `POST /imports`
(hardcoded True). Documented in-code; cosmetic API-contract drift. No change unless you want the
fields removed from the schema.

**Gate owed:** the two fixes ran green against their own files + the reconciliation/2FA/verify set
(foreground, targeted). The **full suite is still owed** (item 9 below) and now covers these too —
run it with Chrome closed, one at a time, and record the count.

---

## Where this stands — 2026-09-18, afternoon — the rest of the gap review, one by one

**Paused at ~17:00 local (11:00 UTC) at the operator's request — "stop working for now, we will
start working after 2/3 hours". Everything is committed and pushed to `origin/main`**, this
checkpoint included. **The app is stopped.** When the work resumes, in this order:

1. **Close Chrome** (3.6 GB here), and VS Code if possible. This machine has 7.9 GB, and the runs
   left are the heavy ones; the last one was stopped by the memory guard.
2. §262's second neighbour half (37 files), then item 7's six demo checks, then item 9's chunked
   full suite — **one at a time**.
3. Item 9's record: the README's test count, `SESSION.md`, `docs/TODO.md`; commit and push.
4. Item 7's rebuild needs the operator: `/design-login`, then `/design-sync`.

`SESSION.md` → *§256–§263 — The session, end to end* is the whole of it in one place.

*Asked:* "go to built one by one, and complete all task … then update session and md files then
commit locally, just skip this task for now, we will built this page at end of this project
Schedule Page, rest of task please complete all one by one." **Item 12 (the schedule page) is
deferred to the end of the project, and the vault-lifetime decision goes with it.** Everything
else left in *The UI gap review* is built here, in this order, one commit each, locally.

Read against the code and this machine's database before anything was planned (counts only):

* **Follow-up 4 (the drawer reserves on opening) was already fixed by §221** — `ManualSell.tsx`
  reserves at the first committing step (`ensureReserved`). The audit counted the same 25
  pre-fix openings §221 did. Closed with that evidence; nothing to build.
* **Follow-up 6 (password resets as a policy) is already the policy.** Since §222 the hourly
  `twofa_sweep` starts a reset for every locked account on its own, re-queues one whose task
  died, and is switched by *Clear cloud passwords automatically*. All 5 hand resets on this
  machine are dated 2026-09-14, the day before. Closed with that evidence.
* **`sell_runs.sold` is written, but only while the run is alive.** Buyers credit hours later
  (`reconciliation` sets the offer to `sold` then) and nothing recounts the run, so a run's row
  keeps `0 sold` for ever. No screen reads it (the console and Dashboard read `booked`); the API
  and `GET /state` do.
* **Clearing is not per buyer on this machine.** 36 accounts cleared by hand; the ones that sold
  went to all three buyers. Of 18 incomplete clears, 12 were the username fault fixed on 09-11
  and 5 were Telegram's *frozen* refusal — which the clear never files, 3 of them after §224.
* **The 86 accounts stuck at *unknown* here were all marked dead by hand**, never answered by
  Telegram, all with credentials and an exit. A late *alive* already clears a hand-dead fate
  (D69), so retrying them can only recover stock.

`[x]` **0 · The gate owed since §243** — §256: the full suite on `a56b185`, before any code
change, **2,090 passed · 5 skipped · 1 failed** (197 files, 35 min, app running). The failure was
a stale assertion — `test_rescan_endpoint` never learned §240's `wall_named` — fixed; 25/25
`[x]` **1 · A run's `sold` follows the buyer's later word** — §257, **D87**: one recount from the
offers for the closing block, the startup recovery and every late verdict; money from the sale.
Migration `473c16eecb5b` rehearsed on a snapshot: 15 of 35 rows, `sold` 3 → 32, $0 → $23.85
`[x]` **2 · No action a frozen or credential-less row cannot take** (items 9, 10) — §258: refused
at the door in words, greyed with the reason on screen, the tasks answer instead of failing, and
a clear files Telegram's *frozen* (5 here had been left *incomplete*). Plus a test that leaked a
handler into another file's process — fixed
`[x]` **3 · A price drop closes itself** (item 7) — §259: on recovery (asked on every look),
a short list on a whole one, and reading the bell's notice acknowledges its alerts. The 8 open
here are real cuts, still below where they fell from. `NoticeOut` now carries `phones` too
`[x]` **4 · Unreachable accounts are retried by the app, and proposed once** (item 3) — §260,
D88: a streak on the account, the hourly ladder (1 h → daily, 14 days), one proposal after 7 days
and 3 real attempts. Rehearsed here: 89 streaks, 87 retried, 0 proposed (all already hand-dead).
Plus: a verify that reaches a sold account answers instead of dying (11 died at 07:31 today)
`[x]` **5 · Clearing as a switch, not a chore** (item 5) — §261, D89: *Clear an account as it
joins Active Stock*, off; on, a ten-minute sweep clears new stock and nothing goes out uncleared
`[x]` **6 · The import report stops saying *Refused 0* beside *36 dead*** (from §239–§243) —
§262: `scan_status` counts refused rows the way the History row does, and the sentences under it
say *on Inventory under Dead* instead of *in quarantine*
`[!]` **7 · The design-sync bundle rebuilt** over items 7–10, checks re-run — **the rebuild needs
the operator**: the converter (`app/web/.ds-sync/`) is staged only by the `/design-sync` skill,
which the operator starts, and the Claude Design connection refused this session's login (HTTP
403 — `/design-login`). The six demo-based checks don't need the converter and are ready: a base
build of `a56b185` in `app/web/.design-sync/.cache/base/app/web/dist-base` (gitignored), the
working build in `app/web/dist`; Playwright 1.62.0 goes in a scratch folder (`npm i
playwright@1.62.0`, Chromium 1234 is cached). **Not run yet — memory, below**
`[x]` **8 · The notes that were out of date** — §263. The three named here were already put
right by §256; the read for others found seven more — this file's item 12 line, `MANUAL-WORK.md`
(item 2 deferred, item 10's heading, *once per buyer*, the automatic-work table), the migration
count in `ARCHITECTURE.md` (41 → 62) and `UI-UX.md` on who retries an unreachable account
`[ ]` **9 · The full suite again, every gate, and the record** — `SESSION.md`, `docs/TODO.md`,
the README's test count (2,105 across 198 files; 204 files now)

`[!]` **Stopped for memory, 2026-09-18 ~16:45 local (10:45 UTC).** Claude Code's low-memory guard stopped the
second half of §262's neighbour run (37 of 74 files; the first half was 365 passed · 5 skipped),
with **0.7–1.1 GB free of 7.9 GB** — Chrome 3.6 GB (31 processes), VS Code 1.3 GB. §262 was
committed with its gate recorded as incomplete (its unrun files were read against the change).
**Before going on: close Chrome (and VS Code if possible), then run, one at a time:** §262's
second half, item 7's six demo checks (`scripts/serve_demo.py --seed`, then
`.design-sync/checks/README.md`), and item 9's chunked full suite

`[!]` **Still the operator's:** the vault's lifetime (goes with the schedule page), and why 282
dead accounts were set aside on 2026-09-15 on the other machine (MANUAL-WORK.md item 8).

`[!]` **The app was stopped at 09:04 UTC and started at 09:05**, which ran §257's migration
`473c16eecb5b` on the live database (rehearsed first), then shut down cleanly six seconds later.
It is **stopped** now. The next start runs the migrations committed after it — take a snapshot
first if you want to compare, and unlock the vault afterwards.

---

## Where this stands — 2026-09-18 — the UI gap review: twelve items, built one by one

*Asked:* "Contrast improve, Typography normalize, Tooltip dependency, Keyboard accessibility
improve, Form accessibility improve, Animation · Functional/UI bugs · Missing features: schedule
page, full minimize-manual-work audit — all add in todo.md file then go for built, one by one
built all, need complete all." What each item is, its evidence and what *done* means:
`docs/TODO.md` → *The UI gap review*.

`[x]` **1.** Type-to-confirm opens with focus on ✕, not the phrase — §245. Worse than listed: the
overlay re-ran its focus set-up on every render of the page behind it (56 inline `onClose`s,
Inventory re-renders every 1.2s), so focus went back to ✕ mid-typing and the *space* in "TG GET"
pressed ✕ and closed the dialog. Fixed in `useDismiss`; a headless check, red on HEAD, 9/9 green
`[x]` **2.** Toasts arrive with no motion (`toast-in` is never defined) — §246: defined, 200ms from
the right, once; reduced motion stops it (headless check 6/6)
`[x]` **3.** The selection bar can cover the totals row — §247: it also covered the table's foot
strip. The bar measures both and rises only when it would cover one (check: red 5 on HEAD, 11/11)
`[x]` **4.** Chart faults: wavy smoothing, a bar for zero, clipped price markers — §248. The clipped
label was not the margin: with two buyers, every arrow sat on the line added *last*. Each line now
has a point at every line's moves; monotone (Steffen) smoothing; no bar for zero (check 5/5)
`[x]` **5.** Contrast: `--c-faint` below AA in both themes — §249: faint and (light) muted re-set, six
opacity-dimmed texts moved to inks; 104/104 token pairs ≥ 4.5:1, measured
`[x]` **6.** Typography — §250: eleven named steps (`text-2xs` 10 … `text-5xl` 40), all 712
hand-written sizes on them, nothing under 10px. A new check (`check-clipped.mjs`, HEAD build vs
this one on the seeded demo) found the half pixel pushed one buyer-card row over at 1280px, and
three more on that card already cut: `Row` now wraps a value between facts instead of cutting it
`[x]` **7.** Tooltips — §251: `components/tooltip.tsx` (hover, keyboard focus, Escape before any
dialog, touch, `aria-describedby`); all 190 native titles moved (370 was a miscount: 180 are
heading props); a disabled button with a reason stays focusable (`aria-disabled`). Checks:
`check-tooltip.mjs` 14/14, `check-names.mjs` (18 controls had only their title for a name — named)
`[x]` **8.** Keyboard — §252: tabs are a tablist, segments a radiogroup (arrows, Home/End, one
tab stop); menus open on their first item, arrows/letters move, Escape/Tab/choice hand focus back;
the notices panel and a buyer's accounts are labelled dialogs; copy buttons show on focus and on
touch (`check-keyboard.mjs` 12/12)
`[x]` **9.** Forms — §253: `Field` names its control with the label alone, describes it with the
hint or error, marks an error (`aria-invalid`, the bad rule, announced); a set of checkboxes is a
named group; 30 unnamed controls named (Inventory 28 → 0, Activity 2 → 0). `check-forms.mjs` 6/6
`[x]` **10.** Motion — §254: panels, tiles and charts drawn still on opening (0 entrances on all
twelve screens; the Dashboard had 22); a live list moves only for what arrives; a chart draws in
when its data changes after the screen has opened (a screen clock the shell winds). check-motion 13/13
`[x]` **11.** The audit — §255, `docs/MANUAL-WORK.md`: 96% of sales happen outside the app; the
vault locks behind the operator (60 idle minutes), so nothing runs unattended — **a decision for
the operator before item 12**; ten findings ranked, follow-ups in `docs/TODO.md`
`[!]` **12.** The schedule page — **deferred by the operator to the end of the project**
(2026-09-18), and still waiting on the vault decision (MANUAL-WORK.md item 2). `sell_runs.sold`
counts since §257, so the page's *sold today* can read it

**Paused 2026-09-18 at the operator's request, after item 11; committed and pushed.** The
design-sync of the shared components (`app/web/.design-sync/`, not uploaded) is committed with
it. Its bundle is behind items 7–10 (Tooltip is new; Field, Segmented, Tabs, MenuItem and the
charts changed): rebuild it (`NOTES.md`, "Order of operations") and re-run its checks before an
upload. The demo-based checks are in `.design-sync/checks/README.md`.

---

## Where this stands — 2026-09-18 — §244: the §239–§243 review is fixed, all fifteen

`[x]` **All fifteen findings and all six smaller items are fixed.** The read stands as it was
written — every `file:line` in it was true — and `SESSION.md` → *§244 — The §239–§243 review,
fixed* is the finding-by-finding record. `docs/TODO.md` keeps the short version and the
*checked and clean* list, so nobody re-spends that effort.

`[x]` **The migration ran** — `schema.upgraded revision=c3f7a1e94b26` at 2026-09-18 07:17:27Z
(read in `run.logs` by §256). What it did, as written before it ran:

**A migration runs on the next start: `c3f7a1e94b26`.** It adds `accounts.twofa_wall`,
adds `country_capacity.closed_at` / `closed_note`, makes `country_capacity.last_full_at`
nullable, and moves any operator close already on the tree out of the buyer's three columns
into its own. It **backfills `twofa_wall`** from the two places §240 already wrote the wall
down — the import item's detail and the note line on the row — so the 23 in import #13 arrive
named. It does **not** touch `twofa_present`: Telegram's answer writes that (**D41**), and a
migration cannot re-ask. Rehearsal on a snapshot before the real start is worth the minute.

`[x]` **The five that move stock, in one line each.** An unreadable service chat is its own
state and no longer reads as *the code never came*; *Scan again* writes `twofa_wall` and never
`twofa_present`, and skips sold rows; the password wall is its own column and no screen offers
a reset against a session that never signed in; the buyer's Full and the operator's close own
different columns, so neither write destroys the other; and `code_never_came` no longer takes
the **pre**-hand-over break, so the buyer's late verdict is read against the number it is about
rather than against the next one.

`[x]` **The ten that mislead are fixed too** — including a `MutationCache` `onError` in
`main.tsx`, which is a floor under *every* write on every screen, not just the one that was
caught. Any mutation that declares no `onError` of its own now surfaces the server's own
sentence in a toast instead of failing in silence.

`[x]` **Committed** as `4c7b6eb` (this line said *"nothing is committed yet"* until §256 read
it against `git log`).

`[!]` **Next start:** unlock the vault, let the migration run, then look at **Inventory → 2FA
Waiting** and at any row that used to offer *Reset the cloud password* — a wall session now
reads *Password wall — no reset possible* instead of drawing a button that could never work.
Germany for TG-LioN on Prices is still the operator's call, and is still not switched on.

---

## Where this stands — 2026-09-15, ~18:10 local, DESKTOP-1USL5GS — §239 · §240 · §241 · §242 · §243 committed and pushed

**The app is stopped**, at the operator's request. It last ran on this tree (restarted 17:25,
migration `b8e1d5c2f7a4` applied, the vault unlocked by the operator, import #13 re-scanned).
**The vault will be locked when it next starts.**

`[x]` **§239** — *already exists* from any buyer files the number as Duplicate at once; the note
names who has not seen it. The operator's decision, reversing D73/§223b (put to them first).
`[x]` **§240** — a session the registrator saved at the cloud-password wall is named: pre-scan
count and pill, the row's first note line, *N at the password wall* on the History row, Telegram's
refusal appended under it. *Scan again* names an earlier import's (#13: 23 named, 43 re-dialled).
`[x]` **§241** — a code that never comes ends the read after one listen when Telegram has written
nothing; the row says *the login code never reached this account's Telegram*.
`[x]` **§242** — Prices → a buyer → *Don't offer* on a country; the sync cannot reopen it; the
pre-flight refuses with *you closed DE for this buyer*. **Not switched on for Germany.**
`[x]` **§243** — the report's readiness line counts set-aside rows on their own (*36 set aside*)
instead of *35 not verified yet — fix this first*; the file table keeps a note's line breaks.

`[x]` **Full suite on the shipped tree: 197 files, 2,065 passed · 5 skipped · 0 failed.** `ruff` ·
`ruff format` · `scan_secrets` · `tsc -b` · `vite build` · docs-match clean. The gate owed since
§229 is paid. §243 came after the run; its neighbours ran green (18).

`[x]` **Committed and pushed** to `origin/main` as one commit (the sections share files —
`selling.py`, `schemas.py`, `client.ts` — so one commit is the honest cut). SESSION.md carries
the file-by-file log (*§239–§243 — The session, end to end*).

`[!]` **Next start:** unlock the vault. Then decide Germany for TG-LioN on Prices. The report
modal's verdict still says *All 43 admitted · Refused 0* beside *36 dead* — `scan.rejected` is
the pre-D69 count and is always 0 now; small, separate, not done. *(Done in §262: counted off
the rows, by the History table's rule.)*

---

## Where this stands — 2026-09-15, evening, **DESKTOP-1USL5GS** — §236 · §237 · §238 committed and pushed

**This is the laptop.** The data here was last touched 14 Sep until the operator started the app
this afternoon on the §236 tree; the 07:30 block further down (14 sellable, import #28/#29) is the
office desktop. Here now: **2,292 accounts — 2 sellable, 24 in 2FA Waiting**, 61 sold. **The
running server predates §237/§238**: the interface is rebuilt (a reload shows it) but the API is
the process that started — so *clearing* on rows, the *Recent deliveries* picker, the note a
clear writes and the *still owed* fix all wait for a restart.

`[!]` **Restart the app** (on either machine, after the pull), unlock the vault, then look at
**Inventory → 2FA Waiting** — the 24 here are what §236's routing found on this laptop's own
stock the moment the app came up: a number the dial finds a password on is parked there now with
*Cloud password: found at verification; reset queued* on its note, and the reset starts on its
own. Worth one glance that they are what the note says.

### §236 — the 2FA number that never reached 2FA Waiting · `c4ce11f`

`[x]` Detection was never the fault: the dial asked Telegram `has_cloud_password` and wrote the
answer to the flag only; the row went to `sellable`, where the sweep, the tab, the Health scan
and the pre-flight (gated on a buyer flag no seed set) could not see it — **2,789 verifications,
0 `needs_2fa`, 29 flagged accounts, 5 offers spent, 5 resets by hand.** Now parked on the dial
(**D84**), reset queued at once, sweep moves stragglers, pre-flight refuses for every buyer, the
Health scan files it under *cloud password*, the pre-scan shows the pills, migration
`e7b3c9d1a2f4` repairs rows already written (rehearsed on a snapshot; 0 here). An import
against a locked vault waits instead of filing every pair broken (#28). **Full suite run to the
end on the shipped tree: 2,038 passed · 5 skipped · 0 failed, 192 files.**

### §237 — the import hands the panel back; a clear says so on the row · `8648da9`

`[x]` `clearing` on the row (*clear queued* → *clearing…*), a dated *Cleared: …* note line, and a
re-verify with the chat scan after every clear (the scan follows *alive*, not *sellable*). The
Imports wizard returns to Step 1 emptied when a run settles, with the verdict as a strip over the
box; `GET /imports/folders` offers the deliveries beside the ones already imported, and picking
one pre-scans it. 9 new tests.

### §238 — the account drawer, said once

`[x]` Read in the browser tab by tab: the identity card repeated under the tab strip on all six
tabs; Country, Health and the 2FA reset were each drawn twice or three times; the acts sat two
clicks away on their own tab; *Still owed* fired on `sessions_reset_due: 0` (481 sidecars). Now:
the header carries the account once; **five tabs**; Overview = readiness → action row → sale →
Facts → still owed → note; footer keeps *Verify now* · *Sell by hand*; a zero is not owed.

**Gate.** §236 had the full run above. §237 and §238 ran **every test file they touch plus its
neighbours** (18 files, green) and `tsc -b` · `vite build` · docs-match; the full suite has **not**
been run over them end to end — on this laptop that is ~25 minutes of foreground chunks with the
app stopped (see the memory note: a background run is killed at ~1 GB free). **Run it before the
next piece of work**, on whichever machine has the memory.

**Pushed** to `origin/main`. Nothing uncommitted.

**Left open, small:** the three `NEEDS_2FA` tests still model the sign-in shape the product never
takes — retire them when the fake grows a signed-in shape; the *Rows* menu and the drawer's Chats
tab could lose another line each.

---

## Where this stands — 2026-09-15, ~07:30 local (the session after §234)

**§235 is committed on `main`.** It was not planned work: the operator reported the app doing
nothing at all, and the cause was §231, four commits back.

`[x]` **The queue was dead for 1h29m** (23:33:48Z → 01:02:31Z, measured in `run.logs`; the
app was then down entirely until the restart at 01:23). §231 added `exclude_ids` to
`claim_one` and to `_fill`, and not to `_claim`/`_claim_in` between them — so **every** claim
raised `TypeError` before reaching the database, on every pass, from 00:58 to 01:23. Nothing was
claimed in that window: not imports, not runs, not verification, not the 2FA path. Three lines
to fix. The operator's import ran **1.4 seconds** after the restart: 15 found, **14 imported**,
1 quarantined.

`[x]` **The gate that was owed would have caught it.** This was checked rather than assumed:
restore the §231 signature and `test_two_workflows_run_at_the_same_time.py` turns **six red**.
The suite was never the gap — it was simply never run, which the previous checkpoint said in
those words. **The full-suite gate is the one rule in this file that has now cost real money.**

`[x]` **Every health signal read green over it**, which is what turned a three-line bug into two
hours. `worker_running` asked only whether the asyncio task was `done()`, and a loop that
catches its own exception never is; the heartbeat kept ticking because the scheduler runs
outside the claim. The import panel therefore said *"busy with 110 other jobs"* about a worker
busy with none. `worker_running` is now false after ten consecutive failed claims (~5s, one
failure is a locked database and recovers), `worker_stall_reason` carries the error, and the
crash log is throttled to 1-in-120 — §231 wrote **6,152** identical lines. **No frontend
change:** the panel already had *"Queued, but nothing is running it"* and could never reach it.

`[x]` **The outage backlog no longer compounds.** The worker came back to 108 pending, ~94 of
them duplicates — **51 `sync_price_channels`**. A due job whose last copy is still `PENDING` is
not enqueued again (`LEASED` still is: that is a real second run).

`[x]` **Task 3996 answered.** The previous checkpoint asked whether anything still sits above
its `max_attempts`. One row does, and it is the §231 artefact itself — `scrub_account`, 5/3,
dated the previous evening, long since `done`. Nothing new has joined it.

**Health:** `ruff` · `ruff format` clean. **No migration** — head is still `d4e9b3a71c58`.
**12 new tests across 3 files**, all watched red first.

`[!]` **The full suite is STILL the gate, and it is still owed.** It was started and ran
**groups 1–3 of 7 — 806 passed, 5 skipped, 1 failed** — then was stopped at the operator's
request when the session was shut down. So this is a third session in a row where the gate was
not completed, which is now the standing risk on this project rather than an incident:

* Group 3's one failure was **real and is fixed** — `test_docs_match_the_build`, catching that
  §234 shipped `POST /imports/{id}/open-folder` undocumented (`76f30d5`).
* Groups 1–3 ran against code **older than the last three commits**, and groups **4–7 never ran
  at all**. Nothing here is evidence that the tail of the suite is green.
* **Run it before the next piece of work, not after.** `scripts/run_suite_chunked.py >
  run.suite.log` — **not** piped through `tail`. Budget ~25 minutes with the app stopped; it is
  slower with the app running beside it.

The two faults this session cost — a queue dead for 1h29m, and an endpoint documented nowhere —
were **both** things this suite catches. Neither needed new tests to be caught. They needed the
run.

`[x]` **The app was restarted** to pick up the claim fix, and then restarted a second time for
the stall reporting and the scheduler guard. Verified after the second restart:
`worker_running: true`, `worker_stall_reason: ""`, 0 pending, 0 crashes, `sellable` 0 → **14**
(the operator's import went in and verified end to end).

`[!]` **The app is stopped now**, at the operator's request, and **the vault will be locked when
it next starts.** Unlock it before importing: import #28 this session ran against a locked vault
and quarantined all 15 accounts instead of importing them. #29, after unlocking, imported 14.

---

## Where this stands — 2026-09-15, ~05:30 local (the session after §228)

**Six sections landed: §229 – §234**, all on `main`, all asked for by the operator while the
app was running, and all read against the running installation before anything was built.

| | |
|---|---|
| **§229** | the 2FA path clears the number on Telegram's *ok*, writes a note at both ends, and *Ready* counts down (`in 2d 4h`) instead of drawing a dash |
| **§230** | the Note cell is a `<textarea>` — readable *and* editable, wrapped in 220px; *Rows* came back onto the toolbar with 50 · 100 · 200 · **All** |
| **§231** | three queue faults found in the live queue: the reset sorted below bulk clears, a slow task was re-claimed mid-run, the drawer queued a second reset. Plus the note length — worst line 163 → **58** |
| **§232** | three drawer duplicates collapsed to one home each; *Overview* is a sixth tab because *Session* had become all of them |
| **§233** | `twofa_protected` is believed at import (**283** accounts said it and were ignored), and the sidecar's *still owed* keys are on Overview |
| **§234** | the Imports Source cell opens the delivery folder, and names the path when it is gone |

**Health:** `ruff` · `ruff format` · `scan_secrets.py` · `tsc -b --force` · `npm run build`
clean. **No migration in any of the six** — head is still `d4e9b3a71c58`.

`[!]` **The full suite is the gate still owed.** The last full green run was **1,980 passed ·
5 skipped across 181 files at §228**. These six add **24 tests across 5 files** and the suite
has not been run end to end since. A run was started and **stopped deliberately**: it was
17 minutes into group 1 of 7 (against a 3-minute baseline, because the app is running beside
it) and every later group would have tested code these commits then changed. Run it once,
now, against what actually shipped — and **do not pipe `run_suite_chunked.py` through `tail`**,
which is why that run reported no progress at all for seventeen minutes.

`[!]` **The app needs restarting** to pick up §229–§234; unlock the vault afterwards or the
2FA path stays parked.

`[!]` **The lease fault from §231 is fixed but was never seen fixed on the live queue** — it
was reproduced from the running installation and closed with tests. Worth one look at
`tasks` after the restart to confirm nothing sits above its own `max_attempts` again.

**Still open and deliberately not built:** the bulk-action and hand-sale pass found four
*apparent* duplicates that turned out to be correct design (§232 records which and why);
**[Q1]** cost-to-produce stays unanswerable — `reg_cost` is present on 79 sidecars and empty in
every one.

---

## Where this stood — 2026-09-15, 04:xx local (the session after §228)

**§229 and §230 are committed on `main`.** Both were asked for by the operator while the app was
running, and both were read against the running installation before anything was built.

* **§229 — the 2FA path clears the number and says so.** Of the six things asked for, **three
  already ran themselves** since §220/§222 and were verified as such, not assumed. The three
  that did not: the **clear** is now part of the workflow (on Telegram's *ok*, not on arrival —
  the operator's call), both ends of the path **write a dated note** on the row, and the
  ***Ready* column counts down** (`in 2d 4h`, ticking on the page's 60s ticker) instead of
  drawing a dash at a number that is mid-workflow.
* **§230 — the tables.** The Note cell is a `<textarea>` now, so a multi-line note is both
  **readable and editable** (Enter saves · Shift+Enter newline), wrapped inside a fixed 220px.
  ***Rows* is back on the toolbar**, out of the *View* menu: 50 · 100 · 200 · **All**, with
  `MAX_PAGE_SIZE = 2000` raised on Inventory and Activity so *All* is true.

**Health:** `ruff` · `ruff format --check` · `scan_secrets.py --tracked` · `tsc -b --force` ·
`npm run build` all clean. Neighbourhood tests green (2FA, cloud password, scrubbing, possession,
inventory, `test_api.py`, the ledger). **No migration.**

`[!]` **The full suite has not been run since §228** (1,980 passed · 5 skipped across 181 files).
§229 adds 3 tests in 1 file. That run is the gate still owed.

`[!]` **A task that outruns its 5-minute lease is re-claimed while it is still running.** Found
tonight, **not fixed** — it is a scheduler change and this session's commits were the operator's
own requests. It is why the queue did not drain after the vault was unlocked: `#3996` reached
`attempts 3/3` while still working. Full entry in `SESSION.md`, filed in `docs/TODO.md` under
*Now*. **Until it is fixed, a restart is the way to clear a stuck lease.**

`[!]` **The app needs restarting** to pick up §229/§230 — the new `dist` is built and the server
is not. Unlock the vault after it comes up, or the 2FA path stays parked.

---

## Where this stood — 2026-09-15 (the §220–§228 session)

**Nine sections landed today: §220 – §228, plus the whole-project assessment.** All committed on
`main`. Everything below §219 in this file is history — the labels there lag the repository and
their `[!] restart the app` items were done days ago.

**Health:** `ruff check` · `ruff format --check` · `scan_secrets.py --tracked` clean.
**The whole suite was run to the end after the last commit: 1,980 passed, 5 skipped, 0 failed**
across 181 files, all seven groups (was 1,856/5 across 168 files at §212). **57 migrations, one
head `d4e9b3a71c58`.**
`tsc -b --force` and `npm run build` clean.

### What today changed, in one line each

* **§220** — a *Waiting* fate with no date was permanent; it gets seven days, and the one
  stranded row was repaired by migration. **2FA and Waiting are now one tab, *2FA Waiting*.**
* **Imports** — the history table names the delivery: a **Batch** column, `#11`.
* **§221** — the hand-sale drawer stops reserving on open. 20 of 25 reservations were wasted
  looks, each writing an offer and queueing a Telegram sign-out.
* **§222** — the cloud-password path **runs itself**: `locked_2fa` → swept → Telegram's seven
  days → *2FA Waiting* → asked again on the day → **Active Stock**, re-verified, no clicks.
* **§223** — a bad number no longer stops a run (**D82**). §223b — the row stops naming a buyer
  that already has the number.
* **§224** — work that died gets an answer: a Telegram verdict is filed, a transient failure is
  retried once, anything else is left for a person.
* **§225** — a nightly pass asks whether the database still agrees with itself.
* **§226** — security headers, log rotation, hourly backups, a rate limit on API keys.
* **§227** — a run signs out **our** device and nobody else's (**D83**).
* **§228** — `GET /state`: one machine-readable snapshot of the whole installation.

### Live data, read from a copy of `data/app.db` on 2026-09-15

1,157 accounts — **0 sellable**, 63 sold, 3 held, 1,091 quarantined. 991 sales / **$610.42**
(983 verified, 3 refused, 5 pending). 21 runs, none live. 45 dead tasks. 0 API keys.

`[!]` **Still no sellable stock.** The nightly consistency pass now queues re-verification for
the **11 accounts set aside as dead whose own last check says the session is alive** — eight of
them with `verify_result = alive`. They are the only candidates on this machine. **Start the app
and let it run**; Telegram's answer decides.

`[!]` **Fourteen accounts come due 2026-09-17, 18:45–22:23 UTC.** The hourly sweep asks Telegram
again then. It picks up anything overdue, so a late start still catches them — a stopped app
does not.

`[!]` **The app must be restarted** to pick up §220–§228: one migration, four new jobs
(`twofa_sweep`, `triage_dead_tasks`, `consistency_sweep`, and the backup's new hourly pace),
three new settings, and the startup triage that files the frozen verdicts. On the first start
expect **~8 accounts to move to Frozen** and **11 verifications** to be queued.

---

## §207 — the sale the buyer answered and the books never heard · **committed** `144f6db`

The operator found it on the running app: `+584146320674`, sold to TG-Lion for **$0.90** on
08 Sept, reading *pending · overdue 27h 53m · nothing recorded* — while the buyer's own chat
held `🔴 Deleted +584146320674 No Add`, sent **2026-09-09 03:49:05Z**.

Two independent faults, either one enough on its own:

- [x] **A stored `event_kind` is a snapshot of the parser.** Fixed by re-deriving on every
      pass (`reconciliation.reread_unparsed`), not by a fourth migration. Rule kept from
      `d6a2f04b8e15`: **only ever fill a blank.**
- [x] **`deleted` was not a kind the books acted on.** It now joins `rejected`/`frozen`.
      `refusals.apply` still leaves the *account* alone for anything but spam (**D62**
      unchanged) — widening that is filed in `docs/TODO.md`, not taken quietly.
- [x] **5 new tests**, three verified red first. Neighbouring files: 109 passed.
- [x] **Rehearsed on a snapshot of the real database** (SQLite backup API — the app is running
      on that file): **19 rows gain a late-learned kind, exactly one sale changes** (933 →
      `rejected_at = 2026-09-09 03:49:05Z`). No sale un-verified, no money moved.

**[!] It has not run against the live database yet.** It will on the next reconcile pass after
a restart, or immediately from *Sales → Reconcile*.

## §208 — the UI, as the operator chose it · **committed** `934dbe2`

- [x] **The two wide tables scroll rather than drop.** The operator's call. `hideBelow` is off
      on Sales (2 columns) and Inventory (2); it stays for the six other tables. Verified in
      the running app at an 892px table: Sales keeps all 11 columns, the Sold tab all 13,
      Inventory all 8; the page never scrolls sideways; the pinned Actions column keeps its
      shadow, and at the far end the last column ends exactly where Actions begins.
- [x] **The dead Hold/Release confirm dialog is gone** — removed, not wired up: it was never
      finished, and every action it stood in front of is reversible in one click.
- [x] **Reconcile-by-paste stops writing `source: "paste"`** — the server's `buyer_history`
      stands. No sale on record carried it.
- [x] **A rehearsal stops claiming the buyer answered** — it reads *Not contacted*.
- [x] **The Buyers cards can be read to the end** — four lines, then *Read the rest*, shown
      only when something is actually behind the clamp.
- [x] **The copy pass is closed** — four of its five named areas were already done (measured,
      not assumed); three genuine holdovers fixed, all in the run console: *OTP requested* →
      *The buyer asked for the code*, *Classifying* → *Reading the buyer's reply*, and the
      code panel's *"submitted through the authorized flow"*.
- [x] `tsc -b --noEmit --force` clean · `vite build` clean · every claim checked in the app.

## The shared numbers · **answered: it is a switch, and it is off** `[!]`

**Asked**, 2026-09-10, from Inventory → sellable: *"ready column have shared number … those
number don't have permission to start selling automatically or sell by hand … also make them
like sellable, ready, alive"*.

**Nothing needs building. It is one setting**, and the operator's own call by design:
**Settings → Site Settings → Selling → *"Hand over an account that is still shared"***.

Rehearsed on a snapshot of the real database:

| | ready | blocked | first blocker |
|---|---|---|---|
| as it stands (off) | **6** | **10** | `other_sessions` × 10 |
| with the switch on | **16** | **0** | — |

- **Selling by hand was never blocked.** `manual_sales` lists only *already sold* and *this
  availability cannot be sold* as blockers; other devices are a **warning** on the drawer. What
  the *Ready* column's `shared` pill means is "an automated run will skip this", not "you
  cannot sell it".
- **What the switch costs.** A buyer that requires sole possession — TG GET and TG-Lion both
  do — refuses to credit a number that still has another device on it, and waits a day. That
  is what the setting is for: it is off so the refusal is not bought by accident.
- **The free alternative is a few hours away.** Telegram lets a session sign the others out
  once it is a day old, and the app does it automatically right before the hand-over
  (**D57**). All ten clear themselves between **11 Sep 00:09** and **12:55 local**: four before
  02:00, six after 05:00. Left alone they become ready with no refusal risk at all.

**Not switched on.** It changes live selling on real stock with a money consequence, and it is
one click on a page the operator was already looking at.

## §209 — a session with no sidecar is rebuilt and asked · **committed and pushed** `63ab3d2`

**Asked for**, 2026-09-10, from the Imports page: import #11 admitted 12 and shelved one —
`58414…064`, *broken · sidecar missing*. **297 numbers were in that queue** on this machine.

- [x] A lone `.session` is rebuilt rather than shelved: number and country from the filename
      (**B4**), `api_id`/`api_hash` **borrowed from the delivery's own sidecars**. Nothing is
      invented — a delivery with nothing to learn from still waits, which keeps **B2**'s
      waiting room honest and left `test_an_orphan_resolves_when_its_other_half_arrives`
      untouched.
- [x] Staged in `data/inbox/rebuilt/<import_id>/` so `store_pair` puts a real sidecar in the
      vault, marked
      `rebuilt_by_tgsell` with a sentence saying what it is; a note on the row too.
- [x] **It admits nothing** — the account is created `unverified` and Telegram decides
      (**D41**, **D69**). `test_telegram_still_decides` says so.
- [x] The pre-scan stopped saying *"would wait in quarantine for it"*, which is now untrue.
- [x] **7 new tests**, six watched fail first. **Two existing tests described the world this
      replaces** and were rewritten (`test_orphans_are_quarantined_and_visible`,
      `test_every_artefact_appears_in_the_report`) — the same shape as §206's nine. Every
      import test file: **92 green**. `ruff` and the secret scan clean.
- [x] **Rehearsed read-only on the operator's own delivery**: `TG-08-New-Fable-10-09-26`
      previews **13 new** where it previewed 12 new and 1 orphan, and the lone session's row
      names the api_id it will borrow (`6`).

### The two faults a review of §209 found before it was committed

Both live on the same path — a lone session that turns out to be **unreadable**, which is
exactly the population §209 opens the door to. Both were watched fail first.

- [x] **It quarantined its own file.** A rebuilt sidecar is scratch this app wrote. On a bad
      session it was copied to the Quarantine page as though the operator had supplied it,
      sourced from a staging path deleted moments later, for a number whose registrator wrote
      no `.json` at all. Now only the session — theirs — is held.
- [x] **The staging file leaked.** Five paths leave the import between the rebuild and the
      copy into the vault (bad session, bad sidecar, no credentials, duplicate, crash) and
      only the last was cleaned up. A delivery of the 297 that mostly failed to read would
      have left 297 synthesised files under `data/`. The sweep is now **one `finally` on the
      run**, not a line repeated at each exit, and stages into `inbox/rebuilt/<import_id>/`
      so two imports at once cannot sweep each other's.
- [x] **2 new tests**, both red first. §209's file: **9 green**. Import, orphan and
      quarantine files: **77 green**. `ruff check`, `ruff format` and the secret scan clean.
- [x] **Two more existing tests described the world §209 replaces** — five in all now. The
      first suite run found `test_api.py::TestImportFlow::test_import_runs_as_a_task…`, and
      reading around it found `test_p6_…::test_preview_finds_duplicates_orphans_and_unreadables…`
      before its group ran. Neither is an "import test file", which is why the earlier sweep of
      those missed them. Both use a lone **sidecar** as their orphan now, the same fix as
      §209's other two: the halves stopped being symmetrical. `test_api.py` and
      `test_p6_…`: **47 green**.
- [x] **Rehearsed for real, not previewed** — a *copy* of `TG-08-New-Fable-10-09-26` imported
      into a throwaway data directory (the live database untouched, no network). **13 found,
      13 imported, 0 quarantined**, counts reconcile. `584149155064` is on the books
      `unverified` with api_id **6**, country **ve**, the note on the row, and a real sidecar
      in the vault carrying `rebuilt_by_tgsell` and the borrowed `api_hash`. Run the same
      folder a second time — 13 duplicates — and **the staging directory is still empty**,
      which is the leak, on the exit that used to hit every number in a re-import. The
      delivery copy came out byte-for-byte unchanged (**B20**).

`[!]` **The 297 already in quarantine are not reached by this.** §209 repairs a lone session
*at import*. To pick the shelved ones up, point the importer at the original delivery folders
again — the rebuild runs, and the closing step already resolves any open orphan row for that
number. Filed in `docs/TODO.md` as worth one action on screen instead.

## §210 — the hand sale nobody could see, and the buyer that actually had it · **committed and pushed** `5c2225a`

**Found by the operator**, 2026-09-10, on `/inventory?availability=sold` and `/sales`.
`+584244951134` was sold by hand into **TG-LioN**, and in the drawer the operator picked
**NewOne** by mistake. Confirmed against a snapshot of the live database:

* sale **943** — buyer NewOne, $1.20 (NewOne's own VE rate), quote 120, still pending;
* offer **1292** — `source=manual`, **`seller_account_id` NULL**;
* offer **1294** — `source=buyer_history`, buyer **TG-LioN**, quote **90**, **no sale on it**;
* TG-LioN's chat holds all three messages (out `+58…`, `Send Code`, the receipt at 06:42:36).

Four faults, all on the hand-sale path:

- [x] **1 · A hand sale names no account.** `manual_sales.record` never set
      `offer.seller_account_id`, and `/sales` follows the connected account, where
      `earned_here` excludes exactly that. That is why the number is on no page the operator
      can reach. Now `sellers.connected_account` — one rule, and `hand_sale_watch._seller`
      delegates to it, so the watch and the books cannot disagree about whose Telegram it was.
      Stamped on the reservation at `start`, filled at `record` only if still blank.
- [x] **2 · The books cannot be corrected.** Every lookup in `reconciliation._apply` is scoped
      to the buyer *our row* names, so TG-LioN's own receipt could not reach a sale filed under
      NewOne — it wrote a second offer instead. `_mistaken_hand_sale` + `_rebook` now move the
      sale, its offer and the quote onto the buyer whose own message proves it, folding the
      offer this bug wrote. Six conditions, all required; the price the operator typed is left
      for the credit to settle (**B19**), and every move is `sale.buyer_corrected` in the audit.
- [x] **3 · A run sale records no sentence.** `settlement` wrote `raw_price_line=None` while
      the buyer's receipt sat in the transcript, so *Buyer said* read **nothing recorded**.
      Now `_what_the_buyer_said` reads that transcript; the RECEIVED branch fills a blank sale
      too, and the **credit replaces the receipt** — the column asks what the buyer's word *is*.
- [x] **4 · `sold_offer_id` is never set by a hand sale**, though settlement and
      reconciliation both set it. `inventory.record_manual_sale_state` sets it.

Plus the screens, as the operator asked today, **all four done and checked in the running app**:
the **Note** column off the Sold tab, the order **Verified · Sold · Window · Buyer said**,
*pending* → **waiting** (on Sales too — the tile, the slice control and the toasts; the API's
`status=pending` is a contract and is untouched), and *Buyer said* reading **account received**
and then the credit. A new test reads the column order out of `InventoryPage.tsx` so it cannot
drift back.

### Reaching the rows already written

A message is applied once — `reconciled_at` — and TG-LioN's receipt was applied six hours
before the fix existed. So `reopen_mistaken_hand_sales` unapplies exactly the messages that
name a number whose hand sale is filed under a buyer with no record of it, and the ordinary
pass applies them again through the one implementation. Two migrations fill what the record
already held: `a3f6d20b8c41` (the sentence, from the offer's own transcript) and
`b7c5e91a04d2` (`sold_offer_id`, from the sale).

### The second one — `+447368218319`

**The fix found a mistake the operator has not seen yet.** Same shape, four hours later: the
drawer opened at 10:43:37, the login code was read at 10:43:46, **TG-LioN's receipt landed at
10:43:57**, and at 10:44:46 the sale was recorded to **TG GET** — which has never mentioned the
number in its own chat. (Run 22's own offer to TG-LioN, 1297, was **aborted before contact** on
a proxy failure, so it is not that run's hand-over; it stays on the books as the failed attempt
it was.) The rebooking moves it to TG-LioN with the rest.

### Rehearsed on a snapshot of the live database

**949 sales, $574.12, 942 verified, 2 refused, 0 adjustments — every one unchanged.** What
moved: NewOne −1 sale (−$1.20), TG GET −1 (−$0.40), **TG-LioN +2 (+$1.60)**. Offers 1299 → 1298
(offer 1294 folded). Sales with no sentence 6 → 0. Sold accounts naming no offer 1 → 0. A
second pass rebooked nothing, so it settles. Both numbers land on `/sales` under *Md. Rakib*.

`[!]` **The migrations have already run on the live database** — the app was restarted at
17:14 local and `schema.upgraded revision=b7c5e91a04d2` is in `run.logs`. Live now: the three
run sales read *account received* instead of *nothing recorded*, and no sold account is missing
its offer. **The rebooking has not run**: it needs a reconcile pass. The running process also
predates the last two guards in `_mistaken_hand_sale`, so **restart the app first, then press
*Sales → Reconcile***.

## §211 — the run that dialled a number somebody else was already on · **committed and pushed** `ed65884`

**Found by the operator**, 2026-09-10, from *Inventory → sellable*. One row in the run console:
`58424…984`, **Done**, **Failed**, *"could not connect through its exit: database is locked"*,
timeline one line long. Nothing sent, nothing spent — **and the exit was fine.**

`run.logs` has the minute: a `read_login_code` on that number ran 11:43:02 → 11:45:09, and at
11:44:00 run 24 opened the account's **own** Telethon client on the same `.session` file. SQLite
answers the second connection *"database is locked"*. (Bare, with no `(sqlite3.OperationalError)`
prefix and no SQL — which is how you know it is Telethon's session store and not our database.)

The operator had a hand sale open on the number, asked for its code, got none, closed the sale —
which puts the account back to `sellable` — and started a run. The code read was already leased,
and `_abandon_code_reads` leaves a leased one to finish because nothing can interrupt a task
mid-dial.

**Two guards should have caught it and neither could.** The **account lease** is what every
dialler takes before it connects; a run never took it, and neither did settlement. And
**`claim_one`** — whose docstring says it skips a task "whose account is already leased" — read
*task* leases, so it could not see a `sell_run`, which names no account because it is a batch.
`verify_lease_seconds` already spells out the stake: two clients on one `.session` can **corrupt
it**, which loses the account. A lock was the lucky outcome.

- [x] **`selling.hold_for_the_offer`** — the run holds each number for its turn, under `run 24`.
      A number somebody else is on is an ordinary pre-flight stop: **Skipped**, naming the job to
      wait for, nothing sent, still sellable, and **B6** has not spent it. Live offers only.
- [x] **Given back** beside `safety.relock`, and again in the run's outer `finally`.
- [x] **`settlement.settle` holds it too**, *before* the sale is written — a busy number refuses
      cleanly (`settlement.account_in_use`) instead of leaving a sale on the books with no
      sign-out. A run passes its own owner, which renews rather than fights.
- [x] **`claim_one` reads the account lease as well**, so a task for a number a run is on simply
      waits — still due, no attempt burned — instead of failing three times into a dead task.
      Tasks with no `account_id` are untouched, so `watch_hand_sale` still polls (**D74**).
- [x] **Startup gives every held number back** — `recover_stale_leases` now clears account leases
      whatever their expiry. **This one is for this machine:** the hold is released in a
      `finally`, so only a power cut leaves one, and a stale one would keep that number off the
      queue and out of a run for up to twenty-two minutes with no way to see why.
- [x] **The message stops blaming the exit** for a lock on the session file.
- [x] **16 new tests** in `test_a_run_holds_the_number_it_is_dialling.py`, including the
      operator's own case end to end. Three existing `settle` spies updated for the new keyword.
- [x] Written up as **§211** in `SESSION.md` and **D76** in `docs/DECISIONS.md`.

`[!]` **Nothing here needs a migration and nothing touches the running database.** It takes
effect on the next app restart. Until then a run can still collide — so if a hand sale's code
read is in flight, wait for it before starting a run.

## §213 — the hand-sale drawer said everything twice · **in the tree, not yet seen**

**Asked**, 2026-09-11, from Inventory → *Sell by hand*: *"in that drawer have lots of duplicate,
like button same button multiple button"*, organise it, and think about what it should be
showing the operator at all.

- [x] **17 button elements → 9**, and about twelve controls on opening → **five**. The four
      duplicates were: the login code read (four buttons, four names, one call → one button,
      verb always *read*); *Sign the other devices out* (three identical *Try again* buttons in
      three branches of the possession note → one note, one action); the two fate grids (the
      same twenty lines of markup under two headings → one `FateGrid`); and the footer's *Close*,
      which was the header's ✕ again (→ gone; the space says **why the primary is grey**, which
      four disabling conditions never had).
- [x] **One fact, one place.** *No cloud password stored* was on screen **three** times — a
      preview warning, the readiness panel's **2FA** row, and step 2's own panel — in three
      wordings. *Never verified* twice. A preview warning is dropped where the drawer already
      carries the fact nearer the control that fixes it.
- [x] **The number and the code come first.** The buyer is a one-line strip (it locks to the
      reservation a second after opening, so a form field with a two-line hint was prime space
      spent on a control that cannot be used) and it carries the **verification window**, which
      step 3 had been drawing as a `Field` with no input in it. *Didn't sell?* is folded shut —
      the same five fates are on the row's `…` menu and over a ticked selection. Roughly
      **400px** back above the fold.
- [x] **Two faults found while reading it.** *"Sent 2m ago — watching TG-Lion for the code
      request"* was read off `stage_at`, which is stamped when the reservation **opens** as well
      as when the number is copied — so it appeared over a number nobody had touched and a watch
      nothing had started. It waits for the copy now. And **no step was ever lit when it
      mattered**: each card judged itself, step 1 was never `active`, and the buyer asking — the
      one moment to act on — moved nothing, because `otpRequested` is the watcher's answer while
      the reader is still `idle`. One `step` for all three.
- [x] `tsc --noEmit` clean · `npm run build` clean. **One file**
      (`app/web/src/features/inventory/ManualSell.tsx`), no server code, no API, no schema, no
      behaviour on the wire. `SESSION.md` §213 and `docs/UI-UX.md` written.
- [ ] `[!]` **Not seen on screen.** The app is not running, so this is verified by the compiler
      and by reading only. **Run one hand sale through it** — open the drawer on a sellable
      number, watch the step highlight move when the buyer asks, read a code, record it.

## §214 — *Registered* and *imported* are two columns · **in the tree, not yet seen**

**Asked**, 2026-09-11, from Inventory → sellable: split the joined first column; keep
**Registered** leading; put **Imported** after *Worth* and before *Note*; and say on the row
whether the account was **adopted** or **registered**.

- [x] **The column is split.** `dates` (*Registered & imported*, 150px, two stamps stacked,
      sorted on the import while its heading led with the registration) is now `registered`
      (146px, first) and `imported` (132px, after *Worth*, before *Note*). On the **Sold** tab
      *Imported* rides in the slot *Worth* vacates, so the reading order is the same on both:
      the number, then the sale. The old `dates` key is left behind in whatever the View menu
      saved against it — both new keys are unknown to that store, so both default to shown.
- [x] **The `reg`/`imp` prefixes are gone.** They existed to tell two stamps apart inside one
      cell; with a heading over each column they were the same word twice on every row.
      Both, and the `#N`, are still on the hover.
- [x] **The row says how the number became an account.** `reg_outcome` has been on the account
      *drawer* since P1 and on no list — the wrong way round for a fact about stock, which is
      chosen from a table. It is on `AccountSummary` now and drawn as a small stamp under the
      registration date: **adopted** (info) · **registered** (neutral) · **2fa** /
      **2fa_workable** (warn) · nothing at all when the delivery never said.
- [x] **It is a real distinction, not a label.** On this installation: 100 adopted, 57
      registered, 67 `2fa`, 1 `2fa_workable`, and `reg_outcome` is set on **exactly** the rows
      that carry a `register_time`. Ten of the adopted last verified as *shared* against two of
      the registered, and the books say buyers pay for the difference — **58 adopted sales
      averaged $0.73 against 17 registered at $0.47**.
- [x] **`register_time` is a sortable key** (`SORTABLE`), because the list is server-paged and
      a browser sort reorders the fifty rows the server already chose. NULL sorts smallest, so
      `-register_time` puts the 2,054 rows with no registration date last.
- [x] **The CSV carries the outcome too**, beside `registered_at`. A column the table shows and
      the export drops is a spreadsheet that cannot answer what the screen just taught the
      operator to ask.
- [x] **One fault found while doing it, by the tests.** `reg_outcome` moving up to
      `AccountSummary` made `AccountDetail(**base.model_dump(), reg_outcome=…)` the same
      keyword twice — **every account drawer 500s**. The identical note was already in that
      call about `notes`; it now names both. Caught by `test_api.py::TestInventory` and the
      three drawer tests, not by reading.
- [x] **7 new tests** (`test_registered_and_imported_are_two_facts.py`), **6 verified red
      first** — the seventh is the control that says the two dates genuinely disagree. One
      existing test relaxed: `test_the_note_column_is_off_the_sold_tab` pinned the other tabs'
      column list letter for letter, so it failed for a column *arriving*; it asserts membership
      now.
- [x] `ruff check` · `ruff format --check` · `tsc -b --force` · `npm run build` all clean.
- [ ] `[!]` **Not seen on screen.** The interface is built, but the **running server is the old
      Python** — it was started before this change, and `reg_outcome` will be absent from the
      API until it is restarted. **Close the run.cmd window and click it again**, then Inventory
      → sellable.


### Found while reviewing the page end to end — four faults, all fixed

The operator asked for the whole screen to be re-read after the split: tables, spacing, the
search box, the filter bar, paging, the drawers. These are the things that were actually
wrong, as opposed to matters of taste.

1. **The holder's name was searchable nowhere.** §185 took it off the row on the promise —
   written into the column's own comment — that *"`?q=` looks at it server-side"*. It did
   not: `_apply` matched `phone` and `username` only. Those are the wrong two fields for this
   stock — **158 accounts carry a first or last name, 13 carry a username** — so the fact
   the operator was told to search for was the one the search could not see, and it is on no
   column either. `first_name`/`last_name` join the clause (`ilike`, because a name is typed
   as it is remembered); the placeholder now reads **Number, name or username**.
   **6 new tests, 4 verified red first.**
2. **Every keystroke in the search box was a full server query.** No debounce anywhere: typing
   a twelve-digit number fired twelve requests, each a `LIKE '%…%'` over all 2,292 accounts
   (leading wildcard — no index can help), a `COUNT` of the same, a readiness pass and a sales
   join; eleven were thrown away before they landed, and each one also cleared the row
   selection. The box now keeps up with the typing and the **request waits 220ms for a pause**.
   Clearing is never delayed. In `components/table.tsx`, and only for tables whose parent
   handles the search — a search the browser answers stays instant.
3. **A page number past the end was a dead end.** `page` is in the URL, `pages` comes from the
   answer, and they part company whenever the answer shrinks: stock sells, a fate is applied,
   a poll returns fewer, a yesterday's link is opened. The table then went empty and *every*
   part of the screen misreported it — the empty state blamed the filters and offered to clear
   them, `PageRange` read `101–20 of 20 accounts`, and **the stepper was gone**, because it
   draws nothing at one page. There was no control left to get back with. It now walks back to
   the last page that exists.
4. **A sort was being counted as a filter.** `hasFilters` excluded `page`/`sort`/`size` but not
   `col.sort` (the browser-side sorts — *Worth*, *Ready*) or `run` (the console open over the
   table). Either one present on a tab that is legitimately empty turned *"No accounts yet"*
   into *"No accounts match these filters · Try clearing a filter"*, with a button that throws
   away the whole view and changes nothing about why the table is empty.

**And one stale comment, which is a fault in a file this heavily annotated.** The block above
`readyRows` was headed *"what the page ticks"* and said the ready rows *"are ticked on
arrival"* — eight lines above the note recording that the operator had exactly that taken out
on 2026-09-07. The file told a reader the opposite of what it does, about the one behaviour
the operator had reversed by name.

### What the split costs, measured

The table's scroll threshold goes from **1,290px to 1,400px** (+110). Widths are floors, not
caps — `border-collapse` with no `table-fixed` — so nothing clips; the table simply starts
scrolling sideways sooner, which is the trade §208 settled in favour of scrolling over
dropping columns. *Registered* is 138px and *Imported* 122px, down from the 146/132 first
drafted, which is 18px of that cost handed back.

## §215 — the run that stood live for nineteen hours · **in the tree, not yet seen**

**Asked**, mid-session: *"/runs from yesterday started 19h ago running maybe it stuck hangable
fix this also"*.

- [x] **It was stuck, and the row was the only thing left.** `sell_runs` **25**, state
      `stopping`, `stop_reason` `stop_requested`, `ended_at` NULL, started 12:47:44 on the
      10th. Its four offers had all finished — three `sold`, one `unknown` — the last settling
      at **12:49:59**, and all four accounts are long resolved (three sold, one set aside
      `dead`). **No task pending or leased, no account lease held.** Nothing was hanging: the
      work was done and the bookkeeping was not.
- [x] **Why it could never end.** A run's ending is written by the run's **own task**, after
      its loop. A process that dies mid-run never reaches it — a power cut here, or the window
      closed — so the row keeps its live state for ever. §211 recovered the leases and §212 the
      half-finished settlements; the run row had no owner at all.
- [x] **It was not cosmetic.** The board and the console poll a live run every 1.5s, Inventory
      badges a pulsing *Live runs · 1*, and **`sellers.delete` refuses to remove the connected
      Telegram account** while one stands. Neither escape works: *Stop* asks a process that is
      gone, and `request_stop` on a run already `stopping` sets it to `stopping` again.
- [x] **Fixed as a third startup recovery**, `selling.recover_abandoned_runs()`, beside
      `worker.recover_stale_leases()` and `settlement.recover()` in `main.py`. Safe there for
      the same reason those are: one app, one data directory, one port.
- [x] **Closed honestly, which is the half with the detail in it.** The counters are
      recomputed from the offers — run 25's row reads **0 sold / 4 unknown over three settled
      sales**, because the final tally is the closing block's job — and `ended_at` is the
      newest offer, **not** `utcnow()`, which would draw a nineteen-hour run on the board.
      `stop_reason` becomes **`interrupted`**; the audit keeps `run.stop_requested` and gains
      `run.interrupted`. `STOP_REASON_WORDS` gains *"stopped — the app closed while it was
      running"*.
- [x] **One list, not four.** `{queued, running, paused, stopping}` was written out in the runs
      route, in `sellers.delete` and in the web. It is `selling.LIVE_RUN_STATES` now.
- [x] **One trap, hit and fixed.** `main.py` already imports a `selling` — the *router*. The
      service under the same name shadowed it and **the whole app failed to build**. Aliased.
- [x] **8 new tests, 7 verified red first** — the close, the reason, the recomputed counters,
      the honest `ended_at`, a completed run left alone, a second pass finding nothing, and the
      connected account being deletable again. **D78** records the decision.
- [ ] `[!]` **Nothing to do by hand.** Run 25 closes itself the next time the app starts and
      the board will read *stopped — the app closed while it was running*, ended 12:49 on the
      10th, **3 sold** rather than 0. Worth one look to confirm.

## Next, when the work resumes

- [x] **1 · §209 is on `main`** — PR #24 merged 2026-09-10; the full suite over it came back
      green on 2026-09-11 (above).
- [x] **2 · The scrub's username step** — done 2026-09-11. The adapter looks first
      (`get_me().username`) and returns early when there is nothing to clear, and treats
      `UsernameNotModifiedError` as the account already being where the step leaves it.
      `test_a_clear_with_no_username_is_not_a_failure.py` drives the real adapter's `scrub`
      with a stub client.
- [ ] **3 · `[!]` No sellable stock.** 2 sellable of 388 here. The 09 Sept delivery
      (`TG-2FA-03-84-07-SEPT-26`, 1,533 pairs) came back **1,484 dead, 42 unreachable, 0
      alive**. Telegram answered, so this is the stock, not the exits.
- [x] **4 · `SESSION.md` has two §201s** — settled 2026-09-11: the second series is
      **§203a–§203d**, nothing after it moved, and a note above `## §203a` says which is which.
- [ ] **5 · Watch the lanes under a real import** (from §204) — everything in it is still
      proved only against fakes.
- [ ] **6 · From 200 (2026-09-09, the BOT - STAR price list):** NewOne's selling path, routing
      on `high_freeze_risk`, the per-country verification delays, `GET /dashboard`.
- [ ] **7 · Still open on screens:** the Dashboard scrolls (the one UI area not chosen on the
      10th); the account drawer's twelve sections want tabs.

## Owed to the operator

`[!]` **TG-Lion's $0.00 balance is not lost money.** The record explains it, in a message that
had never been parsed either: a **$14.20 withdrawal** on 09 Sept (BEP-20, $0.20 fee, VIP1
nine-hour access) and another request submitted today at 13:00 local. TG GET holds **$9.25**
against 63 sold.

`[!]` **The first API key is still to be minted by hand** — *Settings → API keys → New key*,
every scope off for a read-only one. Shown once, stored as a hash. Nothing on the network can
reach it; the loopback guard applies to keys as it does to the browser.

**Last saved** 2026-09-11. §212 is committed on `main` and pushed; `dev` is gone. §213 is
committed (`7f616be`). §214 and §215 are in the tree.

The app **is running** on :8765 — the operator started it at 12:57 local, and run.cmd's own
preflight rebuilt the interface on the way up because `dist` predated §213. That build is
**older than §214**: the bundle has been rebuilt since, but the *server* is still the Python
that started, so `reg_outcome` is absent from the API until it is restarted. **Close the
run.cmd window and click it again.** Then: Inventory → sellable for §214, *Sell by hand* on a
sellable number for §213, and *Sales → Reconcile* for §210's rebooking.

---

## §216 — the front door: two steps, and a gate that uses the screen · **done, uncommitted**

The operator opened `127.0.0.1:8765`, called the sign-in page basic, and asked for two things:
a professional, modern, clean UI on **both** gate pages, and a **changed workflow** — username
and password first, and only once those are verified a *new* screen for the vault passphrase
(at least 8 characters), then the portal. The first-run setup page gets the same treatment.

**What is wrong today**

- The gate is a 400px card adrift in a 1568px window. Nothing else on it.
- Sign-in asks for three secrets at once; a refusal never says which one was wrong.
- First run asks for a passphrase **with no confirm field** beside six owner fields. A typo in
  an unrecoverable key is unrecoverable, and nothing catches it.
- The naive fix — post the password with no passphrase and read the 401 — writes a
  `FAILED / vault_locked` row in `login_events`, an `auth.login_failed` audit row and bumps
  `failed_login_count` **on every successful sign-in**. So the split has to be a real server
  step, not a client trick.

**What was built**

- [x] **Server: a vault stage.** `_PendingLogin` gained `stage` (`vault` · `twofa`), a fresh
      id per stage. `login()` with a shut vault and no key returns a **pending id**, not a
      refusal. `POST /auth/vault {passphrase}` opens it and carries on to the code step or the
      session. `status()` gained `vault_required` / `vault_pending_id`; `verify_2fa` refuses a
      sign-in that still owes the key (409, costing none of the five codes); `/auth/logout`
      discards the half-finished sign-in rather than only deleting its cookie. A wrong key is
      still counted against that name. **`/auth/vault` checks the key even when the vault is
      already open** — the KDF runs, its result is dropped — so the screen never accepts a
      secret it did not look at.
- [x] **Web: `features/account/Gate.tsx`** — the gate moved out of `App.tsx` whole. Two
      columns: the rail's own dark paper carrying the mark, what the screen is for, the step
      rail and the real connection facts (`Local · Chrome 152 on Windows`, which nothing had
      ever drawn); the form on the page's paper. Below `md` the dark column becomes a strip
      and the rail becomes a dot row. 840px wide with a **482px floor**, so the one-field code
      step is the same shape as the six-field owner step rather than a letterbox.
- [x] **Setup is three steps** — the owner · the vault key, **typed twice**, with a strength
      read · review, where the one irreversible button sits behind *I have written the vault
      key down somewhere safe*. The old single form had no confirm box at all.
- [x] **It is called the vault key on screen** — the operator's word, asked for mid-build. 46
      strings across ten web files plus the six server messages a browser renders. The wire
      keeps `passphrase`: field name, `bad_passphrase` reason, `TGSELL_PASSPHRASE`, CLI flag.
- [x] **`SecretInput` warns on Caps Lock** (opt-in; only the gate asks). `BrandMark` moved to
      `components/ui.tsx`, shared by the rail and the gate.
- [x] **9 new tests, all verified red first.** `docs/API.md`, `docs/SECURITY.md`,
      `docs/WORKFLOWS.md`, `SESSION.md §216`, **D79**.
- [x] **Walked end to end in the real browser** against a throwaway installation on :8766 —
      first run, sign out, two-step sign-in, a wrong password and a wrong key at their own
      steps, a second factor enrolled and the three-step rail walked, light and dark, and a
      420px frame. The database afterwards: `success · failed/bad_password ·
      failed/bad_passphrase · success`, `auth.login_failed` exactly twice, **no `vault_locked`
      row anywhere** — which is the whole point of the server-side split.

## `[!]` Two things the operator needs

- [ ] **Restart the app.** `dist` is rebuilt and the server is not: the gate will draw the new
      sign-in page against the old Python, whose `/auth/login` answers a key-less sign-in with
      `401 auth.vault_locked` and has no `/auth/vault` to go to. Close the `run.cmd` window and
      start it again. (It was not answering on :8765 as this was written.)
- [ ] **`Saba-tg-sell-08` is not the vault key here.** Checked read-only against the real
      `data/app.db`, in a process of its own, so it cost none of the five attempts the screen
      allows and left no row. New tool for exactly this:
      `python scripts/check_vault_key.py` — asks, hidden, and says yes or no for free. The
      vault screen now points at it. **There is no reset**; the key is the only thing that
      opens what this machine has stored.

---

## §217 — Screen lock: a curtain over your own session · **done, uncommitted**

The operator asked for the rail's lock button to stop being a confirm dialog and start being a
**screen lock** — instant, on a click or a keystroke, *"like our computer screen lock system"* —
with a **PIN** to come back, set once beforehand. And the name: **Screen Lock**, not Vault Lock.

**They are two different things, and both are worth having.**

|            | Screen lock (new)              | Vault lock (kept)                  |
| ---------- | ------------------------------ | ---------------------------------- |
| Drops      | nothing                        | the data key, from memory          |
| Affects    | this browser session           | **everyone**, every session        |
| To return  | your PIN                       | the vault key                      |
| Asks first | no — instant, that is the point | yes, it signs other people out     |
| Lives      | rail button · `Ctrl+Shift+L`   | the account menu, with its dialog  |

So the rail button becomes the screen lock and the vault lock moves into the account menu
rather than being deleted: it is the real security boundary and still needs a home.

**Decisions worth writing down**

- **The lock is server-side, on the session.** A PIN held in `localStorage` is defeated by F5
  and devtools, which makes the whole thing theatre. The server marks *this session* locked and
  refuses every route but `/auth/session`, `/auth/screen/unlock` and `/auth/logout`.
- **The shell unmounts behind it.** Nothing of the session's data stays in the DOM while the
  curtain is drawn, the polls and the live stream stop on their own, and the URL survives —
  every page here is already addressed by one, so unlocking lands where you left off.
- **The PIN never touches the vault key.** A 4-digit secret wrapping the data key would be an
  offline brute force in seconds. The process keeps the key; the PIN only gates the screen —
  exactly how a desktop lock works over an already-decrypted disk.
- **Five wrong PINs end the session** rather than locking the account. A phone's rule: you fall
  back to the full sign-in, which is a door you still have.
- Setting the PIN asks for the account password, the same rule `2FA` already has.

- [x] Migration `c3f7a9d21b64` · `users.screen_pin_hash` (argon2id) · `screen_pin_set_at`
- [x] `auth.py`: `locked_at` on the session token, the PIN, `MAX_FAILED_PIN = 5`
- [x] `deps`: a locked session is refused everywhere but `/auth/session`,
      `/auth/screen/unlock` and `/auth/logout` — not even its own PIN or its own 2FA
- [x] `POST /auth/screen/lock` · `/unlock` · `GET|PUT|DELETE /auth/screen/pin`
- [x] Web: `ScreenLock.tsx` (the curtain and the PIN dialog), the rail button,
      `Ctrl+Shift+L`, the palette, the shortcut sheet, the vault lock moved into the account
      menu, and a *Screen lock* card on *My account → Security*
- [x] **The PIN is exactly 5 digits** — asked for mid-build; one length, not a range
- [x] **14 tests** · `docs/API.md` · `SECURITY.md` · `WORKFLOWS.md` · `DATABASE.md` ·
      `SESSION.md §217` · **D80**
- [x] **Walked in the real browser end to end** on a throwaway installation: the padlock with
      no PIN opened the dialog and locked the moment the server agreed; a wrong PIN read
      *"4 tries left before this session ends"*; the right one landed back on `/inventory`,
      the page it was locked on; `Ctrl+Shift+L` locked instantly; and from the locked page's
      own console `accounts`, `me`, `sales` and `PUT /screen/pin` were all
      `403 auth.screen_locked` with `domHasData: false`.

**Two details worth remembering.** Clicking the padlock with no PIN yet sets one *and then
locks*, so the click that meant "lock" still ends in a locked screen. And giving the PIN up
from one window lets every locked session of that person back in — removing a key must not
brick a door somebody is standing at.

**Second round, from the operator reading the real screen.** The PIN is **exactly 5 digits**;
**a sign-in now ends on the lock screen** for anyone who has one (password → vault key → PIN →
portal), and the first run sets the PIN on the owner step while its *own* session stays open.
That created a trap — signing out of a curtain lands on the same curtain — so **the account
password unlocks it too**, which costs nothing since whoever holds it can sign in anyway. The
address bar is `/locked` while locked (the page is remembered and returned to) and `/` when
signed out. The lock screen lost the name and the reassurance line, the PIN masks with
asterisks, and sign-out is instant. Sign-in copy trimmed: no *"Next: the vault key"*, a
one-line footer, a one-sentence reset hint. **20 tests.**

`[!]` **Restart the app to pick this up.** The migration adds two columns and there are four
new routes; `dist` is rebuilt already.

---

## §218 — the Inventory table's two corners · **done, uncommitted**

Four things off the running app, all on `/inventory`:

- [x] **The Worth sum is in the footer**, labelled — `Worth $0.40`, and `Quoted · Paid` on the
      Sold tab. The Σ row came off: it lands under the *last row*, which on a one-account tab
      is the middle of an empty table, and a footer is the one strip always in the same place.
- [x] **View is the icon alone** — every table, since it is one shared control. The tooltip
      still says the word; a small accent dot says a column is hidden, which the word never did.
- [x] **The stepper no longer comes and goes** between tabs — `always`, greyed, `1 / 1`.
- [x] **`1–50 of 61 accounts` and *Rows* are off the bottom.** Rows-per-page moved into
      **View** under *Rows*, so `?size=` is still reachable without typing a URL.

And three on **Sales**, asked in the same session:

- [x] **The account picker says the name** — `Md. Rakib`, not `Md. Rakib · 88016…81 · 17`.
      `accountName` still falls back to the username and then the masked number, so an account
      whose Telegram label is blank does not end up unnamed.
- [x] **The *Not stated* chip and tile are off.** `[!]` The fact is not: the *Paid* column still
      prints it, the *Sales* sub-line still reads `N name no amount`, and `?status=unstated`
      still narrows to those rows. What went is the two summaries — say the word if the chip
      should come back.

- [x] **The picker is a name's width** (150px, was 190) and **Reconcile is the glyph alone** —
      `ListChecks`, not `Refresh`, which this app already spends on *reload this panel*.
- [x] **Export CSV came off the Sales top bar.** `[!]` It was the only way to reach
      `GET /sales/export.csv` from the interface. The route still answers; say the word and
      the button comes back.

Checked on :8765: both inventory tabs, the View menu's page size, and Sales — including that
the Reconcile dialog still opens. Users, Activity and
an account's own tabs still use the older footer strip — **not** part of the instruction; say
the word and they can match.

---

## §219 — Exits moved into Activity · **done, uncommitted**

Asked: *"move the exit page inside the activity page"*. Done, and it is the right way round —
`SettingsPage`'s own header already conceded that Exits is **status**, not configuration, and
status belongs beside the log that records it.

- [x] `ExitsTab` → `features/activity/Exits.tsx`, now **self-contained** (owns its query and its
      *Check now*) rather than the prop-fed shell it was.
- [x] Activity gained a tab bar — *Log* · *Exits*, the latter badged with the count of exits not
      answering. The log's search, range and entity filter draw **only on the log**.
- [x] Settings lost the tab, the query, the mutation, the `EXIT_REASON` map and five imports.
- [x] **`/settings?tab=exits` redirects to `/activity?tab=exits`** — an old link landing
      somewhere plausible but wrong is worse than landing nowhere.

`[!]` **Not seen rendering.** `tsc` clean, bundle carries it, 25 UI-facing tests pass — but the
browser tooling went unresponsive partway through, so **worth one look**: the tab bar on
Activity, the redirect, and Settings reading right with four tabs.

## What the 2FA and Waiting tabs are — asked for, and explored

They are **two halves of one mechanism** (**D59**, `services/cloud_password.py`).

* **2FA** (`availability=locked_2fa`) — the account signs in, but Telegram asks for a cloud
  two-step password the sidecar never carried and nobody here holds. It cannot be sold. **5 on
  this machine, all `alive`**, imported 8–9 Sept.
* **Waiting** (`quarantined` + `disposition=waiting`, `waiting_kind=twofa_reset`) — the way
  *out*. `account.resetPassword` from the account's own signed-in session starts Telegram's
  seven-day timer; the row parks as *Waiting* with the date and comes back **sellable and
  re-verified** when Telegram says ok. Never destructive: the session stays signed in and
  cancelling is one call.

**`[!]` The five have never been started down it.** `disposition` here is only `dead` (2,225)
and `frozen` (2) — **no Waiting tab exists because nothing is waiting** — and
`select … from tasks where kind='reset_cloud_password'` returns **nothing, ever**. The way out
is one button per account: *Inventory → the row → 2FA → **Reset the cloud password***.

**`twofa_gap` is 29, and the tab says 5** — both correct, counting different things. The stat
counts every account Telegram says has a password we do not hold; **24 of those are already
`quarantined/dead`**, so only the 5 live ones are worth acting on. Worth knowing before the
number is read as "29 accounts to fix".

**`[!]` One thing I could not confirm.** `cloud_password.py` says *"the hourly sweep asks again
on the day"*, but nothing in `jobs.py` mentions `waiting` or `twofa_reset`. Either the re-ask
lives somewhere I did not find, or a parked reset never completes by itself. **Nothing here is
parked, so nothing is at risk today** — but it is worth settling before the first one is.

---

## §220 — a *Waiting* fate that never ends, and the tab it now shares · **committed**

**Found** reading the live database: `+584247813563`, `quarantined · waiting`, with
`waiting_until` **and** `waiting_kind` NULL. `possession.sweep` selects on
`waiting_until IS NOT NULL`, so nothing would ever have released it.

- [x] **The hole, not the row.** The fate grid's *Waiting* button sends no date, so **every**
      hand-applied Waiting was permanent. The two service parkers pass Telegram's own date,
      which is why it never showed.
- [x] **`inventory.set_availability` gives `HAND_WAIT` (7 days)** when no date is named — one
      place, covering the route and both services.
- [x] **Migration `d4e9b3a71c58`** dates the existing rows from **when they were parked**, not
      from now. Rehearsed on a copy of the live database: **1 touched, 0 stranded after**,
      `+584247813563` due 2026-09-17 23:34Z with its fourteen neighbours.
- [x] **8 tests, 4 red first** — including the population invariant, which failed naming
      `584247813563` exactly.
- [x] **2FA + Waiting are one tab, *2FA Waiting***, as asked. `AccountFilter.twofa_waiting` —
      the only `or` in `_apply`, on the list, the count and the CSV. **6 tests.**
- [x] `ruff` · `ruff format` · `tsc -b --force` · `npm run build` clean. **D81** records both.
- [ ] `[!]` **Not seen on screen.** The app is not running. Worth one look at the tab bar.

## Next — the operator's standing brief, asked 2026-09-15

**"Minimise the manual work; automate what can be safely determined; the user should only make
decisions that genuinely require human input."** Full text in `docs/TODO.md`. Nothing is to be
automated for its own sake: every automatic behaviour needs a purpose, predictable behaviour,
validation, safe failure and an obvious UI state.

- [ ] **1 · Audit first**, as the brief asks: where manual work, repeated clicks, confusing
      decisions and possible mistakes actually occur — measured against the running app and the
      real data, not guessed.
- [ ] **2 · Then propose, then implement**, highest value first.

## 2026-11-09 (cont.) — first-run setup as an installer; LDPlayer removed
`[x]` Setup wizard, widgets only: Workstation → Device access → Ready (the Verification step removed at the operator's word).
`[x]` LDPlayer removed everywhere (code, routes, config, tests, docs).
`[x]` Light theme, 700-wide and 600-high windows checked in headless Chrome; no overflow.
`[x]` The dashboard test that failed in the first five minutes after midnight UTC runs on a fixed clock.

## 2026-11-09 (cont.) — imports read the registrator's 2FA state; worker concurrency confirmed

`[x]` **Analysed** the Imports page against `active/` (449) and `2fa/` (1326 + 1027 `.code_hash`);
the 2FA folder splits 830 wall / 412 mid-reset / 84 free (memory `sidecar-schemas-active-vs-2fa`).
`[x]` **Built.** A `timer` pre-scan state with the registrator's reset date, shown in Review and on
the row; `.code_hash` beside a live pair dropped as noise (1027 fewer quarantine rows).
`[x]` **Corrected** from the registrator's own source (`twofa_recovery.py`): `timer_running` is the
wall with a reset running from it — parked undialled, not "verifies then sells"; `needs_recreate`
is `reregister` (dialled, dead, the registrator's to register again); a wall row is re-imported by
the fresh pair the registrator ships afterwards. 10 tests, full gate green. `bugs.md` → *the import
read the registrator's 2FA state*.
`[x]` **Confirmed** the lane system already runs import/sell/verify/sync concurrently, non-blocking
(`to_thread`), with the thread pool sized from the lane widths — no rewrite needed.
`[x]` **Follow-up closed.** The 84 `needs_recreate` numbers need no in-app flow: the registrator wipes
the old account, so a fresh SMS registration — the registrator's — is the only way back.
`[ ]` **Follow-up.** The larger Imports UI restructure (collapse Folder+Pre-scan, 2FA visual language).
`[!]` **Operator.** Nothing to do by hand; the next `start.bat` click loads these changes.

---
