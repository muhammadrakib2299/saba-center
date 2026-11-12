# The environment

Every setting the application reads, what it does, what it defaults to, and where the two
that are secret come from. Written 2026-09-01 against `app/server/config.py`, which is the
only authority — if this file and that one disagree, the code is right. Re-checked against it
on 2026-11-09: 55 settings in the code, every one in the tables below and in `.env.example`
(the template had gone missing in `b8cbf50` on 2026-10-13 and was rebuilt that day).
2026-11-12: 56, with `TGSELL_BACKUPS_DIR` (**D100**).

> **Found 2026-11-12, not yet decided (review W8): the server does not read `.env`.** The
> same commit that deleted the template, `b8cbf50`, also deleted `env_file=".env"` from
> `Settings.model_config`. Since 2026-10-13 a `TGSELL_…` line in `.env` has reached the
> launchers (`start.bat` and `tunnel.bat` read `TGSELL_PORT`, `TGSELL_RUN_AS_ADMIN` and
> `TGSELL_AUTO_INSTALL` from it) and nothing else: `Settings()` reads the **process
> environment** only. Checked by writing `TGSELL_PORT=9999` into `<repo>/.env` and reading
> `Settings().port`: 8765. Everything below that says *`.env`* therefore means *the process
> environment* until this is decided — on Windows, `setx NAME value` and a restart. It was
> not put back as part of another task on purpose: a file that has been ignored for a month
> would start deciding the passphrase, the data folder and the proxy identity again at the
> next start, and that is the operator's to read first.

## How configuration reaches the app

Settings are read by pydantic-settings with the prefix **`TGSELL_`**, from the process
environment first and then from a `.env` file at the repository root. A field named
`kookeey_master_password` is therefore set by `TGSELL_KOOKEEY_MASTER_PASSWORD`. Unknown
keys are ignored rather than rejected (`extra="ignore"`), which is worth remembering: a
misspelled variable is silently no variable at all.

**Most of them are no longer read only at startup.** Safety, selling, prices, the lanes,
retention, backup and sign-in have a **Site Settings** page (Settings → Site Settings), and a value changed there is written to
the `settings` table and outranks this file from then on. The resolution order is:

```text
database override  →  process environment / .env  →  the code's own default
```

An installation nobody has touched behaves exactly as it always did: with no override row,
`.env` still decides. Clearing a setting on that page deletes the row and hands the answer
back to this file. The overridable set is defined in one place —
`app/server/services/app_settings.py:DEFINITIONS` — and it is an **allow-list**: a variable
with no definition there cannot be read or written through the settings API at all, which is
how the two kookeey secrets and `TGSELL_PASSPHRASE` stay out of the UI by construction rather
than by filtering. The variables it covers are marked **UI** in the tables below.

**Nothing safety-critical is decided here.** A run's dry/live nature and its account set
come from the request and the server-issued confirmation token, never from configuration.

### `.env` does not travel with the code

It is gitignored (`.gitignore:38`) and must be placed **by hand on every machine**. This is
not an oversight; it is the reason a cloned repository cannot dial anybody's proxies. Two
consequences that have each cost a session:

- A fresh clone, or a clone at a **new path**, starts with no `.env` at all. That is exactly
  what happened on this desktop on 2026-09-01: the repo moved from
  `D:\projects\SB Pro\TG_Sell_Automations` to `D:\projects\SB Pro\TG_Sell_Automation`
  (no trailing `s`) and the old file stayed behind with the old folder.
- A rotation at kookeey must be applied to `.env` on **every** machine, or the machine you
  did not edit reports every exit failing at once.

### No real value belongs in this document

This file lives in `docs/`, which **is** committed. `.env` is not. Putting a live value here
would repeat `3de426f`, the commit that published the kookeey security pass to a branch that
is an ancestor of both `main` and `dev` — see [`kookeey/SECURITY.md`](kookeey/SECURITY.md).

`scripts/scan_secrets.py` enforces this. Its content-exemption list covers `docs/kookeey/`
and `.env.example`; **it does not cover this file**, so a populated `PASSWORD=` assignment
here fails the pre-commit hook and the `secrets` job in CI. That is deliberate. Placeholders
in angle brackets — `<like-this>` — are recognised as placeholders and pass.

