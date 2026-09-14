# Whole-project assessment — 2026-09-15

Asked for by the operator: a deep, end-to-end review of architecture, security, networking,
reliability, scalability, performance, caching, observability, data, and AI readiness — *not*
limited to the open bugs, and with every recommendation classified rather than listed.

**Everything below was read out of this codebase and this installation's own database.** Where
a claim has a number in it, the number came from a measurement, and the file and line it came
from is named. Where the codebase could answer a question, it was asked rather than assumed.

---

## 0. What this system actually is — and why that decides most of the answers

Read before anything else, because half the industry checklist is answered by it.

| | |
|---|---|
| **Shape** | One process. FastAPI + uvicorn serving a built React SPA **and** the API **and** the worker, in one Python process. |
| **Binding** | `127.0.0.1:8765`, enforced twice: a `LoopbackOnly` ASGI middleware with a host allow-list (`api/deps.py:127-160`) and a PID lock that refuses a second instance (`cli.py:479`). |
| **Users** | One. `users` holds a single `owner` row on this installation. |
| **Store** | SQLite, WAL, `synchronous=NORMAL`, `foreign_keys=ON`, `busy_timeout=15000` (`infra/db.py:75-81`). 57 migrations, one head. 84 declared indexes. |
| **Work** | A durable task table with leases, idempotency keys, attempt counts, exponential backoff and a `dead` terminal state, consumed by one asyncio loop divided into **lanes**. |
| **The real constraint** | **Telegram.** Every account in this stock shares one official `api_id` (**V5**), so flood behaviour is a property of the *installation*, not of an account. Proxy exits are shared between accounts. The number of connected seller accounts is small. |

**The consequence, stated plainly:** this system's throughput ceiling is set by Telegram's
tolerance, not by CPU, RAM, disk, the database, or the number of machines. Adding workers,
nodes, queues or caches does not add throughput — it adds bans. `services/balancer.py` already
says this in its own docstring, and it is the single most important architectural fact here.

So the honest classification for most of the "scale" checklist is **Do not implement** — and
that is not a cop-out, it is the correct engineering answer for a workload whose bottleneck is
somebody else's rate limiter. What *does* deserve investment is **reliability, auditability,
data integrity and agent-readiness**, because those are the dimensions where this system's real
risks live: money, credentials, and irreversible actions at Telegram.

---

## 1. API & application security

### What is already right, and is better than typical

* **Encryption at rest is real, not decorative.** `infra/secrets.py`: AES-GCM per value, KEK
  derived with **argon2id**, each ciphertext carrying its own nonce **and an AAD of
  `(table, row, column)`** — so a ciphertext lifted from one column cannot be replayed into
  another. Backups are written encrypted (`app-*.db.enc`), not plaintext, and `backup.py:74`
  refuses to "downgrade to plaintext to keep a schedule".
* **Layered authentication.** Password (argon2id) → vault passphrase → 5-digit screen PIN, each
  a distinct boundary with a distinct meaning (**D79**, **D80**). The screen lock is
  *server-side* on the session, explicitly because "a PIN held in `localStorage` is defeated by
  F5 and devtools, which makes the whole thing theatre".
* **Brute force is answered per name and per address**, with lockouts written down, and
  `MAX_FAILED_UNLOCKS / _2FA / _PIN = 5` (`services/auth.py:46-53`).
* **CSRF and DNS rebinding are defeated structurally**, not with a token: a required
  `X-Requested-With: tg-sell` header (not a simple header, so it forces a preflight) combined
  with the loopback + host allow-list (`api/deps.py:36`, and its own docstring explains why).
* **Sessions are server-side** with a TTL and renewal-on-use (`auth.py:199-246`), 32-byte
  URL-safe tokens from `secrets`.
* **API keys are hashed at rest, shown once, and scoped** (`services/api_keys.py`), and the
  audit trail writes `key:<name>` as the actor so a program's actions are attributable.
