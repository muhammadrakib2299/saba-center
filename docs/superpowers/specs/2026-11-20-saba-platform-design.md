# The Saba platform — `center.sabamobela.com` as the hub (2026-11-20)

**Status: decided on 2026-11-20, at the owner's word** — *"take decisions, make plan, set the
todo list before start development workflows, update the all md files docs then start coding
and built as the planned"*. The decisions are **D181–D196** in `docs/DECISIONS.md`; the task
list is `todo.md`, *The hub* (H-01 onwards), and the website's `TODO.md`, *Phase 31* (HB-01
onwards). What is built is in `todo.md`'s checkpoint, not here.

This document covers three products and two repositories:

| Product | Address | Repository |
|---|---|---|
| The website, client portal and **identity** for everyone | `sabamobela.com` | `Saba-MoBela-Website-Platform` |
| **The hub**: the programs' API, the source of truth, and the staff dashboard | `hub.sabamobela.com`, `center.sabamobela.com` | this one, `app/hub/` |
| The desktop apps: **Saba Center** (team) and **Saba MoBeLa Desktop** (clients) | a Windows PC | this one, `desktop/` and `app/` |

---

## 1. What was asked, in the owner's words

- center.sabamobela.com is *"the central web portal for managing account creation, desktop
  application connectivity, account distribution, sales automation, and operational
  activities"*, and *"the central management portal, API infrastructure, and backend control
  system for Admin teams"*.
- The Saba Center desktop app is *"to run the selling automation process locally on authorized
  team members' computers while maintaining a real-time connection with the central web
  portal"*.
- Clients: *"A client visits sabamobela.com … creates an account … downloads the … desktop
  application … logs in using their registered credentials … the desktop application
  establishes a secure connection with center.sabamobela.com"*, and *"the central portal
  generates or provisions a dedicated API key for that client's desktop application"*.
  *"Each client and their authorized desktop installation will have a dedicated identity and
  API access."* *"Clients only send all accounts files into center.sabamobela.com, they can't
  direct access the saba center desktop and also center.sabamobela.com."*
- The hub keeps, for every delivery: the client, the desktop and device, timestamps, the count,
  the country where it is reliable, account and processing status, the session files and their
  metadata, synchronisation history, upload and processing logs.
- The team: the app signs the member in, connects, *"requests available accounts assigned to
  that team member or device"*, downloads them, runs the permitted work locally, and *"all
  relevant activities, transactions, status changes, and operational logs are synchronized
  back"*. *"The central portal remains the primary source of truth, while the desktop
  application handles local execution."*
- *"The complete operational history must be maintained centrally."*
- An MCP server *"on top of the existing backend APIs and permission system rather than
  replacing the core API infrastructure"*.
- *"Scalable, futuristic, best way of works, and also must have in our server and software top
  level security so that hacker don't hack and don't be attack."*
- Earlier, still standing: *"user don't run whole saba center app in this site ... the desktop
  app must be real time connection with the center.sabamobela.com"* (website `TODO.md`, item 7);
  *"Client Portal and Admin Portal stay two portals."*

## 2. Where things stand on 2026-11-20 — read from the code

| Piece | Today | What that means for the hub |
|---|---|---|
| **Identity** (website) | One `accounts` table for clients and staff; Argon2id; TOTP for staff only; roles and permissions read on every request; append-only audit and security logs; full sign-in records (m023) | The right home for every identity. Reused, not copied |
| **Program tokens** (website gateway) | HS256 JWT access tokens (10 min) signed with a key derived from `SECRET_KEY`; opaque refresh tokens (30 days) rotated with reuse detection; no roles passed; no installation id; revoked in bulk only | Nobody but the website can check a token (the key is shared), so a hub would have to ask the website about every request (`/me`, 60 a minute) |
| **Clients and programs** | No client can sign in to any center project (a staff switch and TOTP are required); licences are issued by hand; the clients' desktop app is not built (B1) | Clients need their own way in |
| **The hosted copy** (this app on the server) | SQLite, one writer; sessions in memory (a deploy signs everyone out); **the vault locks when nobody is signed in**; `.session` files plaintext on disk; one installation = one owner — the first person who signed in, which on the server is the Admin member, not the owner | It cannot serve many desktops around the clock, nor hold many clients apart |
| **Real time** | No WebSocket anywhere. The live stream polls the database every 2 s and carries hints only; no command channel | To be built |
| **Uploads** | Delivery routes (`/imports/upload`, `/push`): 256 MB, 1 GB unpacked, path-traversal guarded, staged until a person accepts. Reached by API keys, which are tied to no person or device | The guard and the acceptance step are reused; the identity is not |
| **API keys** | `tgs_<prefix>_<secret>`, hashed, scoped by permission keys; from the public address they reach the delivery routes only | Kept for programs that are not desktops (integrations, agents) |
| **MCP** | `app/mcp`: stdio, an API key, loopback only, tools made from the read-only routes | Kept for local use; the hub gets its own (D194) |
| **The server** | One VPS. Containers non-root, read-only, all capabilities dropped; database on an internal network. SSH key-only but open to the internet (**1,297 attempts in 24 h**); no CDN or web firewall; **backups on the same disk**; the releases folder not backed up; a kernel restart pending; no memory limits; no auditd; the hosted copy can reach the website API directly, past Caddy's path filter | Hardened first (Phase 0) |

