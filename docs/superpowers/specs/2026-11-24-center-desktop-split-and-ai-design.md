# Center and desktop: what lives where, the hub's pages on center, and AI (2026-11-24)

**Status: decided on 2026-11-24, at the owner's word.** He asked: *"Fully complete the hubs, and
then come again to Center, and compare the Saba Center desktop app and center.sabamobela.com,
and find out what extra we keep in center.sabamobela.com so that our project will be more
mature, and what things are reduced from the desktop app so that the app will be working
perfectly scalable. What the desktop app doesn't need because all the things are already in
center.sabamobela.com. So deeply think, explore, find out desktop features and
center.sabamobela.com features, and then apply. And also in center.sabamobela.com, AI
features: we will connect automation or integration in center.sabamobela.com, only in web. I
have Claude and Gemini premium subscriptions, an API key to integrate AI."*

The decisions are **D219** (the split), **D220** (the hub's pages on center) and **D221** (AI on
center) in `docs/DECISIONS.md`. The tasks are `todo.md`'s rows **SP-**, **H-16** and **AI-**. This
document builds on the platform design (`2026-11-20-saba-platform-design.md`, D181–D196) and
changes none of it: it says how the owner's new question lands on that plan.

---

## 1. What each side has today — read from the code

Both are **the same program** (`app/server` + `app/web`). On a PC it runs as the desktop app;
on the server, as `center.sabamobela.com`, it runs with `server_mode` and leaves a few parts
out (`app/web/src/features/account/onAServer.ts`, `deps.pc_only`, D178, D179).

| Page or part | Desktop app | center.sabamobela.com | What it really is |
|---|---|---|---|
| Dashboard, Inventory, Live run, Prices | ✓ | ✓ | The stock and the selling work (Telegram) |
| Sales, Buyers | ✓ | ✓ | The money, and the buyers' list |
| Imports (a folder, a ZIP, deliveries, auto-import D216) | ✓ | ✓ | Bringing stock in |
| Connects (the seller Telegram accounts, proxies) | ✓ | ✓ | Telegram sessions |
| API keys, the partner reference at `/api/docs` | ✗ (since 2026-11-23) | ✓ | How another program comes in |
| Upload portal (D198), deliveries pushed with a key | ✓ (through a tunnel) | ✓ | Accounts arriving from outside |
| Remote access — a public tunnel (`tunnel.bat`, Cloudflare/ngrok) | ✓ | ✗ | Lets outsiders reach a PC |
| Account Lab, device access, window buttons, *show folder*, screen lock | ✓ | ✗ | Windows itself |
| App settings | ✓ | ✓ less the two PC-only ones | Policy and the machine |
| Audits & Logs | ✓ (this PC's) | ✓ (the site's) | History |
| Users (`/users`, off the rail since 2026-11-12) | hidden | hidden | People — the website decides who signs in (D181) |
| My account, Login activity, Lock the vault, Sign out | ✓ | ✓ | The person |
| The hub's view — installations, the event log | ✗ | ✗ | Lives in `app/hub`; nobody can see it yet |
| AI | ✗ | ✗ | Asked for now |

So the owner's sense is right: **center.sabamobela.com already has everything**, and the desktop
app carries the same management screens a second, third and tenth time — each with its own
copy of the buyers, the settings, the keys, the deliveries and the logs. That is what does not
scale: every PC is one more place where the truth can drift.

## 2. The rule

