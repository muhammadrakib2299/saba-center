# Security

The asset is a directory of Telegram credentials. Anyone who copies it owns every account in
it, and the theft is undetectable from inside Telegram. That sets the priorities — not a
generic checklist.

---

## 1. Threat model

| # | Threat | Likelihood | Impact | Primary control |
| --- | -------- | :----------: | :------: | ----------------- |
| **T1** | Malware or another local process reads the vault | Medium | **Total** | Encrypted secrets, restrictive ACLs, no plaintext secret outside the vault, encrypted backups |
| **T2** | Accidental destruction by misclassification | **High** | Per account, permanent | Rules versioning, confirm token, danger report, review queue, safe mode (§5) |
| **T3** | A buyer bot or price channel is impersonated after a handle change | Low | High — codes handed to an attacker; poisoned prices | Pinned peer and channel ids; a mismatch aborts the run (**D9**, **D22**) |
| **T4** | Secrets leak into logs, exports, screenshots, error responses | **High** | Medium–High | Redaction layer, log scrubber, masked phones, no external error reporting |
| **T5** | A web page in the operator's browser reaches `127.0.0.1` (CSRF / DNS rebinding) | Medium | High — it could start a live run | Cookie auth + `SameSite=Strict` + custom header + `Host` validation |
| **T6** | A backup or archive leaves the machine unencrypted | Medium | **Total** | Encrypt before writing; never plaintext outside the vault |
| **T7** | Supply chain: a malicious dependency update | Low | **Total** | **Partly implemented.** Every dependency is pinned to an exact version; `pip-audit --strict` and `npm audit --omit=dev --audit-level=high` are **blocking** CI steps since 2026-11-01, and Dependabot proposes grouped weekly bumps that only merge green (the 2026-11-08 groups were also run locally before merging) — but there is no lockfile on the Python side, no hashes and no vendored wheel, all three of which this row once claimed. A version pin trusts PyPI to keep serving the same artefact |
| **T8** | Physical theft of the machine | Low | **Total** | BitLocker + a vault key that needs the passphrase |
| **T9** | Coercion, or compromise at Telegram's end | Low | Business-ending | Out of scope technically; keep the exposure window short — sell stock rather than hoard it (**M9**) |
| **T10** | A buyer credential leaks (plaintext note, log, screenshot) | **Happened** — the TG-Lion key (**N8**) | Buyer-account takeover, balance theft | The app holds no buyer API keys at all (**D25**); anything that must persist is encrypted and write-only, logs are scrubbed, `/*.txt` gitignored — **and the exposed key rotated** |
| **T11** | A buyer's host is hostile, compromised, or DNS-hijacked | Low | Medium — leaked key, poisoned prices | TLS with verification, a pinned base URL per buyer, prices as advice only (**D18**), no credential sent to any other host |
| **T12** | The mini app's `initData` is captured or replayed | Low | Buyer-account access | Never persisted, short-lived, used only against that buyer's origin; the capture in **[Q13]** is done deliberately and once |
| **T13** | Counterparty risk — a buyer vanishes holding *pending* money, or attacks a rival | Medium (**V9**) | Financial | Exposure limit per buyer, pending-age alerts, reconciliation against the buyer's own figures (**D24**) |

**T1, T2 and T4 dominate.** Everything below is proportionate to those.

## 2. What counts as a secret

| Secret | Where it lives | Rule |
| -------- | ---------------- | ------ |
| Auth key (`.session`, `credential.enc`) | Vault only | Never leaves the machine, never in a response, log, or unencrypted backup |
| `api_hash` | `accounts.api_hash_enc` | Encrypted. Decrypted for the gateway, or on an explicit `POST …/reveal/api_hash` that is audited — never a field on the account detail (§4) |
| 2FA cloud password | `accounts.twofa_password_enc` | Encrypted. Sent to a buyer only when that buyer requires it and the operator configured it; readable back only through the same audited reveal (§4) |
| Proxy credentials | `proxies.password_enc` | Encrypted; only host and port are ever displayed |
| Mini-app credentials (NewOne) | Memory, or `buyers.mini_app_secret_enc` if one must persist | Encrypted; sent only to that buyer's own origin over TLS; never in a log, an error, or a stored URL (**T10**) |
| Mini-app `initData` | Memory only | Short-lived, never persisted, never logged |
| Seller sessions | Outside the account vault | A separate path, so no inventory-wide operation can touch them |
| Sign-in passwords | `users.password_hash` | **argon2id**, per-hash salt, re-hashed on verify when the parameters move. Never in a response, a log or an audit payload; the policy refuses short ones and ones containing the person's own name or address |
| A person's TOTP secret and recovery hashes (until D115) | `users.twofa_enc` | No longer written or read: the second factor is the Saba MoBeLa account's, checked by the Saba Center gateway. A row enrolled before keeps its sealed blob, which nothing opens |
| The gateway's refresh token | `users.center_refresh_enc` | Sealed with the vault key under AAD `users:center_refresh:<id>`, readable only while the vault is open; the access token is in memory only (**D115**) |
| A kept sign-in's token (**D208**) | The app window's own cookie, `tgsell_kept` (`HttpOnly`, `SameSite=Strict`, `Path=/api/v1/auth`, 30 days) | Never stored here: `kept_sign_ins` holds its SHA-256, and the vault's key wrapped under the token **and this PC's pepper** (`secrets.seal_for_a_kept_sign_in`, AAD `vault-key:kept-sign-in`). Neither half opens anything without the other |
| Login codes (seller and account OTPs) | Memory only (`services/login_codes`, 5 min) | Never persisted, redacted in transcripts. **True of the automated path since §83 and false of the manual one until 2026-09-01** (§86): a worker handler's return value *becomes* `tasks.result`, a JSON column on disk served by `GET /tasks/{id}` and purged by nothing, and `_read_login_code` returned the digits — so every code ever read for a hand-sale was recoverable from `app.db` for ever. Now the result says `code_available` and nothing more, `POST …/login-code/reveal` takes it **once** and audits the digit *count*, and migration `c7d1e93a5b28` scrubbed the history. Another **N24**: a stated control this file asserted and the code did not implement |
| The vault **pepper** | OS keyring (DPAPI on Windows), created on first use | Machine-bound, and mixed into the *first* of the key's two wraps. **It no longer makes a copied `app.db` useless elsewhere**: since §186 every key also carries a *recovery* wrap under the passphrase alone, so that a backup can be opened on a replacement PC, and since 2026-11-12 (**D100**) a key minted before §186 gains that wrap the next time the vault is opened. A copied database, or a copied backup set, is as strong as the passphrase (Argon2id, 64 MiB, 3 passes) and no stronger. Falls back to a constant where no keyring exists (headless CI) |
| The vault **key** (DEK) | `settings.vault.key`, **wrapped** — in the database | Unwrapped at unlock with passphrase + pepper; process memory only, dropped on lock. **It is in `app.db`, not the keyring** — this row said "OS keyring" until 2026-09-01, which is precisely the belief that makes the database look disposable. Delete `app.db` and every `credential.enc` in the vault loses the copy of the key the app reads. The backups no longer go with it: since 2026-11-12 the same wrapped key is written **beside each backup set** as `key-<stamp>.json` (**D100**, §9), which is what a restore opens them with ([`DATABASE.md §3.20`](DATABASE.md), [`OPERATIONS.md §5`](OPERATIONS.md)) |