* **Destructive operations require a confirm token over an exact set** (settlement), and
  **safe mode** opens only a short, *account-scoped* defuse window around a sign-out
  (`services/safety.py`) — expiry is "only a backstop for a process that dies mid-operation".
* **Secrets never ride in responses.** `api_hash`, the 2FA password and proxy passwords come
  back as `{__secret__, length}`; the real value needs `POST /{phone}/reveal/{field}`, which
  writes an audit line.

### Real gaps

| # | Gap | Why it matters here | Class |
|---|---|---|---|
| S1 | **Dependencies are version-pinned but not hash-pinned, and Telethon is not vendored.** `requirements.txt` says so itself: its GitHub mirror "is archived with a notice that it may be deleted". | This is the largest single security risk in the project. Telethon handles every credential and every Telegram byte. A replaced package is a total compromise of the vault's contents in use. | **Implement now** |
| S2 | **No security headers.** No CSP, `X-Content-Type-Options`, `Referrer-Policy` or `X-Frame-Options` anywhere in `main.py`'s middleware stack (which is `ActorContext` + `LoopbackOnly` only). | The loopback guard stops another *origin* reaching the API. It does not stop a compromised npm dependency inside the SPA exfiltrating what the page can already see — and this page can see decrypted account data. A CSP is the control for that. | **Implement now** (one middleware) |
| S3 | **No rate limiting on the API surface** beyond auth lockouts. | Low risk from a browser; the exposure is an **API key**, which is a program's credential. A buggy or hostile script holding a read key can run the inventory `LIKE '%…%'` scan in a loop against a single-writer SQLite file and starve the worker. | **Implement soon** — per-key token bucket, not a framework |
| S4 | **No log rotation.** `data/logs/app.jsonl` is **6.5 MB** and `run.logs` **6.4 MB**, single files, unbounded (`infra/logging.py` has no handler with `maxBytes`). | Disk exhaustion is a slow outage, and grep-based incident work gets worse every day. Also a privacy issue: logs hold phone numbers and buyer sentences with no retention bound, while the database's own secrets *are* retention-managed. | **Implement now** (cheap) |
| S5 | **The audit log is not tamper-evident.** `audit_events` is an ordinary table; anyone with the file has `UPDATE`. | This is a **money ledger** — 991 sales, $610.42. The audit trail is the evidence for a disputed sale. A hash chain (`prev_hash`, `row_hash`) makes silent edits detectable at the cost of one column and one hash per write. | **Implement soon** |
| S6 | **No TLS.** Everything is plain HTTP on loopback. | **Correct as designed** — TLS on loopback buys nothing against a threat model where the attacker is already on the host, and costs certificate lifecycle. It becomes mandatory the moment this is ever reachable off-box. | **Do not implement** (while loopback-only) |
| S7 | **API versioning** exists as a path prefix (`/api/v1`) but there is no deprecation policy or version negotiation. | Fine for one first-party client. It matters when agents and scripts become clients (§12). | **Prepare the architecture** |

**Error handling** is already good: `api/errors.py` returns typed codes (`auth.vault_locked`,
`auth.screen_locked`) with a `correlation_id`, and does not leak stack traces.

---

## 2. Network & connection architecture

### What it does today

* **Telegram: MTProto over TCP, through SOCKS5 exits.** Telethon 1.43.2 with
  `python-socks[asyncio]` — which `requirements.txt` notes is mandatory, because Telethon 1.43
  *silently ignores* `proxy=` without it and dials direct. That comment is a scar worth keeping.
* **The mini-app provider (`numbernewone.com`): HTTPS via `httpx`**, "with an explicit timeout
  and TLS verification on" (`infra/miniapp/http_gateway.py:10`).
* **Proxy health** is checked hourly (`check_proxies`) and an exit that cannot be read backs off
  (migration `c1a7e3f95b62`).