## 3. The shape

```
        people, in a browser                                   programs on a PC
               │                                                      │
   ┌───────────┴──────────────────┐                    ┌──────────────┴───────────────┐
   │ sabamobela.com               │  signed tokens     │ hub.sabamobela.com           │
   │ website · client portal      │  (Ed25519, JWKS)   │ programs' API · WebSocket    │
   │ IDENTITY: people, MFA, roles,│ ─────────────────▶ │ THE HUB — source of truth    │
   │ licences, installations      │  revocations ────▶ │ PostgreSQL · file store      │
   └───────────┬──────────────────┘                    └──────────────┬───────────────┘
               │ one sign-in                                          │ same service
   ┌───────────┴──────────────────┐                                   │
   │ center.sabamobela.com        │ ◀─────────────────────────────────┘
   │ staff dashboard, behind a    │
   │ zero-trust gate              │
   └──────────────────────────────┘

   Saba MoBeLa Desktop (clients)   sign in in the browser → send account files → see their status
   Saba Center (team)              sign in in the browser → take assigned accounts (one holder
                                   at a time) → run locally → send results and logs back
```

The rule under all of it: **the website knows who someone is, the hub knows what happened,
the desktop does the work.** No second list of people, no password anywhere but the website,
no copy of the truth but the hub's.

## 4. The decisions (details and the reasons in `docs/DECISIONS.md`)

