# Session log

A running record of what was done, how, and why. Every task or phase appends an entry
here before it is committed. Newest last.

**Conventions.** Each entry carries: what was asked, what was done, which files changed and
why, what was verified (with real output), and what it leaves open. Rule references point
at [`docs/PRODUCT.md §6`](docs/PRODUCT.md#6-business-rules); finding references (`F1`, `R2`,
`C4`, `V7`, `N9`…) point at [`docs/ANALYSIS.md`](docs/ANALYSIS.md).

---

## 2026-08-24 · Entry 1 — Exploration and the first design set

**Asked:** read `My Promt.txt`; explore the repository deeply before writing any code, then
produce architecture and a plan.

**Done.**

1. Read all four inherited audit reports (`00`–`04`) covering the predecessor system,
   SABA MoBeLa V0.1.
2. Looked for the audited codebase (`D:\Saba Mobela working`) and the audit's original home
   (`D:\Projects\TGSell`) — **neither is on this machine**, so every statement about that
   code is the audit's, not verified by me. Recorded as a finding, not glossed over.
3. Found and parsed the real artefacts instead: 31 `.session` + `.json` pairs in
   `D:\SB Pro\TG AC - Session & Json`.

**What parsing the real files established** (all now in `docs/ANALYSIS.md §3`):

| | Finding |
|---|---|
| **V1** | 31 clean pairs, all `status: Free`, **`twoFA` empty on all 31**, one provider (`durianrcs.com`) |
| **V2** | `.session` = SQLite, Telethon schema **v8**, `dc_id=4`, **256-byte auth key** — the whole credential |
| **V3** | The sidecar has exactly **37 keys, identical across all 31 files** |
| **V4** | Every proxy is SOCKS5 on **port 1000** — one upstream for the entire stock, so **R5** is fact, not theory |
| **V5** | `api_id` is **6** (24 accounts) or **4** (7) — official app ids, so flood limits are shared globally |
| **C4** | **The audit documents `proxy` as an object. Every real sidecar carries a six-element array.** Code written from the document would fail on every account. |

**Research** (the load-bearing dependency): Telethon's GitHub repo was archived 2026-02-21
with a notice that it moved to Codeberg; there it is alive (1.44.0, last commit 2026-08-23,
maintenance mode). Pyrogram is unmaintained; Kurigram is its fork. Conclusion: use Telethon,
**pin and vendor it**, and keep it behind one port with a library-neutral credential form.

**Files created:** `README.md` and 14 documents under `docs/`, plus the four audit reports
moved to `docs/audit/2026-08-23/` and frozen with a banner. `.gitignore` added — one
committed `.session` file publishes a live account.

**Verified:** a link checker over every markdown file — 0 broken links or anchors.

**Left open:** 14 questions in `docs/ANALYSIS.md §5`, one of them blocking (**Q6**: the exact
sell dialogue per buyer).

---

## 2026-08-24 · Entry 2 — Second pass after `share my thoughts.txt`

**Asked:** read the operator's notes, analyse more deeply, rewrite all files, choose the best
decisions.

**New evidence:** the notes, the screenshot `ref image.PNG`, and two things I fetched — the
published TG-Lion API docs and the public `@TGLion_API` channel.

**What changed the design.**

1. **Three buyers, three different machines.** TG-Lion sells via `/sell` and prices via
   `/list`; TG GET has **no `/sell` in its menu** (`/start`, `/cancel`, `/accounts`, `/cap`)
   and prices via `/cap`; NewOne Receiver is a **Telegram mini app** with Balance / Pending /
   Income / Orders / Levels. So transport became a first-class concept and a buyer became a
   row plus a declarative dialogue (**D17**).
2. **Prices are where the money is (N9).** Published prices run **$0.40–$1.40** while the
   achieved average is **$0.63**. Nothing in the operation has ever recorded what a buyer
   pays. The price engine, a live channel listener and best-payout routing became core
   (**D18**, **D21**).
3. **The channel supplied for NewOne is TG-Lion's** — verified: *"TG-Lion: We buy from you"*,
   ~210K subscribers, and the two are rivals. Feeds are now pinned by **channel id**, never a
   pasted link (**C10**, **D22**).
