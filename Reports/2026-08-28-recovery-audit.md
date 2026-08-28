# Recovery & Audit Report — TG Sell Automations

**Date:** 2026-08-28
**Machine:** `DESKTOP-1USL5GS` — `D:\projects\SB Pro\TG_Sell_Automations` (the office desktop)
**Branch at start:** `dev` @ `3de426f`, 14 commits behind `origin/dev`
**Branch at end:** `dev` @ `35c4b8f`, in sync with `origin/dev`
**Method:** evidence-based audit. Every claim below is backed by a command output, a database
row, or a log line quoted in place.

---

> ### ⚠️ Read this first — the answer below was half wrong
>
> This report concluded that the outage was purely provider-side and that **"no code change can
> fix it"**. The evidence was right; that inference was not, and it sent the reader to kookeey to
> renew a subscription that never needed renewing.
>
> The credential has **two** account-wide halves, and the code could only rewrite one. **Fixed in
> code — 9 of 9 exits now reachable.** See [the amendment](#amendment-2026-08-28--c1-was-half-wrong-and-is-now-fixed)
> and [`docs/kookeey/`](../docs/kookeey/README.md). The rest of the report stands as written, so
> the reasoning — and its mistake — stays legible.

## 1. Executive summary

### The one-line answer

**The application is not broken. Your proxy provider is.** All eight kookeey exits now reject
the exact credentials that worked sixteen hours earlier. Nothing in the code, the database, the
configuration, or the environment changed to cause it — and the fix is at kookeey.net, not in
this repository.

*(Amended: the second sentence is right, the third is not. See the box above.)*

### There is no VPS

You asked repeatedly about the VPS. **This project has no VPS and never has.** There is no
`Dockerfile`, no `docker-compose.yml`, no systemd unit, no nginx config, no PM2 ecosystem file,
no SSH deploy, and no Terraform anywhere in the tree. `docs/ROADMAP.md:336` states the design
decision explicitly:

> | Docker Compose, Kubernetes, a deploy pipeline | It runs on one Windows desktop. `run.cmd` is the deployment |

The app binds `127.0.0.1:8765` and refuses to bind anywhere else unless `allow_remote` is set
(`config.py:35`). The vault key is sealed to this machine through the Windows DPAPI keyring
(`infra/secrets.py`). **So "the VPS is down" cannot be the explanation — there is nothing
deployed to be down.** The only remote parties are GitHub (source only), Telegram, and the
kookeey proxy provider. It is the third one that failed.

### Overall health

| Area | State |
|---|---|
| Test suite | **477 passed, 5 skipped, 0 failed** (5m 38s) |
| Lint (`ruff check app/ tests/`) | Pass |
| Format (`ruff format --check app/ tests/`) | **Was failing — fixed in `35c4b8f`** |
| App startup | Starts clean, `/api/v1/health` → `status: ok` |
| Database | Healthy; migrated to head `b5e2a1c8f3d7`; `doctor` → "no problems found" |
| Your data | **Intact. Nothing lost.** See §6 |
| Selling capability | **Blocked** — no account can reach Telegram |

The engineering is in good shape. The blocker is commercial and external.

### Fix status

Everything below was found by this audit. The code defects are now fixed; the two that live
outside this repository are not, and cannot be from here.

| # | Finding | Status |
|---|---|---|
| **C1** | kookeey exits reject their credentials | **FIXED — 9/9 exits reachable.** See the amendment below; my "no code change can fix it" was wrong |
| **C2** | Master password in pushed git history | **OPEN — needs rotation at the provider**, then optionally a history purge |
| **C3a** | Locked-vault proxy check left a stale `health="ok"` | **FIXED** — now records `unknown` |
| **C3b** | Readiness reported "Signs in: verified" on a failed dial | **FIXED** — reads `verify_result` |
| **C3c** | `breaker_open` counted only `dead`, so it never tripped | **FIXED** — unproven exits now warn |
| **C4** | Vault-dependent jobs scheduled only at startup, clock advanced anyway | **FIXED** — re-armed on unlock |
| **M1** | `segno` missing from the virtualenv | **FIXED** — installed, and G1 stops it recurring |
| **M2** | UI build 14 commits stale | **FIXED** — rebuilt, and G2 stops it recurring |
| **M3** | CI Format gate red on `dev` | **FIXED** — `35c4b8f` |
| **M4** | Local Python 3.14.3 vs CI 3.12 | **FIXED** — CI now runs a 3.12/3.14 matrix; docs state reality |
| **M5** | Telethon SSL log line | Not a defect; documented so it stops causing alarm |
| **M6** | Docs describe another machine | **FIXED** — SESSION.md state block re-read from this machine |
| **G1** | No dependency drift check | **FIXED** — `preflight deps`, wired into `run.cmd` |
| **G2** | No UI staleness check | **FIXED** — `preflight ui`, wired into `run.cmd` |
| **G3** | `verify_result` recorded and never surfaced | **FIXED** — same change as C3b |
| **G4** | Backups configured but never written | **FIXED** — was C4; backups now run after unlock |
| **G5** | No secret scanning | **FIXED** — `scripts/scan_secrets.py`, a CI gate, and a pre-commit hook. Verified against `3de426f` |
| **G6** | No health monitoring | **FIXED** — `unproven_exits` and `verification_stale` notices, both critical when total |
| **G7** | CI does not test the local runtime | **FIXED** — see M4 |
| **G8** | `ruff format` scope mismatch local vs CI | **FIXED** — Markdown excluded, so both scopes agree |

Verified after the fixes: **488 passed, 5 skipped, 0 failed** (was 477 — the 11 new tests are in
`tests/test_locked_vault_gaps.py`), `ruff check` and `ruff format --check` both clean, app starts
and serves. Eight of the eleven new tests were confirmed to **fail against the pre-fix code**;
the other three are deliberate regression guards that must pass in both states.

### Amendment, 2026-08-28 — C1 was half wrong, and is now fixed

A follow-up investigation of the kookeey account overturned this report's central conclusion.
The evidence in **C1** was sound; the inference drawn from it was not.

**What C1 got right.** The change was provider-side. Our stored credential never drifted — the
8/8 fingerprint match holds — and the exit was up throughout.

**What C1 got wrong.** It concluded *"no code change can fix it"* and sent you to kookeey to
renew or rotate. That was wrong, and it was wrong because the investigation stopped at the
password. kookeey composes the credential from **two** account-wide values:

```text
username = <developer id>-<security name>
password = <security pass>-<iso code>-<session>[-<rotate time>]
```

The account's **security name** had changed. The sidecars still carried the old one, and
`resolve_password` could only ever rewrite the password half — so no value of
`TGSELL_KOOKEEY_MASTER_PASSWORD` could have fixed it. Proved by dialling a password generated
that minute by kookeey's own Proxy Generator: it **still failed** under the sidecar's username,
and the sidecar's own country and session **succeeded** under the current one.

**The fix was code plus configuration:** a new `resolve_username()` and
`TGSELL_KOOKEEY_SECURITY_NAME`. Result: **9 of 9 real sidecars now reach Telegram** through their
own country exit, 335–522 ms. Nothing was renewed, rotated or purchased at kookeey.

The methodological lesson is worth keeping: "the credentials are byte-identical and the provider
rejects them" is consistent with *both* a provider-side revocation *and* a stale credential the
code cannot express. This report asserted the first without ruling out the second.

Full detail in [`docs/kookeey/`](../docs/kookeey/README.md); **C2 (the leaked secret) remains
open and still needs rotation.**

---

## 2. Critical problems

### C1 — All eight proxy exits reject their credentials · **THE ROOT CAUSE**

| | |
|---|---|
| **Issue** | Every account's SOCKS5 exit returns `auth_failed`, so no account can reach Telegram |
| **Path** | `gate.kookeey.info:1000` — external provider, not a file in this repo |
| **Error** | `ConnectionErrorExtra: Username and password authentication failure` (run.logs); `Socket error: SOCKS5 authentication failed` (direct probe) |
| **Impact** | **Total.** No verification, no sale, no OTP read, no inventory refresh |
| **Severity** | Critical |

**Evidence 1 — the exit is up; only authentication fails.**

```
DNS ok -> ['165.154.125.202']
TCP connect ok in 90 ms
```

DNS resolves and the port accepts TCP. This is not a network outage, a firewall, or a dead host.
I then ran the application's own `probe()` against all eight exits with the real credentials,
resolved exactly as the app resolves them at dial time:

```
23859…118  socks5://gate.kookeey.info:1000  user=8851…  template=True  resolved=True  pwlen=24
     -> auth_failed: the exit rejected the credentials: Socket error: SOCKS5 authentication failed
     … identical for all 8 …
=== SUMMARY ===
  auth_failed: 8
```

`template=True resolved=True pwlen=24` confirms the `KOOKEEY_AUTHPWD-…` template *is* being
resolved correctly (12-char master + 12-char suffix). The code is doing its job; the exit says no.

**Evidence 2 — the credentials are unchanged since they last worked.**

This is the decisive test. Each proxy row stores a `credential_fingerprint` —
`sha256(username \0 password)`, `domain/sidecar.py:54`. I recomputed that fingerprint from the
sidecar on disk plus the master password currently in `.env`, and compared it with the value
stored when the accounts were imported:

```
23859...118  proxy#1  stored=25f5c52c63f8  recomputed=25f5c52c63f8  MATCH=True
33781...112  proxy#2  stored=cf2c05415c60  recomputed=cf2c05415c60  MATCH=True
…
  matching: 8   differing: 0
```

Eight of eight match. **The password being sent today is byte-identical to the one that
authenticated successfully on 2026-08-27.** No configuration drifted, and no local edit is
responsible.

**Evidence 3 — they demonstrably worked, then stopped.** From `audit_events`, the authoritative
trail:

```
2026-08-27T14:00:12Z  account.verify_unreachable   23859…   (proxy failing)
2026-08-27T14:49:02Z  account.verify_unreachable   33781…   (proxy failing)
--- master password set in .env, accounts re-imported ---
2026-08-27T15:14:31Z  account.verified.dead        23859…   {"liveness": "dead"}
2026-08-27T15:14:39Z  account.verified.alive       34643…   {"liveness": "alive", "availability": "sellable"}
2026-08-27T15:14:48Z  account.verified.alive       34655…   {"liveness": "alive", "availability": "sellable"}
2026-08-27T15:14:52Z  account.verified.alive       49152…   {"liveness": "alive", "availability": "sellable"}
2026-08-27T15:17:30Z  account.verified.alive       96393…   {"liveness": "alive", "availability": "sellable"}
2026-08-27T15:17:37Z  account.verified.alive       96395…   {"liveness": "alive", "availability": "sellable"}
--- you left the office ---
2026-08-28T07:17:50Z  account.verify_unreachable   96395…   (proxy failing again)
2026-08-28T07:18:31Z  account.verify_unreachable   34643…   (proxy failing again)
```

Between **15:17 on 2026-08-27** and **07:17 on 2026-08-28** the exits stopped accepting a
credential they had just accepted. Those middle verifications reached Telegram, read each
account's identity, and correctly distinguished `alive` from `dead` — they could only have done
that *through a working proxy*.

**Root cause.** The change is provider-side. That is proven conclusively by the three facts
above. I **cannot** prove from outside *which* provider-side reason it is, and I will not guess.
The three realistic candidates, in order of likelihood:

1. **The kookeey subscription or per-proxy allocations lapsed.** The passwords carry allocation
   suffixes (`-CV-40343079`, `-CC-…`) that look like per-order identifiers with a term.
   `SESSION.md:1759` has carried this as the standing P0 for several sessions:
   *"Renew the kookeey subscription — everything else is blocked on it."*
2. **The master password was rotated at the provider.** `docs/TODO.md` opens with exactly that
   instruction, marked `[!] blocked on the operator` — see **C2**. If anyone rotated it at
   kookeey while you were away without updating `.env`, this is the precise symptom.
3. **An IP allow-list.** kookeey can bind a plan to an authorised source IP. If the office WAN
   address changed over the two days (router reboot, ISP lease renewal), the exit rejects you.

**Recommended fix.** Sign in to kookeey.net and check, in this order: plan status and expiry
date → whether the allocation IDs embedded in the passwords still exist → whether an IP
allow-list is set and whether your current WAN IP is on it. Then put the correct master password
in `.env` and restart.

**Disambiguating test:** if you can obtain one *fresh* proxy on the same account, probe it. If
the new one works and the old ones do not, the allocations expired. If nothing works, it is the
plan status or the IP allow-list.

Once fixed, recovery is a single action in the UI: **Inventory → select all → Verify.** Since
`1a6dac4` the template resolves at dial time, so no re-import and no `proxy-refresh` is needed.

---

### C2 — The kookeey master password is in pushed git history · **SECURITY**

| | |
|---|---|
| **Issue** | The live proxy master password was committed in clear text and pushed |
| **Path** | `.env`, committed in `3de426f "workable logics"` (2026-08-27 21:29) |
| **Impact** | Anyone with repository access can use it directly against kookeey.net |
| **Severity** | Critical |

`3de426f` is an **ancestor of both `main` and `dev`**, so the value is reachable by hash on both
branches, and it also sits in the GitHub Actions log of every push made before `e4609a4`.
Commit `e4609a4` ran `git rm --cached .env` — **that untracks the file; it does not remove the
value from history.**

This is already the #1 item in `docs/TODO.md`, still open. It is worth naming the uncomfortable
possibility that **C2 and C1 are the same event**: if the leak was noticed — by you, a
collaborator, or kookeey's own abuse detection — a forced rotation would produce exactly the
failure described in C1.

**Recommended fix.** Rotate at kookeey (the only act that makes the leaked string worthless),
update `.env` by hand on each machine, then optionally purge history with `git filter-repo` and
force-push. Rotation first; the purge is hygiene *after* it, never instead of it.

> Also recorded in `docs/TODO.md`: the vault passphrase appears in clear text in `SESSION.md`,
> pushed in `f3e3c49`. The blast radius is smaller — the repository is private (returns 404
> unauthenticated) and no `.session`, `.db`, `vault/` or `.enc` file has ever been committed on
> any branch — but it should still be rotated.

---

### C3 — The app reports accounts as "ready to sell" when they cannot connect at all

| | |
|---|---|
| **Issue** | Readiness shows all six checks green — including *"Exit: reachable"* and *"Signs in: verified"* — for accounts whose every dial fails |
| **Path** | `app/server/services/readiness.py:117-121` and `app/server/services/proxies.py:230-240` |
| **Impact** | The operator is told stock is sellable when none of it can reach Telegram |
| **Severity** | High — a **silent** failure, the exact class the architecture exists to prevent (**R5**) |

**Evidence.** Computed live against your database, right now:

```
34643…816  liveness=alive  avail=sellable  verify_result=unreachable
      [OK ] API credentials    present
      [OK ] Exit               gate.kookeey.info:1000 reachable      <-- FALSE
      [OK ] Signs in           verified                              <-- STALE
      [OK ] 2FA                none set
      [OK ] Country            ES
      [OK ] A buyer wants it   TG-LioN | API pays 100c
```

Three accounts (ES, ES, DE — 100c, 100c, 130c) currently present as fully ready to sell. **Not
one of them can open a connection.** Two independent defects combine to produce this.

**C3a — proxy health goes stale and is never corrected.**
`check_one()` needs an unlocked vault to test credentials. When the vault is locked it falls back
to a bare TCP check, returns `tcp_only`, and deliberately leaves `health` untouched
(`proxies.py:230` — *"Nothing was proved either way. Leave the last real verdict standing."*).
Sound in isolation. But the scheduled `check_proxies` job is enqueued **at startup**
(`jobs.py:74`, hourly), and at startup the vault is **always** locked — the operator has not
signed in yet. In a short session the job therefore runs exactly once, in the one state where it
can prove nothing, and a stale `health="ok"` stands. Your database today:

```
id 1..8  gate.kookeey.info:1000  health='ok'  last_code='tcp_only'  fail_count=0  success_count=1
```

`health="ok"` and `last_code="tcp_only"` **contradict each other**, and readiness reads the first
field while ignoring the second.

**C3b — readiness never looks at `verify_result`.**
Check 3 tests `account.liveness is ALIVE` (`readiness.py:135`). The "never demote an unreachable
account" rule (`verification.py:207-227`) is *correct* — a proxy outage must not turn the whole
stock dead in one sweep — but it leaves `liveness='alive'` standing while writing
`verify_result='unreachable'`, and **nothing in the six checks ever reads that field.** The
failure is recorded, then not shown.

**Consequence:** `breaker_open()` (`proxies.py:290`) trips only when *every* proxy is `dead`. All
eight are `ok`, so **the circuit breaker will not open** — the one guard designed to catch a total
proxy outage is disarmed by the stale field.

**Recommended fix** (deliberately not applied — see §9):

1. In `check_one`, when the result is `tcp_only`, set `health = "unknown"` rather than leaving a
   stale verdict — or add a `health_proved_at` timestamp that readiness can age out.
2. Add a seventh readiness check, or fold it into check 3: if `verify_result == "unreachable"`,
   the account is not ready, and the detail should read *"last dial failed — check the exit"*.
3. Make `breaker_open` count `unknown`/stale-checked exits, not only `dead` ones.
4. Run `check_proxies` on vault-unlock as well as on the hourly tick, so an authenticated verdict
   is actually reachable during a normal session.

---

### C4 — Every job that needs an unlocked vault is scheduled at the one moment it is guaranteed locked

| | |
|---|---|
| **Issue** | Vault-dependent jobs run at startup, skip because the vault is locked, and their clock advances anyway — so they may never do their work |
| **Path** | `app/server/jobs.py:131`, `app/server/services/backup.py:73`, `app/server/services/proxies.py:221` |
| **Impact** | **Backups are effectively never written**, and proxy health is never authentically tested |
| **Severity** | High — this is the shared root cause behind C3a and G4 |

Found while verifying the fresh start, and it explains two symptoms that looked unrelated.

`jobs.py:131` documents the scheduling contract: *"Idempotent within a period: the timestamp
moves on **enqueue**"* — not on success. A job that runs and accomplishes nothing still advances
its own clock.

Now combine that with startup ordering. The worker schedules every due job the moment the
process starts, and **at startup the vault is always locked** — the operator has not signed in
yet. Two jobs need an unlocked vault to do anything at all:

- **`backup`** (daily). `backup.py:73` refuses to write a plaintext backup when locked — *"Never
  downgrade to plaintext to keep a schedule. Say so instead."* **That reasoning is correct.** It
  logs `backup.skipped_locked` and returns `{"skipped": True}`. The worker records `task.done`,
  the clock advances, and the job is not due again for 24 hours.
- **`check_proxies`** (hourly). Falls back to `tcp_only` and leaves `health` stale — C3a.

**Evidence, reproduced live on the clean database during this session:**

```
{"task_id": 9, "kind": "backup", "event": "task.done", ...}     <- reported success
$ ls data/backups/
total 4                                                          <- wrote nothing
```

`data/backups/` has been empty this whole time, while the data directory archived on 2026-08-25
contains four dated backups — those were written back when the schedule happened to line up with
an unlocked vault. **This is why G4 exists**, and it is not a configuration oversight: it is this
bug.

**Recommended fix.** Do not advance a job's clock when its handler reports `skipped`; re-queue it
instead. Then run the vault-dependent jobs on the **unlock** event as well as on the tick, so
there is a moment when they can actually succeed. Both changes are small and they close C3a, C4
and G4 together.

---

## 3. Medium and low priority problems

### M1 — A new dependency was missing from the virtualenv *(fixed)*

`segno==1.6.6` was added to `requirements.txt` in `78f0509` (the TOTP two-factor feature) and was
not installed here. It is imported lazily inside `services/twofa.py:103`, so startup survived —
**2FA enrolment would have raised `ImportError` the moment you tried to use it.** Installed during
this audit. `cryptg==0.6.0` was newly pinned in the same commit and was already present.

This is a **recurring** class of failure, not a one-off. `docs/TODO.md` records the same thing on
2026-08-27: *"`python-socks` was not installed here … the virtualenv was never updated after the
pull"*, and again for `cryptg` and `python-multipart`. Nothing in `run.cmd` checks the manifest —
it only tests whether `telethon` imports, which cannot notice a *new* pin.

### M2 — The built UI was 14 commits stale, and `run.cmd` would never have rebuilt it *(fixed)*

`app/web/dist/index.html` was built **2026-08-27 20:34**; 18 source files had changed since. The
served interface predated the entire UI overhaul — the new sidebar, the Sell page removal, the
conversation drawer, the 2FA screens, per-account buyer books. **This alone would make the app
look broken when you opened it**, because the screens would not match anything the documentation
describes.

`run.cmd:20` only builds when `dist\index.html` is **absent**:

```bat
if not exist "app\web\dist\index.html" (
```

An existing-but-stale build is never detected and never rebuilt. This is the same defect
`docs/TODO.md` records on 2026-08-27 (*"The built UI was a day older than the source it serves"*)
— it recurred within a day because only the symptom was fixed, not the cause. Rebuilt during this
audit; the served page now references the fresh `index-BiiK3u5U.js`.

### M3 — CI's Format gate was red on `dev` *(fixed in `35c4b8f`)*

`ruff format --check app/ tests/` is a CI gate. `app/server/services/price_sync.py` had a list
comprehension split across three lines that ruff joins at `line-length = 100`. Introduced by
`2658638`. The Lint and Test gates were green throughout, which is why it read as passing. Fixed;
both gates now pass locally on the same ruff (0.16.4) that CI installs.

### M4 — The local runtime is two minor versions ahead of the project's target

```
.venv/Scripts/python.exe -V   ->  Python 3.14.3
.github/workflows/ci.yml      ->  python-version: "3.12"
docs/TECHNOLOGY.md:66         ->  Python 3.12 … "3.13 once every pinned dependency ships wheels"
```

This machine runs **3.14.3**; CI validates **3.12**; the documentation gates even a move to 3.13
on wheel availability. The suite passes on 3.14, so nothing is broken today — but every pin in
`requirements.txt` was chosen and verified against 3.12, and no gate anywhere tests 3.14. It is
unvalidated territory, and it is undocumented. (It is also the likely reason for M5.)

### M5 — A harmless log line that reads like an error

```
Failed to load SSL library: <class 'OSError'> (no library called "ssl" found)
```

This is Telethon's optional AES acceleration probe — `telethon/crypto/libssl.py:79`, logged at
**`info`** level, inside a `try/except OSError` with an upstream issue reference. The very next
line of your log reads `cryptg detected, it will be used for encryption`, which is the faster path
anyway. **Nothing is wrong.** Worth knowing so it does not send you chasing ghosts.

### M6 — Documentation describes a different machine

`SESSION.md`'s "Where this stands · 2026-08-28" block and much of `docs/TODO.md` were written on
the **laptop** (`D:\Projects\TG_Sell_Automation`, 0 accounts). The `docs/TODO.md` machine table
lists this tree as holding *31 accounts* — it holds **8**. Both files warn about this in bold,
which is good practice, but a reader who skims will act on the wrong numbers. The current true
state of this machine is in §6.

---

## 4. Recent changes that caused problems

**None of the 14 commits you pulled caused the outage.** The failure is external (C1). What the
recent work *did* introduce is three pieces of drift, all of the "the environment did not follow
the code" kind:

| Commit | Date | What it changed | Consequence here |
|---|---|---|---|
| `78f0509` | 08-27 05:27 | Added `segno` + `cryptg` pins for TOTP 2FA | **M1** — `segno` never installed in this venv; 2FA enrolment would crash |
| `2658638` | 08-28 13:08 | Per-account buyer books, realtime channel sync | **M3** — left `price_sync.py` unformatted; CI Format gate red |
| `483a499`, `681fa8a`, `f623c0a`, `2658638` | 08-28 | Large UI rework | **M2** — `dist/` never rebuilt, so the old UI was served against the new API |
| `3de426f` | 08-27 21:29 | Committed `.env` | **C2** — leaked the live proxy master password |
| `e4609a4` | 08-27 23:46 | `git rm --cached .env run.logs` | Correct fix, but **a pull deletes `.env` from disk** — see §5 |

Two commits deserve credit rather than blame — both are *fixes* that arrived in this pull and
that you now benefit from:

- **`1a6dac4`** resolves the `KOOKEEY_AUTHPWD-…` template at **dial** time, not only at import
  (`verification.py:96-103`). This is why, once kookeey is fixed, a plain re-verify is enough and
  no re-import is required.
- **`4207d00`** bounds the dial with a timeout so one hung exit cannot stall an entire import —
  directly relevant while the exits are misbehaving.

---

## 5. Git synchronisation — what I did and why

**State on arrival:** `dev` @ `3de426f`, **14 behind** `origin/dev`; `main` @ `d13e76f`, 10 behind
`origin/main`. Two modified files: `.gitignore` and `run.logs`. `HEAD` was a strict ancestor of
`origin/dev`, so a fast-forward was safe and no local commit could be lost.

**The hazard found before pulling.** `.env` was **tracked** at your `3de426f` and removed upstream
in `e4609a4`. A plain `git pull` therefore **deletes `.env` from the working tree** — taking your
kookeey master password with it. Your local `.gitignore` edit was an independent, and correct,
attempt at the same fix upstream had already made more thoroughly.

**What I did:**

1. Backed up `.env`, `run.logs`, `.gitignore` and a snapshot of `data/app.db` outside the repo.
2. `git stash push -- .gitignore run.logs` — preserved, not discarded. Still available as
   `stash@{0}` if you want to inspect it; the upstream `.gitignore` supersedes it (it restores the
   full secrets block *and* adds `*.logs`).
3. `git pull --ff-only origin dev` → fast-forward to `7d83795`.
4. Restored `.env` and `run.logs` from the backup. Both are now correctly ignored
   (`.gitignore:34` and `:65`).

**Result:** clean tree, in sync, nothing lost. The pull also deleted `SellPage.tsx` (intended —
`483a499` folded selling into Inventory) and moved the "Deep Account Management" prompt into
`Reports/`.

---

## 6. Your data — intact, and where it is

**Nothing was lost.** The apparent discrepancy (docs say 31 accounts, database holds 8) is a
deliberate fresh start you made on 2026-08-27, not damage.

**Current database** — `data/app.db`, schema now at head `b5e2a1c8f3d7`:

| | |
|---|---|
| Accounts | **8** — 5 `alive/sellable`, 3 `dead/quarantined` |
| Imported from | `D:\projects\SB Pro\AC` on 2026-08-27 15:14 (10 pairs found, 8 imported, 2 quarantined) |
| Proxies | 8 rows, one per account, all `gate.kookeey.info:1000` with distinct credentials |
| Seller account | 1 connected and authorised (`Mdrakib5561`), healthy |
| Buyers | 4 seeded; prices actively syncing (184 prices ingested on the last run) |
| Sales / offers | 0 |

**Your previous 31-account stock is safe**, archived at
`D:\projects\SB Pro\TGSell_data_backup_20260827_194628\app.db` (868 KB, 2026-08-27 19:45):

```
accounts 31   (21 dead/quarantined, 9 alive/sellable, 1 sold)
proxies 1 · sales 1 · offers 1 · buyer_country_prices 390 · transcripts 1
schema 5f1a2c9d6e40
```

That folder also holds four earlier dated backups from 2026-08-25. The source account folders were
not deleted either — they were moved into `D:\projects\SB Pro\All Accounts Files\`
(`AC`: 9 pairs; `TG AC - Session & Json`: 31 pairs). This is why the import path recorded in the
database, `D:\projects\SB Pro\AC`, no longer exists.

**Sensitive material** (identified by purpose, never printed): `.env` holds the kookeey master
password; `data/vault/accounts/<phone>/` holds each account's `.session`, its `.json` sidecar and a
`credential.enc`; `data/vault/sellers/` holds your own account's session. API hashes, proxy
passwords and 2FA passwords are AES-256-GCM sealed in the database under a DEK wrapped by your
passphrase and a DPAPI machine pepper. None of it is in git — verified: no `.session`, `.db`,
`vault/` or `.enc` file has ever been added on any branch.

**Runtime state worth knowing about:** `data/app.db.preimport-bak` plus an orphaned **2.4 MB
`-wal`** file from 2026-08-27 20:39 (a stale sidecar of the backup copy; harmless but untidy);
`data/logs/app.jsonl` (63 KB); `data/quarantine/` holds the 2 quarantined items (`orphan_session`,
`orphan_sidecar`); `data/backups/` is **empty** — see G4.

---

## 7. Codebase gaps

| # | Gap | Why it matters |
|---|---|---|
| **G1** | **No environment drift check.** Nothing verifies the venv matches `requirements.txt`. `run.cmd` tests only that `telethon` imports, which cannot detect a *new* pin | Caused M1 here, and `python-socks`/`cryptg`/`python-multipart` on 2026-08-27. It will recur on every pull that adds a dependency |
| **G2** | **No UI staleness check.** `run.cmd` tests only for the *existence* of `dist/index.html` | Caused M2 here and on 2026-08-27. Serves an old UI against a new API, silently |
| **G3** | **A recorded failure that is never surfaced.** `verify_result` is written, and read by nothing in readiness | The engine behind C3. A failure you cannot see is worse than one you cannot fix |
| **G4** | **Backups are configured but empty.** `data/backups/` holds no files, while the archived data dir holds four. **Root cause found — see C4**, this is a bug, not an oversight | No automatic recovery point. The only reason your 31 accounts survived is that you copied the folder by hand |
| **G5** | **No secret scanning.** Nothing structurally prevented `.env` being committed; `docs/TODO.md` lists a pre-commit hook as an open item | C2 happened because nothing checked. It can happen again tomorrow |
| **G6** | **No health monitoring or alerting.** A total proxy outage produces log lines and a green dashboard | You discovered a 16-hour-old total outage by opening VS Code |
| **G7** | **CI does not test the runtime this machine uses.** CI pins 3.12; the desktop runs 3.14.3 | M4. A version-specific failure would reach you before it reaches CI |
| **G8** | **`ruff format` scope mismatch.** CI checks `app/ tests/`; `ruff format --check .` also flags `SESSION.md` and `docs/ARCHITECTURE.md` | Minor, but the local and CI answers disagree, which erodes trust in both |

Worth stating plainly: the **testing** is genuinely strong — 477 tests, an in-memory Telegram fake,
documentation-drift tests that assert in both directions, and a regression test asserting the
worker is off under the suite. The gaps above are all in the *operational seam* between the
repository and the machine, which is exactly where this incident lived.

---

## 8. Security concerns

1. **Live proxy credential in pushed git history** (C2) — the only genuinely remotely exploitable
   item. Rotate at the provider.
2. **Vault passphrase in `SESSION.md`**, pushed in `f3e3c49`. The repository is private (404
   unauthenticated) and no vault artefact has ever been committed, so it unlocks a vault that has
   never left this workstation. Rotate, but it is not the emergency.
3. **CI logs.** Every push before `e4609a4` ran with `.env` committed. `e4609a4`'s own message
   records that a failing test printed the real master password into a pytest diff — and therefore
   into the CI log. Treat those logs as compromised.
4. **What is done well, and worth not regressing:** envelope encryption with a per-install DEK and
   a DPAPI machine pepper (a copied `app.db` is useless elsewhere); AAD binding each ciphertext to
   `(table, row, column)`; proxy passwords never logged, never exported, never returned by the API
   (`proxies.py:317` — *"The credentials exist; they are never displayed"*); loopback-only binding
   by default; `safe_mode` on and `live_runs_enabled = 0` as two independent switches.

---

## 9. Recommended fix plan

### Priority 1 — Must fix now (the system cannot sell until these are done)

1. **Resolve the kookeey credentials.** Sign in to kookeey.net; check plan status and expiry, then
   whether the allocation IDs still exist, then the IP allow-list against your current WAN IP.
2. **Rotate that master password while you are there** — it is in pushed history (C2). Renewal and
   rotation are the same visit.
3. **Update `.env`** on this machine and the laptop by hand
   (`TGSELL_KOOKEEY_MASTER_PASSWORD=`), then restart the app.
4. **Re-verify:** Inventory → select all → **Verify**. No re-import and no `proxy-refresh` — the
   dial-time fix in `1a6dac4` handles it.
5. **Confirm** the exits report `reachable` and the accounts return to `alive/sellable` with
   `verify_result = alive`.

### Priority 2 — Fix next (reliability; these made a 16-hour outage invisible)

6. **C3a** — stop `check_one` leaving a stale `health` after a `tcp_only` result; introduce
   `unknown`, or a `health_proved_at` timestamp.
7. **C3b** — make readiness read `verify_result`, so an account whose last dial failed cannot
   report "Signs in: verified".
8. **Arm the breaker** — `breaker_open` should count unproven exits, not only `dead` ones.
9. **C4 — stop advancing a job's clock when its handler reports `skipped`**, and run
   vault-dependent jobs on the *unlock* event as well as on the tick. This one change closes
   C3a, C4 and G4 together, and it is what restores automatic backups.
10. **G1** — make `run.cmd` verify the manifest (a `pip install -r requirements.txt` when the pin
    set changes, or a fast `importlib.metadata` check) instead of testing one import.
11. **G2** — make `run.cmd` rebuild when any file under `app/web/src` is newer than
    `dist/index.html`, instead of only when `dist` is missing.
12. **Purge the two secrets from history** with `git filter-repo`, then force-push — *after*
    rotation, never instead of it. Both machines must re-clone or hard-reset afterwards.

### Priority 3 — Improvements

13. **G5** — a pre-commit secret scan (`gitleaks`, or a hook that refuses `.env`).
14. **G4** — schedule the existing backup service and verify it writes to `data/backups/`.
15. **G6** — surface a persistent banner when every exit is failing; the data is already there.
16. **G7** — add 3.14 to the CI matrix, or align the desktop venv to 3.12 and record the decision
    in `docs/TECHNOLOGY.md`.
17. **M6** — re-read `SESSION.md`'s state block from *this* machine's database.
18. Clean up the orphaned 2.4 MB `app.db.preimport-bak-wal`.
19. **G8** — align the local and CI `ruff format` scope.
20. Consider code-splitting the 653 KB UI chunk (vite warns on every build).

---

## 10. The summary you asked for

### What is broken

No account can reach Telegram. All eight kookeey SOCKS5 exits reject their credentials with
`SOCKS5 authentication failed`, so verification, selling, OTP reads and inventory refresh are all
blocked. Secondary to that, the app was **lying about it**: three accounts still present as fully
ready to sell.

### Why it is broken

The proxy provider stopped accepting credentials it had accepted sixteen hours earlier.
Provider-side — proven by three independent facts: the credential fingerprints are byte-identical
to those that worked (8/8 match), the exit is reachable (DNS + TCP in 90 ms), and the same
credentials authenticated successfully at 15:14 on 2026-08-27. The most likely causes are a lapsed
subscription or allocation, a rotation at the provider, or an IP allow-list.

### What changed

**In your code — nothing that caused this.** The 14 commits you pulled are sound, and the suite is
green at 477 passing. What changed is *outside* the repository: the kookeey account's standing.
Three pieces of local drift made it look worse and hid the cause — a missing `segno` dependency, a
UI build 14 commits stale that `run.cmd` would never rebuild, and a red CI Format gate. All three
are now fixed. Your data did not change either: the 8 accounts are a deliberate fresh start, with
the previous 31 safely archived.

### How to fix it

Renew or rotate at kookeey.net, put the correct master password in `.env`, restart, and re-verify
from Inventory. That is the whole recovery — **no code change is required to sell again.** Then fix
the two defects that let a total outage read as a green dashboard (C3a, C3b), and close the two
drift gaps in `run.cmd` (G1, G2) so the next pull cannot repeat this.

### What should be checked after the fix

1. `data/logs/app.jsonl` shows `proxy.checked` with `ok=true` — **not** `proxy.checked_unauthenticated`.
2. All 8 proxy rows read `health='ok'` with `last_code='reachable'` — the two fields must agree.
3. Accounts return to `liveness=alive`, `availability=sellable`, **and `verify_result='alive'`** —
   that third field is the one that was lying; check it explicitly.
4. `run.logs` shows `verify.done` with `outcome: alive`, not `verify.unreachable`.
5. Readiness shows *"Exit: reachable"* only when a probe actually authenticated.
6. `python -m app.server.cli doctor` → "no problems found".
7. `python -m app.server.cli stats` matches what Inventory shows on screen.
8. Confirm the rotated password is **not** the one committed in `3de426f`.

---

## 11. The fresh start (performed 2026-08-28 16:14)

Requested after the audit: *"delete all the numbers, imports history, just keep my own telegram
account connected, rest of whole previous data delete."*

**Verified recoverable before deleting anything.** The eight vault sessions differ byte-for-byte
from the source copies — expected, because Telethon rewrites session state on every connect — so
I compared what actually matters, the **auth key**, which *is* the account:

```
2385912118      vault(dc4 6255933ca4450ea9)  source(dc4 6255933ca4450ea9)  -> SAME ACCOUNT
…
  auth keys matching: 8/8
```

Sources live at `D:\projects\All Accounts Files\AC` (they were moved out of `SB Pro\` at some
point during the session — briefly alarming, not lost). A re-import restores all eight.

**Backup taken first:** `D:\projects\SB Pro\TGSell_data_backup_20260828_161435` — the complete
`data/` tree, 4 MB, 12 session files, plus a copy of `.env`.

**Cleared:** accounts (8), proxies (8), imports (1) and import_items (10), quarantine_items (2),
account_conversations (85), conversation_scans (6), account_events (16), audit_events (74),
tasks (27), sync_runs (14), buyer_country_prices (368), buyer_price_history (1104),
price_alerts (4), country_capacity (19), all `job.last_run.*` clocks (7). On disk: the 8 vault
account folders, `quarantine/`, `logs/`, the `app.db.preimport-bak*` trio, a stale `serve.lock`,
and `run.logs`. Autoincrement counters reset, then `VACUUM` (643 KB → 416 KB).

**Kept deliberately:** `seller_accounts` (your `@Mdrakib5561` connection), `data/vault/sellers/`,
`settings.vault.key` (so your existing passphrase still works — a fresh database would have
forced a new one), `settings.settlement.token_secret`, and the 4 buyer profiles with their 10
markers, which is exactly what a fresh install seeds.

**Verified afterwards** — `doctor` → *"no problems found"*, 0 accounts / 0 imports / 0
quarantine; app starts, `/health` → `status: ok`; and on the first run of the clean database:

```
{"checked": 1, "updated": 1, "failed": 0, "event": "seller_health.swept"}     <- you are still connected
{"buyer": "tglion",  "summary": "184 prices · 184 changed · 19 full · 0 unreadable"}
{"buyer": "tg_get2", "summary": "185 prices · 185 changed ·  0 full · 0 unreadable"}
{"parsed": 369, "updated": 369, "unreadable": 0, "errors": [], "event": "price_sync.done"}
```

All nine scheduled jobs completed, task ids restarted at 1. **C4 was discovered here**, because
the `backup` job reported `task.done` on this clean run and still wrote nothing.

> **The fresh start does not fix C1.** The kookeey exits reject their credentials for reasons
> outside this machine. Re-importing into the clean database will produce `auth_failed` on every
> account until the provider side is resolved.

---

## Appendix — commands run during this audit

Read-only unless marked. No production data was deleted, no session file touched, no secret
printed.

```bash
# Forensics
git status / log / merge-base / show          # branch and ancestry state
sqlite3 (read-only URI) over data/app.db      # accounts, proxies, tasks, audit_events
tail run.logs / data/logs/app.jsonl           # runtime evidence

# Live diagnostics
socket.getaddrinfo + create_connection        # exit reachability      -> up, 90 ms
app.server.services.proxies.probe() x8        # authenticated SOCKS5   -> auth_failed x8
credential-fingerprint recomputation x8       # config drift test      -> 8/8 match
readiness.for_account() x8                    # what the UI claims     -> C3 proven

# Verification                                                    (CHANGED STATE)
pip install segno==1.6.6                      # M1 fix
npm run build                                 # M2 fix, 9.51 s
ruff format app/server/services/price_sync.py # M3 fix -> commit 35c4b8f
python -m app.server.cli doctor               # applied 3 additive migrations -> head
python -m pytest                              # 477 passed, 5 skipped
TGSELL_WORKER_ENABLED=false serve :8766       # startup test -> status ok
git stash / pull --ff-only / push origin dev  # sync
```

The three migrations applied by `doctor` are purely additive — three nullable columns and one
index (`7b2e4c9f1a35`, `a4f1c7e9d2b6`, `b5e2a1c8f3d7`). Zero data-loss risk; verified by reading
each `upgrade()` before running it.

Backups taken before any change, still on disk:
`…\scratchpad\backup-pre-pull\` — `.env`, `run.logs`, `.gitignore.local`, `app.db.snapshot`.