---

## Every variable

Defaults are the code's own. Blank means unset, and unset is meaningful for the last two.

### Required before an account can verify

| Variable | Default | What it is |
|---|---|---|
| `TGSELL_KOOKEEY_MASTER_PASSWORD` | *(unset)* | The **security pass** — the first segment of a kookeey gateway password. **Secret.** |
| `TGSELL_KOOKEEY_SECURITY_NAME` | *(unset)* | The **security name** — the segment after the developer id in a gateway username. **Treat as secret.** |

**Or connect them in the app** (since 2026-10-07): *Connects → Proxy → Connect the proxy account*
tests the pair against the gateway, seals it in the database under the vault key, and puts it to
work on the very next dial — no file, no restart. While one is connected there it outranks these
two variables; disconnecting falls back to them. And the file must be named exactly `.env`: one
saved as `env` (Explorer will not start a name with a dot) or `.env.txt` (Notepad) is read by
nobody — `start.bat` and the bell say so.

### Selling and safety

| Variable | Default | What it is |
|---|---|---|
| `TGSELL_SAFE_MODE` | `true` | **UI.** While true, no code path can sign an account out: settlement refuses, a live run refuses before sending anything, and the gateway refuses at `log_out` itself. |
| `TGSELL_OTP_SUBMIT_DELAY_SECONDS` | `1.0` | **UI.** How long a login code is **held** after it arrives, before it goes to the buyer. A code not yet submitted is an account not yet handed over, so a stop inside this window still stops the hand-over — and a bot handed six digits the instant it asked does not read as a person. **Floored at 0.5 s** (`MIN_OTP_HOLD_SECONDS`): `0` still holds half a second. Only a dialogue step naming its own `delay_s` is taken at its word (**D51**). |
| `TGSELL_SOLE_POSSESSION_BEFORE_HANDOVER` | `true` | **UI.** Right before a number goes to a buyer, sign every other device out of the account from the account's own connection and check it is alone (**D57**). A buyer that finds another device refuses to pay and waits a day. Off means shared accounts are only reported, never cleared. |
| `TGSELL_SIGN_OUT_OTHER_DEVICES_DURING_RUNS` | `false` | **UI.** May an **automated run** sign other devices out before handing a number over? Off at the operator's instruction (**D83**, §227): a run does this unattended across hundreds of numbers, and a buyer refusing a shared number costs only the offer while a sign-out cannot be undone. `TGSELL_SOLE_POSSESSION_BEFORE_HANDOVER` still governs the sell-by-hand drawer and the hourly sweep. Our **own** session is signed out at settlement either way. |
| `TGSELL_CLEAR_CLOUD_PASSWORDS_AUTOMATICALLY` | `true` | **UI.** Start Telegram's seven-day cloud-password removal for stock nobody here holds a password for, without being asked (**D59**, §222). The account parks under *2FA Waiting* with the date and comes back to Active Stock re-verified. Off leaves it for a person to start. Never touches a password this app does hold. |
| `TGSELL_CLEAR_NEW_STOCK_AUTOMATICALLY` | `false` | **UI.** *Clear all data* for every account that reaches Active Stock and was never cleared here — photos, last name and bio, username, contacts, drafts, chats, block list, at Telegram — and nothing goes to a buyer before its clear has run (§261). It stays signed in. **Off by default**: a clear deletes chats at Telegram, which is a decision to make once, on purpose. |
| `TGSELL_BACKUP_INTERVAL_SECONDS` | `3600` | **UI.** How often the encrypted snapshot is taken — the app's recovery point. Hourly since §226: a daily backup of a money ledger means a disk failure can cost a day of sales, and the WAL is on the same disk. Read with `TGSELL_BACKUP_KEEP` (now `72`): interval × keep is how far back you can restore. |
| `TGSELL_OFFER_SHARED_ACCOUNTS` | `false` | **UI.** When the other devices cannot be signed out — Telegram refuses it from a session under a day old — still send the number to a buyer that requires sole possession. Off parks the account as *Waiting* until the day is up. |
| `TGSELL_LOGIN_CODE_WAIT_SECONDS` | `120` | How long the manual-sale login-code reader listens before giving up. |
| `TGSELL_RUN_LISTEN_SECONDS` | `60` | After its last account, a live run keeps reading the buyer's chat this long for a refusal that arrives as an edit of the receipt — TG GET's *rejected due to spam!* (**D62**). `0` turns the wait off; the read-back after every account and the six-hourly record pass remain. |
| `TGSELL_LOGIN_CODE_RECENT_SECONDS` | `300` | How old a code already sitting in the service chat may be and still be offered. Was a hard-coded 90 s, which is shorter than the gap between a buyer pressing *Send Code* and an operator finishing the paste. |

