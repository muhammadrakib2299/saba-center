# Workflow roadmap — scalable, AI-friendly, server-side first (2026-11-03)

What this app's workflows are today, what the 2026-11-03 alignment pass learned about them,
and the next steps that make them more scalable, more automatable by an AI agent, and easier
to keep correct — on both sides of the wire. Each proposal says what it costs, what it buys,
and which finding or source it rests on. The companion research brief, with every external
claim sourced, is §6.

The constraints this roadmap keeps are the ones `docs/ASSESSMENT.md` already argued for: one
process, one SQLite file, one durable `tasks` table, Telegram's rate limiter as the ceiling.
Nothing below needs a second process, a broker or a cloud.

---

## 1. The workflows as they stand

**The operator's loop** (`docs/WORKFLOWS.md`):

```
import a folder ─► verify each pair (dial, exit, scan) ─► price (channels 60 s, bots hourly)
      ─► route (best payer per country, qty, sold-rate) ─► sell (live run or by hand)
      ─► settle (sale row → archive → the one sign-out) ─► reconcile (the buyers' own chats)
      ─► books (sales, buyer balances, audit) ─► retention / cleanup / backup
```

**The machinery under it:**

| Piece | Today | Shape |
|---|---|---|
| Work | `tasks` table, 23 kinds, 7 lanes, leases, idempotency keys, per-account exclusivity, AIMD on flood waits | durable, in-process, restart-safe |
| Facts | `GET /state`, `GET /health`, `GET /lanes`, `GET /jobs`, `audit_events` | machine-readable, polled |
| Push | `GET /events` (SSE): `price.updated`, `sale.recorded`, `run.finished`, `account.updated`, … — each means *refetch this* | one direction, no replay |
| Programs | API keys with scopes, `X-API-Key` / `Bearer`, read-only by default, loopback-guarded | a program is a principal |
| The screen | React 19 + TanStack Query v5; every live screen polls and the stream invalidates | 55 k lines, one 1.5 MB chunk |
| The contract | FastAPI routes + Pydantic models on one side, 3,500 hand-written TypeScript types on the other | nothing generated, nothing compared |
| The gate | `scripts/check.py`: secret scan → ruff → pytest → `node --test` → tsc + Vite build; CI on 3.12/3.14 | same gate on the desk and in CI |

## 2. What the alignment pass found about the workflows themselves

The pass compared every call the screens make with the route it reaches and then read the
logic on each side (`bugs.md`, "2026-11-03"). Three lessons bear on the roadmap:

1. **The wire contract was sound; the *handling* drifted.** Every path resolved, every field
   existed, every enum matched. The sixty-odd defects were two sides doing different things
   with the same facts — a tile adding corrections twice, a stop that read as "free", a watch
   that could not restart. A contract that is *generated* cannot drift in shape; the handling
   still needs tests. Both halves are below.
2. **The things that only a human could see were the costly ones.** A delisted price shown as
   live, a cancelled import reported as "never started", a first-run screen that withheld
   everything — each was invisible to the test suite because the suite drives services, not
   screens. An end-to-end smoke against the demo instance is the missing layer (§4.3).