| # | Decision | Why, in one line |
|---|---|---|
| **D181** | The website is the one identity provider for people **and programs**; the hub and the desktop apps keep no passwords | Two lists of people already put the wrong person in charge of the hosted copy |
| **D182** | The hub is **a new service** (`app/hub`, PostgreSQL, many clients from day one). The hosted copy of the desktop app leaves `center.sabamobela.com` once the hub's dashboard covers the team's needs. **Telegram work runs on desktops only** | The hosted copy's assumptions (one owner, SQLite, a vault that locks) are right for a PC and wrong for a hub |
| **D183** | Three names, three audiences: `sabamobela.com` (people), `hub.sabamobela.com` (programs, public but strictly authenticated), `center.sabamobela.com` (staff, behind a zero-trust gate) | The staff dashboard can then be invisible to the internet while desktops still connect from anywhere |
| **D184** | The website signs program tokens with **Ed25519** and publishes its public keys (**JWKS**, with key ids and rotation). The hub checks tokens itself | No call to the website per request; no shared secret in the hub |
| **D185** | Desktops sign in **through the person's own browser** (RFC 8252: PKCE, a loopback address). The app never sees a password or a code | Phishing-resistant; passkeys become possible; one sign-in page to defend |
| **D186** | **Every installation has its own key pair**, made on the PC and kept by Windows (DPAPI, through Electron's `safeStorage`); every token is bound to it (**DPoP**, RFC 9449). This is the owner's *"dedicated API key"* for each desktop | A copied token is useless on another machine; one installation is revoked without touching the others |
| **D187** | **Two desktop apps from one codebase**: *Saba MoBeLa Desktop* for clients (send account files, see their status) and *Saba Center* for the team. Team code is never in the clients' build | Hiding a feature in a program the client holds is not security |
| **D188** | **Every hub row belongs to a tenant**; PostgreSQL **row-level security** is the second lock behind the code's own check; every staff read of a client's files is recorded | One client can never read another's, even through a bug |
| **D189** | **Account files are sealed on the client's PC** to the hub's intake key before they leave; uploads are resumable; a sandboxed worker opens and checks them; they are kept **encrypted, each with its own key**, wrapped by a master key that is not in the database; a team desktop receives the file key **re-wrapped to its own public key** | A leaked database, bucket or backup shows nothing; only the one assigned installation can open a file |
| **D190** | **One holder per account**: a lease with a heartbeat and a fencing number; a second lease is refused; a result from an expired lease goes to review | Telegram ends a session that is used in two places (`infra/telegram/gateway.py:80-84`) |
| **D191** | **One outbound WebSocket per desktop**: commands come down, events go up. Every event first goes into a local **outbox** with a per-device sequence number; the hub keeps `(installation, sequence)` once and acknowledges | Nothing is lost while a PC is offline, nothing is counted twice |
| **D192** | **One central event log**: append-only, hash-chained, partitioned by month, its daily head copied off the server. Metrics, traces and debug logs go to a separate monitoring stack | *"The complete operational history must be maintained centrally"*, and tampering shows |
| **D193** | **Stage 1 runs on PostgreSQL alone**: queues with `SKIP LOCKED`, fan-out with `LISTEN/NOTIFY`. Redis, more servers and object storage come when measurements ask for them | Fewer moving parts is less to attack and less to run |
| **D194** | **MCP**: a separate Streamable-HTTP server over the hub's own API, OAuth with the website as the authorisation server, tokens bound to it; read-only first; tools that change anything behind a scope, a person's confirmation and an audit line. The local stdio server stays | Exactly what was asked: on top of the APIs and permissions, not beside them |
| **D195** | **A security baseline before the first outside client** (section 8): Cloudflare in front and the origin locked to it; SSH off the public internet; off-site encrypted backups; secrets out of `.env`; container limits; auditd; timed restarts; signed installers; a penetration test | Each closes a door that is open today |
| **D196** | **Not built: the desktop app creating Telegram accounts automatically** | See section 11 |

## 5. Who is who — identities and credentials

| Who | Proves it with | Lives | Kept where | Ended by |
|---|---|---|---|---|
| A **person** (client or staff) | Password + authenticator (staff now; clients by B3), later passkeys — on `sabamobela.com` only | Website session: client 60 min idle / 12 h; staff 15 min / 8 h | Website (digests only) | Sign-out, expiry, suspension |
| An **installation** (one desktop app on one PC) | Its own private key (never leaves the PC; Windows DPAPI) | As long as it is not revoked | Public key on the website (installation record) | The person, or staff, revokes it — one at a time |
| A **program token** | Ed25519-signed JWT + a DPoP proof from the installation's key on every request | Access 10 min; refresh 30 days, rotated, reuse = the family is revoked | Refresh token: the installation's protected store | Expiry, revocation feed to the hub |
| **The hub calling the website** | `private_key_jwt` client authentication (RFC 7523) | Per call | Hub's key service | Key rotation |
| **An agent** (MCP) | OAuth token for the MCP server's audience, with scopes | Short | The agent's client | Revocation on the website |
| **Another program** (integration) | Hub API key, scoped, expiring, optionally address-limited | Until expiry | Hashed in the hub | Revocation |

Token claims the hub reads (D184): `iss`, `aud` (`saba-hub`), `sub` (account), `sid`, `did`
(installation), `knd` (`client` or `team`), `ten` (tenant), `scope` (space-separated, RFC 9068), `cnf.jkt` (the
installation key's thumbprint), `iat`, `exp`, `jti`. Nothing else is trusted from the desktop.

## 6. The workflows, step by step

### 6.1 A client joins and connects a computer

1. The client signs up on `sabamobela.com` and confirms the email (exists).
2. The client gets access to the clients' app — a licence today (issued by staff, B11); a
   self-serve entitlement when the owner says so.
3. The client portal's App Store offers **Saba MoBeLa Desktop** (exists: `saba_mobela_desktop`).
   The client downloads it through a short-lived link (exists) and installs it.
4. First start: the app makes the installation's key pair and keeps the private half under
   Windows' protection.
5. *Sign in* opens the person's browser at `sabamobela.com` (D185). They sign in there — with
   their authenticator when B3 is decided — and approve *"Saba MoBeLa Desktop on DESKTOP-1234"*.
6. The browser hands a one-time code to the app on `127.0.0.1`. The app exchanges it, with PKCE
   and a DPoP proof, for tokens bound to its key. The website records the installation (name,
   platform, version, the key's thumbprint) — visible on the portal's *Computers* page and in
   the Admin Portal, each with its own *Revoke*.
7. The app opens its WebSocket to `hub.sabamobela.com`. The hub checks the token (JWKS) and the
   proof, notes the installation's version and address, and answers `hello.ok` with the
   settings it should run with. If the version is older than the oldest still allowed, it says
   so and the app updates first.

A client's token carries `knd=client` and the scopes `hub:intake` and `hub:intake.read` —
nothing else. The team app refuses such a token, and the hub refuses every other route to it.

### 6.2 A client sends account files

1. The client chooses the account files they hold (a folder or a ZIP). The app checks them
   **on the PC first**: the expected pairs, plausible numbers, sizes, nothing outside the folder.
   Wrong files are shown there and then, before anything is sent.
2. The app asks the hub for its current **intake key**. It comes signed by a hub key that is
   built into the app, so a man in the middle cannot swap it.
3. The app **seals each file** to that key (D189) and computes the SHA-256 of what it will send.
4. `POST /hub/v1/intake/batches` with a manifest — the app's own batch id (UUIDv7), the files,
   their sizes and checksums, the count. The hub answers with an upload plan. The same batch id
   sent twice gives the same batch (idempotent).
5. The sealed files go up **in chunks that resume** after a dropped line (`PUT …/files/{id}`
   with ranges). Each finished file is checked against its checksum.
6. `POST …/commit`. The batch becomes *received*; the app shows it, and so does the client
   portal (*My deliveries*, read from the hub by the website on the client's behalf). The client
   never opens `center.sabamobela.com` and never needs to.
7. Limits hold at every step: files per batch, bytes per batch, batches per day, per client and
   per installation, set by staff. Going over is refused in one sentence and raises an alert.

### 6.3 What the hub does with a delivery

1. A worker takes the batch from the queue (`SKIP LOCKED`). It runs **in a sandbox**: its own
   container, no network, a read-only filesystem, a memory and time limit. It is the only
   process that holds the intake private key.
2. It opens each sealed file and checks it with the importer's own rules (pairs, sidecar,
   plausible phone, a real session file), which move into a shared package so that the PC and
   the hub judge a file the same way. A ZIP is unpacked with the delivery guard's limits (no
   absolute paths, no `..`, size ratio caps).
3. **Country** comes from the phone number (libphonenumber) — reliable, unlike an address.
4. **Duplicates** are found across all clients by a keyed fingerprint of the number (a blind
   index), so the hub can say *duplicate* without keeping a readable list of numbers next to it.
5. Each file is encrypted with **its own key** (AES-256-GCM); that key is wrapped by the master
   key in the key service; only the ciphertext is stored. The number itself is kept encrypted,
   with the blind index for lookups.
6. Each account gets its status — *accepted*, *duplicate*, *rejected* (with the reason), or
   *quarantined* — and the batch its totals. Every step is an event in the log.
7. The client's app and portal see the result; the staff dashboard sees everything.

### 6.4 A team member gets work and runs it

1. The member signs in to **Saba Center** the same way (browser, D185). The team's token needs
   `tg_sell:access` and an authenticator, as today.
2. Accounts are **assigned** — by an admin on the dashboard, or by rules (country, buyer,
   capacity) once the owner sets them — to a member, or to one of their installations.
3. The app asks for its assignments. For each, the hub grants a **lease**: an account, a
   holder, an expiry (renewed by heartbeat) and a **fencing number** that grows with every new
   lease (D190).
4. The hub sends the encrypted file and **its key wrapped to this installation's public key**.
   The hub never sends a readable file; only this installation can open it.
5. The app keeps it in its own encrypted store and shows it in its local interface.
6. The member runs the permitted work locally, as the app does today.
7. Every step is an event in the outbox (6.5). When the work ends, the app **completes** or
   **returns** the lease and deletes its copy of the file. A revoked or expired lease deletes
   it too.
8. While a lease is live, nobody else can hold that account. A lease that runs out because a PC
   went silent puts the account into *review*, not straight back to the pool: the session may
   have been used.

### 6.5 Results and logs come back

1. Everything the desktop does that matters — a status change, a sale, an error, a log line
   worth keeping — is written to a local **outbox** with the next sequence number of that
   installation.
2. The app sends the outbox in batches over the WebSocket (or `POST /hub/v1/events` when it is
   catching up). Secrets are scrubbed on the PC before anything leaves.
3. The hub stores each event **once** — `(installation, sequence)` is unique — checks it
   against the lease's fencing number, applies it, and acknowledges the highest number it holds.
4. The app drops what was acknowledged and resends the rest after a reconnect. Offline, the
   app keeps working within what its leases allow and catches up later.
5. The hub decides conflicts: a *sold* from a lease that had expired goes to review; it is never
   applied silently.

### 6.6 The live connection

One WebSocket per running app, outbound from the PC (no port is opened on any PC), to
`wss://hub.sabamobela.com/hub/v1/connect`, authenticated with the token and a DPoP proof on the
handshake. Every message is one envelope:

```json
{"v": 1, "id": "0192f8d4-…", "type": "events.batch", "seq": 1042, "ts": "2026-11-20T10:00:00Z", "data": {}}
```

| Down (hub → app) | Up (app → hub) |
|---|---|
| `hello.ok` (settings, oldest allowed version) | `hello` (version, platform, last acknowledged command) |
| `lease.granted`, `lease.revoked` | `heartbeat` (every 30 s, with the leases held) |
| `config.changed`, `update.available` | `events.batch` (from the outbox) |
| `device.revoked` (sign out and wipe) | `lease.renew`, `lease.release`, `lease.complete` |
| `events.ack` (the highest sequence kept) | `command.ack` (the commands applied) |
| `token.expiring` | `reauth` (a fresh token and proof, without reconnecting) |

Commands carry ids, and the app remembers the ones it applied, so a command repeated after a
reconnect does nothing the second time. Presence is the heartbeat: no heartbeat for 90 s is
*offline* on the dashboard.

### 6.7 Revoking a device — the kill switch

Staff (or the client, for their own) press *Revoke* on an installation. The website ends its
token family at once and tells the hub (a signed revocation event). The hub closes that
installation's socket, ends its leases (their accounts go to review), refuses its token
from then on, and the app, if it is still running, signs out and deletes every file it was
given. The same switch exists per client (all their installations) and for everything (the
whole fleet), for an emergency.

### 6.8 The staff dashboard (`center.sabamobela.com`)

Built in the Admin Portal's design and the owner's taste (dense, full width, icons, charts,
dark and light, every screen size). Pages:

| Page | Shows | Who |
|---|---|---|
| **Overview** | Clients, installations online now, accounts received today / 7 / 30 days, by country, intake errors, sync health — as charts | Every member with hub access |
| **Clients** | Each client: installations, deliveries, accounts by status, errors, usage against limits | Readers of clients |
| **Installations** | Every app (client and team): version, online, last seen, address and place of its connection, *Revoke* | Readers; revoke needs step-up |
| **Deliveries** | Batches, processing state, failures, quarantine | Readers; release from quarantine needs step-up |
| **Accounts** | The inventory: tenant, country, status, holder; each account's full history | Readers; files are never shown, only their state |
| **Assignments** | Who holds what, leases running out, returns, review queue | Assigners |
| **Activity** | The one event log, filtered by client, installation, member, type, time; API use | Auditors |
| **Alerts** | Failed uploads, sync problems, unusual volume, new installations, token reuse | Everyone with hub access |
| **Settings** | Limits, rules, keys, the intake key's rotation | System Admin |

### 6.9 MCP

A separate process (`mcp.sabamobela.com` or `hub.sabamobela.com/mcp`), Streamable HTTP, an
OAuth resource server whose authorisation server is the website. An agent gets a token for the
MCP server's audience with only the scopes it was granted, and every tool calls the hub's own
service functions with that caller's permissions — there is no back door. Read-only tools come
first: statistics, installations online, deliveries and their state, the event log, reports.
Tools that change anything come later, one at a time, each behind its own scope, a person's
confirmation and an audit line. No tool returns a file, a key or a secret. What an agent reads
from records and logs is data, never instructions: a destructive step cannot be chained by the
model alone.

## 7. The hub's data (PostgreSQL)

Every table below has `tenant_id` where it holds a client's data, with row-level security on.

| Table | Holds |
|---|---|
| `tenants` | One per client (its website account; an organisation later if a client has a team), limits |
| `installations` | Mirror of the website's record: id, tenant, kind, key thumbprint, version, first and last seen, last address and place, state |
| `intake_batches` | Client batch id, installation, counts, bytes, state, timestamps |
| `intake_files` | Batch, name, size, checksum, state, reason, storage key |
| `accounts` | Tenant, country, phone (encrypted) + blind index, state, the current lease, the file's wrapped key |
| `leases` | Account, holder (member, installation), fencing number, granted, expires, state |
| `events` | The log (D192): time, tenant, installation, member, type, subject, data, sequence, previous hash, hash — append-only, by month |
| `device_cursors` | The highest acknowledged sequence per installation; commands sent and applied |
| `jobs` | The queue (`SKIP LOCKED`) |
| `aggregates_daily` | Counts per tenant, country, installation and day, for the dashboard |

## 8. Security

### 8.1 The threats, and what stops each

| Threat | What stops it | Phase |
|---|---|---|
| A stolen desktop token | Bound to the installation's key (DPoP), 10-minute life, revocable per installation | 1 |
| A stolen or shared PC | The key is held by Windows for that user; sign-in in the browser with an authenticator; remote revoke; leases end; files deleted on revoke | 1, 4 |
| A malicious upload (ZIP bomb, path traversal, malware, a huge file) | Checks on the PC, sealed format, caps, a sandboxed worker with no network, scanning, quotas | 3 |
| One client reading another's data | The code's tenant check, row-level security, and tests that try | 2 |
| A member of staff overreaching | Least privilege, step-up for changes, every file access recorded, alerts | 2–5 |
| A leaked database or backup | Files and numbers encrypted; their keys outside the database; backups encrypted again | 3, 0 |
| A compromised server | Containers non-root and read-only on separate networks; the master key in a key service; off-site, immutable backups | 0, 3 |
| Floods and brute force | Cloudflare (DDoS, web firewall, rate limits); limits in the app; fail2ban or CrowdSec; SSH off the internet | 0 |
| Phishing a member of staff | Browser sign-in on the real address; passkeys; authenticator | 1 |
| Interception on a client's PC (a rogue certificate) | TLS, the hub's key pinned in the app, files sealed before upload | 3 |
| A tampered installer or update | Code signing; a signed update manifest; checksums (exists) | 7 |
| Replayed events, commands or proofs | `(installation, sequence)` unique; command ids; DPoP `jti` kept for its lifetime | 2 |
| A bad dependency | Lockfiles, Dependabot, CI scans (code, dependencies, secrets, images), pinned images | 0 |
| An agent misled by text it reads (MCP) | Read-only by default, scopes, a person's confirmation, records treated as data | 6 |
| Secrets in logs | Redaction (exists in the audit log), scrubbing on the PC before upload | 2 |

### 8.2 The baseline before the first outside client (D195)

**Server and network**
- Cloudflare in front of every name (DDoS, web firewall, rate limits); the origin accepts 80/443
  from Cloudflare only (or a Cloudflare Tunnel and no open web ports at all). Uploads stay under
  Cloudflare's request size by being chunked.
- `center.sabamobela.com` and `sabamobela.com/admin` behind Cloudflare Access (or a VPN) as a
  second gate before the sign-in.
- SSH reachable only from the owner's addresses or over Tailscale/WireGuard; a deploy user
  instead of root; `X11Forwarding no`; `MaxAuthTries 3`.
- Automatic security updates with a nightly restart window (a kernel restart is pending today);
  auditd; CrowdSec or the existing fail2ban.
- Every container with a memory and process limit; the hub on networks of its own; nothing but
  Caddy reaches the website API (today the hosted copy can, past Caddy's path filter).
- Secrets out of `.env` files into Docker secrets or sops-encrypted files; each service its own
  database user with only its rights; the website database password rotated (it was printed
  into a working session on 2026-11-20).

**Data**
- Backups: encrypted (restic/age), **off the server**, immutable for a retention period,
  restored once a month as a test. Today every backup is on the same disk, and the releases
  folder is in none.
- PostgreSQL point-in-time recovery (WAL archiving) once real client files arrive.
- Retention per kind: sign-ins 180 days (exists), the event log 2 years, debug logs 30 days.

**Applications**
- Passkeys for staff; an authenticator for clients who send files (B3).
- Desktop: Electron's fuses (no `RunAsNode`, no `NODE_OPTIONS`, no inspector, ASAR integrity,
  only load from the ASAR); a permission handler that denies by default; no remote content.
  (Context isolation, the sandbox and no Node in pages are already set.)
- Code-signed installers and a signed update manifest; the hub refuses versions older than the
  oldest still allowed.
- CI as a security gate (blocked today by GitHub billing): Semgrep/Bandit, pip-audit and npm
  audit, gitleaks, Trivy for images, a ZAP baseline against the preview.
- A penetration test before the first outside client; an incident runbook (who is called, how a
  key is rotated, how the fleet is stopped).
- The privacy notice says what is really kept (website HB-01).

## 9. Growing

| Stage | When | What runs |
|---|---|---|
| **1** | Now → the first few hundred installations | This VPS behind Cloudflare. Hub API, worker and WebSocket gateway as separate processes of one image; the hub's own PostgreSQL; the file store on a volume, ciphertext only; off-site backups |
| **2** | Measurements show CPU, connections or database load climbing | PostgreSQL on its own server (or managed); a second app server; Redis for rate limits and fan-out; object storage (S3-compatible) off the server; a monitoring server (OpenTelemetry → Grafana, Prometheus, Loki) |
| **3** | Thousands of installations | Several WebSocket gateways, read replicas, table partitions everywhere, a message bus (NATS or Redis streams). Kubernetes only if it is cheaper than the alternative |

The website's rate limits are in one process's memory today: they move to the shared store
before the website runs more than one API process.

## 10. The build order

Each phase ends with its check passing on the server and the owner's merge. Task ids are the
ones in `todo.md` (H-) and the website's `TODO.md` (HB-).

| Phase | What | Ends when |
|---|---|---|
| **0 — What is live is made safe** | Owner on the hosted copy; privacy notice; hand-off sign-ins recorded with the person's address; hosted copy off the API's network; off-site backups; restarts, auditd, limits, SSH; Cloudflare; DKIM and DMARC; the database password rotated | Section 8.2's server items are done or scheduled by the owner |
| **1 — One identity for programs** (website) | Ed25519 tokens and JWKS; project kinds *client* and *team*; browser sign-in for desktops; installation keys and DPoP; installations listed and revoked one by one; revocations sent to the hub | The team app signs in through the browser and its token is checked by a program that holds no secret of the website's |
| **2 — The hub's foundations** | `app/hub`: settings, PostgreSQL, row-level security, token and proof checks, installations, the event log, the outbox endpoint, the WebSocket; deploy at `hub.sabamobela.com`; the dashboard's frame behind the gate | An installation connects, sends events that are kept once, and is revoked within seconds |
| **3 — Clients send account files** | Intake API, sealed resumable uploads, the sandboxed worker, the file store, *Saba MoBeLa Desktop*, statuses in the app and the client portal, limits, the dashboard's delivery pages | A client sends a batch from a PC and both the client and the staff see every account's result |
| **4 — The team works from the hub** | Assignments and leases, files wrapped per installation, Saba Center's hub mode, results through the outbox, the kill switch; the hosted copy retired | A member takes an account, works it locally, and the hub holds the whole story |
| **5 — Watching it all** | Daily aggregates, alerts, the monitoring stack, the event log's chain copied off the server | The owner sees the platform's health on one page and is told when it is not healthy |
| **6 — MCP** | Read-only tools, then scoped changes | An agent answers the owner's questions about the platform with nothing it is not allowed |
| **7 — Signed updates** | Code signing, a signed update manifest, the oldest allowed version enforced (website Phase 21) | An app updates itself only to a build that is proven ours |
| **8 — Stage 2** | When section 9 says so | — |

## 11. Not built here, and open questions

**Not built: the desktop app creating Telegram accounts automatically (D196).** Making accounts
on Telegram in bulk by automation goes against Telegram's terms, and it is how most spam and
scam accounts are made. Claude does not design or build that part. Everything else in this
document works for account files that arrive however the owner sources them.

**Open, for the owner:**

1. Are clients paid per accepted account? If so, the hub needs a ledger and payouts per client.
2. Who assigns accounts to the team — admins by hand, or rules (country, buyer, capacity)?
3. Is a client always one person, or can a client be a company with several people?
4. Which jobs must stay central rather than on a team desktop (for example reading buyers'
   prices)?
5. Cloudflare in front (free plan; the DNS moves from Namecheap's servers to Cloudflare's)?
6. Where the off-site backups go (Backblaze B2 or Cloudflare R2; a few dollars a month)?
7. A code-signing certificate (both apps, and the update manifest), or Microsoft's Trusted
   Signing if the business qualifies?
8. Must clients use an authenticator (B3), or only those who send files?