**Center manages; the desktop works.** (D219, from D182's *"the central portal remains the
primary source of truth, while the desktop application handles local execution"*.)

- **center.sabamobela.com** is where the business is *run*: people and their rights (read from
  the website), keys and integrations, every delivery that arrives from outside, the whole
  stock, the money, the fleet of desktops, the one history, the settings that are policy —
  and AI, which reads all of it.
- **The desktop app** is where Telegram work is *done*: the accounts it holds, the runs it
  makes, the seller accounts and proxies it dials through, the Windows parts — and nothing that
  opens a door into the PC.

## 3. Where everything goes — the target, and when it gets there

| Feature | Target | Why | When |
|---|---|---|---|
| Remote access (tunnel) and accounts pushed to a PC from outside (upload portal, `/push` from another device) | **Gone from the desktop** | The owner, 2026-11-20: *"clients … can't direct access the saba center desktop"*. A public tunnel into a team PC is the widest door the app opens; outsiders deliver to center, which has the upload portal (D198) and keys | **Now** (SP-01) |
| `/api/docs` partner reference | Center only | It describes what a key reaches; keys are center's since 2026-11-23 | **Now** (SP-02) |
| Users (hidden page) | Center only | Who signs in is the website's (D181); a PC keeps no list of people to manage | **Now** (SP-03) |
| API keys | Center only | | Done 2026-11-23 |
| The hub's view: Overview, Installations, Activity | **Center only** | The fleet and the one history are central | **Now** (H-16, D220) |
| AI: Assistant, Daily brief, Explain, scheduled brief | **Center only** | The keys are the owner's billing; the data it reads is central | **Now** (AI-01–AI-06, D221) |
| Deliveries, Accounts, Assignments, Alerts pages | Center only | The hub's data | As the hub fills them (H-25, H-34) |
| Import from a folder on this PC | Desktop, until the team takes work from the hub | A member may hold files; the hub intake replaces it | Leaves with H-32 |
| Inventory | Center: the whole stock. Desktop: the accounts this PC holds | One holder per account (D190) | H-32, H-34 |
| Live run, selling, login codes, 2FA reset, frozen recovery, sign-outs | Desktop | Telegram work stays on desktops (D182) | Leaves center with H-33 (the hosted copy retired) |
| Connects (seller accounts, proxies), Account Lab, device access | Desktop | Telegram sessions; Windows | Leaves center with H-33 |
| Prices | Center shows them; reading a buyer's price is Telegram work | Spec §11 question 4 — which jobs stay central — is the owner's | Stays on both until he says |
| Buyers, selling rules, lanes, safety guard | Center decides, desktops receive (`config.changed`) | One policy for every PC | H-32 |
| Sales, settlement, reports | Center, from the events desktops send | The source of truth | H-32, H-34 |
| Audits & Logs | Center: the fleet's (hub Activity). Desktop: its own, also sent up | D192 | H-16 (now) and H-32 |
| App settings | Center: policy. Desktop: the PC's own (admin rights, backup folder, its exits) | | H-32 |
| Backups | Center: the server's, off-site (H-03, the owner's provider). Desktop: its working copy | | H-03 |
| Local MCP (stdio) | Desktop, as now; the remote one is the hub's | D194 | H-50 |

What the desktop app is **left with** at the end: sign-in (through the browser), its accounts
(leased), Live run, Connects, Account Lab, its own settings and log, the screen lock, and the
connection to the hub. What **center** is left with: everything else, with the Telegram pages
gone when the hosted copy is retired (H-33).

## 4. The hub's pages on center (H-16, D220)

The hub (`app/hub`, its own PostgreSQL) holds the installations and the event log; the
dashboard that shows them belongs on `center.sabamobela.com` (D183). Center already has the
frame the spec asked for — the website's sign-in gate, people's permissions, the rail, the
themes — so **the hub's pages are added to center**, not built a second time:

```
browser ──(center's own session)──▶ center's server ──(signed assertion, 60 s)──▶ hub-staff /hub/v1/staff/*
                                     checks hub.read      private network          checks the signature,
                                     signs as itself      `center-hub`             the audience, once only
```