* **Retries and backoff** live in the worker: attempts, `max_attempts`, exponential backoff, and
  — importantly — **flood waits do not consume an attempt** (`worker.py:1066`, `1095`, `1128`:
  *"a queue is not an attempt"*, *"a wait is not an attempt"*). That is a subtle and correct
  distinction most implementations get wrong.

### Assessment

* **UDP: do not implement.** There is no workload here that wants it. MTProto is TCP, the
  provider API is HTTPS, and the UI is loopback HTTP. UDP would add loss handling for no gain.
* **HTTP/2, keep-alive, connection pooling:** `httpx.AsyncClient` pools by default, and the
  provider is contacted a handful of times an hour. Not a bottleneck. **Not needed yet.**
* **DNS:** no custom resolver, no caching. At this call volume, the OS resolver is correct.
  **Do not implement** a resolver layer.
* **Socket exhaustion:** structurally prevented by the lane widths and the balancer — the app
  cannot open more Telegram connections than its admission allows. This is a genuinely strong
  design and needs nothing.

**Gap N1 — no explicit egress allow-list.** The process can reach anything the host can. An OS
firewall rule limiting outbound to the Telegram DCs, the kookeey gateway and
`numbernewone.com` would turn a compromised dependency's exfiltration into a failed connection.
→ **Implement soon** (operational, not code).

---

## 3. Reliability & resilience

This is the project's strongest area, and it is worth naming what already exists so it is not
rebuilt:

* **Bulkheads: present and excellent.** `lanes.py` is a real bulkhead implementation — each kind
  of work has its own width, and a full lane *removes its kinds from the claim*, so "head-of-line
  blocking is not mitigated here, it is structurally absent" (its own words, and true).
* **Circuit breakers: present, and as of today correctly classified.** `buyer_unavailable` stops
  on the first occurrence (**D70**); `blocked` at two in a row; non-account errors at two in a
  row; account faults now skip with a rope at twenty (**D82**, added today).
* **Idempotency: present at three levels** — task `idempotency_key`, the hand-sale reservation as
  the sale's idempotency key, and `queue_reset`'s one-open-task-per-account guard.
* **Duplicate-task prevention:** `claim_one`'s per-account guard (**B23**) means two tasks for the
  same number can never run at once, across lanes.
* **Crash recovery: three startup passes** — `worker.recover_stale_leases`, `settlement.recover`,
  `selling.recover_abandoned_runs` (**D78**). The power-cut case is explicitly designed for.
* **Dead-letter handling:** `tasks.state='dead'` with `last_error`, surfaced as a notification
  with an acknowledge path (migration `c9e4b1f83d70` reasons about exactly this).

### Real gaps

| # | Gap | Evidence | Class |
|---|---|---|---|
| R1 | **Nothing triages dead tasks.** 43 dead tasks on this machine — 21 `end_other_sessions`, 17 `reset_cloud_password`. The 17 sat for five days while the operator clicked the same button 32 times. | Measured. §222 fixed the 2FA half by filing Telegram's verdict; **`end_other_sessions` is still untriaged and is the larger bucket.** | **Implement now** (the 21) |
| R2 | **No liveness/readiness distinction.** `/health` exists and is rich, but nothing external watches it; the operator is the monitor. | Acceptable for a desktop app *while a person is at the desk*. It is not acceptable for the unattended overnight runs this system does. | **Implement soon** — a local watchdog that restarts the process and records why |
| R3 | **Graceful degradation is uneven.** A locked vault makes vault-dependent jobs no-op and re-arm on unlock (good, `jobs.rearm_after_unlock`). A *dead proxy pool* has no such concept — every account simply fails. | §223's new `stock` stop reason mitigates the symptom; the cause has no degraded mode. | **Prepare the architecture** |

---

## 4. Scalability & load management

**The direct answer: this system should not scale horizontally, and trying would break it.**

* **Horizontal scaling — do not implement.** Two processes on one SQLite file "leave the app
  listening but not responding" (`cli.py:483`), and two workers would offer the same account to
  the same buyer. More fundamentally: two nodes dialling Telegram under one `api_id` reach the
  flood limit twice as fast. The PID lock is not a limitation to remove, it is a safety property.