4. **The mini app must not be automated blind.** v1 mirrors its prices, orders and balances
   and produces a work list the operator completes in the app (**D20**).
5. **`Accounts files/` is a deliberately messy fixture** (**V7**): 3 pairs + 1 orphan session
   + 1 orphan sidecar, **all five phones already held**. Adopted as the P0 acceptance test.

**Files:** all 14 documents rewritten, `docs/BUYERS.md` added, decisions extended to D24.

---

## 2026-08-24 · Entry 3 — Mid-turn correction: the TG-Lion API is out

**Asked (mid-turn):** *"Forget about the tg_lion bot api's, that's works not properly so,
don't keep the api in your plan."*

**Done.** Removed, not deprecated. Every reference across the document set: the `http_api`
transport, the `HttpApiAdapter`, the `api_base_url` / `api_key_enc` / `api_user_id_enc`
columns, the `qty`-based capacity source, the API price direction question (**Q4**, closed).

**Why it is a net gain, recorded as D25:** no buyer API keys stored anywhere, no outbound
HTTP to a buyer host, one fewer source of truth for prices. Consequences stated rather than
hidden — TG-Lion's capacity falls back to the `country_full` marker like any other chat
buyer, and its balance is not mirrored.

**Still true:** the key that was pasted into a plaintext note is the operator's credential
and should be rotated. The app never touches it.

---

## 2026-08-24 · Entry 4 — P0 built: foundations, import, inventory

**Asked:** start building. Chosen start point: **P0 now** — scaffold, importer, inventory.

### What was built

**Backend — 39 Python files, ~5,300 lines.**

| File | Why it exists |
|------|---------------|
| `app/server/config.py` | Settings from env/`.env`. Nothing safety-critical lives here (**C1**) |
| `domain/states.py` | `Liveness` and `Availability` as **separate** constrained enums (**C3**) |
| `domain/phones.py` | E.164 normalisation, country via `phonenumbers`, masking (**B4**, **R4**) |
| `domain/sidecar.py` | Typed sidecar + **tolerant proxy parser** accepting the real array form (**C4**) |
| `domain/credential.py` | Reads the auth key from the session SQLite **read-only, immutable URI** — never writes, never locks |
| `domain/errors.py` | One error type → RFC 9457 problem+json |
| `infra/db.py` | Engine, `UtcDateTime` (ISO-8601 UTC text), and the pragmas — `foreign_keys=ON` is off by default in SQLite |
| `infra/models.py` | 9 tables. Every enum is a `CHECK` constraint — the only thing that would have prevented **F7** |
| `infra/secrets.py` | Argon2id → machine pepper (DPAPI keyring) → AES-GCM, with `(table,column,row)` as AAD |
| `infra/vault.py` | One immutable directory per account; atomic write = temp + fsync + rename (**B20**, **I1**) |
| `infra/logging.py` | structlog + a scrubber that drops secret keys and masks phones (**I7**) |
| `services/importing.py` | The importer: duplicates before copying, orphan quarantine **and auto-resolution**, provenance |
| `services/inventory.py` | The single door through which an account changes state |
| `services/auth.py` | Passphrase unlock, in-memory session tokens |
| `services/audit.py` | Append-only audit + account history, written in the same transaction (**I8**) |
| `worker.py` | Leased task table; per-account exclusivity (**B23**); startup lease recovery (**I9**) |
| `api/…` | Routes, schemas, CSRF + host guard, problem+json handlers |
| `cli.py` | `doctor`, `import`, `accounts`, `stats`, `serve` — the risky operations runnable without a browser |
| `migrations/` | Alembic from the first commit; never `create_all` outside tests |

**Frontend — 8 TypeScript files, ~1,700 lines.** React 19 + Vite + Tailwind 4: unlock
screen, dashboard, inventory table (URL-persisted filters, detail drawer), imports with the
**report modal**, and a sidebar that names unbuilt screens with the phase they arrive in.

**Tests — 67**, in four files: `test_domain.py` (26), `test_importing.py` (18),
`test_api.py` (18), `test_acceptance.py` (5, skipped where the real folders are absent).

### Decisions made while building

- **`authenticated` split from `unlocked`.** The first UI run rendered a working app in which
  every call 401'd: the session model conflated *this process holds the data key* with *this
  browser may act*. Now two fields; the UI follows the second.