Phone numbers are not secrets, but they are the identity of the asset: masked by default in
the UI and exports, revealed deliberately.

## 3. Secrets at rest

```
passphrase ──(Argon2id)──► KEK ──unwraps──► DEK (AES-256-GCM, random per install)
                                   ├─► accounts.api_hash_enc, twofa_password_enc
                                   ├─► proxies.password_enc
                                   ├─► buyers.mini_app_secret_enc (if any)
                                   └─► vault/accounts/<phone>/credential.enc
```

- **Each person's own password opens the DEK** (**D112**, 2026-11-12). The DEK is wrapped
  once more for every person who can sign in, under their password plus the machine pepper —
  what a sign-in opens — and, for an owner, under the password alone, which is what opens a
  backup on a replacement PC. The copies are in the same `vault.key` row, so a backup's key
  file carries them. A copy records the person's `password_changed_at`; a password changed
  where the vault was shut (a reset from a terminal) leaves it behind, and that person's next
  sign-in asks for the recovery key once.
- **The passphrase is the recovery key.** A new installation's is made by the app — thirty
  characters from an unambiguous alphabet, about 145 bits — shown once, and asked for only
  when no password can open the vault. An installation made before keeps the passphrase it
  chose. Lose both every password and the recovery key and the vault is lost: there is no
  reset, by design.