### Paths

| Variable | Default | What it is |
|---|---|---|
| `TGSELL_DATA_DIR` | `<repo>/data` | Root of everything the app owns at runtime: `app.db`, `vault/`, `logs/`, `backups/`, `quarantine/`, `inbox/`, `exports/`. Resolved to an absolute path at load. |
| `TGSELL_BACKUPS_DIR` | *(unset — `<data>/backups`)* | Where backup sets are written when it is not under the data folder: **a second disk**, so that one dead disk does not take the data and its only copy (**D100**). A set is three files — `app-<stamp>.db.enc`, `vault-<stamp>.zip.enc` and `key-<stamp>.json`, the wrapped vault key that opens both. Resolved to an absolute path; empty means unset. A folder that is not there (the disk unplugged) skips the backup and raises *The backup folder is not there* on the bell; it never stops the app from starting. The field is `Settings.backups_root`, read through `Settings.backups_dir`. Guard the folder as the PC is guarded (SECURITY §9). |
| `TGSELL_IMPORT_ALLOWED_ROOTS` | `[]` | Optional allow-list of folders the importer may read. Empty means any readable path outside the vault. **Parsed as JSON**, so a Windows path needs doubled backslashes or forward slashes. |

> **Moving `data_dir` is not a path edit.** The wrapped vault key is a `settings` row *inside*
> `app.db`, so the database and the vault must travel together or every `credential.enc` and
> every encrypted backup becomes permanently undecryptable. The arrangement to avoid is a
> *partial* move. See [`OPERATIONS.md`](OPERATIONS.md) §5.

### Server