- **The redaction test walks the generated OpenAPI document**, not the source module, so it
  covers what the server actually sends. It immediately caught a request model carrying a
  passphrase — correct to allow, so the test was tightened to response bodies only.
- **Orphans auto-resolve.** Quarantine is a waiting room, not a bin: when the missing half
  arrives in a later import, the pair assembles and the entry closes (**B2**).
- **PEP 695 generics** (`class Page[T]`) since the target is 3.12+.

### Test report

```
$ ruff check app/ tests/          All checks passed!
$ ruff format --check app/ tests/ 38 files already formatted
$ pytest                          67 passed in 23.30s
$ npm run build                   tsc -b && vite build → built in 1.38s
                                  dist/index.html 0.50 kB · css 27.53 kB · js 314.48 kB
```

### Acceptance — met exactly

```
D:\SB Pro\TG AC - Session & Json   →  31 found · 31 imported · 0 quarantined
   ES 7 · CU 5 · FJ 5 · GB 3 · SY 3 · CV 2 · BA·DE·FR·MX·SR·UA 1 each
   twofa_gap 0 · country_ambiguous 0

Accounts files\                    →   5 found · 0 imported
                                       3 duplicates skipped · 2 quarantined
                                       (orphan_sidecar 34696370814.json,
                                        orphan_session 34643850914.session)
```

Live API check after the import:

```
GET /api/v1/health   → accounts 31 · open_quarantine 2 · worker_running true · safe_mode true
GET /api/v1/accounts → 401 auth.locked (problem+json) until unlocked
```

The UI was loaded in Chrome and rendered the unlock screen with no console errors. I did not
type a passphrase into the field — entering credentials is the operator's action, not mine.

### Left open

- The vault currently uses a development passphrase created to run the import. To start clean
  with your own, delete `data/` and run again; re-importing 31 pairs takes about a second.
- P1 (verification, legacy migration) needs nothing from you.
- P2 is gated on: the old `config.json`, one sell transcript per buyer, NewOne's real price
  channel, and a decision on the mini-app capture.

---

## 2026-08-24 · Entry 5 — Git hygiene and the first local commits

**Asked:** create the git files, keep a session log, and commit locally at the end of each
task or phase. The repository stays local until the project is finished.

**Done.**

| File | Why |
|------|-----|
| `.gitattributes` | `eol=lf` everywhere so a Windows workstation and a Linux CI runner agree, `crlf` for `.cmd` (cmd.exe misreads LF), and `binary` for `.session`, `.db` and images so git never tries to diff or normalise a credential |
| `.editorconfig` | Matches the ruff line length and the two-space frontend style; markdown keeps trailing whitespace because two spaces are a hard line break |
| `.gitignore` | Extended — see below |
| `SESSION.md` | This log |

**One real leak caught before the first commit.** `ref image.PNG` was about to be tracked.
That screenshot shows the TG-Lion chat preview containing **a live API key** and the
operator's Telegram account id. Root-level images and `.txt` notes are now ignored. They
stay on disk as evidence; they never reach a repository.

**Verified before committing:**

```
$ git add -A --dry-run | grep -iE "\.session|/data/|Accounts files|TG AC|\.png|\.txt"
(no matches)
85 files would be tracked
```

No credential, no vault, no screenshot, no note — only source, documents and configuration.

### Before this repository is made public

A checklist, because "we will push it to GitHub later" is when these bite:

1. **Rotate the TG-Lion API key.** It sat in a plaintext note and in a screenshot.
2. **Redact `docs/audit/2026-08-23/`** — the frozen audit contains the seller's real phone
   number (`02 §4`, `03 §1`) and username. They are the operator's own details, deliberately
   left intact as evidence, but they should not be published.
3. **Re-confirm the ignore rules** with the dry-run above; a `.session` file in a public repo
   is an account handed to whoever clones it.
4. **Check the commit history**, not just the working tree — anything committed once stays in
   the history even after deletion.

### Commits

Three, scoped so the history reads as a story rather than one dump:

1. `docs: design set derived from the audit, the operator's notes and the live artefacts`
2. `feat(server): P0 — vault, importer, inventory, worker, API`
3. `feat(web): P0 — unlock, dashboard, inventory, imports with the report modal`
