# API

REST over `/api/v1`, with a server-sent event stream (`GET /events`, §7) the screens refetch
on; they poll only as the fallback. It is served in two places from the same code: on each
team member's PC at `http://127.0.0.1:8765/api/v1` (the desktop app), and on the server at
`https://center.sabamobela.com/api/v1` (D219), where the Windows-only parts and, since D260,
selling are refused (`server.pc_only`) and the site's own parts (API keys, the hub's pages) live.
The reference for either is its own `/api/docs`.

---

## 1. Conventions

| Rule | Detail |
|------|--------|
| Naming | Plural resource nouns, `snake_case` JSON. Verbs only for real actions (`/runs/{id}/stop`). |
| Methods | `GET` read · `POST` create/action · `PATCH` partial update · `DELETE` only for configuration rows. **Accounts are never DELETEd** — they are quarantined or purged by policy. |
| Lists | `{ "items": [...], "page": 1, "page_size": 50, "total": 107 }`. Single resources bare. |
| Pagination | `?page=&page_size=` (max 200). The UI is a table with a count. |
| Filtering | Explicit named parameters, repeatable for OR (`?country=th&country=br`). No filter DSL. |
| Sorting | `?sort=-last_verified_at`, whitelisted fields only; an unknown key falls back to the endpoint's default rather than erroring. |
| Time | ISO-8601 UTC with `Z`. The UI localises. |
| Money | Integer cents plus currency, always. **No floats anywhere in the API** (**B12**). |
| Phones | `phone` is E.164 digits without `+`; `phone_masked` (`90537…445`) accompanies it and is what the UI shows by default. |
| Idempotency | **`Idempotency-Key`, optional, on every route that changes something behind a sign-in** (**D107**, 2026-11-12). A caller names its request — a UUID is usual; 1–200 printable characters — and for a day the same name on the same request is **not carried out again**: the first answer comes back with `Idempotency-Replayed: true`. The same name on a different request (method, path, query or body) is `422 idempotency.key_reused`; a second copy arriving while the first still runs is `409 idempotency.in_progress`; a request that failed changed nothing and leaves its name free; a change that was made but whose answer was not kept is `409 idempotency.answer_not_kept` — never done twice. An answer sent `Cache-Control: no-store` (a new recovery key, a conversation) is never kept. Names are the caller's own (per key, per person). A read ignores the header. *This row used to say the header was required on two routes; nothing read it.* |
| An answer is true when it arrives | **What a request changed is committed before its answer is sent** (**D126**, 2026-11-18). A `202` that names a task can be followed at once by `GET /tasks/{id}`; a `201` by a read of what it made. Until then the commit came a moment after the answer, and the first question about a new task could be answered `404 resource.not_found`. A commit that fails is the request's own error (`500 internal.error`), not a success followed by nothing. |
| Versioning | `/api/v1` from day one. |

## 2. Authentication