| Variable | Default | What it is |
|---|---|---|
| `TGSELL_HOST` | `0.0.0.0` | Every interface since 2026-10-19, so a device on the WiFi can deliver accounts; another device reaches only the delivery routes, with a key (`REMOTE_ROUTES`). `127.0.0.1` keeps the app to this machine |
| `TGSELL_PORT` | `8765` | The launchers read it too — from the window, else `.env` — so `start.bat`, `desktop.bat` and `tunnel.bat` check, open and stop the port the app is really on |
| `TGSELL_RUN_AS_ADMIN` | `true` | **Launcher only** — `start.bat` reads it, the app does not. `start.bat` asks Windows for Administrator rights before it starts the app (its own UAC prompt, one *Yes*), so every admin capability in Device Access is in effect from the first click — since 2026-10-21, the operator: *"when the user clicks start.bat it opens directly in full access mode"*. *No* starts with standard rights, and Device Access → *Restart as Administrator* asks again. `false` never asks. The elevated window gets this window's `TGSELL_` settings. |
| `TGSELL_AUTO_INSTALL` | `true` | **Launcher only** — `start.bat` reads it, the app does not. On a machine with no Python or no Node, `start.bat` downloads, checks and installs them without asking (since 2026-11-03): Python 3.12.10 from python.org for this user only, run only with the Python Software Foundation's signature on it; a portable Node from nodejs.org into `.tools\node`, only when it matches the published `SHASUMS256.txt`. `false` asks before each download — *Press Enter to continue, or C to cancel* — as the file did until then. |
| `TGSELL_OPEN_BROWSER` | `false` | `true` makes `serve --open` (what `start.bat` passes) **also** open a tab in the operator's own browser on every start. Off since 2026-10-20 — the operator: *"open it like Windows software, in the Chromium browser; don't open the web browser"*. A tab still opens when no Chromium window can, so a machine with none still gets the app. The app never closes it. |
| `TGSELL_OPEN_DESKTOP_APP` | `true` | `serve --open` (what `start.bat` passes) launches the app in a dedicated Chromium Desktop Application window (`--app=http://127.0.0.1:8765`): the portable Chromium this project ships (`browser\chromium.exe`, a link to `tools\browser\`) first, then an installed Google Chrome, Microsoft Edge or Brave. Frameless, with no omnibox or tabs, behaving like a native desktop app. Falls back to standard browser if Chromium is absent. `false` disables opening the desktop app window. |
| `TGSELL_TOOLS_AUTOSETUP` | `true` | `start.bat` downloads and sets up TG Lab's missing tools before the server starts — Telegram Portable and its APK, ADB, scrcpy, and Chromium (skipped if system Edge/Chrome/Brave is present) — each from its maker and checked before use. What is there is skipped. `false` leaves `tools\` alone (OPERATIONS §11). |
| `TGSELL_CHROMIUM_PATH` | *(unset)* | Explicit absolute path to a Chromium binary (e.g. `C:\path\to\chrome.exe` or `D:\chromium\chrome.exe`). Overrides automatic detection when set. |
| `TGSELL_SOFTWARES_DIR` | *(unset)* | Explicit folder holding TG Lab's `Telegram-portable`, `td-setup` and `Telegram.apk`. Unset, `tools/softwares` is used (and, on the office machine, the Saba Center `Softwares` folder beside the project). |
| `TGSELL_WORKER_ENABLED` | `true` | Run the durable worker in this process. **Only the test suite turns it off** — a background loop polling the same lease table turns an explicit `run_once` into a race, which is how CI once failed on a slow runner while every workstation stayed green. |
| `TGSELL_SESSION_TTL_MINUTES` | `60` | **UI.** How long an authenticated UI session lasts. |

### Telegram

| Variable | Default | What it is |
|---|---|---|
| `TGSELL_SELLER_API_ID` | `2040` | Telegram Desktop's published application id, used for the operator's **own** seller accounts. Inventory accounts always dial with the `api_id` in their own sidecar. |
| `TGSELL_SELLER_API_HASH` | *(the published hash)* | As above. Public, not a credential of yours. |
| `TGSELL_TELEGRAM_FAKE` | `false` | Development only. Routes every Telegram call to the in-memory fake so the UI can be exercised end to end against a throwaway data directory. Reported by `/api/v1/health`. |

### Behaviour

| Variable | Default | What it is |
|---|---|---|
| `TGSELL_PRICE_REFRESH_SECONDS` | `3600` | **UI.** How often each buyer's **bot** is asked for prices. A price older than three of these reads as stale. |
| `TGSELL_PRICE_CHANNEL_SECONDS` | `60` | **UI.** How often the buyers' price **channels** are read — only what is new since the last parsed post. |
| `TGSELL_PRICE_DROP_ALERT_PERCENT` | `30` | **UI.** A payout falling by at least this much in one update raises a price alert. |
| `TGSELL_BUYER_HISTORY_SECONDS` | `300` | **UI.** How often each connected account's buyer conversations are brought up to date — the receipts, credits and refusals that verify a sale or hand an account back. Was six hours (**D63**). |
| `TGSELL_VERIFICATION_STALE_DAYS` | `7` | **UI.** An account verified longer ago than this shows as stale. |
| `TGSELL_VERIFY_CONCURRENCY` | `4` | **UI.** How many accounts verify at once — and, since **D74**, the width of the *verify lane*. Kept under its original name because installations have set it by hand and a rename would silently reset them. Also the installation's flood-risk knob: every account shares one `api_id`, and a flood wait halves this by itself. |
| `TGSELL_LANE_INTERACTIVE_WIDTH` | `2` | **UI.** How much work a person is standing over may run at once — a login code, a settlement, an exit typed by hand (**D74**). |
| `TGSELL_LANE_SELL_WIDTH` | `4` | **UI.** How many runs and hand-sale watches at once. Bounded again at claim time by the number of connected accounts nobody else is using, so this is a ceiling and not a target. |
| `TGSELL_LANE_IMPORT_WIDTH` | `1` | **UI.** How many folders are taken delivery of at once. One is the safe answer: two imports of overlapping folders race on the phone number's uniqueness. |
| `TGSELL_LANE_SYNC_WIDTH` | `1` | **UI.** Price passes, buyer books and record top-ups. These speak through your own connected accounts, so raise it only with several connected. |
| `TGSELL_LANE_MAINTENANCE_WIDTH` | `1` | **UI.** Sweeps, the exit probe and the reconcilers. The reconcilers rewrite the ledger. |
| `TGSELL_LANE_EXCLUSIVE_WIDTH` | `1` | The backup and the shredder. Above one is meaningless — an exclusive lane waits for the machine to be quiet — and it exists so every lane's width is readable in one place. Not on the Settings page. |
| `TGSELL_VERIFY_PER_EXIT` | `2` | **UI.** The most accounts dialled through **one exit row** at the same time. Usually a no-op; it matters on a delivery where several numbers arrived behind one IP. `0` turns the spread off. |
| `TGSELL_RETRY_UNREACHABLE_ACCOUNTS` | `true` | **UI.** Keep asking about an account whose dial never reached Telegram's answer (§260): a fresh exit and a re-verify an hour after the miss, then 3, 6 and 12 hours, then daily, for fourteen days. After a week and three real attempts the ones still in the pool are proposed to you once — one list, one decision — and nothing is marked dead without you. Off leaves them to the *Fresh exit* button. |
| `TGSELL_VERIFY_TIMEOUT_S` | `45` | How long one dial may take before it is abandoned, so a single hung exit cannot stall a whole import. |
| `TGSELL_BUYER_HISTORY_DAYS` | `90` | How far back a freshly connected account's buyer conversations and channel posts are read and kept, and the cap every later top-up keeps to. |
| `TGSELL_CHAT_EXPORT_DAYS` | `90` | How far back the drawer's download reads one chat, live, when the request names no window. |
| `TGSELL_CHAT_EXPORT_MAX_MESSAGES` | `20000` | The most messages one download reads before it stops and says so at the foot of the file. |
| `TGSELL_RETENTION_DAYS` | `30` | **UI.** How long a revoked session copy is kept after a sale. |
| `TGSELL_BACKUP_KEEP` | `72` | **UI.** How many of each backup artefact — database and vault — survive a prune. 72 is three days at the hourly cadence (`TGSELL_BACKUP_INTERVAL_SECONDS`); it was 14 when the backup was daily. Was a literal in `run_backup`'s signature that neither caller passed, so it was unreachable configuration. |
| `TGSELL_BACKUP_DAILY_ENABLED` | `true` | **UI.** Whether the daily backup job is scheduled at all. The only job in `jobs.SWITCHES`: everything else is unconditional, because a stopped price sync is indistinguishable from a broken one. |

> **Expect the first history sync to book old sales.** Reading ninety days of a newly
> connected account's buyer conversations meets the buyers' own credit messages, and those
> are real settlements — 477 of them, worth $344.04, appeared this way on 2026-08-31 and
> prompted a reset. It is the feature working. Look at the Sales page once after connecting
> an account, not after a hundred rows have accumulated.

### Auth and logging

| Variable | Default | What it is |
|---|---|---|
| `TGSELL_PASSPHRASE` | *(unset)* | **Development convenience only.** Unlocks the vault at startup without a prompt — which means the passphrase sits in plaintext beside the data it protects. Leave unset: a locked app can read no secret. |
| `TGSELL_LOGIN_MAX_FAILURES` | `5` | Wrong passwords tolerated for one name, or from one address, inside the lockout window before sign-in is refused without the password being checked. **Changeable from Site Settings**; this is the starting value. |
| `TGSELL_LOGIN_LOCKOUT_MINUTES` | `15` | How long that refusal lasts, and how far back the failures are counted. A person's own lockout survives a restart. Changeable from Site Settings. |
| `TGSELL_LOGIN_HISTORY_DAYS` | `365` | How long each sign-in attempt stays in `login_events` before the daily prune. The totals on the person's row are kept for ever. Changeable from Site Settings. |
| `TGSELL_LOG_LEVEL` | `INFO` | |
| `TGSELL_LOG_JSON` | `true` | |

---

## The kookeey pair, in detail

This is the only configuration without which the application cannot do its job, so it gets
its own section. The full treatment is in [`kookeey/`](kookeey/README.md); this is what an
operator editing `.env` needs.

### Why two values and not one

kookeey's residential product has no per-account provisioning. **The credential *is* the
proxy**:

```text
host     gate.kookeey.info
port     1000
username <developer id>-<security name>
password <security pass>-<iso code>-<session>[-<rotate time>]
```

The developer id (`8851089` — an account identifier, not a secret, and the first segment of
every proxy username), the country and the session all come from each account's own sidecar.
The two **security** halves are a single account-wide identity, found at
**kookeey.net → Residential → Proxy Generator → Security**:

| Shown in the dashboard as | Is really the | Carried by |
|---|---|---|
| Proxy **username** | security *name* | `TGSELL_KOOKEEY_SECURITY_NAME` |
| Proxy **password** | security *pass* | `TGSELL_KOOKEEY_MASTER_PASSWORD` |

kookeey constrains them: username 6–16 alphanumeric, password 8–24 alphanumeric.

`TGSELL_KOOKEEY_MASTER_PASSWORD` keeps its historical name so existing `.env` files keep
working. It has always been the security pass; the name predates understanding that.

### What the code does with them

Registrators commonly write the literal template `KOOKEEY_AUTHPWD-<iso>-<session>` into a
sidecar instead of a usable password, and a sidecar's username is a snapshot that never hears
about a rotation. `app/server/services/proxies.py` repairs both:

```text
sidecar:   8851089-SABAMOBELA   KOOKEEY_AUTHPWD-ES-40343079
              │                    │
              │ resolve_username   │ resolve_password
              ▼                    ▼
dialled:   8851089-<name>       <pass>-ES-40343079
```

The developer id in front is the account's own and is always kept; only the security segment
is replaced. Both functions are **idempotent** and `resolve_username` is **scoped to kookeey
hosts**, so no other provider's credential can be mangled. Resolution runs twice on purpose —
at import in `app/server/services/importing.py` so the stored row is right, and again at dial
time in `app/server/services/verification.py` so a row stored under an older configuration
still works.

**Unset is not an error, it is a no-op.** With no master password the template is returned
untouched, so the failure stays visible as `auth_failed` from the probe rather than a silent
dial with a placeholder.

### Setting them, on a machine that has none

1. Read both values from kookeey → Residential → Proxy Generator → **Security**.
2. Put them in `.env` at the repository root:
   ```text
   TGSELL_KOOKEEY_MASTER_PASSWORD=<security-pass>
   TGSELL_KOOKEEY_SECURITY_NAME=<security-name>
   ```
3. Restart the app — settings are read once, at startup.
4. Inventory → select all → **Verify**. Accounts should come back `alive`, and
   *Connects → Proxy* should report them reachable (that list was on Settings until §219,
   and on Activity until 2026-10-07).

### Rotating them, on a machine that already has accounts

**Editing `.env` is not enough once accounts are imported.** `_upsert_proxy` resolves both
halves *before* storing, and the dial path reads the stored values back verbatim, so existing
`proxies` rows keep the old identity. Two steps, in order:

1. Update `.env` on **every** machine.
2. Re-associate every account to a proxy row built from the new identity:
   ```bash
   .venv/Scripts/python.exe -m app.server.cli proxy-refresh "<the delivery folder>"
   .venv/Scripts/python.exe -m app.server.cli proxy-refresh "<the delivery folder>" --apply
   ```
   The dry run prints the plan; `--apply` prompts for the vault passphrase and moves only
   `Account.proxy_id`, leaving availability, verification and history untouched.

Expect a window where everything reports `auth_failed` — kookeey documents up to three
minutes for a security change to propagate. That is the change landing, not a failure.

This is a design gap, not merely a procedure: storing the *resolved* credential is what makes
a rotation an inventory-wide repair instead of a one-line edit, and it has caused the same
total outage twice (2026-08-27, 2026-08-31). Tracked in [`TODO.md`](TODO.md).

### The variables that deliberately do not exist

There is **no `TGSELL_KOOKEEY_DEVELOPER_ID` and no `TGSELL_KOOKEEY_DEVELOPER_TOKEN`**,
because this project never calls kookeey's HTTP API — there is no HTTP client, no API key and
no provider SDK anywhere in the codebase. `config.py` has no field for either, so setting
them in `.env` does nothing at all (`extra="ignore"`).

The Developer Token is worth naming precisely because it is tempting to store: it can read
**and change** the security identity, the whitelist and the PAC list, which makes it the
highest-value secret on the account — a larger blast radius than the two values above. It is
not needed here and belongs nowhere in this repository. It rotates freely from Account
setting → *Refresh* with no effect on proxy dialling.

---

## Safe mode

`TGSELL_SAFE_MODE` defaults to `true` and the sane state is `true`. **It is a switch on the
Site Settings page**, not only a line in this file.

It was turned off deliberately for the first live selling run (SESSION §77) and put back when
that machine's data was reset (§78). Since **D48**, however, it no longer has to be off to
sell anything: a sale the operator confirmed — a hand-sale, or a live run whose buyer name was
typed — opens the sign-out for **its own accounts only**, one at a time, while they sell.
There is nothing to switch, no `.env` edit and no restart in the selling path.

So `false` now buys nothing that selling needs. What it does is remove the guard for
everything, until it is turned back on.

It used to be read **once, at startup**, which was the property that made it easy to leave off
by accident: the machine that sold something last week was still unguarded today, and putting
the guard back meant editing a file on that machine and restarting the app. That is fixed.
`services/safety.active()` now asks `services/app_settings.safe_mode()`, which answers with the
database override if there is one and with this file when there is not — so the guard can be
put back from the UI, in a click, with the change recorded in the audit log.

Two things follow, and both are deliberate:

* **The switch is the honest one.** It writes before it settles. If the write fails the toggle
  goes back to where it was and says why; there is no state in the browser that the database
  does not also hold.
* **A machine that was left unguarded still reads as unguarded.** Turning it off is persistent
  by design — the override survives a restart, exactly as an `.env` edit did. What changed is
  that noticing and reversing it no longer requires a text editor.

---

## Verifying what this machine actually reads

Presence and length only — never print a secret, and never paste one into a terminal, where
it lands in shell history and process listings.

```bash
.venv/Scripts/python.exe -c "from app.server.config import get_settings as g; s=g(); \
print('master pass:', 'set' if s.kookeey_master_password else 'UNSET'); \
print('security name:', 'set' if s.kookeey_security_name else 'UNSET'); \
print('safe_mode:', s.safe_mode, '| data_dir:', s.data_dir)"
```

That prints what `.env` says. To see what the app is **actually running with** — the
override included — ask the settings endpoint, or read `safe_mode` off `/health`.

The running app reports the same facts over HTTP, with no secret among them:

```bash
curl -s http://127.0.0.1:8765/api/v1/health
```

```json
{"status":"ok","safe_mode":true,"vault_unlocked":true,"data_dir":"…","accounts":0,
 "worker_running":true,"telegram_fake":false}
```

And before committing anything:

```bash
python scripts/scan_secrets.py --staged   # the real check
git status --porcelain                    # .env must not appear
git check-ignore -v .env                  # must print a .gitignore rule
```

The suite is insulated from whatever is in your file: `tests/conftest.py` sets
`Settings.model_config["env_file"] = None` for the whole session, because a dotenv value
outranks `monkeypatch.delenv` — a test asserting behaviour *without* a setting would
otherwise silently assert the operator's real value, and fail only on the machine that is
configured.

---

## Related

| Document | What it adds |
|---|---|
| [`../.env.example`](../.env.example) | The template to copy. Commented placeholders only; rebuilt from `config.py` on 2026-11-09 with every setting in it. |
| [`kookeey/ACCOUNT_CONFIGURATION.md`](kookeey/ACCOUNT_CONFIGURATION.md) | The live kookeey account: plan, gateway, where each value sits in the UI. |
| [`kookeey/SECURITY.md`](kookeey/SECURITY.md) | What is secret, the known git exposure, rotation, masking rules. |
| [`kookeey/PROJECT_INTEGRATION.md`](kookeey/PROJECT_INTEGRATION.md) | Every file in this codebase that knows kookeey exists. |
| [`kookeey/TROUBLESHOOTING.md`](kookeey/TROUBLESHOOTING.md) | Symptom → cause → fix, starting with every exit failing at once. |
| [`SECURITY.md`](SECURITY.md) | The application's own threat model, vault design and audit trail. |
| [`OPERATIONS.md`](OPERATIONS.md) | The runbook, including the reset procedure and the vault-key pairing rule. |