* **Kubernetes — do not implement.** One process, one operator, one desk, no elasticity to gain.
* **Kafka / RabbitMQ — do not implement.** The `tasks` table *is* the queue, and it is durable,
  leased, idempotent and crash-recoverable. A broker would add an operational dependency and a
  second source of truth for work that peaks in the hundreds per day.
* **Redis — do not implement.** The in-memory caches (`_lockouts`, the balancer's flood memory,
  the app-settings cache) are process-local *by design*, and there is one process. Redis would
  make them network-dependent for no gain.
* **Read/write splitting, sharding, replication — do not implement.** 1,157 accounts, 991 sales,
  3,868 tasks, a 12 MB database. These are four orders of magnitude from needing any of it.

**What *does* deserve attention as volume grows:**

| # | Concern | Where it bites | Class |
|---|---|---|---|
| L1 | **The sell run is strictly sequential.** 500 accounts × a bot conversation each = hours in one process. §223 now lets it *finish*; it does not make it faster. | A 500-account run is a multi-hour commitment that must survive the machine staying awake. Windows sleep will kill it. | **Implement soon** — run persistence is already there (§215); add "resume a run" rather than concurrency |
| L2 | **Unbounded tables.** `audit_events`, `tasks`, `transcripts`, `buyer_messages` have no archiving. `tasks` is at 3,868 after eight days. | At ~500/day this is ~180k rows/year — still fine for SQLite, but the *log* files (§S4) bite much sooner. | **Implement soon** (retention job) |
| L3 | **SQLite single-writer.** WAL allows concurrent readers, one writer. Lane widths (verify 4, sell 4) plus the API plus the scheduler all write. | `busy_timeout=15000` absorbs it today. It will show up as UI latency spikes long before it errors. | **Prepare the architecture** — keep writes short; do not switch to Postgres for this |

**Do not migrate to PostgreSQL.** It would buy concurrency this workload cannot use, and cost
the single-file backup/restore that currently gives an RTO of minutes.

---

## 5. Performance engineering

### Measured hot paths

1. **Inventory list.** `?q=` is `LIKE '%…%'` over `phone`, `username`, `first_name`, `last_name`
   — a **leading wildcard, so no index can help** (`services/inventory.py:_apply`). Over 1,157
   rows that is fine; §214 added a 220 ms debounce after finding twelve queries fired for a
   twelve-digit number. At 50k accounts this is the first thing that will hurt.
   → **FTS5 index when accounts exceed ~20k. Not needed yet.**
2. **Readiness per page.** Was one price index + one capacity pass; today's §223b added
   `_spent_index` — still O(1) queries per page, not per row. Correct shape.
3. **Run progress writes.** One short write per account (`_publish_progress`), deliberately
   accepted: "It costs one short write per account, on a loop whose other steps are a
   conversation with a bot." Correct trade.
4. **The UI polls.** Imports at 1.5 s, hand-sale state at 3 s, runs at 1.5 s. On loopback this
   is negligible bandwidth but it is a steady write-lock contender via session touch.

### Targets worth adopting (none exist today)

| Metric | Target | Why this number |
|---|---|---|
| `GET /accounts` p95 | < 250 ms at 5k accounts | The debounce is 220 ms; slower than that and typing feels broken |
| `GET /accounts` p99 | < 800 ms | SQLite writer contention shows here first |
| Task claim → start | p95 < 2 s | The console polls at 1.5 s; slower and the UI looks stuck |
| Queue depth | alert > 200 pending | Above this, a lane is starved or the vault is locked |
| Dead tasks | alert on **any** new kind | R1: 17 dead tasks went unnoticed for five days |
| `app.jsonl` | rotate at 32 MB, keep 5 | S4 |
| Sell run | ≥ 95% of the selected set reaches a verdict | §223's actual acceptance criterion |