- **A sign-in stopped at the vault step is told whose sign-in opens the vault** (2026-11-18,
  `auth.who_can_open_the_vault`). A person the sign-in server has accepted, whose own copy
  cannot open a shut vault, was asked for the recovery key and told nothing else — and the
  second person on the server had never been given it. They are now told the *names* of the
  people who hold a copy made under their present password, so they know whom to ask.
  **What is disclosed, and to whom:** a full name, or the part of an address before the `@`
  where there is none, of colleagues on the same installation; to the holder of a waiting
  sign-in only, which is an id made within the last half hour for somebody who has
  passed the password, the authenticator code and the project switch. Never an address,
  never to a browser without that id, and so never to a stranger at a server's public
  address (**D125**'s masking of `unlocked` and `sessions` is as it was). It does not say
  whether the vault is open, and it changes nothing about what opens it.
- **An owner can have a new recovery key made** (**D127**, 2026-11-18). Signed in, with
  their own password in the request, while the vault is open: the DEK is wrapped under a
  new recovery key in place of the old one, in both halves, and the new key is in that one
  answer (`no-store`) and nowhere else. The DEK and every person's copy are untouched.
  Owner-only by `safety.override`; never a program's key; refused behind a locked screen.
  The audit trail says that it was done and by whom, and never holds a key. **Its limit:**
  the DEK is the same, so the old recovery key still opens an *older copy* of the wrapped
  key, and what that yields decrypts today's data. **On this PC none is left** (**D245**,
  2026-11-25): once the new key is saved, every key file of this installation in the backup
  folders it has used, the one in use and every one chosen or written to before, is
  brought under it (each person's copy in it kept as it was, so a set still opens with the
  password of its day; a key file is proved this installation's with the live data key first,
  and another installation's is left as it was), and so is the vault's row in the copy an
  update keeps of the database (`data\app.pre-<revision>.db`, D241, removed at the first start once two weeks have passed, §9); a folder or copy that
  cannot be reached is named in the answer, and the
  database file is rebuilt (`VACUUM`) so the row as it stood is not in its free space. That
  waits two seconds for another writer, or for a read that still holds the old pages, and is
  then left: the answer says so (`old_row_wiped`),
  and the dialog asks for a new key again when nothing is running. A copy
  taken off the PC before — the backup folder on a USB stick, a copied data folder — is out of
  reach: a recovery key that leaked *together with* such a copy is not made harmless by this;
  only a re-key of the vault is, and the dialog says so.
- **A server may keep a copy of the DEK under its own pepper** (**D129**, 2026-11-18;
  `TGSELL_SERVER_OPENS_VAULT`, off unless set, refused on a PC, **on for the hosted copy** by
  the owner's decision). While the vault is open the DEK is wrapped once more, AES-256-GCM
  under an Argon2id key derived from `TGSELL_PEPPER` and nothing in the data folder, in its
  own row (`settings[vault.server_copy]`, not in `vault.key`, so a backup's key file does not
  carry it). A shut vault is opened with it only for a person the sign-in server has just
  vouched for and this installation lets in — the form after password, code and switch, or a
  hand-off after its exchange (**D128**) — and audited as `vault.unlocked` by `server` *for*
  that person. **What it costs:** whoever holds both the data folder and the server's
  environment file opens the vault without anybody's password. Off, no copy is written and
  one found at start is removed. The vault still shuts with the last session.
- The DEK is held for the process lifetime once opened; a locked app reads nothing sensitive
  and starts no run.
- Each ciphertext carries its own nonce and an AAD of `(table, row id, column)`, so a
  ciphertext cannot be moved between rows.
- **The `.session` files stay plaintext on disk** — Telethon must open them, and decrypt-to-temp
  leaves plaintext in more places than it removes. Compensating controls: directory ACL, disk
  encryption, and an encrypted `credential.enc`. A stated trade-off, not an oversight.
- Key rotation is a documented, transactional operation with a backup taken first.

## 4. Access control

- Bind to `127.0.0.1`. The app refuses any other binding without an explicit flag plus TLS.
- Session cookie: `HttpOnly`, `SameSite=Strict`, `Path=/api`, rotated on unlock.
- Mutating requests require `X-Requested-With: tg-sell` and a localhost `Host`.
- Auto-lock after **60 minutes idle by default**, settable 5–1440 from Site Settings
  (`session_ttl_minutes`) and read live at every cookie mint and renewal. An unattended
  unlocked app is an unattended vault.
- **Site Settings is an allow-list, and that is an access-control decision.** Thirty-four keys
  have a definition and therefore a route (`services/app_settings.DEFINITIONS`; it was ten
  when this was written) — `safe_mode`, `otp_submit_delay_seconds`,
  `verification_stale_days`, `session_ttl_minutes`, `login_max_failures`,
  `login_lockout_minutes`, `login_history_days`, `backup_daily_enabled`, `backup_keep`,
  `retention_days` among them. A key with no definition — the kookeey master password, the
  passphrase — is a **404, not a redaction**: there is nothing to address. Every change is
  audited in the same transaction as the write.
- **There is no `.env`** (**D101**). A settings file was a second, unaudited way to change
  what the app does, readable by anything on the disk, holding the proxy account's password
  in the plain. Nothing reads one now. One left in the project folder is said at every start
  and on the bell by the names in it — and its password is still on the disk until the
  operator deletes the file.
- **The backup folder is the owner's to move** (`owner_only`, checked against
  `safety.override`). It is where a copy of every credential is written; `settings.manage`
  alone cannot point it at another folder. A folder is made and written to once before it
  is accepted, so the app can be made to create a directory and an empty file wherever the
  owner says — and nowhere a person without that right says.
- **A session names a person** (2026-09-05, **D55**). The passphrase — the recovery key since
  D112 — keeps one job, unwrapping the data key, and a person signs in as themselves: since
  **D115** with their Saba MoBeLa account (below).
  Three roles (`owner · admin · member`) and named grants on top, resolved from
  `services/permissions.py`; every consequential route carries `require_permission(...)` and
  refuses with a 403 whatever the browser drew. Owner-only keys — granting permissions,
  managing admins, turning a protection off — cannot be given to anyone. Nobody edits their
  own standing; the last active owner cannot be removed; a deactivation ends the person's
  sessions on their very next request, because the session is checked against the row every
  time.
- **The password and the second factor are the Saba MoBeLa account's** (2026-11-12, **D115**).
  `/auth/login` sends the email, password and authenticator code to the Saba Center gateway
  (`TGSELL_CENTER_URL`, HTTPS unless it is this PC), directly — no proxy from the environment
  is given the password, and no redirect is followed with it. The gateway checks the password,
  the code (each once) and the project switch for this app (key `tg_sell`); a team manager turns that off on the
  website. There is no sign-up, claim or second factor of this app's own, and no setting of
  the app turns the gateway off (local mode, below, is `start.bat`'s and not a setting). The gateway's refresh token is sealed with the vault key on the
  person's row, its access token held in memory only. **Offline:** with the gateway
  unreachable, a person it has signed in here before may sign in for seven days after it last
  answered for them, on the password it last accepted, with no code — the operator's bound.
  A code is not asked there, nor in local mode, and nowhere else.
- **Local mode: a PC started from source checks its own sign-ins while the gateway does not
  answer** (**D261**, 2026-12-22, the day the gateway's server was closed). `start.bat` passes
  the word (`serve --local`); the app asks the gateway once as it starts — one anonymous request
  for its public keys — and, with no answer, plays the gateway's part of a sign-in itself, in
  its own process. No port is opened for it, and the lockout, the vault, the PIN and the audit
  trail (`via: local_mode`) are what they were. It happens by itself only where the gateway has
  vouched for nobody on that PC: the first person there chooses an email and a password, under
  the app's password rule, and becomes its owner. `start.bat local` asks for it on any PC: then
  whoever is on that PC's list signs in on the password it last knew. Nobody is added either way.
  **What is given up, in the open:** the code — the website holds its secret — and, under
  `start.bat local`, the seven days and the team manager's switch as well, for as long as the
  gateway is silent, a pulled cable included. It is kept to the one place where whoever sits at
  the PC can already change the code that checks: never the installed app, the packed program or
  a server. A gateway that answers is always the one that checks; the offline days above are
  still counted from its own last answer; and a sign-in kept in local mode ends when it is back.
- **The form asks for the password first and the code second** (**D207**, 2026-11-23). A
  sign-in sent with no code is the first half: the gateway checks the password, through the same
  throttles, and answers that the code is next; nothing is signed in, written down, counted or
  held between the two requests, and the second one is a whole sign-in with all three. It tells
  nobody more than a full sign-in already did — a wrong password was always `INVALID_CREDENTIALS`
  and a wrong code always its own answer — and the project switch is still told only after both.
- **Keep me signed in** (**D208**, 2026-11-23, a PC's only). A ticked sign-in leaves a cookie
  and a row (§2); after the app is closed the same person comes back with their PIN or their
  password, at `/auth/resume`: the secret is checked before anything opens, five wrong tries end
  the kept sign-in (counted on its row, never against the name), the vault opens with the kept
  copy, and **the gateway is asked again** before a session is made — its *no* ends the kept
  sign-in and everything of the person's here, and its silence is the seven offline days and
  no more. Sign out, *Lock the vault*, *Sign out everywhere else*, a deactivation and a deletion
  each end it; a sign-in made without the gateway is never kept. **The trade, in the open:**
  until now only somebody's password opened the vault; now whoever can use this Windows account
  — its files, its keyring and the window's cookie store together — can too, without the
  password, for up to 30 days. The PIN guards the keyboard, not the copy. Asked for by a tick
  that is off until a person ticks it (the form then remembers the choice, never a secret).
- **On a server, the website may vouch instead of the form** (**D128**, 2026-11-18). Somebody
  signed in at `sabamobela.com` is sent to the gateway's `authorize` and comes back with a code
  that this app's server exchanges, once, for the same tokens the form gets. An
  authorization-code flow with PKCE: the `state` rides in a cookie of its own (`HttpOnly`,
  `Secure`, `SameSite=Lax`, the hand-off's path only, five minutes) and is spent on first use;
  the verifier never leaves the process (only its SHA-256 goes out); the exchange is never
  retried, because the gateway revokes the session of a code shown twice; no address is made
  of anything a caller sent. Every answer is `no-store` and `no-referrer`, every failure the
  gate with a reason from a closed list, and a code or verifier is never written to the log,
  the audit trail or the sign-in history. The address lockout of D125 counts both doors
  together. **What it does not do:** know a password. A person it makes has none here (their
  copy of the vault key and their PIN wait for one sign-in on the form, and what asks for a
  password says so), and it makes no vault. A shut vault it opens only where D129's switch
  is on, with the server's own copy, for the person just vouched for.
- A person signed in with a temporary password (a reset, or a password somebody else typed)
  can reach nothing but their own account page until they choose their own.
- **A program signs in with a key, and the key is bounded by the same matrix** (2026-09-10,
  **D75**). `X-API-Key` or `Authorization: Bearer`, for another project *on this machine*.
  The exemption is precise and it is the only one: a keyed request does not need
  `X-Requested-With`, because that header exists to prove a request carrying an *ambient*
  credential came from our own code, and a key is never ambient. Everything else stands, in
  this order:
  - **The loopback check runs first**, keys included. A key changes *who* may call and never
    *from where* — §193's removal of `allow_remote` is untouched, and remote access is still
    a different product rather than a header.
  - **Scopes are `services/permissions.PERMISSIONS`**, checked by the same
    `require_permission` on the same routes. A key with none is read-only because every route
    that changes something names a permission — not because of a flag that could be flipped.
  - **A key cannot mint or revoke a key**, and cannot be given an owner-only permission. The
    first is the escalation that would make a scoped credential unscoped; the second is
    because an owner-only permission is one a *person* holds and can be asked about, and a key
    is a string in somebody else's configuration file.
  - **The secret is shown once** and stored as SHA-256 of 32 random bytes — the one place in
    this app where argon2 is the wrong hash, because there is no dictionary to run against 256
    bits of entropy and 64 MiB per request would make a polling client a memory problem.
  - **Revoked first, deleted only once off** (D211), and every action is audited as `key:<name>`, resolved in the
    ASGI middleware so a program's change and a person's are tellable apart afterwards.
- Vault ACL: the operator user only, inheritance disabled, checked by `cli doctor`.
- **A stored secret is revealed on request, one at a time, and the request is written down.**
  `POST /accounts/{phone}/reveal/{api_hash|twofa_password}` returns exactly one value and
  records `account.secret_revealed` with the field name. It is a POST because it is a
  deliberate act, not a page load.

  These are the operator's own credentials on the operator's own machine, so refusing to show
  them would be theatre — the vault exists to stop *other* people reading them, and the
  operator can already read the sidecar with a text editor. What the rule buys is real
  regardless: a secret nobody asked for never crosses the wire, never appears in a response
  the browser caches, and never rides along in a list payload. The account detail carries only
  *whether* a secret exists, which is the fact the UI actually needs (**R2**).

## 5. Protecting the irreversible step

Ten layers. Nine are independently sufficient; the tenth is a baseline with a documented,
audited, per-account bypass, and it says so below:

1. **Default unknown** — no marker match, no destruction (**B9**).
2. **Fixed evaluation order**, tested (**B10**).
3. **Rules versioning** — every offer records the markers and dialogue that judged it.
4. **Danger report** before saving a marker: how many past transcripts would newly become
   `sold`.
5. **`live_runs_enabled` per buyer**, reset by any rules change (**C1**).
6. **Confirmation token** binding the run to an exact account set (**B15**).
7. **Pinned peer** — the reply must come from the configured identity (**D9**).
8. **`supports_automated_settlement`** — enabled for NewOne since **D93** (2026-10-04); manual settlement remains available.
   Turned on together with 5 by one switch since **D266** (2026-12-26), after a question that says a run
   signs the account out by itself.
9. **Sale written before logout**, then a hash-verified archive, then rollback on failure.
10a. **Other devices are signed out before a hand-over, never after** (**D57**).
    `end_other_sessions()` is destructive for the registrator's and any earlier buyer's
    session and never for our credential; it runs on the account's own connection before
    the first message of a run, with a hand-sale's reservation, or from the drawer, and is
    refused for a sold account. Audited per account (`account.sessions_ended`), gated by
    `sell.run`, and Telegram's own day-old rule is honoured by parking, not by retrying.
10. **Safe mode** makes `log_out()` raise — except inside a *defuse window* opened for one
    account, for as long as that account is being sold, by a sale the operator confirmed
    (**D48**). There is no `--safe-mode` flag: the baseline is `config.safe_mode` in the
    `settings` table, then `TGSELL_SAFE_MODE`, then `True`, and the switch is on the Site
    Settings page. Turning it *off* removes the guard altogether and is never needed to sell —
    which is the point of the window. The change is flagged `danger_off` and audited, so *who
    turned the guard off, and when* is answerable from Audits & Logs (the activity log).

    **And that audit trail is what found the next three problems** (2026-09-05, §151). It showed
    the guard switched off and back on three times in two days, once for 31 minutes during which
    five accounts were signed out with no guard on any of them. Nothing had refused a sale —
    there is not one `telegram.safe_mode` error in this installation's history. The application
    was *asking* for it: the Getting Started checklist marked its last step done only when safe
    mode was **off**, in a step whose own description read *"Safe mode stays on"*. That condition
    was a leftover from before **D48**, when the guard genuinely was a session-wide switch.

    Two more, found in the same pass and fixed with it:

    - The `log_out()` guard — item 10 above, the last lock on the one door that cannot be
      reopened — **had no test**. `FakeGateway.log_out` signed out unconditionally, so the check
      in `TelethonAccountSession` could have been deleted with a green suite. The fake now
      enforces the guard exactly as the adapter does, and refusal is asserted directly.
    - The defuse window was **90 seconds against a 300-second lease ceiling**. `settle_offer`
      carries an `account_id`, and **B23** makes `claim_one` skip a task whose account is
      already leased — so a sign-out queued while that number is being verified waits, and could
      outlive its own window. It is 360 seconds now, and a test asserts it stays above
      `worker.LEASE_SECONDS`.

## 6. Input and output handling

- All input validated by Pydantic at the edge; no raw dict reaches a service.
- SQL exclusively through SQLAlchemy with bound parameters.
- **Buyer replies and channel posts are untrusted input.** They are matched against markers,
  parsed by pure functions and stored — never evaluated, never formatted into a shell command,
  never rendered as HTML. In the UI they appear as plain text in a monospace block. A buyer
  that posts `<img onerror=…>` must be inert; **XSS via counterparty is the realistic vector
  here**, not operator input.
- A price that fails to parse never overwrites a good one (**B29**) — a poisoned or malformed
  post cannot silently re-price the stock.
- Import paths are resolved and checked to be outside the vault and inside an allowed root.
- CSV export escapes leading `=`, `+`, `-`, `@` — exports contain counterparty-authored text.
- Response models are separate types with no secret fields, enforced by a test (**I7**).

## 7. Rate limiting and abuse

Limits exist to protect *us*:

- One active run at a time; one client per account (**B23**).
- FloodWait reschedules rather than retries, with a per-run counter that pauses the run — all
  accounts share official `api_id` 6/4 (**V5**), so flood behaviour is a shared resource.
- Circuit breaker on proxy failures and consecutive `unknown` verdicts (**R5**).
- Per-buyer HTTP timeouts and no retry on non-idempotent calls.
- **Real-time polling is restricted to durable accounts.** The near-real-time price loop and
  the 5-minute status check read only through the operator's *own* connected accounts (Telegram
  Desktop `api_id` 2040). Fragile stock sessions (official `api_id` 6) are **never** polled on a
  clock — Telegram would revoke them and destroy sellable inventory — so their status stays
  event-driven, refreshed only when a run or scan already has them open (**D34**).
- Channel reads are incremental (only posts newer than the last one parsed), so a per-minute
  cadence is one small request, not a full-history replay each time (**D33**).
- **Sign-in lockout.** `login_max_failures` wrong passwords (default 5) for one name, or from
  one address, inside `login_lockout_minutes` (default 15) refuse further attempts for that
  window without checking the password — written down as their own kind of row (`locked`),
  so a brute force reads as one. The person's own lockout is stored on their row and survives
  a restart. An unknown name costs the same argon2 verify as a known one with a wrong password.
- The recovery key (the vault step, `/auth/vault`, and the command line) is limited to **5
  attempts, then a hard stop until the process is restarted** — not a backoff. Stronger than a
  delay against a local process that cannot restart the app. Wrong passwords and codes sent to
  the gateway count toward the per-name lockout above, and the gateway throttles them too.
- **The screen lock is a session state, not a screen state** (**D80**, **§217**). A PIN kept
  in `localStorage` is defeated by a reload; this one lives on the session, so `require_operator`
  refuses every route but the three that undo it, the curtain survives F5 and a second tab, and
  the shell is not even built behind it — nothing of the session's data is left in the DOM. The
  PIN is five digits, argon2id-hashed on the user row, and **never touches the vault key**: the
  process holds the data key throughout, exactly as a desktop lock leaves a decrypted disk
  alone, which is what makes five digits a defensible length. Five wrong ones end the session
  rather than the account — and, being the last session, take the vault's key with them.
  Since §217 a sign-in *ends* on that screen for anyone holding a PIN, so the account password
  is accepted there as well: whoever has it can open a session of their own at the sign-in form
  anyway, and without it a forgotten PIN would have no door at all. **What wrong tries cost is
  committed before they are refused** (2026-12-26): each is a row in the audit trail, and the
  fifth ends the session, this PC's copy of the vault's key (D218) and the sign-in the window
  was asked to keep (D208). Until then the refusal took all of it back but the session. **Its
  limit:** tries are counted on the session, so four, *Sign out* and a sign-in through the
  browser give four more (`todo.md` §56.2).
- **The two-step sign-in gives nothing away** (**§216**). `/auth/login` with no passphrase
  answers `vault_required` when the password was right and `401 auth.invalid_credentials`
  when it was not — the same pair the old single form drew with `auth.vault_locked` against
  `auth.invalid_credentials`, so the split tells an attacker nothing new. The pending id it
  hands out lives half an hour in memory, is `HttpOnly` and `SameSite=Strict`, is spent by
  the step that uses it, and opens nothing on its own: `/auth/vault` still wants the key.
  A wrong key there is counted against that name exactly as it always was. `/auth/vault`
  **verifies the key even when the vault is already open** — the KDF runs and its result is
  dropped — so a screen that asks for a secret never accepts one it did not check.

## 8. Audit

`audit_events` is append-only and written in the same transaction as the change (**I8**):
every sign-out, marker or dialogue change, price override, hold/release, run start, settings
change, key rotation and purge — with actor, before and after (redacted), and the run id.

It answers, months later: *why was this account signed out, which reply caused it, which marker
matched, which rules version was in force, which buyer identity replied, and who launched the
run?* The predecessor could answer the first of those six.

**Two of the actions it records are assertions rather than changes**, and they belong here for
that reason: `quarantine.resolved` (the operator has seen a heap of refused sessions — count,
reason and how many distinct numbers, never a filename) and `task.dismissed` (the operator
accepts that a dead task will not succeed). Both suppress a notification without changing
anything the notification was about, which is exactly the category this log exists to explain
later. `settings.update` covers the seventh: who moved the safety guard, and when.

**Every sign-in attempt is its own table** — `login_events` (**§3.29**), with the address,
the device and the reason — and the actions around people are audit rows too: `auth.login`,
`auth.login_failed`, `auth.login_locked`, `auth.logout`, `auth.password_changed`,
`auth.password_reset` (never the value), `auth.twofa_enrolled` / `_disabled`,
`user.created` / `updated` / `role_changed` / `permissions_changed` / `activated` /
`deactivated` / `deleted`, `installation.claimed`, `vault.locked`. And every row
written since 2026-09-05 carries the **name of the person** who was signed in: the literal
`operator` the services still pass means *whoever holds the session*, resolved once in
`services/audit.py` from a context set by the request middleware.

**A retired exit still holds a secret.** `proxies.retired_at` takes a row out of service — it
is not swept, not counted and not listed — but the row stays, because it holds a sealed
`password_enc` and is named by offers and by history. Retention and key-rotation reasoning has
to include rows that no screen shows any more.

## 9. Backups

- Hourly `VACUUM INTO` for the database plus an archive of the vault (`backup_interval_seconds`).
- **Encrypted before writing**, with the vault's own data key (AES-256-GCM), because an
  unencrypted backup is a second, less-guarded copy of every credential (**T6**). For a
  while this was a claim rather than a control: `backup.py` wrote a plain zip holding every
  live `.session`, openable with no password. It now encrypts both artefacts and shreds the
  plaintext intermediates — all of each, where it overwrote the first mebibyte — and makes
  them under `data/backup-scratch`, not the system's temporary folder.
- **A backup therefore needs the vault unlocked.** A scheduled backup while the app is
  locked is skipped and reported — never silently downgraded to plaintext.
- **The key that opens a backup is written beside it** (**D100**, review W1). A set is three
  files: the two encrypted artefacts and `key-<stamp>.json`, the vault's data key **wrapped**
  by the passphrase — the same JSON as the `vault.key` row in `app.db`. Before 2026-11-12 the
  only stored copy of that key was that row, so the backup of the database could be opened
  only by the database, and a dead disk left every `.enc` unopenable.
- **What the key file costs, stated rather than hidden.** A backup folder taken off the
  machine used to be enough for nothing: ciphertext, and no key in any form. It is now enough
  to *try passphrases against*, offline, at the attacker's pace — exactly what a copied
  `app.db` has allowed since §186. Nothing in the folder opens without the passphrase; the
  passphrase is all that stands between the folder and every session in it. **Since D112 an
  owner's password opens it too**, so the folder is as strong as the weakest owner's password
  (ten characters at least, a letter and a digit, Argon2id per guess) — the price of a backup
  that opens with what the owner already knows. So: a second
  disk, a USB stick or another PC holding a set is guarded as the PC is guarded; the
  passphrase is long; and it is written down somewhere that is not the PC, because there is
  no reset. Rejected: leaving the key out of the folder (the review's finding — a backup
  nobody can open), and wrapping the key file under a *second* secret (one more thing to
  lose on the day the first is needed).
- **A file has its name only once it has been opened again.** Each is written under a
  temporary name, forced to the disk, read back and proved — an artefact is decrypted under
  the name it is about to take — and renamed last. A power cut, a full disk or a short write
  leaves a `.part` that the next backup sweeps, never a `.enc` a restore would trust. This
  proves that the file the operating system holds opens; it is not a scan of the medium.
- **Restoring is a command, not a paragraph:** `tgsell backup --restore <file>`. It reads the
  key from the key file beside the backup and never from the database: no database is
  opened, created or migrated, and no key is ever minted by it. A backup that cannot be
  restored is a hypothesis, and encryption without a tested decrypt path is a one-way door
  of its own — which, until this was fixed, it was.
- **A backup that stops arriving is on the bell**, not only an ageing date on a panel:
  older than three intervals, none at all, folder not there, disk nearly full
  (`services/notifications._backups`).
- The newest 72 sets are kept (`backup_keep`), each whole: the database, the archive and the
  key file of one backup are pruned together. A weekly tier is **not** implemented. The
  restore is drilled quarterly (OPERATIONS §5).
- **The copy an update keeps is not a backup, and it is plain** (**D241**). Before an update's
  migrations a PC writes `data\app.pre-<revision>.db`, the database as plain as `app.db` beside
  it and guarded as it is, to go back to if they fail or do the wrong thing. It keeps what is
  deleted after it is taken, a migration's scrubbing among it, and each person's copy of the
  vault's key as it stood, which a password since removed from the vault still opens. So it is
  kept and then removed at the first start of the app once two weeks have passed (or overwritten when
  a new update snapshot is written at the same revision), going as plaintext intermediates go:
  overwritten, all of it, then deleted. A new recovery key brings
  its row under the new key (**D245**, §3) and keeps the time it was taken.
- **The folder can be a second disk** (`TGSELL_BACKUPS_DIR`). On the disk it copies, a
  backup covers a deleted row and a corrupted file and nothing else.
- `Privious_AC` (451 pairs) stays **out of the working tree**, encrypted and offline (**R6**,
  **[Q7]**). It is the largest single concentration of credentials in the operation and it
  earns nothing where it sits.

## 10. Dependencies

- Exact version pins in `requirements.txt` and the two `package-lock.json` files. **No
  hash-pinned lockfile on the Python side** — that is the gap in **T7**, stated rather than
  implied. Since 2026-11-01 `pip-audit --strict` and `npm audit --omit=dev --audit-level=high`
  are **blocking** steps in `ci.yml` (the Python one found nine advisories the day it was made
  able to fail), and Dependabot opens grouped weekly pull requests for pip, the web app, the
  desktop wrapper and the Actions themselves; the gate decides. The 2026-11-08 groups (Python,
  web — Vite 8, TypeScript 7 — and Electron 45) were additionally run on this machine before
  the operator merged them. `desktop/`'s own `npm audit` is not in CI and still carries
  electron-builder advisories (`docs/TODO.md`).
- **Telethon is pinned; it is not vendored.** The GitHub mirror is archived with a notice
  that it may be deleted and the project now lives on Codeberg, so depending on a URL you do
  not control is a real risk with a trivial fix — and the fix has not been applied. This bullet
  claimed it had been.
- Frontend dependencies are few and mostly hand-rolled — seven runtime packages, and the
  table, charts, toasts and dialogs are this project's own code — so an audit is possible.
  See TECHNOLOGY.md §3, which named eight libraries that were never installed.

## 11. Deliberately not done

| Not done | Why |
| ---------- | ----- |
| Sentry or any hosted error tracking | Traces here contain phone numbers, paths and buyer replies (**T4**) |
| Cloud sync / remote backup by default | Same reason; an operator who wants off-site gets an encrypted archive and moves it themselves |
| App-level full-disk encryption | The OS does it better; the app encrypts the secrets it can, and says so |
| A second factor of this app's own | Since **D115** the sign-in *is* the Saba MoBeLa account's, checked by the Saba Center gateway with its authenticator code. The local TOTP the app had (RFC 6238, sealed on the person's row) is no longer asked for or offered |
| An email transport (invitations, password-reset links) | Nothing here sends mail, and a loopback desktop tool should not start. People and passwords are the website's (**D115**): it invites, resets and switches people off |
| A generic CRUD permission grid | Twenty-two keys named after this application's own verbs — sell, import, reveal, AI (`ai.use`, `ai.manage`), Hub (`hub.read`, `hub.manage`), turn the guard off — roles that bundle them, and grants on top. |
| Headless-browser automation of the mini app | More attack surface and more fragility than `requestWebView` + `httpx` (**D20**) |
| Anti-detection or fingerprint work | Out of scope by design — this app starts at a finished account |

## What §226 added, and what it deliberately did not

**Security headers on every response.** The loopback guard stops another *origin* reaching this
API. It cannot stop a script already running **inside** the page — a compromised dependency in
the bundle — from doing whatever the page can do, and this page can see decrypted account data.
The policy is as tight as an app with no third-party anything can be:

```
default-src 'self'; connect-src 'self'; img-src 'self' data:;
style-src 'self' 'unsafe-inline'; font-src 'self' data:; script-src 'self';
object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'
```

`connect-src 'self'` is the half that matters for exfiltration: an injected script cannot
*send* anywhere. `style-src` allows inline because Vite emits inline styles; `script-src` does
not get the same licence. Sent alongside `nosniff`, `no-referrer`, `X-Frame-Options: DENY` and
the two cross-origin isolation headers.

The middleware is registered **last**, so it is outermost and decorates the `403` the loopback
guard short-circuits with — a refusal is still a response a browser renders. The first draft had
it inside the guard, and a test caught it.

**No HSTS, on purpose.** This app is HTTP on `127.0.0.1` by design. An HSTS header would pin a
hostname the operator may also use for something else, for no threat it reduces here. It becomes
mandatory the moment any of this is reachable off-box — see `docs/ASSESSMENT.md` §1, S6.

**A rate limit on API keys, not on the browser.** A token bucket — 120 requests a minute, burst
40, per key, in process. It is not a defence against a person: there is no remote caller, and
nobody types that fast. It guards the one credential that belongs to a **program**, because a
buggy or hostile script holding even a read-only key can run Inventory's leading-wildcard scan
in a loop against a single-writer SQLite file and starve the worker mid-sale. A bucket rather
than a fixed window, because a fixed window lets a client spend its whole minute in the first
second and then sit refused for fifty-nine — which looks broken rather than throttled.

**Logs are rolled, and were already scrubbed.** `app.jsonl` and `run.logs` rotate at 32 MB × 5.
Neither was rotated at all before, and both had passed 6 MB in eight days. The scrubbing was
already right and is worth restating: `infra/logging.scrub` redacts a named set of secret keys
and masks phone numbers in every string it writes: ten to fifteen digits together, whatever
stands beside them, and a number written with spaces after its `+` (since 2026-12-26). One
written with spaces and no `+` is not known for a number.

**Backups are hourly and encrypted.** The recovery point was 24 hours, on a database that is a
money ledger; the WAL is no help because it is on the same disk. `backup_keep` rose to 72 so the
shorter interval did not buy recency at the cost of depth.

## 12. Hosted Server Boundary, Hub Security, Desktop Hardening & Self-Update (`2026-11-29`)

- **Reverse tunnels removed (D219):** `tunnel.bat` and Cloudflare/ngrok tunnels on desktop PCs were removed in D219 (`deps.py` restricts local desktop traffic strictly to `127.0.0.1`). Partner/partner-keyed account deliveries go over HTTPS to `https://center.sabamobela.com` (`TGSELL_PUBLIC_URL` + `TGSELL_TRUSTED_PROXY`, `imports.run` keys tied to a client tenant under D234) and hand off sealed into `app/hub/` (`hub_handoff`).
- **Browser sign-in (`D210`) & Desktop key binding (`D186`):** Installed PCs sign in via `sabamobela.com` using PKCE + DPoP hardware-less key binding; proof freshness tracks server clock skew (`D218`).
- **Hub security (`app/hub/`, D199–D235 + `h014`):** Multi-tenant PostgreSQL 18 with Row-Level Security enforced for non-superuser/non-BYPASSRLS role `saba_hub_app` (`app/hub/grants.py`); Ed25519 JWKS + DPoP replay prevention (`proof_ids`); isolated internal `hub-staff` (signed dashboard assertions, unreachable from proxy edge); no-egress `hub-worker` holding `intake_private_key`, `master_key`, and `blind_key`; cross-computer `offer_marks` (`h014`) keyed by `SABA_HUB_OFFER_KEY` (or domain-separated from `SABA_HUB_SIGNING_KEY`) so `blind_key` never touches the edge container; hash-chained `events` + daily `chain_anchors`; and tenant/installation kill switches.
- **AI & Remote MCP (`D221`, `D233`, server-only):** Anthropic/Gemini provider keys are sealed at rest and redacted in responses; `/api/v1/mcp` accepts bearer API keys only, rejects session cookies and cross-site browser origins, and masks sensitive account numbers.
- **Desktop packaging & D247 self-update (`desktop/`, `client-desktop/`, D225, D240, D247):** Both Electron wrappers flip Electron fuses (`@electron/fuses`), strip `--remote-debugging-*`, and disable `devTools`; `client-desktop/` seals local installation keys with Windows DPAPI `safeStorage`; `Saba Center` (`0.2.3+`) verifies SHA-256 digests in the server and re-verifies independently in `desktop/update.cjs` before running silent upgrades.

## 13. Account Lab — a real Telegram, only through the account's exit

*2026-10-20, the Account Lab review (`docs/TODO.md`, T1–T5).*

- **The exit is the account's own, as every dial reads it** (`proxies.current_exit`). The GUI and
  *Live OTP* used to read different sources — one sign-in from two IPs after any change of exit.
- **Loopback, CONNECT-only, credential-free.** Telegram is handed `127.0.0.1:<port>`; the exit's
  username and password stay in the server (**I7**). No exit, no bridge — never a direct dial.
  Android reaches it through `adb reverse`, not the LAN.
- **A port is never handed to another account** — not even one an account has moved off (kept as
  `retired` in `data/tglab/bridges.json`). A port saved in one account's Telegram, served with
  another account's exit, would carry that Telegram out through the wrong exit. The record failing
  to read stops Account Lab rather than guess.
- **No launch around the exit.** The shared Portable profile, the operator's own Telegram Desktop,
  Android's *open blank* and the mock Web panel are gone; a Portable launch always takes the
  account's own profile.
- ***Close* ends only this account's Telegram** — matched by its `-workdir` — and cuts the
  connections on its bridges.
- **The clipboard route** (`POST /tglab/clipboard`) needs an operator session, takes at most 256
  characters, and never logs what it writes. It exists because a page in the background cannot write
  the clipboard; the server is on the operator's own machine.
- ***Live OTP* from Account Lab takes only codes newer than the click** (`fresh_only`): an older code in
  the chat belongs to another sign-in.
- **Known limits** (`docs/TODO.md`): a brand-new Portable profile talks to Telegram directly for a
  moment before its proxy prompt (no account is signed in yet; a firewall rule would close it — needs
  Administrator, the operator's call); Android's Telegram keeps one proxy for all accounts on a
  device.

## 14. Tools downloaded on a new PC

*2026-10-20 — `app/server/tools_setup.py`, run by `start.bat` before the server starts.*

- **From the maker, over HTTPS, checked before use.** Telegram Portable — `Telegram.exe` validly signed
  by *Telegram FZ-LLC*; ADB — `adb.exe` by *Google LLC*; scrcpy — the
  release's own SHA-256; Chromium — Google's storage's own MD5; the APK — its manifest. A check that
  fails leaves nothing in place, and an installer that fails one is deleted, never run.
- **An archive that would write outside its folder is refused** (absolute paths, drive letters, `..`).
- **A download that stops short never looks finished**: it is written to `*.part` and renamed only when
  every announced byte arrived.
- **No tool asks for Administrator.** The one installer that did — the Android emulator's, run
  through `runas` and gated on *Administrator Privilege* — left with LDPlayer on 2026-11-09. Every
  remaining tool is unpacked into the project's own folder under the operator's own rights, and
  nothing goes around UAC.