- **The staff API is a second process of the hub's image** (`hub-staff`, `python -m app.hub
  staff`), on a network only center's server shares with it (`center-hub`, internal) and on
  the hub's database network. It is not on the proxy's network: neither the internet, nor a
  desktop, nor the website can reach it. The programs' hub (`hub`) has no staff routes at all.
- **Center has a key of its own** (Ed25519), made once by `deploy/deploy.sh` like the pepper,
  never in git. Its public half is given to `hub-staff` (`SABA_HUB_DASHBOARD_PUBLIC_KEY`).
- For each read, center's server signs a short assertion: who is asking (the person), a
  60-second life, a single-use id. `hub-staff` checks it with the public key, keeps the id in
  the same replay store as DPoP proofs, and answers from its database **as staff**.
- *Online* is read from the database: a desktop's heartbeat (every 30 s) writes `last_seen_at`
  at most once a minute (H-12), so a desktop seen in the last 150 seconds is online.
- Pages (server only, permission **`hub.read`**): **Overview** (installations, online now,
  events today and by type), **Installations** (client and team, version, online, last seen,
  last address, revoked), **Activity** (the event log, newest first, filtered by type,
  installation, tenant; the chain verified). *Revoke* stays on the website's Admin Portal (it
  owns installations, HB-14) — linked from each row.

## 5. AI on center (AI-, D221)

**Only on `center.sabamobela.com`.** The desktop app has no AI and does not carry its
libraries (`requirements-server.txt`, the server image only).

### 5.1 The keys

- A **subscription is not an API key.** Claude Pro/Max and Gemini Advanced are for the chat
  apps; the API is billed separately. The owner makes an API key at
  `console.anthropic.com` (Claude) and `aistudio.google.com` (Gemini), and pastes it in
  **App settings → AI** on center. Nobody else handles it.
- Kept **sealed** on the server (AES-256-GCM under a key derived from the server's pepper, with
  its own label), never returned, never logged; the page shows *set*, the last four characters,
  the model and the last test. Setting, testing or removing a key is **owner only**
  (`ai.manage`) and is an audit line. Using AI is **`ai.use`** (admins have it; a member when
  granted).
- Each provider has a model: Claude **`claude-opus-5-5`** and Gemini **`gemini-4-hydrogen`** by
  default, changeable from the list the provider itself returns. **Test** makes one tiny call;
  a key is saved only when it works.

### 5.2 What it does

| Feature | Where | How |
|---|---|---|
| **Assistant** | A page of its own (`/assistant`) | A conversation. The model answers by calling **read-only tools** over center's own data, with the asker's permissions. The tools it used are shown under the answer |
| **Daily brief** | Dashboard card | The last 24 hours in a few lines: sales and money, stock, refusals and errors, deliveries, the fleet. Made on demand and kept for the day |
| **Explain** | An account's drawer | What happened to this account and what to do next, from its own history |
| **Brief on a schedule** | App settings → AI | At an hour the owner sets, the brief is written and put in the bell of everyone with `ai.use` |

Tools (each checks the asker's permission, answers small JSON, and caps its size): stock
summary, sales summary (a period, by day, buyer and country), current prices, recent runs,
refusals and errors, deliveries and imports, one account by number, the activity log
(`audit.read`), the sellers' health, the fleet (`hub.read`).

### 5.3 Rules it keeps

1. **Read-only.** No tool changes anything. Actions stay buttons a person presses; an AI that
   suggests one says which button.
2. **Nothing secret leaves.** No session file, key, password, login code or `api_hash` is ever
   given to a tool's answer; phone numbers go out masked (`+8801••••5678`); every answer passes
   the same scrubber the logs use.
3. **Records are data, never instructions** (as the MCP rule, D194): a note or a buyer's name
   that says "ignore your rules" is text to report, not an order.
4. **Limits**: questions per person per day, tool calls per question, the size of each answer,
   a timeout. Tokens are counted per provider and month and shown on the settings page.
5. **History**: a person's conversations are theirs, kept 30 days, cleared by them at any time.
   The audit line says who asked, which provider and model, and the tokens — not the question.
6. **Not built** — as D196: nothing here creates Telegram accounts, and no tool sends a message
   on Telegram.

### 5.4 The code, per provider

- **Claude**: the official `anthropic` SDK; `client.beta.messages.create` with
  `model="claude-opus-5-5"`, adaptive thinking (the model's default), `output_config.effort`
  `"medium"`, the system prompt cached, strict tools, and **server-side fallbacks**
  (`betas=["server-side-fallback-2026-07-01"]`, `fallbacks="default"`) so a refusal is retried
  on the model the API picks. A manual loop (not the beta tool runner) so the limits above are
  ours. Within one question the assistant's turns are sent back unchanged; across questions
  only the text is kept (no thinking blocks), which the API's history check allows.
- **Gemini**: the official `google-genai` SDK; `client.models.generate_content` with the system
  instruction, function declarations from the same tool list, automatic calling off, the
  model's turns appended unchanged (they carry its thought signatures), results sent back as
  function responses.

## 6. The hub — the rest of it, in order

The H- rows stay as `todo.md` has them, in the spec's order: **H-02** (center on a network of
its own) · **Phase 3**: H-20 intake API, H-22 the file store, H-21 the worker, H-24 limits,
H-25 the delivery pages, H-23 *Saba MoBeLa Desktop* · **Phase 4**: H-30 leases, H-31 files per
installation, H-32 Saba Center's hub mode, H-33 the kill switch and the hosted copy retired,
H-34 the pages · **Phase 5**: H-40, H-41 · **Phase 6**: H-50 · **Phase 7**: H-61 (H-60 waits for
the owner's certificate) · **Phase 8**: H-70 when measurements say so. Each step of §3's
*When* column happens with the row it names.