**Resource leaks:** none found in reading. Telethon clients are closed in `finally` blocks with
`contextlib.suppress`, account leases are released in `_release`, and the run's settle "renews
the hold and never releases it" deliberately (verified in §212).

---

## 6. Caching & CDN

**Currently cached:** the price index per sweep, app settings (with an explicit `reset_cache`),
auth lockouts, the balancer's flood memory. All process-local, all with explicit invalidation.

**Must never be cached**, and correctly are not: account `availability`, readiness, buyer
balances, live prices used for routing, and anything the settlement path reads. A stale
availability is a double-sold account.

* **CDN — do not implement.** Assets are served from loopback to one browser on the same
  machine. A CDN would add a network dependency to an app whose entire value is that it works
  without one.
* **Distributed cache — do not implement.** See §4.
* **Cache stampede protection — not needed.** One process, one operator, no thundering herd.

**One genuine opportunity:** *negative* caching of proxy health probes. `check_proxies` re-dials
every exit hourly; a dead exit could back off exponentially rather than being retried on the
same cadence as a healthy one. Small win. → **Not needed yet.**

---

## 7. Firewall, network & access control

* **Inbound is already zero-trust in the only way that matters here**: loopback binding + host
  allow-list + CSRF header + session + optional API key. There is no inbound surface to firewall
  beyond what the OS already gives.
* **IP allow-listing: not useful inbound** (the only client is 127.0.0.1, and the guard already
  enforces exactly that). It *would* be actively harmful if added to the API-key path, because
  a program on the same host has no stable identity beyond loopback.
* **Egress control: genuinely useful** — see N1.
* **DDoS: not applicable.** Nothing is reachable from a network.

---

## 8. mTLS

**Do not implement.** Stated plainly because the question deserves a plain answer:

* There is **no service-to-service traffic**. One process talks to itself.
* Telegram traffic is MTProto, which carries its own authenticated encryption and its own
  key exchange; mTLS is not applicable to it.
* The provider API is HTTPS with verification on, and authenticates with a bearer token minted
  per session (`miniapp.authenticated`, 300 s expiry) — that is TLS + strong application
  authentication, which is the sufficient case the question asks about.
* Adding mTLS would introduce certificate issuance, rotation, expiry monitoring and a new class
  of outage ("the cert expired") to a system with no trust boundary that needs it.

It becomes worth revisiting **only** if the architecture ever splits the worker onto a second
host — see §15.

---

## 9. "ORS policy"

**There is no such concept in this codebase.** A search across `app/`, `docs/`, `scripts/` and
`tests/` for `ORS`, `ors_policy` and `ORS_` returns **zero matches**. I am not going to guess
what the acronym stands for, as instructed.

What the project *does* have, in case one of these is what was meant:

* **Operational policy** — `docs/OPERATIONS.md`, the safe-mode rules, the run stop rules.
* **Retention policy** — `retention_days` (session shredding after a sale, **B22**),
  `prune_login_history`, backup `keep=14`. **Gap: no retention for `audit_events`, logs, or
  transcripts.**
* **Access-control policy** — roles (`owner`), API-key scopes, `require_permission`.
* **Abuse prevention** — login lockouts, the confirm-token boundary, safe mode.

**If ORS means something specific to this business, tell me and I will assess against it.**

---

## 10. Observability & audit logging

**Strong today:** structlog JSON with a `correlation_id` on errors; `audit_events` carrying
`actor / action / entity_type / entity_id / run_id / before / after / note`; `account_events` as
a per-account history; `login_events`; and a genuinely useful `/health`, `/jobs` and `/lanes`.
Domain-level observability here is better than most production services.

**Gaps, in priority order:**