Two credentials, two jobs. The **vault passphrase** unwraps the data key for the process —
it is the access key to the machine's secrets and it stays exactly that
([`SECURITY.md`](SECURITY.md#3-secrets-at-rest)). A **person** signs in with their username
or email and their own password, and that is what a session names.

> **On screen it is called the recovery key** (**D112**; on every screen since the vault
> review's A7, 2026-11-25 — My account, Activity and the lock dialog still said *vault key*).
> The wire does not: the field is `passphrase`, the `login_events` reason is `bad_passphrase`,
> the environment variable is `TGSELL_PASSPHRASE` and the CLI flag is unchanged. One word for
> the person, one for the protocol — renaming a field across forty tests and a CLI would buy
> nothing anyone can see (**§216**).

**A sign-in ends on the lock screen** for anyone who has a PIN (**§217**): `/auth/login`
and `/auth/vault` hand back a session with `screen_locked` already true, and the PIN is what
opens it. Somebody with no PIN signs straight in — a locked screen with no key to it is a
bricked session, not a secure one.

**A locked screen may reach exactly three routes** — `/auth/session`, `/auth/screen/unlock`
and `/auth/logout` — and everything else answers `403 auth.screen_locked` (**D80**). A 403 and
never a 401: the session is perfectly valid and a browser that threw its cookie away over this
would turn a curtain into a sign-out. The check is one line in `require_operator`, because a
lock the browser is trusted to draw is a lock devtools steps round.

**The browser is asked for one secret per screen** (**§216**). `/auth/login` takes the
username and password alone; a shut vault comes back as `vault_required` with a pending id,
and `/auth/vault` takes the key on a screen of its own. That split is a server step rather
than a client trick for one reason: answering a passphrase-less login with `401
auth.vault_locked` — which is what it did — wrote a `FAILED / vault_locked` row, an
`auth.login_failed` audit row and a tick on `failed_login_count` for what is now the
ordinary first half of *every* sign-in. Nothing fails there, so nothing is written down. A session is still an
`HttpOnly`, `SameSite=Strict` cookie held in memory; mutating requests also require
`X-Requested-With: tg-sell` and a localhost `Host` — together these defeat classic CSRF and
DNS rebinding, the realistic browser-borne attacks on a localhost service. The server binds to
`127.0.0.1` only.

**Every person signs in with their Saba MoBeLa account** (**D115**): `/auth/login` sends the
email, password and authenticator code to the Saba Center gateway (`TGSELL_CENTER_URL`), which checks them
and the project switch for this app (key `tg_sell`). There is no sign-up, no claim and no vault-key-only sign-in
any more: the first person the gateway signs in on a PC is its owner. When the gateway cannot
be reached, a person who has signed in here through it before may sign in for seven days after
it last answered for them, with the password it last accepted and no code. An app that
`start.bat` started may check the sign-in itself while the gateway gives no answer — **local
mode** (**D261**): `/auth/session` then says `local_mode: true`, `/auth/login` asks for no code,
and on a PC with nobody on it the first sign-in makes its owner from the email and password sent.

### 2b. A program, not a person — API keys (D75)

Another program **on this machine** authenticates with a key instead of a cookie:

```
X-API-Key: tgs_<prefix>_<secret>          or      Authorization: Bearer tgs_<prefix>_<secret>
```

Mint one under *Settings → API keys*, or `POST /api-keys`. It is shown once. **Headers
only**: a key in the query string (`?key=`, `?api_key=`) is not read — a URL is copied into
browser history, link previews, ngrok's inspector and the access log, none of which the
scrubber sees. From another device the two delivery routes are also guarded *before* the body
is read: no key-shaped header → 401, no numeric `Content-Length` → 411, over the ceiling → 413.

For account delivery, create a key with the `imports.run` scope. The key's own page,
`/upload/<key>`, is given once when the key is made or rotated (D255: the page is drawn only for
a key that opens it; `/upload` and every other address under it answer a bare 404), and the API
endpoint takes the key in a header, so it can be shared with a partner without sharing a
person’s sign-in cookie. The upload accepts one ZIP or repeated `.session`/`.json`
parts plus an optional `note` of at most 500 characters. Every upload is staged with
`status=pending_acceptance`; it never imports automatically. The operator reviews the delivery
and note under **Imports → Incoming deliveries**, then uses **Accept & Import** to start the
normal extraction, verification, proxy, and reporting pipeline.

**A keyed request is exempt from `X-Requested-With` and from nothing else.** That is not a
relaxation — it is the same reasoning that put the header there. The header exists because a
cookie is *ambient*: the browser attaches it to any request to this origin, including one made
by a page the operator merely visited, so a second factor is needed to show the request came
from our own code. A key is never ambient, so a header alongside it would prove nothing the key
does not already prove.

Everything else still applies, and this is the part worth reading twice:

* **Loopback & Private LAN Guard.** `LoopbackOnly` permits requests from loopback (`127.0.0.1`,
  `localhost`, `[::1]`), requests from same-network devices on RFC 1918 private LAN IP ranges
  (`192.168.0.0/16`, `10.0.0.0/8`, `172.16.0.0/12`), and calls to `/api/v1` carrying an `X-API-Key`
  or `Authorization: Bearer` key. Public domain names and external non-LAN IPs remain rejected to
  preserve DNS rebinding and cross-site attack protection.
* **Scopes are the permissions in `services/permissions.py`,** checked by the same
  `require_permission` on the same routes. A key with `scopes: []` is read-only because **a
  key changes something only through a route that asks for a permission**, and this key holds
  none (**D106**, 2026-11-12). The sentence here used to rest on every changing route naming
  a permission, and thirty-six did not: a read-only key could drive Account Lab and open folders
  on the desktop. It is a rule now, applied where a key becomes a caller, so a route that
  changes something and asks for nothing refuses every key — whatever scopes it holds — and
  says so in the API document (`x-person-only`). A `POST` that only asks a question
  (`x-asks-only`: the sell matrix, the marker test) is still a read-only key's to ask.
* **A key cannot mint or revoke a key.** Those routes need a signed-in person
  (`require_claimed`), so a leaked `settings.manage` key cannot promote itself.
* **A key cannot give a person's *yes*** (**D108**, 2026-11-12). The confirmation a live run
  and a hand sale's sign-out ask for (§5) is issued to a person and accepted from a person:
  a key's preview carries no token, and `POST /sell/runs` with `dry_run=false` — or a hand
  sale with `sign_out=true` — from a key is `409 approval.required`, refused before any token
  is looked at. A key may still preview, rehearse (a dry run) and record a hand sale — and
  it may **ask** for a live run, which a person then approves or refuses
  (`POST /approvals/live-run`, **D109**).
* **The first run chooses no vault key** (**D112**, **D115**). The first sign-in on a PC makes
  the vault; its answer carries `recovery_key` — shown once, in that answer and no other. After
  that the person's password opens it; `vault_required` comes back only once after their
  password changed on Saba MoBeLa (the recovery key or the previous password answers it), or
  for an installation made before.
* **An agent reads through the same door.** `python -m app.mcp` is an MCP server that offers
  this API's read operations as tools, holding a key and calling this machine
  (`docs/MCP.md`, **D110**). It adds no power: what it may do is what its key may do.
* **A key written into a file is not committed.** `scripts/scan_secrets.py` knows this
  app's own key and refuses a commit with one in it.
* **A key never reads a secret back.** `vault.reveal` cannot be given to a key, a key that
  was given it before no longer carries it, and the two routes that hand a secret back —
  `POST /accounts/{phone}/reveal/{field}` and `/login-code/reveal` — answer a person only
  (`require_a_person`). A login code is the account for the next minute; `sell.run` alone
  used to let a key ask for one.
* **The audit log names it** as `key:<name>`, resolved in the ASGI middleware, so a keyed
  change and a person's change are tellable apart afterwards.

What a read-only key is for: `GET /prices`, `GET /prices/best`, `GET /prices/history`,
`GET /accounts`, `GET /accounts/stats`, `GET /sales`, `GET /sell/runs/live`, `GET /lanes`, and
the live stream at `GET /events` — which is the real-time half, and needs no polling. The whole
surface is described at `/api/openapi.json` and browsable at `/api/docs` — a read-only page the
app renders from that same document, with no script on it (`app/server/api/reference.py`). It
replaced FastAPI's Swagger UI and ReDoc on 2026-10-08: both load their code from a CDN and start
it with an inline script, which the app's own content-security policy refuses, so from §226
until then both were blank (`todo.md` §11).

**What the document promises a program** (`app/server/api/openapi.py`, 2026-11-12, review §7
item 2):

* **`operationId` is the route function's name** — `system_state`, `verify_sale`,
  `export_sales_csv` — and every one is unique. It does not change when a route's address does.
  (It used to be the function, the path and the verb glued together.)
* **Every failure is described as what is sent:** the `Problem` schema of §6, as
  `application/problem+json`, for `422` and as each operation's `default`. FastAPI's own
  `HTTPValidationError` was described and is never sent; it is gone from the document.
* **Each operation says what it needs,** read off the dependencies that enforce it
  (`deps.what_a_route_asks` — the same reading the rule about keys uses, so the document
  cannot say one thing while the door does another): `x-permissions` (every one of these
  permission keys; a key needs them as scopes), `x-permissions-any` (at least one of these),
  `x-asks-only` (a `POST` that asks a question and changes nothing), `x-person-only` (an API
  key is refused here, whatever scopes it holds — **D106**) and `x-local-only` (answers only
  to this machine). The reference page shows the same.
* **A change can be named:** each operation that changes something behind a sign-in lists the
  optional `Idempotency-Key` header (§1), and only those do.
* **Not yet:** 56 operations answer an object whose keys the document does not name, and 18
  answer a file, a picture or a stream that it still calls JSON. Both lists are in
  `tests/test_the_api_document_can_be_trusted.py` and can only get shorter: a new route must say
  what it answers. *Whether a change can be undone* is not written anywhere yet.

```
GET  /auth/session                 → {initialised, unlocked, authenticated, role, sessions,
                                   twofa_enrolled, twofa_required, twofa_pending_id,
                                   vault_required, vault_pending_id, vault_openers,
                                   vault_pending_until,
                                   handoff_offered, password_known, screen_locked,
                                   screen_pin_set, recovery_key_unsaved, users_exist,
                                   login_required, claim_required, user,
                                   on_a_server, installed_app, local_mode,
                                   client_ip, client_label, device} — `user` is the person
                                   behind the session (null for a passphrase-only one);
                                   `client_label` is "Local" for a loopback/private address
                                   (never an invented city), `device` a coarse "Chrome on
                                   Windows" from the User-Agent. `handoff_offered`: a server,
                                   so the gate offers *Continue with your Saba MoBeLa
                                   account* (D128); `password_known`: false only for a person
                                   made by a hand-off who has never used the form here;
                                   `on_a_server`: the screens leave the Windows-only
                                   parts out (V2b); `local_mode`: this PC checks its own
                                   sign-ins while the sign-in server gives no answer (D261) —
                                   no code is asked, and neither the browser's way in nor
                                   the password-reset link is offered; `installed_app`: the installed app's
                                   server (`TGSELL_WINDOW_SHELL=electron`, which its shell
                                   sets), so the screens leave out what is `start.bat`'s —
                                   the window controls, *Start with Administrator rights* and
                                   *Restart as Administrator* (D237);
                                   `recovery_key_unsaved`: for an owner
                                   only, when the vault's newest recovery key was made while
                                   nobody has said it is saved, so the gate asks (D244);
                                   `vault_pending_until`: with `vault_required` only, until
                                   when the step waits — thirty minutes from the password
                                   (D245)
GET  /auth/handoff/start           → 303 to the gateway's `authorize` (server mode only; 404
                                   on a PC) with `project`, a new `state` and the SHA-256 of a
                                   verifier kept in memory (five minutes). Sets
                                   `tgsell_handoff` (the state: HttpOnly, Secure, Lax, this
                                   path only). Asks nobody who they are (D128)
GET  /auth/handoff/callback  ?state&code | ?state&error
                                   → always a 303 (server mode only; 404 on a PC), `no-store`,
                                   `no-referrer`, the hand-off cookie cleared. The state must
                                   be the cookie's and waiting, and is spent; then one
                                   exchange at the gateway, never retried. In: the session
                                   cookie exactly as /auth/login sets it, and `/`. Out:
                                   `/?signin=` one of `expired` (no state, not this
                                   browser's, used, run out, a refused or misshapen code),
                                   `denied`, `busy`, `suspended`, `unknown_app`,
                                   `unreachable`, `wait` (the address lockout),
                                   `new_installation` (no vault yet: the form makes it),
                                   `switched_off`, `vault_shut` (unless `TGSELL_SERVER_OPENS_VAULT`
                                   opens it for them, D129), `password_first` (a PC's
                                   browser sign-in, D210: a password first), `revoked` (the
                                   sign-in server revoked this PC's key, and it has been set
                                   up as a new computer), `failed`. The person is found
                                   by address or made (the first linked is the owner) with
                                   no password known until they use the form once
POST /auth/login   {identifier, password, code?, passphrase?}
                                   → cookie. `identifier` is the email of the person's Saba
                                   MoBeLa account; `code` the six digits from its
                                   authenticator. All three go to the gateway (D115), which
                                   checks the password, the code and this app's switch, in
                                   that order. A wrong pair is 401 `auth.invalid_credentials`;
                                   a wrong or used code 401 `auth.code_invalid`; the account
                                   not switched on for this app (read by the gateway only
                                   after a right code) 403 `auth.not_switched_on`, in this
                                   app's words, which name the Admin Portal's *Users &
                                   permissions*; this PC revoked for the account at the
                                   Admin Portal 403 `auth.installation_revoked`, after this
                                   PC's key is set aside and a new one made, so the next code
                                   signs it in as a new computer; suspended or without an
                                   authenticator 403 `auth.center_refused` with the gateway's
                                   words; the gateway's throttle 429. Wrong passwords and codes count
                                   toward this PC's lockout (429 `auth.rate_limited`), checked
                                   before the gateway is asked. The gateway unreachable: 503
                                   `auth.center_unreachable`, unless the person signed in here
                                   through it within the last seven days — then the password
                                   it last accepted signs them in, without a code, and the
                                   session says `signed_in_offline` and `offline_until`. When
                                   it is right, a session — or `vault_required` with a
                                   `vault_pending_id` (the vault is shut and this person's copy
                                   of its key cannot open it: /auth/vault next) and
                                   `vault_openers`: the names of the people whose own sign-in
                                   opens the vault, so the step can say whom to ask. Names,
                                   never addresses; told to this waiting sign-in and to nobody
                                   else; empty when only the recovery key opens it. The first
                                   sign-in on a PC makes the vault and carries `recovery_key`,
                                   in that answer only (`no-store`).
                                   `passphrase` still does the whole thing in one call (the CLI
                                   and the tests); the gate never sends it
POST /auth/vault   {passphrase, pending_id?}
                                   → the second step, once: the vault's recovery key, or the
                                   person's previous password — their copy of the key was made
                                   under it. Needs a `vault`-stage pending id — its own or the
                                   pending cookie's, which last thirty minutes from the
                                   password (D245) — or 409. Ends in a cookie; the gateway's
                                   tokens waiting with the sign-in are sealed then. A wrong
                                   answer is 401 `auth.locked`, counted against that name as a
                                   `bad_passphrase` row, and leaves the step standing
POST /auth/vault/recovery-key  {password}
                                   → `{recovery_key, backups_rewrapped, backups_left, made_at}`, once
                                   (`no-store`): a new recovery key,
                                   under which the vault's key is wrapped in place of the old
                                   one (**D127**). An owner's (`safety.override`), a person's
                                   and never an API key's, with their own password in the
                                   body. The old recovery key then opens nothing here; every
                                   password that opened the vault still does. Once the new key
                                   is saved, every key file in the backup folders is brought
                                   under it (`backups_rewrapped`; each person's copy kept as it
                                   was), a folder or file that could not be reached is named
                                   (`backups_left`), and so is the copy an update kept of the
                                   database where its row could not be brought under it (in
                                   `backups_left` too, by its path or as *the copy kept
                                   before the last update*, D241; the dialog tells it apart
                                   from a folder), and the database file is rebuilt so
                                   the row as it stood is gone from it (D245);
                                   `old_row_wiped` is false where another writer, or a read
                                   still on the old pages, held the database for two seconds,
                                   so that the old row may still be in the file, which
                                   the dialog says. 401 for a wrong
                                   password or a shut vault (`auth.vault_locked`), 403 for
                                   anybody else or a locked screen, 409 where the vault is
                                   opened from `TGSELL_PASSPHRASE`. The new key is unsaved
                                   until somebody says otherwise, as the first one is (D244).
                                   A wrong password is a `bad_password` row, counted against
                                   the name with the sign-in form's failures (429
                                   `auth.rate_limited` while it is locked out), and the try
                                   that reaches the limit locks this screen on a PC where the
                                   person has a PIN, or ends this session (D245)
POST /auth/vault/recovery-key/saved {made_at}
                                   → the session, with `recovery_key_unsaved` gone: an owner
                                   says the recovery key made at `made_at` is saved (**D244**),
                                   audited `vault.recovery_key_saved`. An owner's
                                   (`safety.override`), a person's and never an API key's. No
                                   password: it hands nothing back and opens nothing. Sent by
                                   the first run's *Continue*, *I have saved it* under a new
                                   key and the gate's *I saved that one somewhere safe*; said
                                   twice, it is written down once. `made_at` is the one the
                                   answer that carried the key gave (`recovery_key_made_at`,
                                   or a new key's `made_at`), or the session's
                                   `recovery_key_unsaved`: 409 `vault.recovery_key_replaced`
                                   when a newer key has been made since. 401 signed out, 403
                                   for anybody else or a locked screen
POST /auth/logout                  → ends this browser's session and stamps `logout_at` on
                                   its `login_events` row. The vault locks with the last
                                   session, as it always has
POST /auth/lock                    → drops the key from memory and ends **every** session.
                                   Needs `vault.lock` (owners and admins); audited. Lives in
                                   the account menu, not on the rail: the rail's padlock is
                                   the *screen* lock below (**§217**)
POST /auth/screen/lock             → covers **this** session's screen. Instant and asks
                                   nothing; 409 `auth.no_screen_pin` until a PIN exists.
                                   Not the vault lock: the process keeps the data key, the
                                   worker keeps running, other sessions never notice
POST /auth/screen/unlock  {pin} | {password}
                                   → the PIN, or the account password when the PIN is
                                   forgotten — not a weaker door, since whoever holds the
                                   password can open a session of their own at /auth/login,
                                   and from §217 a sign-in *ends* on this screen, so signing
                                   out is a loop rather than an escape. Five wrong tries of
                                   either kind end the session, this PC's copy of the vault's
                                   key and this window's kept sign-in; the account is
                                   untouched, and every wrong try is audited. One
                                   of the three routes a covered screen may reach, so it needs
                                   no authenticated principal, only the cookie
GET  /auth/screen/pin              → {pin_set, pin_set_at, locked}
PUT  /auth/screen/pin  {password, pin}
                                   → choose or change it. Exactly five digits, not one digit
                                   repeated and not a run; the account password is asked for
                                   so a session found unattended cannot mint the secret
                                   that guards it. For a person whose password this app has
                                   not seen (made by a hand-off, D128) every route that asks
                                   for one is 401 saying to sign in on the form once. A wrong
                                   password here and at `DELETE` is counted as at the new
                                   recovery key above (D245)
DELETE /auth/screen/pin  {password}
                                   → give it up. Any locked session of that person is let
                                   back in, so removing it from one window cannot strand
                                   another
GET  /auth/sessions                → every live session of the person asking — device,
                                   address, since, expiry — with this one marked `current`.
                                   Facts from memory, never invented
POST /auth/sessions/revoke-others  → {revoked} — sign out everywhere else; this browser
                                   keeps its session
```

**Roles and permissions.** Every route that changes something consequential carries a
`require_permission(...)` dependency and answers 403 `auth.forbidden` without the key. The
keys, what each role carries and how a grant adds to a role are in
`services/permissions.py` and are served by `GET /permissions`; the browser reads them only to
decide what to draw. A passphrase-only session holds every key. A person signed in with a
temporary password can reach nothing but `/auth/*` and `/me*` until they change it (403
`auth.password_change_required`).

## 3. Redaction is a layer, not a habit

Response models are separate types from database models. `api/schemas/*Public` classes cannot
carry `api_hash`, `twofa_password`, proxy passwords or auth keys, and a test
asserts that no response schema contains a field named in the secret list (**I7**).

## 4. Endpoints

### Inventory

```
GET    /state                    One machine-readable snapshot of the whole installation
                                 (**§228**, assessment gap **A2**): `posture` (vault, worker,
                                 safe mode and every automation switch), `stock`, `ledger`,
                                 `work`, `consistency` and `durability`. The join `/health`,
                                 `/jobs`, `/lanes`, `/accounts/stats` and `/runs` would
                                 otherwise need five calls for. **Read-only** — it reuses
                                 `consistency.check`, not the nightly `sweep` that may queue
                                 a verification. **A contract since 2026-11-12** (review
                                 §7 item 1): `schema_version` (1) goes up only when a key
                                 is removed or changes meaning — keys are added without
                                 it; the OpenAPI document describes the whole shape
                                 (`StateOut`); `notices` is the bell's own list
                                 (`key`, `severity`, `title`, `detail`, `to`, `count`,
                                 `kind`); and `work.oldest_queued_seconds` is how long
                                 the oldest work that is due and not started has waited
                                 (`null` when none) — seconds is a moving queue, minutes
                                 a stuck one.
                                 `durability.backups` counts backup **sets** (one database
                                 copy each) and `backup_files` the files in the folder — a
                                 set is two files, three with its key file (**D100**);
                                 `newest_backup_at` is the newest file's own date, in the
                                 form every route sends (milliseconds, `Z`). It answered
                                 500 from the first backup on until 2026-11-12 (review W3).
                                 `work.db_pool` is the database's connection pool:
                                 `{kept_open, limit, in_use, most_in_use}` — the last is
                                 the most that were out at once since the app started
                                 (review W7); near `limit` means the lanes want more.
                                 `work.timing` is, per task kind over the last day,
                                 `{kind, runs, average_seconds, longest_seconds,
                                 longest_wait_seconds}`, slowest first (review W6).
                                 `size` is how big the growing tables are: `db_bytes`,
                                 `rows` per table, `trimmed_daily` (the two a daily job
                                 prunes: `sync_runs`, `tasks`) and
                                 `finished_tasks_kept_days` (review W5)

GET    /accounts                 ?availability=&liveness=&disposition=&undispositioned=
                                 &twofa_waiting=&country=&q=&stale=&has_2fa=&buyer_offerable=<key>
                                 &import_id=&ready=&sort=&page=
                                 `disposition=frozen|banned|dead|deleted|waiting|duplicate` filters the fate a
                                 set-aside account carries (**D42**); `undispositioned=true`
                                 narrows `availability=quarantined` to the generic *Set aside*
                                 (no fate), so the two never double-count.
                                 `twofa_waiting=true` is the **2FA Waiting** tab (**D81**) and
                                 the only *or* here: `availability=locked_2fa` **or**
                                 `disposition=waiting`, the problem and its way out as one set
                                 (**D59**). It cannot be said with the two filters above — they
                                 are ANDed, and a `locked_2fa` row carries no disposition, so
                                 asking for both returns nothing. Honoured by `export.csv` too.
                                 `worth=` (a buyer's key, or `tier_high`, `tier_mid`, `tier_low`,
                                 `tier_unpriced`, `tier_stale`),
                                 `sold_quoted=`, `sold_price=` and `sold_window=` narrow the
                                 whole list and not one page of it, and `sort=` takes `worth`,
                                 `sold_by`, `sold_to`, `sold_paid` and `sold_window` beside the
                                 columns (**D268**). `GET /accounts/facets` counts every menu
                                 under the other filters, and gives `ready_count`,
                                 `worth_cents`, `quoted_cents` and `paid_cents` of the list
                                 `with_counts=true` adds `counts`, the answer of `GET
                                 /accounts/stats`, read in one snapshot with the page: asked
                                 for apart, the two were of different moments while the stock
                                 moved (2026-12-26)
                                 `export.csv` names each account's batch in `batch_id`
                                 (**D270**; it was `import_id`)
                                 A row carries `new_exit_refused` when the server would not give
                                 it a new exit, in the words of that refusal
                                 `ready=true|false` is *can it be sold right now* — today's
                                 prices, the exit's health, a buyer that still wants the
                                 country — not the stored `availability`. It cannot be a
                                 WHERE clause, so the filtered set is evaluated in one batch
                                 and paged after; only a `sellable` account can be ready
                                 A row carries `flood_until` when the last thing Telegram
                                 said to the account was *wait* (**D103**): nothing that only
                                 dials it goes out before then, and its exit is not changed.
                                 It stays after the date has passed, until Telegram answers
                                 again, so compare it with the clock; `blocker` is `flood`
                                 while the wait is running
                                 A row whose last dial never reached Telegram's answer
                                 carries `retry_at` (**D175**): when the app asks about it
                                 again by itself — the end of its wait on the unreachable
                                 ladder, or of Telegram's own wait when that is later; the
                                 hourly pass follows within the hour. `null` when nothing
                                 asks by itself: not in a streak, its fourteen days over,
                                 not one the ladder dials, or *Fix stuck accounts
                                 automatically* switched off
                                 A **sold** row carries its sale: `sold_at`, `sold_to`,
                                 `sold_price_cents` (net of every correction, **B19** — the
                                 `/sales` row's `net_cents` for the same sale, since
                                 2026-11-18; it was the booked figure alone),
                                 `sold_quoted_cents`, `sold_source`, the
                                 verification fields — and `sold_by` / `sold_by_masked`, which
                                 of the operator's own connected accounts sold it. This screen
                                 has no account picker, so the row is the only place that can
                                 be read. `null` where the offer names no seller; never guessed
                                 A **held** row a buyer received, whose sign-out is still
                                 owed — an end-of-batch sign-out an emergency stop halted, or
                                 one that failed — carries `owed_sign_out_offer_id` and
                                 `owed_sign_out_to` (the buyer's key): it has no sale yet, so
                                 this is the offer *Sign out* resumes. `null` for a number the
                                 buyer never acknowledged (2026-11-18, F1)
                                 `sort=` is whitelisted: `phone`, `imported_at`,
                                 `last_verified_at`, `country_iso`, `availability`, `sold_at`.
                                 `sold_at` is a correlated `max(sales.sold_at)` — the newest
                                 sale per number, the one the row draws — so the Sold tab can
                                 open on the newest sale rather than the newest *import*, and
                                 order the whole set before paging it rather than reshuffling
                                 a page chosen by another key. An unsold account has no date;
                                 NULL sorts last under `-sold_at`. An unknown key falls back
                                 to `imported_at` rather than erroring
GET    /accounts/{phone}         account + last 20 events. *Not* offer history — the
                                 buyer a country is worth most to comes from
                                 /accounts/{phone}/readiness, separately
POST   /accounts/{phone}/verify  → 202 task; also fetches the profile photo and
                                 counts the account's chats while it is connected, and
                                 records the other devices signed in to it — device,
                                 app, address, date — beside the count (**D57**).
                                 Telegram's own refusal (`dead`, `banned`) **sets the account
                                 aside** rather than deleting its row (**D69**): `quarantined`
                                 with `disposition = dead`/`banned` and Telegram's own sentence
                                 in `notes`, the pair still in the vault. The way back is this
                                 same endpoint — a number that signs in again loses that fate
                                 and becomes sellable, or `held` when a buyer may have it
                                 (**D98**), while any *other* fate (a buyer's
                                 refusal, **D62**) outranks a fresh sign-in and stands.
                                 409 for an account with **no exit** (`account.no_exit`, **D99**):
                                 the dial would leave from this machine's own IP. A task that
                                 reaches one anyway answers `no_exit` without dialling and
                                 writes it as `verify_result`; liveness and availability stay.
                                 409 inside a **wait Telegram asked of the number**
                                 (`account.flood_wait`, **D103**): the dial could only meet the
                                 wait again. A task that reaches one anyway answers
                                 `flood_wait` without dialling, and changes nothing.
                                 409 for a number **a buyer has** and that is not for sale
                                 (`account.sold_before`, **D140**), naming the buyer: a dial
                                 can end the buyer's own session.
                                 409 for a sold account (terminal) and for a row with no API
                                 credentials (`account.undialable`): both used to be queued and
                                 fail three times into a dead task (§258). A task that reaches
                                 such a row anyway answers `undialable` instead of failing, and
                                 sets a row still in the pool aside with the sentence on it
POST   /accounts/{phone}/sessions/end
                                 → 202 task. Signs every other device out of the account
                                 from its own connection and re-reads the list (**D57**).
                                 The result says how many were ended, how many are left,
                                 and — when Telegram refused because our own session is
                                 under a day old — from when it will allow it
                                 (`too_young_until`). Before a hand-over only; a sold
                                 account is 409, and so is one filed **frozen**
                                 (`account.frozen` — Telegram refuses the call on a frozen
                                 account) or one with no API credentials (§258). **A number
                                 a buyer has is 409 too** (`account.with_a_buyer`, review
                                 S3): one `offered` by a run, one `offered` by hand once
                                 a login code has been read for it, or one `held` with
                                 any offer of it still open (neither `settled` nor
                                 `aborted`), or one not for sale that the books or the
                                 buyer's chat say it has (**D140**) — after a hand-over the buyer's own sign-in
                                 is one of the other devices. The sentence names the
                                 buyer, and the offer when one is open. A task that reaches
                                 such a number anyway (it was queued while the number was
                                 in stock) dials nothing and answers `left_alone: true`
                                 with the same sentence in `detail`. Needs `sell.run`
POST   /accounts/{phone}/exit    {line | proxy_id, kind?, verify?} → the exit this account dials
                                 through, typed by hand. `line` is `host:port` or
                                 `host:port:username:password` — the shape the providers
                                 publish — and `kind` ∈ socks5 · socks4 · http. Nothing dials
                                 inside the request: the line is parsed (a malformed one is
                                 422 and changes nothing), stored as a *new* exit
                                 configuration where the credential differs, and a
                                 verification is queued, because a proved sign-in is the only
                                 thing that says an exit works for this account (**B3**).
                                 409 for a sold account, one `offered` to a buyer right now
                                 (the exit would move under the sale), or a row with no API
                                 credentials (§258). `proxy_id` instead of `line` picks one of
                                 the saved proxies (*Connects → Proxy*) — only a saved one, 422
                                 otherwise; exactly one of the two. Needs `inventory.write`
DELETE /accounts/{phone}/exit    stop dialling this account through anything. A real thing to
                                 want — an exit that no longer exists is worse than none — and
                                 nothing dials the account until it has another (**D99**).
                                 Nothing is verified afterwards, on purpose. Needs `inventory.write`
POST   /accounts/{phone}/scrub   → 202 task. *Clear all data*: photos, bio and last name,
                                 username, contacts, drafts, every chat's history, the groups
                                 and channels, the block list and every other device — gone
                                 **at Telegram**, irreversibly. The first name stays (Telegram
                                 refuses an empty one) and so does 2FA (removing a cloud
                                 password needs the password, **R2**). **Not a sign-out**: the
                                 credential is untouched, the account stays signed in and as
                                 sellable as it was, and the task's result asserts it —
                                 `still_signed_in`, plus every step and what it did. 409 for a
                                 sold account, one `offered` to a buyer right now, one `held`
                                 while a buyer has it (its newest offer is waiting for a
                                 person — a clear's last step would end the buyer's own
                                 sign-in; review S3), one filed
                                 **frozen** (Telegram refuses every writing step on a frozen
                                 account) and a row with no API credentials (§258). The task
                                 answers what it meets: a step refused with Telegram's *frozen*
                                 sentence files the account `frozen` (as the reset and the
                                 sign-out have since §224); every step refused with *the key is
                                 not registered* queues a verification and writes no clear; a
                                 clear reached after its account sold, went to a buyer or was
                                 filed frozen finishes `skipped` rather than failing. A double
                                 click is one pass — an unfinished `scrub_account` for the number
                                 is handed back rather than queued twice — and a finished one is
                                 no longer in the way, so a partly-refused clear can be retried
                                 at once. Needs `inventory.write`
POST   /accounts/{phone}/cloud-password/reset
                                 → 202 task. Asks Telegram to remove the account's cloud
                                 password from its own signed-in session (**D59**). The first
                                 answer starts Telegram's seven-day timer and parks the
                                 account as Waiting · `twofa_reset` with the date; the hourly
                                 sweep asks again on the day, and Telegram's *ok* puts it
                                 back sellable and re-verified. 409 for a sold account, one
                                 a buyer may have (**D98**), one
                                 with no password, one filed **frozen** or one with no API
                                 credentials (§258), an unverified/non-2FA row, an active
                                 account operation, or an already active reset timer. Requires
                                 a verified signed-in session, not a password-wall session.
                                 Needs `inventory.write`
POST   /accounts/recovery/2fa/batches/preview {phones[]}
                                 → durable preview for 1–500 explicitly selected accounts;
                                 queues no Telegram work. Each row is classified eligible ·
                                 already active · blocked, with masked phone and reason. The
                                 preview expires after 10 minutes. Needs `inventory.write`.
POST   /accounts/recovery/2fa/batches/{batch_id}/confirm
                                 → 202 with durable per-account progress. Rechecks the account
                                 state at confirmation, then queues the existing official
                                 Telegram reset task only for rows still eligible. Repeating
                                 this same batch confirmation is idempotent. The preview's
                                 creating operator must confirm it. Needs `inventory.write`.
GET    /accounts/recovery/2fa/batches/{batch_id}
                                 → refresh-safe progress and masked per-account outcomes for
                                 the creating operator: queued · running · completed · failed ·
                                   waiting · restricted · failed · skipped. `waiting` means
                                   Telegram's seven-day timer is still open; `restricted` means
                                   Telegram returned a ban/freeze verdict and the row needs
                                   operator review. Includes no password or session material.
POST   /accounts/{phone}/cloud-password/cancel
                                 → 202 task. Withdraws a pending reset; the account goes back
                                 to `locked_2fa`, or to `held` when a buyer may have it
                                 (**D98**). 409 when nothing is pending
GET    /accounts/{phone}/photo   the stored profile photo as image/jpeg, no-store.
                                 404 is a real answer and the drawer draws it
GET    /accounts/{phone}/files   both of the account's own files, read from the vault at
                                 the moment you ask. The sidecar's every key, split into
                                 the ones the import became columns and the ones nothing
                                 has ever read (a registrator's activation id, the SMS
                                 service, the hand-written note saying what is still owed);
                                 and what the .session database *is* — datacentre, Telethon
                                 schema, whether the auth key is still 256 bytes. Carries
                                 no secret: `api_hash`, `twoFA` and the proxy password come
                                 back as {__secret__, length}, the auth key not even as that
POST   /accounts/{phone}/reveal/{field}  one stored secret, by name — `api_hash` or
                                 `twofa_password`. A POST because it is a
                                 deliberate act, and it writes an audit line.
                                 Never a field on the account detail: a secret
                                 nobody asked for never crosses the wire
POST   /accounts/exits:providers {phones[]} → {providers[], on{}}. *Change proxy → From a proxy
                                 account*, before it is pressed: every proxy account exits can be
                                 composed from (NodeMaven, Kookeey) — `connected`, `usable` or the
                                 `reason` it is not (not connected · the vault is locked · its
                                 credentials are not stored), its `gateway`, the `accounts` on it
                                 now — and, for these phones, how many it would move (`movable`)
                                 and why the rest would not, counted (`skipped`: already on it ·
                                 sold · being offered · no country · cannot be dialled · not in
                                 inventory). `on` is the phones by the provider they dial through
                                 now. Writes nothing. `inventory.write`
POST   /accounts/bulk            {action, phones[], reason?, until?, line?, kind?, provider?,
                                 buyer_does_not_have_it?}.
                                 action ∈ verify · refresh_exit · set_exit · provider_exit ·
                                 end_sessions · scrub ·
                                 hold · release · quarantine · frozen · banned · dead ·
                                 deleted · waiting · duplicate. `until` is
                                 for `waiting` only: when the wait ends, and the hourly
                                 sweep puts the account back on that date (**D57**), or to
                                 `held` when a buyer may have it and nobody has said
                                 otherwise (**D98**).
                                 `refresh_exit` gives an unreachable account a fresh kookeey exit
                                 (a new IP in its own country) and re-verifies it — a proved
                                 sign-in turns it sellable on its own. The six fates set an
                                 account aside with a `disposition` (**D42**); `release` clears it
                                 `set_exit` · `end_sessions` · `scrub` are three of the
                                 registrator console's four per-account buttons over a
                                 selection: point every phone at one typed exit line and queue
                                 the verification that proves it, sign every *other* device out
                                 of each, and clear each back to what a fresh signup looks like.
                                 Each calls the single-account route's own service once per
                                 phone, so the guards, the audit line and the queued task are
                                 the same ones — a sold or `offered` number comes back named
                                 under `skipped` and the rest of the batch still goes.
                                 `verify` and `refresh_exit` skip the same way since §258: a
                                 sold account, a row with no API credentials and — for
                                 `refresh_exit` — one `offered` right now, each named with the
                                 reason, where they used to be queued and fail three times.
                                 `line` (`host:port` or `host:port:user:pass`) and `kind` are
                                 read by `set_exit` alone: required there, refused elsewhere —
                                 `proxy_id`, one of the saved proxies, may stand in for `line` —
                                 and parsed once before anything is written, so a malformed
                                 line is one 422 rather than the same skip per account. An
                                 empty box is **not** read as *clear every selected exit*.
                                 `provider_exit` gives each phone its **own** exit from the
                                 connected proxy account `provider` names (`nodemaven` ·
                                 `kookeey` — required there, refused elsewhere, never guessed):
                                 a fresh sticky session in the account's own country, probed
                                 through to Telegram before it is used, then verified through
                                 (a session saved at the password wall is moved and not dialled).
                                 One `provider_exit_and_verify` task per account, in the verify
                                 lane; an account none of 4 fresh exits answers for keeps the one
                                 it had, and says why. A provider that cannot be used refuses the
                                 whole request (409); a number that cannot move — sold, offered,
                                 no country, already on that provider, already being moved — is
                                 named under `skipped`. The stored password is the provider's
                                 template, resolved at every dial.
                                 `end_sessions` additionally requires `sell.run`, which its own
                                 per-account route carries — a batch must not be the cheaper
                                 way past a permission. There is no bulk **sign-out**: here a
                                 sign-out *is* the sale, and settlement is the one door
                                 (**B7**, **I3**).
                                 **Hold, release, set aside and the fates ask two questions
                                 first** (2026-11-18). An `offered` number a run is selling is
                                 skipped by all of them (`skipped[].code` =
                                 `account.in_a_sale`, the buyer named); a hand-sale in
                                 progress keeps its fates and `quarantine` — its drawer's own
                                 buttons — and skips `hold` and `release`. A `release` of a
                                 number with an open offer (held, or set aside after it: a
                                 sign-out owed, an answer nobody could read — **D98**), and
                                 `waiting` on one, which ends on sale by itself (2026-12-26), is
                                 skipped with `account.with_a_buyer` unless
                                 `buyer_does_not_have_it` is true: a person's word, kept on the
                                 trail as `account.released_from_a_buyer` with the offer, which
                                 is left as it was. `buyer_does_not_have_it` is refused (422)
                                 on any other action. A skip with a refusal's code carries it
POST   /accounts/reproxy:unreachable   the same *Fresh exit* for **every** unreachable account,
                                 whatever page it is on. Each account's own exit is asked
                                 first and kept when it answers (`account.exit_kept`); a
                                 fresh one is composed only when it does not (review T1).
                                 No phone list, because the query is
                                 the set, so the header button's count and its action cannot
                                 describe different accounts. Answers {unreachable, queued};
                                 a number already waiting for one is not queued twice. The set
                                 is the unreachable accounts a fresh exit can help — not sold,
                                 not `offered`, not a buyer's (**D140**; a `held` one is
                                 counted, its sign-out needs an exit), not without API credentials (§258) — and
                                 `stats.unreachable` counts exactly it
GET    /accounts/unreachable:proposal   the one question the retry ladder puts to a person
                                 (§260): the accounts still in the pool whose dials have not
                                 reached Telegram's answer for 7 days and 3 real attempts. →
                                 {days, min_attempts, accounts[{phone, phone_masked,
                                 country_iso, country_name, availability, since, attempts,
                                 last_at, exit, exit_health}]} — the evidence, per account;
                                 `exit` is `host:port`, never the credential. Accounts already
                                 marked dead by hand are not listed: they are decided, and the
                                 hourly `unreachable_sweep` keeps asking Telegram about them
POST   /accounts/unreachable:mark-dead  {phones[]} → {marked, skipped[{phone, reason}]}. The
                                 answer to the proposal: each number is checked against it
                                 again **now**, so one Telegram answered in the meantime is
                                 skipped with the reason rather than filed dead from a list a
                                 minute old. Marked ones are set aside as `dead` with the
                                 evidence in `notes` — reversed like any fate, or by a later
                                 sign-in (**D69**). Needs `inventory.write`
GET    /accounts/with-a-buyer:proposal  the numbers **for sale** that a buyer already has
                                 (**D263**), read from the books: nothing is dialled. →
                                 {accounts[{phone, phone_masked, country_iso, country_name,
                                 buyer, at, why, evidence}]}. Not listed: a number a person
                                 released, or kept for sale, knowing what the books say now
POST   /accounts/with-a-buyer:set-aside  {phones[]} → {changed[], skipped[{phone, reason}]}.
                                 *The buyer has these*: set aside with no fate and a dated line
                                 naming the buyer, as the import does (**D140**). Each number is
                                 checked against the proposal again now. Needs `inventory.write`
POST   /accounts/with-a-buyer:keep  {accounts[{phone, evidence}]} → the same answer. *The buyer
                                 does not have these*: they stay for sale, and are not asked about
                                 again until the books say something else. `evidence` is the row's
                                 own, sent back. Skipped: a number the books say something else of
                                 by now, and one whose sale stands (no run offers it to anybody
                                 else before that sale is marked refused). Needs `inventory.write`
GET    /accounts/stats           {total, by_availability, by_liveness, by_disposition, ready,
                                 by_country, twofa_gap, stale, country_ambiguous, unreachable,
                                 sellers_ready, open_quarantine, imports}. `by_liveness` is the
                                 second axis — `banned` and `dead` live there and can never appear
                                 in `by_availability`; `by_disposition` breaks `quarantined` into
                                 its fates (`frozen`/`banned`/`dead`/`deleted`/`waiting`/`duplicate`), the *Set aside*
                                 count being the remainder; `ready` is the count behind the
                                 Ready tab; `unreachable` is what *Fresh exit · N* acts on; and
                                 `sellers_ready` is how many connected accounts could carry an
                                 offer — zero means every `ready` account is ready for nobody
PATCH  /accounts/{phone}         {notes, held_reason, cost_cents, twofa_password}
GET    /accounts/export.csv      the current filter as CSV; phones masked unless ?reveal=true. UTF-8
                                 with a BOM, so that Excel reads it. Has the note whole, and for a
                                 sold number `sold_to`, `sold_at`, `quoted_cents` and `paid_cents`
                                 (corrections are in it)

POST   /accounts/{phone}/login-code          → 202 task; result {code_available, source,
                                             waited_s}. 409 `account.no_exit` for an account
                                             with no exit (**D99**). Reads the login code Telegram sends to
                                             the account while a buyer signs in (manual sale).
                                             Body {timeout_s?, fresh_only?, hand_sale?}:
                                             `fresh_only` takes only a code that arrives after
                                             the request — Account Lab's *Open* listens before the
                                             number is typed, so a code already in the chat is
                                             another sign-in's. `hand_sale` says this read is
                                             the sale drawer's own step 2 and moves the open
                                             hand-sale reservation to `otp_requested` — that
                                             button reads "The buyer asked", so the request *is*
                                             that assertion; a read from the row drawer or TG
                                             Lab sends no flag and moves nothing.
                                             Nothing beyond the click is inferred: no receipt,
                                             no "code sent", no stage the operator has not
                                             reached (D44). It is what lets a reload resume at
                                             step 2 rather than step 1
                                             The result NEVER carries the code: a task result is
                                             written to the database and served by GET, and every
                                             code ever read used to survive there
POST   /accounts/{phone}/login-code/reveal   takes the held code — **once** — and audits that it
                                             happened, never the value. The code lives only in
                                             memory for a few minutes; 404 when there is none,
                                             it aged out, or it has already been shown. Same
                                             shape as /reveal/{field}: a deliberate POST, never
                                             a field on a GET
GET    /accounts/{phone}/manual-sale       where an open hand sale has got to, or `null`.
                                             `{offer_id, phone, buyer, stage, started_at,
                                             availability}`. **The drawer's poll**, and the
                                             reason it no longer needs to be told things: while
                                             a sale is open, `watch_hand_sale` reads that
                                             buyer's own chat every few seconds and moves
                                             `stage` to `otp_requested` the moment the bot asks
                                             for the code — matched on buyer **and** number
                                             **and** a time after the sale started, so one
                                             operator selling three numbers advances the right
                                             one. A read, so it survives a refresh, a closed
                                             drawer and a backend restart; the state is on the
                                             offer row, never in the page. `start` returns the
                                             same shape and is idempotent, but polling a POST
                                             that reserves an account is how a refresh quietly
                                             takes a number out of `sellable`
POST   /accounts/{phone}/manual-sale/start   {buyer} → reserves the account for a hand-sale:
                                             it becomes `offered` — which is what `offered`
                                             means — so no run's pre-flight and no second tab
                                             can take it mid-sale. **Idempotent**: an account
                                             already reserved returns that same reservation,
                                             so a reload resumes the sale instead of opening
                                             another. → {offer_id, phone, buyer, stage,
                                             started_at, availability}. **409
                                             `account.with_another_buyer`** for a `held`
                                             number with an offer still open for a different
                                             buyer (review S5): the sentence names who has
                                             it. The buyer that has it is accepted
POST   /accounts/{phone}/manual-sale/handed-over  the number has gone to the buyer — sent
                                             when the operator copies it. Starts the watch on
                                             that buyer's chat and starts the clock; both used
                                             to begin when the drawer *opened*, which polled a
                                             chat the buyer had been sent nothing in and counted
                                             the deadline from the wrong end. Stamps
                                             `stage_at`; the stage stays `submitting_number`.
                                             Idempotent — a second click, a reload and a second
                                             tab all join the one watch
POST   /accounts/{phone}/manual-sale/cancel  closes a hand-sale that was not recorded. →
                                             {cancelled, availability, detail}. Before any
                                             login code was read for the sale, the account
                                             goes back to the availability it had. **After
                                             one, it is `held`** and its offer waits for a
                                             person (`manual_sale.closed_after_code`): the
                                             buyer may be signed in (**D98**, amended), and
                                             `detail` is the sentence to show.
                                             `cancelled:false` when there was nothing to
                                             close — not an error. Never overrides a fate
                                             recorded meanwhile: an account the operator
                                             marked frozen stays frozen. One filed `waiting`,
                                             `duplicate` or with no fate after a code stays
                                             there too, and its offer still waits for a person
                                             (2026-12-26): none of those three is an answer
                                             about the buyer. The
                                             `release_abandoned_sales` job does the same for a
                                             reservation older than an hour, since closing the
                                             tab reserves an account by accident
POST   /accounts/{phone}/manual-sale/preview
                                 also returns {ready, readiness_blocker, readiness_checks[]}
                                 — the same checks as /accounts/{phone}/readiness. The
                                 panel leads with them because its first step hands the
                                 number to a buyer and only its third touches Telegram; they
                                 are a warning, never a blocker, since recording never dials {buyer, sign_out} → entry hint, listed price,
                                             warnings, blockers, and — for a sign-out —
                                             the confirmation token and phrase
POST   /accounts/{phone}/manual-sale         {buyer, price_cents, quoted_price_cents?, note?,
                                             sign_out, confirm_token?, offer_id?} → 201
                                             {offer_id, sale_id, availability,
                                             sign_out_task_id, replayed}. `offer_id` is the
                                             reservation from …/start and is the **idempotency
                                             key**: a second POST naming an offer that already
                                             sold answers `replayed:true` and writes nothing,
                                             so a double-click cannot book one number twice.
                                             An `offer_id` that is not the reservation now
                                             open is refused (409) rather than guessed at.
                                             So is a number another buyer may have
                                             (`account.with_another_buyer`), whether or not
                                             the drawer was opened; the preview lists the
                                             same sentence under `blockers`.
                                             Optional — a sale recorded without ever opening
                                             the drawer still works

GET    /accounts/{phone}/readiness    could this account be sold right now, and if not,
                                      what is the FIRST thing to fix? The checks, in the
                                      order in which one depends on another: credentials → exit →
                                      flood → alive → stale → other_sessions → 2FA → cleared →
                                      country → buyer; one that does not apply is left out.
                                      `stale` is a last check older than *Re-check accounts older
                                      than* (**D267**). A number that is not for sale answers
                                      `for_sale` first, with no buyer and no price. `sellable`
                                      says "in the pool"; this says "can actually be
                                      offered". Every key here has its words in
                                      `app/web/src/components/readiness.ts`, and a test
                                      fails if the two lists differ
GET    /accounts/readiness:summary    the whole inventory in one line — {ready, blockers{}},
                                      each account counted against its first blocker only
```

**Conversation classification scan.** A separate background workflow from import and from
verification: it reads what an account's chats *are* (person, bot, group, supergroup,
channel). **No message content is stored** — the two tables carry title, `@username`,
type, pinned, archived, last activity, member and unread counts, and a test fails if a
column named `content`, `body`, `text` or `transcript` ever appears on them. What a chat
*says* can be **read live**, on request, through the connected account
(`GET /sellers/{phone}/conversations/{id}/messages` below): one page comes back to the
browser and nothing is written anywhere.

```
POST   /accounts/{phone}/conversation-scan          {store_details=false} → 202 task.
                                     409 while a scan is already pending or running for
                                     this account, so a double click is never a second task
GET    /accounts/{phone}/conversation-scan          the latest scan: status, the six counts,
                                     started_at/finished_at, error. 404 before the first one
                                     — "never scanned yet" is an answer, not a failure
POST   /accounts/{phone}/conversation-scan/rescan   {store_details} → 202. A deliberate
                                     fresh scan; same 409 guard
POST   /accounts/{phone}/conversation-scan/cancel   soft-cancel: the queued task is marked
                                     dead and the scan row closes as `cancelled`. A worker
                                     already mid-scan finishes; stored rows are never deleted
GET    /accounts/{phone}/conversations              ?scan_id=&limit=  per-conversation rows
                                     (metadata only), when a scan stored details
GET    /accounts/{phone}/conversations/export.csv   ?scan_id=  the same rows as a spreadsheet,
                                     phone masked, formula-injection guarded
```

Every account row carries `country_name`, `dial_code`, `proxy_health`, `register_time` and
`reg_outcome` beside the ISO code, so a screen never has to look them up. `reg_outcome` is how
the number became an account in the registrator's own word — `registered` · `adopted` · `2fa` ·
`2fa_workable` · null — and it moved up from `AccountDetail` in §214, because it is a fact about
stock and stock is chosen from a list. `?sort=register_time` orders by it.

`?q=` matches the **number, the username and the holder's first and last name** — substring,
and case-insensitively for the two names. The names were missing until §214, which mattered
more than it sounds: §185 had taken the holder's name off the Inventory row on the stated
grounds that the search still found it.

A manual sale writes the same rows an automated one does (a run, an offer with
`source=manual`, a sale in integer cents) and marks the account sold through its own audited
door. The optional sign-out is settlement itself — token, archive, the single `log_out` —
never a shortcut.

`buyer_offerable` returns exactly the accounts a given buyer would still take (**B6**).

### Imports

```
POST   /imports/preview          {source_path, check_proxies=true}
                                 → what the import WOULD do, without copying:
                                 {found, new, duplicates, resolves_orphans, orphans,
                                  two_numbers, unreadable, legacy, by_country,
                                  items[{status, detail…}]}
                                 `two_numbers` is the pairs whose file name says one number and
                                 whose `.json` another: they are held aside, not imported. The
                                 rules are the import's own functions, so a number in two
                                 folders is one `new` and one `duplicate` here too. `warnings[]`
                                 names what was not read (more than four folders down, or could
                                 not be opened) (**D269**).
                                 `check_proxies=false` skips the synchronous exit probe —
                                 the probe is the slow part of a preview. It asks each account's
                                 own data centre through its exit; `proxy_code` `no_telegram` is
                                 an exit that opens a connection and carries no answer from
                                 Telegram (2026-12-23). Either way,
                                 `warnings[]` names each proxy account the folder's exits go
                                 through that has **no balance left**, is running low (under
                                 200 MB), or is not connected here when they need it — with
                                 how many of the folder's accounts it carries (2026-11-09;
                                 from the last balance check in memory, no provider called).
                                 Each account still imports on the provider its own file
                                 names, whatever the default is (**D97**).
                                 **Subfolders are read** (2026-09-05, §142). A delivery sorted
                                 into country folders used to return zero candidates and zero
                                 warnings — a clean, successful import of nothing, with 459
                                 pairs one level down. Bounded depth; `__MACOSX` and tool
                                 folders skipped; pairs grouped by directory *and* stem so two
                                 folders holding the same number cannot be spliced into one
                                 account. Each item carries `proxy_provider`
                                 (`kookeey`/`other`/`none`), inferred from the hostname,
                                 and `twofa_state` — `held` (the sidecar carries the cloud
                                 password) · `protected` (the registrator says one stands
                                 and did not hand it over) · `wall` (the registrator saved
                                 the session *at* the password wall and never signed in;
                                 it imports for the record and Telegram refuses it, §240) ·
                                 `timer` (that wall with the registrator's own reset
                                 running from it, 2026-11-09: `timer_running` in the
                                 sidecar — parked in 2FA Waiting undialled like the wall,
                                 with the registrator's `twofa_wait_until`/`loginable_at`
                                 date riding along as `twofa_reset_at`; on that date the
                                 registrator wipes the old account and registers the number
                                 again with one SMS, so nothing here ever signs it in) ·
                                 `reregister` (`needs_recreate`: the registrator's reset is
                                 complete, the number is free to register again and this
                                 session is deauthorised — it dials dead, and the fresh pair
                                 the registrator ships re-imports over the row) · null.
                                 **`held` is tested first**, then timer, wall, protected,
                                 reregister: `twofa_state` records where the session ended
                                 and is multi-valued, so a file with a real password *and*
                                 `session_dead` is a held pair, not an unrecoverable one —
                                 with `twofa_held`, `twofa_protected`, `twofa_wall`,
                                 `twofa_timer` and `twofa_reregister` counted over the new
                                 pairs (§236, **D84**). A protected number spends about a
                                 week in 2FA Waiting after verification; a wall or timer
                                 number is the registrator's to finish, and a wall row is
                                 re-imported by the fresh pair it ships afterwards (a pair
                                 not itself at the wall) rather than refused as *already
                                 held*. The Review step says so first. Never the password
                                 itself (I7). A `.code_hash` or
                                 `.dead_session` shipped *beside a live pair* is the
                                 registrator's own metadata, dropped as noise rather than
                                 filed as a `legacy` quarantine row (the 2FA batch ships one
                                 per pair — 1027 rows of noise otherwise); an orphan marker
                                 with no pair is still kept as evidence.
                                 It also took `scan_conversations`, removed 2026-09-07 (§183):
                                 the route never read it, `preview()` has no such parameter,
                                 and the start route turns the scan on for every import — so
                                 there was no intent to carry and nothing to carry it to.
                                 **The answer has a size (D264).** `items` stops at 1,000 rows, those
                                 that need a person first; `items_left_out` is how many rows it does
                                 not carry, and every count is of the whole folder. `exits` is how
                                 many distinct exits the pairs dial through and `exits_tried` how many
                                 of them were tried: all of them up to 48, a sample spread over the
                                 folder beyond that. The health scan after the import checks every one.
                                 The sidecars are read by eight readers, each file once.
POST   /imports/prescans         {source_path, check_proxies=true} → 202 {id, source_path,
                                 stage, done, total, error, preview} (**D264**). The same pre-scan,
                                 asked for and then asked about: it answers at once and the folder is
                                 read on a thread of its own. A folder of 40,000 pairs is minutes, and
                                 one request held open that long told the page nothing and could not
                                 be stopped. `stage` is `waiting` (another folder is being read: one
                                 at a time) · `reading` · `exits` (the pairs are read, the exits are
                                 being tried) · `done` · `failed`. A source that cannot be read is
                                 refused here, before anything starts, as at `/imports/preview`. Asked
                                 for again while the same folder is being read, it names the pre-scan
                                 already under way. **Fifty may be unfinished at once**, as many
                                 folders as `/imports/batch` takes: one more is 409
                                 `import.too_many_prescans`, not left to wait. Needs `imports.run`, as
                                 the two below, and *File Read*
GET    /imports/prescans/{id}    the same shape: `done` of `total` pairs read, and `preview` (the
                                 `/imports/preview` answer) once `stage` is `done`; `error` in words
                                 when it is `failed`. **Kept in memory**, the last 50 finished ones for
                                 30 minutes: 404 after that, or after a restart, and the page asks
                                 again. A pre-scan writes nothing, so nothing is lost with one. The
                                 answer is what the files say, so it needs *File Read* too (403
                                 `permission.capability_denied` once that is withheld)
DELETE /imports/prescans/{id}    give it up: the reading stops at the next pair, and the entry reads
                                 `failed`, *given up before it finished*. 404 for one not known here.
                                 Never refused for want of *File Read*: it is the request to read no
                                 further
POST   /imports                  {source_path, note?(≤500)}
                                 → 202 task. Every import runs the full pipeline: the
                                 request still ACCEPTS verify_after / check_proxies /
                                 scan_conversations for compatibility and IGNORES them, so
                                 a half-checked import cannot be asked for. When the copy
                                 finishes, one verify_account task is queued per new account.
                                 **Those run `verify_concurrency` at a time** (default 4, in
                                 `config.py` since the beginning and read by nothing until
                                 §142). The files are fast — 459 pairs copied, encrypted and
                                 inserted in **17.5 s**, measured — and the hours were always
                                 the proofs of sign-in, one Telegram dial each, run one at a
                                 time. Those three are the **verify lane** (**D74**); the
                                 import has a lane of its own, so it no longer blocks a selling
                                 run and is no longer blocked by one, while backups and the
                                 reconcilers still run alone
                                 and one check_proxies naming exactly the exits this import's
                                 accounts use — not every exit in the database.
                                 A second POST for a folder already in flight returns the
                                 RUNNING task rather than starting a second one.
                                 **409 `import.vault_locked` while the vault is locked**
                                 (§236): every pair is encrypted into the vault, so an import
                                 queued against a locked one could only wait — and until §236
                                 it did not wait, it ran, and filed every pair as broken
                                 (import #28: 15 of 15). The worker now defers an import task
                                 that meets the lock, like every other task, and the wizard
                                 says *Waiting for the vault to be unlocked*
POST   /imports/batch            {source_paths[1..50], note?(≤500)} → 202 {queued, refused,
                                 items[{source_path, task, already_queued, error}]} (**D264**). An
                                 import of each folder, queued in the order given. Each is still its
                                 own import, with its own run, report and health scan, exactly as if
                                 it had been sent to `POST /imports` alone; the import lane takes them
                                 one after another. A folder that cannot be read is answered in its
                                 place with `error` in words and holds up none of the others; one
                                 already queued or running, or typed twice in the list, is named with
                                 `already_queued` and not queued again. `items` is in the order sent,
                                 `source_path` as it was typed. Every folder is looked at before
                                 anything is written: looking at one is work on a disk (a `.zip` is
                                 unpacked), and the database's one writer is not held meanwhile.
                                 409 `import.vault_locked` for the whole request while the vault is
                                 locked. Needs `imports.run`
GET    /imports/key              Can the key presented deliver? (D252) — asked by the key's page
                                 (`/upload/<key>`, D255) as it opens, before any file is chosen.
                                 A remote route (`deps.REMOTE_ROUTES`); reads the key's own row,
                                 changes nothing. 200 `{ready, code, detail, name, to_the_hub,
                                 expires_at}` — `code` is null, `key.no_scope` (not an
                                 `imports.run` key), `key.no_client` (tied to no client where the
                                 hub takes deliveries) or `key.not_live`. A key that does not
                                 work at all is 401 here as everywhere. `to_the_hub`: what it
                                 sends goes on to the hub as its client's (D234), not to Imports
POST   /imports/upload           Multipart form: `file` (.zip or multipart sessions/sidecars), `note?`, `auto_start=false`.
                                 Stages the incoming archive into `deliveries/incoming/<delivery_id>/` safely outside the
                                 vault with metadata manifest and sender note. Staged archives appear on `/imports` for operator
                                 acceptance before import (does NOT auto-import). Requires `imports.run` scope.
                                 Answers 202 `{delivery_id, status: "pending_acceptance", message, archive_name, file_count, note}`.
POST   /imports/push             JSON payload: `{accounts: [{session_data, sidecar_data?, phone?}], note?}`.
                                 Accepts base64-encoded session and JSON files for programmatic pushing
                                 from local network scripts. Stages archive awaiting operator acceptance. Requires `imports.run` scope.
                                 Answers 202 `{delivery_id, status: "pending_acceptance", message, total_accounts, note}`.
GET    /imports/incoming         ?status=(pending|accepted|dismissed)
                                 Lists staged incoming partner account deliveries awaiting operator review on the Imports screen.
POST   /imports/incoming/{id}/accept
                                 Operator acceptance gate. Safely extracts files from staged delivery into
                                 `deliveries/upload_<delivery_id>` outside the vault and starts `import_path` pipeline with verify queue.
                                 Requires vault unlocked and `imports.run` scope. Answers 200 `{ok, task_id, delivery_folder, file_count, note}`.
DELETE /imports/incoming/{id}    Dismisses and permanently purges an unaccepted staged delivery archive from disk. Requires `imports.run` scope.
GET    /imports                  ?limit=(1..200)   history with counts, `batch_id` (the five digits a person
                                 reads, **D270**; `id` is what every address takes), `status`
                                 (running · completed · failed) and `error`.
                                 A cancellation is a `failed` row whose `error` reads
                                 "cancelled by operator" — that is how the list tells the
                                 operator's own stop from a real failure
GET    /imports/{id}/report      the modal payload: {batch_id, status, error, found, imported,
                                 duplicates_skipped, quarantined, orphans_resolved,
                                 by_country[], warnings[], items[], items_left_out,
                                 duration_ms}. **`items` stops at 1,000 rows (D264)**: an
                                 import that fits is answered whole and in order; a larger
                                 one with the rows that need a person first, and
                                 `items_left_out` says how many rows it does not carry. The
                                 counts and `by_country` are of the whole import, counted by
                                 the database. `report.csv` below still has every row
GET    /imports/{id}/report.csv  ?errors_only=  one row per artefact as a spreadsheet
                                 (`batch-<batch_id>-report.csv`), phone masked, formula-injection guarded. `errors_only=true`
                                 narrows it to the rows that need a person
GET    /imports/{id}/scan        the health scan so far: {total, checked, pending, admitted,
                                 rejected, sellable,
                                 outcomes{alive,dead,banned,needs_2fa,unreachable,pending},
                                 proxies[{host,port,health,accounts,countries,code,detail,
                                 credentials}],
                                 duplicates, twofa_wall, twofa_waiting, twofa_reset, shared,
                                 availability{}, done, verification_skipped}
                                 `twofa_waiting` is counted by the rule of Inventory's tab,
                                 and `twofa_reset` is how many of the accounts with a cloud
                                 password a 7-day reset is coming for.
                                 `shared` is the accounts another device is signed in to as
                                 well, by their last check (2026-12-26).
                                 `rejected` is the rows set aside as `dead` or `banned` and
                                 `admitted` every other row, so the two add up to `total` —
                                 the History table's own rule, counted off the accounts since
                                 §262 (it read the quarantine table, which **D69** stopped
                                 writing, and said 0 beside 36 dead).
                                 `twofa_wall` is how many of this delivery the registrator
                                 had saved at the cloud-password wall — never signed in —
                                 which `GET /imports` also carries per row (§240). Counted
                                 over the accounts this import admitted, **beside** `rejected`
                                 rather than inside it: the wall is known at admission and a
                                 refusal after the dial, so a wall session that verifies alive
                                 is in the first and not the second.
                                 `outcomes.needs_2fa` is filed by **availability** since
                                 §236 — a `locked_2fa` row, or one waiting on its reset —
                                 whatever the dial answered: a signed-in session with a
                                 cloud password dials `alive` (**D84**), and bucketing by the
                                 dial alone is why this count had never once been non-zero.
                                 `total` counts accounts this import took **custody** of,
                                 including any since removed by D41, so the denominator does
                                 not shrink while the scan runs. `admitted` is what is still
                                 inventory; `rejected` is what Telegram refused, counted from
                                 the quarantined pairs because those rows no longer exist.
                                 `countries` is what tells two exits apart when the provider
                                 hides the country inside the credential (I7 forbids showing
                                 the credential itself)
                                 **`proxies` is one row for each endpoint and health (D264)**,
                                 200 at most, grouped by the database: `credentials` is how
                                 many exits the row stands for. A provider that varies only
                                 the credential gave every account a row of its own, 40,000
                                 for one import, each fetched by itself on every poll
                                 `verification_skipped` is the honest answer when the import
                                 ran with `verify_after=false`: there is nothing to wait for,
                                 so the screen says so instead of spinning
POST   /imports/{id}/rescan      re-prove every account from this import and dial the exits.
                                 Also the repair for an import taken in before §240: each
                                 account's sidecar is read from the vault and a session the
                                 registrator saved at the cloud-password wall gets its note
                                 line, its item detail and its flag — `wall_named` says how
                                 many — before the re-dial lands under it. A row with no API
                                 credentials is left out of the re-dial and counted,
                                 `undialable` (§258); so is a row in 2FA Waiting for a password
                                 nobody here holds — no health check for it — `twofa_waiting`
                                 (todo.md §3). An account whose check still waits in the
                                 queue is not queued a second time: `already_queued`
                                 (2026-12-26). Answers {verify_queued, already_queued,
                                 proxy_check, wall_named, undialable, twofa_waiting}
POST   /imports/{id}/stop        *Stop importing* (2026-11-09): everything this import still
                                 has running, from one button. A live `import_path` task for
                                 the run is cancelled as `POST /tasks/{id}/cancel` does it —
                                 the importer stops at the next pair, what was copied stays,
                                 the folder is untouched — **and no scan is scheduled for
                                 what it copied**; until then *Cancel* stopped the copy and
                                 the worker started the health scan anyway, hundreds of
                                 dials the page had no button for. Every `verify_account`
                                 (and fresh-exit retry) not yet started for the import's
                                 accounts goes DEAD with *stopped by the operator* on it,
                                 and the `check_proxies` queued with them too; a dial already
                                 leased finishes and records its verdict (a thread cannot be
                                 interrupted mid-dial, B23). Idempotent: on a run with
                                 nothing left running it answers zeros, not a conflict.
                                 Needs `imports.run`, the rule *Cancel* follows. Answers
                                 {import_id, copy_stopped, stopped, finishing,
                                 exit_checks, source}. `source` says whose files the copy
                                 was reading (review I4): `folder` — the operator's own,
                                 untouched · `delivery` — an archive sent to the app, whose
                                 unpacked tree is removed and whose archive is **kept**,
                                 the delivery going back to `pending` with `stopped_at` so
                                 it can be accepted again for the rest · `archive` — a
                                 `.zip` of the operator's, untouched. The same for a cancel
                                 before the import started and for an import that gave
                                 up: only a *finished* import removes a delivery's
                                 archive. The scan then reports the withdrawn rows as
                                 `stopped` (and `outcomes.stopped`) — neither checked nor
                                 waiting, so `done` can turn true — and `rescan` asks for
                                 them
POST   /imports/{id}/open-folder show this import's delivery folder in the machine's own file
                                 manager (§234). **Takes no path** — the server reads the
                                 row's own `source_path`, so the endpoint cannot be pointed
                                 anywhere; a path in the body would be file-manager-as-a-
                                 service on a host holding a credential vault. A folder that
                                 has since been tidied away answers `import.folder_missing`,
                                 and one Windows would not show `import.folder_not_shown`,
                                 with its reason and the path, as the log folder's does
                                 naming the path it looked for, which is the operator's real
                                 question — *which drive to plug back in* — not a 500
GET    /imports/folders          the deliveries' own neighbours, newest first (≤40): the
                                 immediate subfolders of every parent a recorded import came
                                 from, plus the configured import roots — `{path, name,
                                 parent, modified_at, pairs, imported_as, imported_at}` (§237).
                                 A list to pick from instead of a path to type; a folder
                                 already imported is marked, not hidden (B1). **Nothing in it
                                 comes from the browser** — the same argument as open-folder
GET    /imports/active           unfinished runs, newest first (≤30, five until **D264**: a
                                 dozen folders are queued together now), each with
                                 `processed` and `total` — the pairs counted and the pairs
                                 in the folder, from the task's own progress, null where
                                 there is none — and with its live
                                 worker task when one exists — `task_id: null` for a run a
                                 crashed process abandoned — plus every queued or starting
                                 `import_path` task that has no run row yet, as
                                 `import_id: null` with its `task_id`, `source_path` and
                                 state. This is the refresh-recovery hook: the page reads
                                 it on mount and resumes polling instead of depending on
                                 transient browser state; a run row exists only once the
                                 worker has started, so without the task entries a queued
                                 import vanished on refresh
GET    /quarantine               ?reason= ?import_id= ?files_only=
                                                   what was skipped and why   (F1, F2)
                                 `files_only` drops the two reasons that are about a number
                                 rather than a file. Nothing writes those two any more
                                 (**D69**: a refusal keeps the account's row and its pair stays
                                 in the vault) — they are the record of every number refused
                                 before that, and those numbers are rows again, in
                                 `GET /accounts?disposition=dead`.
POST   /quarantine/resolve       {ids | reason} -> mark open items as seen. NOTHING IS
                                 DELETED: the files stay in data/quarantine/ with the verdict
                                 Telegram gave, which is what separates quarantine from a
                                 silent skip (F1, F2). `resolved_at` had exactly one writer
                                 until now -- a later import supplying an orphan's missing
                                 half -- so the artefacts that actually fill a quarantine, the
                                 sessions Telegram refused (D41), counted for ever. Asking for
                                 neither ids nor a reason is a 400: there is no "empty it"
GET    /onboarding               the six steps from an empty app to selling live, each read
                                 from the tables: seller · proxy · import · verify · prices ·
                                 live. `proxy` is done when a kookeey or a NodeMaven account is
                                 connected, and `providers` names them (D243); `source` says
                                 where kookeey's identity comes from (app · env · null,
                                 todo.md §9), and is app for NodeMaven alone. `setup_done_at` is
                                 when seller and proxy were first done together on this
                                 installation, kept whatever is connected later: the guided
                                 setup is not drawn again after it (D243). **The first read that
                                 finds it so writes that one line down**, whoever asks, a key
                                 with no scopes too; an older installation's date is taken from
                                 the audit trail. No step asks for the
                                 safety guard to be off — `live` counts the active buyers with
                                 *Live runs* on, one switch since D266: both of its fields, which
                                 is what a live run needs since §275 (§151). `seller` and
                                 `proxy` point at their connect flows (`?connect=1`,
                                 `?tab=proxy&provider=1`)
```

**Long-running work can be stopped and restarted.** Both endpoints accept `import_path` and
`conversation_scan` tasks — the two kinds that can run long enough to want stopping. `cancel`
also takes a **`sell_run` while it is still `pending`** (2026-11-18): a run held back because
every connected account is mid-run, or put back by the worker, has sent nothing and has no run
row. Once leased it is refused, `409 run.already_started` — the run may be talking to a buyer,
and is stopped from its console (`POST /sell/runs/{id}/stop`). The withdrawal is
compare-and-set, as the worker's claim is, so the two cannot both win. `retry` never takes a
run: a second run over the same numbers is a re-offer nobody asked for. Whoever may start a
run may withdraw one (`sell.run`), as an import is its importer's (`imports.run`).

```
GET    /tasks/{id}               one task: state, attempts, last_error, result. A `sell_run`
                                 names its run in `result.run_id` from the moment the run row
                                 exists — while the run is still going, not only once it ends
                                 (2026-11-18). The Sell dialog follows that, and no clock
POST   /tasks/{id}/cancel        soft-cancel a PENDING/LEASED task. The worker never starts
                                 a DEAD task, and any unfinished run or scan row the task
                                 left behind is closed here so nothing reads "running"
                                 forever. A task already done cannot be undone from here
POST   /tasks/{id}/retry         re-queue a failed or dead task. An import **carries on
                                 with its own run** (review I3, 2026-11-12): the pairs that
                                 run already answered for are not read again, the rest are,
                                 and the row ends *completed* with the whole delivery's
                                 counts — so a retry after *Stop importing* continues where
                                 it stopped. It used to open a fresh run in which everything
                                 already taken was a duplicate. A scan reuses its own
                                 `scan_id`, so a retry replaces its rows instead of doubling
                                 them. Clears any dismissal: a task queued again is not one
                                 anybody has accepted the failure of
POST   /tasks/{id}/dismiss       accept that a DEAD task will not succeed, and stop being
                                 told about it. `dead` is terminal, so "background work gave
                                 up" counted the row for ever and retry was the only exit --
                                 no exit at all for work that fails the same way every time.
                                 Changes nothing else: the state stays `dead`, the error and
                                 the attempt count stay readable. 409 on any other state,
                                 because a pending task may yet run. Called by *Dismiss* on
                                 Settings -> Lanes -> *Work that gave up* (5c-1)
GET    /tasks:dead               every DEAD task nobody has looked at, newest first: id, kind,
                                 phone, about (the number, or an import's folder),
                                 last_error, attempts, gave_up_at, retryable (whether
                                 /retry will take it: an import or a chat scan). Exactly what
                                 the bell's "background work gave up" counts. A task withdrawn
                                 on purpose (Cancel, Stop importing, a cancelled chat scan, a
                                 deleted account, a closed hand-sale, the checks switched off
                                 at startup) is DEAD *and seen* (`Task.withdraw`), so it is
                                 never here and never rings the bell. Any signed-in caller
```

### Buyers, dialogues and markers

```
GET    /buyers                       + offerable counts, price freshness, live_runs_enabled,
                                       peer status, transport, each buyer's own books per
                                       connected account, and `sales_by_account[]` — our sales
                                       and offers with the buyer per account they went through
                                       (`phone: null` for none), so a card scoped to the
                                       connected account shows that account's trading rather
                                       than the installation's all-time figure (§159)
GET    /buyers/{key}                 one buyer, same shape as a row of the list
PATCH  /buyers/{key}                 {active, live_runs_enabled,
                                     supports_automated_settlement, requires_sign_out,
                                     short_name, notes}. `short_name` is the buyer where
                                     there is no room for `display_name` — Inventory's
                                     *Worth* cell. Blank clears it, and cleared means
                                     *use the display name* rather than *show nothing*
POST   /buyers/{key}/pin-peer        resolves the handle once and pins the id       (B13)
POST   /buyers/seed                  insert the buyers the app knows; never overwrites, and
                                     leaves out one that was deleted here
GET    /buyers/templates             the pre-configured buyer templates the guided *Add
                                     buyer* flow offers: {key, name, description, transport,
                                     commands{}, requires_sign_out, verification_seconds}
                                     (2026-10-11)
GET    /buyers/{key}/health          one buyer's connectivity, read live: {key, display_name,
                                     bot_handle, peer_id, peer_pinned, peer_pinned_at,
                                     connected, reachable_accounts_count, reachable_accounts[],
                                     last_message_at, last_price_update_at, status} — the
                                     card's Health icon
GET    /buyers/{key}/markers         ?include_retired=
POST   /buyers/{key}/markers         {kind, pattern, is_regex}
DELETE /buyers/{key}/markers/{id}    retires (never deletes)                        (N4)
POST   /buyers/{key}/markers:test    {kind, pattern, is_regex}
                                     → {total_checked, newly_destructive, is_dangerous, changed[]}
POST   /buyers/{key}/reconcile       → 202 task: ingest the buyer's own messages
POST   /buyers/{key}/reconcile:preview  what it *would* change, computed and rolled back
POST   /buyers/{key}/countries/{iso}/close  {note?} → {buyer, country_iso, closed_by, note,
                                     since}. Stop offering this country to this buyer
                                     until it is opened again (§242): the price stays on
                                     record, the pre-flight refuses with *you closed DE
                                     for this buyer*, and the hourly price sync cannot
                                     reopen it — only the call below does
POST   /buyers/{key}/countries/{iso}/open   lifts **your** close and leaves whatever the
                                     buyer published standing: a *Full* on their own list is
                                     theirs to take back, and deleting it here sent runs into
                                     a full country. The row goes when neither side is left.
                                     Refuses a code that is not two letters, as close does
```

`live_runs_enabled` is on `PATCH /buyers/{key}` and nowhere else. It had no setter at all
until 2026-08-26 — the service function existed, no route called it, and every other write
set it to false — so an automated live run was unreachable through the product.

**`live_runs_enabled: true` sets `supports_automated_settlement` with it** (**D266**, 2026-12-26), and is
refused whole for a buyer with no selling script. `false` leaves the second field as it is. Asking for
`live_runs_enabled: true` and `supports_automated_settlement: false` in one request is a 409.

**`POST /buyers` takes only what was said** (2026-12-26): a field that is left out comes from the template. For a
bot the app knows, by its handle, the script, commands, transport, sign-out and waiting time are always the app's.

`supports_automated_settlement` is the other half of the same pair (**D53**) and had the same
fault for longer: not on this body, written by no route, and rendered on the Buyers page as a
read-only tag. It cost NewOne its whole automated path — seeded manual-settlement under
**D20**, given a real hand-over by §272, and then unreachable, because the only two ways to
move the flag were SQLite by hand and a migration. Both fields are on this body and
both go through their own audited setter. A marker edit resets `live_runs_enabled` (**C1**)
and deliberately leaves this one alone: it governs settling unattended, not the rules a dry
run read.

`markers/test` is the endpoint that prevents the accident this whole system guards against: it
reports how many past transcripts would newly classify as `sold`/`duplicate` — i.e. how many
accounts this edit would have destroyed.

### Prices

```
GET    /prices                       ?buyer=&include_delisted=  every row a run can route to:
                                     price, capacity, qty, source, age,
                                     and `closed_by` — `"operator"` where you shut that
                                     country for that buyer (§242), null otherwise
POST   /prices/refresh               ask every active buyer and read every channel
POST   /buyers/{key}/prices/refresh  ask one buyer now, through the connected account
POST   /buyers/{key}/prices          paste a /list or /cap reply in
GET    /prices/alerts                drops, disappearances, parse failures, and receipts under
                                     the list a run's number went at (`receipt_below_list`,
                                     **D141**: `from_cents` the list, `to_cents` the receipt).
                                     The bell carries the last as its own notice,
                                     `receipts_below_list`, which reading acknowledges
POST   /prices/alerts/{id}/ack       acknowledge one. No screen calls it; the bell uses the
                                     batch below
POST   /prices/alerts:ack            {ids[]} → {acknowledged, ids}: the alerts a notice stood
                                     for, sent when the notice is marked read in the bell
                                     (§259). Ids already acknowledged are passed over and not
                                     counted, an unknown one is ignored — the alert may have
                                     closed itself a moment before. Needs `sell.run`, as the
                                     single one does. A `price_drop` also closes itself when
                                     the price is back where it fell from, and a `short_list`
                                     when a whole list arrives
GET    /prices/history               ?country=es&days=30&buyer=&seller=  one country, every
                                     buyer, as a step through time: consecutive equal
                                     observations collapse into one point, the last point is
                                     the price now — plus the priced sales made there in the
                                     window, scoped like the Sales page (**D58**, **M13**)
GET    /prices/changes               ?hours=24  the last move per buyer × country inside the
                                     window, newest first: from, to, when, direction
GET    /prices/moves                 ?hours=168&limit=400  *every* move inside the window,
                                     newest first, whichever country — the beats of the
                                     Prices page's pulse strip (§169); a key's first row
                                     inside the window is read against its last row before it
GET    /prices/sparklines            ?days=30  daily closes per `buyer:country`, oldest first,
                                     a day with no observation carrying the last one forward
GET    /prices/best                  ?country=de&max_age_hours=6  **who pays most for each
                                     country right now**, best payer first: the winner, what
                                     it pays, why it won ("pays 0.15 more than tg_get2"), how
                                     old that price is, and `alternatives` — every other buyer
                                     with its own blocking reason (`country full`, `no price`,
                                     `buyer inactive`, `price 41 min old`). Independent of
                                     stock, which is what makes it different from the matrix
                                     below (**D75**). A country nobody prices answers with
                                     `buyer: null` and a reason rather than being omitted, so
                                     *"nobody wants Cape Verde"* and *"you spelled it wrong"*
                                     (409) are different replies
```

The buyer × country matrix is `POST /sell/overview`, not a `/prices/matrix` — it takes a
filter, so it is a POST. It answers the same question as `GET /prices/best` **about stock you
hold**: it takes a count per country and returns expected revenue, so a country with no
accounts in it is absent. That is right for the sell dialog and useless to a caller asking
what the market is doing, which is why both exist.

### Selling

```
POST   /sell/overview            {filter | account_ids}
                                 → {countries:[{country, per_buyer:{key:{count, price_cents,
                                    qty_available, expected_cents, blocked_reason?}}}],
                                    best_buyer_per_country, expected_total_cents,
                                    price_staleness}
POST   /sell/runs/preview        {buyer, phones[], limit, dry_run}
                                 → {candidates[], count, per_country, expected_revenue_cents,
                                    rules_version, warnings[], blockers[] (nothing can run),
                                    live_blockers[] (a dry run still can), skipped[] (each ticked
                                    account the run will not take, with its reason and its
                                    `kind` — `flood_wait` is a number Telegram has asked to
                                    wait, **D103**; `sold_before` a number another buyer has
                                    a sale for that it has not refused, naming that buyer and
                                    the date, **D140** — the set the token does not cover).
                                    **One check with the run's pre-flight** (`selling.stop_for`,
                                    **D143**): every number the pre-flight would stop is named
                                    here with the same words, so `count`,
                                    `expected_revenue_cents` and the token cover only what the
                                    run will offer. Kinds: `not_sellable` · `twofa_gap` ·
                                    `no_script` · `already_sold` · `sold_before` ·
                                    `already_offered` · `rehearsing` · `country_full` ·
                                    `country_closed` · `prefix` · `never_verified` · `stale` ·
                                    `awaiting_clear` · `shared` · `flood_wait` · `no_exit` ·
                                    `dead_exit` · `unreachable`, and `unknown_phone`,
                                    confirm_token?, confirm_expires_at?,
                                    confirmation_phrase?} — the phrase is still sent and no screen asks
                                    for it since D90 (a tick names the buyer instead). The token is issued over exactly the
                                    accounts `selling.eligible` would take, and the run verifies
                                    it against the same set (B15). Safe mode is not a blocker: a
                                    confirmed run opens the door for its own accounts (D48)
POST   /sell/runs                {buyer, seller_account_id, account_ids, limit, dry_run,
                                  retry_tried, sign_out_at_end, confirm_token}  → 202 run
                                 `sign_out_at_end` (live only, default false): hold every
                                 sign-out until the batch is handed over, then sign out only
                                 the accounts the buyer received (WORKFLOWS §4.3). A live run's
                                 task carries `confirm_set_hash` and `confirmed_phones` — the
                                 numbers the token covered, never the token — and offers those
                                 only; at its start they are held to the stable tier (sold,
                                 held, set aside, in another sale, paid, offered meanwhile:
                                 refused, B15), and the rest of the pre-flight is each
                                 number's turn (D143, amended 2026-11-18)
GET    /sell/runs                ?state=&buyer=&page=
GET    /sell/runs/live           ?limit= — every workflow as a card, newest first: `RunOut`
                                 plus `display_name` (the buyer in words), `done` (offers that
                                 have *come back*, which trails `offered` on a live run) and
                                 `current` — the one account the run is talking about this
                                 second: `{offer_id, phone_masked, country_iso, country_name,
                                 stage, stage_at}`, `null` once the run is over. Deliberately
                                 one request for the whole board: a `/live` call per card
                                 re-sends every transcript twice a second to draw one line.
                                 Finished runs stay in the list — a board that empties when
                                 the last run ends is a board you cannot check afterwards
GET    /sell/runs/{id}/live      the run as it happens — what the console watches. Per offer:
                                 `stage` (the live position in the buyer's own sequence:
                                 submitting_number → awaiting_otp_request → otp_requested →
                                 reading_code → code_sent → awaiting_receipt → account_received
                                 → buyer_processing), `stage_at`, `state` (the ledger's
                                 lifecycle), `verdict`, `handover_ack`/`signed_out`,
                                 `contacted` (whether a message ever reached the buyer about
                                 this account — `false` on an offer that failed at pre-flight,
                                 which the console reads as *Not contacted*, not *Answered*),
                                 the `sale` (deadline, verified, blocked, and `rejected_at` —
                                 the buyer refused it after the hand-over, **D62**; sent since
                                 2026-11-18) and the `timeline` — the
                                 transcript written as it goes. Five dimensions, kept apart on
                                 purpose; the login code is never in any of them. Per run:
                                 `skipped[]` (ticked, never taken, with reasons — kind
                                 `not_confirmed` for one the preview had left out that could
                                 go by the time a queued run started), `error`
                                 (why a `failed` run failed, one line) and `seller_phone` /
                                 `seller_label` — which connected account it speaks through,
                                 the fact that tells two open consoles apart now that runs
                                 overlap one per account — and `sign_out_at_end`, the mode
                                 it was started in, which the stop's words depend on: an
                                 emergency stop leaves what the buyer received held and
                                 signed in (2026-11-18, F1). The board's cards carry it too
POST   /sell/runs/{id}/stop      sends no new number. The run reads the stop between
                                 accounts and just before a number goes out; once the
                                 number has gone, the account finishes — the code, the
                                 receipt, the sign-out — and the run stops after it
                                 (**D130**). Only the emergency stop below reaches inside an
                                 offer and keeps a held login code back. Nothing is ever
                                 stopped mid-settlement.
                                 A number the run was still preparing — its connection
                                 being opened, nothing sent — is kept back: the offer is
                                 `aborted`, verdict `stopped` (`run.stopped`), and the
                                 number is not counted as offered (review S4). The same
                                 for the emergency stop below
POST   /sell/runs/{id}/emergency-stop  the run in RunOut shape, `emergency_stopped` set:
                                 abort now, skip every account not yet handed over. The
                                 account inside the one-way door still finishes its
                                 settlement; nothing is left half signed out (bugs.md §15;
                                 since 2026-11-03 a stop that lands during the batch sign-out
                                 is finalised as *stopped*, not *completed*). Needs `sell.run`
GET    /sell/recovery            what the last recovery pass found; a read, never a pass
                                 (it used to *run* the pass, which aborted whatever offer
                                 was in flight — 2026-11-01)
POST   /sell/recovery            run the recovery pass now, the one startup runs; 409
                                 `run.in_progress` while any run is running. Needs `sell.run`.
                                 Both are *Recovery* on Live runs (5c-3)
GET    /offers                   ?verdict=&run=&unreviewed=&limit=
GET    /offers/{id}/transcript   the verbatim exchange behind a verdict
POST   /offers/{id}/review       {note} — clears it from the review queue
POST   /offers/{id}/settle       → 202 task: resume a settlement that stopped mid-door.
                                 Asked by a person, it opens the account's own safety
                                 window for an offer the door would take, and the task
                                 carries `by_a_person`, so the worker opens it again for a
                                 resume that outlived a restart or a sign-out that failed
                                 (**D131**). A key may queue it and opens nothing: with safe
                                 mode on, a program does not sign a number out. Needs
                                 `sell.run`
```

A run is stopped, not paused: `run_offers` checks the flag *between* accounts, so the one it
is working on finishes its settlement rather than being abandoned half-way through the
one-way door.

### Sales and money

```
GET    /sales                    ?from=&to=&buyer=&country=&seller=&status=&priced=&page=
                                 each row carries `verification_deadline_at`, `verified_at`
                                 and `blocked_at` — the last set when the buyer will not verify
                                 while our session is live (TG GET's active-session "wait 24
                                 hours"), so the Window reads "blocked — sign out". CSV too.
                                 `seller` takes four shapes: omitted (every sale on the
                                 books — the API's shape; no page uses it since §175), `here`
                                 (through any account this app still holds — a signed-out
                                 one included, since its row and history stay), `none`
                                 (through no account: reconstructed from a deleted account's
                                 chat, or recorded by hand with no observed seller), or one
                                 account's phone. A deleted account's sales stay on the books
                                 by design, and without a scope they read as the current
                                 account's trading.
                                 `status` ∈ verified · pending · blocked · rejected, and
                                 `priced` ∈ priced · unstated — the same definitions the
                                 summary counts with, so a figure on a tile opens as rows.
                                 An unrecognised value selects everything: a typo in a URL
                                 must not read as "there are no sales".
                                 **`said` is what the buyer actually wrote** about this number
                                 — its confirmation verbatim (`🎉 Congrats +14734059404 Add
                                 0.60$`) or, once `rejected_at` is set, its refusal. Off
                                 `Sale.raw_price_line`, which every sale on record carries and
                                 which reached only the CSV export before. The same field rides
                                 on `AccountSummary.sold_said`, so one sale reads the same on
                                 `/sales` and on Inventory's Sold tab (**D66**). `null` where
                                 nothing was recorded — never a guess
                                 **`price_display` is `"not stated"`, never `"$0.00"`,** for a
                                 sale whose buyer named no amount
                                 **`seller_label` / `seller_phone_masked` name the account it
                                 was sold through** — one of the operator's own, from
                                 `/profile`. The picker says this for the whole page; the row
                                 says it per sale, which is the only reading that works with
                                 *All accounts* chosen. `null` on both is the picker's third
                                 choice — *not traceable to an account* — and is never guessed
                                 at: same outer join, same refusal, as `earned_by`
                                 **Omitting `from` means all of it.** It used to mean the last
                                 30 days — the **C8** bug this module's own docstring says it
                                 exists to avoid — so the total silently shrank each day as
                                 the window slid forward over real history
GET    /sales/summary            ?from=&to=&seller=  → {count, gross_cents, net_cents,
                                 verified_*, pending_*, blocked_*, rejected_*, quoted_*,
                                 adjustments_cents, unpriced_count, unpriced_verified_count,
                                 elsewhere_count, by_source{}, by_account[], per_buyer[],
                                 per_country[]}. Takes the same `seller` filter as the list, or
                                 the tiles describe a different population from the table
                                 under them. `by_account` is the window split by the account
                                 it went through — **unfiltered**, one entry per account with
                                 `authorized` and `is_default`, plus a `phone: null` entry for
                                 the sales traceable to none — so the account picker can print
                                 every choice with its count before one is chosen (§159)
                                 **Money is split by what has happened to it.** `gross_cents`
                                 is every sale not refused added together — *what was agreed* —
                                 and reads as *what came in*; the two differ by every sale
                                 still inside its verification window, which a buyer can still
                                 refuse. **A refused sale is no money anywhere here** (since
                                 2026-11-18): not in `gross_cents`, `net_cents`,
                                 `adjustments_cents`, `daily` or the two breakdowns, though it
                                 is still counted in `count` and `rejected_*`. `per_buyer` and
                                 `per_country` rows carry `net_cents` — net of corrections,
                                 what the bars draw — beside `gross_cents`.
                                 `overdue_count` is the waiting sales past their deadline and
                                 `overdue_blocked_count` the blocked ones past theirs: stuck
                                 all the same, and on the bell's overdue notice (**D142**).
                                 `verified_*` is received, `pending_*` is owed, and the four
                                 states partition the window exactly (counts and cents both).
                                 `elsewhere_count` is what was earned through accounts no
                                 longer held; `unpriced_count` is the sales whose buyer never
                                 named an amount (BOT - STAR: 144 of them here, all confirmed,
                                 contributing to no money total at all)
GET    /sales/{id}/receipt       the raw buyer confirmation, verbatim. Read on Sales: a row
                                 opens the sale, with the exchange it was made in (5c-3)
POST   /sales/{id}/verify        marks the buyer's credit as observed               (B18)
                                 — and, like the buyer's own credit, clears a refusal read
                                 before it, so a row is never verified and refused at once;
                                 what was overruled is on the audit line (2026-11-18). All of
                                 it, through the credit's own step (`refusals.overrule`, the
                                 review of the merge): the offer reads `sold` at what the sale
                                 is worth, the number a spam refusal set aside — and nothing
                                 moved since — is sold, and the run is counted again
POST   /sales/{id}/unverify      clears it again — the mirror, for one marked in error.
                                 NOT "the buyer refused": that is `rejected_at`, a different
                                 fact with a different cause, and no undo should write it.
                                 Reconciliation may set `verified_at` back from the buyer's
                                 own message, which is correct — this clears what a *person*
                                 asserted, not what a buyer said
POST   /sales/{id}/refuse        {reason, note?} — a **person** marks a sale refused (**D142**):
                                 `reason` ∈ `refused` (the buyer refused it where this app
                                 does not read) · `unpaid` (the window passed, it will not
                                 pay) · `mistaken` (recorded by mistake) · `other` (the note
                                 says what; required then). Writes `rejected_at` through
                                 `refusals.refuse_by_hand` — the buyer's refusal's own step —
                                 so every figure reads it as a refusal and **D140** no longer
                                 holds the number back for it; the account stays where it is
                                 (a sold number stays sold, one set aside is released by
                                 hand); audited `sale.refused_by_hand` with the reason and
                                 the note. A paid sale is not (409: put it back to waiting
                                 first); a refused one answers as it stands. A
                                 program's key is refused (403). Needs *Adjust sales*
POST   /sales/{id}/unrefuse      takes back a refusal a person marked (`sale.unrefused`); the
                                 buyer's own refusal is not undone here (409). *Mark
                                 verified* is the other way back, for money that came.
                                 `GET /sales/{id}/receipt` says which with `refused_by_hand`
POST   /sales/{id}/adjust        {delta_cents, reason} — a signed row, never an edit (B19).
                                 *Correct this sale*, in the same dialog as the receipt (5c-3).
                                 No UI door since 2026-09-01: the Sales actions column is
                                 verify/unverify only, by request
GET    /sales/export.csv         ?from=&to=&seller=&reveal=   (no secrets; phones masked by
                                 default, in the buyer's words (`raw_line`) too; `reveal=true`
                                 gives both whole). **`paid_cents` adds up to the page**
                                 (`net_cents` of the summary): corrections included, 0 for a
                                 refused sale, blank where no figure was ever stated. Until
                                 2026-12-25 it was the booked figure of every sale, which is
                                 `booked_cents` now. `status` is the word `/sales` takes, so
                                 what is owed can be told from what is credited; with it came
                                 `corrections_cents` and `rejected_at`, all four at the end;
                                 `seller` takes the list's shapes, so the file is the page —
                                 and it carries `sold_by` beside `buyer` for the same reason,
                                 a column the table shows and the file omits being a file that
                                 describes a different window from the one it came from
GET    /reports/reconciliation   sales without a sign-out, sign-outs without a sale
GET    /reports/dashboard  ?tz_offset=&seller=  `seller` scopes the money exactly as
                                 `/sales` does: a phone narrows to one connected account,
                                 `here` is every account the app still holds, empty is every
                                 sale on the books. It was always the last and said so
                                 nowhere, while the chart beside the tiles asked for `here` —
                                 so when an account was deleted, 809 of 941 sales stopped
                                 being traceable and one screen reported $566.17 and $85.28
                                 for the same thirty days. The screen sends the account it
                                 follows                                             (§199)
                           ?tz_offset=  minutes to **add** to UTC to reach the operator's
                                 wall clock (Dhaka: 360), clamped to ±840. It decides where
                                 *today* and *this week* begin. Without it the day is UTC's.
                                 The tile said *today* and the query measured the last 24
                                 hours, so five sales made the previous evening counted in
                                 today's takings — 42 and $29.20 against 37 and $24.70, and
                                 the gap widened through the day                     (§199)
GET    /reports/dashboard        the tiles: sold today/week, unreviewed, money outstanding.
                                 `earned_*_cents` is what was **agreed** in the window;
                                 `verified_*_cents` is what the buyer has **confirmed**. The
                                 tile leads with the second — on the operator's own database
                                 the first read $17.00 where $1.80 had been received
GET    /reports/decay            dead-rate over time, per country                   (M9)
GET    /reports/otp              login-code success per country                     (R3)
                                 Both are the Dashboard's *Stock health by country* (5c-3).
                                 Until 2026-11-12 `received` was 0 or 1 whatever had arrived —
                                 the sum of a Boolean came back as a Boolean — so `rate` was
                                 1/asked; it is counted with a `case` now (bugs.md)
```

Each buyer's own books ride on `GET /buyers`, read from the buyer's own account page — TG GET's
`/account`, TG-Lion's `/settings` — never from our ledger (**D24**). The flattened `their_*`
fields (`their_balance_cents`, `their_account_id`, `their_sold_count`, `their_unverified_count`,
`their_rank`, `their_balance_at`) are the newest reading across every connected account;
`their_books[]` breaks them out one per account (`BuyerBookOut` = `seller_phone`, `seller_label`,
`account_id`, `balance_cents`, `sold_count`, `unverified_count`, `rank`, `fetched_at`), because a
buyer keeps a separate account — and a separate balance — for each operator Telegram it has met.
Written by the `sync_buyer_books` sync (hourly, and once on connect), not fetched on its own
request.

### Operations

```
GET    /proxies                  + health, usage count, `saved`. **Exits in service only** —
                                 a row no account we still hold dials through is retired, kept
                                 and not listed (D41 leaves an exit behind every refused
                                 number) — except a saved one, which waits for an account.
                                 **The answer has a size, and the filters are the database's
                                 (D264):** `?health=`(ok · failing = dead or degraded ·
                                 untested) `&saved=` `&kind=`(socks5 · http)
                                 `&provider=`(kookeey · nodemaven) `&usage=`(in_use · idle)
                                 `&q=`(≤200, in `kind://host:port`, the last code and its
                                 detail; `%` and `_` are searched as typed) `&limit=`(1..1000,
                                 500 when absent). A list that fits comes by host and port;
                                 one that does not, with the dead first, then the degraded,
                                 then the untested. `GET /proxies/counts` says how many
                                 match, so the page can say what it left out. The accounts
                                 of the rows are counted together: with 40,000 exits this
                                 was one count an exit, 40,004 statements and 62 seconds
GET    /proxies/counts           the same filters → {total, ok, degraded, dead, unknown,
                                 saved, matching}. The first six are of every exit in
                                 service whatever is asked for; `matching` is how many the
                                 filters leave. Nothing is built to be counted (**D264**).
                                 The tabs of the exits panel and the badge on Connects read
                                 this; the bell counts the same way, in its own statement
POST   /proxies/check            dial every exit in service now and return the same shape as
                                 GET /proxies — **while there are 100 or fewer**. No body.
                                 With more (**D264**), nothing is dialled inside the request:
                                 the check is queued in parts of 500 exits, the failing
                                 first, and the answer is **202** {queued, exits,
                                 already_queued} — the parts queued, the exits in service,
                                 and `already_queued: true` with `queued: 0` when a check
                                 asked for earlier is still running. What it finds arrives
                                 as `GET /proxies` is asked again
POST   /proxies/test             {kind?, host, port, username?, password?} → {ok, code,
                                 detail, ms}: dial Telegram through an exit typed on
                                 *Connects → Proxy*, before it is saved. Writes nothing; a
                                 failed dial is 200 with what the exit answered, a malformed
                                 exit 422 before anything dials. Needs `settings.manage`
POST   /proxies                  the same body → the saved row, in GET /proxies' shape with
                                 `saved: true`. Tested first: 422 with what the exit answered
                                 when Telegram cannot be reached through it, and nothing kept.
                                 The same exit twice is one row, re-tested; a retired one comes
                                 back. A saved exit is never retired for carrying no account,
                                 is checked hourly, and is offered in *Change proxy* — and while
                                 it carries nothing it neither trips the breaker nor raises an
                                 exit notice. Needs `settings.manage`
DELETE /proxies/{id}             take an exit off the list: retired, not deleted (it holds a
                                 sealed credential). 409 while an account we hold still dials
                                 through it. Needs `settings.manage`
GET    /proxy-provider           → the proxy account card: {provider, connected, source (`app`
                                 · `env` · null), locked, security_name_hint (prefix…suffix),
                                 developer_id, gateway, connected_at, connected_by, env_too,
                                 exits{total, ok, degraded, dead, unknown}, unreachable_accounts}.
                                 Counted by the database since **D264** (the card built every
                                 exit five times: 17 seconds with 40,000 of them).
                                 kookeey's security identity — **neither half, ever**
POST   /proxy-provider/test      {security_name, security_pass, developer_id?} → {ok, code,
                                 detail, ms}: dial Telegram through the gateway with an identity
                                 nobody has connected — an imported kookeey exit's gateway and
                                 country, a fresh session — or the default gateway with the
                                 developer id (422 asking for it when no exit is here). Writes
                                 nothing. 422 for a shape kookeey never issues (name 6–16, pass
                                 8–24, letters and digits). Needs `settings.manage`
POST   /proxy-provider           the same body → the card. Tested first and refused (422, with
                                 the exit's reason) when the gateway turns it away; otherwise both
                                 halves are sealed under the vault key in `settings`
                                 (`proxy_provider.kookeey`) and every kookeey dial resolves with
                                 them from the next one on, ahead of the environment's. Audited without
                                 either half. Needs `settings.manage`
DELETE /proxy-provider           forget it; the environment's identity, if any, is used next. 404 when
                                 nothing is connected here. Needs `settings.manage`
POST   /proxy-provider/reverify  ?provider=kookeey|nodemaven (kookeey when absent) → {provider,
                                 queued, skipped[]}: a verification for every account an exit
                                 of *that* provider left *unreachable* — the same door as
                                 *Verify*, so a row that cannot be dialled, or is already being
                                 verified, is skipped with its reason. 409
                                 `proxy_provider.not_connected` while the provider cannot fill
                                 an exit in here. A connect asks it by itself and answers what
                                 it queued as `reverified` on the card (null when it asked
                                 nothing: a NodeMaven gateway that did not carry a dial). Until
                                 2026-11-18 it read kookeey's exits whatever was connected.
                                 Needs `inventory.write`
POST   /proxy-provider/nodemaven/test
                                 {api_key, proxy_username?, proxy_password?, gateway_host
                                 (gate.nodemaven.com), ip_type (residential | mobile),
                                 filter (low | medium | high)} → {ok, code, detail, ms}: ask
                                 NodeMaven's API whether the key is real and the account can
                                 dial, then dial Telegram through **both** gateway doors at
                                 once — SOCKS5 1080 and HTTP 8080. One answering is `reachable`
                                 (`ms` is that door's); the detail names each door and what it
                                 said; neither is `api_only`; a refused password is
                                 `auth_failed`. No protocol is chosen since 2026-11-09:
                                 `gateway_port` and `gateway_scheme` are gone from the body, and
                                 an older client that still sends them is ignored, not refused.
                                 Writes nothing; since 2026-11-03 an exception is a failure,
                                 not a pass (`tests/test_the_nodemaven_probe_does_not_invent_a_pass.py`).
                                 Needs `settings.manage` and the *API Access* capability
POST   /proxy-provider/nodemaven the same body → the provider card (ProviderOut, as for
                                 kookeey). Both doors are dialled again; the door used is the
                                 first that answers, SOCKS5 before HTTP (SOCKS5 when neither
                                 does), and each door's answer is kept as `gateways` on the
                                 card — {socks5|http: {port, ok, code, ms, checked_at}}. The
                                 key and the proxy password are sealed under the vault key, and
                                 from the next dial every NodeMaven exit is composed from them
                                 through that door (`provider_exits`; a move whose exits all
                                 miss at a shut door looks at both doors and, when the other
                                 answers, moves to it and composes once more).
                                 Needs `settings.manage`
DELETE /proxy-provider/nodemaven forget the sealed NodeMaven identity → the card. Exits already
                                 minted keep their rows; nothing re-dials. Needs `settings.manage`
GET    /proxy-provider/accounts  ?refresh= → {providers: {kookeey, nodemaven}}: what each proxy
                                 account has left, read from the provider with the sealed
                                 credentials (2026-11-09) — kookeey's `/package?t=2` (traffic in
                                 GB, plan, expiry) and `/info` (balance in fen, shown as ¥);
                                 NodeMaven's `/api/v2/base/account/` (traffic in bytes, plan,
                                 whether it may carry traffic). Each provider: {connected, ok,
                                 checked_at, traffic {left_bytes, total_bytes}, funds {cents,
                                 currency, unbilled_cents}, plan {name, status, valid_until},
                                 can_dial, reason, error, warning, needs, gateway_check}. Kept
                                 two minutes; `refresh=true` asks again. Nothing is stored.
                                 kookeey's balance needs the developer ID and token (`needs:
                                 developer_token` without them). Any signed-in operator, and
                                 the *API Access* capability
POST   /proxy-provider/{provider}/check
                                 dial Telegram through the kookeey gateway once, or through both
                                 of NodeMaven's doors at once, with the connected login →
                                 {provider, ok, code, detail, ms, checked_at} — the card's *Check
                                 gateway*; the answer is kept and shown as the card's status
                                 line. NodeMaven: `ok` when either door answers, `ms` the door in
                                 use, and when the door in use did not answer and the other did,
                                 the account moves to that door and keeps it. Spends a little traffic, so
                                 it runs only when asked. 422 for any other provider. Needs
                                 `settings.manage` and the *Network Access* capability
POST   /proxy-provider/{provider}/default
                                 make a connected proxy account (`kookeey` | `nodemaven`) the
                                 default → the card (ProviderOut, now with `default`, and
                                 `is_default` on each entry of `providers`). An ordering (**D97**):
                                 offered first where a proxy account is picked — *Change proxy →
                                 From a proxy account* opens on it, and its preview marks it
                                 (`is_default` on each provider). It moves no account and composes
                                 no exit; an imported account still dials through the provider its
                                 own file names. 409 `proxy_provider.not_connected` for an account
                                 not connected, 422 for an unknown one; audited
                                 (`proxy_provider.default_set`). *Disconnect* forgets it. Needs
                                 `settings.manage`
GET    /archive/{phone}          the permanent record of a sold account — identity, import,
                                 lifecycle, sale and payment facts, cleanup status, and the
                                 preserved files' names, sizes and SHA-256 (never their bytes)
                                 (`account_archives`, `archive_files`; DATABASE.md §3.29)
POST   /archive/{phone}/restore  rebuild the account's folder on disk from the sealed archive
                                 → {phone, restored[], path}. Needs `settings.manage`
POST   /cleanup/run              {dry_run (default true), cooldown_days (7), target_phones?}
                                 → one `cleanup_jobs` row with its counts: the sold-account
                                 cleanup the weekly job runs, by hand. Deletes only a sold,
                                 payment-verified account whose archive row and files exist
                                 and verify (bugs.md §14) — a dry run reports and removes
                                 nothing. Needs `settings.manage`
GET    /cleanup/jobs             the recent jobs with scanned · eligible · cleaned · skipped ·
                                 failed counts and bytes reclaimed
GET    /cleanup/jobs/{id}/logs   one job's per-account decisions and reasons
                                 The five clean-up and archive routes are *Clean-up of sold
                                 accounts* on Settings → Scheduled work (5c-3)
GET    /lanes                    → {lanes[], sellers, worker_running}. What each pool of
                                 workers is doing right now (**D74**): `configured` (the
                                 width the operator set) beside `width` (what the balancer
                                 allows this moment), `running` and `running_kinds`, `queued`
                                 (due now) apart from `scheduled_later` (a deferred retry or
                                 a flood wait being sat out — a lane with fifty of those is
                                 idle *correctly*), `done_last_hour`, and `note` — the reason
                                 in words: *"all 2 connected accounts are mid-run"*,
                                 *"narrowed to 1 of 4 — Telegram asked for 517s; takes a slot
                                 back in 41s"*. `sellers` is the sell lane's real bound, since
                                 a width of four with one connected account is one run. One
                                 request for the whole panel, like the runs board (**D54**)
GET    /sellers                  connected seller accounts, each with its derived state
                                 (connected · paused · needs_reconnect · cooldown · error),
                                 role, chat counts and sync health                   (B28)
GET    /sellers/{phone}          one connected account, same shape as a row of the list
PATCH  /sellers/{phone}          {label?, role?(prices|offers|both), active?} — rename,
                                 re-role, or pause/resume. `active` is the pause switch,
                                 which had no handle at all before
POST   /sellers/{phone}/sync     → 202 task: re-check this account now (a whoami health
                                 check), recorded as its own sync run
GET    /sellers/{phone}/sync-runs  ?kind=&exclude=&page=&page_size=  this account's
                                 synchronisation history: health checks, price pulls and
                                 scans it fed. Page[SyncRun]. `kind` and `exclude` are
                                 comma-separated run kinds to keep or to drop. The price
                                 cron books its run against whichever account it read
                                 through, so it was 122 of one account's 160 runs, ten to
                                 a page, and put the two health checks and four scans that
                                 are about the account itself thirteen pages down. The
                                 screen asks `exclude=price_sync` unless told otherwise
                                                                                     (§197)
POST   /sellers/{phone}/first-sync → 202 {tasks:[{id,kind,state,error,outcome,note,
                                 problems,progress,running_s}]}. Everything a freshly
                                 connected account needs, queued in one go: `seller_sync`
                                 (the photo, not the chat list, which the scan reads — setup
                                 review S10), `seller_conversation_scan` (which also attaches
                                 the price channels the account already follows, by pinned id
                                 — D38), `seller_history_sync` (ninety days of buyer history —
                                 D39), `sync_prices_all`, `sync_buyer_books`
                                 (FIRST_SYNC_KINDS). The connect flow calls it itself — an
                                 account that is authorised but never synced knows none of its
                                 chats, none of its buyers' prices, and none of its own books
                                 with them. Body
                                 `{kinds?: [...]}` runs only those steps, in this order: the
                                 screen's *Try again* sends the ones that did not do their work
                                 (setup review S7). A kind not in the list is refused (422).
                                 A scan already queued or running for the account (the hourly
                                 pass) is the scan step's task, not left out (setup review S9)
GET    /sellers/{phone}/first-sync ?tasks=1,2,3  where those exact tasks got to. Correlated by
                                 the ids POST returned, never by "the most recent of that
                                 kind" — which would report the hourly price pull as this
                                 account's first sync. No ids answers `{tasks: []}`. Each task
                                 that has ended also says what it did, from its own report:
                                 `outcome` ok · partial · skipped · failed, `note` (why, or its
                                 first problem, in its own words) and `problems` (how many). A
                                 task that ended *done* may have declined or met a problem with
                                 every buyer, so `state` alone is not success (setup review S2).
                                 A `pending` task's `error` is why the worker put it back:
                                 Telegram's wait, an account in use, or — for the history, the
                                 prices and the books — the scan they wait for (setup review S6).
                                 A `leased` task has `running_s` (how long this try has run, by
                                 the server's clock) and, for the prices, the books and the
                                 history, `progress` {done, total, current}: which buyer the pass
                                 is on, of how many (setup review S5)
GET    /sellers/{phone}/first-sync/latest  this account's newest first sync, as it stands, and
                                 `requested_at`: each step is the task last queued for it, by
                                 the start or a *Try again*, back to the newest request that
                                 ran every step (read from the requests' audit rows). For the
                                 line that opens a sync again after its dialog was closed —
                                 the ids lived only there (setup review S4). None answers
                                 `{tasks: [], requested_at: null}`
GET    /sellers/{phone}/photo    the account's own profile photo as image/jpeg, no-store.
                                 404 is a real answer the card draws (no photo ≠ never looked)
GET    /sellers/{phone}/history  what is on record for this account (D39), and
                                 `every_seconds` — how often it is topped up (**D63**): its buyer-bot
                                 conversations and the posts of the price channels it follows —
                                 how many, from whom, how far back, and when last synced
GET    /sellers/{phone}/history/messages  ?buyer=&q=&kind=&page=&page_size=  the buyer-bot
                                 messages on record, newest first. `kind` filters on what a
                                 message was read as: sold · received · rejected · frozen ·
                                 deleted · blocked · full · secret_required · two_step_refused ·
                                 duplicate · code_requested · unavailable · balance
GET    /sellers/{phone}/history/posts     ?buyer=&q=&page=&page_size=  the price-channel posts
                                 on record, newest first, each with the prices it carried
POST   /sellers/{phone}/history-sync      {days?} → 202 task: read the window now — ninety days
                                 (TGSELL_BUYER_HISTORY_DAYS) the first time, only what is new
                                 after. The first sync queues it itself; a job tops up 6-hourly
POST   /sellers/login/start      {phone} → {login_id}
POST   /sellers/login/code       {login_id, code}
POST   /sellers/login/password   {login_id, password}
POST   /sellers/login/{id}/cancel  abandon a half-finished sign-in
GET    /sellers/{phone}/dialogs  bots, channels and groups this account can already reach.
                                 How a new buyer is added without hunting for a peer id:
                                 the account is already in the chat, so the id is known
                                 and can be pinned directly. 409 when the session is no
                                 longer authorised — a real error the picker draws, not an
                                 empty list a reader mistakes for "no bots"           (B13)
                                 **Dials Telegram** and enumerates up to 500 dialogs —
                                 the most flood-wait-prone call in the app. Reserved for
                                 a connect, which has no scan yet, and for an operator
                                 who explicitly asks to re-read                      (§197)
GET    /sellers/{phone}/reachable  the same answer, read off the **latest scan** instead
                                 of Telegram: the stored conversations that are a bot, a
                                 channel or a group, in `DialogOut` shape, bots first,
                                 then channels and groups by size. Private chats are not
                                 listed — neither a buyer nor a price feed can ever be
                                 one. Nothing is dialled, so a screen may open it on a
                                 tab click; the picker reads this and offers *Read from
                                 Telegram* for the chat joined since the last scan (§197)
POST   /sellers/{phone}/attach   {peer_id, key, display_name, …} → create a buyer from one
                                 of those dialogs, with its identity pinned from the start
POST   /sellers/{phone}/disconnect  forget it locally, keeping its record for a reconnect;
                                 the Telegram session is not revoked
DELETE /sellers/{phone}          delete it and everything recorded through it — scans,
                                 conversations, the buyer record, buyer books, sync runs,
                                 queued tasks. Sales stay. Telegram is not signed out; the
                                 session file goes to data/quarantine/seller_session/, not
                                 destroyed. 409 while a sale runs through the account.
                                 → {deleted, removed:{…counts}, session_file}
```

**The conversation scan, for a connected account.** The same background workflow inventory uses
(**API §4 Inventory**), reading what an account's chats *are* — never what they say. `account_id`
and `seller_account_id` share the two tables under a one-owner CHECK (**DATABASE §3.21**).

```
POST   /sellers/{phone}/conversation-scan          {store_details=false} → 202 task. 409 while
                                 one is already running for this account
POST   /sellers/{phone}/conversation-scan/rescan   {store_details} → 202, same 409 guard
POST   /sellers/{phone}/conversation-scan/cancel   soft-cancel: the queued task is marked dead
                                 and the scan row closes as `cancelled`; stored rows are kept
GET    /sellers/{phone}/conversation-scan          the latest scan: status, the six counts.
                                 404 before the first one — "never scanned yet" is an answer
GET    /sellers/{phone}/conversations              ?q=&type=&scan_id=&page=&page_size=  paged,
                                 searchable, type-filterable per-conversation rows (metadata,
                                 with the scan's `details` record). The **latest scan's** rows
                                 unless `scan_id` names another — the table used to answer
                                 with every scan's rows stacked, 4 × 97 = 388.
                                 **Newest activity first**, chats with none trailing. It
                                 ordered by `id DESC`, and rows are stored in Telegram's
                                 own newest-first order, so reversing it opened page 1 on
                                 the account's most ancient dead group                (§197)
                                 `type=group` answers **group *and* supergroup**. That
                                 split is Telegram's own history, not a distinction the
                                 operator makes, and every count beside the filter has
                                 always added them: asking for `group` alone answered
                                 13 of the 38 the number promised                     (§197)
GET    /sellers/{phone}/conversations/{id}/messages  ?limit=50&before=&q=  one page of that
                                     chat, **read live from Telegram**, newest first:
                                     {conversation_id, title, items:[{id, at, outgoing,
                                     sender, text, media, media_label, service, reply_to,
                                     edited}], has_more}. `before` pages older by message
                                     id; `q` is Telegram's own search. `Cache-Control:
                                     no-store`; nothing lands in a table; the audit log
                                     records that a read happened and how many, never
                                     the text. 404 unless the row belongs to that
                                     account; 409 when the session is no longer live
GET    /sellers/{phone}/conversations/{id}/export.txt   ?days=  the chat's last `days` days
                                     (server default 90, `TGSELL_CHAT_EXPORT_DAYS`), **read
                                     live from Telegram** a hundred messages at a time back
                                     to the window and written as the drawer shows it — a
                                     header, a line per day, `[HH:MM] Who: text`, times in
                                     UTC. Capped at `TGSELL_CHAT_EXPORT_MAX_MESSAGES`
                                     (20 000); a file the cap cut short says so at its
                                     foot. The same door as the page read: `no-store`,
                                     nothing lands in a table, the audit log records a
                                     read and a count
GET    /sellers/{phone}/conversations/{id}/export.json  ?days=  the same read, every field of
                                     every message, with the window and whether the cap
                                     cut it short
GET    /sellers/{phone}/conversations/export.xlsx  ?scan_id=  every row of the latest scan as
                                 an Excel workbook — Summary · All · People · Bots · Groups ·
                                 Channels: names, ids, usernames, links, standing flags, size,
                                 presence, mute/pin/archive state, whose the last message
                                 was. Metadata only, never content; every row, not a page
GET    /sellers/{phone}/conversations/export.csv   ?scan_id=  the same rows as UTF-8 CSV with
                                 a byte-order mark (Excel reads the names right), formula-
                                 injection guarded
GET    /sellers/{phone}/conversations/export.json  ?scan_id=  the same rows typed — booleans,
                                 nulls for what an older scan never read, ISO-8601 dates —
                                 with the account and the scan alongside
GET    /health                   version, safe mode, vault, worker, queue depth, accounts,
                                 `sellable` (live stock — what the rail badges Inventory
                                 with) and `open_quarantine` (in **numbers**, not files);
                                 since **D61** also `worker_heartbeat_at` (the scheduler's
                                 last tick), `schema_revision`, `db_size_bytes`,
                                 `disk_free_bytes`, `backups_count`, `last_backup_at`
                                 (the encrypted files only — a key file is not counted);
                                 since **D100** `backups_dir`, the folder backup sets are
                                 written to (it can be another disk);
                                 since **§235** `worker_stall_reason` — why the worker is
                                 not claiming, empty when it is. Note that `worker_running`
                                 means *taking work*, not *process alive*: a loop whose
                                 every claim raises is alive and is reported `false`.
                                 `status` is `ok` or `degraded` and `problems` says why,
                                 one sentence each (review W6): the worker is not taking
                                 work, the data disk is under 500 MB, or a scheduled job's
                                 last run gave up. **Always HTTP 200** — the launchers
                                 read that to know the server is up. It was the constant
                                 `"ok"` until 2026-11-12
GET    /jobs                     every scheduled job with its age and whether it is due.
                                 `last_run` is when it was last **queued**. What its
                                 newest task did is beside it (review W6): `last_outcome`
                                 (`ok` · `failed` · `retrying` · `running` · `queued`),
                                 `last_ok_at`, `last_error`, and `failing` — gave up and
                                 nobody has dismissed it
GET    /tasks/{id}               one task's state, result and `acknowledged_at` — what the
                                 UI polls; `started_at` / `finished_at` are the last
                                 try's own times (null while it runs, or lost with the app)
GET    /notifications            everything currently asking for a person, worst first. Every
                                 item names a screen that can act on it, and each count is
                                 about *this* installation: a sale reconstructed from a
                                 buyer's own chat is not work owed, quarantine is counted in
                                 numbers, exit counts are over exits in service, and a
                                 notice about accounts names them (`phones`, **D62** — sent
                                 since §259; the response model had not declared the field, so
                                 it was dropped). A price-cut notice names the alerts it stands
                                 for (`alert_ids`), which marking it read acknowledges. A proxy
                                 account with no balance left is `proxy_balance_<provider>`,
                                 *critical* (under 200 MB, a *warning*), from the last balance
                                 check — `read_proxy_balances`, every 30 minutes and as the vault
                                 opens (2026-11-09). Four are about the backups, read off the
                                 folder rather than off any task (**D100**): `backup_stale`
                                 (*warning*: the newest is older than three intervals — a
                                 locked vault, a full disk, a dead task and a switch left off
                                 all read the same), `backup_missing` (*critical*: the folder holds none, and the
                                 installation is older than three intervals), `backup_folder_unreachable` (*critical*) and
                                 `backup_disk_low` (*warning*: room for fewer than three sets)
GET    /onboarding               the six steps from an empty app to selling live — seller,
                                 proxy, import, verify, prices, live. There is no rehearsal step
GET    /audit                    ?entity=&action=&actor=&q=&from=&to=               (I8)
GET    /audit/actions            the action names actually present, for the filter
POST   /backup                   → 202 task: an **encrypted** database + vault snapshot and
                                 the key file that opens them (**D100**). The task's result
                                 names the three files, or says why none was written
                                 (`skipped`, `reason`): the vault is locked, the folder is
                                 not there, the disk is full. A file that could not be opened
                                 again after it was written fails the task (`backup.failed`)
GET    /backups                  every file of every backup set in the backup folder, newest
                                 first — name, `kind` (`database`, `vault`, or `key` for the
                                 key file beside them), bytes, date. Never a byte of a file.
                                 A file still being written (`.part`) is not listed
```

### Account Lab

A real Telegram for one account — Telegram Portable in the account's own profile, or the Android
app on a device over ADB — that leaves **only** through that account's exit, by a loopback
SOCKS5 bridge (`services/exit_bridge.py`). The exit is the one every dial uses
(`proxies.current_exit`); its credentials never leave the server (**I7**). Every route needs an
operator session.
**On the copy on a server** (`TGSELL_PUBLIC_URL`, **D125**) every route here is refused first, to whoever asks, with `409 server.pc_only` and one sentence — *Account Lab works on the Windows PC Saba Center is installed on, not on the server.* — and the screens leave it out (`on_a_server` in `/auth/session`; `todo.md`, V2b). On a PC nothing changes.

```
POST   /tglab/prepare/portable   {phone, resend_proxy?} → {client, account{phone, country_iso,
                                 country_name, device}, bridge{client, host, port, socks_url,
                                 exit_kind, proxy_confirmed}, launch, proxy_handed,
                                 signed_in_here, steps[]}. Starts the account's bridge on its own
                                 port — kept for good in `data/tglab/bridges.json` — and launches
                                 Portable in `data/telegram_portable/{phone}`. The proxy deep link
                                 only while the profile's Telegram has not used the port;
                                 `resend_proxy` sends it anyway. 409 `tglab.no_exit` for an account
                                 with no exit — never a direct launch; 409 `account.sold` and
                                 `account.sold_before` for a number that is sold or that a buyer
                                 has (**D140**)
POST   /tglab/prepare/android    {phone, serial?} → the same shape, plus {serial, apk{action:
                                 installed · updated · kept · none, version, package}}. `adb
                                 reverse` to the account's Android port; the APK only when the
                                 device lacks it or has an older version (read from the APK's own
                                 manifest); the deep link every time — Android's Telegram keeps
                                 one proxy for all its accounts. 409 `tglab.no_adb` · `tglab.no_device`
POST   /tglab/close              {phone} → {closed, bridge_stopped, message}. Ends the Telegram
                                 whose `-workdir` is this account's profile — no other — takes the
                                 Android port back from the device, closes the bridges and the
                                 connections on them
GET    /tglab/clients/{phone}    {portable{running, port, proxy_confirmed, exit_kind, active,
                                 connections, carried, refused, last_error, bytes_up, bytes_down,
                                 idle_s, profile, signed_in_here}, android{…, serial}} — the
                                 bridges' own counts, from memory: no process list, no adb. The
                                 page asks every 2 s. A bridge idle for 15 minutes closes itself
POST   /tglab/clipboard          {text ≤ 256} → {ok}. Writes the server machine's clipboard — for
                                 the login code, which arrives while the page is in the background
                                 and cannot write it. Never logged
GET    /tglab/softwares          what is installed: Portable (path, version), the APK (path, size,
                                 package and version from its manifest), ADB and its devices,
                                 scrcpy. No process list
GET    /tglab/android/devices · POST /tglab/android/connect {address} · /tglab/android/input-text
       {text, serial?} · /tglab/android/scrcpy · /tglab/android/install-apk ·
       /tglab/launch/apk · /tglab/open-folder · /tglab/open-profile-folder {phone}
       (the emulator routes went on 2026-11-09 with LDPlayer)
```

Removed on 2026-10-20 (`docs/TODO.md`, the Account Lab review, T2/T3) — each a Telegram that skipped the
exit, or every Telegram on the machine: `/tglab/launch/portable` (the shared profile, no proxy),
`/tglab/launch/desktop-app` (the operator's own Telegram), `/tglab/launch/desktop-installer`,
`/tglab/android/launch` (*open blank*), `/tglab/kill-telegram`, and `/tglab/prepare/stop` (now
`/tglab/close`).

### People

Who can sign in, what they may do, how they are grouped, and every time anyone tried. Every
guard is in `services/users.py`, on the server: nobody edits their own standing, an admin is
managed only by an owner, an owner only by an owner, and the last active owner cannot be
deactivated, demoted or removed. The password never appears in any response — the one
exception, the *temporary* password a reset mints, is shown once and audited without it.

```
GET    /permissions              every permission key with its label, description, whether it
                                 is owner-only, and the roles that carry it
GET    /users                    ?q=&role=&status=&team=&page=&page_size= — needs
                                 `users.read`. `q` matches username, email, name and phone
                                 Nobody is created here since D115: a person's row is made
                                 by their first sign-in through the gateway
GET    /users/{id}               one person, with resolved `permissions`, counters and the
                                 team label (**D60**: a label, never a permission)
PATCH  /users/{id}               {username?, email?, phone?, full_name?, team?, role?,
                                 extra_permissions?, active?} — each guarded on its own
POST   /users/{id}/activate
POST   /users/{id}/deactivate    their sessions end now, not at their next sign-in
DELETE /users/{id}               soft: the row stays (history names it), the name and the
                                 address are freed. Sessions end
GET    /users/{id}/avatar        the picture, or 404 meaning initials
GET    /users/{id}/login-history ?status=&page=&page_size= — needs `audit.read`
GET    /users/{id}/login-stats   totals, firsts, lasts, lockout, devices seen, and `daily` — the
                                 last thirty days, every day present — needs `audit.read`
GET    /login-history            ?user_id=&status=&q=&from_=&to=&page=&page_size= — everyone's
                                 attempts, newest first. Needs `audit.read`
GET    /login-history/stats      installation-wide figures: signed in / failed / locked out
                                 over 24h, 7d and all time; people signed in this week;
                                 names that matched nobody this week

GET    /me                       the signed-in person. 409 for a passphrase-only session
PATCH  /me                       {username?, email?, phone?, full_name?} — never role or
                                 standing; a `role` in the body is ignored
GET    /me/avatar                PUT /me/avatar (multipart `file`, PNG or JPEG under 1 MB,
                                 checked by its bytes) · DELETE /me/avatar
PUT    /me/avatar
DELETE /me/avatar
GET    /me/login-activity        {stats, recent, sessions} — your figures (with the thirty-day
                                 `daily` series the activity tab draws), your last twenty
                                 attempts, every session you hold right now
```

A team is grouping and nothing more: a permission belongs to a person, never to a team.

### Site settings

The values an operator changes, kept in the database — there is no `.env` (**D101**). The list is an **allow-list**, held
in `services/app_settings.DEFINITIONS`: a key with no definition there has no route here at
all, which is why the kookeey pair, `TGSELL_PASSPHRASE` and the seller api hash cannot be read
or written through this API — `PUT /settings/kookeey_master_password` is a 404, not a
redaction. Resolution order is **database override → the process environment → the code's default**, so an
installation nobody has touched still behaves exactly as its file says. Sixteen keys in five
sections — safety, **selling** (`sole_possession_before_handover`, `offer_shared_accounts`,
**D57**), **prices** (`price_channel_seconds`, `price_refresh_seconds`,
`price_drop_alert_percent` — the scheduler and the alert read them live, **D61** — and
`buyer_history_seconds`, how often the buyers' chats are read, **D63**), security, backup.

```
GET    /settings                 every changeable setting: its value now, the default
                                 behind it, `source` (database | environment), the range it
                                 accepts, and the name — never the value — of its variable
PUT    /settings/{key}           {value} → the setting. Validated against the definition's
                                 own type and bounds (422 with the reason, and no row
                                 written); audited in the same transaction as the change,
                                 under the signed-in person's name. Takes effect immediately
                                 — `safe_mode` moves the guard in `services/safety.active()`,
                                 not just the display. Needs `settings.manage`; turning a
                                 `danger_off` setting **off** additionally needs the owner-only
                                 `safety.override`, and so does any change to an `owner_only`
                                 setting. `kind` is `bool`, `int`, `float` or — for
                                 `backups_dir` — `path`: a folder, as a whole path, which is
                                 made and written to once before it is accepted (422 *takes
                                 a whole path* · *cannot be written*, and no row written).
                                 `run_as_admin` is read by `start.bat` at the next start
                                 (**D101**)
DELETE /settings/{key}           drop the override, so the default decides again. For an
                                 `owner_only` setting, the owner alone
```

**In the installed app** (`installed_app` in `/auth/session`, **D237**) `run_as_admin` is not
listed: only `start.bat` reads it, and the installed app has none. It is always its default
there, and `PUT` and `DELETE` on it answer `404` — *Start with Administrator rights is read by
start.bat, and the installed app does not use it.*

Eight of those keys are the **lanes** (**D74**) — `lane_interactive_width`, `lane_sell_width`,
`lane_import_width`, `verify_concurrency`, `lane_sync_width`, `lane_maintenance_width`,
`lane_exits_width` and `verify_per_exit`. They are the only settings on the page that change what the machine does
*at once* rather than how often it does it, and the width a lane is actually running at is on
`GET /lanes` rather than here: what the operator asked for and what the balancer allows are
different numbers, and only one of them is a setting.

### API keys

A credential for a **program** rather than a person (**D75**). Minting is a person's action —
a key cannot mint another key, which is the one escalation that would make a scoped credential
unscoped. The secret is returned **once** and stored only as a SHA-256; there is no route that
can show it again.

```
GET    /api-keys                 ?include_revoked=  every key: name, public prefix, scopes,
                                 state (live · revoked · expired), calls, when it was last
                                 used and from where, `client`/`client_label` (D234) and
                                 `needs_client` — a live `imports.run` key tied to nobody where
                                 the hub takes deliveries, which /upload refuses (D252). No
                                 secret — none is stored
GET    /api-keys/scopes          what a key may be given: the same permissions a person
                                 holds, minus the owner-only ones. Its own endpoint so a new
                                 permission reaches the dialog without a second edit
GET    /api-keys/clients         the clients a delivery key may be tied to (D252): `{connected,
                                 may_tie, items[{tenant_id, label, status, accounts,
                                 batches_30d, last_batch_at, live_keys}], error}`. The hub's
                                 clients (never the house), named by the newest label a key
                                 tied to them carries, plus clients only a key names. Empty
                                 when no hub is connected or the person lacks `hub.manage`;
                                 the hub not answering fills `error` and keeps the keys'
                                 clients. Needs `settings.manage`
POST   /api-keys                 {name, scopes[], expires_in_days?, client?, client_label?} →
                                 201 {key, token, note}.
                                 **The only response in this API that carries a secret.**
                                 Where the hub takes deliveries, an `imports.run` key without
                                 a `client` is **422 `key.no_client`** and nothing is made
                                 (D252); a `client` needs `hub.manage` and is made known at the
                                 hub first (D234).
                                 `scopes: []` — the default — is a read-only key: everything
                                 that only asks *are you authenticated*, and nothing that
                                 names a permission — **on this machine**. From another
                                 device (every caller, on a server) a key reaches delivery
                                 and real-time prices only, each needing a scope, so an
                                 unscoped key reaches nothing there (D211). Needs
                                 `settings.manage` **and** a signed-in person; a key calling
                                 this gets 403
PATCH  /api-keys/{key_id}        {name?, scopes?, expires_in_days?, client?, client_label?} → the
                                 key (D213). A live key
                                 only (409 otherwise): rename it, take scopes off it (a scope it
                                 was not minted with is 422), or bring its end closer (a later
                                 end is 422). Never more, never longer: that is a new key.
                                 A key with no `client` may be given one, **once** (D234) — the
                                 same secret then delivers; *Set client* on API keys (D252).
                                 `apikey.updated`. Needs `settings.manage` and a signed-in person
POST   /api-keys/{key_id}/rotate {grace_minutes: 0..1440} → 201 {key, token, note} (D213). A new
                                 secret with the same name, scopes and length of life, shown
                                 once; the old key is revoked at once (grace 0) or ends after
                                 the grace and shows *expired*. Not counted against the 40-key
                                 limit. `apikey.rotated` (old and new prefix). Same gate as POST
POST   /api-keys/{key_id}/revoke Explicitly revoke a key. Immediate — subsequent requests are refused
                                 and the attempt is recorded in the audit log.
DELETE /api-keys/{key_id}        ?purge=(true|false)
                                 Turn a key off or permanently delete it. `purge=false` (default) revokes the key
                                 while preserving audit history; `purge=true` permanently deletes the key row from
                                 the database (`apikey.deleted` audit event) — **only a revoked or expired key**: a
                                 live key answers 409 `resource.conflict`, *revoke it first* (D211). Needs
                                 `settings.manage` and signed-in person.
```

### Approvals — a program asks, a person answers

A key cannot start a live run: the confirmation it needs is a person's (**D108**). So it
**asks**, and a signed-in person answers (**D109**, 2026-11-12). Asking starts nothing.

```
POST   /approvals/live-run       {buyer, phones[], limit?, seller_phone?, retry_tried?,
                                 sign_out_at_end?, note?} → 201 the request. Needs `sell.run`
                                 — a key may ask. What is recorded is the set that could be
                                 offered **right now** (the run's own filter), and its
                                 fingerprint; held and sold numbers are not part of the ask.
                                 409 `approval.nothing_to_ask` when none can go, 409
                                 `run.buyer_not_live_enabled`, 409 `approval.too_many_waiting`
                                 past twenty. Asking again for the same set while one waits
                                 returns the one waiting
GET    /approvals                ?limit=  what is waiting, then what was last decided
GET    /approvals/{id}           one request and what became of it — what the program polls:
                                 `state` is `pending`, then `approved` (with `task_id`, the
                                 run), `refused` (`note` is the reason), `failed` (a person
                                 said yes and it could not be done as asked — `note` says
                                 why) or `expired` (nobody answered in thirty minutes)
POST   /approvals/{id}/approve   **a signed-in person** holding `sell.run`; a key gets 403
                                 whatever it holds. Queues the run that was asked for,
                                 bound to the fingerprint recorded at the ask: if the stock
                                 has changed since, nothing starts and the answer is
                                 `state: failed` (**B15**, as for a confirmation) — the
                                 stable tier: a number sold, held, set aside or offered since
                                 (**D143**, amended 2026-11-18); one that only went stale is
                                 the run's to skip at its turn. 409
                                 `approval.already_answered` for one that is not waiting
POST   /approvals/{id}/refuse    {reason?} — the same person-only door
```

The answer carries `summary` (one sentence to decide on), `requested_by` (`key:<name>`),
`buyer`, `buyer_name`, `count`, `phones_masked`, `sign_out_at_end`, `created_at`,
`expires_at`, `decided_by`, `decided_at`, `note` and `task_id`. Numbers are masked: the
request is shown on the bell's own screen. The trail: `approval.asked` (the key),
`approval.approved` / `approval.refused` / `approval.failed` (the person, naming the key).

### The window and the network

The app's own window, and the public tunnel that lets a partner deliver accounts. Local-only,
like the device-access routes: `start.bat`, the installed app's window, the top bar's window
controls and the Settings page are the only callers.
**On the copy on a server** (`TGSELL_PUBLIC_URL`, **D125**) each window control (`open`, `strip-frame`, `minimize`, `maximize`, `close`) is refused first, to whoever asks, with `409 server.pc_only` and one sentence — *The app's window works on the Windows PC Saba Center is installed on, not on the server.* — and the screens leave it out (`on_a_server` in `/auth/session`; `todo.md`, V2b). `/system/window/stop`, `/system/shutdown` and `/system/code` still answer the server's own 127.0.0.1.
**In the installed app** (`installed_app` in `/auth/session`, **D237**) the window is its shell's, with Windows' own frame and the app's own *Exit*: the same five are refused first, with `409 installed_app.launcher_only` and one sentence — *Driving the app's window is start.bat's; the installed app's window has Windows' own frame and buttons.* — and the screens leave them out. `/system/window/stop` still stops the server there and touches no window (`window: {ok: false, reason: "own_frame"}`); the shell itself asks `/system/shutdown`. **Started by `start.bat`** nothing changes, and the window it drives is its own Chromium window, found by its exact title, *Saba Center*, or by its address, on the port the server has, before the page has one: a browser's own window titled after the page, and the installed app's window (`Saba Center.exe`) on the same PC, are passed over.

```
POST   /system/window/open       open the app's Chromium window from the server — what
                                 `start.bat` asks when the app already runs (`start.bat open`).
                                 503 when no Chromium window could open, so `curl -f` fails and
                                 the launcher falls back to its own browser lookup
POST   /system/window/strip-frame  take the native caption (WS_CAPTION) off the running
                                 window; the border that resizes it stays (§290)
POST   /system/window/minimize   minimise start.bat's window. The top bar draws no button for
                                 this or the next two: its one × is `/system/window/stop`
POST   /system/window/maximize   (toggle maximize / restore)
POST   /system/window/close      close the window; the server keeps running
POST   /system/window/stop       stop the server and its workers, then close the window — the
                                 same thing `start.bat stop` does, from the Close confirmation
POST   /system/shutdown          {ok, action: "stopping"}: stop the server the way Ctrl+C does,
                                 and nothing else: no window is touched, and the process is
                                 left to end by itself. What the installed app's window asks as
                                 it closes; it waits up to sixteen seconds for the process to
                                 end, the server's own stop and a second more, and ends it
                                 outright only after that (`desktop/stop.cjs`, D238)
GET    /system/code              {state, started_at, server_changed[], ui, live_runs}: whether
                                 this server is the code in its folder — `up_to_date`,
                                 `update_ready` (a file it runs, or `requirements.txt`, changed
                                 after it started, or since then the interface's source moved
                                 past its build) or `update_busy` (the same while a sell run is
                                 live). A build that failed at the start is not retried on
                                 every click.
                                 `start.bat` asks before it reopens a window: it restarts an
                                 outdated server, asks first when a run would end, and reads a
                                 404 as a server older than the route (2026-11-09)
GET    /system/network/info      {lan: {host, port, url}, tunnel: {kind: null, url: null, ...},
                                 deliveries_go_to: "https://center.sabamobela.com"} — `/system/network-info`
                                 is kept for the launchers and hidden from the schema. Local
                                 `PUT`/`DELETE`/`POST` tunnel routes were removed in **D219**
GET    /system/update            {available, current, version, size_bytes, sha256, downloaded, …} —
                                 installed desktop self-update check (**D247**; disabled on server)
POST   /system/update/install    Launch silent upgrade (`desktop/update.cjs`) and quit (refused with
                                 409 while a selling run is live)
```

Also added across auth, inventory, prices, imports, AI, hub, and MCP (`app/server/api/routes/` — **22** route modules total, verified in OpenAPI contract tests):

* **Kept sign-in & browser sign-in (`auth.py`, D208/D210):** `POST /auth/resume` (5-digit PIN resume when *Keep me signed in* is active), `POST /auth/device/start`, `GET /auth/device/callback`, `GET /auth/device/status`, `POST /auth/device/claim`, `POST /auth/device/cancel`.
* **Desktop read-only profile (`me.py`, D236):** `PATCH /me` and profile mutation routes return `409 site_only` on a PC (`center.sabamobela.com` owns account settings).
* **Inventory multi-select & immediate 2FA removal (`accounts.py`, 2026-11-29 `bbd2c4d5`):** `GET /accounts/facets` (disjunctive per-axis counts), `POST /accounts/{phone}/cloud-password/remove` (queues `remove_cloud_password` in `interactive`, returns `202`; 409 for a number a buyer may have, **D98**), plus multi-select/date-range query params on `GET /accounts` and `GET /accounts/export.csv` (`twofa`, `import_ids`, `proxy_health`, `proxy_provider`, `reg_outcome`, `has_notes`, `blocker`, `sold_to`, `sold_by`, `sale_status`, `imported_from`, `imported_to`, `registered_from`, `registered_to`, `sold_from`, `sold_until`).
* **Realtime prices (`selling.py`):** `GET /prices/realtime`, `GET /prices/realtime/stream` (SSE), `GET /prices/realtime/{country}`.
* **Resumable piece uploads & hub forwarding (`imports.py`, D198/D235):** `POST /imports/uploads`, `GET /imports/uploads/{upload_id}`, `PUT /imports/uploads/{upload_id}/zip`, `POST /imports/uploads/{upload_id}/files`, `POST /imports/uploads/{upload_id}/finish`, `DELETE /imports/uploads/{upload_id}`, `POST /imports/{import_id}/hub/send-again`.
* **AI Assistant, Brief & Explain (`ai.py`, D221 & `734ade45`, server-only):** 15 endpoints under `/api/v1/ai/*` including `GET /ai/status`, `GET /ai/settings`, `PUT`/`POST`/`GET`/`DELETE /ai/providers/{name}*`, `PUT /ai/config`, `POST /ai/ask` (`mode: "fast"|"deep"`), `POST /ai/ask/stream` (`text/event-stream` SSE), `POST /ai/explain/{phone}`, `GET`/`POST /ai/brief`, `GET`/`DELETE /ai/threads*`.
* **Hub center gateway (`hub.py`, server-only):** 21 endpoints under `/api/v1/hub/*` (`status`, `overview`, `installations`, `events`, `events/verify`, `deliveries*`, `clients`, `clients/{tenant}/limits`, `alerts*`, `accounts`, `leases`, `assignments*`, `review/{account_id}`, `stop*`, `anchors`).
* **Remote MCP (`mcp.py`, D233, server-only):** `GET /api/v1/mcp` and `POST /api/v1/mcp` (bearer API key read-only JSON-RPC).
* **Hub direct service (`app/hub/`, `/hub/v1/*` + internal `hub-staff:8771`):** `/hub/v1/health`, `/whoami`, `POST /events`, `POST /revocations`, `GET /tenant/deliveries`, intake (`/key`, `/batches*`), leases (`/assignments`, `/leases*`, `/installations/me/delivery-key`), and **cross-computer offer marks (`POST /hub/v1/offers`, `POST /hub/v1/offers/lookup`, `h014`)**.

### Device access

The capabilities this app exercises on the machine it runs on — process listing and control for
Account Lab, subprocess launches, a registry *read* to find Chromium, the files, database and logs it
owns, the network it dials, the firewall port `start.bat` opens. A local allow-list, not an OS
grant: nothing here acquires, elevates or changes a system setting, and `require_capability` at
the real action sites refuses the feature a withheld capability gates. **On the copy on a server** (`TGSELL_PUBLIC_URL`, **D125**) every route here is refused first, to whoever asks, with `409 server.pc_only` and one sentence — *Device access works on the Windows PC Saba Center is installed on, not on the server.* — and the screens leave it out (`on_a_server` in `/auth/session`; `todo.md`, V2b).
**In the installed app** (`installed_app` in `/auth/session`, **D237**) there is no elevated restart: it is `start.bat elevated`, and the installed app has no `start.bat`. `can_elevate` is false, `POST /system/permissions/elevate` is refused first with `409 installed_app.launcher_only` — *Restart as Administrator is start.bat's; the installed app runs with the rights Windows started it with.* — `needs_elevation` is empty, and a check that fails for want of the rights is `unavailable`, never `needs_elevation`. The screen draws the first box alone, and does not count the three Administrator capabilities among those not working: nothing in the installed app uses them.

Asked before sign-in (the first-run screen), so these routes carry `require_local` and no
permission: they cannot ask *who*, only *where from*.

Three answers about one capability, and they are not the same question:

* **`granted`** — the operator ticked it. Stored; enforced.
* **`availability[name]`** — *could* the OS back it, asked cheaply on every `GET` (admin held,
  network up, Windows or not). `in_effect` is `granted && available`.
* **`last_verification.results[name]`** — it was *actually exercised once* and this is what
  happened. Only `POST /verify` produces this.

```
GET    /system/permissions       the saved grant (or the initial state — before a first-run
                                 record exists **nothing is withheld**, and the answer says
                                 so with `completed: false, all_access: true`), plus
                                 `device_info`, live `availability`, `in_effect_count`,
                                 `not_available_count`, `admin_capabilities`,
                                 `needs_elevation`, `can_elevate`, and `last_verification` —
                                 the stored result of the last check, `null` until one has run
POST   /system/permissions       {permissions[], all_access?} → the same view. Unknown names
                                 are dropped. A save rewrites the record, so it also drops the
                                 stored verification: a result must never outlive the grant it
                                 describes
POST   /system/permissions/reset clear the grant so first-run setup runs again
POST   /system/permissions/verify
                                 **exercise every granted capability once** and return the
                                 full `GET` view with `last_verification` filled in. Goes past
                                 the cheap probe: reads the app's own file, writes and deletes
                                 a throwaway probe file, creates and removes a folder, opens
                                 `app.db` read-only, counts `audit_events`, spawns a child and
                                 stops it, runs a command, reads the registry's `CurrentBuild`,
                                 connects `api.telegram.org:443`, finds a Chromium, writes under
                                 `telegram_portable`. The admin-only two (firewall via `netsh`,
                                 installs via `winget`) are **checked, never changed**. Every
                                 write stays inside the app's own data dir and is cleaned up.
                                 An ungranted capability is not exercised at all. Per capability
                                 `{state, granted, ok, detail, needs_elevation, checked_at}`,
                                 `state` one of `verified` · `needs_elevation` · `unavailable` ·
                                 `not_granted`; the summary is `{checked_at, granted_count,
                                 verified_ok, unavailable[], needs_elevation[], all_verified,
                                 is_admin, results{}}`. `needs_elevation` is set **only** where
                                 a restart would plausibly help (Windows, not already admin,
                                 and not the installed app: `can_elevate`) —
                                 elsewhere the same failure is `unavailable`, so a machine with
                                 no UAC is never offered one. The answer is fresh even on a
                                 machine with no saved grant, where nothing can be stored:
                                 writing a file carrying a verification and no `all_access`
                                 would read back as *everything withheld*. `is_admin` records
                                 the elevation at the time of the check — a restart since makes
                                 the result stale, and the screen re-checks rather than trust it
POST   /system/permissions/elevate
                                 ask Windows (via its own UAC prompt) to start a fresh, elevated
                                 copy and hand over → {already_admin, launched, cancelled, rc}.
                                 It does **not** bypass UAC and cannot elevate the running
                                 process — Windows does not allow that. This server steps aside
                                 only when the elevated launch actually started; a cancelled
                                 prompt (`rc` 1223) leaves it running untouched. The fresh
                                 copy is `start.bat elevated`, so the installed app refuses it
                                 first (`409 installed_app.launcher_only`, above)
```

## 5. Destructive endpoints and the confirmation token

Exactly one endpoint can destroy credentials: `POST /sell/runs` with `dry_run=false`.
**It is a person's to call** (**D108**): the token below is *I have looked at this list and I
mean it*, and a program that asks for it and presents it a millisecond later has looked at
nothing. A key is not issued one and is not let in with one (`409 approval.required`).

One more is destructive for *other people's* sessions and never for ours:
`POST /accounts/{phone}/sessions/end`, and the same step inside a live run and a hand-sale
(**D57**). It ends the registrator's login, or an earlier buyer's attempt, from the account's
own connection — before the number goes out, when no buyer has a session it could touch —
and it is refused for a sold account and for a number a buyer has (`account.with_a_buyer`).
The hourly sweep, the task, the button and *Clear all data* all ask that one question
(`possession.with_a_buyer`). Audited under `account.sessions_ended`.

```
preview → confirm_token = HMAC(server_key, {account_id_set_hash, buyer_id, limit, issued_at})
          TTL 5 minutes · single use (a nonce, spent in `settings` so a restart inside
          the window does not reopen it) · stored hashed on the run row
```

The worker re-checks the set against the token before **every** sign-out (**B15**). Rejections
are explicit:

| Code | Meaning |
|------|---------|
| `run.confirm_token_invalid` | Expired, reused, or issued for a different set — the UI's list and the server's disagreed |
| `run.buyer_not_live_enabled` | No reviewed transcript under the current rules (**C1**) |
| `buyer.peer_mismatch` | The handle now resolves to a different Telegram id (**N1**) |
| `buyer.settlement_not_automated` | Mini-app automated settlement disabled when `supports_automated_settlement=0` (enabled for NewOne since D93) |
| `seller.not_authorized` | The named seller is signed out |
| `run.already_active` | One run at a time (**B23**) |
| `proxy.breaker_open` | Proxy health failing; the run would burn stock (**R5**) |
| `account.no_exit` | The account has no exit, so a dial would leave from this machine's own IP (**D99**). *Verify now*, *Read login code*, *Sign out other devices*, *Clear all data*, the frozen recheck and the cloud-password reset all answer it. Give the account an exit first |
| `settlement.no_exit` | The sign-out door met an account with no exit. Nothing was written and the account is untouched (**D99**) |
| `proxy.account_not_connected` | The account's exit carries a provider's password placeholder (`KOOKEEY_AUTHPWD-…`, `NODEMAVEN_PROXYPWD`) and no account for that provider is connected here — *"This account's proxy is NodeMaven, and no NodeMaven account is connected here. Connect it on Connects → Proxy and it is checked again."* Nothing was sent to the provider (`bugs.md`, 2026-11-18). Every dial answers it (a hand sale's sign-out as `settlement.no_exit`, with these words); a verification answers `unreachable` in these words instead, and the exit check `not_connected`. Connect the account first |
| `telegram.timeout` | A call on an account's open connection was not answered in time (**D104**) — the exit may have stopped carrying it. Not a verdict about the account. On a task it is a failure that is tried again; a task stopped at its ceiling says *stopped after N minutes without finishing* |
| `account.flood_wait` | Telegram asked this number to wait (**D103**). *Verify now* answers it while the wait is running; *Fresh exit*, *Change proxy* and a move to a proxy account answer it until Telegram has answered the number again, because the miss was not the exit's. The account's `flood_until` carries the date; nothing needs doing |
| `account.sold_before` | A buyer has the number, and it is not for sale (set aside, never verified, held or locked behind a password): a sale that buyer has not refused, or a receipt nothing has closed (**D140**). The buyer's own chat counts as its receipt. Every door that dials answers it, naming the buyer and the date: *Verify now*, *Fresh exit*, *Change proxy* and a move to a proxy account (not for a *held* number, whose sign-out needs an exit), *Read login code*, *Scan conversations*, cancelling a password reset, the frozen recheck and TG Lab's two *open* buttons (*Sign out other devices* as `account.with_a_buyer`, *Clear all data* as `account.not_scrubbable`). A task queued before the hold ends *skipped* with these words. Mark that sale refused, or release the number, once the buyer has given it back |
| `backup.failed` | A backup file could not be written, or was written and could not be opened again, so nothing took its name (**D100**). On a task, not a route: the `backup` task fails with it and is retried. A restore that cannot write its target says it too |
| `price.stale` | No fresh price for a targeted country and the operator did not override |

## 6. Errors

RFC 9457 `application/problem+json`:

```json
{
  "type": "https://tgsell.local/errors/account.locked_2fa",
  "title": "Account is behind a cloud password",
  "status": 409,
  "code": "account.locked_2fa",
  "detail": "This buyer requires the two-step password and none is stored for +90537…445.",
  "instance": "/api/v1/sell/runs/41",
  "errors": [],
  "correlation_id": "01J…"
}
```

The frontend switches on `code`; message text is for humans. Validation errors populate
`errors[]` as `{field, code, message}`. `correlation_id` matches the log line. **Stack traces
never appear in a response, in any environment.**

Status mapping: `400` malformed · `401` locked · `403` role · `404` missing · `409` state
conflict (the common one) · `422` semantic validation · `429` local rate limit · `503` worker
down or breaker open.

## 7. Live events — server-sent, built 2026-09-05

Every screen polls on a timer and is correct without this; what the stream adds is latency
(**D58**). `GET /events` is one direction, cookie-authenticated, same origin, and read off the
same tables the worker writes — every two seconds from a cursor opened at connect, so nothing
old is replayed. The browser treats each event as **refetch this**, never as the fact: a
`price.updated` invalidates the price queries, it does not patch a cell. If the stream drops
the timers are still there and the screen stays correct. **No command travels this way** —
every action is an HTTP request with an audit trail.

```
GET    /events                   text/event-stream. `hello` first, then one frame per fact,
                                 and a comment line every fifteen quiet seconds.
                                 `Last-Event-ID` (header) or `?last_event_id=` carries on
                                 from an earlier stream's position
```

**A stream that drops can be picked up where it left off** (2026-11-12, review §7 item 4).
Every frame carries an `id:` — the stream's position, a string of numbers and nothing else.
Open a stream with the last one received and what happened in between arrives first; a
browser's EventSource does this by itself when it reconnects. Three things to know:

* **At least once.** Every frame of one look but the last carries the position from *before*
  that look, so a caller cut off part-way through is sent the whole look again. Nothing is
  lost; something may arrive twice.
* **`hello.resumed`** says whether the position could be used. It cannot when it is not a
  position, is more than a day old, or is ahead of this database (another installation's, or
  one from before a restore) — the stream then starts at now, as a new one does.
* **`hello.not_replayed`** — `sale.updated` and `seller.updated` are found by comparing two
  looks, not by reading a log (a sale's dates are the buyer's own message times), so what
  changed while away is not replayed for those two. Read those lists once after resuming.

The app's own window does not use this: it refetches on reconnect, and on its timers.

```
event: hello           {"type":"hello","at":"…","poll_seconds":2,"resumed":false}
event: price.updated   {"type":"price.updated","buyer":"tglion","country":"ru",
                        "price_cents":140,"from_cents":100,"source":"channel","at":"…"}
event: price.alert     {"type":"price.alert","id":9,"buyer":"tg_get2","country":"th",
                        "code":"price_drop","detail":"TH fell 36%","from_cents":55,"to_cents":35}
event: sale.recorded   {"type":"sale.recorded","id":884,"buyer":"tglion","country":"es",
                        "phone_masked":"34600…214","price_cents":90,"source":"app","at":"…"}
event: run.finished    {"type":"run.finished","run_id":41,"buyer":"tglion","state":"completed",
                        "dry_run":false,"sold":11,"failed":3,"earned_cents":704}
event: record.updated  {"type":"record.updated","messages":2,"posts":0,"reread":false,"at":"…"}
event: sale.updated    {"type":"sale.updated","id":884,"buyer":"tg_get2","phone_masked":"44793…217",
                        "state":"rejected","price_cents":40,"at":"…"}
event: seller.updated  {"type":"seller.updated","phone_masked":"88016…818","what":"history","at":"…"}
event: account.updated {"type":"account.updated","count":3,"at":"…"}
event: books.updated   {"type":"books.updated","buyer":"tg_get2","balance_cents":690,"at":"…"}
event: sync.finished   {"type":"sync.finished","kind":"buyer_history","target":"8801611345818",
                        "status":"completed","updated":2,"at":"…"}
```

The six after `run.finished` arrived with **D63**: the record moved (a message or post stored, or
a stored bubble re-read after the buyer edited it — `reread`), a sale on the books changed state
(verified · rejected · blocked · pending — compared, never clocked, because the record pass stamps
a sale with the buyer's own message time), a connected account was checked, scanned or topped up
(`what`), inventory rows changed, a buyer's books were read again, a sync run ended.

A `price.updated` is a history row whose price differs from the last one the stream saw for
that buyer × country: sixty identical channel reads an hour send nothing. The frontend hook is
`api/live.ts`; the Prices page shows the feed's state as a dot (*live · reconnecting ·
polling*).

**Not built, and no longer planned as a socket:** `run.started` · `offer.state` ·
`offer.classified` · `run.paused` · `import.progress` · `proxy.health` · `alert`. The run
console polls its own endpoint every five seconds and an import its progress at 1.5 s; both are
inside the latency the stream would buy. Add one of them to `services/live.poll` when a screen
actually waits on it. (`account.verified` and `balance.updated` were on this list; they are
`account.updated` and `books.updated` now, **D63**.)

## 7b. Specified elsewhere, not built

> **Built and unreachable was its own category, and is closed** (2026-11-12, 5c-2 and 5c-3,
> **D102**). `GET /reports/decay`, `GET /reports/otp` and `GET /sales/{id}/receipt` stood here
> for a month as *built, and called from nothing*; nine more were found beside them. Each has a
> screen now. And the category cannot quietly refill: every route is either called by a screen
> or named in `app/server/api/callers.py` with whose it is — the launcher's, the upload page's,
> a program's with a key, or kept on purpose and why — and
> `tests/test_the_screens_and_the_server_agree.py` fails on a route that is neither, on a
> client method nothing calls, and on a field one side has and the other does not.

Named in these documents and absent from the server. Listed rather than quietly deleted,
because each one is a real gap with a real consequence — and because a document that
describes the design as though it were the build is the failure this list exists to stop.

| Missing | What depends on it |
|---------|--------------------|
| `POST /buyers`, `PUT /buyers/{key}/dialogue` | **D17**/**B24**: "a buyer is a form and a dry run". Adding or re-scripting a buyer means a migration, not a form |
| `POST /buyers/{key}/dialogue/dry` | Replaying a script against a recorded transcript before saving it |
| `GET`/`POST /buyers/{key}/channels` | A price feed is attached by migration; **D22**'s pin-by-id is enforced in the seed |
| `PATCH /buyers/{key}/prices/{iso}` | The `manual` price source exists in the schema and cannot be entered |
| `POST /offers/{id}/record` | **D20**'s mini-app work-list result. Never built, and now not wanted: §272 made the mini-app sale a *run*, so the result is an offer row like any other. The hand-sale drawer remains for a sale completed by hand |
| `POST /sell/runs/{id}/pause`/`resume`/`retarget` | Workflow C's country-full switch to the next buyer. `stop` exists; these do not |
| `GET /sell/runs/{id}`, `GET /offers/{id}` | A *static* run/offer detail. `GET /sell/runs/{id}/live` covers the case that mattered — watching one happen — and the list endpoints carry the rest |

## 8. What this API deliberately does not have

- **GraphQL.** Named REST endpoints with strict OpenAPI contracts (`tests/test_the_api_document_can_be_trusted.py`).
- **A generic filter DSL.** Every filter is named, therefore indexed and reviewable.
- **Public outbound account webhooks.** Only the optional hub anchor webhook (`TGSELL_HUB_ANCHOR_WEBHOOK`, server-only H-41) leaves the server.
- **Bulk destructive endpoints.** There is no "sign out these 50". Sign-out exists only as a
  settlement step inside a confirmed run.
- **Upload of `.session` files over HTTP:** Authenticated partner/client deliveries go over HTTPS to `https://center.sabamobela.com` (`POST /api/v1/imports/upload`, `/imports/push`, and resumable `/imports/uploads/*`) using an explicit `imports.run` API key bound to a client tenant (D234), and hand off sealed to `app/hub/`. Local PC reverse tunnels (`tunnel.bat`, Cloudflare/ngrok) were removed in D219. Unauthenticated uploads remain strictly forbidden.


### Import throughput and ZIP staging

`POST /imports/preview` and the accepted import task validate the same source. For ZIP sources, the server reuses a validated extraction tree when the archive fingerprint is unchanged, avoiding a second full extraction between review and acceptance. The cache is keyed by the resolved source path and its size/modification timestamp; changed archives are extracted into a fresh tree. ZIP members are still confined to the extraction root, and invalid members are never allowed to escape it.

The import lane remains single-width by design. Per-pair transactions preserve partial progress and duplicate safety. Telegram verification runs in its separate bounded lane; tune `verify_concurrency` only while monitoring flood waits, proxy failures, and unreachable requeues. A completed copy task may continue into the health scan, so clients should follow the task result's `import_id` and then poll the import scan until `done=true`.