3. **The app already has the bones of an agent-friendly system** — idempotent task kinds,
   typed error codes, an audit log, a state document, a push stream — but nothing exposes them
   *as* an agent surface, and the one place judgement happens (classifying a buyer's reply) is
   regex alone, with `unknown` landing in a review queue a person reads.

## 3. Principles for the next step

- **Push, not pull, for anything live.** The SSE stream already carries the facts; screens
  should stop guessing a cadence (`refetchInterval`) where the stream says when to look.
- **Generate the contract; test the handling.** Types from OpenAPI, invalidation keys from one
  registry, and the suite extended with a browser-level smoke.
- **An AI agent is a *principal with a key*, never a new door.** Everything an agent may do
  goes through the same routes, scopes, audit and confirm-token as a person; the destructive
  step keeps its one call site and its human confirmation.
- **The model advises; the markers decide.** An LLM's reading of a buyer's words is a second
  opinion stored beside the regex verdict, surfaced in the review queue, and turned into a
  marker by a person — never a verdict on its own.
- **Observe before you scale.** Traces per task and per dial, exported locally, before any
  lane is widened or any pass is sped up.

## 4. Backend workflow improvements, ranked

| # | Change | Buys | Effort | Rests on |
|---|---|---|---|---|
| B1 | **Generate the TypeScript client from `/api/openapi.json`** (`openapi-typescript`) as a step of `scripts/check.py` and CI; the hand-written types in `client.ts` become the generated file plus a thin `api` object. A drift fails the build. | the whole class of shape mismatch this pass hunted, gone | M | §2.1 |
| B2 | **An MCP server facade** (`app/server/mcp.py`, the `mcp` 2.x SDK's `MCPServer`, over stdio on this machine — the spec says a stdio server takes its credential from the environment, so the existing scoped API key is the whole auth story) exposing `GET /state`, the price matrix and the runs board as **resources**, and the non-destructive actions — `imports.preview`, `run.preview` (dry), `prices.refresh` — as **tools** annotated `readOnlyHint`/`idempotentHint` and with `destructiveHint: false`; a confirmation goes through form elicitation. A live run or a sign-out is *not* a tool: the agent previews, a person confirms with the same token as today. | Claude Code, Claude Desktop and any MCP client can read and rehearse against the installation | M | §6 Q1a |
| B3 | **LLM second opinion on `unknown` replies** — when markers return `unknown`, a `classify_advice` task asks Claude Haiku 5.5 (structured outputs, the buyer's marker catalogue first in the prompt and cached, `low` effort, a fixed test set watched for ≥95 % consistency) for `{label, confidence, quote}` and writes it on the offer; the review queue shows it beside the transcript with *Make this a marker*. Backfills over the 4,000 stored buyer messages go through the Batches API at half price. Deterministic guard: advice never changes `verdict`, never reaches settlement — a *workflow* with a model in it, not an agent. | the review queue drains faster; markers improve from evidence | M | §6 Q1b |
| B4 | **OpenTelemetry traces and metrics on the worker and the gateway** — `FastAPIInstrumentor` with `/events` and `/health` excluded, a manual span per task, per dial and per buyer round-trip carrying `task_id` and the correlation id, `structlog`'s `bound_contextvars` around each task so every log line carries the trace id; exported to `otel-desktop-viewer` on the desk, to a collector when configured. Logs stay in structlog until the OTel Python logs signal is stable. | "why was this run slow" answered from a trace, not from `app.jsonl` | M | §6 Q3 |
| B5 | **Resumable stream** — `id:` on every SSE event and `Last-Event-ID` on reconnect, replaying from a small ring buffer; payloads name `{entity, id, op}` so a consumer can invalidate one row rather than a prefix. One `EventSource` per browser, fanned out to other tabs with `BroadcastChannel`: uvicorn is HTTP/1.1 and a browser allows six connections per origin, so a second tab is already a third of the budget. | fewer bursts after a blip; agents can tail reliably; three tabs do not starve the API | S | §6 Q4 |
| B6 | **A `queryKeys` registry on the server's terms** — one module exporting every key the screens use; `live.ts` imports from it; a unit test asserts every key the stream invalidates is declared (this pass found `price-alerts` and `live-runs` invalidated and declared nowhere). | invalidation that cannot silently miss | S | §2.1 |
| B7 | **Propose-only autopilot** (`docs/TODO.md` F9) built on B2/B3: a scheduled pass that drafts tomorrow's runs — which numbers, which buyer, why — as a *proposal* row the operator approves with the same confirm token. | the loop closes without the destructive step ever leaving a person's hand | L | §3 |
| B8 | **Keep what the review already rejected**: no Temporal, Celery, Redis, Postgres, Kubernetes. Every Python queue worth its name needs a broker except Huey, Temporal's own persistence calls SQLite "development only", and DBOS is the one durable-execution library that runs on SQLite — worth a spike, not a rewrite. The `tasks` table *is* the outbox and the saga log; what durable-execution engines teach is already here (leases, heartbeats, idempotency), and what they add is a named compensation per settlement step and a claim that is one `BEGIN IMMEDIATE … UPDATE … RETURNING` statement. | — | S for the claim statement | `docs/ASSESSMENT.md`, §6 Q2 |
| B9 | **The Telegram port stays a port.** Telethon is in maintenance mode and its GitHub mirror is archived; the gateway in `infra/telegram/` is the seam a Kurigram or TDLib (`python-telegram` 2.0) adapter would sit behind, and the fake gateway is what makes trying one cheap. The Mini App origin lock Telegram switched on for every Mini App on 2026-07-20 is the thing to re-test against the NewOne transport first. | the load-bearing dependency can be replaced without touching the services | M–L | §6 Q6, `docs/TECHNOLOGY.md` §1 |

## 5. Frontend workflow improvements, ranked

| # | Change | Buys | Effort | Rests on |
|---|---|---|---|---|
| F1 | **Generated types** (B1's other half) and a `useApi` layer that returns typed errors (`network.unreachable`, `auth.screen_locked`…) so every toast has words. | drift impossible; errors always say something | M | §2.1 |
| F2 | **Route-level code splitting** — done today: every page is a `lazy` chunk behind one `Suspense` inside the per-page error boundary (`App.tsx`); the shell loads alone and a page is fetched on first visit. The price chart's `lightweight-charts` now travels with the pages that draw it. | first paint, memory, and a build that no longer warns about one 1.5 MB chunk | S | §6 Q4 |
| F3 | **Stream-driven refresh** — where the stream names the fact (`sale.updated`, `account.updated`, `run.finished`), drop the timer; keep a slow heartbeat (60 s) as the fallback. The Inventory page alone runs three timers today. | fewer requests, screens that move when the fact lands | S | §3 |
| F4 | **Virtualised tables** for Inventory and Sales (TanStack Virtual) and `memo` on the row renderers; the Inventory page re-renders every row on every poll today. | 3,000-row inventories stay smooth | M | §6 Q4 |
| F5 | **React 19 where it pays**: `useOptimistic` for the per-row switches (notes, hold, close country), `useTransition` around filter changes on the big tables. | clicks feel instant without lying about state | S | §6 Q4 |
| F6 | **Motion with one policy** — done today: anime.js 4.5 lives in `components/motion.tsx` only; the dashboard's figures count between true values (`modifier: utils.round(0)` on a plain object, the v4 idiom), nothing moves under `prefers-reduced-motion`, and motion reports a change rather than inventing one. Next candidates, same file: a run card's progress bar easing to its new value; a row the stream just changed glowing once (`createLayout` for enter/leave); `createScope` with the reduced-motion media query once there is more than one animation to govern. Only `opacity` and `transform` move; never a property React also sets. | the operator sees *what* changed | S | §6 Q5, `docs/TECHNOLOGY.md` §3 |
| F7 | **ESLint with the React hooks and TanStack Query plugins** in `check.py` and CI; the suite already caught one rules-of-hooks bug by accident. | a class of bug caught at the desk | S | §6 Q4 |

## 6. The research behind it

`2026-11-03-workflow-research-brief.md`, beside this file, is the sourced half: six questions —
MCP and the Claude API (Q1), durable queues in one process (Q2), observability (Q3), real-time
UI and React 19 (Q4), anime.js v4 (Q5), the Telegram platform (Q6) — each answered with the
specification, release or document it rests on, and a list of what could not be verified. The
tables above cite it by question. Three of its findings changed what this roadmap says:

- **MCP is stateless since 2026-07-28 and a stdio server needs no OAuth** — so B2 is a
  loopback facade with the existing key, not a second auth system.
- **Haiku 5.5 with structured outputs is the right size for classification**, and the Batches
  API halves the cost of re-reading the stored buyer record — so B3 is cheap to try.
- **Nothing in the durable-execution world runs on SQLite in production except DBOS** — so B8
  stays "keep the table", with a spike rather than an adoption.

## 7. The dev workflow: the gate, the connectors, the plugins

- **`scripts/check.py` grows two steps**: OpenAPI → TypeScript generation with a diff check
  (B1) and ESLint (F7). `npm audit --omit=dev --audit-level=high` is in the CI web job today,
  beside `pip-audit`, as the web counterpart of it.
- **A browser-level smoke on the demo instance.** `scripts/serve_demo.py` (restored today —
  its fixtures had gone with the test purge) seeds a realistic installation against the
  in-memory Telegram in seconds. A Playwright run against it — open each page, press the
  three or four buttons that matter, read the toasts — is the layer that would have caught
  every "two screens, two answers" defect in this pass. The Playwright MCP connector in this
  workspace drives exactly that kind of session; the first script is the dashboard, the
  Inventory tabs, the Sell dialog's preview and the Settings page.
- **Connectors that fit this project's loop**, as wired in this workspace:
  - *GitHub MCP* — PR status, CI runs and review comments from inside a session (needs its
    OAuth sign-in once).
  - *Playwright MCP* — the smoke above, and the "watch it happen" check before a merge.
  - *UI Skills* (`vercel-labs/react-best-practices`, `dimillian/react-component-performance`)
    — the review checklist for F2/F4/F5; `millionco/react-doctor` scores the codebase in CI
    (`npx react-doctor --score`; running an unvetted npx package was refused in this session's
    sandbox, so it belongs in CI with a pinned version).
  - *Figma MCP* — only when a screen is redesigned; nothing here needs it today.
- **A changelog and tags.** The installer workflow fires on `v*` tags and has never run
  (`docs/REVIEW-2026-11-01.md` §0.10); a tag per merged PR to `main` and a `CHANGELOG.md` cut
  from `bugs.md`'s dated sections make releases a thing that exists.

## 8. Order of work

1. **This week (S, all desk-sized):** B5, B6, F3, F7, the two `check.py` steps, the
   Playwright smoke on the demo. (F2 and the web audit landed with this document.)
2. **Next (M):** B1 + F1 together (one PR: generate, replace, delete the hand-written types),
   then B4, then F4.
3. **Then (M–L):** B2 (the MCP facade), B3 (the second opinion), and B7 on top of both.

Everything in 1 and 2 is reversible and lands behind the existing gate; nothing in 3 touches
the sign-out's one call site.