| # | Gap | Class |
|---|---|---|
| O1 | **No log rotation** (§S4). | **Implement now** |
| O2 | **Audit log is not tamper-evident** (§S5). For a money ledger this is the one that matters. | **Implement soon** |
| O3 | **No metrics endpoint.** Every number in §5's table would have to be computed by hand today. A `/metrics` (Prometheus text format) is ~40 lines and needs no server — the UI can scrape it. | **Prepare the architecture** |
| O4 | **No alerting outside the app.** Notifications live in a UI nobody is looking at overnight. A desktop notification or a Telegram message to the operator's own account on `run stopped`, `dead task`, `vault locked` would close the five-day gap R1 measured. | **Implement soon** |
| O5 | **Distributed tracing — do not implement.** One process; the correlation id already threads a request. | **Do not implement** |
| O6 | ~~Log privacy.~~ **Withdrawn — this was wrong.** `infra/logging.scrub` has redacted a named set of secret keys and masked phone numbers (`_PHONE_RE`) since it was written; the masked form is what `app.jsonl` actually holds. Checked 2026-09-15 against the file. | **Nothing to do** |

---

## 11. Data & database architecture

* **Schema design is unusually disciplined.** Two orthogonal axes (`Liveness` vs `Availability`)
  instead of one overloaded `status` — `domain/states.py` documents exactly which predecessor
  bug that reversed. Dispositions are a separate axis again. This is the reason so many features
  compose cleanly.
* **Indexing:** 84 declared. The hot filters (`availability`, `disposition`, `waiting_until`,
  `phone`) are covered.
* **Transactions:** `session_scope()` everywhere; SQLite default isolation is serializable in
  practice for a single writer.
* **Migrations:** Alembic, 57 revisions, single head, with data-repair migrations written in the
  same prose style as the code. Down-migrations that would lose information deliberately do
  nothing and say why.
* **Backup:** daily, **encrypted**, pruned to 14 per kind; 30 files present. Restore is a file
  copy.

**RPO / RTO, stated honestly:**

* **RTO ≈ minutes** — copy a file, start the app. Good.
* **RPO = up to 24 hours.** This is the weakest data fact in the project. A money ledger with a
  daily backup can lose a day of sales to a disk failure. The WAL does not help — it is on the
  same disk.
  → **Implement soon:** hourly backups (the job already exists; it is one interval change) plus
  a copy to a second physical location. This is the cheapest high-value fix in this document.

**Gap D1 — no archiving.** See L2.

---

## 12. AI readiness

This project is **much closer to agent-ready than it looks**, because several things that are
usually retrofitted painfully already exist for other reasons:

| Already present | Why it matters for agents |
|---|---|
| **OpenAPI at `/api/openapi.json`**, docs at `/api/docs` | A machine-readable contract already exists. An agent can discover the surface without scraping the UI. |
| **API keys with scopes** (`services/api_keys.py`) | Agent authentication and permission boundaries, already enforced by `require_permission`. |
| **Actor threading** — an API key logs as `key:<name>` | AI actions are already attributable in the audit trail. |
| **Durable tasks with idempotency keys** | An agent can retry safely; a replayed call does not double-book. |
| **`dry_run` on runs** | A simulation mode already exists for the highest-stakes operation. |
| **Confirm tokens over an exact set** (settlement) | A human-approval boundary already exists, cryptographically bound to the specific accounts. |
| **Safe mode with account-scoped defuse windows** | "Prevention of autonomous destructive actions" is already implemented, in a stronger form than a policy file. |

### The gaps that actually block agents

