# Settings, and the environment

**There is no `.env` file** (**D101**, 2026-11-12 — the operator: *"don't keep any env, make
automatically handle all the things — you can use db file"*). What an operator changes is
kept in the app's database and changed in the app. This document lists every setting the
application has, what it does, what it defaults to, and where it is changed. Written
2026-09-01 against `app/server/config.py`, which is the only authority — if this file and
that one disagree, the code is right. Re-checked against it on **2026-11-29**: **70** settings in
`app/server/config.py` (plus **21** `SABA_HUB_*` settings in `app/hub/config.py`) and **34**
UI-overridable definitions in `app/server/services/app_settings.py`, every active one in the tables
below.

## How a setting reaches the app

```text
the database (App settings → Site Settings)  →  the process environment  →  the code's own default
```

- **The database.** Thirty-four settings have a row on **App settings → Site Settings** — safety,
  selling, prices, the lanes, sign-in, retention, the backup schedule, the **backup folder**
  and **Start with Administrator rights**. A value changed there is written to the `settings`
  table, is in force at once, is in the audit trail, and outranks everything else. They are
  marked **UI** in the tables below. The proxy account's identity is the other thing an
  operator sets, on **Connects → Proxy**, sealed in the vault. *Use the default* on a folder,
  or `DELETE /settings/{key}`, removes the row and hands the answer back to the default.
- **The process environment**, prefix `TGSELL_`: a variable set in the window the app is
  started from, by a test, or by CI. A field named `kookeey_master_password` is set by
  `TGSELL_KOOKEEY_MASTER_PASSWORD`. Unknown names are ignored (`extra="ignore"`), so a
  misspelled variable is silently no variable at all. This is a developer's way in, and the
  only way for the handful of settings that must be known before a database exists (the data
  folder, the port). On Windows a variable is set for one window with `set NAME=value`
  before `start.bat`; nothing an operator needs day to day is set this way.
- **The code's default**, which is what an installation nobody has touched runs on. The
  defaults are the safe ones: `safe_mode` on, `telegram_fake` off, backups hourly.

The overridable set is defined in one place — `app/server/services/app_settings.py:DEFINITIONS`
— and it is an **allow-list**: a setting with no definition there cannot be read or written
through the settings API at all, which is how the two kookeey secrets and `TGSELL_PASSPHRASE`
stay out of the UI by construction rather than by filtering.

**Nothing safety-critical is decided here.** A run's dry/live nature and its account set
come from the request and the server-issued confirmation token, never from configuration.

### Why there is no file

The server read `<repo>/.env` until 2026-10-13, when `b8cbf50` deleted `env_file=".env"` from
`Settings.model_config` in a commit about something else. For a month every document, the
launchers and a bell notice went on saying the file was read; `start.bat` still took three
keys from it, so a port written there moved where the launcher looked and not where the
server listened. That was found on 2026-11-12 (review W8), and the choice was the
operator's: not to put the file back.

What that settles:

- **Nothing reads a file of settings** — not the server, not `start.bat` (`tunnel.bat` was removed in D219).
  `tests/test_there_is_no_env_file.py` holds it there.
- **`start.bat` needs one answer before the app runs**: whether to ask Windows for
  Administrator rights. That is a Site Settings switch, and the launcher asks
  `python -m app.server.preflight launcher`, which reads the row out of `data/app.db` with
  the standard library and prints `RUN_AS_ADMIN=false` when the operator switched it off.
  `TGSELL_RUN_AS_ADMIN`, `TGSELL_PORT` and `TGSELL_AUTO_INSTALL` set in the window still win,
  and `TGSELL_LOCAL_MODE` is read from the window alone.
- **A `.env` that is still in the project folder is said, and neither read nor imported.**
  At every start, and on the bell (*A settings file in the project folder is not read*), by
  the names of the settings in it and never a value. Nothing is taken out of it: a file that
  has decided nothing for a month would otherwise start deciding the vault passphrase
  (`TGSELL_PASSPHRASE` unlocks at start), the data folder and the proxy identity because
  the app was updated. Set what you still want in the app, then delete the file — it holds
  the proxy account's password in the plain.
- **There is nothing to carry between machines.** Settings are in `data/app.db`, which is in
  every backup set (OPERATIONS §5). A new PC gets them by restoring a backup, or starts on
  the defaults and connects its proxy account on Connects → Proxy.

### No real value belongs in this document

This file lives in `docs/`, which **is** committed. Putting a live value here would repeat
`3de426f`, the commit that published the kookeey security pass — in a `.env` — to a branch
that is an ancestor of both `main` and `dev`; see [`kookeey/SECURITY.md`](kookeey/SECURITY.md).

`scripts/scan_secrets.py` enforces this. Its content-exemption list covers `docs/kookeey/`;
**it does not cover this file**, so a populated `PASSWORD=` assignment here fails the
pre-commit hook and the `secrets` job in CI. A `.env`, under any name, is refused as a path
whatever is in it. That is deliberate. Placeholders
in angle brackets — `<like-this>` — are recognised as placeholders and pass.

---

## Every variable

Defaults are the code's own. Blank means unset, and unset is meaningful for the last two.

### Required before an account can verify

| Variable | Default | What it is |
|---|---|---|
| `TGSELL_KOOKEEY_MASTER_PASSWORD` | *(unset)* | The **security pass** — the first segment of a kookeey gateway password. **Secret.** |
| `TGSELL_KOOKEEY_SECURITY_NAME` | *(unset)* | The **security name** — the segment after the developer id in a gateway username. **Treat as secret.** |

**Connect them in the app** (since 2026-10-07, and the only way an operator does it since
2026-11-12): *Connects → Proxy → Connect the proxy account* tests the pair against the gateway,
seals it in the database under the vault key, and puts it to work on the very next dial — no
file, no restart. While one is connected there it outranks these two variables; disconnecting
falls back to them. The variables are for a development machine's window. A `.env` — or `env`,
`env.txt`, `.env.txt` — holding them is read by nobody: `start.bat` and the bell say so, by the
names of what is in it, and the password in it is sitting on the disk in the plain.

### Selling and safety

| Variable | Default | What it is |
|---|---|---|
| `TGSELL_SAFE_MODE` | `true` | **UI.** While true, no code path can sign an account out: settlement refuses, a live run refuses before sending anything, and the gateway refuses at `log_out` itself. |
| `TGSELL_OTP_SUBMIT_DELAY_SECONDS` | `1.0` | **UI.** How long a login code is **held** after it arrives, before it goes to the buyer. A code not yet submitted is an account not yet handed over, so a stop inside this window still stops the hand-over — and a bot handed six digits the instant it asked does not read as a person. **Floored at 0.5 s** (`MIN_OTP_HOLD_SECONDS`): `0` still holds half a second. Only a dialogue step naming its own `delay_s` is taken at its word (**D51**). |
| `TGSELL_SOLE_POSSESSION_BEFORE_HANDOVER` | `true` | **UI.** Right before a number goes to a buyer, sign every other device out of the account from the account's own connection and check it is alone (**D57**). A buyer that finds another device refuses to pay and waits a day. Off means shared accounts are only reported, never cleared. |
| `TGSELL_SIGN_OUT_OTHER_DEVICES_DURING_RUNS` | `false` | **UI.** May an **automated run** sign other devices out before handing a number over? Off at the operator's instruction (**D83**, §227): a run does this unattended across hundreds of numbers, and a buyer refusing a shared number costs only the offer while a sign-out cannot be undone. `TGSELL_SOLE_POSSESSION_BEFORE_HANDOVER` still governs the sell-by-hand drawer and the hourly sweep. Our **own** session is signed out at settlement either way. |
| `TGSELL_CLEAR_CLOUD_PASSWORDS_AUTOMATICALLY` | `true` | **UI** — *Clear cloud passwords before selling*. When this app **holds** an account's 2FA password (`twofa_held`), queues `remove_cloud_password` (`interactive` lane) to remove it immediately on Telegram (falling back to 7-day reset on wrong password); when no password is held, starts Telegram's 7-day reset (**D59**, `bbd2c4d5`). |
| `TGSELL_CLEAR_NEW_STOCK_AUTOMATICALLY` | `false` | **UI.** *Clear all data* for every account that reaches *Active* and was never cleared here — photos, last name and bio, username, contacts, drafts, chats, block list, at Telegram — and nothing goes to a buyer before its clear has run (§261). It stays signed in. **Off by default**: a clear deletes chats at Telegram, which is a decision to make once, on purpose. |
| `TGSELL_IMPORT_DELIVERIES_AUTOMATICALLY` | `false` | **UI.** Every five minutes, while the vault is open, accept the deliveries a program sent with an import key and import them as *Accept & Import* does (D216). A delivery from this app's own page, one whose import stopped, and one the importer refused stay for a person. **Off by default**: it puts a stranger's files into the vault. |
| `TGSELL_WORK_FROM_THE_HUB` | `false` | **UI.** Every minute, while the vault is open, this desktop works from the hub (H-32): it takes a lease on each account assigned to this computer, receives its files sealed to this computer's own key and imports them, keeps the leases alive, reports the accounts sold or gone, and sends its log. An account whose lease the hub ends is held here. **Off by default**; never on the server copy (D219). |
| `TGSELL_SEND_IMPORTS_TO_THE_HUB` | `true` | **UI.** After an import on a desktop, while the vault is open and somebody is signed in there with their sabamobela.com account: the accounts it added are sent to the hub (H-36, D235), each sealed on this computer to the hub's intake key, with the import's record. They are the team's own tenant's there and stay assigned to this computer; one sold or gone here is reported. Tried again while the hub is out of reach; a refusal parks the upload on Imports. `false` sends nothing. Never on the server copy. |
| `TGSELL_BACKUP_INTERVAL_SECONDS` | `3600` | **UI.** How often the encrypted snapshot is taken — the app's recovery point. Hourly since §226: a daily backup of a money ledger means a disk failure can cost a day of sales, and the WAL is on the same disk. Read with `TGSELL_BACKUP_KEEP` (now `72`): interval × keep is how far back you can restore. |
| `TGSELL_OFFER_SHARED_ACCOUNTS` | `false` | **UI.** When the other devices cannot be signed out — Telegram refuses it from a session under a day old — still send the number to a buyer that requires sole possession. Off parks the account as *Waiting* until the day is up. |
| `TGSELL_LOGIN_CODE_WAIT_SECONDS` | `120` | How long the manual-sale login-code reader listens before giving up. |
| `TGSELL_RUN_LISTEN_SECONDS` | `60` | After its last account, a live run keeps reading the buyer's chat this long for a refusal that arrives as an edit of the receipt — TG GET's *rejected due to spam!* (**D62**). `0` turns the wait off; the read-back after every account and the six-hourly record pass remain. |
| `TGSELL_LOGIN_CODE_RECENT_SECONDS` | `300` | How old a code already sitting in the service chat may be and still be offered. Was a hard-coded 90 s, which is shorter than the gap between a buyer pressing *Send Code* and an operator finishing the paste. |

### Paths

| Variable | Default | What it is |
|---|---|---|
| `TGSELL_DATA_DIR` | `<repo>/data` | Root of everything the app owns at runtime: `app.db`, `vault/`, `logs/`, `backups/`, `quarantine/`, `inbox/`, `exports/`. Resolved to an absolute path at load. |
| `TGSELL_BACKUPS_DIR` | *(unset — `<data>/backups`)* | **UI** — *Backup folder*, Site Settings → Backup; only the owner may change it. Where backup sets are written when it is not under the data folder: **a second disk**, so that one dead disk does not take the data and its only copy (**D100**). A set is three files — `app-<stamp>.db.enc`, `vault-<stamp>.zip.enc` and `key-<stamp>.json`, the wrapped vault key that opens both. The folder is proved when it is chosen: made, written to once, and refused in words if it cannot be. If the disk is later unplugged the backup is skipped and *The backup folder is not there* is on the bell; the app still starts. The row outranks the variable; `services.backup.folder()` is what the app asks. Guard the folder as the PC is guarded (SECURITY §9). |
| `TGSELL_IMPORT_ALLOWED_ROOTS` | `[]` | Optional allow-list of folders the importer may read. Empty means any readable path outside the vault. **Parsed as JSON**, so a Windows path needs doubled backslashes or forward slashes. |

> **Moving `data_dir` is not a path edit.** The wrapped vault key is a `settings` row *inside*
> `app.db`, so the database and the vault must travel together or every `credential.enc` and
> every encrypted backup becomes permanently undecryptable. The arrangement to avoid is a
> *partial* move. See [`OPERATIONS.md`](OPERATIONS.md) §5.

### Server

| Variable | Default | What it is |
|---|---|---|
| `TGSELL_HOST` | `127.0.0.1` | **This machine alone since D219 (2026-11-24)**: a PC opens no door, and deliveries go to center.sabamobela.com. From 2026-10-19 it was every interface, so a device on the WiFi could deliver; the rule at the door now refuses another device on a PC whatever this says (`deps.request_allowed`). The server image sets `0.0.0.0` for itself: its proxy reaches it over the container network |
| `TGSELL_PORT` | `8765` | The launchers read it too — from the window they were started in, and from nowhere else — so `start.bat` and `desktop.bat` check, open and stop the port the app is really on (`tunnel.bat` removed in D219). Until 2026-11-12 the launchers also read it from `.env`, which the server had stopped reading: a port written there sent the launcher to one port and the server to another |
| `TGSELL_PUBLIC_URL` | *(not set)* | **Server mode (D125). Never set on a PC.** The address this copy is reached at when it runs on a server: `https://center.sabamobela.com`. HTTPS, no path. With it, a request for that name which came through `TGSELL_TRUSTED_PROXY` reaches the app, to people who are signed in: the cookie becomes `Secure`, nobody signs in without the sign-in server (no offline days), a stranger's `/health` says only whether the app is up, an API key from that address delivers accounts and nothing else, and the routes that need no sign-in go on answering `127.0.0.1` alone. Without it the app answers this machine and nobody else, as it always has. Refused at start together with `TGSELL_PASSPHRASE` |
| `TGSELL_TRUSTED_PROXY` | *(not set)* | **Server mode.** The one IP address a forwarded request is believed from: the reverse proxy in front of the app. Required with `TGSELL_PUBLIC_URL` — the app will not start in server mode without it, because every caller would then be the proxy's own address. Only from this address is `X-Forwarded-For` read (its last entry), and nothing that came through it is ever counted as this machine |
| `TGSELL_PEPPER` | *(not set)* | **Server mode.** The vault's pepper: a secret made on the server and kept in its own settings, never in git, at least 32 characters. A PC keeps its pepper in Windows' keyring; a Linux server has no keyring, and the app's fallback is a constant in the source, which would leave a copied database only as strong as a password. Required with `TGSELL_PUBLIC_URL`, and **refused on a PC**. Losing it does not lose the vault: the recovery key opens it, and each person's next sign-in makes their copy again. Changing it does the same, once, for everybody |
| `TGSELL_SERVER_OPENS_VAULT` | `false` | **Server mode (D129). Refused on a PC.** On: while the vault is open the server keeps one more copy of its key, wrapped under a key derived from `TGSELL_PEPPER` and nothing in the data folder (`settings[vault.server_copy]`), and opens a shut vault with it for a person the sign-in server has just vouched for — on the form or from the website (D128) — writing down that it did and for whom. The vault still shuts with the last session; the next vouched sign-in opens it again. **The trade:** whoever holds both the data folder and the server's environment file opens the vault without anybody's password. Off: no copy, and one found at start is removed. **The hosted copy sets it on** (the owner, 2026-11-18): `SERVER_OPENS_VAULT=true` in `deploy/.env`, passed by `deploy/docker-compose.yml`, absent meaning off |
| `TGSELL_HUB_STAFF_URL` | *(not set)* | **Server mode (D220). Refused on a PC.** The hub's staff process, on the network only this copy shares with it: `http://hub-staff:8771`. With `TGSELL_HUB_DASHBOARD_KEY`, the *Hub* pages read the fleet and the event log there; without either they say the hub is not connected |
| `TGSELL_HUB_DASHBOARD_KEY` | *(not set)* | **Server mode. A secret. Refused on a PC.** This copy's own Ed25519 private key, a PEM base64 on one line, made once by `deploy/deploy.sh` (`HUB_DASHBOARD_PRIVATE_KEY` in `deploy/.env`) and never in git. It signs each read of the hub for the person asking |
| `TGSELL_RUN_AS_ADMIN` | `true` | **UI** — *Start with Administrator rights*, Site Settings → Security. `start.bat` asks Windows for Administrator rights before it starts the app (its own UAC prompt, one *Yes*), so every admin capability in Device Access is in effect from the first click — since 2026-10-21, the operator: *"when the user clicks start.bat it opens directly in full access mode"*. *No* starts with standard rights, and Device Access → *Restart as Administrator* asks again. Off never asks. The launcher acts on it before the app runs, so it asks `preflight launcher`, which reads the row from `data/app.db`; the variable set in the window wins over the row. It was read from `.env` until 2026-11-12. Not in the installed app (**D237**): nothing there reads it, so the switch is not on its page. |
| `TGSELL_WINDOW_SHELL` | *(not set)* | **Set by the installed app alone** (`desktop/main.cjs`, **D237**): `electron` says the window is the installed app's own, with Windows' frame and the app's own *Exit*, and that there is no `start.bat`. The window routes then refuse in one sentence and touch no window — unset, the server finds `start.bat`'s Chromium window by its title and takes its frame off (**D124**), which right after sign-in took the installed app's title bar instead — and the screens leave out the × that stops everything, *Start with Administrator rights* and *Restart as Administrator*. The session says it as `installed_app`. Nobody else has a reason to set it. |
| `TGSELL_AUTO_INSTALL` | `true` | **This window only** — `start.bat` reads it from the window it was started in, and nothing else does. On a machine with no Python or no Node, `start.bat` downloads, checks and installs them without asking (since 2026-11-03): Python 3.12.10 from python.org for this user only, run only with the Python Software Foundation's signature on it; a portable Node from nodejs.org into `.tools\node`, only when it matches the published `SHASUMS256.txt`. `set TGSELL_AUTO_INSTALL=false` before the click asks before each download — *Press Enter to continue, or C to cancel* — as the file did until then. It has no row in the app: on the machine it matters to, there is no app yet. |
| `TGSELL_LOCAL_MODE` | *(not set: `when-closed`)* | **This window only** — `start.bat` reads it and hands it to the app as `serve --local`; the app's settings have no such row, and the installed app and a server never take it (**D261**). Where people sign in while the sign-in server does not answer. Not set, a start asks the server once and checks the sign-in on this PC itself only where the server has never vouched for anybody: a PC nobody has signed in on, or one set up this way. `always` — what `start.bat local` sets — does so on any PC, for as long as the server does not answer. `never` leaves every sign-in to the server and its seven offline days. Any other value is read as not set. A server that answers is always the one that checks. |
| `TGSELL_OPEN_BROWSER` | `false` | `true` makes `serve --open` (what `start.bat` passes) **also** open a tab in the operator's own browser on every start. Off since 2026-10-20 — the operator: *"open it like Windows software, in the Chromium browser; don't open the web browser"*. A tab still opens when no Chromium window can, so a machine with none still gets the app. The app never closes it. |
| `TGSELL_OPEN_DESKTOP_APP` | `true` | `serve --open` (what `start.bat` passes) launches the app in a dedicated Chromium Desktop Application window (`--app=http://127.0.0.1:8765`): the portable Chromium this project ships (`browser\chromium.exe`, a link to `tools\browser\`) first, then an installed Google Chrome, Microsoft Edge or Brave. Frameless, with no omnibox or tabs, behaving like a native desktop app. Falls back to standard browser if Chromium is absent. `false` disables opening the desktop app window. |
| `TGSELL_TOOLS_AUTOSETUP` | `true` | `start.bat` downloads and sets up Account Lab's missing tools before the server starts — Telegram Portable and its APK, ADB, scrcpy, and Chromium (skipped if system Edge/Chrome/Brave is present) — each from its maker and checked before use. What is there is skipped. `false` leaves `tools\` alone (OPERATIONS §11). |
| `TGSELL_CHROMIUM_PATH` | *(unset)* | Explicit absolute path to a Chromium binary (e.g. `C:\path\to\chrome.exe` or `D:\chromium\chrome.exe`). Overrides automatic detection when set. |
| `TGSELL_SOFTWARES_DIR` | *(unset)* | Explicit folder holding Account Lab's `Telegram-portable`, `td-setup` and `Telegram.apk`. Unset, `tools/softwares` is used (and, on the office machine, the Saba Center `Softwares` folder beside the project). |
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
| `TGSELL_LANE_IMPORT_WIDTH` | `1` | **UI.** How many folders are taken delivery of at once. One at a time is the default. With more, a number that is in two of the folders is taken by one import and found already held by the other (review I8). |
| `TGSELL_IMPORT_PAIRS_AT_ONCE` | `4` | How many pairs of one folder the importer has in hand at once (**D264**). Most of a pair's time is the disk confirming three files, and several threads wait for that side by side: 40,000 pairs took close to an hour one at a time. Each pair is still its own lock, transaction and commit, the report reads in the folder's order, and a cancel stops at the pair it was asked before. `1` takes them one after another. |
| `TGSELL_LANE_SYNC_WIDTH` | `1` | **UI.** Price passes, buyer books and record top-ups. These speak through your own connected accounts, so raise it only with several connected. |
| `TGSELL_LANE_MAINTENANCE_WIDTH` | `1` | **UI.** Sweeps and the reconcilers. The reconcilers rewrite the ledger. |
| `TGSELL_LANE_EXITS_WIDTH` | `1` | **UI.** *Check exits*, which dials every exit in parts of 500 (**D271**). On its own, so the hourly passes do not wait for it. |
| `TGSELL_LANE_EXCLUSIVE_WIDTH` | `1` | The backup and the shredder. Above one is meaningless — an exclusive lane waits for the machine to be quiet — and it exists so every lane's width is readable in one place. Not on the Settings page. |
| `TGSELL_VERIFY_PER_EXIT` | `2` | **UI.** The most accounts dialled through **one exit row** at the same time. Usually a no-op; it matters on a delivery where several numbers arrived behind one IP. `0` turns the spread off. |
| `TGSELL_RETRY_UNREACHABLE_ACCOUNTS` | `true` | **UI.** Keep asking about an account whose dial never reached Telegram's answer (§260): a fresh exit and a re-verify an hour after the miss, then 3, 6 and 12 hours, then daily, for fourteen days. After a week and three real attempts the ones still in the pool are proposed to you once — one list, one decision — and nothing is marked dead without you. Off leaves them to the *Fresh exit* button. |
| `TGSELL_VERIFY_TIMEOUT_S` | `45` | How long one dial may take before it is abandoned, so a single hung exit cannot stall a whole import. |
| `TGSELL_BUYER_HISTORY_DAYS` | `90` | How far back a freshly connected account's buyer conversations and channel posts are read and kept, and the cap every later top-up keeps to. |
| `TGSELL_CHAT_EXPORT_DAYS` | `90` | How far back the drawer's download reads one chat, live, when the request names no window. |
| `TGSELL_CHAT_EXPORT_MAX_MESSAGES` | `20000` | The most messages one download reads before it stops and says so at the foot of the file. |
| `TGSELL_RETENTION_DAYS` | `30` | **UI.** How long a revoked session copy is kept after a sale. |
| `TGSELL_BACKUP_KEEP` | `72` | **UI.** How many of each backup artefact — database and vault — survive a prune. 72 is three days at the hourly cadence (`TGSELL_BACKUP_INTERVAL_SECONDS`); it was 14 when the backup was daily. Was a literal in `run_backup`'s signature that neither caller passed, so it was unreachable configuration. |
| `TGSELL_BACKUP_DAILY_ENABLED` | `true` | **UI.** Whether the backup job is scheduled at all. One of **four** jobs in `jobs.SWITCHES` (`backup`, `twofa_sweep`, `unreachable_sweep`, `delivery_sweep`). |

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
| `TGSELL_KEPT_SIGN_IN_DAYS` | `30` | How long a *Keep me signed in* record (`kept_sign_ins`, **D208**) stays valid for *Welcome back* PIN resume on a PC. |
| `TGSELL_CENTER_URL` | `https://center.sabamobela.com` | **The Saba Center gateway**, where every sign-in is checked (**D115**): the person's Saba MoBeLa email, password and authenticator code, and the project switch for this app (key `tg_sell`). HTTPS, except an address on this PC (a website run locally for development). There is no off position among the app's settings. While that server does not answer, a PC started from source with `start.bat` may check the sign-in itself — local mode, `TGSELL_LOCAL_MODE` above (**D261**) — and the installed app and a server never do. Since 2026-12-22 the server behind this address is closed (`docs/OPERATIONS.md` §13). |
| `TGSELL_HUB_URL` | `https://hub.sabamobela.com` | **The hub** (D219, H-32, D235, `bbd2c4d5`): used by desktop PCs when *Work from the hub* is on and always to send their imports (D257), and for cross-computer offer mark lookups/reporting (`/hub/v1/offers*`). Receives sealed accounts under leases and forwards desktop imports. HTTPS, except an address on this PC. |
| `TGSELL_HUB_ANCHOR_WEBHOOK` | *(unset)* | **Server only.** Where each day's anchor of the hub's event log is also sent, off the server (H-41): an HTTPS address the owner controls. Unset, the anchors are kept in center's own database alone; a changed anchor rings the bell either way. |
| `TGSELL_LOGIN_LOCKOUT_MINUTES` | `15` | How long that refusal lasts, and how far back the failures are counted. A person's own lockout survives a restart. Changeable from Site Settings. |
| `TGSELL_LOGIN_HISTORY_DAYS` | `365` | How long each sign-in attempt stays in `login_events` before the daily prune. The totals on the person's row are kept for ever. Changeable from Site Settings. |
| `TGSELL_LOG_LEVEL` | `INFO` | |
| `TGSELL_LOG_JSON` | `true` | |

### The hub (`SABA_HUB_*`) — a service of its own

The hub (`app/hub`, D182) is not the desktop app and reads none of the `TGSELL_*` variables; it
reads these (`app/hub/config.py`, `app/hub/__main__.py`). Addresses are HTTPS only.

| Variable | Default | What it is |
|---|---|---|
| `SABA_HUB_JWKS_URL` | `https://sabamobela.com/api/v1/center/jwks` | The website's published Ed25519 keys (D184, website HB-10). Fetched with no redirect followed |
| `SABA_HUB_ISSUER` / `SABA_HUB_AUDIENCE` | `saba-center` / `saba-hub` | What a program token must say in `iss` and `aud` |
| `SABA_HUB_PUBLIC_URL` | `https://hub.sabamobela.com` | The hub's own address: a DPoP proof's `htu` is compared with it and the request's path, never with the `Host` a client sent |
| `SABA_HUB_JWKS_CACHE_SECONDS` | `300` | How long the key set is kept (30–3600) |
| `SABA_HUB_JWKS_REFETCH_SECONDS` | `30` | How often at most an unseen key id makes it be fetched early (5–300) |
| `SABA_HUB_JWKS_STALE_GRACE_SECONDS` | `3600` | How long a key set that can no longer be fetched is still used (0–86400) |
| `SABA_HUB_DPOP_MAX_AGE_SECONDS` / `SABA_HUB_DPOP_CLOCK_SKEW_SECONDS` | `60` / `5` | A proof's age limit, and how far ahead of the hub's clock it may be |
| `SABA_HUB_DATABASE_URL` | *(not set)* | **A secret.** The hub's own PostgreSQL, `postgresql+pg8000://…` (H-10, D199). Its role must be neither a superuser nor `BYPASSRLS`. Not set: the hub answers without one and keeps the proof ids it has seen in its own memory — right for one process only |
| `SABA_HUB_HOST` / `SABA_HUB_PORT` | `127.0.0.1` / `8770` | Where `python -m app.hub` listens |
| `SABA_HUB_TRUSTED_PROXY` | `127.0.0.1` | The one address forwarded headers are believed from |
| `SABA_HUB_INTAKE_DIR` | *(not set)* | Where clients' sealed files wait for the worker (H-20, D222): the hub's own volume on the server, `/var/lib/saba-hub/intake`. Ciphertext only. Not set: the intake routes answer 503 |
| `SABA_HUB_INTAKE_KID` / `SABA_HUB_INTAKE_PUBLIC_KEY` | `i1` / *(not set)* | The intake key's id and public half (X25519, base64url): what clients seal to, published by the door at `/hub/v1/intake/key`, signed (D223) |
| `SABA_HUB_SIGNING_KEY` | *(not set)* | **A secret, the door's.** The Ed25519 key (raw, base64url) the door signs the intake key with; its public half is built into the clients' app |
| `SABA_HUB_INTAKE_PRIVATE_KEY` | *(not set)* | **A secret, the worker's alone.** The intake key's private half: opens what clients sealed |
| `SABA_HUB_MASTER_KEY` / `SABA_HUB_MASTER_KEY_ID` | *(not set)* / `m1` | **A secret, the worker's alone.** Wraps every account's data key and seals its number (D223). Never replaced by a deploy: a new one would leave every stored account unopenable |
| `SABA_HUB_BLIND_KEY` | *(not set)* | **A secret, the worker's alone.** The HMAC key of the numbers' blind index (duplicates across clients, D223) |
| `SABA_HUB_OFFER_KEY` | *(derived from signing key if unset)* | **A secret, the hub door's.** Optional dedicated HMAC key for cross-computer offer marks (`app/hub/offers.py`, `h014`); when unset, derived deterministically from `SABA_HUB_SIGNING_KEY` so worker-only `SABA_HUB_BLIND_KEY` stays off the edge container (`bbd2c4d5`). |
| `SABA_HUB_FILES_DIR` | *(not set)* | The file store (H-22): accounts' files, ciphertext only, on the worker's `hub-files` volume |
| `SABA_HUB_STAFF_PORT` | `8771` | Where `python -m app.hub staff` -- the staff process (H-16, D220) -- listens. No proxy is in front of it, so no forwarded header is believed there |
| `SABA_HUB_DASHBOARD_PUBLIC_KEY` | *(not set)* | The staff process's only trust: center's public key (a PEM, base64 on one line, as `deploy/deploy.sh` writes it). Each staff read carries an assertion center signed with the private half (`iss` `center-dashboard`, `aud` `saba-hub-staff`, two minutes at most, its `jti` once). Not set: the staff routes answer 503 |
| `SABA_HUB_TEST_DATABASE_URL` | *(not set)* | **Tests only.** A disposable PostgreSQL for `tests/test_hub_database.py`; without it those tests skip. (`ci.yml` provides one with its `postgres:18` service.) |
| `SABA_HUB_OWNER_DATABASE_URL` | *(not set)* | **A secret, the deployment's alone.** The database owner's address, for `python -m app.hub.provision` (H-15, D203): the migrations, then the hub's role set to exactly `app/hub/grants.py`. The hub itself never reads it |
| `SABA_HUB_APP_PASSWORD` / `SABA_HUB_APP_ROLE` | *(not set)* / `saba_hub_app` | **A secret** (24 characters or more), and the role's name: what `app.hub.provision` gives the hub's role, every time |

**On the server** (`deploy/docker-compose.yml`, D203) the hub, its one-shot `hub-migrate` and
`hub-postgres` are set from `/opt/saba-center/deploy/.env`: `DOMAIN` (the hub's public address
`https://hub.<domain>`, the website's keys at `https://<domain>/api/v1/center/jwks`), and
`HUB_DB_OWNER_PASSWORD` and `HUB_DB_APP_PASSWORD` -- made by `deploy/deploy.sh` once, 64 hex
characters each, never printed. Changing `HUB_DB_APP_PASSWORD` and deploying rotates the hub's;
the owner's is the database's own, set when it was first made.

---

## The kookeey pair, in detail

This is the only configuration without which the application cannot do its job, so it gets
its own section. The full treatment is in [`kookeey/`](kookeey/README.md); this is what an
operator needs. **The pair is connected in the app — Connects → Proxy — and sealed in the
vault.** The two variables below are the process environment's way of saying the same thing,
for a development machine; the identity connected in the app outranks them.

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

**Unset is a refusal, not a dial** (`bugs.md`, 2026-11-18). With no security pass — connected
here or in the environment — the template cannot be filled in, and `resolve_password` raises
`ProxyAccountMissing` rather than return it: nothing is sent to the provider, a verification
files the account *unreachable* with *"This account's proxy is Kookeey, and no Kookeey account
is connected here. Connect it on Connects → Proxy and it is checked again."*, and the proxy check
reports `not_connected`. It used to return the template untouched, and every dial was a failed
login at the provider.

### Setting them, on a machine that has none

1. Read both values from kookeey → Residential → Proxy Generator → **Security**.
2. **Connects → Proxy → Connect** the kookeey account and paste them there. The app tests the
   identity against the gateway before it keeps it, seals it in the vault, and uses it for
   the very next dial — no restart.
3. The connect itself queues a verification for every account a Kookeey exit had left
   *unreachable* (since 2026-11-18; *Verify them now* on its last step asks again). Accounts
   should come back `alive`, and *Connects → Proxy* should report them reachable (that list was
   on Settings until §219, and on Activity until 2026-10-07).

A development machine can instead start the app from a window that has
`TGSELL_KOOKEEY_MASTER_PASSWORD` and `TGSELL_KOOKEEY_SECURITY_NAME` set; the card then reads
*from the environment*, and cannot be disconnected from the page.

### Rotating them, on a machine that already has accounts

**Connecting the new identity is not enough once accounts are imported.** `_upsert_proxy`
resolves both halves *before* storing, and the dial path reads the stored values back
verbatim, so existing `proxies` rows keep the old identity. Two steps, in order:

1. Connect the new identity on Connects → Proxy, on **every** machine.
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
them in the environment does nothing at all (`extra="ignore"`).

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
There is nothing to switch, no file to edit and no restart in the selling path.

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

That prints the environment's word and the code's defaults. To see what the app is
**actually running with** — the database's rows included, which is where an operator's
choices are — ask the settings endpoint, or read `safe_mode` off `/health`.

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
git status --porcelain                    # a .env must not appear, under any name
git check-ignore -v .env                  # must print a .gitignore rule
```

The suite reads no file either — nothing does — and every test gets a data folder of its own
(`tests/conftest.py`), with what Site Settings holds forgotten between tests, so a test that
asserts behaviour *without* a setting cannot be answered by another test's choice or by the
machine it runs on.

---

## Not the app's: the MCP server's four

`python -m app.mcp` (**D110**, [`MCP.md`](MCP.md)) is a program of its own, started by an MCP
client, and it reads four variables: `TGSELL_API_KEY`, `TGSELL_URL`, `TGSELL_MCP_TOOLS` and
`TGSELL_MCP_ALLOW_ASK`. They are set in the MCP client's settings, the app never reads them,
and they are not among the settings counted above.

## Related

| Document | What it adds |
|---|---|
| [`DECISIONS.md`](DECISIONS.md) → **D101** | Why there is no `.env`, what replaced it, and what a file that is still in the folder is told. |
| [`kookeey/ACCOUNT_CONFIGURATION.md`](kookeey/ACCOUNT_CONFIGURATION.md) | The live kookeey account: plan, gateway, where each value sits in the UI. |
| [`kookeey/SECURITY.md`](kookeey/SECURITY.md) | What is secret, the known git exposure, rotation, masking rules. |
| [`kookeey/PROJECT_INTEGRATION.md`](kookeey/PROJECT_INTEGRATION.md) | Every file in this codebase that knows kookeey exists. |
| [`kookeey/TROUBLESHOOTING.md`](kookeey/TROUBLESHOOTING.md) | Symptom → cause → fix, starting with every exit failing at once. |
| [`SECURITY.md`](SECURITY.md) | The application's own threat model, vault design and audit trail. |
| [`OPERATIONS.md`](OPERATIONS.md) | The runbook, including the reset procedure and the vault-key pairing rule. |
