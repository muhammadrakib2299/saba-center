# TG Sell Automations

An operator tool that turns a folder of registered Telegram accounts into **recorded,
reconciled sales at the best available price** — with the smallest possible chance of
destroying an account or losing track of money.

It succeeds the selling half of **SABA MoBeLa V0.1** (Windows desktop: Python + Telethon +
`eel/bottle/gevent` on `127.0.0.1:7777`), audited 2026-08-23. That audit is preserved in
[`docs/audit/2026-08-23/`](docs/audit/2026-08-23/).

> **Status: P0–P6 built and tested; not yet run against live Telegram.** `safe_mode` is
> on, so no code path can sign an account out until you turn it off deliberately. The
> whole selling engine — pre-flight, dialogue, classifier, settlement, recovery — is
> exercised by 426 tests against an in-memory Telegram. The first real run is yours.

## On screen

Eleven screens behind one rail: **Dashboard** (a six-step getting-started checklist until the
first live sale), **Inventory** (the working table: country with flag, name and dial code;
state; health; worth at today's best price; a pinned actions column), **Sell**, **Prices**,
**Sales**, **Buyers**, **Imports**, **Activity log**, **Profile** (the Telegram accounts you
sell *from* — connect one before anything else), **Settings**, and the **Accounts Lab**
placeholder. `Help` in the topbar starts a spotlight tour of the whole flow; `Ctrl+K` jumps
anywhere or finds a number.

Two things you can do by hand, without a run:

* **Preview an import** — the folder is scanned for numbers already held, half-pairs and
  unreadable files *before* anything is copied. After an import every new account is dialled
  to prove it still signs in, and its proxy exit is checked; the report fills in live.
* **Sell one account yourself** — from a row's actions: copy the number, paste it to the
  buyer's bot or app, then *Get the login code* — the app reads the code Telegram sends to
  the account being sold and shows it once — and record the sale. If the buyer needs the
  account signed out to pay (TG GET does), the sign-out runs through the same confirmation,
  archive and single `log_out` call site as an automated run.

---

## The three things this app does that the old one could not

1. **It knows what buyers pay.** Every buyer publishes a country price list — in chat
   (`/list`, `/cap`), in a 210K-subscriber channel, or in a mini app. Prices range from
   **$0.40 to $1.40** per account depending on country and buyer, while the historical
   average sale was **$0.63**. Routing each account to the buyer that pays most for its
   country is worth more than every other optimisation in this document combined.
2. **It cannot destroy an account by accident.** The sign-out that deletes a credential runs
   only for a confirmed sale, only for accounts named in a server-issued confirmation token,
   only after a hash-verified archive, and only when the reply came from a pinned buyer
   identity. An unrecognised reply changes nothing.
3. **It keeps the books.** Every offer, transcript, verdict and price is a database row in
   integer cents — not a regex over a chat message, which is how 20 of 62 historical sales
   currently store their price.

## What it does not do

Registration. Numbers, SMS activation, captcha solving and device fingerprints stay in the
existing registrator; this app starts at a finished `.session` + `.json` pair. See
[`docs/ROADMAP.md`](docs/ROADMAP.md#what-should-not-be-built).

---

## The buyers

| Buyer | Handle | How you sell | How prices arrive |
|-------|--------|--------------|-------------------|
| **TG-LioN \| API** | `@TGLionAPI_bot` | Bot chat (`/sell`) | `/list` in chat · channel [@TGLion_API](https://t.me/TGLion_API) (210K subs) |
| **TG GET** | `@tg_get2_bot` | Bot chat | `/cap` in chat |
| **NewOne Receiver** | `@Virtual_Nuumberr_bot` | **Telegram mini app** (Payment · Accounts · Orders) | mini app + its channel |
| *BOT - STAR* | `@STTAR1_BOT` | *dormant — configured, never used* | — |

Two transports, three price formats, three rulebooks — so buyers are **data, not code**. Full specification: [`docs/BUYERS.md`](docs/BUYERS.md).

## Documentation map

| # | Document | What it answers |
|---|----------|-----------------|
| 1 | [`docs/PRODUCT.md`](docs/PRODUCT.md) | The product, the users, the vocabulary, the business rules, the invariants. |
| 2 | [`docs/BUYERS.md`](docs/BUYERS.md) | The three buyers in detail, the transports, the price engine, best-price routing. |
| 3 | [`docs/ANALYSIS.md`](docs/ANALYSIS.md) | What the inherited docs got right and wrong, what is verified, what is still open. |
| 4 | [`docs/DECISIONS.md`](docs/DECISIONS.md) | Every locked decision with its reason and what would overturn it. |
| 5 | [`docs/TECHNOLOGY.md`](docs/TECHNOLOGY.md) | The stack, justified per choice, with the alternative that would win elsewhere. |
| 6 | [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Layers, ports, the worker, the vault, the folder structure. |
| 7 | [`docs/WORKFLOWS.md`](docs/WORKFLOWS.md) | Every flow end to end: UI → API → worker → Telegram → database → UI. |
| 8 | [`docs/DATABASE.md`](docs/DATABASE.md) | Entities, fields, indexes, state machines, migrations. |
| 9 | [`docs/API.md`](docs/API.md) | Endpoints, conventions, errors — and what is specified but not built. |
| 10 | [`docs/UI-UX.md`](docs/UI-UX.md) | Navigation, screens, tables, forms, and every state. |
| 11 | [`docs/SECURITY.md`](docs/SECURITY.md) | Threat model, the vault, secrets, audit trail. |
| 12 | [`docs/OPERATIONS.md`](docs/OPERATIONS.md) | The runbook: rituals, incidents, jobs, backups. |
| 13 | [`docs/MIGRATION.md`](docs/MIGRATION.md) | Legacy folders and ledgers → this database, with acceptance numbers. |
| 14 | [`docs/ROADMAP.md`](docs/ROADMAP.md) | Five phases, and what must not be built. |

## Running it

```bat
run.cmd
```

That creates the virtual environment if needed, starts the app on
`http://127.0.0.1:8765` and opens it. On first run you choose a passphrase — it encrypts
every stored secret and there is no recovery, so write it down.

From a fresh clone:

```bash
# 1. Python virtual environment
python -m venv .venv
source .venv/Scripts/activate

# 2. Python dependencies
pip install -r requirements.txt

# 3. Build the UI (dist/ is gitignored, so a fresh clone has none)
cd app/web
npm ci          # or: npm install
npm run build
cd ../..

# 4. Run the app
python -m app.server.cli serve
```

Or by hand:

```bash
.venv/Scripts/python.exe -m app.server.cli serve      # the app
.venv/Scripts/python.exe -m app.server.cli import "D:\SB Pro\TG AC - Session & Json"
.venv/Scripts/python.exe -m app.server.cli stats      # inventory summary
.venv/Scripts/python.exe -m app.server.cli doctor     # vault + schema + data check
.venv/Scripts/python.exe -m pytest                    # 426 tests
cd app/web && npm run build                           # rebuild the UI
```

The database and the vault live in `data/`, which is gitignored — one committed
`.session` file would publish a live account.

## Repository layout

```
.
├── app/
│   ├── server/               # FastAPI + worker: api · services · domain · infra
│   │   ├── domain/           # PURE: phones, sidecars, credentials, states
│   │   ├── infra/            # db, models, vault, secrets, logging
│   │   ├── services/         # importing, inventory, auth, audit
│   │   └── migrations/       # alembic
│   └── web/                  # React + TypeScript + Tailwind (builds to dist/)
├── tests/                    # 426 tests, incl. acceptance against the real folders
├── docs/                     # the 14 documents above
│   └── audit/2026-08-23/     # frozen audit of the predecessor
├── data/                     # runtime: app.db, vault, quarantine, logs (gitignored)
├── Accounts files/           # importer fixture: 3 pairs + 2 orphans, all duplicates
├── ref image.PNG             # buyer evidence: the NewOne mini app and the bot list
├── run.cmd  requirements.txt  alembic.ini  ruff.toml  pytest.ini
└── README.md
```

## The one rule

Telethon's `log_out()` **deletes the `.session` file**, and the auth key inside it *is* the
account. Every decision in these documents exists so that step happens exactly when a buyer
has confirmed a sale, exactly once, and never because a program misread a sentence.

---

## Compliance note

Trading Telegram accounts is against Telegram's Terms of Service, and buyer platforms can
disappear, ban, or refuse payment with no recourse — one of the three buyers is publicly
threatening to shut down a rival. This is not a legal opinion; it is an engineering
constraint, and the architecture treats it as one: inventory is perishable, counterparties
are untrusted, and the record-keeping is built to outlive both.