| # | Gap | Why it matters | How to close it | Class |
|---|---|---|---|---|
| A1 | **No event stream — everything is polling.** The UI polls at 1.5–3 s. There is no way to *subscribe*. | An agent that must poll six endpoints to notice a run stopped is fragile and wasteful. | `audit_events` is already an append-only event log with a monotonic id. Add `GET /events?after=<id>` (cursor) and an SSE variant. This is small because the data model is already right. | **Implement soon** |
| A2 | **No single machine-readable state snapshot.** System state is spread over `/health`, `/jobs`, `/lanes`, `/accounts/stats`, `/runs`. | An agent's first action every time is four calls and a join. | `GET /state` returning one document: stock by availability/disposition, live runs, queue depth by lane, vault state, buyer reachability, dead tasks. | **Implement soon** |
| A3 | **Scopes are coarse and undocumented as a capability model.** | An agent needs "read everything, sell nothing, never sign out" to be expressible and *enforced*. | Define three tiers explicitly — `read`, `operate` (queue work, no irreversible Telegram action), `destructive` (sign-out, scrub, reset) — and make `destructive` **unavailable to API keys entirely**, so an agent can never hold it. | **Implement now** (this is a safety boundary, and it is cheap) |
| A4 | **No agent-facing capability manifest.** The docs are 160k-character prose files — superb for humans, unusable as a tool contract. | An agent needs to know *which* endpoint is the safe way to do a thing, and which are traps. | A short `docs/AGENTS.md` + an `x-agent` extension on the OpenAPI operations marking each as `safe` / `queues-work` / `irreversible`. | **Implement soon** |
| A5 | **No idempotency key on the HTTP API.** It exists on tasks, not on requests. | An agent that times out cannot safely retry a `POST`. | Accept `Idempotency-Key` on mutating routes and replay the stored response, exactly as the hand-sale already does with `offer_id`. | **Prepare the architecture** |
| A6 | **No structured "why" on refusals.** Errors are typed (`auth.screen_locked`) but business refusals are prose. | An agent cannot branch on "that account is already being offered" vs "that account is sold". | Extend the typed-code discipline already in `api/errors.py` to the `ConflictError`s in the services. | **Implement soon** |

### The AI opportunities actually worth taking here

Ranked by value **for this business**, not by novelty:

1. **Buyer-reply classification.** The single highest-value use. `domain/classifier.py` and
   `buyer_messages.py` are regex/marker matching against bots whose wording changes without
   notice — and every mis-parse is real money (§207 was exactly this: a reply the parser did not
   know, and a sale the books never heard about). An LLM as a *fallback* for `UNKNOWN` verdicts,
   proposing a marker for the operator to approve, fits the existing marker table perfectly and
   never acts autonomously. **Implement soon.**
2. **Anomaly detection on the books.** "19 rows gained a late-learned kind, exactly one sale
   changed" (§207) was found by a human reading a rehearsal. A nightly consistency pass —
   sales without offers, offers without transcripts, accounts sold with a live session — is
   deterministic, not AI, and should be written first. **Implement now** (as plain code).
3. **Natural-language operations over the existing API**, once A1–A4 land. The right shape is an
   agent holding a `read`+`operate` key that can answer "why did last night's run stop" and
   queue re-verification, but *cannot* sign anything out. **Prepare the architecture.**
4. **Predictive exit selection.** Which kookeey exit is likely to be refused, from history.
   Genuine value, but only after O3's metrics exist to train on. **Not needed yet.**

**Do not implement:** autonomous selling decisions, AI-chosen prices, or any agent path to
`log_out`. The money and the credentials are the two things a mistake cannot be walked back
from, and the existing confirm-token + safe-mode design is the right boundary — an agent should
prepare work and a human should cross that line.

---

## 13. Future architecture — evolution, not rewrite

**No rewrite is warranted.** The existing architecture supports every goal above; what it needs
is a small number of additions at its edges.

```
                        TODAY                          →   TARGET (same process, same DB)
  ────────────────────────────────────────────────────────────────────────────────────────
  Frontend   React SPA, polls 1.5–3s                   →   + SSE subscription (A1); polling kept as fallback
  API        FastAPI /api/v1, OpenAPI published        →   + /state (A2), /events (A1), /metrics (O3)
                                                           + typed refusal codes (A6), Idempotency-Key (A5)
  AuthN      password → vault → PIN; API keys          →   unchanged (it is already right)
  AuthZ      scopes, require_permission                →   + three explicit tiers; `destructive` barred
                                                           from API keys entirely (A3)
  Workers    one asyncio loop, lanes + balancer        →   unchanged. This is the good part.
  Queue      `tasks` table: leases, idempotency, dead  →   + automatic triage of dead tasks (R1)
  Database   SQLite WAL, 57 migrations, 84 indexes     →   unchanged + hourly backup (RPO), retention job (L2)
  Cache      process-local, explicit invalidation      →   unchanged
  Providers  Telethon/SOCKS5, httpx/TLS                →   + egress allow-list (N1)
  Observ.    structlog + audit_events + /health        →   + rotation (O1), hash-chained audit (O2),
                                                           out-of-app alerts (O4), masked logs (O6)
  AI layer   —                                          →   agent holds a scoped key, reads /state and
                                                           /events, queues work, never crosses confirm-token
  Deploy     run.cmd on one Windows desktop            →   + a watchdog that restarts and records why (R2)
```

**When would this need to become distributed?** Only if the business acquires **multiple
Telegram `api_id`s and multiple operators**. That, not account count, is the threshold — because
only then does a second worker add throughput instead of bans. At that point the change is:
Postgres, a worker process per `api_id`, and the lane/balancer logic moved behind a shared
advisory lock. The current code is well-positioned for it precisely because the queue, the
leases and the balancer are already explicit. **Not needed yet, and possibly never.**

---

## 14. Prioritised roadmap

Ordered by the criteria asked for: security risk → data integrity → reliability → business
impact → scalability → performance → operational complexity → AI readiness.

### Now (this week — all small, all high value)

1. **S1 · Hash-pin dependencies and vendor Telethon.** Largest security risk; the project already
   documents it as the open mitigation.
2. **D-RPO · Hourly encrypted backups.** One interval change to an existing job. Turns a 24-hour
   worst-case loss of the sales ledger into one hour.
3. **O1/S4 · Log rotation.** 32 MB × 5, and mask phone numbers on the way out (O6).
4. **S2 · Security-header middleware.** CSP, `X-Content-Type-Options`, `Referrer-Policy`,
   `X-Frame-Options`. One file.
5. **R1 · Triage the 21 dead `end_other_sessions` tasks** the same way §222 triaged the 17
   cloud-password ones: file Telegram's verdict instead of leaving a dead row.
6. **A3 · Bar `destructive` scope from API keys.** A safety boundary, before any agent exists.
7. **AI-2 · The nightly consistency pass**, as plain deterministic code.

### Soon (this month)

8. **O2 · Hash-chain `audit_events`.** One column, one hash per write, plus a verify command.
9. **S3 · Per-key rate limiting.**
10. **O4 · Out-of-app alerting** on run stopped / dead task / vault locked.
11. **A1 + A2 · `/events` and `/state`.** The two endpoints that make agents possible.
12. **A6 · Typed refusal codes** on service `ConflictError`s.
13. **L2 · Retention/archiving job** for `audit_events`, `tasks`, `transcripts`.
14. **N1 · Egress allow-list** (operational).
15. **R2 · Watchdog** for unattended overnight runs.
16. **L1 · Resume an interrupted run** rather than only closing it honestly.
17. **AI-1 · LLM fallback for `UNKNOWN` buyer replies**, proposing markers for approval.

### Prepare the architecture for

18. **O3 · `/metrics`**, and the §5 targets as actual alerts.
19. **A5 · `Idempotency-Key`** on mutating routes.
20. **S7 · API deprecation policy**, once a second client exists.
21. **R3 · A degraded mode** for "the exits are all down".

### Do not implement

Kubernetes · Kafka/RabbitMQ · Redis · a CDN · PostgreSQL · sharding/replication ·
read-write splitting · microservices · mTLS · UDP · distributed tracing · horizontal scaling ·
inbound IP allow-listing · autonomous AI selling or sign-out.

**Reasoning, in one sentence:** every one of those solves a problem created by multiple machines,
multiple users, or internet-facing traffic — and this system has one of each by design, with a
throughput ceiling set by Telegram rather than by anything a second machine could relieve.
